package ch.bob.degirocompanion

import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

/** Display-only projection. No settings writer, server request, or product permission. */
internal object OwnerServerRuleCatalog {
    private val format = DateTimeFormatter.ofPattern("dd.MM.yyyy · HH:mm:ss", Locale.GERMAN)
    private val labels = mapOf(
        "identity" to "Produktidentität", "list-identity" to "Zuordnung zur ursprünglichen Liste",
        "direction" to "Produktrichtung", "underlying" to "Basiswert", "currency" to "Währung",
        "factor" to "Faktor", "future" to "Future-Zuordnung", "venue" to "Handelsplatz",
        "terminated" to "Produktbeendigung", "source-status-conflict" to "Widersprüchlicher Quellenstatus",
        "quote" to "Kursnachweis", "quote-time" to "Kursquellzeit", "leverage" to "Hebelnachweis",
        "leverage-time" to "Hebelquellzeit", "ko" to "KO-Nachweis", "ko-time" to "KO-Quellzeit",
        "strike" to "Basispreisnachweis", "ratio" to "Bezugsverhältnis", "maturity" to "Laufzeitnachweis",
        "market-closed" to "Geschlossener Markt", "market-status" to "Marktstatus")
    private val reasons = mapOf(
        "not-received" to "Noch kein passender Server-Prüfstand empfangen",
        "not-observed" to "Noch kein gespeicherter Produktprüfstand verfügbar",
        "audit-unavailable" to "Gespeicherte Produktprüfung nicht verfügbar",
        "generation-mismatch" to "Produktprüfung gehört nicht zur gespeicherten Liste",
        "generation-changed" to "Liste wurde seit der Prüfung geändert",
        "invalid-evidence" to "Prüfstand fehlt oder entspricht nicht dem vereinbarten Format",
        "source-stale" to "Gespeicherte Produktprüfung ist älter als die übermittelte Prüfstandsgrenze",
        "source-future" to "Eine Originalzeit liegt in der Zukunft; Zeitbasis nicht bestätigt",
        "local-time-unavailable" to "Lokale Zeitbasis nach Neustart oder Zeitänderung nicht bestätigt")

    fun rules(state: OwnerProductEvidence.State, zone: ZoneId = ZoneId.systemDefault()): List<OwnerRuleCatalog.Rule> {
        fun rule(id: String, title: String, value: String) = OwnerRuleCatalog.Rule("serverProducts.$id", title,
            OwnerRuleCatalog.Kind.TECHNICAL, value, null, "degiro-product-audit · bestehende Diagnosebestätigung")
        fun duration(value: Long) = when {
            value % 3600000L == 0L -> "${value / 3600000L} Stunden ($value ms)"
            value % 60000L == 0L -> "${value / 60000L} Minuten ($value ms)"
            value % 1000L == 0L -> "${value / 1000L} Sekunden ($value ms)"
            else -> "$value Millisekunden"
        }
        fun original(value: String?): String {
            val millis = OwnerProductEvidence.timestampMillis(value) ?: return "Originalzeit unbekannt"
            return format.withZone(zone).format(Instant.ofEpochMilli(millis)) + " · Original: $value"
        }
        val evidence = state.evidence
        val observation = evidence?.observation
        val reason = state.unavailable ?: observation?.reason
        val available = observation?.takeIf { it.state == "observed" && reason == null }
        val observed = available != null
        val limits = evidence?.limits
        return listOf(
            rule("coverage", "Server-Produktprüfung · Umfang",
                "Anonymer gespeicherter Prüfstand und übermittelte Zeitgrenzen. Nur lesbar, keine Handelsfreigabe. Cloudflare-Simulationen sind noch nicht angebunden."),
            rule("status", "Gespeicherter Prüfstand · Prüfung beim Öffnen der Übersicht",
                if (observed) "Beim Öffnen innerhalb der übermittelten Prüfstandsgrenze; kein Nachweis aktueller Kurse und keine Handelsfreigabe"
                else "Nicht verfügbar · " + (reasons[reason ?: "not-received"] ?: reasons.getValue("invalid-evidence"))),
            rule("quoteLimit", "Vom Server übermittelte Grenze · Kursnachweis",
                limits?.let { duration(it.quoteMaxAgeMs) } ?: "Keine gültige Servergrenze empfangen"),
            rule("barrierLimit", "Vom Server übermittelte Grenze · KO-Nachweis",
                limits?.let { duration(it.barrierMaxAgeMs) } ?: "Keine gültige Servergrenze empfangen"),
            rule("reportLimit", "Vom Server übermittelte Grenze · gespeicherter Prüfstand",
                limits?.let { duration(it.reportMaxAgeMs) } ?: "Keine gültige Servergrenze empfangen"),
            rule("auditAt", "Originaler Auditabschluss · keine Kursquellzeit", original(observation?.auditAt)),
            rule("listAt", "Originale Zeit der Produktliste", original(observation?.listAt)),
            rule("blocked", "Produkte mit fehlenden Nachweisen im gespeicherten Prüfstand",
                if (available != null) "${available.blocked} von ${available.total} · keine Anzahl erlaubter Orders"
                else "Kein verfügbarer Zählstand"),
            rule("causes", "Ursachen im gespeicherten Prüfstand",
                if (available == null) "Kein verfügbarer Ursachenstand"
                else if (available.codes.isEmpty()) "Keine fehlenden Nachweise im gespeicherten Stand gemeldet; keine Handelsfreigabe"
                else available.codes.joinToString("\n") { "${labels.getValue(it.code)} (${it.code}): ${it.count} Produkte" } +
                    "\nEin Produkt kann mehrere Ursachen haben.")
        )
    }
}
