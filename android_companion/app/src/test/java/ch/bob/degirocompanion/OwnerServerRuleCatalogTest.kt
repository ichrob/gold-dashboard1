package ch.bob.degirocompanion

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.time.ZoneId

class OwnerServerRuleCatalogTest {
    private val utc = ZoneId.of("UTC")
    private val now = OwnerProductEvidence.Clock(1796817630000L, 1000, 7, "c".repeat(32))
    private fun accepted(value: Any? = OwnerProductEvidenceFixtures.projection()) = requireNotNull(
        OwnerProductEvidence.acknowledge(true, "a".repeat(32), "a".repeat(32), "a".repeat(32), true, true, value, now))

    @Test fun serverEntriesAreStrictlyReadOnlyAndCannotBecomeSettings() {
        val rules = OwnerServerRuleCatalog.rules(accepted(), utc)
        val defaults = OwnerRuleCatalog.defaults()
        assertEquals(9, rules.size)
        val local = OwnerRuleCatalog.rules(defaults)
        assertEquals(local.size + rules.size, (local + rules).map { it.id }.distinct().size)
        for (rule in rules) {
            assertEquals(OwnerRuleCatalog.Kind.TECHNICAL, rule.kind)
            assertNull(rule.defaultValue); assertNull(rule.min); assertNull(rule.max)
            assertNull(OwnerRuleCatalog.withSwitch(defaults, rule.id, true))
            assertNull(OwnerRuleCatalog.withLimit(defaults, rule.id, 999))
        }
    }

    @Test fun humanReadableCopiedReportKeepsBothOriginalTimesWithoutReceiptTime() {
        val state = accepted(OwnerProductEvidenceFixtures.projection("observed_all_21_wire_codes"))
        val report = OwnerRuleCatalog.report(OwnerServerRuleCatalog.rules(state, utc))
        assertTrue(report.contains("Original: 2026-12-09T12:00:00Z"))
        assertTrue(report.contains("Original: 2026-12-09T11:00:00Z"))
        assertTrue(report.contains("Auditabschluss · keine Kursquellzeit"))
        assertFalse(report.contains("12:00:30"))
        assertFalse(report.contains(now.process))
        assertFalse(report.contains("schemaVersion"))
        assertTrue(report.contains("Kursquellzeit (quote-time): 12 Produkte"))
        assertTrue(report.contains("KO-Quellzeit (ko-time): 12 Produkte"))
        assertTrue(report.contains("Ein Produkt kann mehrere Ursachen haben"))
        assertTrue(report.contains("keine Handelsfreigabe"))
    }

    @Test fun unavailableObservationRetainsOnlyActualServerLimitsAndOriginalTimes() {
        val raw = OwnerProductEvidenceFixtures.projection("unavailable_with_original_limits")
        raw.getJSONObject("limits").put("quoteMaxAgeMs", 1234).put("barrierMaxAgeMs", 5678).put("reportMaxAgeMs", 9012)
        val report = OwnerRuleCatalog.report(OwnerServerRuleCatalog.rules(accepted(raw), utc))
        assertTrue(report.contains("1234 Millisekunden"))
        assertTrue(report.contains("5678 Millisekunden"))
        assertTrue(report.contains("9012 Millisekunden"))
        assertTrue(report.contains("Vom Server übermittelte Grenze"))
        assertTrue(report.contains("Originalzeit unbekannt"))
        assertTrue(report.contains("Kein verfügbarer Zählstand"))
        assertFalse(report.contains("90000"))
        assertFalse(report.contains("12:00:30"))
    }

    @Test fun missingOrUntrustedProjectionCannotSupplyDefaultsOrRawContent() {
        for (raw in listOf(null, JSONObject.NULL, OwnerProductEvidenceFixtures.projection().put("screen", "private marker"))) {
            val report = OwnerRuleCatalog.report(OwnerServerRuleCatalog.rules(accepted(raw), utc))
            assertTrue(report.contains("Keine gültige Servergrenze empfangen"))
            assertTrue(report.contains("Originalzeit unbekannt"))
            assertFalse(report.contains("private marker"))
            assertFalse(report.contains("90000"))
            assertFalse(report.contains("28800000"))
            assertFalse(report.contains("180000"))
        }
    }

    @Test fun agedStandHasNoAvailableCountsButStillShowsItsOriginalAuditTime() {
        val state = OwnerProductEvidence.advance(accepted(), now.copy(wallMs = now.wallMs + 180001, elapsedMs = now.elapsedMs + 180001))
        val report = OwnerRuleCatalog.report(OwnerServerRuleCatalog.rules(state, utc))
        assertTrue(report.contains("älter als die übermittelte Prüfstandsgrenze"))
        assertTrue(report.contains("Kein verfügbarer Zählstand"))
        assertTrue(report.contains("Kein verfügbarer Ursachenstand"))
        assertTrue(report.contains("Original: 2026-12-09T12:00:00Z"))
        assertTrue(report.contains("180000 ms"))
    }
}
