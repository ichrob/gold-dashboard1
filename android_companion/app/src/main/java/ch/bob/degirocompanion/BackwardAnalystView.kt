package ch.bob.degirocompanion

import android.app.Activity
import android.app.AlertDialog
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.net.URL
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import java.util.concurrent.atomic.AtomicBoolean
import javax.net.ssl.HttpsURLConnection

/** Foreground-only, device-signed research report. No provider, trading or Render request. */
internal object BackwardAnalystView {
    private const val PATH = "/native/backward-analyst"
    private const val ORIGIN = "https://bob-intraday-dispatch.robsimon.workers.dev"
    private const val MAX_BYTES = 32 * 1024
    private val busy = AtomicBoolean(false)
    private val clock = DateTimeFormatter.ofPattern("dd.MM. HH:mm", Locale.GERMANY)
        .withZone(ZoneId.of("Europe/Zurich"))
    private val windowLabels = mapOf("15m" to "15 Min.", "30m" to "30 Min.", "60m" to "1 Std.",
        "120m" to "2 Std.", "300m" to "5 Std.", "session" to "Handelstag")
    private val states = mapOf("evaluated" to "ausgewertet", "source-gap" to "Quelle fehlt",
        "candle-gap" to "Kerzenlücke", "product-gap" to "Produktnachweis fehlt", "before-session" to "vor Handelsbeginn")
    private fun amount(o: JSONObject, key: String, suffix: String): String {
        val value = o.opt(key) as? Number ?: return "–"
        val n = value.toDouble()
        return if (n.isFinite()) String.format(Locale.GERMANY, "%+.2f %s", n, suffix) else "–"
    }
    private fun count(o: JSONObject, key: String): String {
        val n = o.opt(key) as? Number ?: return "–"
        val v = n.toDouble()
        return if (v.isFinite() && v >= 0 && v <= 12000 && v == v.toInt().toDouble()) v.toInt().toString() else "–"
    }
    internal fun formatReport(r: JSONObject, now: Instant = Instant.now()): String {
        require(r.optString("schema") == "backward-analyst-handset-v1" &&
            r.opt("modelOnly") == true && r.opt("realOrders") == false && r.opt("booking") == false)
        val at = Instant.parse(r.getString("observedAt"))
        val end = Instant.parse(r.getString("end"))
        require(!end.isAfter(at) && !at.isAfter(now.plusSeconds(60)))
        val stale = r.opt("stale") != false || now.epochSecond - at.epochSecond > 7200
        return buildString {
            append("Stand: ").append(clock.format(at)).append(" Uhr (Schweiz)\n")
            if (stale) append("ACHTUNG: älterer Bericht, nicht aktuell.\n")
            append("Auswertung bis: ").append(clock.format(end)).append(" Uhr\n")
            append("Status: ").append(states[r.optString("status")] ?: "unbekannt").append("\n")
            append("Modellierbare Produkte: ").append(count(r, "eligible")).append("/").append(count(r, "listed")).append("\n")
            append("Zeitkausal geprüfte Fälle (1 Std.): ").append(count(r, "causalCount")).append("\n\n")
            val windows = r.optJSONArray("windows")
            if (windows != null) for (i in 0 until minOf(windows.length(), 6)) {
                val w = windows.optJSONObject(i) ?: continue
                val label = windowLabels[w.optString("label")] ?: continue
                append(label).append(": ").append(states[w.optString("status")] ?: "unbekannt")
                if (w.optString("status") == "evaluated")
                    append(" · ").append(count(w,"available")).append("/").append(count(w,"expected")).append(" Kerzen · Gold ").append(amount(w,"underlyingMovePct","%"))
                append("\n")
            }
            append("\nRückblickende Szenarien (1 Std.)\n")
            append("Fiktiv 1.000 € Modellkapital; angenommene Kosten und konstanter Wechselkurs. Keine echten historischen Geld-/Briefkurse. Kein Nachweis handelbarer Gewinne.\n")
            val items = r.optJSONArray("products")
            if (items != null) for (i in 0 until minOf(items.length(), 12)) {
                val p = items.optJSONObject(i) ?: continue
                val isin = p.optString("isin")
                val side = p.optString("direction")
                if (!Regex("[A-Z]{2}[A-Z0-9]{9}[0-9]").matches(isin) || side !in setOf("LONG","SHORT")) continue
                append("\n").append(isin).append(" · ").append(side).append("\n")
                append("Max. gefunden: ").append(amount(p,"bestScenarioNetEur","€")).append(" · Min.: ").append(amount(p,"worstScenarioNetEur","€")).append("\n")
                append("Zeitkausale Fälle: ").append(count(p,"causalCount")).append(" · Verlustfälle: ").append(count(p,"causalLosses"))
                if (p.opt("koDuringWindow") == true) append(" · Knock-out im Modellfenster")
                append("\n")
            }
            append("\nNur Forschung. Keine Orders oder Buchungen.")
        }
    }

    private class ReadFailure(val status: Int) : Exception()
    private fun read(): String {
        val stamp = Instant.now().epochSecond.toString()
        // Reuse existing paired AndroidKeyStore identity. Never create/replace keys here.
        val signature = ResearchIdentity.sign(listOf(stamp, "POST", PATH, "", "").joinToString("\n"))
        val conn = URL(ORIGIN + PATH).openConnection() as HttpsURLConnection
        try {
            conn.requestMethod = "POST"
            conn.instanceFollowRedirects = false
            conn.connectTimeout = 8000
            conn.readTimeout = 10000
            conn.useCaches = false
            conn.doOutput = true
            conn.setFixedLengthStreamingMode(0)
            conn.setRequestProperty("X-Bob-Research-Executor", "bob-handy")
            conn.setRequestProperty("X-Device-Time", stamp)
            conn.setRequestProperty("X-Device-Signature", signature)
            conn.setRequestProperty("Content-Type", "application/json")
            conn.outputStream.use { }
            val status = conn.responseCode
            if (status != 200) throw ReadFailure(status)
            val out = ByteArrayOutputStream()
            conn.inputStream.use { input ->
                val buffer = ByteArray(4096)
                while (true) {
                    val n = input.read(buffer)
                    if (n < 0) break
                    check(n <= MAX_BYTES - out.size())
                    out.write(buffer,0,n)
                }
            }
            return formatReport(JSONObject(out.toString("UTF-8")))
        } finally { conn.disconnect() }
    }

    fun show(activity: Activity) {
        if (!busy.compareAndSet(false,true)) return
        val dialog = AlertDialog.Builder(activity).setTitle("Bob Rückwärtsanalyst")
            .setMessage("Privaten Forschungsbericht laden …").setPositiveButton("Schließen",null).show()
        Thread {
            val message = try { read() } catch (e: ReadFailure) {
                if (e.status == 403) "Forschungsgerät nicht gekoppelt oder nicht freigegeben."
                else "Forschungsbericht derzeit nicht verfügbar. Keine Ausweichabfrage."
            } catch (_: Exception) {
                "Forschungsbericht konnte nicht gelesen werden. Kopplung, Uhrzeit und Internet prüfen."
            } finally { busy.set(false) }
            activity.runOnUiThread {
                if (!activity.isFinishing && !activity.isDestroyed && dialog.isShowing) dialog.setMessage(message)
            }
        }.start()
    }
}
