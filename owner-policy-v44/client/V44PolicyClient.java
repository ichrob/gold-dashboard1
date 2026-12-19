package ch.robert.bobowner151;

import java.io.*;
import java.net.*;
import javax.net.ssl.HttpsURLConnection;
import java.nio.charset.StandardCharsets;
import java.security.Signature;
import java.security.SecureRandom;
import java.util.Base64;

/** Native transport only. No WebView port, arbitrary command, redirect or broker route. */
public final class V44PolicyClient {
    private static final byte[] DOMAIN="BOB-OWNER-POLICY-V44\0".getBytes(StandardCharsets.UTF_8);
    private static final SecureRandom RANDOM=new SecureRandom();
    private static final int MAX=16384;
    private final URL endpoint;
    private final String audience;
    public V44PolicyClient(URL trustedProvisionedEndpoint, String trustedAudience) {
        if(trustedProvisionedEndpoint==null || !"https".equals(trustedProvisionedEndpoint.getProtocol()) ||
            !"/v44/policy".equals(trustedProvisionedEndpoint.getPath()) || trustedProvisionedEndpoint.getUserInfo()!=null ||
            trustedProvisionedEndpoint.getQuery()!=null || trustedProvisionedEndpoint.getRef()!=null ||
            trustedAudience==null || !trustedAudience.matches("[A-Za-z0-9._:-]{8,160}")) throw new IllegalArgumentException("Trusted endpoint required");
        endpoint=trustedProvisionedEndpoint; audience=trustedAudience;
    }
    private static String hex(byte[] bytes){StringBuilder out=new StringBuilder();for(byte b:bytes)out.append(String.format(java.util.Locale.ROOT,"%02x", b&255));return out.toString();}
    public static final class Request {
        private final byte[] payload; private final String summary;
        private Request(byte[] payload,String summary){this.payload=payload.clone();this.summary=summary;}
        public String approvalSummary(){return summary;}
        public byte[] toBeSigned(){byte[] out=new byte[DOMAIN.length+payload.length];System.arraycopy(DOMAIN,0,out,0,DOMAIN.length);System.arraycopy(payload,0,out,DOMAIN.length,payload.length);return out;}
        /** Signature must be supplied by a user-auth-bound native key after reviewing this request. */
        public byte[] envelope(byte[] signature){if(signature==null||signature.length==0||signature.length>100)throw new IllegalArgumentException("Invalid signature");return ("{\"payload\":\""+Base64.getEncoder().encodeToString(payload)+"\",\"signature\":\""+Base64.getEncoder().encodeToString(signature)+"\"}").getBytes(StandardCharsets.UTF_8);}
    }
    private Request request(String action,String body,String summary){byte[] nonce=new byte[16];RANDOM.nextBytes(nonce);String raw="{\"audience\":\""+audience+"\",\"timestamp\":"+(System.currentTimeMillis()/1000)+",\"nonce\":\""+hex(nonce)+"\",\"action\":\""+action+"\",\"body\":"+body+"}";return new Request(raw.getBytes(StandardCharsets.UTF_8),summary);}
    public Request read(){return request("read","{}","Aktiven serverseitigen Verwaltungsstand lesen");}
    public Request journal(){return request("journal","{}","Änderungsprotokoll lesen");}
    public Request preview(int rev,int limit,int window,int retention,String role){
        if(rev<0||!(limit==25||limit==50||limit==100||limit==250||limit==500||limit==1000)||!(window==60||window==120||window==300)||!(retention==5||retention==10||retention==20)||!("read".equals(role)||"review".equals(role)))throw new IllegalArgumentException("Invalid policy");
        return request("preview","{\"expectedRevision\":"+rev+",\"policy\":{\"limit\":"+limit+",\"window\":"+window+",\"retention\":"+retention+",\"role\":\""+role+"\"}}","Nur Entwurf: virtuelles Limit "+limit+", Freigabefrist "+window+" s, Protokollansicht "+retention+", Metadatenrolle "+role);
    }
    public Request restorePreview(int revision){if(revision<0)throw new IllegalArgumentException("Revision required");return request("restore-preview","{\"expectedRevision\":"+revision+"}","Vorversion zur Prüfung anfordern; keine Übernahme");}
    /** UI must render exact server draft before asking for this digest-bound signature. */
    public Request apply(String draftId,String digest){if(draftId==null||!draftId.matches("[a-f0-9]{32}")||digest==null||!digest.matches("[a-f0-9]{64}"))throw new IllegalArgumentException("Exact reviewed draft required");return request("apply","{\"draftId\":\""+draftId+"\",\"digest\":\""+digest+"\"}","Geprüften Entwurf einmalig übernehmen: "+digest);}
    /** Call on a bounded worker thread. Do not retry a write whose result is unknown. */
    public String exchange(Request request, byte[] approvalSignature) throws IOException {
        byte[] envelope=request.envelope(approvalSignature);
        HttpsURLConnection c=(HttpsURLConnection)endpoint.openConnection();
        try{c.setInstanceFollowRedirects(false);c.setConnectTimeout(10000);c.setReadTimeout(15000);c.setRequestMethod("POST");c.setRequestProperty("Content-Type","application/json");c.setDoOutput(true);c.setFixedLengthStreamingMode(envelope.length);
            try(OutputStream out=c.getOutputStream()){out.write(envelope);}
            if(c.getResponseCode()!=200)throw new IOException("Server did not confirm the request; read current revision before any retry");
            try(InputStream in=c.getInputStream(); ByteArrayOutputStream b=new ByteArrayOutputStream()){byte[] buf=new byte[2048];int n;while((n=in.read(buf))!=-1){if(b.size()+n>MAX)throw new IOException("Response too large");b.write(buf,0,n);}return new String(b.toByteArray(),StandardCharsets.UTF_8);}
        }finally{c.disconnect();}
    }
}
