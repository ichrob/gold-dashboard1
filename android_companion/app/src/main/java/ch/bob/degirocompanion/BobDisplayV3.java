package ch.bob.degirocompanion;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
public final class BobDisplayV3 {
 private static SharedPreferences prefs(Context c){return c.getSharedPreferences("bob_display_bridge_v3",Context.MODE_PRIVATE);}
 private static String layout(SharedPreferences p){return p.getString("layout","standard");}
 private static String contrast(SharedPreferences p){return p.getString("contrast","normal");}
 public static boolean separateLines(Context c){return "lines".equals(layout(prefs(c)));}
 public static boolean strong(Context c){return "strong".equals(contrast(prefs(c)));}
 private static boolean trusted(Activity a){return OwnerBridgeTrust.trusted(a,BobDisplayV3Protocol.ACTION);}
 private static void reply(Activity a,String id,SharedPreferences p){a.setResult(Activity.RESULT_OK,new Intent().putExtra(BobDisplayV3Protocol.RESULT,BobDisplayV3Protocol.result(id,p.getInt("rev",0),layout(p),contrast(p))));a.finish();}
 public static void handle(Activity a){a.setResult(Activity.RESULT_CANCELED);
  try{if(!trusted(a)){a.finish();return;}BobDisplayV3Protocol.Message q=BobDisplayV3Protocol.parse(a.getIntent().getStringExtra(BobDisplayV3Protocol.EXTRA));SharedPreferences p=prefs(a);
   if("read".equals(q.mode)){reply(a,q.id,p);return;}
   if(!"set".equals(q.mode)||p.getInt("rev",0)!=q.rev||(q.layout.equals(layout(p))&&q.contrast.equals(contrast(p)))){a.finish();return;}
   String f="lines".equals(q.layout)?"einzelne Zeilen":"Standard",s="strong".equals(q.contrast)?"fett":"normal";
   new AlertDialog.Builder(a).setTitle("Bob · Statusdarstellung").setMessage("Anordnung: "+f+"; Schriftgewicht: "+s+". Alle Statusinformationen bleiben erhalten. Keine Änderung an Handel oder Lesedienst.")
    .setNegativeButton("Abbrechen",(d,w)->a.finish()).setOnCancelListener(d->a.finish()).setPositiveButton("Übernehmen",(d,w)->{
     try{if(!trusted(a)||p.getInt("rev",0)!=q.rev){a.finish();return;}
      if(p.edit().putString("layout",q.layout).putString("contrast",q.contrast).putInt("rev",q.rev+1).commit()&&p.getInt("rev",0)==q.rev+1&&q.layout.equals(layout(p))&&q.contrast.equals(contrast(p)))reply(a,q.id,p);else a.finish();
     }catch(Exception e){a.finish();}
    }).show();
  }catch(Exception e){a.finish();}
 }
}
