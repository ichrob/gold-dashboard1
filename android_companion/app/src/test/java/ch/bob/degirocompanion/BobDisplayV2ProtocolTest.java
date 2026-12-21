package ch.bob.degirocompanion;
import org.junit.Test;
import static org.junit.Assert.*;

public class BobDisplayV2ProtocolTest {
 private static final String ID="12345678-1234-1234-1234-123456789abc", OTHER="12345678-1234-1234-1234-123456789abd";
 private static void reject(Runnable r){try {r.run();fail("Invalid input accepted");}catch(IllegalArgumentException expected){}}
 @Test public void readRoundtrip(){var q=BobDisplayV2Protocol.parse(BobDisplayV2Protocol.read(ID));var a=BobDisplayV2Protocol.verify(q,BobDisplayV2Protocol.result(ID,0,"full","normal"));assertEquals(0,a.rev);assertEquals("full",a.format);assertEquals("normal",a.size);}
 @Test public void allWhitelistedCombinations(){for(String f:new String[]{"full","date","time"})for(String s:new String[]{"normal","large","xlarge"}){var q=BobDisplayV2Protocol.parse(BobDisplayV2Protocol.set(ID,5,f,s));var a=BobDisplayV2Protocol.verify(q,BobDisplayV2Protocol.result(ID,6,f,s));assertEquals(6,a.rev);assertEquals(f,a.format);assertEquals(s,a.size);}}
 @Test public void malformedAndUnauthorisedFields(){reject(()->BobDisplayV2Protocol.parse(null));reject(()->BobDisplayV2Protocol.read("invalid"));reject(()->BobDisplayV2Protocol.set(ID,0,"trade","large"));reject(()->BobDisplayV2Protocol.set(ID,0,"time","admin"));reject(()->BobDisplayV2Protocol.set(ID,-1,"time","large"));reject(()->BobDisplayV2Protocol.set(ID,1000000000,"time","large"));reject(()->BobDisplayV2Protocol.parse("BOBUI2|"+ID+"|read|extra"));reject(()->BobDisplayV2Protocol.parse("BOBUI2|"+ID+"|set|01|date|large"));reject(()->BobDisplayV2Protocol.parse("BOBUI2|"+ID+"|set|9999999999|date|large"));}
 @Test public void rejectWrongReply(){var q=BobDisplayV2Protocol.parse(BobDisplayV2Protocol.set(ID,8,"time","large"));reject(()->BobDisplayV2Protocol.verify(q,BobDisplayV2Protocol.result(OTHER,9,"time","large")));reject(()->BobDisplayV2Protocol.verify(q,BobDisplayV2Protocol.result(ID,8,"time","large")));reject(()->BobDisplayV2Protocol.verify(q,BobDisplayV2Protocol.result(ID,9,"date","large")));reject(()->BobDisplayV2Protocol.verify(q,BobDisplayV2Protocol.result(ID,9,"time","normal")));reject(()->BobDisplayV2Protocol.verify(q,BobDisplayV2Protocol.read(ID)));}
 @Test public void v1ProtocolRemainsIndependent(){var q=BobUiProtocol.parse(BobUiProtocol.read(ID));assertEquals("read",q.mode);assertTrue(BobUiProtocol.verify(q,BobUiProtocol.result(ID,4,true)).show);assertNotEquals(BobUiProtocol.ACTION,BobDisplayV2Protocol.ACTION);reject(()->BobDisplayV2Protocol.parse(BobUiProtocol.read(ID)));reject(()->BobUiProtocol.parse(BobDisplayV2Protocol.read(ID)));}
}
