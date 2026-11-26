package ch.bob.degirocompanion

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import java.io.File
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/** Append locally as decisions happen, including before any execution plan exists. */
internal class FavoritesTestReport private constructor(private val file: File) {
    private val writer = file.bufferedWriter()
    fun event(value: String) {
        writer.appendLine("${clock.format(Instant.now())}  $value")
        writer.flush()
    }
    fun close(value: String) {
        try { event(value) } finally { writer.close() }
    }
    companion object {
        fun label(code: String): String = when (code) {
            "PASSWORD_FIELD" -> "Android kennzeichnet ein Passwortfeld"
            "NO_NAV_ANCHOR" -> "Favoriten und vollständige Marktmerkmale im Bedienbaum fehlen"
            "VERIFICATION_CHALLENGE" -> "Verifizierungsaufforderung erkannt"
            "BINDING_ORDER" -> "Orderbestätigung erkannt"
            "PROTECTED_FRAME" -> "Schutzprüfung hält die Suche an"
            "OTHER_WINDOW" -> "Ein anderes Fenster ist aktiv"
            "NO_WINDOW" -> "Kein aktives Fenster"
            "TARGET_READY" -> "Favoriten als bedienbares Ziel erkannt"
            "LABEL_PASSIVE" -> "Beschriftung vorhanden, kein bedienbares Element"
            "LABEL_MISSING" -> "Beschriftung fehlt"
            "CLICK_ACCEPTED" -> "Android hat den Tipp angenommen"
            "CLICK_REJECTED" -> "Android hat den Tipp abgelehnt"
            else -> if (code.startsWith("WORD_")) "Schutzregel für „${code.removePrefix("WORD_").lowercase().replace('_',' ')}“ ausgelöst" else code
        }
        private val clock = DateTimeFormatter.ofPattern("HH:mm:ss.SSS").withZone(ZoneId.systemDefault())
        private val date = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm:ss").withZone(ZoneId.systemDefault())
        private fun folder(c: Context) = File(c.noBackupFilesDir, "favorites-tests").apply { mkdirs() }
        private fun files(c: Context) = folder(c).listFiles().orEmpty().filter { it.extension == "log" }.sortedByDescending { it.name }
        // Recover the last aggregate delivered by older versions if its detailed trace never existed.
        fun recover(c: Context) {
            val old = WorkflowHealth.diagnostic(c) ?: return
            if (!old.has("favoritesClickAttempts")) return
            val at = runCatching { Instant.parse(old.getString("at")).toEpochMilli() }.getOrNull() ?: return
            val dir = folder(c)
            if (files(c).any { it.nameWithoutExtension.toLongOrNull()?.let { time -> time <= at && it.lastModified() >= at - 5000 } == true }) return
            val dest = File(dir,"$at.log")
            if (dest.exists()) return
            dest.writeText("Gespeicherter Abschlussbericht · ${date.format(Instant.ofEpochMilli(at))}\n" +
                "Abschluss · ${old.optString("reason")} · ${old.optInt("favoritesClickAttempts")} Tippversuche\n" +
                old.optJSONObject("favoritesObservations")?.let { counts -> counts.keys().asSequence().joinToString("\n") { key -> "${label(key)} · ${counts.optInt(key)}" } }.orEmpty() +
                "\nDiese App-Version hat keinen zeitlichen Einzelverlauf gespeichert.")
        }
        fun start(c: Context): FavoritesTestReport {
            recover(c)
            files(c).drop(19).forEach { it.delete() }
            val report = FavoritesTestReport(File(folder(c),"${System.currentTimeMillis()}.log"))
            report.event("Favoriten-Test gestartet")
            return report
        }
        fun show(a: Activity) {
            recover(a)
            val reports = files(a)
            val older = WorkflowResultStore.history(a, WorkflowAppRoute.DEGIRO).asReversed().filter { it.has("favoritesClickAttempts") && reports.none { file -> kotlin.math.abs(file.lastModified() - it.optLong("at")) < 5000 || kotlin.math.abs(file.nameWithoutExtension.toLong() - it.optLong("at")) < 5000 } }
            val titles = reports.map { date.format(Instant.ofEpochMilli(it.nameWithoutExtension.toLong())) } + older.map { date.format(Instant.ofEpochMilli(it.optLong("at"))) + " · Auftragsergebnis" }
            val dialog = AlertDialog.Builder(a).setTitle("Favoriten-Testberichte")
            if (titles.isEmpty()) dialog.setMessage("Noch kein Favoriten-Testbericht auf diesem Gerät vorhanden.")
            else dialog.setItems(titles.toTypedArray()) { _, index ->
                val body = reports.getOrNull(index)?.readText() ?: WorkflowResultStore.detail(older[index - reports.size])
                AlertDialog.Builder(a).setTitle("Favoriten-Testverlauf").setMessage(body)
                    .setNeutralButton("Kopieren") { _, _ ->
                        val clipboard = a.getSystemService(Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
                        clipboard.setPrimaryClip(android.content.ClipData.newPlainText("Favoriten-Testverlauf",body))
                    }.setPositiveButton("Schließen", null).show()
            }
            dialog.setNegativeButton("Schließen",null).show()
        }
    }
}
