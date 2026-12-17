package ch.bob.degirocompanion;

import java.io.*;
import java.net.*;
import java.nio.file.*;
import java.security.*;
import java.util.*;
import javax.net.ssl.HttpsURLConnection;

/**
 * Android-compatible HTTPS boundary for already signed archive requests.
 * Not invoked by a capture, job, or release until protected enrollment and
 * durable attempt recovery are integrated. This class never deletes data.
 */
final class HandsetArchiveAndroidWire {
    private static final int MAX_RESPONSE=HandsetArchiveResponse.MAX_BYTES, BUFFER=32768;
    private static final long MAX_CIPHER=4L*1024*1024+16;

    static URI origin(String value) throws GeneralSecurityException {
        try {
            URI u=new URI(value);
            require("https".equals(u.getScheme()) && u.getHost()!=null &&
                u.getRawUserInfo()==null && (u.getPort()==-1||u.getPort()==443) &&
                (u.getRawPath().isEmpty()||"/".equals(u.getRawPath())) &&
                u.getRawQuery()==null && u.getRawFragment()==null);
            return new URI("https",null,u.getHost(),u.getPort(),null,null,null);
        } catch (RuntimeException|URISyntaxException e) {throw new GeneralSecurityException("archive-origin-invalid");}
    }
    static URI target(URI approvedOrigin,String path) throws GeneralSecurityException {
        require(approvedOrigin!=null);
        URI base=origin(approvedOrigin.toASCIIString());
        require("/v1/archive".equals(path)||"/v1/status".equals(path)||"/v1/restore-proof".equals(path));
        return base.resolve(path);
    }
    // TLS origin must come from authenticated owner enrollment, NEVER from a
    // response, UI text, redirect, or an untrusted configuration file.
    // Caller durably records the exact sealed envelope and attempt BEFORE POST.
    // A timeout is ambiguous: caller must reconcile status, not reseal/retry.
    static byte[] post(URI approvedOrigin,HandsetArchiveRequest.Request request,Path ciphertext)
            throws IOException,GeneralSecurityException {
        require(request!=null);
        URI url=target(approvedOrigin,request.path);
        boolean upload="/v1/archive".equals(request.path);
        require(upload==(ciphertext!=null));
        try (RandomAccessFile file=upload?openCiphertext(ciphertext,request):null) {
            HttpsURLConnection conn=(HttpsURLConnection)url.toURL().openConnection();
            try {
                conn.setInstanceFollowRedirects(false);
                conn.setUseCaches(false);
                conn.setConnectTimeout(15000);
                conn.setReadTimeout(30000);
                conn.setRequestMethod("POST");
                conn.setDoOutput(true);
                conn.setRequestProperty("Accept","application/json");
                conn.setRequestProperty("Content-Type","application/octet-stream");
                conn.setRequestProperty("Cache-Control","no-store");
                for(Map.Entry<String,String> h:request.headers.entrySet())
                    conn.setRequestProperty(h.getKey(),h.getValue());
                conn.setFixedLengthStreamingMode(upload?request.ciphertextBytes:0L);
                try(OutputStream out=conn.getOutputStream()) {
                    if(upload) copyCiphertext(file,out,request);
                }
                if(conn.getResponseCode()!=200)throw new IOException("archive-transport-unconfirmed");
                String type=conn.getContentType();
                if(type==null||!type.split(";",2)[0].trim().equalsIgnoreCase("application/json"))
                    throw new IOException("archive-response-content-type");
                try(InputStream in=conn.getInputStream()) {return bounded(in);}
            } finally {conn.disconnect();}
        }
    }
    static RandomAccessFile openCiphertext(Path path,HandsetArchiveRequest.Request request)
            throws IOException,GeneralSecurityException {
        require(path!=null && Files.isRegularFile(path,LinkOption.NOFOLLOW_LINKS));
        require(request.ciphertextBytes>=17 && request.ciphertextBytes<=MAX_CIPHER);
        require(request.objectKey.matches("bob-handset-list/v1/[0-9a-f]{64}"));
        RandomAccessFile f=new RandomAccessFile(path.toFile(),"r");
        boolean passed=false;
        try {
            copyCiphertext(f,null,request);
            f.seek(0);passed=true;return f;
        } finally {if(!passed)f.close();}
    }
    private static void copyCiphertext(RandomAccessFile f,OutputStream out,HandsetArchiveRequest.Request request)
            throws IOException,GeneralSecurityException {
        MessageDigest digest=MessageDigest.getInstance("SHA-256");
        long n=0;byte[] b=new byte[BUFFER];int read;
        while((read=f.read(b))!=-1) {
            n+=read;require(n<=request.ciphertextBytes);
            digest.update(b,0,read);
            if(out!=null)out.write(b,0,read);
        }
        require(n==request.ciphertextBytes &&
            request.objectKey.equals("bob-handset-list/v1/"+hex(digest.digest())));
    }
    static byte[] bounded(InputStream in) throws IOException {
        ByteArrayOutputStream b=new ByteArrayOutputStream();
        byte[] buffer=new byte[4096];int n;
        while((n=in.read(buffer))!=-1) {
            if(n>MAX_RESPONSE-b.size())throw new IOException("archive-response-limit");
            b.write(buffer,0,n);
        }
        if(b.size()==0)throw new IOException("archive-response-empty");
        return b.toByteArray();
    }
    private static String hex(byte[] b) {
        StringBuilder s=new StringBuilder();
        for(byte x:b)s.append(Character.forDigit((x>>4)&15,16)).append(Character.forDigit(x&15,16));
        return s.toString();
    }
    private static void require(boolean value)throws GeneralSecurityException {
        if(!value)throw new GeneralSecurityException("archive-request-not-authorized");
    }
    private HandsetArchiveAndroidWire(){}
}
