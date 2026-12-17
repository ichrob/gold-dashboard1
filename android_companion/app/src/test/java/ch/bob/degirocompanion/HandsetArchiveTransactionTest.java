package ch.bob.degirocompanion;

import org.junit.Test;
import static org.junit.Assert.*;
import java.io.*;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.nio.file.attribute.FileTime;
import java.security.*;
import java.security.spec.MGF1ParameterSpec;
import java.util.*;
import java.util.zip.*;
import javax.crypto.*;
import javax.crypto.spec.*;

public class HandsetArchiveTransactionTest {
    static final String OLD="00000000000000000000000000000001",SECOND="00000000000000000000000000000002";
    static final long NOW=1_800_000_000_000L;
    static final URI ORIGIN=URI.create("https://archive.invalid");
    static final String VERSION="provider-version";
    interface Checked{void run()throws Exception;}
    static void reject(Checked c)throws Exception{
        try{c.run();fail("unsafe transaction accepted");}
        catch(GeneralSecurityException|IOException expected){}
    }
    static String sha(byte[] b)throws Exception {
        StringBuilder s=new StringBuilder();for(byte x:MessageDigest.getInstance("SHA-256").digest(b))
            s.append(Character.forDigit((x>>4)&15,16)).append(Character.forDigit(x&15,16));return s.toString();
    }
    static byte[] ascii(String s){return s.getBytes(StandardCharsets.US_ASCII);}
    static String json(Map<String,Object> m){
        StringJoiner j=new StringJoiner(",","{","}");
        m.forEach((k,v)->j.add("\""+k+"\":"+(v instanceof String?"\""+v+"\"":v)));return j.toString();
    }
    static class Fixture implements AutoCloseable {
        final Path lists=Files.createTempDirectory("archive-transaction");
        final HandsetArchiveOwnerGrantTest.Fixture keys=new HandsetArchiveOwnerGrantTest.Fixture();
        final Path original=lists.resolve("morning-list-confirmed-"+OLD+".json.gz");
        final byte[] exact,raw;
        final HandsetArchiveTransaction transaction;
        byte[] remote;String storedManifest,storedSha,storedObject;
        int uploads,statuses,restores;
        long now=NOW,elapsed=10_000L;boolean idle=true;
        Fixture()throws Exception{
            for(int n=1;n<=5;n++){
                String batch=String.format(Locale.ROOT,"%032x",n);
                Path p=lists.resolve("morning-list-confirmed-"+batch+".json.gz");
                try(GZIPOutputStream out=new GZIPOutputStream(Files.newOutputStream(p))){
                    out.write(ascii("{\"batchId\":\""+batch+"\",\"images\":[\"AAEC/w==\"],\"metadata\":{\"row\":42}}"));
                }
                Files.setLastModifiedTime(p,FileTime.fromMillis(NOW-6000+n*1000));
            }
            exact=Files.readAllBytes(original);
            try(InputStream in=new GZIPInputStream(new ByteArrayInputStream(exact))){raw=in.readAllBytes();}
            HandsetListArchiveEnvelope.Signer signer=message->{
                Signature s=Signature.getInstance("SHA256withRSA");s.initSign(keys.device.getPrivate());s.update(message);return s.sign();
            };
            transaction=new HandsetArchiveTransaction(lists,ORIGIN,keys.owner.getPublic(),keys.device.getPublic(),keys.encryption.getPublic(),
                keys.receipt.getPublic(),signer,new HandsetArchiveTransaction.LocalState(){
                    public long now(){return now;}public long elapsed(){return elapsed;}public long installedVersion(){return 11756L;}
                    public boolean idle(){return idle;}
                },this::wire);
        }
        HandsetArchiveOwnerGrant.Grant grant(HandsetArchiveOwnerGrant.Action action,String batch)throws Exception{
            HandsetArchiveOwnerGrant.Challenge c=HandsetArchiveOwnerGrant.challenge(batch,action,now,elapsed);
            byte[] bytes=keys.bytes(keys.fields(c));
            return HandsetArchiveOwnerGrant.verify(c,bytes,keys.signature(bytes,keys.owner.getPrivate()),
                keys.owner.getPublic(),keys.device.getPublic(),keys.encryption.getPublic(),keys.receipt.getPublic(),
                ORIGIN,11756L,now,elapsed);
        }
        byte[] wire(URI origin,HandsetArchiveRequest.Request req,Path cipher)throws IOException,GeneralSecurityException {
            assertEquals(false,Thread.holdsLock(MorningListArchiveCompactor.lifecycleLock()));
            assertEquals(ORIGIN,origin);
            try{
                if("/v1/archive".equals(req.path)){
                    uploads++;remote=Files.readAllBytes(cipher);storedManifest=req.headers.get("X-Bob-Manifest");
                    storedSha=req.manifestSha;storedObject=req.objectKey;
                    assertEquals("bob-handset-list/v1/"+sha(remote),storedObject);
                    throw new IOException("synthetic timeout after immutable store");
                }
                assertEquals(null,cipher);assertEquals(storedManifest,req.headers.get("X-Bob-Manifest"));
                assertEquals(storedSha,req.manifestSha);assertEquals(storedObject,req.objectKey);
                if("/v1/status".equals(req.path)){
                    statuses++;
                    return ascii("{\"manifestSha256\":\""+storedSha+"\",\"objectKey\":\""+storedObject+
                        "\",\"objectVersion\":\""+VERSION+"\",\"externalRestoreVerified\":false,\"deletionPermitted\":false}");
                }
                assertEquals("/v1/restore-proof",req.path);restores++;
                assertEquals(VERSION,req.headers.get("X-Bob-Object-Version"));
                // Independent synthetic recipient: read only provider copy,
                // verify all fingerprints, unwrap/decrypt/GZIP, THEN sign.
                byte[] manifest=Base64.getUrlDecoder().decode(storedManifest);String[] f=new String(manifest,StandardCharsets.US_ASCII).split("\n",-1);
                assertEquals(storedSha,sha(manifest));assertEquals(12,f.length);
                assertEquals(f[9],sha(remote));assertEquals(Long.parseLong(f[10]),remote.length);
                Cipher unwrap=Cipher.getInstance("RSA/ECB/OAEPPadding");
                unwrap.init(Cipher.DECRYPT_MODE,keys.encryption.getPrivate(),
                    new OAEPParameterSpec("SHA-256","MGF1",MGF1ParameterSpec.SHA256,PSource.PSpecified.DEFAULT));
                byte[] aes=unwrap.doFinal(Base64.getUrlDecoder().decode(f[8]));
                Cipher decrypt=Cipher.getInstance("AES/GCM/NoPadding");
                decrypt.init(Cipher.DECRYPT_MODE,new SecretKeySpec(aes,"AES"),new GCMParameterSpec(128,Base64.getUrlDecoder().decode(f[7])));
                decrypt.updateAAD(ascii(String.join("\n",Arrays.copyOf(f,9))));
                byte[] gzip=decrypt.doFinal(remote);Arrays.fill(aes,(byte)0);
                assertArrayEquals(exact,gzip);assertEquals(f[4],sha(gzip));assertEquals(Long.parseLong(f[5]),gzip.length);
                byte[] restored;
                try(InputStream in=new GZIPInputStream(new ByteArrayInputStream(gzip))){restored=in.readAllBytes();}
                assertArrayEquals(raw,restored);assertEquals(f[2],sha(restored));assertEquals(Long.parseLong(f[3]),restored.length);
                Map<String,Object> r=new LinkedHashMap<>();
                r.put("version",HandsetListArchiveEnvelope.RECEIPT);r.put("manifestSha256",storedSha);r.put("objectKey",storedObject);
                r.put("objectVersion",VERSION);r.put("sourceSha256",f[2]);r.put("sourceBytes",Long.parseLong(f[3]));
                r.put("gzipSha256",f[4]);r.put("gzipBytes",Long.parseLong(f[5]));r.put("ciphertextSha256",f[9]);
                r.put("ciphertextBytes",Long.parseLong(f[10]));r.put("encryptionKeyId",f[6]);r.put("restoreAtMs",now);
                r.put("receiptKeyId",HandsetListArchiveEnvelope.keyId(keys.receipt.getPublic()));
                String sig=keys.signature(HandsetListArchiveEnvelope.receiptBytes(r),keys.receipt.getPrivate());
                return ascii("{\"receipt\":"+json(r)+",\"signature\":\""+sig+"\",\"externalRestoreVerified\":true,\"deletionPermitted\":false}");
            }catch(IOException|GeneralSecurityException e){throw e;}catch(Exception e){throw new GeneralSecurityException(e);}
        }
        Path cipher(){return lists.resolve("morning-list-external-attempts").resolve(OLD).resolve("archive.cipher");}
        @Override public void close()throws IOException{
            try(java.util.stream.Stream<Path> s=Files.walk(lists)){for(Path p:(Iterable<Path>)s.sorted(Comparator.reverseOrder())::iterator)Files.deleteIfExists(p);}
        }
    }
    @Test public void wrongOwnerPinCannotStageEvenWithMatchingOtherKeys()throws Exception{
        try(Fixture f=new Fixture()){
            var c=HandsetArchiveOwnerGrant.challenge(OLD,HandsetArchiveOwnerGrant.Action.STAGE,f.now,f.elapsed);
            String[] fields=f.keys.fields(c);fields[5]=HandsetListArchiveEnvelope.keyId(f.keys.other.getPublic());
            byte[] bytes=f.keys.bytes(fields);
            var grant=HandsetArchiveOwnerGrant.verify(c,bytes,f.keys.signature(bytes,f.keys.other.getPrivate()),
                f.keys.other.getPublic(),f.keys.device.getPublic(),f.keys.encryption.getPublic(),f.keys.receipt.getPublic(),
                ORIGIN,11756L,f.now,f.elapsed);
            reject(()->f.transaction.stage(OLD,grant));
            assertEquals(false,Files.exists(f.cipher()));
            assertArrayEquals(f.exact,Files.readAllBytes(f.original));
        }
    }
    @Test public void boundedFullPathWithTimeoutRestoreAndScopedStorageReclamation()throws Exception{
        try(Fixture f=new Fixture()){
            HandsetArchiveTransaction t=f.transaction;HandsetArchiveOwnerGrant.Action stage=HandsetArchiveOwnerGrant.Action.STAGE;
            reject(()->t.stage(OLD,null));assertEquals(false,Files.exists(f.cipher()));
            t.stage(OLD,f.grant(stage,OLD));assertEquals(true,Files.isRegularFile(f.cipher()));
            reject(()->t.stage(SECOND,f.grant(stage,SECOND))); // no second staging allocation
            HandsetArchiveOwnerGrant.Grant upload=f.grant(HandsetArchiveOwnerGrant.Action.UPLOAD,OLD);
            reject(()->t.upload(OLD,upload));assertEquals(1,f.uploads);
            reject(()->t.upload(OLD,upload));reject(()->t.upload(OLD,f.grant(HandsetArchiveOwnerGrant.Action.UPLOAD,OLD)));
            assertEquals(1,f.uploads);assertArrayEquals(f.exact,Files.readAllBytes(f.original));
            HandsetArchiveOwnerGrant.Grant status=f.grant(HandsetArchiveOwnerGrant.Action.STATUS,OLD);
            t.status(OLD,status);reject(()->t.status(OLD,status));assertEquals(1,f.statuses);
            HandsetArchiveTransaction.Recovery recovered=t.recover(OLD,f.grant(HandsetArchiveOwnerGrant.Action.RESTORE,OLD));
            assertEquals(1,f.restores);assertArrayEquals(f.exact,Files.readAllBytes(f.original));
            reject(()->t.cleanup(OLD,f.grant(HandsetArchiveOwnerGrant.Action.RESTORE,OLD),recovered));
            f.idle=false;
            reject(()->t.cleanup(OLD,f.grant(HandsetArchiveOwnerGrant.Action.CLEANUP,OLD),recovered));
            f.idle=true;assertEquals(true,Files.isRegularFile(f.cipher()));
            f.elapsed+=600_001L; // clock frozen, old recovery must still expire
            reject(()->t.cleanup(OLD,f.grant(HandsetArchiveOwnerGrant.Action.CLEANUP,OLD),recovered));
            assertArrayEquals(f.exact,Files.readAllBytes(f.original));
            HandsetArchiveTransaction.Recovery fresh=t.recover(OLD,f.grant(HandsetArchiveOwnerGrant.Action.RESTORE,OLD));
            assertEquals(HandsetArchiveTransaction.CleanupResult.REMOVED,
                t.cleanup(OLD,f.grant(HandsetArchiveOwnerGrant.Action.CLEANUP,OLD),fresh));
            assertEquals(false,Files.exists(f.original));assertEquals(false,Files.exists(f.cipher()));
            assertEquals(true,Files.isRegularFile(f.cipher().resolveSibling("staging.removed")));
            try(java.util.stream.Stream<Path> paths=Files.list(f.lists.resolve("morning-list-external-receipts"))){assertEquals(1,paths.count());}
            for(int n=2;n<=5;n++)assertEquals(true,Files.isRegularFile(f.lists.resolve(String.format(Locale.ROOT,"morning-list-confirmed-%032x.json.gz",n))));
            // The remote provider copy and receipt remain.
            assertEquals(f.storedObject,"bob-handset-list/v1/"+sha(f.remote));
            // Once the exact completion marker exists, another eligible older
            // list may stage; the confirmed original still remains untouched.
            t.stage(SECOND,f.grant(stage,SECOND));
            assertEquals(true,Files.isRegularFile(f.lists.resolve("morning-list-external-attempts")
                    .resolve(SECOND).resolve("archive.cipher")));
            assertEquals(true,Files.isRegularFile(f.lists.resolve("morning-list-confirmed-"+SECOND+".json.gz")));
        }
    }
}

