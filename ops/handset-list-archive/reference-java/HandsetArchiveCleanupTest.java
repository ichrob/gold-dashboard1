package ch.bob.degirocompanion;

import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.spec.X509EncodedKeySpec;
import java.util.*;

/** Synthetic-test-only bridge; the test harness creates all data in a temporary directory. */
public final class HandsetArchiveCleanupTest {
    private static final String[] M={"version","batchId","sourceSha256","sourceBytes","gzipSha256","gzipBytes","encryptionKeyId","iv","wrappedKey","ciphertextSha256","ciphertextBytes","deviceKeyId"};
    private static final String[] R={"version","manifestSha256","objectKey","objectVersion","sourceSha256","sourceBytes","gzipSha256","gzipBytes","ciphertextSha256","ciphertextBytes","encryptionKeyId","restoreAtMs","receiptKeyId"};
    private static Map<String,Object> read(Path file,String[] fields)throws Exception{
        List<String> rows=Files.readAllLines(file,StandardCharsets.US_ASCII);
        if(rows.size()!=fields.length)throw new IllegalArgumentException("format");
        Map<String,Object> out=new LinkedHashMap<>();
        for(int i=0;i<fields.length;i++)out.put(fields[i],fields[i].endsWith("Bytes")||fields[i].endsWith("Ms")?Long.parseLong(rows.get(i)):rows.get(i));
        return out;
    }
    private static PublicKey pub(Path p)throws Exception{
        return KeyFactory.getInstance("RSA").generatePublic(new X509EncodedKeySpec(Files.readAllBytes(p)));
    }
    public static void main(String[] args)throws Exception{
        Path dir=Paths.get(args[0]);String mode=args[1];long now=Long.parseLong(args[2]);
        Path source=dir.resolve("morning-list-confirmed-"+"e".repeat(32)+".json.gz");
        Map<String,Object> m=read(dir.resolve("manifest"),M),r=read(dir.resolve("receipt"),R);
        String ms=Files.readString(dir.resolve("device-signature")),rs=Files.readString(dir.resolve("receipt-signature"));
        int[] calls={0};
        HandsetArchiveCleanup.TrustedState state=()->{
            calls[0]++;
            boolean fallback=mode.equals("fallback")||(mode.equals("changes")&&calls[0]>1);
            String active=mode.equals("active")?"e".repeat(32):"a".repeat(32);
            var p=new HandsetArchiveCandidatePolicy.Protection(active,
                Set.of(fallback?"e".repeat(32):"b".repeat(32)),now-10,!mode.equals("incomplete"),!mode.equals("busy"));
            return new HandsetArchiveCleanup.Gate(p,mode.equals("expired")?now-1:now+120000,
                !mode.equals("device"),!mode.equals("escrow"),!mode.equals("lock"),!mode.equals("budget"),
                !mode.equals("catalog"),!mode.equals("disabled"));
        };
        try{
            var result=HandsetArchiveCleanup.removeOne(dir,new Object(),state,m,
                mode.equals("manifest")?ms.substring(1):ms,r,mode.equals("signature")?rs.substring(1):rs,
                pub(dir.resolve("device-public.der")),pub(dir.resolve("receipt-public.der")),
                mode.equals("version")?"different":(String)r.get("objectVersion"),()->now);
            if(mode.equals("success")){
                if(result!=HandsetArchiveCleanup.Outcome.REMOVED||Files.exists(source))
                    throw new AssertionError("expected synthetic exact removal");
            }else if(result!=HandsetArchiveCleanup.Outcome.RETAINED||!Files.exists(source))
                throw new AssertionError("unexpected synthetic removal");
            System.out.println(result.name());
        }catch(GeneralSecurityException|java.io.IOException e){
            if(mode.equals("success")||!Files.exists(source))throw e;
            System.out.println("RETAINED_EXCEPTION");
        }
    }
}
