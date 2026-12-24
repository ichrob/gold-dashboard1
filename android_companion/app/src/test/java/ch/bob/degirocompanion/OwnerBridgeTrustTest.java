package ch.bob.degirocompanion;
import org.junit.Test;
public final class OwnerBridgeTrustTest{
 static int n=0;
 static void check(boolean yes){n++;if(!yes)throw new AssertionError("case "+n);}
 @Test public void identityAndActionMatrix(){n=0;
  String[] packages={OwnerBridgeTrust.V26,OwnerBridgeTrust.V25,OwnerBridgeTrust.SECURITY,"ch.robert.bobowner26.evil",null,""};
  String[] actions={BobUiProtocol.ACTION,BobDisplayV2Protocol.ACTION,BobDisplayV3Protocol.ACTION,BobSecurityV25Protocol.ACTION,OwnerOfflineBudgetProtocol.ACTION,"unexpected",null,""};
  String[] pins={OwnerBridgeTrust.PIN26,OwnerBridgeTrust.PIN25,OwnerBridgeTrust.PIN_SECURITY,"bad",null,""};
  for(int i=0;i<packages.length;i++)for(int j=0;j<actions.length;j++)for(int k=0;k<pins.length;k++)for(int count:new int[]{0,1,2}){
   boolean allowed=count==1&&((i==0&&j<=4&&k==0)||(i==1&&j>=1&&j<=3&&k==1)||(i==2&&j==0&&k==2));
   check(OwnerBridgeTrust.matches(packages[i],actions[j],pins[k],count)==allowed);
  }
  check(OwnerBridgeTrust.requiresReadCredential(OwnerBridgeTrust.V26,false));
  check(OwnerBridgeTrust.requiresReadCredential(OwnerBridgeTrust.V26,true));
  check(!OwnerBridgeTrust.requiresReadCredential(OwnerBridgeTrust.V25,false));
  check(OwnerBridgeTrust.requiresReadCredential(OwnerBridgeTrust.V25,true));
  System.out.println(n+" identity, action, signer-count, and credential-policy checks passed");
 }
}
