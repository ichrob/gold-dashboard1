package ch.bob.degirocompanion

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.SystemClock
import android.util.Base64
import android.widget.Toast

/** Browser-mediated transport: APK remains offline; callbacks need a local nonce. */
class MorningReadTransfer : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        var startedHere=false
        runCatching {
            val uri=intent.data ?: error("Übergabe fehlt")
            check(uri.scheme=="bobhandy" && uri.host=="list-reader" && uri.userInfo==null && uri.port == -1)
            when(uri.path) {
                "/list" -> {
                    check(ProductReadDiagnostics.connected && getSharedPreferences("product_reader",MODE_PRIVATE).getBoolean("enabled",false)) { "Leseprüfung zuerst in Bob Handy einschalten." }
                    val raw=uri.fragment.orEmpty();check(raw.length in 1..16000)
                    val payload=String(Base64.decode(raw,Base64.URL_SAFE or Base64.NO_WRAP),Charsets.UTF_8)
                    MorningReadRun.begin(this,uri.getQueryParameter("nonce").orEmpty(),payload)
                    startedHere=true
                    val launch=packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE) ?: error("DEGIRO-App fehlt")
                    ProductReadDiagnostics.reset(SystemClock.elapsedRealtime())
                    ProductReadRequest.start(SystemClock.elapsedRealtime())
                    startActivity(launch)
                }
                "/ack" -> {
                    check(MorningReadRun.acknowledge(this,uri.getQueryParameter("batch").orEmpty(),uri.getQueryParameter("revision")?.toIntOrNull() ?: -1)) { "Keine passende offene Übertragung." }
                    Toast.makeText(this,"Leselauf in Bob gespeichert.",Toast.LENGTH_LONG).show()
                    val reader = Intent(this,ProductReadActivity::class.java)
                    if (ProductReadActivity.pendingReviewReturn()) reader.addFlags(
                        Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
                    startActivity(reader)
                }
                "/open" -> startActivity(Intent(this,ProductReadActivity::class.java))
                else -> error("Ungültige Übergabe")
            }
        }.onFailure {
            if(startedHere) { runCatching { MorningReadRun.stop(this,"TRANSFER_ERROR") };ProductReadRequest.cancel() }
            Toast.makeText(this,it.message ?: "Listenübergabe fehlgeschlagen.",Toast.LENGTH_LONG).show()
            startActivity(Intent(this,ProductReadActivity::class.java))
        }
        finish()
    }
    companion object {
        private const val BASE="https://bob-private-scanner.onrender.com/"
        fun requestList(c: Context, limit: Int = 12) {
            val nonce=MorningReadRun.challenge(c, limit)
            c.startActivity(Intent(Intent.ACTION_VIEW,Uri.parse(BASE+"#bob-read-list="+nonce)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        }
        fun automaticResults(c: Context): Boolean {
            if(GoldSearchRun.running || ProductReadRequest.active(SystemClock.elapsedRealtime())) return false
            val raw=MorningReadRun.pending(c) ?: return false
            val data=org.json.JSONObject(raw)
            // Unconfirmed nine-of-ten observations are research only: they
            // remain on the owner's handset and must NEVER enter the normal
            // browser upload or the server-confirmed product/ranking pipeline.
            if(data.optBoolean("researchOnly",false))return false
            if(data.optString("listBatchId").matches(Regex("[a-f0-9]{32}")) && PhoneDiagnostics.paired(c)) {
                return ProductDetailDelivery.autoStart(c)
            }
            val version=data.optString("batchId")+":"+data.optInt("revision")
            val prefs=c.getSharedPreferences("product_reader",Context.MODE_PRIVATE)
            val power=c.getSystemService(Context.POWER_SERVICE) as android.os.PowerManager
            val keyguard=c.getSystemService(Context.KEYGUARD_SERVICE) as android.app.KeyguardManager
            if(!MorningReadUiPolicy.automatic(prefs.getBoolean("enabled",false),prefs.getBoolean("auto_return",true),
                MorningReadRun.running,power.isInteractive,keyguard.isKeyguardLocked,version,prefs.getString("last_auto_transfer","").orEmpty())) return false
            // At most one automatic browser opening per saved version, never a retry loop.
            check(prefs.edit().putString("last_auto_transfer",version).commit())
            return runCatching { showResults(c);true }.getOrElse {
                prefs.edit().remove("last_auto_transfer").commit();false
            }
        }
        fun showResults(c: Context) {
            check(!MorningReadRun.running) { "Leselauf läuft noch. Zuerst stoppen oder Abschluss abwarten." }
            val raw=MorningReadRun.pending(c) ?: return
            // Explicit manual export also cannot accidentally promote local
            // provisional research into a verified product import.
            check(!org.json.JSONObject(raw).optBoolean("researchOnly",false)) {
                "Nicht bestätigte ISIN-Recherche bleibt nur lokal in Bob Handy. " +
                    "Erst die vollständig bestätigte Zehnerliste darf übertragen werden."
            }
            val encoded=Base64.encodeToString(raw.toByteArray(Charsets.UTF_8),Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING)
            c.startActivity(Intent(Intent.ACTION_VIEW,Uri.parse(BASE+"#bob-read-results="+encoded)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            val data=org.json.JSONObject(raw)
            c.getSharedPreferences("product_reader",Context.MODE_PRIVATE).edit()
                .putString("last_auto_transfer",data.optString("batchId")+":"+data.optInt("revision")).commit()
        }
    }
}
