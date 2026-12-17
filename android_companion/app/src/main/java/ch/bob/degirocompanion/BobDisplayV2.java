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
import java.security.MessageDigest;
import java.text.DateFormat;
import java.util.Date;
import java.util.Locale;
public final class BobDisplayV2 {
 private static final String CLIENT="ch.robert.bobowner151", PIN="91a68cf757e68ed32d9b4a3ca91bf8edd26f9a000d5226c29ed1261fd7d992bc";
 private static SharedPreferences prefs(Context c){return c.getSharedPreferences("bob_display_bridge_v2",Context.MODE_PRIVATE);}
 private static String format(SharedPreferences p){return p.getString("format","full");}
 private static String size(SharedPreferences p){return p.getString("size","normal");}
 public static float textSize(Context c){String s=size(prefs(c));return "xlarge".equals(s)?20f:"large".equals(s)?18f:16f;}
 public static String timestamp(Context c){String f=format(prefs(c));DateFormat d="date".equals(f)?DateFormat.getDateInstance():"time".equals(f)?DateFormat.getTimeInstance():DateFormat.getDateTimeInstance();return d.format(new Date());}
 @SuppressWarnings("deprecation") private static boolean trusted(Activity a){
  if(!CLIENT.equals(a.getCallingPackage())||!BobDisplayV2Protocol.ACTION.equals(a.getIntent().getAction()))return false;
  try{PackageInfo p=a.getPackageManager().getPackageInfo(CLIENT,Build.VERSION.SDK_INT>=28?PackageManager.GET_SIGNING_CERTIFICATES:PackageManager.GET_SIGNATURES);
   Signature[] s=Build.VERSION.SDK_INT>=28?(p.signingInfo==null?null:p.signingInfo.getApkContentsSigners()):p.signatures;if(s==null||s.length!=1)return false;
   StringBuilder h=new StringBuilder();for(byte b:MessageDigest.getInstance("SHA-256").digest(s[0].toByteArray()))h.append(String.format(Locale.ROOT,"%02x",b&255));return PIN.equals(h.toString());
  }catch(Exception e){return false;}
 }
 private static void reply(Activity a,String id,SharedPreferences p){a.setResult(Activity.RESULT_OK,new Intent().putExtra(BobDisplayV2Protocol.RESULT,BobDisplayV2Protocol.result(id,p.getInt("rev",0),format(p),size(p))));a.finish();}
 public static void handle(Activity a){a.setResult(Activity.RESULT_CANCELED);
  try{if(!trusted(a)){a.finish();return;}BobDisplayV2Protocol.Message q=BobDisplayV2Protocol.parse(a.getIntent().getStringExtra(BobDisplayV2Protocol.EXTRA));SharedPreferences p=prefs(a);
   if("read".equals(q.mode)){reply(a,q.id,p);return;}
   if(!"set".equals(q.mode)||p.getInt("rev",0)!=q.rev||(q.format.equals(format(p))&&q.size.equals(size(p)))){a.finish();return;}
   String f="date".equals(q.format)?"Datum":"time".equals(q.format)?"Uhrzeit":"Datum und Uhrzeit",s="xlarge".equals(q.size)?"sehr groß":"large".equals(q.size)?"groß":"normal";
   new AlertDialog.Builder(a).setTitle("Bob · Anzeige aktualisieren").setMessage("Zeitformat: "+f+"; Status-Schrift: "+s+". Nur Startseitenanzeige. Kein Handel und keine Änderung am Lesedienst.")
    .setNegativeButton("Abbrechen",(d,w)->a.finish()).setOnCancelListener(d->a.finish()).setPositiveButton("Übernehmen",(d,w)->{
     try{if(!trusted(a)||p.getInt("rev",0)!=q.rev){a.finish();return;}
      if(p.edit().putString("format",q.format).putString("size",q.size).putInt("rev",q.rev+1).commit()&&p.getInt("rev",0)==q.rev+1&&q.format.equals(format(p))&&q.size.equals(size(p)))reply(a,q.id,p);else a.finish();
     }catch(Exception e){a.finish();}
    }).show();
  }catch(Exception e){a.finish();}
 }
}
