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
    private var firstCrop: FavoritesCropPreview? = null

    fun rememberCrop(pixels: IntArray, width: Int, height: Int, star: Int, approved: Boolean) {
        // Each frame owns a fresh masked array that the service only reads.
        if (firstCrop == null) firstCrop = FavoritesCropPreview(pixels, width, height, star, approved)
    }

    fun close(value: String) {
        try {
            event(when (val crop = firstCrop) {
                null -> "Diagnosebild fehlt · keine Bildprüfung aufgezeichnet"
                else -> if (crop.save(file)) "Diagnosebild lokal gespeichert" else "Diagnosebild konnte nicht gespeichert werden"
            })
            event(value)
        } finally {
            firstCrop = null
            writer.close()
        }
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
            "ACTION_TARGET_MISSING" -> "Zielknoten vor Aktion fehlt"
            "ACTION_ROOT_MISSING" -> "Aktives Fenster vor Aktion fehlt"
            "ACTION_APP_CHANGED" -> "App-Kontext vor Aktion gewechselt"
            "ACTION_WINDOW_CHANGED" -> "Fenster-ID vor Aktion gewechselt"
            "POST_CLICK_ROOT_MISSING" -> "Nach angenommenem Tipp fehlt das aktive Fenster"
            "POST_CLICK_APP_CHANGED" -> "Nach angenommenem Tipp ist eine andere App aktiv"
            "POST_CLICK_WINDOW_CHANGED" -> "Nach angenommenem Tipp hat die Fenster-ID gewechselt"
            "POST_CLICK_WINDOW_SAME" -> "Nach angenommenem Tipp blieb die Fenster-ID gleich"
            "POST_CLICK_TARGET_SELECTED" -> "Favoriten-Reiter meldet nach dem Tipp ausgewählt"
            "POST_CLICK_TARGET_UNSELECTED" -> "Favoriten-Reiter meldet nach dem Tipp nicht ausgewählt"
            "POST_CLICK_DESTINATION_VISIBLE" -> "Favoriten-Zielinhalt ist nach dem Tipp sichtbar"
            "POST_CLICK_DESTINATION_MISSING" -> "Favoriten-Zielinhalt ist nach dem Tipp nicht sichtbar"
            "FOCUSED_PARTIAL_CLICK_NEIGHBOR" -> "Nachbarreiter mit Klickaktion überlappt Favoriten teilweise"
            "FOCUSED_PARTIAL_CLICK_LAUNCHER" -> "Startschaltfläche mit Klickaktion überlappt Favoriten teilweise"
            "FOCUSED_PARTIAL_CLICK_OTHER_NAMED" -> "Anderes benanntes Element mit Klickaktion überlappt Favoriten teilweise"
            "FOCUSED_PARTIAL_CLICK_UNNAMED" -> "Unbenanntes Element mit Klickaktion überlappt Favoriten teilweise"
            "TARGET_READY" -> "Favoriten als bedienbares Ziel erkannt"
            "LABEL_PASSIVE" -> "Beschriftung vorhanden, kein bedienbares Element"
            "LABEL_MISSING" -> "Beschriftung fehlt"
            "CLICK_ACCEPTED" -> "Android hat den Tipp angenommen"
            "CLICK_REJECTED" -> "Android hat den Tipp abgelehnt"
            "SEMANTIC_CLICK_ATTEMPT" -> "Android-Bedienelement angeklickt"
            "VISUAL_CLICK_ATTEMPT" -> "Visuell geprüften Bildschirmtipp angefordert"
            "VISUAL_GESTURE_COMPLETED" -> "Bildschirmgeste beendet; Zielwechsel noch zu prüfen"
            "VISUAL_GESTURE_CANCELLED" -> "Bildschirmgeste abgebrochen"
            "VISUAL_CONTEXT" -> "Alternativweg nicht für diesen Auftragskontext freigegeben"
            "VISUAL_TOO_EARLY" -> "Alternative erst nach zwei Klickversuchen"
            "VISUAL_LIMIT" -> "Drei visuelle Alternativversuche erreicht"
            "VISUAL_PROTECTED" -> "Geschützte Ansicht erkannt"
            "VISUAL_MARKET_MISSING" -> "Passive Marktansicht noch nicht eindeutig nachgewiesen"
            "VISUAL_SENSITIVE" -> "Kontextprüfung verhindert Bildprüfung"
            "VISUAL_INPUT_BLOCK" -> "Nicht eindeutig leeres Markt-Suchfeld erkannt"
            "VISUAL_ACTION_BLOCK" -> "Nicht als gewöhnliches Marktelement belegtes Bedienelement"
            "VISUAL_ACTION_TRADE" -> "Kauf-/Verkauf-Bedienelement erkannt"
            "VISUAL_ACTION_LAUNCHER" -> "Order-Startschaltfläche erkannt"
            "VISUAL_ACTION_CLEAR" -> "Schaltfläche zum Leeren einer Liste erkannt"
            "VISUAL_ACTION_IDENTITY" -> "Anmeldebezogenes Bedienelement erkannt"
            "VISUAL_ACTION_FORM" -> "Formularbezogenes Bedienelement erkannt"
            "VISUAL_ACTION_OTHER" -> "Andere noch nicht klassifizierte Schaltfläche erkannt"
            "VISUAL_ACTION_REGION_OUTSIDE" -> "Bedienelement liegt außerhalb der unteren Navigationsleiste"
            "VISUAL_ACTION_REGION_OVERLAP" -> "Bedienelement liegt im unteren Bildschirmviertel"
            "FOCUSED_VISUAL_CONTEXT" -> "Gezielte Bildprüfung: Markt- oder Launcher-Kontext nicht eindeutig"
            "FOCUSED_VISUAL_GEOMETRY" -> "Gezielte Bildprüfung: Favoriten-Fläche nicht eindeutig"
            "FOCUSED_VISUAL_TARGET_OVERLAP" -> "Order-Startfläche überlappt tatsächliche Favoriten-Fläche"
            "FOCUSED_VISUAL_COMPETING_CONTROL" -> "Weiteres Bedienelement berührt den Favoriten-Bereich"
            "FOCUSED_BLOCK_UNKNOWN_BOUNDS" -> "Konkurrierendes Element hat unklare oder außerhalb liegende Grenzen"
            "FOCUSED_DISJOINT_CLIPPED" -> "Abgeschnittenes, nicht sensibles Element liegt vollständig außerhalb des Zielbereichs"
            "FOCUSED_BLOCK_MARGIN" -> "Anderes Bedienelement berührt nur den Sicherheitsrand"
            "FOCUSED_BLOCK_ANCESTOR" -> "Übergeordnetes Element besitzt nicht eindeutig passive Eigenschaften"
            "FOCUSED_BLOCK_DESCENDANT" -> "Untergeordnetes Element besitzt nicht eindeutig passive Eigenschaften"
            "FOCUSED_BLOCK_OTHER" -> "Unabhängiges Element überlappt den Favoriten-Knopf"
            "FOCUSED_BLOCK_KIND_LAYOUT" -> "Konflikt: Android-Layout"
            "FOCUSED_BLOCK_KIND_WEB" -> "Konflikt: WebView"
            "FOCUSED_BLOCK_KIND_WIDGET" -> "Konflikt: Android-Bedienelement"
            "FOCUSED_BLOCK_KIND_OTHER" -> "Konflikt: anderer Knotentyp"
            "FOCUSED_BLOCK_HAS_CLICK" -> "Konfliktknoten bietet eine Klickaktion an"
            "FOCUSED_BLOCK_NO_CLICK" -> "Konfliktknoten bietet keine Klickaktion an"
            "FOCUSED_BLOCK_PARENT_UNKNOWN" -> "Elternbeziehung nicht sicher belegt"
            "FOCUSED_BLOCK_UNNAMED" -> "Konfliktknoten ohne Beschriftung"
            "FOCUSED_BLOCK_NAMED" -> "Konfliktknoten mit Beschriftung"
            "FOCUSED_BLOCK_COVERS_TARGET" -> "Konfliktfläche umfasst den gesamten Favoriten-Knopf"
            "FOCUSED_BLOCK_PARTIAL_TARGET" -> "Konfliktfläche überdeckt einen Teil des Favoriten-Knopfs"
            "FOCUSED_MULTIPLE_BLOCKERS" -> "Mehrere unterschiedliche Konfliktknoten vorhanden"
            "FOCUSED_BLOCK_SENSITIVE" -> "Konkurrierendes Element ist sensibel oder editierbar"
            "FOCUSED_ADJACENT_ALLOWED" -> "Eindeutig benannter Nachbarreiter endet außerhalb des Favoriten-Knopfs"
            "FOCUSED_LAYOUT_ALLOWED" -> "Nachgewiesener passiver Layout-Container ohne Bedienaktion"
            "FOCUSED_VISUAL_ANCHORS" -> "Nachbarreiter der Favoriten nicht eindeutig lokalisiert"
            "FOCUSED_ANCHOR_LEFT_MISSING" -> "Linker Nachbarreiter nicht räumlich nachgewiesen"
            "FOCUSED_ANCHOR_RIGHT_MISSING" -> "Rechter Nachbarreiter nicht räumlich nachgewiesen"
            "FOCUSED_ANCHOR_LEFT_AMBIGUOUS" -> "Mehrdeutiger linker Nachbarreiter"
            "FOCUSED_ANCHOR_RIGHT_AMBIGUOUS" -> "Mehrdeutiger rechter Nachbarreiter"
            "FOCUSED_ANCHOR_NESTED" -> "Zusammengehöriger Nachbarreiter und Beschriftung nachgewiesen"
            "FOCUSED_VISUAL_READY" -> "Favoriten-Fläche unabhängig vom Order-Start räumlich bestätigt"
            "FOCUSED_VISUAL_TEXT" -> "Favoriten im isolierten Bildausschnitt gelesen"
            "FOCUSED_VISUAL_CLICK" -> "Alternativer Tipp auf isoliert bestätigte Favoriten-Fläche"
            "FAVORITES_TAP_SELECT" -> "Android-Auswahlaktion des Favoriten-Reiters angefordert"
            "FAVORITES_CONFIRMED_SELECT" -> "Favoriten-Zielinhalt nach Android-Auswahlaktion bestätigt"
            "FAVORITES_TAP_SEMANTIC" -> "Methode: Android-Bedienelement"
            "FAVORITES_TAP_LABEL" -> "Methode: erkannte Favoriten-Schrift"
            "FAVORITES_TAP_CENTER" -> "Methode: Mitte der bestätigten Favoriten-Fläche"
            "FAVORITES_TAP_UPPER_INTERIOR" -> "Methode: oberer Innenbereich derselben bestätigten Fläche"
            "FAVORITES_TAP_LEGACY_OCR" -> "Methode: bisherige Bild-Navigation"
            "FOCUSED_METHOD_READY" -> "Nächster eigenständiger Tippweg vorbereitet"
            "FOCUSED_METHOD_EXHAUSTED" -> "Keine weitere unterschiedliche Zielposition aus diesem Bild ableitbar"
            "FAVORITES_PREVIOUS_UNCONFIRMED" -> "Vorheriger Versuch ohne bestätigten Zielwechsel"
            "FAVORITES_CONFIRMED_SEMANTIC" -> "Ziel nach Android-Bedienelement bestätigt"
            "FAVORITES_CONFIRMED_LABEL" -> "Ziel nach Schrift-Tipp bestätigt"
            "FAVORITES_CONFIRMED_CENTER" -> "Ziel nach Tipp in Flächenmitte bestätigt"
            "FAVORITES_CONFIRMED_UPPER_INTERIOR" -> "Ziel nach Tipp im oberen Innenbereich bestätigt"
            "FAVORITES_CONFIRMED_LEGACY_OCR" -> "Ziel nach bisheriger Bild-Navigation bestätigt"
            "VISUAL_ACTION_REGION_UNKNOWN" -> "Bedienelement räumlich nicht eindeutig einzuordnen"
            "VISUAL_LABEL_BLOCK" -> "Nicht freigegebene Beschriftung im Markt-Kontext"
            "VISUAL_FORM_BLOCK" -> "Anmelde-, Orderformular- oder Dialogmerkmale erkannt"
            "VISUAL_REGION_BLOCK" -> "Eingabefeld fokussiert oder im Bildausschnitt"
            "VISUAL_METHOD_PAUSED" -> "Wirkungslose Klickmethode vorübergehend angehalten"
            "RETRY_REEVALUATE" -> "Neuer Versuch: Bedienbaum aktualisieren und Ziel neu erkennen"
            "RETRY_SEMANTIC" -> "Erneut geprüftes Favoriten-Bedienelement angeklickt"
            "RETRY_CONTEXT_WAIT" -> "Warte auf eindeutigen Markt-Kontext und Favoriten-Ziel"
            "VISUAL_DESTINATION_CONFIRMED" -> "Favoriten-Auswahl nach visuellem Versuch am Bedienbaum bestätigt"
            "VISUAL_CONTEXT_ALLOWED" -> "Markt-Kontext und Bildausschnitt geeignet"
            "VISUAL_TARGET_AMBIGUOUS" -> "Favoriten-Knopf im Bedienbaum nicht eindeutig"
            "VISUAL_ALREADY_SELECTED" -> "Favoriten bereits als ausgewählt gemeldet"
            "VISUAL_API_UNSUPPORTED" -> "Android-Fensterbildaufnahme nicht unterstützt"
            "VISUAL_READY" -> "Visueller Alternativweg zulässig"
            "VISUAL_WAITING" -> "Bob bereitet alternativen Bildschirmtipp vor"
            "VISUAL_GEOMETRY" -> "Bildposition stimmt nicht mit Knopfgrenzen überein"
            "VISUAL_CAPTURE_REQUESTED" -> "Lokale Bildprüfung angefordert"
            "VISUAL_FRAME_CHANGED" -> "Fenster oder Zielposition hat sich geändert"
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
        // Older receipts kept these two booleans only in the private chronological log.
        // Enrich only the matching finished event, never a later test or a recovered summary.
        fun selectionEvidence(c: Context, event: org.json.JSONObject) {
            val counts = event.optJSONObject("favoritesObservations") ?: return
            if (event.optInt("favoritesClickAttempts") != 1 || counts.optInt("FAVORITES_TAP_SEMANTIC") != 1 ||
                counts.has("FIRST_SELECT_OFFERED") || counts.has("FIRST_SELECT_ABSENT")) return
            val end = runCatching { Instant.parse(event.getString("at")).toEpochMilli() }.getOrNull() ?: return
            val log = files(c).singleOrNull { file ->
                val start = file.nameWithoutExtension.toLongOrNull()
                start != null && start <= end && kotlin.math.abs(file.lastModified() - end) < 1000
            } ?: return
            val pattern = Regex("""^\d{2}:\d{2}:\d{2}\.\d{3}  Erste Reiteraktion · Auswahl angeboten: (true|false) · geprüfter Marktkontext: (true|false)$""")
            val result = runCatching { log.useLines { lines ->
                lines.take(2048).mapNotNull(pattern::matchEntire).take(2).toList().singleOrNull()
            } }.getOrNull() ?: return
            counts.put(if (result.groupValues[1] == "true") "FIRST_SELECT_OFFERED" else "FIRST_SELECT_ABSENT", 1)
            counts.put(if (result.groupValues[2] == "true") "FIRST_SELECT_CONTEXT_READY" else "FIRST_SELECT_CONTEXT_MISSING", 1)
        }

        fun start(c: Context): FavoritesTestReport {
            recover(c)
            files(c).drop(19).forEach { old ->
                FavoritesCropPreview.path(old).delete()
                old.delete()
            }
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
                val log = reports.getOrNull(index)
                FavoritesCropPreview.show(a, log) {
                    val body = log?.readText() ?: WorkflowResultStore.detail(older[index - reports.size])
                    AlertDialog.Builder(a).setTitle("Favoriten-Testverlauf").setMessage(body)
                        .setNeutralButton("Kopieren") { _, _ ->
                            val clipboard = a.getSystemService(Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
                            clipboard.setPrimaryClip(android.content.ClipData.newPlainText("Favoriten-Testverlauf",body))
                        }.setPositiveButton("Schließen", null).show()
                }
            }
            dialog.setNegativeButton("Schließen",null).show()
        }
    }
}
