package ch.bob.degirocompanion;

import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import java.security.*;
import java.security.spec.RSAKeyGenParameterSpec;

/**
 * Dedicated non-exportable device signing identity. No private key recovery,
 * backup, recycling or implicit replacement. The independent archive
 * encryption/receipt private keys never exist in this Android Keystore.
 * Only an authorized enrollment flow may invoke createForEnrollment.
 */
final class HandsetArchiveDeviceIdentity {
    private static final String ALIAS="bob-handset-list-archive-signing-v1";
    private static KeyStore store()throws GeneralSecurityException {
        KeyStore ks=KeyStore.getInstance("AndroidKeyStore");
        try{ks.load(null);}catch(java.io.IOException e){throw new GeneralSecurityException("archive-key-store",e);}
        return ks;
    }
    static synchronized PublicKey createForEnrollment()throws GeneralSecurityException {
        KeyStore ks=store();
        if(!ks.containsAlias(ALIAS)) {
            KeyPairGenerator generator=KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_RSA,"AndroidKeyStore");
            generator.initialize(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_SIGN|KeyProperties.PURPOSE_VERIFY)
                .setAlgorithmParameterSpec(new RSAKeyGenParameterSpec(3072,RSAKeyGenParameterSpec.F4))
                .setDigests(KeyProperties.DIGEST_SHA256)
                .setSignaturePaddings(KeyProperties.SIGNATURE_PADDING_RSA_PKCS1)
                .setUserAuthenticationRequired(false)
                .build());
            generator.generateKeyPair();
        }
        return existingPublicKey();
    }
    static PublicKey existingPublicKey()throws GeneralSecurityException {
        java.security.cert.Certificate cert=store().getCertificate(ALIAS);
        if(cert==null)throw new GeneralSecurityException("archive-device-not-enrolled");
        PublicKey key=cert.getPublicKey();
        HandsetListArchiveEnvelope.keyId(key);
        return key;
    }
    static HandsetListArchiveEnvelope.Signer enrolledSigner(String pinnedDeviceKeyId)throws GeneralSecurityException {
        if(!HandsetListArchiveEnvelope.keyId(existingPublicKey()).equals(pinnedDeviceKeyId))
            throw new GeneralSecurityException("archive-device-pin");
        return canonical->{
            if(!HandsetListArchiveEnvelope.keyId(existingPublicKey()).equals(pinnedDeviceKeyId))
                throw new GeneralSecurityException("archive-device-key-changed");
            Key key=store().getKey(ALIAS,null);
            if(!(key instanceof PrivateKey))throw new GeneralSecurityException("archive-device-key-unavailable");
            Signature sig=Signature.getInstance("SHA256withRSA");
            sig.initSign((PrivateKey)key);sig.update(canonical);return sig.sign();
        };
    }
    private HandsetArchiveDeviceIdentity(){}
}
