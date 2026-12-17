package ch.bob.degirocompanion;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Bundle;

/** Explicit, user-confirmed write to a display-only preference, no broker/service access. */
public final class BobUiBridgeActivity extends Activity {
 private static final String PREF="bob_display_bridge_v1", REV="revision", SHOW="show_refresh_timestamp";
 private static SharedPreferences prefs(Context c){return c.getSharedPreferences(PREF,Context.MODE_PRIVATE);}
 public static String statusSuffix(Context c){
  return prefs(c).getBoolean(SHOW,false)?"\nAnzeige aktualisiert: "+BobDisplayV2.timestamp(c):"";
 }
 private boolean trusted(){return OwnerBridgeTrust.trusted(this,BobUiProtocol.ACTION);}
 @Override public void onCreate(Bundle b){
  super.onCreate(b);setResult(RESULT_CANCELED);if(b!=null||getIntent()==null){finish();return;}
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
