package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test
import java.time.ZoneId

class OwnerCloudflareRuleCatalogTest {
    private val utc = ZoneId.of("UTC")
    private val report = "a".repeat(32)
    private val process = "c".repeat(32)
    private val clock = OwnerProductEvidence.Clock(1796817610000L, 1000L, 7, process)
    private fun accepted(name: String = "observed_disabled") = requireNotNull(OwnerCloudflareConfig.acknowledge(
        true, report, report, report, true, true, OwnerCloudflareConfigFixtures.projection(name), clock))
    private fun rules(state: OwnerCloudflareConfig.State = accepted()) = OwnerCloudflareRuleCatalog.rules(state, utc)
    private fun value(rules: List<OwnerRuleCatalog.Rule>, id: String) = rules.first { it.id == "cloudflareConfig.$id" }.current

    @Test fun configurationCatalogIsTechnicalAndHasNoControlsOrExecutionClaim() {
        val rules = rules()
        assertEquals(6, rules.size)
        assertTrue(rules.all { it.kind == OwnerRuleCatalog.Kind.TECHNICAL && it.defaultValue == null })
        assertTrue(value(rules, "coverage").contains("keine Aussage über ausgeführte Classic-Läufe"))
        assertTrue(value(rules, "dispatchEnabled").startsWith("Deaktiviert"))
        assertTrue(value(rules, "writerBound").startsWith("Nicht vorhanden"))
        assertTrue(value(rules, "reportLimit").contains("30000 ms"))
    }

    @Test fun unavailableIsUnknownInsteadOfDisabledAndRetainsOnlyAuthenticLimits() {
        val unknown = rules(accepted("unavailable_not_observed"))
        assertEquals("Nicht nachgewiesen", value(unknown, "dispatchEnabled"))
        assertEquals("Nicht nachgewiesen", value(unknown, "writerBound"))
        assertTrue(value(unknown, "reportLimit").contains("30000 ms"))
        val missing = rules(OwnerCloudflareConfig.State(null, null, "not-observed"))
        assertEquals("Keine gültige Servergrenze empfangen", value(missing, "reportLimit"))
        assertEquals("Originalzeit unbekannt", value(missing, "observedAt"))
    }

    @Test fun enabledWithoutBindingNeverBecomesAnExecutionConfirmation() {
        val rules = rules(accepted("observed_enabled_without_binding"))
        assertTrue(value(rules, "dispatchEnabled").startsWith("Aktiviert"))
        assertTrue(value(rules, "writerBound").startsWith("Nicht vorhanden"))
        val text = OwnerRuleCatalog.report(rules)
        assertTrue(text.contains("beobachtete Dispatcher-Konfiguration"))
        assertFalse(text.contains("healthy"))
        assertFalse(text.contains(process))
        assertFalse(text.contains(report))
    }

    @Test fun expiredFactsDisappearButOriginalSourceTimeDoesNotBecomeReceiptTime() {
        val original = accepted()
        val expired = OwnerCloudflareConfig.advance(original, clock.copy(wallMs = 1796817630001L, elapsedMs = 21001L))
        val rules = rules(expired)
        assertEquals("Nicht nachgewiesen", value(rules, "dispatchEnabled"))
        assertEquals("Nicht nachgewiesen", value(rules, "writerBound"))
        assertTrue(value(rules, "status").contains("älter"))
        assertTrue(value(rules, "observedAt").contains("2026-12-09T12:00:00.000Z"))
        assertFalse(value(rules, "observedAt").contains("12:00:10"))
        assertTrue(OwnerRuleCatalog.report(rules).contains("keine Classic-Laufzeit"))
    }
}
