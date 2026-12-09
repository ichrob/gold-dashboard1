package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test
import java.time.ZoneId

class OwnerReaderRuleCatalogTest {
    private val utc = ZoneId.of("UTC")
    private fun snapshot() = OwnerReaderRuleCatalog.Snapshot(
        connected = true, textAccess = true, windowAccess = false,
        searchRunning = false, detailRunning = true,
        budget = ProductReadRequest.Budget(45000L, 15),
        searchEvent = OwnerReaderRuleCatalog.Event("PROTECTED_PASSWORD", "2026-12-09T10:15:30Z"),
        detailEvent = OwnerReaderRuleCatalog.Event("READ_TIMEOUT", "2026-12-08T08:01:02Z")
    )

    @Test fun everyReaderEntryIsReadOnlyAndUsesDistinctIds() {
        val rules = OwnerReaderRuleCatalog.rules(snapshot(), utc)
        val defaults = OwnerRuleCatalog.defaults()
        val all = OwnerRuleCatalog.rules(defaults) + rules
        assertEquals(all.size, all.map { it.id }.distinct().size)
        assertEquals(7, rules.size)
        for (rule in rules) {
            assertEquals(OwnerRuleCatalog.Kind.TECHNICAL, rule.kind)
            assertNull(OwnerRuleCatalog.withSwitch(defaults, rule.id, true))
            assertNull(OwnerRuleCatalog.withLimit(defaults, rule.id, 1))
            assertNull(rule.min)
            assertNull(rule.max)
        }
    }

    @Test fun selectedBudgetAndHardLimitsComeFromTheReaderWithoutImpliedActivity() {
        val rules = OwnerReaderRuleCatalog.rules(snapshot(), utc)
        val budget = rules.first { it.id == "reader.requestBudget" }
        assertEquals("45 Sekunden · 15 Versuche", budget.current)
        assertEquals("${ProductReadRequest.DEFAULT_DURATION_MILLIS / 1000} Sekunden · ${ProductReadRequest.DEFAULT_ATTEMPTS} Versuche", budget.defaultValue)
        assertEquals("${ProductReadRequest.MAX_DURATION_MILLIS / 1000} Sekunden · ${ProductReadRequest.MAX_ATTEMPTS} Versuche",
            rules.first { it.id == "reader.maximumBudget" }.current)
        assertTrue(budget.title.contains("kein Nachweis"))
        assertTrue(rules.first { it.id == "reader.run" }.current.contains("kein Erfolgsnachweis"))
        val absent = OwnerReaderRuleCatalog.rules(snapshot().copy(budget = null), utc)
        assertEquals("Keine gespeicherte Leseanfrage", absent.first { it.id == budget.id }.current)
    }

    @Test fun copiedReportKeepsDifferentOriginalTimesAndSpecificProtectionCause() {
        val report = OwnerRuleCatalog.report(OwnerReaderRuleCatalog.rules(snapshot(), utc))
        assertTrue(report.contains("09.12.2026 · 10:15:30 · PROTECTED_PASSWORD"))
        assertTrue(report.contains("08.12.2026 · 08:01:02 · READ_TIMEOUT"))
        assertTrue(report.contains("GoldSearchRun / PhoneDiagnosticPolicy"))
        assertTrue(report.contains("MorningReadRun / PhoneDiagnosticPolicy"))
        assertTrue(report.contains("Textzugriff: ja · Fensterzugriff: nein"))
        assertTrue(report.contains("Die gespeicherte Server-Produktprüfung steht im eigenen Abschnitt"))
        assertTrue(report.contains("Cloudflare-Simulationen sind noch nicht erfasst"))
    }

    @Test fun missingOrUntrustedMetadataNeverBecomesAClockOrRawDisclosure() {
        val untrusted = "private screen text <token>"
        val rules = OwnerReaderRuleCatalog.rules(snapshot().copy(
            searchEvent = OwnerReaderRuleCatalog.Event(untrusted, untrusted), detailEvent = null), utc)
        val report = OwnerRuleCatalog.report(rules)
        assertFalse(report.contains(untrusted))
        assertTrue(rules.first { it.id == "reader.searchEvent" }.current.contains("Zeit unbekannt · OTHER"))
        assertEquals("Kein Ereignis dokumentiert · Zeit unbekannt", rules.first { it.id == "reader.detailEvent" }.current)
        val generic = OwnerReaderRuleCatalog.rules(snapshot().copy(
            searchEvent = OwnerReaderRuleCatalog.Event("PROTECTED_VIEW", null)), utc)
        assertTrue(generic.first { it.id == "reader.searchEvent" }.current.contains("Unterursache im Ereignis nicht dokumentiert"))
    }
}
