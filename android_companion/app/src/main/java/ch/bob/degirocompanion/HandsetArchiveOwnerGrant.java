package ch.bob.degirocompanion;

import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.util.*;
import java.util.regex.Pattern;

/**
 * Independent owner-authorization boundary. No authority is created here.
 * The owner public key and three enrolled public keys MUST already be
 * independently provisioned/pinned; none is learned from the response.
 * An authority may sign a grant ONLY after actual verified budget, lock,
 * key custody, immutable catalog, device identity and full protection state.
 * The signed retention lease has to prevent this selected batch becoming
 * active or a fallback until expiry; a mere snapshot is insufficient.
 * No live issuer, routes, keys, scheduler or cleanup are enabled by this class.
 */
final class HandsetArchiveOwnerGrant {
    static final String DOMAIN="bob-handset-owner-grant-v1";
    private static final Pattern BATCH=Pattern.compile("[a-f0-9]{32}");
    private static final Pattern INTEGER=Pattern.compile("[1-9][0-9]{0,14}");
    private static final long TTL=120_000L;
    static final int MAX_GRANT_BYTES=16384;
    enum Action { STAGE, UPLOAD, STATUS, RESTORE, CLEANUP }
    /** One in-memory, single-use challenge per exact operation. Never persisted. */
    static final class Challenge {
        final String nonce,batch;
        final long issuedWall,issuedElapsed;
        final Action action;
        private boolean used=false;
        private Challenge(String nonce,String batch,Action action,long wall,long elapsed){this.nonce=nonce;this.batch=batch;this.action=action;issuedWall=wall;issuedElapsed=elapsed;}
        private synchronized void consume()throws GeneralSecurityException{
            require(!used,"archive-grant-challenge-used");used=true;
        }
    }
    static Challenge challenge(String batch,Action action,long wall,long elapsed)throws GeneralSecurityException{
        require(batch!=null&&BATCH.matcher(batch).matches()&&action!=null&&wall>0&&elapsed>=0,"archive-grant-request");
        byte[] bytes=new byte[16];new SecureRandom().nextBytes(bytes);
        StringBuilder nonce=new StringBuilder(32);
        for(byte b:bytes)nonce.append(Character.forDigit((b>>4)&15,16)).append(Character.forDigit(b&15,16));
        return new Challenge(nonce.toString(),batch,action,wall,elapsed);
    }
    static final class Grant {
        final String batch;
        final Action action;
        final URI origin;
        final long installedVersion,observedAt,validUntil;
        final String ownerId,deviceId,encryptionId,receiptId;
        private final long verifiedWall,verifiedElapsed,elapsedDeadline;
        private final HandsetArchiveCandidatePolicy.Protection protection;
        private boolean claimed=false;
        /** One bounded controller call per verified grant; later in-call
         * safety rechecks do not consume a second grant. */
        synchronized void claim(Action purpose,String selected,long now,long elapsed,boolean idle)throws GeneralSecurityException{
            require(!claimed&&validFor(purpose,selected,now,elapsed,idle),"archive-grant-already-claimed-or-stale");
            claimed=true;
        }
        private Grant(Challenge c,URI origin,long installed,long observed,long until,String owner,String device,String encryption,
                      String receipt,HandsetArchiveCandidatePolicy.Protection p,long now,long elapsed,long deadline){
            batch=c.batch;action=c.action;this.origin=origin;installedVersion=installed;observedAt=observed;validUntil=until;
            ownerId=owner;deviceId=device;encryptionId=encryption;receiptId=receipt;protection=p;
            verifiedWall=now;verifiedElapsed=elapsed;elapsedDeadline=deadline;
        }
        boolean validFor(Action purpose,String selected,long now,long elapsed,boolean localIdle){
            return localIdle&&purpose==action&&batch.equals(selected)&&now>=verifiedWall&&now>=observedAt&&now<validUntil
                    &&elapsed>=verifiedElapsed&&elapsed<elapsedDeadline
                    &&protection.valid(now)&&!protection.protects(batch);
        }
        HandsetArchiveCandidatePolicy.Protection protection(Action purpose,String selected,long now,long elapsed,boolean localIdle)
                throws GeneralSecurityException {
            require(validFor(purpose,selected,now,elapsed,localIdle),"archive-grant-invalid-or-stale");
            return protection;
        }
        /** Only the independently signed CLEANUP grant, not a transfer grant,
         * may provide a cleanup gate. Caller still verifies original bytes and
         * the receipt separately in the shared lifecycle transaction. */
        HandsetArchiveCleanup.Gate cleanupGate(String selected,long now,long elapsed,boolean localIdle)throws GeneralSecurityException{
            return new HandsetArchiveCleanup.Gate(protection(Action.CLEANUP,selected,now,elapsed,localIdle),
                    validUntil,true,true,true,true,true,true);
        }
    }

    /**
     * Canonical unsigned ASCII lines, exactly 24 fields:
     * domain, action, challenge, batch, canonical https origin, owner/device/
     * encryption/receipt key IDs, installed APK version, observedAtMs,
     * validUntilMs, active batch, sorted unique fallback batches (or '-'),
     * complete, idle, escrow, lock, accountBudget, catalog, acceptedDevice,
     * exclusiveRetentionLease, transportEnabled, cleanupEnabled.
     * All boolean claims must be literal 'true' except cleanupEnabled which
     * must be 'false' for non-CLEANUP and 'true' for CLEANUP. No extra fields.
     */
    static Grant verify(Challenge challenge,byte[] canonical,String signature,PublicKey pinnedOwner,
                        PublicKey enrolledDevice,PublicKey enrolledEncryption,PublicKey enrolledReceipt,
                        URI approvedOrigin,long actualInstalledVersion,long now,long elapsed)throws GeneralSecurityException {
        require(challenge!=null,"archive-grant-challenge");
        challenge.consume();
        require(elapsed>=challenge.issuedElapsed&&elapsed-challenge.issuedElapsed<TTL,
                "archive-grant-challenge-expired");
        require(canonical!=null&&canonical.length>0&&canonical.length<=MAX_GRANT_BYTES&&now>0,
                "archive-grant-size-or-clock");
        for(byte b:canonical)require(b>=0,"archive-grant-not-ascii");
        String[] f=new String(canonical,StandardCharsets.US_ASCII).split("\n",-1);
        require(f.length==24&&DOMAIN.equals(f[0])&&challenge.action.name().equals(f[1])
                &&challenge.nonce.equals(f[2])&&challenge.batch.equals(f[3]),"archive-grant-identity");
        require(approvedOrigin!=null,"archive-grant-origin");
        URI origin=HandsetArchiveAndroidWire.origin(approvedOrigin.toASCIIString());
        require(origin.toASCIIString().equals(f[4]),"archive-grant-origin");
        String owner=HandsetListArchiveEnvelope.keyId(pinnedOwner),device=HandsetListArchiveEnvelope.keyId(enrolledDevice),
                encryption=HandsetListArchiveEnvelope.keyId(enrolledEncryption),receipt=HandsetListArchiveEnvelope.keyId(enrolledReceipt);
        require(new HashSet<>(Arrays.asList(owner,device,encryption,receipt)).size()==4
                &&owner.equals(f[5])&&device.equals(f[6])&&encryption.equals(f[7])&&receipt.equals(f[8]),
                "archive-grant-key-separation");
        verifySignature(canonical,signature,pinnedOwner);
        long installed=integer(f[9]),observed=integer(f[10]),until=integer(f[11]);
        require(actualInstalledVersion>0&&installed==actualInstalledVersion,"archive-grant-installed-version");
        require(observed>=challenge.issuedWall&&observed<=now&&now-observed<=TTL&&until>now&&until>observed&&until-observed<=TTL,
                "archive-grant-stale");
        require(BATCH.matcher(f[12]).matches(),"archive-grant-active");
        Set<String> fallbacks=new LinkedHashSet<>();
        if(!"-".equals(f[13])){
            String previous="";
            for(String batch:f[13].split(",",-1)){
                require(BATCH.matcher(batch).matches()&&batch.compareTo(previous)>0&&fallbacks.add(batch)
                        &&fallbacks.size()<=256,"archive-grant-fallbacks");
                previous=batch;
            }
        }
        for(int i=14;i<=22;i++)require("true".equals(f[i]),"archive-grant-evidence-incomplete");
        require((challenge.action==Action.CLEANUP?"true":"false").equals(f[23]),"archive-grant-cleanup-scope");
        HandsetArchiveCandidatePolicy.Protection p=new HandsetArchiveCandidatePolicy.Protection(f[12],fallbacks,observed,true,true);
        require(p.valid(now)&&!p.protects(challenge.batch),"archive-grant-protected-batch");
        require(Arrays.equals(canonical,String.join("\n",f).getBytes(StandardCharsets.US_ASCII)),"archive-grant-canonical");
        // Signed duration starts no earlier than the challenge, which was
        // created before the owner was asked. A wall-clock rollback must not
        // extend the owner's exclusive lease, including across device sleep.
        long sinceChallenge=elapsed-challenge.issuedElapsed;
        long remaining=Math.min(until-now,until-observed-sinceChallenge);
        require(remaining>0&&elapsed<=Long.MAX_VALUE-remaining,"archive-grant-monotonic-expired");
        return new Grant(challenge,origin,installed,observed,until,owner,device,encryption,receipt,p,
                now,elapsed,elapsed+remaining);
    }
    private static long integer(String s)throws GeneralSecurityException{
        require(INTEGER.matcher(s).matches(),"archive-grant-number");
        try{return Long.parseLong(s);}catch(NumberFormatException e){throw new GeneralSecurityException("archive-grant-number");}
    }
    private static void verifySignature(byte[] canonical,String signature,PublicKey owner)throws GeneralSecurityException{
        require(signature!=null&&signature.length()>0&&signature.length()<=2048
                &&signature.matches("[A-Za-z0-9_-]+"),"archive-grant-signature");
        byte[] sig;
        try{sig=Base64.getUrlDecoder().decode(signature);}catch(IllegalArgumentException e){throw new GeneralSecurityException("archive-grant-signature");}
        require(sig.length<=1024&&Base64.getUrlEncoder().withoutPadding().encodeToString(sig).equals(signature),"archive-grant-signature");
        Signature verifier=Signature.getInstance("SHA256withRSA");verifier.initVerify(owner);verifier.update(canonical);
        require(verifier.verify(sig),"archive-grant-signature");
    }
    private static void require(boolean ok,String reason)throws GeneralSecurityException{
        if(!ok)throw new GeneralSecurityException(reason);
    }
    private HandsetArchiveOwnerGrant(){}
}

