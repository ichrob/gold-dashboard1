package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test
import java.time.Instant

class WorkflowIntegrationReviewTest {
    private val app = WorkflowAppRoute.DEGIRO
    private val now = Instant.parse("2026-11-26T12:00:00Z")
    private val isin = "DE0007164600"
    private fun report(acknowledged: Boolean = true, ageSeconds: Long = 0): WorkflowProductEvidence.Report {
        val source = WorkflowProductEvidence.Source("a".repeat(32), 1, now.minusSeconds(ageSeconds), 1,
            listOf(isin), listOf(WorkflowProductEvidence.Row(isin, "COMPLETE", WorkflowProductEvidence.required)),
            false, false, false, acknowledged)
        return WorkflowProductEvidence.audit(source, now)!!
    }
    @Test fun onlyExistingTypedReviewRoutesAreExposed() {
        assertEquals(WorkflowReviewGoals.Goal.PRODUCT_QUALITY, WorkflowIntegrationReview.goal("server.product-evaluation"))
        assertEquals(WorkflowReviewGoals.Goal.COMBINED_REVIEW, WorkflowIntegrationReview.goal("server.market-analysis"))
        for (id in listOf("server.archive", "server.schedule", "server.push", "server.research", "phone.morning-reader", "unknown")) {
            assertNull(WorkflowIntegrationReview.goal(id))
            assertEquals(WorkflowIntegrationReview.State.UNSUPPORTED,
                WorkflowIntegrationReview.assess(id, app, null, false).state)
        }
    }
    @Test fun sourceAndIndependentProductEvidenceMustBothBeChecked() {
        val id = "server.market-analysis"
        assertEquals(WorkflowIntegrationReview.State.SOURCE_MISSING, WorkflowIntegrationReview.assess(id, null, report(), false).state)
        assertEquals(WorkflowIntegrationReview.State.INCOMPATIBLE, WorkflowIntegrationReview.assess(id, "com.example.reader", report(), false).state)
        assertEquals(WorkflowIntegrationReview.State.EVIDENCE_OPEN, WorkflowIntegrationReview.assess(id, app, null, false).state)
        assertEquals(WorkflowIntegrationReview.State.EVIDENCE_OPEN, WorkflowIntegrationReview.assess(id, app, report(false), false).state)
        assertEquals(WorkflowIntegrationReview.State.EVIDENCE_OPEN, WorkflowIntegrationReview.assess(id, app, report(ageSeconds = 15 * 3600L), false).state)
        assertEquals(WorkflowIntegrationReview.State.EVIDENCE_OPEN, WorkflowIntegrationReview.assess(id, app, report(), true).state)
        assertEquals(WorkflowIntegrationReview.State.EVIDENCE_READY, WorkflowIntegrationReview.assess(id, app, report(), false).state)
    }
}
