package ch.robert.bobowner151;

import android.app.Activity;
import android.hardware.biometrics.BiometricManager;
import android.hardware.biometrics.BiometricPrompt;
import android.os.Build;
import android.os.CancellationSignal;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import java.security.*;
import java.security.spec.ECGenParameterSpec;

/** Candidate Android 11+ adapter. No key or endpoint is provisioned automatically. */
public final class V44AndroidApproval {
    private static final String ALIAS="bob_v44_policy_approval";
    private V44AndroidApproval(){}
    /** Called only in an explicit enrollment flow; a production verifier must check the attestation. */
    public static java.security.cert.Certificate[] enroll(byte[] serverEnrollmentChallenge) throws Exception {
        if(Build.VERSION.SDK_INT<30||serverEnrollmentChallenge==null||serverEnrollmentChallenge.length!=32)throw new GeneralSecurityException("Secure enrollment unavailable");
        KeyStore store=KeyStore.getInstance("AndroidKeyStore");store.load(null);
        if(store.containsAlias(ALIAS))throw new GeneralSecurityException("Existing enrollment; do not replace automatically");
        KeyPairGenerator generator=KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC,"AndroidKeyStore");
        generator.initialize(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_SIGN)
            .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
            .setDigests(KeyProperties.DIGEST_SHA256).setUserAuthenticationRequired(true)
            .setUserAuthenticationParameters(0,KeyProperties.AUTH_BIOMETRIC_STRONG|KeyProperties.AUTH_DEVICE_CREDENTIAL)
            .setAttestationChallenge(serverEnrollmentChallenge).build());
        generator.generateKeyPair();return store.getCertificateChain(ALIAS);
    }
    public interface Result {void approved(byte[] signature);void rejected();}
    /** Invoke from a native screen after displaying the exact reviewed settings and digest. */
    public static CancellationSignal approve(Activity activity,V44PolicyClient.Request request,Result result) throws Exception {
        if(Build.VERSION.SDK_INT<30)throw new GeneralSecurityException("Secure approval unavailable");
        KeyStore store=KeyStore.getInstance("AndroidKeyStore");store.load(null);
        Key privateKey=store.getKey(ALIAS,null);if(!(privateKey instanceof PrivateKey))throw new GeneralSecurityException("Enrollment missing");
        Signature signature=Signature.getInstance("SHA256withECDSA");signature.initSign((PrivateKey)privateKey);
        CancellationSignal cancel=new CancellationSignal();
        BiometricPrompt prompt=new BiometricPrompt.Builder(activity).setTitle("Bob Owner: persönliche Freigabe")
            .setSubtitle("Exakte, bereits angezeigte Verwaltungsänderung")
            .setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG|BiometricManager.Authenticators.DEVICE_CREDENTIAL).build();
        prompt.authenticate(new BiometricPrompt.CryptoObject(signature),cancel,activity.getMainExecutor(),new BiometricPrompt.AuthenticationCallback(){
            @Override public void onAuthenticationSucceeded(BiometricPrompt.AuthenticationResult auth){
                try{Signature exact=auth.getCryptoObject()==null?null:auth.getCryptoObject().getSignature();if(exact==null)throw new GeneralSecurityException();exact.update(request.toBeSigned());result.approved(exact.sign());}catch(Exception e){result.rejected();}
            }
            @Override public void onAuthenticationError(int code,CharSequence text){result.rejected();}
        });return cancel;
    }
}
