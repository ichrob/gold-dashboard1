package ch.bob.degirocompanion

import android.app.Activity
import android.app.AlertDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.os.Handler
import android.os.Looper
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONObject
import java.net.URL
import javax.net.ssl.HttpsURLConnection
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.Signature
import java.security.interfaces.ECPublicKey
import java.security.spec.ECGenParameterSpec
import java.util.concurrent.Executors

/** Dedicated native, read-only view; no DEGIRO accessibility or order actions. */
object NativePortfolioView {
    private const val ALIAS = "bob-v19-native-readonly-v1"
    private const val MAX = 200000
    private fun fetch(): Pair<String, JSONObject?> {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        if (!ks.containsAlias(ALIAS)) {
            val gen = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC,"AndroidKeyStore")
            gen.initialize(KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_SIGN)
                .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
                .setDigests(KeyProperties.DIGEST_SHA256).build())
            gen.generateKeyPair()
        }
        val raw = NativePortfolioWire.rawPoint(ks.getCertificate(ALIAS).publicKey as ECPublicKey)
        val id = NativePortfolioWire.fingerprint(raw)
        val now = System.currentTimeMillis()
        val sign = Signature.getInstance("SHA256withECDSA").apply {
            initSign(ks.getKey(ALIAS,null) as java.security.PrivateKey)
            update(NativePortfolioWire.signedMessage(now))
        }
        val conn = URL(NativePortfolioWire.ORIGIN+NativePortfolioWire.PATH).openConnection() as HttpsURLConnection
        try {
            conn.requestMethod = "GET"; conn.instanceFollowRedirects = false
            conn.connectTimeout = 15000; conn.readTimeout = 20000; conn.useCaches = false
            conn.setRequestProperty("X-Time",now.toString())
            conn.setRequestProperty("X-Key",NativePortfolioWire.b64(raw))
            conn.setRequestProperty("X-Signature",NativePortfolioWire.b64(NativePortfolioWire.p1363(sign.sign())))
            if (conn.responseCode == 403) return id to null
            require(conn.responseCode == 200)
            val result = conn.inputStream.use { stream ->
                val out = java.io.ByteArrayOutputStream()
                val buf=ByteArray(8192)
                while(true){val n=stream.read(buf);if(n<0)break;require(out.size()+n<=MAX);out.write(buf,0,n)}
                JSONObject(out.toString("UTF-8"))
            }
            require(result.optBoolean("readOnly") && !result.optBoolean("tradeApproved",true))
            return id to result
        } finally { conn.disconnect() }
    }
    private fun render(root: JSONObject): String = buildString {
        val direct=root.optJSONObject("direct")
        val context=root.optJSONObject("context")?.optJSONArray("entries")
        val cached=root.optJSONObject("cache")?.optJSONArray("entries")
        var positions=direct?.optJSONArray("positions")
        var source=direct?.optString("positionsAt") ?: ""
        var product=""
        if (cached!=null) for(i in 0 until minOf(cached.length(),2)){
            val e=cached.optJSONObject(i)?:continue
            val v=runCatching{JSONObject(e.optString("payload"))}.getOrNull()?:continue
            if(e.optString("source")=="bob") product="Bob Handy: "+v.optJSONArray("products")?.length()+" Produkte · "+v.optString("checkedAt")
            if(e.optString("source")=="snaptrade"&&positions==null){positions=v.optJSONArray("positions");source=v.optString("positionsAt")}
        }
        appendLine("DEPOT · nur lesen")
        appendLine("Original-Abrufzeit: "+source.ifBlank{"nicht belegt"})
        appendLine("Keine ausführbaren Orderkurse.")
        if(positions==null)appendLine("Keine Depotpositionen verfügbar.")
        positions?.let { p -> for(i in 0 until minOf(p.length(),50)){
            val q=p.optJSONObject(i)?:continue
            appendLine(q.optString("symbol")+" · "+q.optString("units")+" Stück · "+q.optString("price")+" "+q.optString("currency"))
            val px=q.optDouble("price",Double.NaN);val cost=q.optDouble("costBasis",Double.NaN);val qty=q.optDouble("units",Double.NaN)
            if(px.isFinite()&&cost.isFinite()&&qty.isFinite())appendLine("Unrealisierte Differenz (ohne Kosten): "+String.format(java.util.Locale.ROOT,"%.2f",qty*(px-cost))+" "+q.optString("currency"))
        }}
        if(context!=null)for(i in 0 until minOf(context.length(),3)){
            val e=context.optJSONObject(i)?:continue
            val v=e.optJSONObject("value")?:continue
            when(e.optString("source")){
                "account"->{appendLine("\nKONTO / TRANSAKTIONEN");appendLine("Accountcache "+v.optString("observedAt")+" · Sync bis "+v.optString("transactionsSync"));val b=v.optJSONArray("balances");if(b!=null)for(j in 0 until minOf(b.length(),8)){val x=b.optJSONObject(j)?:continue;appendLine(x.optString("currency")+" Cash "+x.optString("cash")+" · Kaufkraft "+x.optString("buyingPower"))};val a=v.optJSONArray("activities");if(a!=null)for(j in 0 until minOf(a.length(),30)){val x=a.optJSONObject(j)?:continue;appendLine(x.optString("date")+" "+x.optString("type")+" "+x.optString("symbol")+" "+x.optString("units"))}}
                "sim"->{appendLine("\nCLASSIC · 8 Modellkonten");appendLine(v.optString("lastMinute"));val a=v.optJSONArray("rows");if(a!=null)for(j in 0 until minOf(a.length(),8)){val x=a.optJSONObject(j)?:continue;appendLine(x.optString("profile")+" · Modell-Eigenkapital "+x.optString("equity")+" EUR")}}
                "aurum"->{appendLine("\nAURUM · WAIT");appendLine(v.optString("lastAt")+" · "+v.optInt("scored")+" Ergebnisse · "+v.optInt("completePairs")+" Paare");appendLine("Bestätigter Nettovorteil nach realen Kosten offen.")}
            }
        }
        val evidence=root.optJSONObject("reconciliation")
        if(evidence!=null){appendLine("\nBUCHUNGSABGLEICH");appendLine("Belege "+evidence.optInt("records")+" / "+evidence.optInt("expected")+" · Sync bis "+evidence.optString("syncThrough"));appendLine("Echter Nettogewinn erst nach vollständigen Kosten- und Währungsbelegen.")}
        val bg=root.optJSONObject("background")
        appendLine("\nHINTERGRUND")
        if(bg!=null)appendLine("Erfolgreiche Abfragen "+bg.optInt("successes")+" · nicht bestätigte Abfragen "+bg.optInt("failures")+" · "+bg.optString("diagnostic")) else appendLine("Noch keine Hintergrundnachweise")
        appendLine(product.ifBlank{"Bob-Handy-Produktbeleg nicht verfügbar."})
        appendLine("\nKein Echtgeldauftrag; manuelle Planung im Eigentümerbereich.")
    }
    fun show(activity: Activity) {
        val text=TextView(activity).apply { setPadding(24,24,24,24);text="Geschützte Depotverbindung wird geprüft ..." }
        val scroll=ScrollView(activity).apply{addView(text)}
        val handler=Handler(Looper.getMainLooper());val worker=Executors.newSingleThreadExecutor()
        var busy=false;var closed=false;var publicId:String?=null
        lateinit var dialog:AlertDialog
        lateinit var tick:Runnable
        fun refresh(){
            if(closed||busy)return
            busy=true;text.text="Geschützter Leseabruf ..."
            worker.execute {
                val result=runCatching{fetch()}
                handler.post {
                    if(closed)return@post
                    busy=false
                    result.onSuccess{(id,data)->publicId=id;text.text=if(data==null)"Dieses native Gerät wartet auf V19-Lesefreigabe. Öffentlichen Fingerabdruck kopieren und Robert zur Freischaltung verwenden:\n$id" else render(data)}
                        .onFailure{text.text="V19-Verbindung derzeit nicht verfügbar. Kein Echtgeldauftrag erstellt."}
                    handler.removeCallbacks(tick);handler.postDelayed(tick,600000)
                }
            }
        }
        tick=Runnable{if(dialog.isShowing)refresh()}
        dialog=AlertDialog.Builder(activity).setTitle("Bob Handy · V19 Portfolio Control").setView(scroll)
            .setPositiveButton("Aktualisieren",null).setNeutralButton("Öffentlichen Geräteschlüssel kopieren",null).setNegativeButton("Schließen",null).create()
        dialog.setOnDismissListener{closed=true;handler.removeCallbacks(tick);worker.shutdownNow()}
        dialog.show();dialog.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener{refresh()}
        dialog.getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener{publicId?.let{(activity.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager).setPrimaryClip(ClipData.newPlainText("Öffentlicher V19-Fingerabdruck",it))}}
        refresh()
    }
}
