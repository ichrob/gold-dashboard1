package ch.bob.degirocompanion

import android.app.Activity
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import org.json.JSONObject
import java.util.UUID
import java.util.concurrent.Executors

/** Separate, explicit local consent. This is Termux-UID execution, NOT a sandbox. */
internal object TermuxMaintenance {
    const val RESULT_ACTION="ch.bob.degirocompanion.TERMUX_MAINTENANCE_RESULT"
    private const val SESSION_DURATION_MILLIS = 7_200_000L
    private const val SESSION_DURATION_SECONDS = 7_200L
    private val handler=Handler(Looper.getMainLooper())
    private val network=Executors.newSingleThreadExecutor()
    private var session=""
    private var expires=0L
    private var deadline=0L
    private var pending=""
    private var pendingIntent:PendingIntent?=null
    private var result:JSONObject?=null
    private var policy=TermuxTaskPolicy()
    var message="Termux-Wartung ausgeschaltet."
        private set
    fun active()=session.isNotEmpty() && SystemClock.elapsedRealtime()<deadline
    fun start(c:Context) {
        check(PhoneDiagnostics.paired(c)) { "Zuerst Bob-Diagnose verbinden." }
        check(!active() && pending.isEmpty()) { "Vorherige Wartung zuerst beenden." }
        check(c.packageManager.getLaunchIntentForPackage(TermuxBridge.PACKAGE)!=null) { "Termux fehlt." }
        session=UUID.randomUUID().toString().replace("-","");policy=TermuxTaskPolicy();result=null
        deadline=SystemClock.elapsedRealtime()+SESSION_DURATION_MILLIS;expires=System.currentTimeMillis()/1000+SESSION_DURATION_SECONDS
        message="Termux-Wartung aktiv · 2 Stunden · Shellzugriff mit Termux-Rechten."
        val id=session
        handler.postDelayed({if(session==id)stop(c)},SESSION_DURATION_MILLIS)
        poll(c.applicationContext,id)
    }
    private fun payload(id:String,enabled:Boolean)=JSONObject().put("sessionId",id)
        .put("expiresAt",expires).put("active",enabled).put("result",result ?: JSONObject.NULL)
    fun stop(c:Context) {
        if(session.isEmpty())return
        val id=session;val body=payload(id,false)
        session="";deadline=0;pending="";pendingIntent?.cancel();pendingIntent=null;result=null
        message="Termux-Wartung beendet. Laufender Befehl hat höchstens 20 Sekunden Laufzeit; keine neuen Aufträge."
        network.execute { runCatching {PhoneDiagnostics.termuxExchange(c.applicationContext,body)} }
    }
    private fun poll(c:Context,id:String) {
        if(session!=id)return
        if(!active() || !PhoneDiagnostics.paired(c)) {stop(c);return}
        val body=payload(id,true)
        network.execute {
            val response=runCatching {PhoneDiagnostics.termuxExchange(c,body)}
            handler.post {
                if(session!=id)return@post
                if(!active()) {stop(c);return@post}
                response.onSuccess { reply ->
                    if(reply.optString("sessionId")!=id) {stop(c);return@onSuccess}
                    reply.optJSONObject("command")?.let { task ->
                        val request=task.optString("requestId");val now=System.currentTimeMillis()/1000
                        val script=task.optString("script")
                        if(pending.isEmpty() && policy.accept(task.optString("sessionId"),id,
                            request,task.optLong("expiresAt"),now,script)) {
                            launch(c,id,request,script)
                        }
                    }
                }.onFailure { message="Termux-Wartung: Verbindung unterbrochen; Ausführung nicht bestätigt." }
                if(session==id)handler.postDelayed({poll(c,id)},2500)
            }
        }
    }
    private fun launch(c:Context,id:String,request:String,script:String) {
        pending=request;result=null
        var phase="TERMUX_RUNNER_ASSET_UNAVAILABLE"
        try {
            val source=c.assets.open("bob_termux_runner.py").use { it.readBytes() }
            check(source.size in 1..16384)
            phase="TERMUX_ANDROID_CALLBACK_FAILED"
            val callback=Intent(c,TermuxMaintenanceResultReceiver::class.java).setAction(RESULT_ACTION)
                .putExtra("bobSession",id).putExtra("bobRequest",request)
            val flags=PendingIntent.FLAG_ONE_SHOT or (if(Build.VERSION.SDK_INT>=31) PendingIntent.FLAG_MUTABLE else 0)
            pendingIntent=PendingIntent.getBroadcast(c,request.hashCode(),callback,flags)
            val intent=Intent("com.termux.RUN_COMMAND").setClassName(TermuxBridge.PACKAGE,TermuxBridge.SERVICE)
                .putExtra("com.termux.RUN_COMMAND_PATH",TermuxBridge.PYTHON)
                .putExtra("com.termux.RUN_COMMAND_ARGUMENTS",arrayOf("-c",String(source,Charsets.UTF_8),script))
                .putExtra("com.termux.RUN_COMMAND_WORKDIR","/data/data/com.termux/files/home")
                .putExtra("com.termux.RUN_COMMAND_BACKGROUND",true)
                .putExtra("com.termux.RUN_COMMAND_PENDING_INTENT",pendingIntent)
            phase="TERMUX_ANDROID_SERVICE_START_FAILED"
            // RunCommandService calls startForeground on Android 8+ itself.
            // Use the matching Android API; never retry a rejected launch or
            // override the OS's background/permission restrictions.
            val started=if(Build.VERSION.SDK_INT>=Build.VERSION_CODES.O)
                c.startForegroundService(intent) else c.startService(intent)
            if(started==null) {
                finish(id,request,"launch-failed","TERMUX_ANDROID_SERVICE_NOT_FOUND",-999)
                return
            }
            message="Termux-Auftrag übergeben; Ergebnis steht aus."
            handler.postDelayed({if(session==id && pending==request)finish(id,request,"unconfirmed","",-999)},30000)
        } catch (_:SecurityException) {
            finish(id,request,"launch-failed","TERMUX_ANDROID_PERMISSION_REQUIRED",-999)
        } catch (_:IllegalStateException) {
            finish(id,request,"launch-failed",if(phase=="TERMUX_ANDROID_SERVICE_START_FAILED")
                "TERMUX_ANDROID_START_RESTRICTED" else phase,-999)
        } catch (_:Exception) {
            finish(id,request,"launch-failed",phase,-999)
        }
    }
    fun receive(intent:Intent) {
        val id=intent.getStringExtra("bobSession").orEmpty()
        val request=intent.getStringExtra("bobRequest").orEmpty()
        if(!active() || session!=id || pending!=request)return
        val bundle=intent.getBundleExtra("result")
        try {
            if(bundle==null || !bundle.containsKey("err")) {
                finish(id,request,"unconfirmed","TERMUX_RESULT_INCOMPLETE",-999)
                return
            }
            if(bundle.getInt("err")!=Activity.RESULT_OK) {
                finish(id,request,"launch-failed","TERMUX_SERVICE_REPORTED_ERROR",-999)
                return
            }
            if(!bundle.containsKey("exitCode") || bundle.getInt("exitCode")!=0) {
                finish(id,request,"unconfirmed","TERMUX_RUNNER_EXIT_UNCONFIRMED",-999)
                return
            }
            val stdout=bundle.getString("stdout").orEmpty();check(stdout.toByteArray().size<=65536)
            val parsed=JSONObject(stdout)
            val status=parsed.getString("status");val output=parsed.getString("output");val exit=parsed.getInt("exitCode")
            check(status in setOf("completed","timeout","output-limit","launch-failed"))
            check(output.toByteArray(Charsets.UTF_8).size<=8192 && exit in -999..255)
            finish(id,request,status,output,exit)
        } catch (_:Exception) {finish(id,request,"unconfirmed","",-999)}
    }
    private fun finish(id:String,request:String,status:String,output:String,exit:Int) {
        if(session!=id || pending!=request)return
        result=JSONObject().put("requestId",request).put("status",status).put("output",output).put("exitCode",exit)
        pending="";pendingIntent?.cancel();pendingIntent=null
        val diagnostic=when(output) {
            "TERMUX_ANDROID_START_RESTRICTED" -> "Android hat den Dienststart eingeschränkt. Bob Handy sichtbar öffnen."
            "TERMUX_ANDROID_PERMISSION_REQUIRED" -> "Android-Berechtigung für Termux-Befehle prüfen."
            "TERMUX_ANDROID_SERVICE_NOT_FOUND" -> "Termux-Befehlsdienst nicht erreichbar."
            "TERMUX_RUNNER_ASSET_UNAVAILABLE" -> "Signierter Python-Runner fehlt oder ist ungültig."
            "TERMUX_ANDROID_CALLBACK_FAILED" -> "Private Rückmeldung konnte nicht vorbereitet werden."
            "TERMUX_ANDROID_SERVICE_START_FAILED" -> "Android-Dienst konnte nicht gestartet werden."
            "TERMUX_SERVICE_REPORTED_ERROR" -> "Termux meldet einen internen Startfehler."
            "TERMUX_RUNNER_WORKDIR_FAILED" -> "Termux-Arbeitsverzeichnis nicht verfügbar."
            "TERMUX_RUNNER_SHELL_MISSING" -> "Bash fehlt in Termux."
            "TERMUX_RUNNER_SHELL_DENIED" -> "Bash-Start verweigert."
            "TERMUX_RUNNER_SHELL_START_FAILED" -> "Bash-Prozess konnte nicht gestartet werden."
            "TERMUX_RUNNER_INTERNAL_FAILED" -> "Python-Runner meldet einen internen Fehler."
            "TERMUX_RESULT_INCOMPLETE","TERMUX_RUNNER_EXIT_UNCONFIRMED" -> "Termux-Rückmeldung unvollständig."
            else -> ""
        }
        message="Letzter Termux-Auftrag: $status · Exitcode $exit."+
            if(status in setOf("launch-failed","unconfirmed") && diagnostic.isNotEmpty()) " $diagnostic" else ""
    }
}
