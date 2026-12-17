package ch.bob.degirocompanion;

import java.nio.charset.StandardCharsets;
import java.security.*;
import java.util.*;

/**
 * Bounded, duplicate-free response decoder for the two exact handset wire
 * schemas. The server emits only plain ASCII protocol tokens, positive
 * decimal integers and booleans. Reject all unsupported JSON (including
 * escaped key aliases, arrays, nulls, fractional numbers and Unicode) rather
 * than letting a permissive parser collapse duplicate fields.
 *
 * An observed version and even a signed receipt are NOT cleanup authority.
 * Cleanup still independently verifies the pinned enrollment, live protection
 * snapshot, original bytes, provider version, receipt freshness and budget.
 */
final class HandsetArchiveResponse {
    static final int MAX_BYTES=32768;
    private static final int MAX_FIELDS=32,MAX_STRING=2048;
    static final class Proof {
        final Map<String,Object> receipt;
        final String signature;
        private Proof(Map<String,Object> receipt,String signature){
            this.receipt=Collections.unmodifiableMap(new LinkedHashMap<>(receipt));
            this.signature=signature;
        }
    }
    static String observedVersion(HandsetArchiveRequest.Request request,byte[] response)
            throws GeneralSecurityException {
        require(request!=null&&("/v1/archive".equals(request.path)||"/v1/status".equals(request.path)));
        return request.observedVersion(decode(response));
    }
    static Proof recoveryProof(HandsetArchiveRequest.Request request,byte[] response,PublicKey pinnedReceipt,long now)
            throws GeneralSecurityException {
        require(request!=null&&"/v1/restore-proof".equals(request.path)&&pinnedReceipt!=null&&now>0);
        Map<String,Object> outer=decode(response);
        require(outer.keySet().equals(new HashSet<>(Arrays.asList("receipt","signature",
                "externalRestoreVerified","deletionPermitted"))));
        require(Boolean.TRUE.equals(outer.get("externalRestoreVerified"))&&Boolean.FALSE.equals(outer.get("deletionPermitted"))
                &&outer.get("receipt") instanceof Map&&outer.get("signature") instanceof String);
        @SuppressWarnings("unchecked")
        Map<String,Object> receipt=(Map<String,Object>)outer.get("receipt");
        String signature=(String)outer.get("signature");
        byte[] canonical=HandsetListArchiveEnvelope.receiptBytes(receipt);
        require(request.manifestSha.equals(receipt.get("manifestSha256"))&&request.objectKey.equals(receipt.get("objectKey"))
                &&Objects.equals(request.headers.get("X-Bob-Object-Version"),receipt.get("objectVersion"))
                &&request.ciphertextBytes==((Number)receipt.get("ciphertextBytes")).longValue()
                &&HandsetListArchiveEnvelope.keyId(pinnedReceipt).equals(receipt.get("receiptKeyId")));
        long at=((Number)receipt.get("restoreAtMs")).longValue();
        require(at<=now&&now-at<=600_000L);
        require(signature.length()<=2048&&signature.matches("[A-Za-z0-9_-]+"));
        byte[] sig;
        try{sig=Base64.getUrlDecoder().decode(signature);}catch(IllegalArgumentException e){throw bad();}
        require(sig.length>0&&sig.length<=1024&&Base64.getUrlEncoder().withoutPadding().encodeToString(sig).equals(signature));
        Signature verifier=Signature.getInstance("SHA256withRSA");
        verifier.initVerify(pinnedReceipt);verifier.update(canonical);require(verifier.verify(sig));
        return new Proof(receipt,signature);
    }
    private static Map<String,Object> decode(byte[] response)throws GeneralSecurityException {
        require(response!=null&&response.length>0&&response.length<=MAX_BYTES);
        for(byte b:response)require(b>=0); // exact ASCII subset; no malformed UTF-8 replacements
        Parser p=new Parser(new String(response,StandardCharsets.US_ASCII));
        Map<String,Object> result=p.object(1);p.ws();require(p.pos==p.data.length());
        return result;
    }
    private static final class Parser {
        final String data;int pos,fields;
        Parser(String data){this.data=data;}
        void ws(){while(pos<data.length()){char c=data.charAt(pos);if(c!=' '&&c!='\t'&&c!='\r'&&c!='\n')break;pos++;}}
        boolean take(char c){ws();if(pos<data.length()&&data.charAt(pos)==c){pos++;return true;}return false;}
        void expect(char c)throws GeneralSecurityException {require(take(c));}
        Map<String,Object> object(int depth)throws GeneralSecurityException {
            require(depth<=2);expect('{');Map<String,Object> out=new LinkedHashMap<>();
            if(take('}'))return out;
            do{
                require(++fields<=MAX_FIELDS);
                String key=token();
                require(!key.isEmpty()&&!out.containsKey(key));
                expect(':');out.put(key,value(depth));
            }while(take(','));
            expect('}');return out;
        }
        Object value(int depth)throws GeneralSecurityException {
            ws();require(pos<data.length());char c=data.charAt(pos);
            if(c=='{')return object(depth+1);
            if(c=='"')return token();
            if(data.startsWith("true",pos)){pos+=4;return Boolean.TRUE;}
            if(data.startsWith("false",pos)){pos+=5;return Boolean.FALSE;}
            if(c>='0'&&c<='9'){
                int start=pos;while(pos<data.length()&&data.charAt(pos)>='0'&&data.charAt(pos)<='9')pos++;
                require(pos-start<=15&&(pos-start==1||c!='0'));
                try{return Long.valueOf(data.substring(start,pos));}catch(NumberFormatException e){throw bad();}
            }
            throw bad();
        }
        String token()throws GeneralSecurityException {
            expect('"');int start=pos;
            while(pos<data.length()&&data.charAt(pos)!='"'){
                char c=data.charAt(pos++);
                require((c>='a'&&c<='z')||(c>='A'&&c<='Z')||(c>='0'&&c<='9')
                    ||c=='_'||c=='-'||c=='/');
                require(pos-start<=MAX_STRING);
            }
            require(pos<data.length());
            String out=data.substring(start,pos);pos++;return out;
        }
    }
    private static GeneralSecurityException bad(){return new GeneralSecurityException("archive-response-not-authorized");}
    private static void require(boolean ok)throws GeneralSecurityException {if(!ok)throw bad();}
    private HandsetArchiveResponse(){}
}
