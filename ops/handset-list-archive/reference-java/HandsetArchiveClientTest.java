package ch.bob.degirocompanion;

import java.nio.file.*;
import java.nio.file.attribute.FileTime;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.util.*;
import java.util.zip.GZIPOutputStream;
import java.io.OutputStream;

/** Synthetic reference test harness: all keys and archives are ephemeral. */
public final class HandsetArchiveClientTest {
    private static final long NOW=1_800_000_000_000L;
    private static String batch(char c){return String.valueOf(c).repeat(32);}
    private static void check(boolean x){if(!x)throw new AssertionError("candidate/request condition");}
    private static Path named(Path dir,char id){return dir.resolve("morning-list-confirmed-"+batch(id)+".json.gz");}
    private static void archive(Path p,long at)throws Exception{
        try(OutputStream out=new GZIPOutputStream(Files.newOutputStream(p))){
            out.write(("{\"batchId\":\""+p.getFileName().toString().substring(23,55)+"\",\"images\":[{\"png\":\"abc\"}]}").getBytes(StandardCharsets.UTF_8));
        }
        Files.setLastModifiedTime(p,FileTime.fromMillis(at));
    }
    private static HandsetArchiveCandidatePolicy.Protection protection(String active,Set<String> fallback,long at,boolean complete,boolean idle){
        return new HandsetArchiveCandidatePolicy.Protection(active,fallback,at,complete,idle);
    }
    private static boolean candidate(Path dir,char c,HandsetArchiveCandidatePolicy.Protection p)throws Exception{
        return HandsetArchiveCandidatePolicy.candidate(dir,batch(c),p,NOW).isPresent();
    }
    private static void fail(RunnableWithException fn)throws Exception{
        try{fn.run();}catch(GeneralSecurityException expected){return;}throw new AssertionError("expected security refusal");
    }
    interface RunnableWithException{void run()throws Exception;}
    public static void main(String[] args)throws Exception{
        Path dir=Paths.get(args[0]); for(int i=0;i<5;i++)archive(named(dir,(char)('a'+i)),NOW-i*100000);
        var okay=protection(batch('a'),Set.of(batch('b')),NOW-1000,true,true);
        check(!candidate(dir,'a',okay));check(!candidate(dir,'b',okay));check(!candidate(dir,'c',okay));
        check(candidate(dir,'d',okay));check(candidate(dir,'e',okay));
        check(!candidate(dir,'d',protection(batch('d'),Set.of(),NOW,true,true)));
        check(!candidate(dir,'d',protection(batch('a'),Set.of(batch('d')),NOW,true,true)));
        check(!candidate(dir,'d',protection(batch('a'),Set.of(),NOW-120001,true,true)));
        check(!candidate(dir,'d',protection(batch('a'),Set.of(),NOW,false,true)));
        check(!candidate(dir,'d',protection(batch('a'),null,NOW,true,true)));
        check(!candidate(dir,'d',protection(batch('a'),Set.of(),NOW,true,false)));
        Path pending=dir.resolve("morning-list-pending.json.new");
        Files.writeString(pending,"pending");check(!candidate(dir,'d',okay));Files.delete(pending);
        Path legacy=dir.resolve("morning-list-received-"+batch('d')+".json.gz");
        archive(legacy,NOW-300000);check(!candidate(dir,'d',okay));Files.delete(legacy);
        Path raw=dir.resolve("morning-list-confirmed-"+batch('d')+".json");
        Files.writeString(raw,"raw");Files.setLastModifiedTime(raw,FileTime.fromMillis(NOW-300000));
        check(!candidate(dir,'d',okay));Files.delete(raw);
        Files.setLastModifiedTime(named(dir,'d'),FileTime.fromMillis(NOW-200000));
        check(!candidate(dir,'d',okay));Files.setLastModifiedTime(named(dir,'d'),FileTime.fromMillis(NOW-300000));
        Files.setLastModifiedTime(named(dir,'a'),FileTime.fromMillis(NOW+1));check(!candidate(dir,'d',okay));
        Files.setLastModifiedTime(named(dir,'a'),FileTime.fromMillis(NOW));
        KeyPairGenerator k=KeyPairGenerator.getInstance("RSA");k.initialize(2048);
        KeyPair device=k.generateKeyPair(), recovery=k.generateKeyPair();
        HandsetListArchiveEnvelope.Signer signer=bytes->{Signature s=Signature.getInstance("SHA256withRSA");s.initSign(device.getPrivate());s.update(bytes);return s.sign();};
        Path cipher=dir.resolve("cipher.bin");
        var envelope=HandsetArchiveCandidatePolicy.prepare(dir,batch('d'),okay,NOW,recovery.getPublic(),device.getPublic(),signer,cipher);
        var request=HandsetArchiveRequest.deviceForTest("/v1/archive",envelope,device.getPublic(),signer,NOW,batch('f'));
        var status=HandsetArchiveRequest.deviceForTest("/v1/status",envelope,device.getPublic(),signer,NOW,batch('a'));
        check(request.ciphertextBytes==Files.size(cipher));
        check(!request.headers.get("X-Bob-Request-Signature").equals(status.headers.get("X-Bob-Request-Signature")));
        fail(()->HandsetArchiveRequest.deviceForTest("/v1/recover",envelope,device.getPublic(),signer,NOW,batch('f')));
        fail(()->HandsetArchiveRequest.deviceForTest("/v1/archive",envelope,recovery.getPublic(),signer,NOW,batch('f')));
        Map<String,Object> ack=new HashMap<>();
        ack.put("manifestSha256",request.manifestSha);ack.put("objectKey",request.objectKey);
        ack.put("objectVersion","synthetic-version");ack.put("externalRestoreVerified",false);ack.put("deletionPermitted",false);
        check("synthetic-version".equals(request.observedVersion(ack)));
        var proof=HandsetArchiveRequest.restoreProofForTest(envelope,device.getPublic(),signer,NOW,request.observedVersion(ack),batch('b'));
        check("synthetic-version".equals(proof.headers.get("X-Bob-Object-Version")));
        fail(()->proof.observedVersion(ack));
        fail(()->HandsetArchiveRequest.restoreProofForTest(envelope,device.getPublic(),signer,NOW,"bad version",batch('b')));
        ack.put("deletionPermitted",true);fail(()->request.observedVersion(ack));
        ack.put("deletionPermitted",false);ack.put("objectVersion","bad version");fail(()->request.observedVersion(ack));
        Files.write(dir.resolve("device-public.der"),device.getPublic().getEncoded());
        List<String> rows=new ArrayList<>();request.headers.forEach((key,value)->rows.add(key+":"+value));
        Files.write(dir.resolve("request.headers"),rows,StandardCharsets.UTF_8);
        rows.clear();proof.headers.forEach((key,value)->rows.add(key+":"+value));
        Files.write(dir.resolve("restore.headers"),rows,StandardCharsets.UTF_8);
        check(Files.exists(named(dir,'d'))); // no local deletion path
    }
}
