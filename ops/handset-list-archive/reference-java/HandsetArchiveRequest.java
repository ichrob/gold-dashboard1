package ch.bob.degirocompanion;

import java.nio.charset.StandardCharsets;
import java.security.*;
import java.util.*;
import java.util.regex.Pattern;

/** Reference device HTTP authentication, matching transport.mjs byte for byte.
 * No network or private-key persistence. Invoke only with a provisioned key
 * in the Android Keystore and the independently authenticated origin.
 */
final class HandsetArchiveRequest {
    static final String DOMAIN="bob-handset-list-transport-v1";
    private static final Pattern NONCE=Pattern.compile("[0-9a-f]{32}");
    private static final Pattern VERSION=Pattern.compile("[A-Za-z0-9_-]{1,128}");
    static final class Request {
        final String path, manifestSha, objectKey;
        final long ciphertextBytes;
        final Map<String,String> headers;
        Request(String path,String sha,String objectKey,long len,Map<String,String> headers){
            this.path=path;manifestSha=sha;this.objectKey=objectKey;ciphertextBytes=len;
            this.headers=Collections.unmodifiableMap(new LinkedHashMap<>(headers));
        }
        // A response is not a restore receipt. Validate the exact version,
        // object key and manifest, including the two hard false safety fields.
        String observedVersion(Map<String,Object> response)throws GeneralSecurityException{
            require(!"/v1/restore-proof".equals(path));
            require(response!=null&&response.keySet().equals(new HashSet<>(Arrays.asList(
                    "manifestSha256","objectKey","objectVersion","externalRestoreVerified","deletionPermitted"))));
            require(manifestSha.equals(response.get("manifestSha256"))&&objectKey.equals(response.get("objectKey"))
                    &&Boolean.FALSE.equals(response.get("externalRestoreVerified"))&&Boolean.FALSE.equals(response.get("deletionPermitted"))
                    &&response.get("objectVersion") instanceof String&&VERSION.matcher((String)response.get("objectVersion")).matches());
            return (String)response.get("objectVersion");
        }
    }
    static Request device(String path,HandsetListArchiveEnvelope.Envelope envelope,PublicKey device,
                        HandsetListArchiveEnvelope.Signer signer,long now)throws GeneralSecurityException{
        byte[] random=new byte[16];new SecureRandom().nextBytes(random);
        return deviceForTest(path,envelope,device,signer,now,hex(random));
    }
    static Request deviceForTest(String path,HandsetListArchiveEnvelope.Envelope envelope,PublicKey device,
                        HandsetListArchiveEnvelope.Signer signer,long now,String nonce)throws GeneralSecurityException{
        require("/v1/archive".equals(path)||"/v1/status".equals(path));
        return create(path,null,envelope,device,signer,now,nonce);
    }
    static Request restoreProof(HandsetListArchiveEnvelope.Envelope envelope,PublicKey device,
                        HandsetListArchiveEnvelope.Signer signer,long now,String version)throws GeneralSecurityException{
        byte[] random=new byte[16];new SecureRandom().nextBytes(random);
        return restoreProofForTest(envelope,device,signer,now,version,hex(random));
    }
    static Request restoreProofForTest(HandsetListArchiveEnvelope.Envelope envelope,PublicKey device,
                        HandsetListArchiveEnvelope.Signer signer,long now,String version,String nonce)throws GeneralSecurityException{
        require(version!=null&&VERSION.matcher(version).matches());
        return create("/v1/restore-proof",version,envelope,device,signer,now,nonce);
    }
    private static Request create(String path,String version,HandsetListArchiveEnvelope.Envelope envelope,PublicKey device,
                        HandsetListArchiveEnvelope.Signer signer,long now,String nonce)throws GeneralSecurityException{
        require(now>0&&now<=100_000_000_000_000L&&nonce!=null&&NONCE.matcher(nonce).matches());
        require(envelope!=null&&signer!=null&&HandsetListArchiveEnvelope.keyId(device).equals(envelope.manifest.get("deviceKeyId")));
        byte[] manifest=HandsetListArchiveEnvelope.manifestBytes(envelope.manifest);
        byte[] oldSig;
        try{oldSig=Base64.getUrlDecoder().decode(envelope.signature);}catch(IllegalArgumentException e){throw new GeneralSecurityException("manifest-signature");}
        require(b64(oldSig).equals(envelope.signature));
        verify(device,manifest,oldSig);
        String sha=hex(MessageDigest.getInstance("SHA-256").digest(manifest));
        byte[] canonical=String.join("\n",DOMAIN,"POST",path,Long.toString(now),nonce,sha,version==null?"-":version).getBytes(StandardCharsets.UTF_8);
        byte[] signed=signer.sign(canonical);
        verify(device,canonical,signed);
        Map<String,String> headers=new LinkedHashMap<>();
        headers.put("X-Bob-Manifest",b64(manifest));
        headers.put("X-Bob-Manifest-Signature",envelope.signature);
        headers.put("X-Bob-Request-Time",Long.toString(now));
        headers.put("X-Bob-Request-Nonce",nonce);
        headers.put("X-Bob-Request-Signature",b64(signed));
        if(version!=null)headers.put("X-Bob-Object-Version",version);
        return new Request(path,sha,"bob-handset-list/v1/"+envelope.manifest.get("ciphertextSha256"),
                    ((Number)envelope.manifest.get("ciphertextBytes")).longValue(),headers);
    }
    private static void verify(PublicKey key,byte[] bytes,byte[] signature)throws GeneralSecurityException{
        require(signature!=null&&signature.length>0&&signature.length<=1024);
        Signature s=Signature.getInstance("SHA256withRSA");s.initVerify(key);s.update(bytes);require(s.verify(signature));
    }
    private static String b64(byte[] b){return Base64.getUrlEncoder().withoutPadding().encodeToString(b);}
    private static String hex(byte[] b){StringBuilder s=new StringBuilder();for(byte x:b)s.append(Character.forDigit((x>>4)&15,16)).append(Character.forDigit(x&15,16));return s.toString();}
    private static void require(boolean ok)throws GeneralSecurityException{if(!ok)throw new GeneralSecurityException("archive-request-not-authorized");}
    private HandsetArchiveRequest(){}
}
