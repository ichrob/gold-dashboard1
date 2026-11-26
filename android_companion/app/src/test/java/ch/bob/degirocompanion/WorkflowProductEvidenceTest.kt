package ch.bob.degirocompanion

import java.time.Instant
import org.junit.Assert.*
import org.junit.Test

class WorkflowProductEvidenceTest {
    private val now = Instant.parse("2026-11-26T09:00:00Z")
    private val ids = listOf("DE000BASF111", "US0378331005")
    private val fields = WorkflowProductEvidence.required
    private val source = WorkflowProductEvidence.Source("a".repeat(32), 3, now.minusSeconds(60),
        2, ids, ids.map { WorkflowProductEvidence.Row(it, "COMPLETE", fields) },
        researchOnly = false, selective = false, running = false, acknowledged = true)

    @Test fun completeAcknowledgedCurrentBatchCanProceedToReviewOnly() {
        val result = WorkflowProductEvidence.audit(source, now)!!
        assertEquals(2, result.completeCount)
        assertTrue(result.readyForFurtherReview)
        assertTrue(WorkflowProductEvidence.text(result).contains("Keine Kursaktualität"))
        for (blocked in listOf(source.copy(acknowledged = false), source.copy(running = true),
            source.copy(researchOnly = true), source.copy(selective = true),
            source.copy(expected = 10), source.copy(listAt = now.minusSeconds(14*3600L + 1)),
            source.copy(listAt = now.plusSeconds(1)))) {
            assertFalse(WorkflowProductEvidence.audit(blocked, now)!!.readyForFurtherReview)
        }
    }

    @Test fun missingRowsAndIncompleteFieldsRemainVisible() {
        val partial = WorkflowProductEvidence.Row(ids[0], "PARTIAL", fields - "Brief")
        val result = WorkflowProductEvidence.audit(source.copy(rows = listOf(partial)), now)!!
        assertEquals(0, result.completeCount)
        assertEquals(setOf("Brief"), result.gaps[0].missing)
        assertEquals(fields, result.gaps[1].missing)
        assertFalse(result.readyForFurtherReview)
        val falseComplete = partial.copy(code = "COMPLETE")
        assertEquals(0, WorkflowProductEvidence.audit(source.copy(rows = listOf(falseComplete)), now)!!.completeCount)
    }

    @Test fun invalidIdentityAndUnboundRowsNeverProduceEvidence() {
        assertNull(WorkflowProductEvidence.audit(source.copy(batch = "invalid"), now))
        assertNull(WorkflowProductEvidence.audit(source.copy(ids = listOf(ids[0], ids[0])), now))
        assertNull(WorkflowProductEvidence.audit(source.copy(rows = listOf(source.rows.first(), source.rows.first())), now))
        assertNull(WorkflowProductEvidence.audit(source.copy(rows = listOf(source.rows.first().copy(isin = "DE0007164600"))), now))
        assertNull(WorkflowProductEvidence.audit(source.copy(revision = 0), now))
    }
}
