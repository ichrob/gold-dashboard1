package ch.bob.degirocompanion;

import java.io.*;
import java.net.URI;
import java.nio.channels.FileChannel;
import java.nio.file.*;
import java.security.*;
import java.util.Objects;
import java.util.concurrent.locks.ReentrantLock;

/**
 * Bounded one-action controller for the actual Android classes. Every action
 * requires a distinct independently verified owner grant. No scheduler,
 * enrollment issuer, secret provisioning or automatic activation here.
 * All filesystem operations use the actual list lifecycle monitor. HTTP is
 * strictly outside that monitor; the process-wide lane permits one attempt
 * only, no retry on timeout. No trading, Render or Drive calls.
 */
final class HandsetArchiveTransaction {
    interface LocalState {
        long now();
        long elapsed(); // Android SystemClock.elapsedRealtime(), includes suspend
        long installedVersion();
        boolean idle(); // authoritative local session/capture guards, no network
    }
    interface Wire {
        byte[] post(URI origin,HandsetArchiveRequest.Request request,Path ciphertext)
                throws IOException,GeneralSecurityException;
    }
    static final class Recovery {
        private final HandsetArchiveRequest.Request request;
        private final HandsetArchiveResponse.Proof proof;
        private final long observedElapsed;
        private Recovery(HandsetArchiveRequest.Request request,HandsetArchiveResponse.Proof proof,long elapsed){
            this.request=request;this.proof=proof;this.observedElapsed=elapsed;
        }
    }
    enum CleanupResult { RETAINED, REMOVED, REMOVAL_DURABILITY_UNKNOWN, REMOVED_STAGING_RETAINED_OR_UNCERTAIN }
    private static final ReentrantLock LANE=new ReentrantLock();
    private final Path lists,root;
    private final PublicKey owner,device,encryption,receipt;
    private final HandsetListArchiveEnvelope.Signer signer;
    private final URI origin;
    private final LocalState local;
    private final Wire wire;
    private final Object lock=MorningListArchiveCompactor.lifecycleLock();

    /** filesDir must be the app-private owner files directory; pins must come
     * from protected enrollment, never from a grant or a wire response. */
    HandsetArchiveTransaction(Path filesDir,URI approvedOrigin,PublicKey owner,PublicKey device,PublicKey encryption,PublicKey receipt,
                HandsetListArchiveEnvelope.Signer signer,LocalState local)throws GeneralSecurityException{
        this(filesDir,approvedOrigin,owner,device,encryption,receipt,signer,local,HandsetArchiveAndroidWire::post);
    }
    HandsetArchiveTransaction(Path filesDir,URI approvedOrigin,PublicKey owner,PublicKey device,PublicKey encryption,PublicKey receipt,
                HandsetListArchiveEnvelope.Signer signer,LocalState local,Wire wire)throws GeneralSecurityException{
        require(filesDir!=null&&approvedOrigin!=null&&owner!=null&&device!=null&&encryption!=null&&receipt!=null&&signer!=null
                &&local!=null&&wire!=null,"archive-controller-unprovisioned");
        require(Files.isDirectory(filesDir,LinkOption.NOFOLLOW_LINKS),"archive-controller-directory");
        lists=filesDir;root=lists.resolve("morning-list-external-attempts");
        origin=HandsetArchiveAndroidWire.origin(approvedOrigin.toASCIIString());
        require(new java.util.HashSet<>(java.util.Arrays.asList(HandsetListArchiveEnvelope.keyId(owner),HandsetListArchiveEnvelope.keyId(device),
                HandsetListArchiveEnvelope.keyId(encryption),HandsetListArchiveEnvelope.keyId(receipt))).size()==4,
                "archive-controller-key-separation");
        this.owner=owner;this.device=device;this.encryption=encryption;this.receipt=receipt;this.signer=signer;this.local=local;this.wire=wire;
    }
    private void enter()throws GeneralSecurityException{
        require(!Thread.holdsLock(lock),"archive-controller-called-under-lifecycle-lock");
        require(!LANE.isHeldByCurrentThread()&&LANE.tryLock(),"archive-controller-busy");
    }
    private HandsetArchiveCandidatePolicy.Protection authorize(HandsetArchiveOwnerGrant.Grant grant,
                    HandsetArchiveOwnerGrant.Action action,String batch)throws GeneralSecurityException{
        require(grant!=null&&origin.equals(grant.origin)&&local.installedVersion()==grant.installedVersion
                &&HandsetListArchiveEnvelope.keyId(owner).equals(grant.ownerId)
                &&HandsetListArchiveEnvelope.keyId(device).equals(grant.deviceId)
                &&HandsetListArchiveEnvelope.keyId(encryption).equals(grant.encryptionId)
                &&HandsetListArchiveEnvelope.keyId(receipt).equals(grant.receiptId),"archive-controller-grant-binding");
        return grant.protection(action,batch,local.now(),local.elapsed(),local.idle());
    }
    private void claim(HandsetArchiveOwnerGrant.Grant grant,HandsetArchiveOwnerGrant.Action action,String batch)
            throws GeneralSecurityException{
        authorize(grant,action,batch);
        grant.claim(action,batch,local.now(),local.elapsed(),local.idle());
    }
    private void eligible(String batch,HandsetArchiveCandidatePolicy.Protection protection)throws IOException,GeneralSecurityException {
        require(HandsetArchiveCandidatePolicy.candidate(lists,batch,protection,local.now()).isPresent(),"archive-controller-protected");
    }
    private HandsetArchiveAttemptJournal journal(String batch)throws GeneralSecurityException{
        return new HandsetArchiveAttemptJournal(root,batch,lock);
    }
    void stage(String batch,HandsetArchiveOwnerGrant.Grant grant)throws IOException,GeneralSecurityException{
        enter();
        try{synchronized(lock){
            claim(grant,HandsetArchiveOwnerGrant.Action.STAGE,batch);
            HandsetArchiveCandidatePolicy.Protection protection=authorize(grant,HandsetArchiveOwnerGrant.Action.STAGE,batch);
            eligible(batch,protection);
            if(!Files.exists(root,LinkOption.NOFOLLOW_LINKS)){
                Files.createDirectory(root);
                try(FileChannel channel=FileChannel.open(lists,StandardOpenOption.READ,LinkOption.NOFOLLOW_LINKS)){channel.force(true);}
            }
            journal(batch).stage(lists,protection,local.now(),encryption,device,signer);
        }}finally{LANE.unlock();}
    }
    /** One POST /v1/archive after durable intent. Any ambiguous response
     * requires separately authorized STATUS, not a second upload. */
    void upload(String batch,HandsetArchiveOwnerGrant.Grant grant)throws IOException,GeneralSecurityException{
        observe(batch,grant,HandsetArchiveOwnerGrant.Action.UPLOAD);
    }
    void status(String batch,HandsetArchiveOwnerGrant.Grant grant)throws IOException,GeneralSecurityException{
        observe(batch,grant,HandsetArchiveOwnerGrant.Action.STATUS);
    }
    private void observe(String batch,HandsetArchiveOwnerGrant.Grant grant,HandsetArchiveOwnerGrant.Action action)
            throws IOException,GeneralSecurityException{
        enter();
        try{
            HandsetArchiveAttemptJournal j=journal(batch);HandsetArchiveRequest.Request r;
            synchronized(lock){
                claim(grant,action,batch);
                HandsetArchiveCandidatePolicy.Protection protection=authorize(grant,action,batch);
                eligible(batch,protection);
                r=action==HandsetArchiveOwnerGrant.Action.UPLOAD
                    ?j.beginUpload(lists,protection,device,signer,local.now())
                    :j.reconcile(device,signer,local.now());
            }
            // Cancellation here leaves durable intent intact. No retry/reseal.
            authorize(grant,action,batch);
            byte[] raw=wire.post(origin,r,action==HandsetArchiveOwnerGrant.Action.UPLOAD?j.ciphertext():null);
            synchronized(lock){
                eligible(batch,authorize(grant,action,batch));
                j.observeVersion(device,signer,local.now(),raw);
            }
        }finally{LANE.unlock();}
    }
    Recovery recover(String batch,HandsetArchiveOwnerGrant.Grant grant)throws IOException,GeneralSecurityException {
        enter();
        try {
            HandsetArchiveAttemptJournal j=journal(batch);HandsetArchiveRequest.Request r;
            synchronized(lock){
                claim(grant,HandsetArchiveOwnerGrant.Action.RESTORE,batch);
                eligible(batch,authorize(grant,HandsetArchiveOwnerGrant.Action.RESTORE,batch));
                r=j.recoveryRequest(device,signer,local.now());
            }
            authorize(grant,HandsetArchiveOwnerGrant.Action.RESTORE,batch);
            byte[] raw=wire.post(origin,r,null);
            synchronized(lock){
                eligible(batch,authorize(grant,HandsetArchiveOwnerGrant.Action.RESTORE,batch));
                HandsetArchiveResponse.Proof proof=HandsetArchiveResponse.recoveryProof(r,raw,receipt,local.now());
                return new Recovery(r,proof,local.elapsed());
            }
        }finally{LANE.unlock();}
    }
    CleanupResult cleanup(String batch,HandsetArchiveOwnerGrant.Grant grant,Recovery recovered)
            throws IOException,GeneralSecurityException{
        enter();
        try{synchronized(lock){
            claim(grant,HandsetArchiveOwnerGrant.Action.CLEANUP,batch);
            eligible(batch,authorize(grant,HandsetArchiveOwnerGrant.Action.CLEANUP,batch));
            long elapsed=local.elapsed();
            require(recovered!=null&&recovered.observedElapsed>=0&&elapsed>=recovered.observedElapsed
                    &&elapsed-recovered.observedElapsed<=600_000L,"archive-controller-missing-or-expired-recovery");
            HandsetArchiveAttemptJournal j=journal(batch);
            HandsetArchiveListGuard guard=new HandsetArchiveListGuard(grant,batch);
            HandsetArchiveRequest.Request expected=j.recoveryRequest(device,signer,local.now());
            require(expected.manifestSha.equals(recovered.request.manifestSha)
                    &&expected.objectKey.equals(recovered.request.objectKey)
                    &&Objects.equals(expected.headers.get("X-Bob-Object-Version"),recovered.request.headers.get("X-Bob-Object-Version")),
                    "archive-controller-recovery-version");
            HandsetListArchiveEnvelope.Envelope env=j.sealedEnvelope(device);
            HandsetArchiveCleanup.Outcome out=HandsetArchiveCleanup.removeOne(lists,lock,guard,
                    env.manifest,env.signature,recovered.proof.receipt,recovered.proof.signature,device,receipt,
                    expected.headers.get("X-Bob-Object-Version"),local::now);
            if(out==HandsetArchiveCleanup.Outcome.RETAINED)return CleanupResult.RETAINED;
            if(out==HandsetArchiveCleanup.Outcome.REMOVAL_DURABILITY_UNKNOWN)return CleanupResult.REMOVAL_DURABILITY_UNKNOWN;
            try {
                authorize(grant,HandsetArchiveOwnerGrant.Action.CLEANUP,batch);
                j.finishAfterCleanup(lists,device,receipt,recovered.proof,local.now(),out);
                return CleanupResult.REMOVED;
            } catch(IOException|GeneralSecurityException|RuntimeException e){
                // Durable original unlink succeeded, but local staged cipher
                // removal may be incomplete. Never silently report full savings.
                return CleanupResult.REMOVED_STAGING_RETAINED_OR_UNCERTAIN;
            }
        }}finally{LANE.unlock();}
    }
    /** Re-read the local activity/version/time on both cleanup gate checks;
     * the signed authoritative retention lease remains valid across the
     * transaction. No authority network call may occur while lock is held. */
    private final class HandsetArchiveListGuard implements HandsetArchiveCleanup.TrustedState {
        private final HandsetArchiveOwnerGrant.Grant grant;private final String batch;
        HandsetArchiveListGuard(HandsetArchiveOwnerGrant.Grant grant,String batch){this.grant=grant;this.batch=batch;}
        @Override public HandsetArchiveCleanup.Gate current()throws GeneralSecurityException{
            authorize(grant,HandsetArchiveOwnerGrant.Action.CLEANUP,batch);
            return grant.cleanupGate(batch,local.now(),local.elapsed(),local.idle());
        }
    }
    private static void require(boolean ok,String code)throws GeneralSecurityException{if(!ok)throw new GeneralSecurityException(code);}
}

