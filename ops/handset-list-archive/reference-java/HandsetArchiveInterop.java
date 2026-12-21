package ch.bob.degirocompanion;

import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.spec.*;
import java.util.*;

/** Test-only command-line bridge for independent Python/Java interoperability. */
public final class HandsetArchiveInterop {
    private static final String[] M={"version","batchId","sourceSha256","sourceBytes","gzipSha256","gzipBytes","encryptionKeyId","iv","wrappedKey","ciphertextSha256","ciphertextBytes","deviceKeyId"};
    private static final String[] R={"version","manifestSha256","objectKey","objectVersion","sourceSha256","sourceBytes","gzipSha256","gzipBytes","ciphertextSha256","ciphertextBytes","encryptionKeyId","restoreAtMs","receiptKeyId"};
    private static Map<String,Object> read(Path file,String[] names)throws Exception{
        List<String> rows=Files.readAllLines(file,StandardCharsets.US_ASCII);
        if(rows.size()!=names.length)throw new IllegalArgumentException("format");
        Map<String,Object> out=new LinkedHashMap<>();
        for(int i=0;i<names.length;i++)out.put(names[i],
            names[i].endsWith("Bytes")||names[i].endsWith("Ms")?Long.parseLong(rows.get(i)):rows.get(i));
        return out;
    }
    private static PublicKey pub(Path p)throws Exception{
        return KeyFactory.getInstance("RSA").generatePublic(new X509EncodedKeySpec(Files.readAllBytes(p)));
    }
    public static void main(String[] args)throws Exception{
        Path dir=Paths.get(args[1]),src=dir.resolve("morning-list-confirmed-"+"a".repeat(32)+".json.gz");
        if("seal".equals(args[0])){
            if(args.length==3) src=Paths.get(args[2]); // Test-only rejected-path probes.
            PrivateKey device=KeyFactory.getInstance("RSA").generatePrivate(new PKCS8EncodedKeySpec(Files.readAllBytes(dir.resolve("device-private.der"))));
            HandsetListArchiveEnvelope.Envelope result=HandsetListArchiveEnvelope.seal(src,"a".repeat(32),
                pub(dir.resolve("recovery-public.der")),pub(dir.resolve("device-public.der")),
                canonical->{Signature s=Signature.getInstance("SHA256withRSA");s.initSign(device);s.update(canonical);return s.sign();},
                dir.resolve("ciphertext"));
            Files.write(dir.resolve("manifest"),HandsetListArchiveEnvelope.manifestBytes(result.manifest));
            Files.write(dir.resolve("device-signature"),result.signature.getBytes(StandardCharsets.US_ASCII));
        }else if("verify".equals(args[0])){
            boolean valid=HandsetListArchiveEnvelope.verifyRestore(src,read(dir.resolve("manifest"),M),
                read(dir.resolve("receipt"),R),Files.readString(dir.resolve("receipt-signature"),StandardCharsets.US_ASCII),
                pub(dir.resolve("receipt-public.der")),args[2],Long.parseLong(args[3]));
            if(!valid)throw new AssertionError("restore not verified");
            if(!Files.exists(src))throw new AssertionError("source deleted");
        }else throw new IllegalArgumentException("unknown command");
    }
}
