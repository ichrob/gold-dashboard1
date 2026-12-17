package ch.bob.degirocompanion;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.os.Build;
import android.os.Bundle;
import java.security.MessageDigest;

/** Explicit, user-confirmed write to a display-only preference, no broker/service access. */
public final class BobUiBridgeActivity extends Activity {
 private static final String CLIENT="ch.robert.bobsecuritycontrol";
 private static final String PIN="e75fba2aadad12df267d4d9f72ef1cdf0a39e852093ff0c7e9eb88db2c04d81c";
 private static final String PREF="bob_display_bridge_v1", REV="revision", SHOW="show_refresh_timestamp";
 private static SharedPreferences prefs(Context c){return c.getSharedPreferences(PREF,Context.MODE_PRIVATE);}
 public static String statusSuffix(Context c){
  return prefs(c).getBoolean(SHOW,false)?"\nAnzeige aktualisiert: "+BobDisplayV2.timestamp(c):"";
 }
 @SuppressWarnings("deprecation") private boolean trusted(){
  if(!CLIENT.equals(getCallingPackage())||!BobUiProtocol.ACTION.equals(getIntent().getAction()))return false;
  try{
   PackageInfo p=getPackageManager().getPackageInfo(CLIENT,Build.VERSION.SDK_INT>=28?PackageManager.GET_SIGNING_CERTIFICATES:PackageManager.GET_SIGNATURES);
   Signature[] sig=Build.VERSION.SDK_INT>=28?p.signingInfo.getApkContentsSigners():p.signatures;
   if(sig==null||sig.length!=1)return false;
   byte[] bytes=MessageDigest.getInstance("SHA-256").digest(sig[0].toByteArray());
   StringBuilder h=new StringBuilder();for(byte b:bytes)h.append(String.format(java.util.Locale.ROOT,"%02x",b&255));
   return PIN.equals(h.toString());
  }catch(Exception e){return false;}
 }
 @Override public void onCreate(Bundle b){
  super.onCreate(b);setResult(RESULT_CANCELED);
  if(BobDisplayV3Protocol.ACTION.equals(getIntent().getAction())){BobDisplayV3.handle(this);return;}
  if(BobDisplayV2Protocol.ACTION.equals(getIntent().getAction())){BobDisplayV2.handle(this);return;}
  try{
   if(!trusted()){finish();return;}
   BobUiProtocol.Message m=BobUiProtocol.parse(getIntent().getStringExtra(BobUiProtocol.EXTRA));
   SharedPreferences p=prefs(this);
   if("read".equals(m.mode)){reply(m.id,p);return;}
   if(!"set".equals(m.mode)||p.getInt(REV,0)!=m.revision||m.show==p.getBoolean(SHOW,false)){finish();return;}
   new AlertDialog.Builder(this).setTitle("Bob · Anzeigeeinstellung")
    .setMessage("Lokalen Aktualisierungszeitpunkt auf der Startseite "+(m.show?"anzeigen":"ausblenden")+"? Keine Änderung an Handel, Lesedienst oder Schutzregeln.")
    .setNegativeButton("Abbrechen",(d,w)->finish())
    .setPositiveButton("Übernehmen",(d,w)->{
     try{
      if(!trusted()||p.getInt(REV,0)!=m.revision){finish();return;}
      if(p.edit().putInt(REV,m.revision+1).putBoolean(SHOW,m.show).commit()&&p.getInt(REV,0)==m.revision+1&&p.getBoolean(SHOW,false)==m.show)reply(m.id,p);else finish();
     }catch(Exception e){finish();}
    }).setOnCancelListener(d->finish()).show();
  }catch(Exception e){finish();}
 }
 private void reply(String id,SharedPreferences p){setResult(RESULT_OK,new Intent().putExtra(BobUiProtocol.RESULT,BobUiProtocol.result(id,p.getInt(REV,0),p.getBoolean(SHOW,false))));finish();}
}
