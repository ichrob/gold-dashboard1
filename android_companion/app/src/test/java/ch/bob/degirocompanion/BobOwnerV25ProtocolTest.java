package ch.bob.degirocompanion;
import org.junit.Test;
public class BobOwnerV25ProtocolTest {
 static int n=0;
 static final String ID="01234567-1234-1234-1234-123456789abc";
 static void pass(boolean b,String m){if(!b)throw new AssertionError(m);n++;}
 static void denied(Runnable r,String m){try{r.run();throw new AssertionError(m);}catch(IllegalArgumentException expected){n++;}}
 @Test public void verifiesAllBoundedTransitions(){
  n=0;
  BobSecurityV25Protocol.State initial=BobSecurityV25Protocol.initial();pass(initial.bits==1&&initial.rev==0&&initial.previous==-1,"default");
  // all 16 states with each AN and AUS, 64 transitions, locked transitions correctly refused
  for(int b=0;b<16;b++){
   BobSecurityV25Protocol.State s=new BobSecurityV25Protocol.State(1,b,b^1);
   pass(BobSecurityV25Protocol.decode(s.encode()).equalsState(s),"serialize");
   for(int flag:new int[]{1,2,4,8}){
    final int desired=b^flag;
    BobSecurityV25Protocol.Message q=BobSecurityV25Protocol.parse(BobSecurityV25Protocol.change(ID,s,desired));
    if((b&4)!=0&&flag!=4){denied(()->BobSecurityV25Protocol.next(s,q,true,true,true),"lock block");continue;}
    BobSecurityV25Protocol.State next=BobSecurityV25Protocol.next(s,q,true,true,true);
    pass(next.bits==desired&&next.rev==2&&next.previous==b,"transition");
    pass(BobSecurityV25Protocol.verify(q,BobSecurityV25Protocol.result(ID,next)).equalsState(next),"ack");
    BobSecurityV25Protocol.Message rb=BobSecurityV25Protocol.parse(BobSecurityV25Protocol.restore(ID,next));
    pass(BobSecurityV25Protocol.next(next,rb,true,true,true).bits==b,"rollback");
    denied(()->BobSecurityV25Protocol.next(s,q,false,true,true),"caller");
    denied(()->BobSecurityV25Protocol.next(s,q,true,false,true),"auth");
    denied(()->BobSecurityV25Protocol.next(s,q,true,true,false),"confirmation");
    denied(()->BobSecurityV25Protocol.next(next,q,true,true,true),"stale/replay");
    denied(()->BobSecurityV25Protocol.verify(q,BobSecurityV25Protocol.result(ID,new BobSecurityV25Protocol.State(3,desired,s.bits))),"wrong revision");
   }
  }
  for(String raw:new String[]{null,"","BOBSEC25|wrong|read","BOBSEC25|"+ID+"|read|1","BOBSEC25|"+ID+"|set|0|1|-1|16","BOBSEC25|"+ID+"|set|0|1|-1|-1","BOBSEC25|"+ID+"|trade","BOBSEC25|"+ID+"|set|1|1|1|2","BOBSEC25|"+ID+"|set|0|3|-1|2","BOBSEC25|"+ID+"|restore|0|1|-1","BOBSEC25|"+ID+"|set|01|1|0|2"})denied(()->BobSecurityV25Protocol.parse(raw),"invalid");
  pass(BobSecurityV25Protocol.verify(BobSecurityV25Protocol.parse(BobSecurityV25Protocol.read(ID)),BobSecurityV25Protocol.result(ID,initial)).equalsState(initial),"read");
  denied(()->BobSecurityV25Protocol.verify(BobSecurityV25Protocol.parse(BobSecurityV25Protocol.read(ID)),BobSecurityV25Protocol.result("11111111-1111-1111-1111-111111111111",initial)),"bad nonce");
  System.out.println("PASS "+n+" protocol/authorization/state/rollback assertions");
 }
}
