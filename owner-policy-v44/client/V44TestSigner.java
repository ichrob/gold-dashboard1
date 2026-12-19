package ch.robert.bobowner151;
import java.net.URL;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.spec.PKCS8EncodedKeySpec;
/** Test fixture only. Reads an ephemeral unit test key, never a real owner key. */
public final class V44TestSigner {
 public static void main(String[] args) throws Exception {
    V44PolicyClient c=new V44PolicyClient(new URL("https://example.invalid/v44/policy"),"unit-owner-v44");
    V44PolicyClient.Request request;
    switch(args[1]){
        case "read": request=c.read();break;
        case "preview":request=c.preview(0,50,60,5,"review");break;
        case "apply":request=c.apply(args[2],args[3]);break;
        case "restore":request=c.restorePreview(1);break;
        default:throw new IllegalArgumentException();
    }
    PrivateKey key=KeyFactory.getInstance("EC").generatePrivate(new PKCS8EncodedKeySpec(Files.readAllBytes(Path.of(args[0]))));
    Signature signature=Signature.getInstance("SHA256withECDSA");signature.initSign(key);signature.update(request.toBeSigned());
    System.out.println(new String(request.envelope(signature.sign()),StandardCharsets.UTF_8));
 }
}
