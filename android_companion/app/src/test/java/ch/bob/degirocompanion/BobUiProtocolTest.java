package ch.bob.degirocompanion;
public final class BobUiProtocolTest {
 @org.junit.Test public void strictRoundTrip(){main(new String[0]);}
 static void check(boolean b){if(!b)throw new AssertionError();}
 static void bad(Runnable r){try{r.run();throw new AssertionError();}catch(IllegalArgumentException expected){}}
 public static void main(String[] args){
  String id="request-123";
  BobUiProtocol.Message a=BobUiProtocol.parse(BobUiProtocol.read(id));check(a.mode.equals("read"));
  check(BobUiProtocol.verify(a,BobUiProtocol.result(id,0,false)).revision==0);
  BobUiProtocol.Message b=BobUiProtocol.parse(BobUiProtocol.set(id,0,true));check(b.show&&b.revision==0);
  check(BobUiProtocol.verify(b,BobUiProtocol.result(id,1,true)).show);
  bad(()->BobUiProtocol.verify(b,BobUiProtocol.result(id,1,false)));
  bad(()->BobUiProtocol.verify(b,BobUiProtocol.result(id,0,true)));
  bad(()->BobUiProtocol.verify(b,BobUiProtocol.result("other-1234",1,true)));
  for(String s:new String[]{"BOBUI1|request-123|set|0|2","BOBUI1|request-123|set|0|1|extra","BOBUI1|request-123|set|-1|1","BOBUI1|request-123|trade|0|1","BOBUI1|short|read","BOBUI1|request-123|set|999999999|1"})bad(()->BobUiProtocol.parse(s));
  System.out.println("PASS Bob display protocol: strict commands, revisions, nonce and acknowledged value (13 cases).");
 }
}
