package ch.bob.degirocompanion;

import java.io.*;
import java.nio.*;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.nio.file.attribute.BasicFileAttributes;
import java.security.*;
import java.util.*;
import java.util.function.LongSupplier;
import java.util.regex.Pattern;

/**
 * Final local cleanup transaction, reference only. NOT called by the app.
 * The actual owner runtime must supply an authenticated protection/activation
 * snapshot and use the SAME lifecycle lock for ALL capture/archive/compaction
 * mutations. No network call, no cleanup scheduler, no bypass switch here.
 */
final class HandsetArchiveCleanup {
    private static final long LIMIT_GZIP=4L*1024*1024, LIMIT_RAW=8L*1024*1024, MAX_GATE_AGE=120_000L;
    private static final Pattern VERSION=Pattern.compile("[A-Za-z0-9_-]{1,128}");
    enum Outcome { RETAINED, REMOVED, REMOVAL_DURABILITY_UNKNOWN }
    static final class Gate {
        final HandsetArchiveCandidatePolicy.Protection protection;
        final long validUntil;
        // These must come from a protected, authenticated, independently
        // validated activation record. Never a request/UI flag or a CI pass.
        final boolean deviceAccepted,keyEscrowVerified,providerLockVerified,
            accountBudgetVerified,immutableCatalogVerified,cleanupEnabled;
        Gate(HandsetArchiveCandidatePolicy.Protection protection,long validUntil,boolean deviceAccepted,
             boolean keyEscrowVerified,boolean providerLockVerified,boolean accountBudgetVerified,
             boolean immutableCatalogVerified,boolean cleanupEnabled){
            this.protection=protection;this.validUntil=validUntil;this.deviceAccepted=deviceAccepted;
            this.keyEscrowVerified=keyEscrowVerified;this.providerLockVerified=providerLockVerified;
            this.accountBudgetVerified=accountBudgetVerified;this.immutableCatalogVerified=immutableCatalogVerified;
            this.cleanupEnabled=cleanupEnabled;
        }
        boolean valid(long now){
            return protection!=null&&protection.valid(now)&&validUntil>=now&&validUntil-now<=MAX_GATE_AGE
                &&deviceAccepted&&keyEscrowVerified&&providerLockVerified&&accountBudgetVerified
                &&immutableCatalogVerified&&cleanupEnabled;
        }
    }
    interface TrustedState { Gate current() throws IOException,GeneralSecurityException; }
    private static final class FileIdentity {
        final Object key; final long size,mtime;
        FileIdentity(Path p) throws IOException, GeneralSecurityException {
            BasicFileAttributes a=Files.readAttributes(p,BasicFileAttributes.class,LinkOption.NOFOLLOW_LINKS);
            require(a.isRegularFile()&&a.fileKey()!=null&&a.size()>0,"unknown-file-identity");
            key=a.fileKey();size=a.size();mtime=a.lastModifiedTime().toMillis();
        }
        boolean same(FileIdentity b){return key.equals(b.key)&&size==b.size&&mtime==b.mtime;}
    }

    /**
     * On any absent, stale or ambiguous evidence, leave compressed original.
     * Delete only the exact confirmed .json.gz selected anew under the lock.
     * The durable receipt journal is forced BEFORE unlink. It names the
     * immutable provider object and holds the signed canonical recovery metadata
     * even if the app crashes after deleting the redundant local gzip.
     */
    static Outcome removeOne(Path privateDirectory,Object lifecycleLock,TrustedState state,
                             Map<String,Object> inputManifest,String manifestSignature,
                             Map<String,Object> inputReceipt,String receiptSignature,
                             PublicKey devicePublic,PublicKey receiptPublic,String independentlyObservedVersion,
                             LongSupplier clock) throws IOException,GeneralSecurityException {
        require(lifecycleLock!=null&&state!=null&&clock!=null,"missing-trusted-lifecycle");
        require(inputManifest!=null&&inputReceipt!=null,"missing-proof");
        // Primitive validated manifest fields, copied to avoid mutation by caller.
        Map<String,Object> manifest=Collections.unmodifiableMap(new LinkedHashMap<>(inputManifest));
        Map<String,Object> receipt=Collections.unmodifiableMap(new LinkedHashMap<>(inputReceipt));
        byte[] manifestBytes=HandsetListArchiveEnvelope.manifestBytes(manifest);
        byte[] receiptBytes=HandsetListArchiveEnvelope.receiptBytes(receipt);
        require(HandsetListArchiveEnvelope.keyId(devicePublic).equals(manifest.get("deviceKeyId")),"wrong-device-pin");
        verify(devicePublic,manifestBytes,manifestSignature);
        require(independentlyObservedVersion!=null&&VERSION.matcher(independentlyObservedVersion).matches(),"unknown-provider-version");
        require(((Number)manifest.get("gzipBytes")).longValue()<=LIMIT_GZIP&&
            ((Number)manifest.get("sourceBytes")).longValue()<=LIMIT_RAW,"unsupported-live-recovery-size");
        String batch=(String)manifest.get("batchId");
        synchronized(lifecycleLock){
            long now=clock.getAsLong();Gate gate=state.current();
            if(gate==null||!gate.valid(now))return Outcome.RETAINED;
            Optional<Path> selected=HandsetArchiveCandidatePolicy.candidate(privateDirectory,batch,gate.protection,now);
            if(!selected.isPresent())return Outcome.RETAINED;
            Path path=selected.get();FileIdentity original=new FileIdentity(path);
            // Re-read and hash exact gzip + original bytes through EOF/CRC in
            // this transaction. A server list import ACK cannot pass this gate.
            require(HandsetListArchiveEnvelope.verifyRestore(path,manifest,receipt,receiptSignature,
                  receiptPublic,independentlyObservedVersion,now),"restore-unverified");
            require(original.same(new FileIdentity(path)),"archive-changed");
            // Receipt bytes are small; record the originals without reconstructing JSON.
            byte[] journal=journal(manifestBytes,manifestSignature,receiptBytes,receiptSignature);
            persistJournal(privateDirectory,journal);
            // Recheck the fresh owner snapshot, retention decision, file identity
            // and receipt expiry immediately before deletion. No network or
            // asynchronous callback that can mutate the private directory here.
            long finalNow=clock.getAsLong();Gate again=state.current();
            if(again==null||!again.valid(finalNow))return Outcome.RETAINED;
            Optional<Path> finalPath=HandsetArchiveCandidatePolicy.candidate(privateDirectory,batch,again.protection,finalNow);
            if(!finalPath.isPresent()||!path.equals(finalPath.get()))return Outcome.RETAINED;
            long at=((Number)receipt.get("restoreAtMs")).longValue();
            require(finalNow>=at&&finalNow-at<=600_000L,"receipt-expired");
            require(original.same(new FileIdentity(path)),"archive-changed");
            // Exactly one verified gzip, no directory traversal or wildcard.
            Files.delete(path);
            try{forceDirectory(privateDirectory);return Outcome.REMOVED;}
            catch(IOException|RuntimeException e){return Outcome.REMOVAL_DURABILITY_UNKNOWN;}
        }
    }
    private static void verify(PublicKey key,byte[] payload,String value) throws GeneralSecurityException {
        require(value!=null&&value.length()<=2048&&value.matches("[A-Za-z0-9_-]+"),"bad-manifest-signature");
        byte[] bytes;
        try{bytes=Base64.getUrlDecoder().decode(value);}catch(IllegalArgumentException e){throw new GeneralSecurityException("bad-manifest-signature");}
        require(bytes.length<=1024&&Base64.getUrlEncoder().withoutPadding().encodeToString(bytes).equals(value),"bad-manifest-signature");
        Signature s=Signature.getInstance("SHA256withRSA");s.initVerify(key);s.update(payload);require(s.verify(bytes),"bad-manifest-signature");
    }
    private static byte[] journal(byte[] manifest,String manifestSignature,byte[] receipt,String receiptSignature) throws GeneralSecurityException {
        Base64.Encoder enc=Base64.getUrlEncoder().withoutPadding();
        byte[] bytes=String.join("\n","bob-handset-cleanup-evidence-v1",enc.encodeToString(manifest),
            manifestSignature,enc.encodeToString(receipt),receiptSignature).getBytes(StandardCharsets.US_ASCII);
        require(bytes.length<=16384,"journal-size");return bytes;
    }
    private static void persistJournal(Path dir,byte[] bytes) throws IOException,GeneralSecurityException {
        Path catalog=dir.resolve("morning-list-external-receipts");
        if(!Files.exists(catalog,LinkOption.NOFOLLOW_LINKS))Files.createDirectory(catalog);
        require(Files.isDirectory(catalog,LinkOption.NOFOLLOW_LINKS),"unsafe-receipt-directory");
        String digest=hex(MessageDigest.getInstance("SHA-256").digest(bytes));
        Path p=catalog.resolve(digest+".receipt");
        if(!Files.exists(p,LinkOption.NOFOLLOW_LINKS)){
            try(FileChannel f=FileChannel.open(p,StandardOpenOption.CREATE_NEW,StandardOpenOption.WRITE,LinkOption.NOFOLLOW_LINKS)){
                ByteBuffer b=ByteBuffer.wrap(bytes);while(b.hasRemaining())f.write(b);f.force(true);
            }
        }
        require(Files.isRegularFile(p,LinkOption.NOFOLLOW_LINKS)&&Files.size(p)==bytes.length
            &&MessageDigest.isEqual(Files.readAllBytes(p),bytes),"durable-receipt-conflict");
        // Ensure existing matching journal after process restart is also durable.
        try(FileChannel f=FileChannel.open(p,StandardOpenOption.WRITE,LinkOption.NOFOLLOW_LINKS)){f.force(true);}
        forceDirectory(catalog);forceDirectory(dir);
    }
    private static void forceDirectory(Path dir) throws IOException {
        try(FileChannel d=FileChannel.open(dir,StandardOpenOption.READ,LinkOption.NOFOLLOW_LINKS)){d.force(true);}
    }
    private static String hex(byte[] b){
        StringBuilder s=new StringBuilder();for(byte x:b)s.append(Character.forDigit((x>>4)&15,16)).append(Character.forDigit(x&15,16));return s.toString();
    }
    private static void require(boolean ok,String code)throws GeneralSecurityException{if(!ok)throw new GeneralSecurityException(code);}
    private HandsetArchiveCleanup(){}
}
