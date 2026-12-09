package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class DiagnosticCapabilityPolicyTest {
    private val id = "a".repeat(32)
    private val otherId = "b".repeat(32)
    private val local = mapOf<String, Any>(
        "runId" to "c".repeat(32), "endedAt" to "2026-12-09T12:00:00Z",
        "result" to "LOCAL_PIN_INTERRUPTED", "completed" to false,
        "marketStatus" to "NOT_OBSERVED", "interruptionReason" to "USER_TOUCH"
    )

    private fun ack(current: Boolean = false, samePairing: Boolean = true,
                    currentId: String? = id, received: Any? = id, ok: Any? = true,
                    saved: Any? = true, advertised: Any? = true) =
        DiagnosticCapabilityPolicy.afterAcknowledgement(current, samePairing, id,
            currentId, received, ok, saved, advertised)

    @Test fun oldServerReceivesOriginalShapeAndLocalReasonSurvives() {
        val first = DiagnosticCapabilityPolicy.prepare(local, false)
        assertEquals(local - "interruptionReason", first.fields)
        assertEquals("USER_TOUCH", local["interruptionReason"])
        assertFalse(first.confirmedForNextAttempt)
        for (capability in listOf(null, false, "true", 1, emptyMap<String, Boolean>())) {
            val confirmed = ack(advertised=capability)
            assertFalse(confirmed)
            assertEquals(first.fields, DiagnosticCapabilityPolicy.prepare(local, confirmed).fields)
        }
    }

    @Test fun exactNewServerReceiptPermitsOnlyTheNextNormalAttempt() {
        val confirmed = ack()
        assertTrue(confirmed)
        val next = DiagnosticCapabilityPolicy.prepare(local, confirmed)
        assertEquals(local, next.fields)
        assertFalse(next.confirmedForNextAttempt)
        assertTrue(ack(current=next.confirmedForNextAttempt))
    }

    @Test fun wrongOutOfOrderAndOldPairingReceiptsCannotGrantOrOverwritePermission() {
        for (current in listOf(false, true)) {
            assertEquals(current, ack(current=current, received=otherId))
            assertEquals(current, ack(current=current, currentId=otherId))
            assertEquals(current, ack(current=current, currentId=null))
            assertEquals(current, ack(current=current, samePairing=false))
            for (invalid in listOf(null, false, "true", 1)) {
                assertEquals(current, ack(current=current, ok=invalid))
                assertEquals(current, ack(current=current, saved=invalid))
            }
        }
        assertFalse(DiagnosticCapabilityPolicy.afterAcknowledgement(false, true,
            "invalid", "invalid", "invalid", true, true, true))
    }

    @Test fun offlineOrRolledBackServerLeavesNextExistingRetryCompatible() {
        val attempted = DiagnosticCapabilityPolicy.prepare(local, ack())
        assertEquals(local, attempted.fields)
        // No successful receipt: retain the same local outbox/probe, consume
        // the permission, and let the existing job decide when to retry.
        val retry = DiagnosticCapabilityPolicy.prepare(local, attempted.confirmedForNextAttempt)
        assertEquals(local - "interruptionReason", retry.fields)
        assertEquals("USER_TOUCH", local["interruptionReason"])
        assertFalse(ack(current=retry.confirmedForNextAttempt, advertised=null))
        assertTrue(ack(current=retry.confirmedForNextAttempt, advertised=true))
    }

    @Test fun negotiationDoesNotFilterOtherFieldsOrInventAProbe() {
        val withUnknown = local + ("unexpectedField" to "must still be rejected by server")
        assertEquals(withUnknown - "interruptionReason",
            DiagnosticCapabilityPolicy.prepare(withUnknown, false).fields)
        assertNull(DiagnosticCapabilityPolicy.prepare<Any>(null, true).fields)
        assertFalse(DiagnosticCapabilityPolicy.prepare<Any>(null, true).confirmedForNextAttempt)
        assertFalse(ack(current=true, advertised=null))
    }
}
