package ch.bob.degirocompanion;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.KeyguardManager;
import android.content.Intent;
import android.os.Bundle;
import android.view.WindowManager;
public final class BobOwnerV25Activity extends Activity {
 private static final int CREDENTIAL=250;
 private BobSecurityV25Protocol.Message q;
 private BobSecurityV25Protocol.State observed;
 private boolean authenticated;
 private long authAt;
 private boolean trusted(){return OwnerBridgeTrust.trusted(this,BobSecurityV25Protocol.ACTION);}
 @Override public void onCreate(Bundle b){
  super.onCreate(b);setResult(RESULT_CANCELED);getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
  try{
   if(b!=null||!trusted()){finish();return;}
   q=BobSecurityV25Protocol.parse(getIntent().getStringExtra(BobSecurityV25Protocol.EXTRA));
   observed=BobSecurityV25Store.read(this);
   if("read".equals(q.mode)){
    if(!OwnerBridgeTrust.requiresReadCredential(getCallingPackage(),BobSecurityV25Protocol.enabled(observed.bits,BobSecurityV25Protocol.AUTH_READ))){reply(observed);return;}
   }else BobSecurityV25Protocol.next(observed,q,true,true,true); // validation only, no write
   KeyguardManager km=(KeyguardManager)getSystemService(KEYGUARD_SERVICE);
   if(km==null||!km.isDeviceSecure()||km.isDeviceLocked()){finish();return;}
   @SuppressWarnings("deprecation") Intent confirm=km.createConfirmDeviceCredentialIntent(OwnerBridgeTrust.V26.equals(getCallingPackage())?"Bob V26 · geschützte Verbindung":"Bob · Sicherheitsverwaltung","Bitte diese lokale Anfrage mit deiner Geräte-Anmeldung bestätigen.");
   if(confirm==null){finish();return;}startActivityForResult(confirm,CREDENTIAL);
  }catch(Exception e){finish();}
 }
 private static String label(int bits,int flag){return BobSecurityV25Protocol.enabled(bits,flag)?"AN":"AUS";}
 private String summary(int b){return "Zusätzliche Anmeldung beim Lesen: "+label(b,1)+"\nNur lokale KI: "+label(b,2)+"\nOwner-Schreibsperre: "+label(b,4)+"\nKünstliche Orderlabore sperren: "+label(b,8);}
 @Override protected void onActivityResult(int request,int result,Intent data){
  super.onActivityResult(request,result,data);
  if(request!=CREDENTIAL||result!=RESULT_OK||!trusted()||q==null||isFinishing()){finish();return;}
  authenticated=true;authAt=android.os.SystemClock.elapsedRealtime();
  try{
   if(!observed.equalsState(BobSecurityV25Store.read(this))){finish();return;}
   if("read".equals(q.mode)){reply(observed);return;}
   BobSecurityV25Protocol.State next=BobSecurityV25Protocol.next(observed,q,true,authenticated,true);
   new AlertDialog.Builder(this).setTitle("Bob · Zusatzschutz ändern")
    .setMessage(summary(next.bits)+"\n\nNur zusätzliche lokale Einstellungen. Echtgeldschutz, Brokerfreigaben, DEGIRO-Einlesung und Grundberechtigungen unverändert.")
    .setNegativeButton("Abbrechen",(d,w)->finish()).setOnCancelListener(d->finish())
    .setPositiveButton("Speichern",(d,w)->{
     try{
      if(!authenticated||android.os.SystemClock.elapsedRealtime()-authAt>60000L||!trusted()||isFinishing()||((KeyguardManager)getSystemService(KEYGUARD_SERVICE)).isDeviceLocked()||!observed.equalsState(BobSecurityV25Store.read(this))){finish();return;}
      // Do not alter the optional AI restriction during a live general workflow.
      if(((observed.bits^next.bits)&BobSecurityV25Protocol.LOCAL_AI)!=0&&!BobV25WorkflowIdle.isIdle()){finish();return;}
      reply(BobSecurityV25Store.commit(this,q,true,authenticated,true));
     }catch(Exception e){finish();}
    }).show();
  }catch(Exception e){finish();}
 }
 private void reply(BobSecurityV25Protocol.State s){setResult(RESULT_OK,new Intent().putExtra(BobSecurityV25Protocol.RESULT,BobSecurityV25Protocol.result(q.id,s)));finish();}
}
