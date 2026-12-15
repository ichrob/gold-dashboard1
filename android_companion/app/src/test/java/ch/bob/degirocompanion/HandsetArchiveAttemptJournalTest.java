package ch.bob.degirocompanion;

import org.junit.Test;
import static org.junit.Assert.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.nio.file.attribute.FileTime;
import java.security.*;
import java.util.*;
import java.util.zip.GZIPOutputStream;

public class HandsetArchiveAttemptJournalTest {
    private static final long NOW=1_800_000_000_000L;
    private static final String OLD="00000000000000000000000000000001";
    private static final String ACTIVE="00000000000000000000000000000004";
    interface Checked { void run() throws Exception; }
    private static void rejected(Checked f)throws Exception {
        try { f.run();fail("unexpected approval"); }
        catch(GeneralSecurityException|IOException expected){}
    }
    private static class Fixture implements AutoCloseable {
        final Path base=Files.createTempDirectory("journal-test");
        final Path lists=Files.createDirectory(base.resolve("lists"));
        final Path root=Files.createDirectory(base.resolve("staging"));
        final Object lock=new Object();
        final Path original=lists.resolve("morning-list-confirmed-"+OLD+".json.gz");
        final KeyPair encryption,device;
        final HandsetListArchiveEnvelope.Signer signer;
        final HandsetArchiveCandidatePolicy.Protection allowed=
                new HandsetArchiveCandidatePolicy.Protection(ACTIVE,Collections.emptySet(),NOW,true,true);
        final HandsetArchiveCandidatePolicy.Protection protectedOld=
                new HandsetArchiveCandidatePolicy.Protection(ACTIVE,Collections.singleton(OLD),NOW,true,true);
        final byte[] exact;
        Fixture()throws Exception {
            KeyPairGenerator g=KeyPairGenerator.getInstance("RSA");g.initialize(2048);
            encryption=g.generateKeyPair();device=g.generateKeyPair();
            signer=b->{Signature s=Signature.getInstance("SHA256withRSA");s.initSign(device.getPrivate());s.update(b);return s.sign();};
            for(int n=1;n<=4;n++){
                String batch=String.format(Locale.ROOT,"%032x",n);
                Path p=lists.resolve("morning-list-confirmed-"+batch+".json.gz");
                try(GZIPOutputStream out=new GZIPOutputStream(Files.newOutputStream(p))){
                    out.write(("{\"batchId\":\""+batch+"\",\"image\":\"AAEC/w==\",\"rows\":[42]}").getBytes(StandardCharsets.UTF_8));
                }
                Files.setLastModifiedTime(p,FileTime.fromMillis(NOW-4000+n*1000));
            }
            exact=Files.readAllBytes(original);
        }
        HandsetArchiveAttemptJournal open()throws Exception{return new HandsetArchiveAttemptJournal(root,OLD,lock);}
        void stage(HandsetArchiveAttemptJournal j)throws Exception{
            j.stage(lists,allowed,NOW,encryption.getPublic(),device.getPublic(),signer);
        }
        HandsetArchiveRequest.Request begin(HandsetArchiveAttemptJournal j)throws Exception{
            return j.beginUpload(lists,allowed,device.getPublic(),signer,NOW);
        }
        HandsetArchiveRequest.Request status(HandsetArchiveAttemptJournal j)throws Exception{
            return j.reconcile(device.getPublic(),signer,NOW+1);
        }
        void originalUnchanged()throws Exception{
            assertArrayEquals(exact,Files.readAllBytes(original));
            try(java.util.stream.Stream<Path> s=Files.list(lists)){assertEquals(4,s.count());}
        }
        @Override public void close()throws IOException{
            try(java.util.stream.Stream<Path> s=Files.walk(base)){
                for(Path p:(Iterable<Path>)s.sorted(Comparator.reverseOrder())::iterator)Files.deleteIfExists(p);
            }
        }
    }
    private static Map<String,Object> response(HandsetArchiveRequest.Request r,String version){
        Map<String,Object> m=new LinkedHashMap<>();
        m.put("manifestSha256",r.manifestSha);m.put("objectKey",r.objectKey);m.put("objectVersion",version);
        m.put("externalRestoreVerified",false);m.put("deletionPermitted",false);return m;
    }

    private static byte[] wire(Map<String,Object> response){
        StringJoiner join=new StringJoiner(",","{","}");
        response.forEach((key,value)->join.add("\""+key+"\":"+(value instanceof String?"\""+value+"\"":value.toString())));
        return join.toString().getBytes(StandardCharsets.US_ASCII);
    }

    @Test public void restartAfterIntentUsesOnlyExactStatusThenVersionBoundRecovery()throws Exception{
        try(Fixture f=new Fixture()){
            HandsetArchiveAttemptJournal j=f.open();
            rejected(()->f.stage(j)); // actual shared lock mandatory
            synchronized(f.lock){
                f.stage(j);
                rejected(()->f.stage(f.open()));
                rejected(()->f.status(f.open())); // not attempted yet
                rejected(()->j.beginUpload(f.lists,f.protectedOld,f.device.getPublic(),f.signer,NOW));
                HandsetArchiveRequest.Request upload=f.begin(j);
                assertEquals("/v1/archive",upload.path);
                HandsetArchiveAttemptJournal resumed=f.open(); // process restart: original response unknown
                rejected(()->f.begin(resumed));
                HandsetArchiveRequest.Request status=f.status(resumed);
                assertEquals("/v1/status",status.path);
                assertEquals(upload.manifestSha,status.manifestSha);assertEquals(upload.objectKey,status.objectKey);
                assertEquals(upload.headers.get("X-Bob-Manifest"),status.headers.get("X-Bob-Manifest"));
                assertNotEquals(upload.headers.get("X-Bob-Request-Nonce"),status.headers.get("X-Bob-Request-Nonce"));
                rejected(()->resumed.recoveryRequest(f.device.getPublic(),f.signer,NOW+1));
                Map<String,Object> misleading=response(status,"v1");misleading.put("deletionPermitted",true);
                rejected(()->resumed.observeVersion(f.device.getPublic(),f.signer,NOW+1,wire(misleading)));
                Map<String,Object> wrong=response(status,"v1");wrong.put("objectKey","other");
                rejected(()->resumed.observeVersion(f.device.getPublic(),f.signer,NOW+1,wire(wrong)));
                String duplicate=new String(wire(response(status,"provider-version")),StandardCharsets.US_ASCII)
                    .replace("\"deletionPermitted\":false","\"deletionPermitted\":false,\"deletionPermitted\":false");
                rejected(()->resumed.observeVersion(f.device.getPublic(),f.signer,NOW+1,duplicate.getBytes(StandardCharsets.US_ASCII)));
                resumed.observeVersion(f.device.getPublic(),f.signer,NOW+1,wire(response(status,"provider-version")));
                resumed.observeVersion(f.device.getPublic(),f.signer,NOW+1,wire(response(status,"provider-version")));
                rejected(()->resumed.observeVersion(f.device.getPublic(),f.signer,NOW+1,wire(response(status,"different-version"))));
                HandsetArchiveRequest.Request restore=f.open().recoveryRequest(f.device.getPublic(),f.signer,NOW+2);
                assertEquals("/v1/restore-proof",restore.path);
                assertEquals("provider-version",restore.headers.get("X-Bob-Object-Version"));assertEquals(upload.manifestSha,restore.manifestSha);
                f.originalUnchanged();
            }
        }
    }

    @Test public void tornIntentNeverResealsOrResends()throws Exception{
        try(Fixture f=new Fixture()){
            synchronized(f.lock){
                HandsetArchiveAttemptJournal j=f.open();f.stage(j);
                Files.write(f.root.resolve(OLD).resolve("upload.intent"),new byte[]{1},StandardOpenOption.CREATE_NEW);
                rejected(()->f.begin(f.open()));rejected(()->f.status(f.open()));rejected(()->f.stage(f.open()));
                f.originalUnchanged();
            }
        }
    }

    @Test public void incompleteStageAndTamperedCipherRetainSource()throws Exception{
        try(Fixture f=new Fixture()){
            synchronized(f.lock){
                Files.createDirectory(f.root.resolve(OLD));
                rejected(()->f.stage(f.open()));rejected(()->f.begin(f.open()));f.originalUnchanged();
            }
        }
        try(Fixture f=new Fixture()){
            synchronized(f.lock){
                HandsetArchiveAttemptJournal j=f.open();f.stage(j);f.begin(j);
                byte[] cipher=Files.readAllBytes(j.ciphertext());cipher[0]^=1;Files.write(j.ciphertext(),cipher);
                rejected(()->f.status(f.open()));rejected(()->f.begin(f.open()));f.originalUnchanged();
            }
        }
    }

    @Test public void changedSourceAndWrongIdentityCannotBeginUpload()throws Exception{
        try(Fixture f=new Fixture()){
            synchronized(f.lock){
                HandsetArchiveAttemptJournal j=f.open();f.stage(j);
                rejected(()->j.beginUpload(f.lists,f.allowed,f.encryption.getPublic(),f.signer,NOW));
                byte[] bad=f.exact.clone();bad[0]^=1;Files.write(f.original,bad);
                Files.setLastModifiedTime(f.original,FileTime.fromMillis(NOW-3000));
                rejected(()->f.begin(j));assertArrayEquals(bad,Files.readAllBytes(f.original));
                Files.write(f.original,f.exact);Files.setLastModifiedTime(f.original,FileTime.fromMillis(NOW-3000));
                f.originalUnchanged();
            }
        }
    }
}