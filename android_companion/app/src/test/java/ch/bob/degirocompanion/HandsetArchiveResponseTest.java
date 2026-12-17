package ch.bob.degirocompanion;

import org.junit.Test;
import static org.junit.Assert.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.util.*;

public class HandsetArchiveResponseTest {
    static final String HASH=String.join("",Collections.nCopies(64,"a"));
    static final String CIPHER=String.join("",Collections.nCopies(64,"b"));
    static final String KEY="bob-handset-list/v1/"+CIPHER;
    static final long NOW=1_800_000_000_000L;
    interface Checked {void run()throws Exception;}
    static byte[] ascii(String s){return s.getBytes(StandardCharsets.US_ASCII);}
    static void reject(Checked c)throws Exception {
        try{c.run();fail("invalid wire response accepted");}catch(GeneralSecurityException expected){}
    }
    static HandsetArchiveRequest.Request request(String path){
        return new HandsetArchiveRequest.Request(path,HASH,KEY,27,
            "/v1/restore-proof".equals(path)?Collections.singletonMap("X-Bob-Object-Version","r2-version"):Collections.emptyMap());
    }
    static String status(){
        return "{\"manifestSha256\":\""+HASH+"\",\"objectKey\":\""+KEY+
            "\",\"objectVersion\":\"r2-version\",\"externalRestoreVerified\":false,\"deletionPermitted\":false}";
    }
    @Test public void exactStatusAndNoDuplicateOrCoercedFields()throws Exception {
        HandsetArchiveRequest.Request r=request("/v1/status");
        String valid=status();
        assertEquals("r2-version",HandsetArchiveResponse.observedVersion(r,ascii(" \r\n"+valid+"\t")));
        assertEquals("r2-version",HandsetArchiveResponse.observedVersion(request("/v1/archive"),ascii(valid)));
        reject(()->HandsetArchiveResponse.observedVersion(request("/v1/restore-proof"),ascii(valid)));
        for(String bad:new String[]{
            valid.replace("\"deletionPermitted\":false","\"deletionPermitted\":false,\"deletionPermitted\":false"),
            valid.replace("\"deletionPermitted\":false","\"deletionPermitted\":true,\"deletionPermitted\":false"),
            valid.replace("deletionPermitted","deletion"+"\\"+"u0050ermitted"),
            valid.replace("\"deletionPermitted\":false","\"deletionPermitted\":\"false\""),
            valid.replace("externalRestoreVerified\":false","externalRestoreVerified\":true"),
            valid.replace(KEY,"bob-handset-list/v1/other"),
            valid.replace(HASH,CIPHER),
            valid.replace("r2-version",""),
            valid.replace("r2-version","r2 version"),
            valid.replace("\"r2-version\"","null"),
            valid.replace("\"r2-version\"","[]"),
            valid.substring(0,valid.length()-1)+",}",
            valid+"{}",
            valid.replace("\"manifestSha256\":\""+HASH+"\",",""),
            valid.substring(0,valid.length()-1)+",\"extra\":false}",
            valid.replace("\"r2-version\"","{\"nested\":{\"more\":false}}")
        })reject(()->HandsetArchiveResponse.observedVersion(r,ascii(bad)));
        reject(()->HandsetArchiveResponse.observedVersion(r,new byte[0]));
        reject(()->HandsetArchiveResponse.observedVersion(r,new byte[32769]));
        byte[] corrupted=ascii(valid);corrupted[2]=(byte)0xc0;
        reject(()->HandsetArchiveResponse.observedVersion(r,corrupted));
    }
    static String json(Map<String,Object> m){
        StringJoiner j=new StringJoiner(",","{","}");
        m.forEach((k,v)->j.add("\""+k+"\":"+(v instanceof String?"\""+v+"\"":v)));
        return j.toString();
    }
    static Map<String,Object> receipt(PublicKey p)throws Exception {
        Map<String,Object> m=new LinkedHashMap<>();
        m.put("version",HandsetListArchiveEnvelope.RECEIPT);m.put("manifestSha256",HASH);m.put("objectKey",KEY);
        m.put("objectVersion","r2-version");m.put("sourceSha256",HASH);m.put("sourceBytes",20L);
        m.put("gzipSha256",HASH);m.put("gzipBytes",11L);m.put("ciphertextSha256",CIPHER);
        m.put("ciphertextBytes",27L);m.put("encryptionKeyId",HASH);m.put("restoreAtMs",NOW);
        m.put("receiptKeyId",HandsetListArchiveEnvelope.keyId(p));return m;
    }
    static String signed(Map<String,Object> receipt,PrivateKey key)throws Exception{
        Signature signer=Signature.getInstance("SHA256withRSA");signer.initSign(key);
        signer.update(HandsetListArchiveEnvelope.receiptBytes(receipt));
        String sig=Base64.getUrlEncoder().withoutPadding().encodeToString(signer.sign());
        return "{\"receipt\":"+json(receipt)+",\"signature\":\""+sig+
            "\",\"externalRestoreVerified\":true,\"deletionPermitted\":false}";
    }
    @Test public void signedRecoveryIsExactlyBoundAndNeverDeletionAuthority()throws Exception {
        KeyPairGenerator g=KeyPairGenerator.getInstance("RSA");g.initialize(2048);
        KeyPair kp=g.generateKeyPair(),other=g.generateKeyPair();
        HandsetArchiveRequest.Request r=request("/v1/restore-proof");
        Map<String,Object> m=receipt(kp.getPublic());
        String valid=signed(m,kp.getPrivate());
        HandsetArchiveResponse.Proof p=HandsetArchiveResponse.recoveryProof(r,ascii(valid),kp.getPublic(),NOW+1);
        assertEquals(m,p.receipt);assertEquals("r2-version",p.receipt.get("objectVersion"));
        try{p.receipt.put("objectVersion","replacement");fail();}catch(UnsupportedOperationException expected){}
        reject(()->HandsetArchiveResponse.recoveryProof(r,ascii(valid),other.getPublic(),NOW+1));
        reject(()->HandsetArchiveResponse.recoveryProof(r,ascii(valid),kp.getPublic(),NOW-1));
        reject(()->HandsetArchiveResponse.recoveryProof(r,ascii(valid),kp.getPublic(),NOW+600001));
        reject(()->HandsetArchiveResponse.recoveryProof(request("/v1/status"),ascii(valid),kp.getPublic(),NOW+1));
        for(String bad:new String[]{
            valid.replace("\"gzipBytes\":11","\"gzipBytes\":11,\"gzipBytes\":11"),
            valid.replace("\"gzipBytes\":11","\"gzipBytes\":12,\"gzipBytes\":11"),
            valid.replace("\"gzipBytes\":11","\"gzipBytes\":11.0"),
            valid.replace("\"gzipBytes\":11","\"gzipBytes\":011"),
            valid.replace("\"gzipBytes\":11","\"gzipBytes\":1e1"),
            valid.replace("\"gzipBytes\":11","\"gzipBytes\":\"11\""),
            valid.replace("\"sourceBytes\":20","\"sourceBytes\":21"),
            valid.replace("\"signature\":\"","\"signature\":\"x"),
            valid.replace("\"deletionPermitted\":false","\"deletionPermitted\":true"),
            valid.replace("\"externalRestoreVerified\":true","\"externalRestoreVerified\":false"),
            valid.replace("\"externalRestoreVerified\":true","\"externalRestoreVerified\":true,\"externalRestoreVerified\":true")
        })reject(()->HandsetArchiveResponse.recoveryProof(r,ascii(bad),kp.getPublic(),NOW+1));
        m.put("objectVersion","different");String wrongVersion=signed(m,kp.getPrivate());
        reject(()->HandsetArchiveResponse.recoveryProof(r,ascii(wrongVersion),kp.getPublic(),NOW+1));
        m.put("objectVersion","r2-version");m.put("manifestSha256",CIPHER);
        String wrongManifest=signed(m,kp.getPrivate());
        reject(()->HandsetArchiveResponse.recoveryProof(r,ascii(wrongManifest),kp.getPublic(),NOW+1));
    }
}
