package ch.bob.entwickler;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.view.View;
import android.view.WindowInsets;
import android.widget.*;
import org.json.JSONArray;
import org.json.JSONObject;
import java.text.DateFormat;
import java.util.Date;
import java.util.UUID;
import java.util.HashMap;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;

public class MainActivity extends Activity {
    private static final String REPO = "https://github.com/ichrob/gold-dashboard1";
    private static final int EXPORT_TASKS=701, IMPORT_TASKS=702;
    private static final int MAX_BACKUP_BYTES=2*1024*1024;
    private static final int MAX_TASKS=200;
    private boolean queueReadable=true;
    private SharedPreferences store;
    private JSONArray tasks;
    private EditText input;
    private LinearLayout list;
    private TextView notice;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        store = getSharedPreferences("developer_tasks", MODE_PRIVATE);
        try { tasks = new JSONArray(store.getString("queue", "[]")); }
        catch (Exception e) {
            tasks = new JSONArray();
            queueReadable=false;
            new AlertDialog.Builder(this).setMessage("Die lokale Auftragsliste konnte nicht gelesen werden. Sie bleibt unverändert. Bitte die vorhandenen Daten sichern, bevor die App zurückgesetzt wird.").setPositiveButton("OK", null).show();
        }
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(dp(20), dp(20), dp(20), dp(20));
        page.setBackgroundColor(Color.rgb(17,27,43));
        scroll.addView(page);
        page.setOnApplyWindowInsetsListener((v, insets) -> {
            if (android.os.Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                v.setPadding(dp(20)+bars.left,dp(20)+bars.top,dp(20)+bars.right,dp(20)+bars.bottom);
            } else {
                v.setPadding(dp(20),dp(20)+insets.getSystemWindowInsetTop(),dp(20),dp(20)+insets.getSystemWindowInsetBottom());
            }
            return insets;
        });
        setContentView(scroll);
        label(page,"BOB ENTWICKLER",26);
        label(page,"Deine persönliche Programmierzentrale",16);
        label(page,"Was möchtest du verändern?",20);
        input = new EditText(this);
        input.setHint("Zum Beispiel: Verbessere die Fehlerzentrale …");
        input.setMinLines(4);
        input.setGravity(android.view.Gravity.TOP);
        input.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE | android.text.InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        input.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(6000)});
        page.addView(input);
        button(page,"Auftrag starten",v -> addTask(true));
        button(page,"Nur lokal speichern",v -> addTask(false));
        notice = label(page,"Aufträge werden zuerst privat auf diesem Gerät gespeichert.",14);
        label(page,"Meine Aufträge",20);
        list = new LinearLayout(this);
        list.setOrientation(LinearLayout.VERTICAL);
        page.addView(list);
        label(page,"Auftragssicherung",20);
        button(page,"Alle Aufträge exportieren",v->exportTasks());
        button(page,"Aufträge aus Sicherung importieren",v->importTasks());
        label(page,"Sicherungsdateien enthalten Auftragstexte im Klartext. Privat aufbewahren. Ein Import startet keine Aufträge.",13);
        label(page,"Entwicklungswerkzeuge",20);
        button(page,"Quellcode öffnen",v -> open(REPO));
        button(page,"Alle offenen Bob-Aufgaben auf GitHub",v -> open(REPO+"/issues"));
        button(page,"Programmänderungen / Pull Requests",v -> open(REPO+"/pulls"));
        button(page,"Tests und APK-Builds",v -> open(REPO+"/actions"));
        button(page,"Veröffentlichte APKs",v -> open(REPO+"/releases"));
        button(page,"Lokale KI-Zentrale (optional)",v -> open("http://127.0.0.1:8765"));
        label(page,"Lokale Auftragsverwaltung mit Übergabe an die KI-Zentrale. Diese benötigt eine separat gestartete Python-Umgebung. Keine autonome Ausführung.",13);
        render();
    }
    private int dp(int value) {return Math.round(value*getResources().getDisplayMetrics().density);}
    private TextView label(LinearLayout parent,String text,int size) {
        TextView v=new TextView(this);
        v.setText(text); v.setTextSize(size); v.setTextColor(Color.rgb(237,243,251));
        v.setPadding(0,dp(8),0,dp(5)); parent.addView(v); return v;
    }
    private void button(LinearLayout parent,String text,View.OnClickListener listener) {
        Button b=new Button(this); b.setAllCaps(false); b.setText(text); b.setOnClickListener(listener); parent.addView(b);
    }
    private boolean persist(JSONArray next) {
        if(!queueReadable){notice.setText("Lokale Daten sind nicht lesbar; kein Überschreiben.");return false;}
        if(next.length()>MAX_TASKS){notice.setText("Maximal "+MAX_TASKS+" lokale Aufträge. Bestehende Aufträge bleiben erhalten.");return false;}
        if (!store.edit().putString("queue",next.toString()).commit()) {
            notice.setText("Speichern fehlgeschlagen."); return false;
        }
        tasks=next; return true;
    }
    private void addTask(boolean launch) {
        String text=input.getText().toString().trim();
        if(text.isEmpty()){input.setError("Bitte einen Auftrag eingeben");return;}
        try{
            JSONArray next=new JSONArray(tasks.toString());
            JSONObject task=new JSONObject();
            task.put("id",UUID.randomUUID().toString());
            task.put("text",text);
            task.put("created",System.currentTimeMillis());
            next.put(task);
            if(persist(next)){input.setText("");notice.setText("Privat gespeichert. Noch keine Ausführung gestartet.");render();if(launch) openLocalTask(text); }
        }catch(Exception e){notice.setText("Auftrag konnte nicht gespeichert werden.");}
    }
    private void render() {
        list.removeAllViews();
        if(tasks.length()==0){label(list,"Noch keine Aufträge.",14);return;}
        for(int i=tasks.length()-1;i>=0;i--){
            JSONObject task=tasks.optJSONObject(i);
            if(task==null)continue;
            final String id=task.optString("id");
            final String text=task.optString("text");
            label(list,text,17);
            label(list,DateFormat.getDateTimeInstance().format(new Date(task.optLong("created")))+" · Lokal gespeichert",13);
            button(list,"In lokaler KI-Zentrale öffnen",v->openLocalTask(text));
            button(list,"An Entwicklungsassistent übergeben",v->share(text));
            button(list,"GitHub-Auftrag vorbereiten",v->prepareIssue(text));
            button(list,"Lokal löschen",v->new AlertDialog.Builder(this).setMessage("Diesen lokalen Auftrag löschen? GitHub-Aufträge bleiben unverändert.").setNegativeButton("Abbrechen",null).setPositiveButton("Löschen",(d,w)->remove(id)).show());
        }
    }
    private void remove(String id) {
        JSONArray next=new JSONArray();
        for(int i=0;i<tasks.length();i++){JSONObject t=tasks.optJSONObject(i);if(t!=null&&!id.equals(t.optString("id")))next.put(t);}
        if(persist(next))render();
    }
    private void exportTasks() {
        if(!queueReadable){notice.setText("Auftragsliste nicht lesbar. Kein leerer Export erzeugt.");return;}
        Intent intent=new Intent(Intent.ACTION_CREATE_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("application/json");
        intent.putExtra(Intent.EXTRA_TITLE,"Bob-Entwickler-Auftraege.json");
        try{startActivityForResult(intent,EXPORT_TASKS);}
        catch(Exception e){notice.setText("Dateiauswahl für Export nicht verfügbar.");}
    }
    private void importTasks() {
        if(!queueReadable){notice.setText("Auftragsliste nicht lesbar; Import würde vorhandene Daten überschreiben.");return;}
        Intent intent=new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("application/json");
        try{startActivityForResult(intent,IMPORT_TASKS);}
        catch(Exception e){notice.setText("Dateiauswahl für Import nicht verfügbar.");}
    }
    @Override protected void onActivityResult(int request,int result,Intent data) {
        super.onActivityResult(request,result,data);
        if(request!=EXPORT_TASKS&&request!=IMPORT_TASKS)return;
        if(result!=RESULT_OK||data==null||data.getData()==null){notice.setText("Dateiauswahl abgebrochen.");return;}
        Uri uri=data.getData();
        try {
            if(request==EXPORT_TASKS){
                JSONObject backup=new JSONObject();
                backup.put("format","bob-entwickler-tasks-v1");
                backup.put("tasks",tasks);
                byte[] bytes=backup.toString(2).getBytes(StandardCharsets.UTF_8);
                if(bytes.length>MAX_BACKUP_BYTES)throw new IllegalArgumentException("Sicherung zu groß.");
                try(OutputStream out=getContentResolver().openOutputStream(uri,"wt")){
                    if(out==null)throw new IllegalArgumentException("Datei nicht beschreibbar.");
                    out.write(bytes);
                }
                notice.setText(tasks.length()+" Aufträge exportiert. Sicherung privat aufbewahren.");
            }else{
                ByteArrayOutputStream buffer=new ByteArrayOutputStream();
                try(InputStream in=getContentResolver().openInputStream(uri)){
                    if(in==null)throw new IllegalArgumentException("Datei nicht lesbar.");
                    byte[] chunk=new byte[8192];int n;
                    while((n=in.read(chunk))!=-1){
                        if(buffer.size()+n>MAX_BACKUP_BYTES)throw new IllegalArgumentException("Sicherung zu groß.");
                        buffer.write(chunk,0,n);
                    }
                }
                JSONObject backup=new JSONObject(new String(buffer.toByteArray(),StandardCharsets.UTF_8));
                if(!"bob-entwickler-tasks-v1".equals(backup.optString("format")))throw new IllegalArgumentException("Unbekanntes Sicherungsformat.");
                JSONArray incoming=backup.getJSONArray("tasks");
                if(incoming.length()>MAX_TASKS)throw new IllegalArgumentException("Zu viele Aufträge.");
                JSONArray merged=new JSONArray(tasks.toString());
                HashMap<String,JSONObject> byId=new HashMap<>();
                for(int i=0;i<tasks.length();i++){
                    JSONObject entry=tasks.getJSONObject(i);byId.put(entry.getString("id"),entry);
                }
                int added=0;
                for(int i=0;i<incoming.length();i++){
                    JSONObject entry=incoming.getJSONObject(i);
                    String id=entry.getString("id"),text=entry.getString("text");
                    if(!UUID.fromString(id).toString().equals(id)||text.trim().isEmpty()||text.length()>6000||!(entry.get("created") instanceof Number)||entry.getLong("created")<=0)throw new IllegalArgumentException("Ungültiger Auftrag in Sicherung.");
                    long created=entry.getLong("created");
                    JSONObject existing=byId.get(id);
                    if(existing!=null){
                        if(!text.equals(existing.getString("text"))||created!=existing.getLong("created"))throw new IllegalArgumentException("Widersprüchliche Auftrags-ID. Nichts importiert.");
                        continue;
                    }
                    if(merged.length()>=MAX_TASKS)throw new IllegalArgumentException("Auftragsgrenze erreicht. Nichts importiert.");
                    JSONObject clean=new JSONObject();
                    clean.put("id",id);clean.put("text",text);clean.put("created",created);
                    merged.put(clean);byId.put(id,clean);added++;
                }
                if(persist(merged)){render();notice.setText(added+" neue Aufträge importiert. Keine Ausführung gestartet.");}
            }
        }catch(IllegalArgumentException e){notice.setText("Sicherungsvorgang fehlgeschlagen. Bestehende Aufträge unverändert.");}
        catch(Exception e){notice.setText("Sicherung konnte nicht verarbeitet werden. Bestehende Aufträge unverändert.");}
    }
    private void openLocalTask(String text) {
        // Fragment is never part of the HTTP request. The local page imports it,
        // clears the fragment, and requires a deliberate start in the browser.
        Uri uri=Uri.parse("http://127.0.0.1:8765/").buildUpon()
            .encodedFragment("task="+Uri.encode(text)).build();
        notice.setText("Lokal gespeichert. KI-Zentrale wird geöffnet; sie muss separat laufen.");
        open(uri.toString());
    }
    private void share(String text) {
        Intent intent=new Intent(Intent.ACTION_SEND);
        intent.setType("text/plain");
        intent.putExtra(Intent.EXTRA_TEXT,"Bob Entwickler – Entwicklungsauftrag für ichrob/gold-dashboard1:\n"+text+"\nBitte Änderungen in eigenem Branch umsetzen, testen und Ergebnisse nachweisen.");
        try{startActivity(Intent.createChooser(intent,"Entwicklungsauftrag übergeben"));}
        catch(Exception e){notice.setText("Keine geeignete App verfügbar.");}
    }
    private void prepareIssue(String text) {
        new AlertDialog.Builder(this).setTitle("Öffentliches GitHub-Repository")
            .setMessage("Der Auftrag wird im Browser vorbereitet, nicht automatisch veröffentlicht. Keine persönlichen Daten oder Zugangsdaten übergeben. Fortfahren?")
            .setNegativeButton("Abbrechen",null).setPositiveButton("Vorbereiten",(d,w)->{
                String title=text.replaceAll("\\s+"," ");
                if(title.length()>90)title=title.substring(0,90);
                Uri uri=Uri.parse(REPO+"/issues/new").buildUpon().appendQueryParameter("title","[Bob Entwickler] "+title).appendQueryParameter("body",text+"\n\nAbnahme: Codeänderung, Tests, Release-Nachweis.").build();
                open(uri.toString());
            }).show();
    }
    private void open(String url) {
        try{startActivity(new Intent(Intent.ACTION_VIEW,Uri.parse(url)));}
        catch(Exception e){notice.setText("Ziel konnte nicht geöffnet werden.");}
    }
}
