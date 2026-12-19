package ch.robert.bobowner151;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.*;
import android.os.*;
import android.view.*;
import android.widget.*;
import android.graphics.Color;
import java.net.URL;
import javax.net.ssl.HttpsURLConnection;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.security.cert.Certificate;
import java.util.concurrent.Executors;
import java.util.concurrent.ExecutorService;
import org.json.*;

/** Real native owner UI. Fixed TLS endpoint; never shares a private key or exposes a WebView method. */
public final class V44PolicyActivity extends Activity {
 private static final String ROOT="https://bob-owner-policy-v44.robsimon.workers.dev";
 private static final String ALIAS="bob_v44_policy_approval";
 private final ExecutorService io=Executors.newSingleThreadExecutor();
 private V44PolicyClient client; private LinearLayout panel; private TextView status,detail;
 private Spinner limit,window,retention,role; private EditText challenge;
 private Button health,enroll,export,read,preview,apply,restore,journal;
 private boolean busy=false,closed=false; private int revision=-1;
 private String draftId=null,draftDigest=null,draftText=null;private CancellationSignal cancellation;
 @Override public void onCreate(Bundle saved){super.onCreate(saved);
  try{client=new V44PolicyClient(new URL(ROOT+"/v44/policy"),"bob-owner-v44-policy");}catch(Exception e){finish();return;}
  ScrollView scroll=new ScrollView(this);scroll.setBackgroundColor(0xff111a20);scroll.setFitsSystemWindows(true);
  panel=new LinearLayout(this);panel.setOrientation(LinearLayout.VERTICAL);panel.setPadding(24,24,24,24);scroll.addView(panel);setContentView(scroll);
  label("V44 · Geschützte Serververwaltung",23);label("Nur virtuelle Testwerte und Metadaten – keine Echtgeldorder, keine Änderung an Anmeldung, Datenschutz oder Brokerrechten.",16);
  status=label("Serverstatus noch nicht geprüft.",16);
  health=button("HTTPS-Serverstatus prüfen",()->health());
  label("Persönlichen Geräteschlüssel registrieren",19);
  label("Erst nach Erhalt einer einmaligen 64-stelligen Betreiber-Prüfzeichenfolge. Die öffentliche Attestierung wird nur auf ausdrücklichen Wunsch kopiert.",15);
  challenge=new EditText(this);challenge.setTextColor(Color.WHITE);challenge.setHintTextColor(0xffa7b8be);challenge.setHint("Einmaliger Prüfcode (64 Hex-Zeichen)");challenge.setSingleLine();panel.addView(challenge);
  enroll=button("Geräteschlüssel erstellen",()->enroll());export=button("Öffentlichen Attestierungsbeleg kopieren",()->exportChain());
  label("Geprüfte Verwaltung",19);
  read=button("Geschützten aktuellen Stand lesen",()->request("read",client.read()));
  limit=select("Virtuelles Testlimit",new String[]{"25","50","100","250","500","1000"});
  window=select("Freigabefrist (Sekunden)",new String[]{"60","120","300"});
  retention=select("Sichtbare Protokollrevisionen",new String[]{"5","10","20"});
  role=select("Metadatenrolle",new String[]{"read","review"});
  preview=button("Änderung serverseitig prüfen",()->{try{request("preview",client.preview(revision,Integer.parseInt(selected(limit)),Integer.parseInt(selected(window)),Integer.parseInt(selected(retention)),selected(role)));}catch(Exception e){message("Zuerst aktiven Stand lesen.");}});
  restore=button("Vorversion prüfen",()->{try{request("restore-preview",client.restorePreview(revision));}catch(Exception e){message("Zuerst aktiven Stand lesen.");}});
  detail=label("",15);detail.setTextIsSelectable(true);
  apply=button("Exakten Entwurf persönlich freigeben",()->confirmApply());
  journal=button("Geschütztes Änderungsprotokoll lesen",()->request("journal",client.journal()));
  button("Zurück zu Bob Owner",()->finish());refresh();health();
 }
 private TextView label(String s,int size){TextView t=new TextView(this);t.setTextColor(0xffe8f3f3);t.setTextSize(size);t.setPadding(0,15,0,12);t.setText(s);panel.addView(t);return t;}
 private Button button(String title,Runnable fn){Button b=new Button(this);b.setAllCaps(false);b.setText(title);b.setOnClickListener(v->{if(!busy)fn.run();});panel.addView(b,new LinearLayout.LayoutParams(-1,-2));return b;}
 private Spinner select(String name,String[] items){label(name,16);Spinner s=new Spinner(this);ArrayAdapter<String> a=new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,items);s.setAdapter(a);s.setBackgroundColor(0xffb3d4cb);panel.addView(s,new LinearLayout.LayoutParams(-1,-2));return s;}
 private String selected(Spinner s){return String.valueOf(s.getSelectedItem());}
 private void set(Spinner s,String value){for(int i=0;i<s.getCount();i++)if(value.equals(String.valueOf(s.getItemAtPosition(i)))){s.setSelection(i);return;}}
 private void message(String s){status.setText(s);}
 private void refresh(){if(closed)return;health.setEnabled(!busy);enroll.setEnabled(!busy);export.setEnabled(!busy);read.setEnabled(!busy);preview.setEnabled(!busy&&revision>=0);restore.setEnabled(!busy&&revision>=0);journal.setEnabled(!busy&&revision>=0);apply.setEnabled(!busy&&draftId!=null);for(Spinner s:new Spinner[]{limit,window,retention,role})s.setEnabled(!busy);challenge.setEnabled(!busy);}
 private void clearDraft(){draftId=draftDigest=draftText=null;}
 private void done(String msg){if(closed)return;busy=false;message(msg);refresh();}
 private void health(){busy=true;refresh();message("HTTPS-Verbindung wird geprüft …");io.execute(()->{String msg;
   try{HttpsURLConnection c=(HttpsURLConnection)new URL(ROOT+"/health").openConnection();try{c.setInstanceFollowRedirects(false);c.setConnectTimeout(8000);c.setReadTimeout(8000);if(c.getResponseCode()!=200)throw new IOException();try(InputStream in=c.getInputStream();ByteArrayOutputStream b=new ByteArrayOutputStream()){byte[] data=new byte[512];int n;while((n=in.read(data))!=-1){if(b.size()+n>4096)throw new IOException();b.write(data,0,n);}JSONObject j=new JSONObject(new String(b.toByteArray(),StandardCharsets.UTF_8));if(!j.getBoolean("ok")||!"44".equals(j.getString("version")))throw new IOException();msg="HTTPS bestätigt. "+("configured".equals(j.optString("enrollment"))?"Server-Schlüssel konfiguriert; persönliche Prüfung notwendig.":"Geschützter Zugriff noch gesperrt: Geräteanmeldung notwendig.");}}finally{c.disconnect();}}
   catch(Exception e){msg="Serverstatus nicht bestätigt; kein Schreibzugriff.";}final String result=msg;runOnUiThread(()->done(result));});}
 private void enroll(){String s=challenge.getText().toString().trim();if(!s.matches("[0-9a-fA-F]{64}")){message("Gültigen einmaligen Betreiber-Prüfcode eingeben.");return;}
  new AlertDialog.Builder(this).setTitle("Geräteschlüssel erzeugen?").setMessage("Ein neuer hardwaregebundener Schlüssel wird im Android-Keystore erzeugt. Ein vorhandener Schlüssel wird niemals ersetzt. Die Registrierung muss separat vom Betreiber geprüft werden.").setNegativeButton("Abbrechen",null).setPositiveButton("Erzeugen",(d,w)->{busy=true;refresh();byte[] bytes=new byte[32];for(int i=0;i<32;i++)bytes[i]=(byte)Integer.parseInt(s.substring(i*2,i*2+2),16);io.execute(()->{String msg;try{V44AndroidApproval.enroll(bytes);msg="Schlüssel erstellt. Öffentlichen Attestierungsbeleg kopieren und privat zur Prüfung vorlegen.";}catch(Exception e){msg="Schlüssel konnte nicht neu erstellt werden (vorhanden oder Geräteanforderung nicht erfüllt). Kein Austausch.";}final String m=msg;runOnUiThread(()->done(m));});}).show();
 }
 private void exportChain(){
  new AlertDialog.Builder(this).setTitle("Öffentlichen Prüfbeleg kopieren?").setMessage("Nur Zertifikate der Geräteattestierung, niemals der private Schlüssel. Ausschließlich dem vertrauenswürdigen Betreiber privat übergeben.").setNegativeButton("Abbrechen",null).setPositiveButton("Kopieren",(d,w)->{busy=true;refresh();io.execute(()->{try{KeyStore ks=KeyStore.getInstance("AndroidKeyStore");ks.load(null);Certificate[] chain=ks.getCertificateChain(ALIAS);if(chain==null||chain.length<2)throw new Exception();JSONArray certs=new JSONArray();for(Certificate cert:chain)certs.put(android.util.Base64.encodeToString(cert.getEncoded(),android.util.Base64.NO_WRAP));String data=new JSONObject().put("version",44).put("audience","bob-owner-v44-policy").put("chain",certs).toString();runOnUiThread(()->{if(closed)return;((ClipboardManager)getSystemService(CLIPBOARD_SERVICE)).setPrimaryClip(ClipData.newPlainText("V44 öffentliche Attestierung",data));done("Öffentlicher Prüfbeleg kopiert. Noch keine Serverfreigabe.");});}catch(Exception e){runOnUiThread(()->done("Kein vollständiger Geräteprüfbeleg vorhanden."));}});}).show();
 }
 private void confirmApply(){if(draftId==null)return;
  String id=draftId,digest=draftDigest,shown=draftText;new AlertDialog.Builder(this).setTitle("Exakten geprüften Serverentwurf übernehmen?").setMessage(shown+"\n\nSHA-256: "+digest+"\n\nPersönliche Gerätefreigabe erforderlich.").setNegativeButton("Abbrechen",null).setPositiveButton("Persönlich freigeben",(d,w)->{if(id.equals(draftId)&&digest.equals(draftDigest))request("apply",client.apply(id,digest));}).show();
 }
 private void request(String action,V44PolicyClient.Request r){
  if(busy||closed)return;if(Build.VERSION.SDK_INT<30){message("Android 11 oder neuer erforderlich.");return;}
  if(!action.equals("apply"))clearDraft();
  busy=true;refresh();message("Persönliche Gerätefreigabe erforderlich.");
  try{cancellation=V44AndroidApproval.approve(this,r,new V44AndroidApproval.Result(){
   public void approved(byte[] sig){if(closed)return;message("Signierte Anfrage wird geprüft …");io.execute(()->{try{String reply=client.exchange(r,sig);JSONObject j=new JSONObject(reply);if(!j.getBoolean("ok"))throw new IOException();JSONObject result=j.getJSONObject("result");runOnUiThread(()->handle(action,result));}catch(Exception e){runOnUiThread(()->{clearDraft();revision=-1;detail.setText("");done("Serverbestätigung fehlt. Kein automatischer Schreibversuch. Geschützten aktuellen Stand erneut lesen.");});}});}
   public void rejected(){if(closed)return;clearDraft();done("Persönliche Freigabe abgebrochen; nichts übernommen.");}
  });}catch(Exception e){clearDraft();done("Kein registrierter Geräteschlüssel oder keine sichere Gerätefreigabe verfügbar.");}
 }
 private void handle(String action,JSONObject data){if(closed)return;
  try{if(action.endsWith("preview")){JSONObject d=data.getJSONObject("draft");String id=d.getString("id"),hash=data.getString("digest");if(!id.matches("[a-f0-9]{32}")||!hash.matches("[a-f0-9]{64}")||d.getInt("revision")!=revision)throw new JSONException("revision");JSONObject tests=d.getJSONObject("tests");if(tests.length()!=10)throw new JSONException("tests");java.util.Iterator<String> names=tests.keys();while(names.hasNext())if(!tests.getBoolean(names.next()))throw new JSONException("test failed");draftId=id;draftDigest=hash;draftText=d.toString(2);detail.setText(draftText+"\nSHA-256: "+hash);done("Serverentwurf geprüft. Noch nicht übernommen.");}
   else if(action.equals("journal")){detail.setText(data.toString(2));done("Protokoll vom Server rückgelesen.");}
   else{clearDraft();revision=data.getInt("revision");JSONObject p=data.getJSONObject("policy");set(limit,p.getString("limit"));set(window,p.getString("window"));set(retention,p.getString("retention"));set(role,p.getString("role"));detail.setText(data.toString(2));done(action.equals("apply")?"Server meldet Übernahme. Für unabhängigen Nachweis aktuellen Stand erneut lesen.":"Serverstand bestätigt, Revision "+revision+".");}}
  catch(Exception ex){clearDraft();revision=-1;detail.setText("");done("Serverantwort unvollständig. Kein bestätigter Stand.");}
 }
 @Override protected void onDestroy(){closed=true;if(cancellation!=null)cancellation.cancel();io.shutdownNow();super.onDestroy();}
}
