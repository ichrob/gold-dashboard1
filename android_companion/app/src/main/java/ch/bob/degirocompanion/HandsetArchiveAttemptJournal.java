package ch.bob.degirocompanion;

import java.io.*;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.*;
import java.util.*;
import java.util.regex.Pattern;
import java.util.zip.GZIPInputStream;

/**
 * Private, append-only staging/attempt journal. No network, no deletion,
 * no scheduling and no activation authority. Owner must use the same lock
 * for capture/compaction and all journal operations, and a private filesDir
 * (not cacheDir, external storage, or an auto-expiring directory).
 *
 * A durable intent precedes handing out the one upload request. Any intent,
 * including a torn write, forbids ever preparing another cipher or issuing
 * another upload for this batch. An uncertain response is reconciled only
 * by a fresh signed status request for the exact same manifest.
 */
final class HandsetArchiveAttemptJournal {
    private static final String RECORD="bob-handset-attempt-journal-v1";
    private static final String[] FIELDS={"version","batchId","sourceSha256","sourceBytes",
        "gzipSha256","gzipBytes","encryptionKeyId","iv","wrappedKey","ciphertextSha256",
        "ciphertextBytes","deviceKeyId"};
    private static final Pattern BATCH=Pattern.compile("[0-9a-f]{32}");
    private static final int RECORD_LIMIT=8192;
    private static final long MAX_GZIP=4L*1024*1024,MAX_RAW=8L*1024*1024;
    private final Path root,dir;
    private final String batch;
    private final Object lock;

    HandsetArchiveAttemptJournal(Path privateRoot,String batch,Object lifecycleLock)
            throws GeneralSecurityException {
        require(privateRoot!=null&&batch!=null&&BATCH.matcher(batch).matches()&&lifecycleLock!=null,
                "journal-identity");
        root=privateRoot;dir=root.resolve(batch);this.batch=batch;lock=lifecycleLock;
    }

    Path ciphertext(){return dir.resolve("archive.cipher");}

    private void checkLock() throws GeneralSecurityException {
        require(Thread.holdsLock(lock),"archive-lifecycle-lock-required");
        require(Files.isDirectory(root,LinkOption.NOFOLLOW_LINKS),"journal-root-not-private-directory");
    }
    private void checkDirectory() throws GeneralSecurityException {
        checkLock();require(Files.isDirectory(dir,LinkOption.NOFOLLOW_LINKS),"journal-directory");
    }
    private static void require(boolean ok,String reason)throws GeneralSecurityException {
        if(!ok)throw new GeneralSecurityException(reason);
    }
    private static void forceDirectory(Path path)throws IOException {
        try(FileChannel c=FileChannel.open(path,StandardOpenOption.READ,LinkOption.NOFOLLOW_LINKS)){c.force(true);}
    }
    private static void writeNew(Path path,byte[] bytes)throws IOException {
        try(FileChannel c=FileChannel.open(path,StandardOpenOption.CREATE_NEW,StandardOpenOption.WRITE,
                LinkOption.NOFOLLOW_LINKS)){
            ByteBuffer b=ByteBuffer.wrap(bytes);while(b.hasRemaining())c.write(b);c.force(true);
        }
        forceDirectory(path.getParent());
    }
    private static byte[] bounded(Path path)throws IOException,GeneralSecurityException {
        require(Files.isRegularFile(path,LinkOption.NOFOLLOW_LINKS),"journal-record-not-regular");
        try(InputStream in=Files.newInputStream(path,LinkOption.NOFOLLOW_LINKS);
                ByteArrayOutputStream out=new ByteArrayOutputStream()){
            byte[] b=new byte[1024];int n;
            while((n=in.read(b))!=-1){require(out.size()+n<=RECORD_LIMIT,"journal-record-limit");out.write(b,0,n);}
            require(out.size()>0,"journal-empty-record");return out.toByteArray();
        }
    }
    private static String ascii(byte[] bytes)throws GeneralSecurityException {
        for(byte b:bytes)require(b>=0,"journal-nonascii");
        return new String(bytes,StandardCharsets.US_ASCII);
    }
    private static byte[] bytes(String s){return s.getBytes(StandardCharsets.US_ASCII);}
    private static String b64(byte[] b){return Base64.getUrlEncoder().withoutPadding().encodeToString(b);}
    private static byte[] unb64(String s)throws GeneralSecurityException {
        try{byte[] b=Base64.getUrlDecoder().decode(s);require(b64(b).equals(s),"journal-noncanonical-base64");return b;}
        catch(IllegalArgumentException e){throw new GeneralSecurityException("journal-base64",e);}
    }
    private static String hex(byte[] b){
        StringBuilder s=new StringBuilder();
        for(byte v:b)s.append(Character.forDigit((v>>4)&15,16)).append(Character.forDigit(v&15,16));
        return s.toString();
    }

    /** The source remains untouched even when any stage fails. An incomplete
     * directory is deliberately held for review, not overwritten or reset. */
    void stage(Path lists,HandsetArchiveCandidatePolicy.Protection protection,long now,
               PublicKey encryption,PublicKey device,HandsetListArchiveEnvelope.Signer signer)
            throws IOException,GeneralSecurityException {
        checkLock();
        Path source=HandsetArchiveCandidatePolicy.candidate(lists,batch,protection,now)
                .orElseThrow(()->new GeneralSecurityException("archive-protected-or-unconfirmed"));
        require(Files.size(source)<=MAX_GZIP,"archive-gzip-over-recovery-limit");
        // Reject oversize decompression before creating a staged cipher.
        try(InputStream in=new GZIPInputStream(Files.newInputStream(source,LinkOption.NOFOLLOW_LINKS))){
            byte[] chunk=new byte[32768];long size=0;int n;
            while((n=in.read(chunk))!=-1){size+=n;require(size<=MAX_RAW,"archive-raw-over-recovery-limit");}
            require(size>0,"archive-empty-original");
        }
        // One unfinished local stage per device, including ambiguous writes.
        // Never grow local disk usage by staging another list while one awaits recovery.
        try(DirectoryStream<Path> entries=Files.newDirectoryStream(root)){
            for(Path entry:entries){
                require(Files.isDirectory(entry,LinkOption.NOFOLLOW_LINKS)
                        &&Files.isRegularFile(entry.resolve("staging.removed"),LinkOption.NOFOLLOW_LINKS)
                        &&!Files.exists(entry.resolve("archive.cipher"),LinkOption.NOFOLLOW_LINKS),
                        "archive-unfinished-staging");
            }
        }
        Files.createDirectory(dir);forceDirectory(root);
        HandsetListArchiveEnvelope.Envelope env=HandsetArchiveCandidatePolicy.prepare(
                lists,batch,protection,now,encryption,device,signer,ciphertext());
        validateEnvelope(env,device);
        try(FileChannel c=FileChannel.open(ciphertext(),StandardOpenOption.WRITE,LinkOption.NOFOLLOW_LINKS)){c.force(true);}
        byte[] manifest=HandsetListArchiveEnvelope.manifestBytes(env.manifest);
        byte[] record=bytes(RECORD+"\n"+b64(manifest)+"\n"+env.signature);
        require(record.length<=RECORD_LIMIT,"journal-record-limit");
        writeNew(dir.resolve("sealed.record"),record);
    }

    private void validateEnvelope(HandsetListArchiveEnvelope.Envelope env,PublicKey device)
            throws IOException,GeneralSecurityException {
        byte[] manifest=HandsetListArchiveEnvelope.manifestBytes(env.manifest);
        require(batch.equals(env.manifest.get("batchId"))&&HandsetListArchiveEnvelope.keyId(device).equals(
                env.manifest.get("deviceKeyId")),"journal-identity-mismatch");
        require(((Number)env.manifest.get("sourceBytes")).longValue()<=MAX_RAW
                &&((Number)env.manifest.get("gzipBytes")).longValue()<=MAX_GZIP,"archive-over-recovery-limit");
        Signature v=Signature.getInstance("SHA256withRSA");v.initVerify(device);v.update(manifest);
        byte[] signature=unb64(env.signature);
        require(signature.length<=1024&&v.verify(signature),"journal-manifest-signature");
        fingerprint(ciphertext(),((Number)env.manifest.get("ciphertextBytes")).longValue(),
                (String)env.manifest.get("ciphertextSha256"));
    }
    private static void fingerprint(Path p,long expected,String sha)throws IOException,GeneralSecurityException {
        require(Files.isRegularFile(p,LinkOption.NOFOLLOW_LINKS)&&Files.size(p)==expected,"journal-file-length");
        MessageDigest digest=MessageDigest.getInstance("SHA-256");long count=0;
        try(InputStream in=Files.newInputStream(p,LinkOption.NOFOLLOW_LINKS)){
            byte[] b=new byte[32768];int n;
            while((n=in.read(b))!=-1){count+=n;require(count<=expected,"journal-file-length");digest.update(b,0,n);}
        }
        require(count==expected&&hex(digest.digest()).equals(sha),"journal-file-digest");
    }
    private HandsetListArchiveEnvelope.Envelope load(PublicKey device)throws IOException,GeneralSecurityException {
        checkDirectory();
        String[] record=ascii(bounded(dir.resolve("sealed.record"))).split("\n",-1);
        require(record.length==3&&RECORD.equals(record[0]),"journal-record-format");
        byte[] canonical=unb64(record[1]);String[] values=ascii(canonical).split("\n",-1);
        require(values.length==FIELDS.length,"journal-manifest-format");
        Map<String,Object> manifest=new LinkedHashMap<>();
        try {
            for(int i=0;i<FIELDS.length;i++){
                String field=FIELDS[i];Object value=values[i];
                if(field.endsWith("Bytes"))value=Long.parseLong(values[i]);
                manifest.put(field,value);
            }
        }catch(NumberFormatException e){throw new GeneralSecurityException("journal-manifest-number",e);}
        require(Arrays.equals(canonical,HandsetListArchiveEnvelope.manifestBytes(manifest)),"journal-noncanonical-manifest");
        HandsetListArchiveEnvelope.Envelope env=new HandsetListArchiveEnvelope.Envelope(manifest,record[2]);
        validateEnvelope(env,device);return env;
    }

    private void stillCandidate(Path lists,HandsetArchiveCandidatePolicy.Protection protection,long now,
                HandsetListArchiveEnvelope.Envelope env)throws IOException,GeneralSecurityException {
        Path selected=HandsetArchiveCandidatePolicy.candidate(lists,batch,protection,now)
                .orElseThrow(()->new GeneralSecurityException("archive-protected-or-unconfirmed"));
        fingerprint(selected,((Number)env.manifest.get("gzipBytes")).longValue(),(String)env.manifest.get("gzipSha256"));
    }
    private byte[] identity(HandsetArchiveRequest.Request request){
        return bytes(RECORD+"\n"+request.manifestSha+"\n"+request.objectKey+"\n"+request.ciphertextBytes);
    }

    /** Exactly one invocation may hand out an archive request. If the process
     * dies after forcing intent, never resend it, even if no response exists. */
    HandsetArchiveRequest.Request beginUpload(Path lists,HandsetArchiveCandidatePolicy.Protection protection,
                PublicKey device,HandsetListArchiveEnvelope.Signer signer,long now)
            throws IOException,GeneralSecurityException {
        checkDirectory();
        require(!Files.exists(dir.resolve("upload.intent"),LinkOption.NOFOLLOW_LINKS),"archive-status-only");
        HandsetListArchiveEnvelope.Envelope env=load(device);stillCandidate(lists,protection,now,env);
        HandsetArchiveRequest.Request r=HandsetArchiveRequest.device("/v1/archive",env,device,signer,now);
        // Also force the original sealed directory before allowing first upload.
        forceDirectory(dir);forceDirectory(root);
        writeNew(dir.resolve("upload.intent"),identity(r));return r;
    }

    /** No retry via PUT. A torn intent preserves the source and blocks all
     * automatic requests until separately reviewed. */
    HandsetArchiveRequest.Request reconcile(PublicKey device,HandsetListArchiveEnvelope.Signer signer,long now)
            throws IOException,GeneralSecurityException {
        HandsetListArchiveEnvelope.Envelope env=load(device);
        HandsetArchiveRequest.Request r=HandsetArchiveRequest.device("/v1/status",env,device,signer,now);
        require(Arrays.equals(bounded(dir.resolve("upload.intent")),identity(r)),"archive-intent-mismatch");
        return r;
    }

    /** A successful authenticated wire response is merely an observed R2
     * version, forever distinct from actual recovery and deletion authority.
     * Re-create the expected identity; never persist an unrelated response. */
    void observeVersion(PublicKey device,HandsetListArchiveEnvelope.Signer signer,long now,
                        byte[] authenticatedResponse)throws IOException,GeneralSecurityException {
        HandsetArchiveRequest.Request expected=reconcile(device,signer,now);
        String version=HandsetArchiveResponse.observedVersion(expected,authenticatedResponse);
        byte[] observed=bytes(ascii(identity(expected))+"\n"+version);
        Path p=dir.resolve("observed.record");
        if(Files.exists(p,LinkOption.NOFOLLOW_LINKS)){
            require(Arrays.equals(bounded(p),observed),"archive-version-conflict");
            return;
        }
        writeNew(p,observed);
    }

    // The orchestrator uses this exact sealed identity only under the lifecycle monitor.
    HandsetListArchiveEnvelope.Envelope sealedEnvelope(PublicKey device)throws IOException,GeneralSecurityException{
        return load(device);
    }

    /** Only the independently signed proof may later authorize cleanup;
     * a recorded transport version can only construct a recovery request. */
    HandsetArchiveRequest.Request recoveryRequest(PublicKey device,HandsetListArchiveEnvelope.Signer signer,long now)
            throws IOException,GeneralSecurityException {
        HandsetArchiveRequest.Request expected=reconcile(device,signer,now);
        String prefix=ascii(identity(expected))+"\n";
        String observed=ascii(bounded(dir.resolve("observed.record")));
        require(observed.startsWith(prefix),"archive-version-identity");
        String version=observed.substring(prefix.length());
        return HandsetArchiveRequest.restoreProof(load(device),device,signer,now,version);
    }
    /**
     * Called only by the non-network cleanup transaction after a durable
     * REMOVED result. The original exact gzip is gone, independent signed
     * proof is durable, and the cipher has been reverified. A failure or
     * interruption preserves all receipt/attempt evidence; do not retry
     * removal automatically from an ambiguous state.
     */
    void finishAfterCleanup(Path lists,PublicKey device,PublicKey receiptPin,
                HandsetArchiveResponse.Proof proof,long now,HandsetArchiveCleanup.Outcome outcome)
            throws IOException,GeneralSecurityException{
        checkDirectory();
        require(outcome==HandsetArchiveCleanup.Outcome.REMOVED,"archive-cleanup-not-durable");
        require(!Files.exists(lists.resolve("morning-list-confirmed-"+batch+".json.gz"),LinkOption.NOFOLLOW_LINKS)
                &&!Files.exists(lists.resolve("morning-list-confirmed-"+batch+".json"),LinkOption.NOFOLLOW_LINKS),
                "archive-original-still-present");
        HandsetListArchiveEnvelope.Envelope env=load(device);
        require(proof!=null,"archive-staging-no-proof");
        byte[] manifest=HandsetListArchiveEnvelope.manifestBytes(env.manifest);
        byte[] receipt=HandsetListArchiveEnvelope.receiptBytes(proof.receipt);
        require(HandsetListArchiveEnvelope.keyId(receiptPin).equals(proof.receipt.get("receiptKeyId"))
                &&!HandsetListArchiveEnvelope.keyId(receiptPin).equals(env.manifest.get("deviceKeyId"))
                &&!HandsetListArchiveEnvelope.keyId(receiptPin).equals(env.manifest.get("encryptionKeyId")),
                "archive-staging-receipt-key");
        Signature verifier=Signature.getInstance("SHA256withRSA");
        verifier.initVerify(receiptPin);verifier.update(receipt);
        require(verifier.verify(unb64(proof.signature)),"archive-staging-receipt-signature");
        String manifestSha=hex(MessageDigest.getInstance("SHA-256").digest(manifest));
        require(manifestSha.equals(proof.receipt.get("manifestSha256")),"archive-staging-manifest");
        for(String key:new String[]{"sourceSha256","sourceBytes","gzipSha256","gzipBytes","ciphertextSha256","ciphertextBytes","encryptionKeyId"})
            require(Objects.equals(String.valueOf(env.manifest.get(key)),String.valueOf(proof.receipt.get(key))),
                    "archive-staging-receipt-binding");
        long at=((Number)proof.receipt.get("restoreAtMs")).longValue();
        require(at<=now&&now-at<=600_000L,"archive-staging-receipt-stale");
        String observed=ascii(bounded(dir.resolve("observed.record")));
        String expected=RECORD+"\n"+manifestSha+"\n"+proof.receipt.get("objectKey")+"\n"
                +env.manifest.get("ciphertextBytes")+"\n"+proof.receipt.get("objectVersion");
        require(observed.equals(expected),"archive-staging-version-conflict");
        byte[] evidence=bytes(String.join("\n","bob-handset-cleanup-evidence-v1",b64(manifest),
                env.signature,b64(receipt),proof.signature));
        Path catalog=lists.resolve("morning-list-external-receipts");
        Path receiptFile=catalog.resolve(hex(MessageDigest.getInstance("SHA-256").digest(evidence))+".receipt");
        require(Files.isDirectory(catalog,LinkOption.NOFOLLOW_LINKS)&&Files.isRegularFile(receiptFile,LinkOption.NOFOLLOW_LINKS)
                &&Files.size(receiptFile)==evidence.length&&MessageDigest.isEqual(Files.readAllBytes(receiptFile),evidence),
                "archive-staging-durable-receipt-missing");
        try(FileChannel f=FileChannel.open(receiptFile,StandardOpenOption.WRITE,LinkOption.NOFOLLOW_LINKS)){f.force(true);}
        forceDirectory(catalog);forceDirectory(lists);
        // Only our own cipher duplicate. No wildcard, no external data, no
        // other local archive or journal removal.
        Files.delete(ciphertext());forceDirectory(dir);
        writeNew(dir.resolve("staging.removed"),bytes(RECORD+"\n"+env.manifest.get("ciphertextSha256")));
    }
}
