package ch.bob.degirocompanion;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.nio.file.attribute.FileTime;
import java.security.*;
import java.security.interfaces.RSAPublicKey;
import java.security.spec.MGF1ParameterSpec;
import java.util.*;
import java.util.regex.Pattern;
import java.util.zip.GZIPInputStream;
import javax.crypto.*;
import javax.crypto.spec.*;

/** Exact encrypted handset archive envelope. No transport, secrets, scheduler, or deletion. */
final class HandsetListArchiveEnvelope {
    static final String VERSION="bob-handset-list-archive-v1";
    static final String RECEIPT="bob-handset-list-restore-v1";
    private static final String PREFIX="bob-handset-list/v1/";
    private static final long MAX_RAW=64L*1024*1024;
    private static final long MAX_GZIP=16L*1024*1024-16;
    private static final long MAX_CIPHER=MAX_GZIP+16;
    private static final long MAX_RECEIPT_AGE=600_000;
    private static final String[] HEADER={"version","batchId","sourceSha256","sourceBytes","gzipSha256","gzipBytes","encryptionKeyId","iv","wrappedKey"};
    private static final String[] MANIFEST={"version","batchId","sourceSha256","sourceBytes","gzipSha256","gzipBytes","encryptionKeyId","iv","wrappedKey","ciphertextSha256","ciphertextBytes","deviceKeyId"};
    private static final String[] FIELDS={"version","manifestSha256","objectKey","objectVersion","sourceSha256","sourceBytes","gzipSha256","gzipBytes","ciphertextSha256","ciphertextBytes","encryptionKeyId","restoreAtMs","receiptKeyId"};
    private static final Pattern HEX=Pattern.compile("[0-9a-f]{64}");
    private static final Pattern BATCH=Pattern.compile("[0-9a-f]{32}");
    private static final Pattern OBJECT_VERSION=Pattern.compile("[A-Za-z0-9_-]{1,128}");
    private static final Pattern BASE64=Pattern.compile("[A-Za-z0-9_-]+");
    private static final int BUFSIZE=32768;
    interface Signer { byte[] sign(byte[] canonical) throws GeneralSecurityException; }
    static final class Envelope {
        final Map<String,Object> manifest;
        final String signature;
        Envelope(Map<String,Object> m,String s) {
            manifest=Collections.unmodifiableMap(new LinkedHashMap<>(m)); signature=s;
        }
    }
    private static final class Fingerprint {
        final long bytes; final String sha;
        Fingerprint(long b,String s){bytes=b;sha=s;}
    }
    private static void require(boolean value,String code) throws GeneralSecurityException {
        if(!value)throw new GeneralSecurityException(code);
    }
    private static String hex(byte[] b) {
        StringBuilder out=new StringBuilder(b.length*2);
        for(byte a:b)out.append(Character.forDigit((a>>4)&15,16)).append(Character.forDigit(a&15,16));
        return out.toString();
    }
    private static MessageDigest sha() throws GeneralSecurityException {return MessageDigest.getInstance("SHA-256");}
    static String keyId(PublicKey p) throws GeneralSecurityException {
        require(p instanceof RSAPublicKey && ((RSAPublicKey)p).getModulus().bitLength()>=2048,"invalid-pinned-rsa-key");
        return hex(sha().digest(p.getEncoded()));
    }
    private static String b64(byte[] data){return Base64.getUrlEncoder().withoutPadding().encodeToString(data);}
    private static byte[] unb64(Object value,int max) throws GeneralSecurityException {
        require(value instanceof String && ((String)value).length()<=max*2 && BASE64.matcher((String)value).matches(),"invalid-base64url");
        byte[] b;
        try{b=Base64.getUrlDecoder().decode((String)value);}catch(IllegalArgumentException e){throw new GeneralSecurityException("invalid-base64url");}
        require(b.length<=max && b64(b).equals(value),"invalid-base64url");
        return b;
    }
    private static boolean matches(Object x,Pattern p){return x instanceof String&&p.matcher((String)x).matches();}
    private static long number(Object x,long lo,long hi) throws GeneralSecurityException {
        require(x instanceof Long || x instanceof Integer,"noninteger-value");
        long n=((Number)x).longValue(); require(n>=lo&&n<=hi,"value-range"); return n;
    }
    private static String lines(Map<String,Object> m,String[] fields) {
        StringJoiner j=new StringJoiner("\n");for(String f:fields)j.add(String.valueOf(m.get(f))); return j.toString();
    }
    private static void fields(Map<String,Object> m,String[] keys) throws GeneralSecurityException {
        require(m!=null&&m.keySet().equals(new HashSet<>(Arrays.asList(keys))),"protocol-fields");
    }
    static byte[] manifestBytes(Map<String,Object> m) throws GeneralSecurityException {
        fields(m,MANIFEST);
        require(VERSION.equals(m.get("version"))&&matches(m.get("batchId"),BATCH),"manifest-identity");
        for(String k:new String[]{"sourceSha256","gzipSha256","encryptionKeyId","ciphertextSha256","deviceKeyId"})
            require(matches(m.get(k),HEX),"manifest-identity");
        number(m.get("sourceBytes"),1,MAX_RAW);
        long gz=number(m.get("gzipBytes"),1,MAX_GZIP);
        require(number(m.get("ciphertextBytes"),17,MAX_CIPHER)==gz+16,"ciphertext-length");
        require(unb64(m.get("iv"),12).length==12&&unb64(m.get("wrappedKey"),1024).length>=256,"manifest-crypto");
        return lines(m,MANIFEST).getBytes(StandardCharsets.US_ASCII);
    }
    private static byte[] receiptBytes(Map<String,Object> r) throws GeneralSecurityException {
        fields(r,FIELDS);
        require(RECEIPT.equals(r.get("version"))&&matches(r.get("objectVersion"),OBJECT_VERSION),"receipt-identity");
        for(String k:new String[]{"manifestSha256","sourceSha256","gzipSha256","ciphertextSha256","encryptionKeyId","receiptKeyId"})
            require(matches(r.get(k),HEX),"receipt-identity");
        require((PREFIX+r.get("ciphertextSha256")).equals(r.get("objectKey")),"object-key");
        number(r.get("sourceBytes"),1,MAX_RAW);
        long gz=number(r.get("gzipBytes"),1,MAX_GZIP);
        require(number(r.get("ciphertextBytes"),17,MAX_CIPHER)==gz+16,"ciphertext-length");
        number(r.get("restoreAtMs"),1,100_000_000_000_000L);
        return lines(r,FIELDS).getBytes(StandardCharsets.US_ASCII);
    }
    private static void verify(PublicKey key,byte[] payload,byte[] signed) throws GeneralSecurityException {
        keyId(key);
        Signature s=Signature.getInstance("SHA256withRSA");
        s.initVerify(key);s.update(payload);require(s.verify(signed),"invalid-signature");
    }
    private static Fingerprint readFingerprint(InputStream in,long limit) throws IOException,GeneralSecurityException {
        try(InputStream stream=in){
            MessageDigest h=sha();byte[] buf=new byte[BUFSIZE];int n;long len=0;
            while((n=stream.read(buf))!=-1){len+=n;require(len<=limit,"archive-limit");h.update(buf,0,n);}
            require(len>0,"empty-archive");return new Fingerprint(len,hex(h.digest()));
        }
    }
    private static Fingerprint gzipFingerprint(Path source) throws IOException,GeneralSecurityException {
        require(Files.isRegularFile(source,LinkOption.NOFOLLOW_LINKS),"missing-archive");
        return readFingerprint(Files.newInputStream(source),MAX_GZIP);
    }
    private static Fingerprint rawFingerprint(Path source) throws IOException,GeneralSecurityException {
        try(InputStream input=Files.newInputStream(source)){
            // GZIPInputStream checks the CRC at EOF; max inflated size is bounded.
            return readFingerprint(new GZIPInputStream(input,BUFSIZE),MAX_RAW);
        }
    }
    /** Input must be a reviewed confirmed archive. Destination must be new.
     * Uses bounded streaming on the handset. Caller must still pin/authorize the keys. */
    static Envelope seal(Path source,String batch,PublicKey encryptionKey,PublicKey devicePublic,
                         Signer signer,Path destination) throws IOException,GeneralSecurityException {
        require(matches(batch,BATCH),"batch-id");
        require(source.getFileName().toString().equals("morning-list-confirmed-"+batch+".json.gz"),"not-confirmed-gzip-name");
        require(!Files.exists(destination,LinkOption.NOFOLLOW_LINKS),"destination-exists");
        require(!keyId(encryptionKey).equals(keyId(devicePublic)),"keys-not-separated");
        FileTime before=Files.getLastModifiedTime(source,LinkOption.NOFOLLOW_LINKS);
        Fingerprint gz=gzipFingerprint(source),raw=rawFingerprint(source);
        byte[] dataKey=new byte[32],iv=new byte[12];
        SecureRandom rnd=new SecureRandom();rnd.nextBytes(dataKey);rnd.nextBytes(iv);
        boolean created=false,success=false;
        try{
            Cipher wrap=Cipher.getInstance("RSA/ECB/OAEPPadding");
            wrap.init(Cipher.ENCRYPT_MODE,encryptionKey,new OAEPParameterSpec("SHA-256","MGF1",
                    MGF1ParameterSpec.SHA256,PSource.PSpecified.DEFAULT));
            byte[] wrapped=wrap.doFinal(dataKey);
            Map<String,Object> m=new LinkedHashMap<>();
            m.put("version",VERSION);m.put("batchId",batch);
            m.put("sourceSha256",raw.sha);m.put("sourceBytes",raw.bytes);
            m.put("gzipSha256",gz.sha);m.put("gzipBytes",gz.bytes);
            m.put("encryptionKeyId",keyId(encryptionKey));m.put("iv",b64(iv));m.put("wrappedKey",b64(wrapped));
            Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.ENCRYPT_MODE,new SecretKeySpec(dataKey,"AES"),new GCMParameterSpec(128,iv));
            cipher.updateAAD(lines(m,HEADER).getBytes(StandardCharsets.US_ASCII));
            Files.createFile(destination);created=true;
            MessageDigest inputHash=sha();long count=0;
            try(InputStream in=Files.newInputStream(source);
                FileOutputStream out=new FileOutputStream(destination.toFile())){
                byte[] buf=new byte[BUFSIZE];int n;
                while((n=in.read(buf))!=-1){
                    count+=n;require(count<=gz.bytes,"source-changed");
                    inputHash.update(buf,0,n);
                    byte[] piece=cipher.update(buf,0,n);if(piece!=null)out.write(piece);
                }
                out.write(cipher.doFinal());out.flush();out.getFD().sync();
            }
            require(count==gz.bytes&&hex(inputHash.digest()).equals(gz.sha)
                    &&before.equals(Files.getLastModifiedTime(source,LinkOption.NOFOLLOW_LINKS)),"source-changed");
            Fingerprint encrypted=readFingerprint(Files.newInputStream(destination),MAX_CIPHER);
            m.put("ciphertextSha256",encrypted.sha);m.put("ciphertextBytes",encrypted.bytes);
            m.put("deviceKeyId",keyId(devicePublic));
            byte[] canonical=manifestBytes(m);byte[] signature=signer.sign(canonical);
            verify(devicePublic,canonical,signature);
            success=true;return new Envelope(m,b64(signature));
        }finally{
            Arrays.fill(dataKey,(byte)0);
            if(created&&!success)Files.deleteIfExists(destination);
        }
    }
    /** Checks a fresh, separately signed exact restore. NEVER deletes files. */
    static boolean verifyRestore(Path stillLocal,Map<String,Object> manifest,
                                 Map<String,Object> receipt,String signature,PublicKey pinnedReceiptKey,
                                 String expectedVersion,long nowMs) throws IOException,GeneralSecurityException {
        byte[] canonical=manifestBytes(manifest);byte[] proof=receiptBytes(receipt);
        require(keyId(pinnedReceiptKey).equals(receipt.get("receiptKeyId"))
                &&!keyId(pinnedReceiptKey).equals(manifest.get("deviceKeyId"))
                &&!keyId(pinnedReceiptKey).equals(manifest.get("encryptionKeyId")),"untrusted-receipt-key");
        verify(pinnedReceiptKey,proof,unb64(signature,1024));
        require(hex(sha().digest(canonical)).equals(receipt.get("manifestSha256"))
                &&Objects.equals(expectedVersion,receipt.get("objectVersion")),"restore-version-mismatch");
        for(String k:new String[]{"sourceSha256","gzipSha256","ciphertextSha256","encryptionKeyId"})
            require(Objects.equals(manifest.get(k),receipt.get(k)),"restore-binding");
        for(String k:new String[]{"sourceBytes","gzipBytes","ciphertextBytes"})
            require(((Number)manifest.get(k)).longValue()==((Number)receipt.get(k)).longValue(),"restore-length");
        long at=((Number)receipt.get("restoreAtMs")).longValue();
        require(nowMs>=at&&nowMs-at<=MAX_RECEIPT_AGE,"restore-receipt-stale");
        require(stillLocal.getFileName().toString().equals("morning-list-confirmed-"+manifest.get("batchId")+".json.gz"),"wrong-local-archive");
        Fingerprint gz=gzipFingerprint(stillLocal),raw=rawFingerprint(stillLocal);
        require(gz.sha.equals(manifest.get("gzipSha256"))&&gz.bytes==((Number)manifest.get("gzipBytes")).longValue()
                &&raw.sha.equals(manifest.get("sourceSha256"))&&raw.bytes==((Number)manifest.get("sourceBytes")).longValue(),"local-copy-changed");
        return true;
    }
    private HandsetListArchiveEnvelope(){}
}
