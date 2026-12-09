package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class OwnerRuleCatalogTest {
    @Test fun inventoryHasUniqueIdsAndRealDefaults() {
        val rules = OwnerRuleCatalog.rules(OwnerRuleCatalog.defaults())
        assertEquals(rules.size, rules.map { it.id }.distinct().size)
        assertEquals(4, rules.count { it.kind == OwnerRuleCatalog.Kind.LIMIT })
        assertEquals(2, rules.count { it.kind == OwnerRuleCatalog.Kind.SWITCH })
        assertEquals("12", rules.first { it.id == "workflow.steps" }.defaultValue)
    }

    @Test fun researchStatusIsReadOnlyAndUnknownRemainsVisible() {
        val rule = OwnerRuleCatalog.researchRule("Forschung · Planertest · Eingeplant")
        assertEquals(OwnerRuleCatalog.Kind.TECHNICAL, rule.kind)
        assertTrue(OwnerRuleCatalog.report(listOf(rule)).contains(rule.current))
        assertNull(OwnerRuleCatalog.withSwitch(OwnerRuleCatalog.defaults(), rule.id, true))
        assertEquals("Status nicht verfügbar", OwnerRuleCatalog.researchRule(null).current)
    }

    @Test fun groupChangePreservesPrivacyAndLimits() {
        val snapshot = OwnerRuleCatalog.Snapshot(WorkflowOwnerLimits(maxSteps = 24),
            WorkflowSecurityPreferences(readOnlyWorkflows = true, offlineAiOnly = true))
        val next = OwnerRuleCatalog.withoutUiRestrictions(snapshot)
        assertFalse(next.security.readOnlyWorkflows)
        assertTrue(next.security.offlineAiOnly)
        assertEquals(snapshot.limits, next.limits)
    }

    @Test fun expandedPresetPreservesSecurityPreferences() {
        val initial = OwnerRuleCatalog.defaults().copy(security =
            WorkflowSecurityPreferences(readOnlyWorkflows = true, offlineAiOnly = true))
        val next = OwnerRuleCatalog.expandedLimits(initial)
        assertEquals(48, next.limits.maxSteps)
        assertEquals(15, next.limits.sessionMinutes)
        assertEquals(120, next.limits.stepTimeoutSeconds)
        assertEquals(200, next.limits.maxSavedWorkflows)
        assertEquals(initial.security, next.security)
    }

    @Test fun everyEditableLimitPreservesOtherSettingsAndHonorsDeclaredBounds() {
        val start = OwnerRuleCatalog.defaults().copy(security =
            WorkflowSecurityPreferences(readOnlyWorkflows = true, offlineAiOnly = true))
        val limits = OwnerRuleCatalog.rules(start).filter { it.kind == OwnerRuleCatalog.Kind.LIMIT }
        for (rule in limits) {
            val min = rule.min!!
            val max = rule.max!!
            assertNull(OwnerRuleCatalog.withLimit(start, rule.id, min - 1))
            assertNull(OwnerRuleCatalog.withLimit(start, rule.id, max + 1))
            for (value in listOf(min, max)) {
                val changed = OwnerRuleCatalog.withLimit(start, rule.id, value)!!
                assertEquals(start.security, changed.security)
                val after = OwnerRuleCatalog.rules(changed)
                assertEquals(value.toString(), after.first { it.id == rule.id }.current)
                assertEquals(OwnerRuleCatalog.rules(start).filter { it.id != rule.id },
                    after.filter { it.id != rule.id })
            }
        }
    }

    @Test fun invalidLimitsAndProtectionChangesAreRejected() {
        val snapshot = OwnerRuleCatalog.defaults()
        assertNull(OwnerRuleCatalog.withLimit(snapshot, "workflow.steps", 0))
        assertNull(OwnerRuleCatalog.withLimit(snapshot, "workflow.steps", 49))
        assertEquals(48, OwnerRuleCatalog.withLimit(snapshot, "workflow.steps", 48)!!.limits.maxSteps)
        assertNull(OwnerRuleCatalog.withSwitch(snapshot, "protection.3", false))
        assertNull(OwnerRuleCatalog.withSwitch(snapshot, "condition.4", false))
        assertNull(OwnerRuleCatalog.withSwitch(snapshot, "unknown", false))
        assertTrue(OwnerRuleCatalog.withSwitch(snapshot, "workflow.readOnly", true)!!.security.readOnlyWorkflows)
    }
}
