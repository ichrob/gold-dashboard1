package ch.bob.degirocompanion

import android.content.Context
import org.json.JSONObject
import java.time.ZoneId

/** Read-only adapter of existing reader metadata, never a permission or store. */
internal object OwnerReaderRuleCatalog {
    data class Event(val code: String?, val at: String?)
    data class Snapshot(
        val connected: Boolean, val textAccess: Boolean, val windowAccess: Boolean,
        val searchRunning: Boolean, val detailRunning: Boolean,
        val budget: ProductReadRequest.Budget?,
        val searchEvent: Event?, val detailEvent: Event?
    )

    fun load(context: Context): Snapshot {
        val detail = runCatching {
            val raw = MorningReadRun.latestSnapshot(context) ?: return@runCatching null
            val events = JSONObject(raw).optJSONArray("events") ?: return@runCatching null
            val event = events.optJSONObject(events.length() - 1) ?: return@runCatching null
            Event(event.optString("code"), event.optString("at"))
        }.getOrNull()
        return Snapshot(
            ProductReadDiagnostics.connected, ProductReadDiagnostics.canRead,
            ProductReadDiagnostics.windowAccess, GoldSearchRun.running, MorningReadRun.running,
            ProductReadRequest.requestedBudget(),
            GoldSearchRun.lastCode?.let { Event(it, GoldSearchRun.lastEventAt) }, detail
        )
    }

    fun rules(snapshot: Snapshot, zone: ZoneId = ZoneId.systemDefault()): List<OwnerRuleCatalog.Rule> {
        fun rule(id: String, title: String, current: String, source: String, default: String? = null) =
            OwnerRuleCatalog.Rule(id, title, OwnerRuleCatalog.Kind.TECHNICAL, current, default, source)
        fun flag(value: Boolean) = if (value) "ja" else "nein"
        fun budget(duration: Long, attempts: Int) = "${duration / 1000} Sekunden · $attempts Versuche"
        fun event(value: Event?): String {
            val rawCode = value?.code?.takeIf { it.isNotBlank() }
                ?: return "Kein Ereignis dokumentiert · Zeit unbekannt"
            val code = PhoneDiagnosticPolicy.code(rawCode)
            return WorkflowErrorTime.stampIso(value?.at.orEmpty(), zone) + " · " + code +
                if (code == "PROTECTED_VIEW") " · Unterursache im Ereignis nicht dokumentiert; Einlesebericht prüfen" else ""
        }
        return listOf(
            rule("reader.coverage", "Produktleser-Abdeckung",
                "Lokale Metadaten und feste Lesergrenzen · nur lesbar. Die gespeicherte Server-Produktprüfung steht im eigenen Abschnitt; Cloudflare-Simulationen sind noch nicht erfasst.",
                "OwnerReaderRuleCatalog"),
            rule("reader.access", "Produktleser · Merkmale im aktuellen App-Prozess",
                "Dienst verbunden: ${flag(snapshot.connected)} · Textzugriff: ${flag(snapshot.textAccess)} · Fensterzugriff: ${flag(snapshot.windowAccess)}",
                "ProductReadDiagnostics"),
            rule("reader.run", "Produktleser · Laufmeldungen im aktuellen App-Prozess",
                "Goldsuche: ${flag(snapshot.searchRunning)} · Detaillauf: ${flag(snapshot.detailRunning)} · kein Erfolgsnachweis",
                "GoldSearchRun / MorningReadRun"),
            rule("reader.requestBudget", "Gespeicherter Anfragerahmen · kein Nachweis einer gültigen Laufzeit",
                snapshot.budget?.let { budget(it.durationMillis, it.attemptLimit) } ?: "Keine gespeicherte Leseanfrage",
                "ProductReadRequest", budget(ProductReadRequest.DEFAULT_DURATION_MILLIS, ProductReadRequest.DEFAULT_ATTEMPTS)),
            rule("reader.maximumBudget", "Feste Obergrenze einer Leseanfrage · Goldlisten-Rahmen",
                budget(ProductReadRequest.MAX_DURATION_MILLIS, ProductReadRequest.MAX_ATTEMPTS), "ProductReadRequest"),
            rule("reader.searchEvent", "Letztes Goldsuch-Ereignis · Arbeitsspeicher",
                event(snapshot.searchEvent), "GoldSearchRun / PhoneDiagnosticPolicy"),
            rule("reader.detailEvent", "Letztes gespeichertes Detailereignis · kann aus einem früheren Lauf stammen",
                event(snapshot.detailEvent), "MorningReadRun / PhoneDiagnosticPolicy")
        )
    }
}
