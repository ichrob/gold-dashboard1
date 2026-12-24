package ch.bob.degirocompanion;

import org.junit.Test;
public class OwnerOfflineBudgetProtocolTest {
 static final String ID="6446fa47-1003-4028-937c-2cb4488295c7";
 static int checks=0;
 static void check(boolean yes){checks++;if(!yes)throw new AssertionError("case "+checks);}
 @Test public void cases(){
  long now=100000L;
  check(OwnerOfflineBudgetProtocol.valid("500/1/407",ID,now,now,0));
  check(OwnerOfflineBudgetProtocol.valid("500/1/407",ID,now-30000,now,0));
  check(!OwnerOfflineBudgetProtocol.valid("500/1/407",ID,now-30001,now,0));
  check(!OwnerOfflineBudgetProtocol.valid("500/1/407",ID,now+1,now,0));
  check(!OwnerOfflineBudgetProtocol.valid("500/1/407",ID,now,now,now));
  check(!OwnerOfflineBudgetProtocol.valid("500/1/407",ID,now-1,now,now));
  check(!OwnerOfflineBudgetProtocol.valid("real-order",ID,now,now,0));
  check(!OwnerOfflineBudgetProtocol.valid(null,ID,now,now,0));
  check(!OwnerOfflineBudgetProtocol.valid("500/1/407",null,now,now,0));
  check(!OwnerOfflineBudgetProtocol.valid("500/1/407","wrong",now,now,0));
  check(!OwnerOfflineBudgetProtocol.valid("500/1/407",ID,0,now,0));
  check(!OwnerOfflineBudgetProtocol.valid("500/1/407",ID,Long.MIN_VALUE,now,0));
  check(OwnerOfflineBudgetProtocol.receipt(ID,ID,"LOCAL_CLICK_OK","Bestätigen",1,true));
  check(!OwnerOfflineBudgetProtocol.receipt(ID,"other","LOCAL_CLICK_OK","Bestätigen",1,true));
  check(!OwnerOfflineBudgetProtocol.receipt(ID,ID,"OTHER","Bestätigen",1,true));
  check(!OwnerOfflineBudgetProtocol.receipt(ID,ID,"LOCAL_CLICK_OK","Order",1,true));
  check(!OwnerOfflineBudgetProtocol.receipt(ID,ID,"LOCAL_CLICK_OK","Bestätigen",2,true));
  check(!OwnerOfflineBudgetProtocol.receipt(ID,ID,"LOCAL_CLICK_OK","Bestätigen",0,true));
  check(!OwnerOfflineBudgetProtocol.receipt(ID,ID,"LOCAL_CLICK_OK","Bestätigen",1,false));
  check(!OwnerOfflineBudgetProtocol.receipt(null,null,"LOCAL_CLICK_OK","Bestätigen",1,true));
 }
}
