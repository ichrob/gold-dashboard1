package ch.bob.degirocompanion;

import org.junit.Test;
import static org.junit.Assert.*;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.util.*;

public class HandsetArchiveOwnerGrantTest {
    private static final String OLD="00000000000000000000000000000001",
            ACTIVE="00000000000000000000000000000004",FALLBACK="00000000000000000000000000000003";
    private static final URI ORIGIN=URI.create("https://archive.invalid");
    private static final long NOW=1_800_000_000_000L,APK=11756L;
    interface Checked {void run()throws Exception;}
    static void reject(Checked c)throws Exception{try{c.run();fail("unsafe owner grant accepted");}catch(GeneralSecurityException expected){}}
    static final class Fixture {
        final KeyPair owner,device,encryption,receipt,other;
        Fixture()throws Exception{
            KeyPairGenerator g=KeyPairGenerator.getInstance("RSA");g.initialize(2048);
            owner=g.generateKeyPair();device=g.generateKeyPair();encryption=g.generateKeyPair();
            receipt=g.generateKeyPair();other=g.generateKeyPair();
        }
        String[] fields(HandsetArchiveOwnerGrant.Challenge c)throws Exception {
            return new String[]{HandsetArchiveOwnerGrant.DOMAIN,c.action.name(),c.nonce,c.batch,
                ORIGIN.toASCIIString(),HandsetListArchiveEnvelope.keyId(owner.getPublic()),
                HandsetListArchiveEnvelope.keyId(device.getPublic()),HandsetListArchiveEnvelope.keyId(encryption.getPublic()),
                HandsetListArchiveEnvelope.keyId(receipt.getPublic()),Long.toString(APK),Long.toString(NOW),
                Long.toString(NOW+100_000),ACTIVE,FALLBACK,"true","true","true","true","true","true","true","true","true",
                c.action==HandsetArchiveOwnerGrant.Action.CLEANUP?"true":"false"};
        }
        byte[] bytes(String[] fields){return String.join("\n",fields).getBytes(StandardCharsets.US_ASCII);}
        String signature(byte[] message,PrivateKey key)throws Exception {
            Signature s=Signature.getInstance("SHA256withRSA");s.initSign(key);s.update(message);
            return Base64.getUrlEncoder().withoutPadding().encodeToString(s.sign());
        }
        HandsetArchiveOwnerGrant.Grant verify(HandsetArchiveOwnerGrant.Challenge c,String[] fields)throws Exception {
            byte[] bytes=bytes(fields);
            return verify(c,bytes,signature(bytes,owner.getPrivate()),owner.getPublic(),APK,NOW);
        }
        HandsetArchiveOwnerGrant.Grant verify(HandsetArchiveOwnerGrant.Challenge c,byte[] bytes,String signature,
                    PublicKey ownerPin,long version,long now)throws Exception{
            return HandsetArchiveOwnerGrant.verify(c,bytes,signature,ownerPin,device.getPublic(),
                encryption.getPublic(),receipt.getPublic(),ORIGIN,version,now);
        }
    }
    @Test public void freshSignedCleanupLeaseSeparatelyBindsAndProtects()throws Exception{
        Fixture f=new Fixture();
        HandsetArchiveOwnerGrant.Challenge c=HandsetArchiveOwnerGrant.challenge(OLD,HandsetArchiveOwnerGrant.Action.CLEANUP);
        String[] fields=f.fields(c);
        HandsetArchiveOwnerGrant.Grant v=f.verify(c,fields);
        assertEquals(ORIGIN,v.origin);assertEquals(APK,v.installedVersion);
        assertEquals(OLD,v.batch);assertEquals(HandsetArchiveOwnerGrant.Action.CLEANUP,v.action);
        assertEquals(true,v.validFor(c.action,OLD,NOW,true));
        assertEquals(false,v.validFor(c.action,OLD,NOW,false));
        assertEquals(false,v.validFor(c.action,OLD,NOW+100_000,true));
        assertEquals(false,v.validFor(c.action,FALLBACK,NOW,true));
        HandsetArchiveCleanup.Gate gate=v.cleanupGate(OLD,NOW,true);
        assertEquals(true,gate.valid(NOW));assertEquals(true,gate.protection.protects(ACTIVE));
        assertEquals(true,gate.protection.protects(FALLBACK));
        reject(()->v.cleanupGate(OLD,NOW,false));
        reject(()->f.verify(c,fields)); // challenge can't be reused
        HandsetArchiveOwnerGrant.Challenge upload=HandsetArchiveOwnerGrant.challenge(OLD,HandsetArchiveOwnerGrant.Action.UPLOAD);
        HandsetArchiveOwnerGrant.Grant u=f.verify(upload,f.fields(upload));
        assertEquals(true,u.validFor(upload.action,OLD,NOW,true));
        reject(()->u.cleanupGate(OLD,NOW,true));
    }
    @Test public void everyFalseEvidenceOrUnboundFieldFailsClosed()throws Exception{
        Fixture f=new Fixture();
        for(int index=14;index<=23;index++){
            HandsetArchiveOwnerGrant.Challenge c=HandsetArchiveOwnerGrant.challenge(OLD,HandsetArchiveOwnerGrant.Action.CLEANUP);
            String[] fields=f.fields(c);fields[index]="false";
            reject(()->f.verify(c,fields));
        }
        String[][] changes={
            {"0","different-domain"},{"1","UPLOAD"},{"2","another-challenge"},{"3",FALLBACK},
            {"4","https://different.invalid"},{"5","wrong"},{"6","wrong"},{"7","wrong"},{"8","wrong"},
            {"9","11751"},{"9","011756"},{"10",Long.toString(NOW+1)},
            {"10",Long.toString(NOW-120001)},{"11",Long.toString(NOW)},{"11",Long.toString(NOW+120001)},
            {"12",OLD},{"12",""},{"13",OLD},{"13",FALLBACK+","+FALLBACK},{"13",ACTIVE+","+FALLBACK},
            {"13","-,"+FALLBACK}
        };
        for(String[] change:changes){
            HandsetArchiveOwnerGrant.Challenge c=HandsetArchiveOwnerGrant.challenge(OLD,HandsetArchiveOwnerGrant.Action.CLEANUP);
            String[] fields=f.fields(c);fields[Integer.parseInt(change[0])]=change[1];
            reject(()->f.verify(c,fields));
        }
    }
    @Test public void untrustedSignerTamperingMissingPinsAndReplayFail()throws Exception {
        Fixture f=new Fixture();
        HandsetArchiveOwnerGrant.Challenge c=HandsetArchiveOwnerGrant.challenge(OLD,HandsetArchiveOwnerGrant.Action.STATUS);
        byte[] bytes=f.bytes(f.fields(c));
        reject(()->f.verify(c,bytes,f.signature(bytes,f.other.getPrivate()),f.owner.getPublic(),APK,NOW));
        reject(()->f.verify(c,bytes,f.signature(bytes,f.owner.getPrivate()),f.owner.getPublic(),APK,NOW));
        HandsetArchiveOwnerGrant.Challenge wrongPin=HandsetArchiveOwnerGrant.challenge(OLD,HandsetArchiveOwnerGrant.Action.STATUS);
        byte[] b=f.bytes(f.fields(wrongPin));
        reject(()->f.verify(wrongPin,b,f.signature(b,f.owner.getPrivate()),f.other.getPublic(),APK,NOW));
        HandsetArchiveOwnerGrant.Challenge nullPin=HandsetArchiveOwnerGrant.challenge(OLD,HandsetArchiveOwnerGrant.Action.STATUS);
        byte[] np=f.bytes(f.fields(nullPin));
        reject(()->f.verify(nullPin,np,f.signature(np,f.owner.getPrivate()),null,APK,NOW));
        HandsetArchiveOwnerGrant.Challenge tamper=HandsetArchiveOwnerGrant.challenge(OLD,HandsetArchiveOwnerGrant.Action.RESTORE);
        String[] fields=f.fields(tamper);String sig=f.signature(f.bytes(fields),f.owner.getPrivate());
        fields[13]="-"; // signed fallback inventory cannot be removed
        reject(()->f.verify(tamper,f.bytes(fields),sig,f.owner.getPublic(),APK,NOW));
        HandsetArchiveOwnerGrant.Challenge oldApk=HandsetArchiveOwnerGrant.challenge(OLD,HandsetArchiveOwnerGrant.Action.RESTORE);
        byte[] apk=f.bytes(f.fields(oldApk));
        reject(()->f.verify(oldApk,apk,f.signature(apk,f.owner.getPrivate()),f.owner.getPublic(),11751,NOW));
    }
}
