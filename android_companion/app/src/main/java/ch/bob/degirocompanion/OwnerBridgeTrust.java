package ch.bob.degirocompanion;
import android.app.Activity;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.os.Build;
import java.security.MessageDigest;
import java.util.Locale;
/** Explicitly scoped, pinned app identities. No trust-on-first-use or wildcard. */
final class OwnerBridgeTrust {
 static final String V26="ch.robert.bobowner26";
 static final String V25="ch.robert.bobowner151";
 static final String SECURITY="ch.robert.bobsecuritycontrol";
 static final String PIN26="005a803ebfc57b539e5e3686821b7e6264d78c178dd1a8f4c0d4523e5bb2b5f6";
 static final String PIN25="91a68cf757e68ed32d9b4a3ca91bf8edd26f9a000d5226c29ed1261fd7d992bc";
 static final String PIN_SECURITY="e75fba2aadad12df267d4d9f72ef1cdf0a39e852093ff0c7e9eb88db2c04d81c";
 private OwnerBridgeTrust(){}
 static String pin(String pkg,String action){
  boolean display1=BobUiProtocol.ACTION.equals(action);
  boolean other=BobDisplayV2Protocol.ACTION.equals(action)||BobDisplayV3Protocol.ACTION.equals(action)||BobSecurityV25Protocol.ACTION.equals(action);
  if(V26.equals(pkg)&&(display1||other||OwnerOfflineBudgetProtocol.ACTION.equals(action)))return PIN26;
  if(V25.equals(pkg)&&other)return PIN25;
  if(SECURITY.equals(pkg)&&display1)return PIN_SECURITY;
  return null;
 }
 static boolean matches(String pkg,String action,String certificate,int signerCount){
  String expected=pin(pkg,action);
  return signerCount==1&&expected!=null&&expected.equals(certificate);
 }
 static boolean requiresReadCredential(String pkg,boolean optionalAuth){
  // New V26 always requires the device credential for this security channel, including readback.
  return V26.equals(pkg)||optionalAuth;
 }
 @SuppressWarnings("deprecation") static boolean trusted(Activity a,String action){
  try{
   if(a.getIntent()==null||!action.equals(a.getIntent().getAction()))return false;
   String pkg=a.getCallingPackage();
   if(pin(pkg,action)==null)return false;
   PackageInfo p=a.getPackageManager().getPackageInfo(pkg,Build.VERSION.SDK_INT>=28?PackageManager.GET_SIGNING_CERTIFICATES:PackageManager.GET_SIGNATURES);
   Signature[] sig=Build.VERSION.SDK_INT>=28?(p.signingInfo==null?null:p.signingInfo.getApkContentsSigners()):p.signatures;
   if(sig==null||sig.length!=1)return false;
   StringBuilder h=new StringBuilder();for(byte b:MessageDigest.getInstance("SHA-256").digest(sig[0].toByteArray()))h.append(String.format(Locale.ROOT,"%02x",b&255));
   return matches(pkg,action,h.toString(),sig.length);
  }catch(Exception e){return false;}
 }
}
