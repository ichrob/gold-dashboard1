package ch.bob.degirocompanion

import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

/** Display-only configuration facts. No controls, requests or execution claims. */
internal object OwnerCloudflareRuleCatalog {
    private val format = DateTimeFormatter.ofPattern("dd.MM.yyyy · HH:mm:ss", Locale.GERMAN)
    private val reasons = mapOf(
        "not-observed" to "Noch keine Konfigurationsbeobachtung verfügbar",
        "source-unavailable" to "Konfigurationsquelle nicht verfügbar",
        "invalid-evidence" to "Konfigurationsbeobachtung fehlt oder entspricht nicht dem vereinbarten Format",
        "source-stale" to "Originalbeobachtung ist älter als die übermittelte Anzeigefrist",
        "source-future" to "Originalbeobachtung liegt in der Zukunft; Zeitbasis nicht bestätigt",
        "clock-changed" to "Zeitbasis nach Neustart oder Zeitänderung nicht bestätigt")

    fun rules(state: OwnerCloudflareConfig.State, zone: ZoneId = ZoneId.systemDefault()): List<OwnerRuleCatalog.Rule> {
        fun rule(id: String, title: String, value: String) = OwnerRuleCatalog.Rule("cloudflareConfig.$id", title,
            OwnerRuleCatalog.Kind.TECHNICAL, value, null,
            "cloudflare-source-state · dispatcher-configuration · bestehende Diagnosebestätigung")
        val evidence = state.evidence
        val observation = evidence?.observation
        val reason = state.unavailable ?: observation?.reason
        val available = observation?.takeIf { it.state == "observed" && reason == null }
        val original = observation?.observedAt
        val millis = OwnerProductEvidence.timestampMillis(original)
        val limit = evidence?.reportMaxAgeMs
        return listOf(
            rule("coverage", "Cloudflare · beobachtete Dispatcher-Konfiguration",
                "Konfigurationsschalter und Worker-Anschluss. Nur lesbar; keine Aussage über ausgeführte Classic-Läufe, Zeitplanung, Konten, Marktdaten oder Orders."),
            rule("status", "Cloudflare-Konfiguration · Prüfung beim Öffnen der Übersicht",
                if (available != null) "Gespeicherte Beobachtung beim Öffnen innerhalb der übermittelten Anzeigefrist"
                else "Nicht verfügbar · " + (reasons[reason ?: "not-observed"] ?: reasons.getValue("invalid-evidence"))),
            rule("reportLimit", "Vom Server übermittelte Anzeigefrist · Cloudflare-Konfiguration",
                if (limit == null) "Keine gültige Servergrenze empfangen"
                else if (limit % 1000L == 0L) "${limit / 1000L} Sekunden ($limit ms)" else "$limit Millisekunden"),
            rule("observedAt", "Originalzeit der Konfigurationsbeobachtung · keine Classic-Laufzeit",
                if (millis == null) "Originalzeit unbekannt"
                else format.withZone(zone).format(Instant.ofEpochMilli(millis)) + " · Original: $original"),
            rule("dispatchEnabled", "Classic-Dispatcher · beobachteter Konfigurationsschalter",
                when (available?.classicDispatchEnabled) {
                    true -> "Aktiviert (beobachteter Konfigurationswert)"
                    false -> "Deaktiviert (beobachteter Konfigurationswert)"
                    null -> "Nicht nachgewiesen"
                }),
            rule("writerBound", "Classic-Worker · aufrufbarer Anschluss beobachtet",
                when (available?.classicWriterBound) {
                    true -> "Vorhanden (beobachtete Bindung; keine Ausführungsbestätigung)"
                    false -> "Nicht vorhanden (beobachteter Konfigurationswert)"
                    null -> "Nicht nachgewiesen"
                })
        )
    }
}
