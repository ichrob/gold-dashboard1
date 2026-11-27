package ch.bob.degirocompanion

import android.app.Activity
import android.app.AlertDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.os.SystemClock
import android.widget.Toast
import org.json.JSONObject

/** Explicit local export of reader evidence, never raw product drafts or screenshots. */
internal object ReaderReportCopy {
    private val fields = setOf("Geld", "Brief", "Anzeigezeit", "Hebel", "KO-Schwelle", "Basispreis", "Bv", "Währung")

    fun row(number: Int, code: String, attempts: Int, missing: List<String>): String =
        "$number. ${PhoneDiagnosticPolicy.code(code)} · Versuche: ${attempts.coerceIn(0, 2)}" +
            missing.filter { it in fields }.distinct().takeIf { it.isNotEmpty() }
                ?.joinToString(", ", prefix = " · Fehlt: ").orEmpty()

    private fun detailSnapshot(a: Activity): String {
        val raw = MorningReadRun.latestSnapshot(a)
            ?: return "Noch kein gespeichertes Detailprotokoll vorhanden."
        return runCatching {
            val d = JSONObject(raw)
            val results = d.getJSONArray("results")
            val ids = d.getJSONArray("isins")
            val events = d.getJSONArray("events")
            buildString {
                appendLine("Letzter gespeicherter Detaillauf (nicht zwingend derselbe Lauf wie die Goldsuche)")
                appendLine("Listenstand: " + WorkflowErrorTime.stampIso(d.optString("listUploadedAt")))
                appendLine("Letztes Leseereignis: " + WorkflowErrorTime.stampIso(events.optJSONObject(events.length()-1)?.optString("at").orEmpty()))
                appendLine("Version: " + d.optInt("appVersionCode").takeIf { it > 0 }.let { it?.toString() ?: "unbekannt" })
                appendLine("Erfasste Ergebnisse: ${results.length()} von ${ids.length()}")
                appendLine(MorningReadRun.savedStatus(a))
                for (i in 0 until minOf(ids.length(), 12)) {
                    val id = ids.getString(i)
                    val result = (0 until results.length()).asSequence().map { results.getJSONObject(it) }
                        .firstOrNull { it.optString("isin") == id }
                    if (result == null) appendLine("${i+1}. Noch offen")
                    else {
                        val missing = result.optJSONArray("missingFields")
                        appendLine(row(i+1, result.optString("code"), result.optInt("attempts"),
                            (0 until (missing?.length() ?: 0)).map { missing!!.optString(it) }))
                    }
                }
                appendLine("Letzte gespeicherte Leseereignisse (maximal 48):")
                for (i in maxOf(0, events.length()-48) until events.length()) {
                    val event = events.getJSONObject(i)
                    appendLine(WorkflowErrorTime.stampIso(event.optString("at")) + " · " +
                        PhoneDiagnosticPolicy.code(event.optString("code")))
                }
            }.trim()
        }.getOrDefault("Gespeichertes Detailprotokoll konnte nicht gelesen werden.")
    }

    private fun report(a: Activity): String = buildString {
        appendLine("BOB · DEGIRO-EINLESEBERICHT")
        appendLine("Erstellt: " + WorkflowErrorTime.stamp(System.currentTimeMillis()))
        appendLine("App-Version beim Abruf: " + a.packageManager.getPackageInfo(a.packageName, 0).versionCode)
        appendLine("Goldsuche: " + if (GoldSearchRun.running) "läuft" else "nicht aktiv")
        val code = GoldSearchRun.lastCode
        appendLine(if (code == null) "Kein aktuelles Goldsuch-Ereignis im Arbeitsspeicher." else
            WorkflowErrorTime.stampIso(GoldSearchRun.lastEventAt.orEmpty()) + " · " + PhoneDiagnosticPolicy.code(code))
        appendLine("Letzter gespeicherter Listen-Übertragungsstatus (Zeit nicht separat erfasst):")
        appendLine(MorningListDelivery.status(a).ifBlank { "Noch kein Listen-Übertragungsstatus vorhanden." })
        appendLine()
        appendLine(detailSnapshot(a))
        appendLine()
        appendLine("Technische Lesediagnose (Kurzzeitmessung, kann abgelaufen sein):")
        appendLine(ProductReadDiagnostics.report(SystemClock.elapsedRealtime()))
        appendLine("Keine Rohbilder, Kontodaten, PINs, Produktentwürfe oder automatische Übertragung.")
    }.trim()

    fun show(a: Activity) {
        val body = report(a)
        AlertDialog.Builder(a).setTitle("Aktueller Einlesebericht")
            .setMessage(body)
            .setNeutralButton("Kopieren") { _, _ ->
                val clipboard = a.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                clipboard.setPrimaryClip(ClipData.newPlainText("Bob-Einlesebericht", body))
                Toast.makeText(a, "Einlesebericht kopiert", Toast.LENGTH_SHORT).show()
            }.setPositiveButton("Schließen", null).show()
    }
}
