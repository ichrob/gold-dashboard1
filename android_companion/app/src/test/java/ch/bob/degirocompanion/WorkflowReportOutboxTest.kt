package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class WorkflowReportOutboxTest {
    private fun report(n: Int) = WorkflowReportReceipt.Envelope(
        n.toString(16).padStart(32,'0'), 11300, 1795791369000L,
        WorkflowReportReceipt.Outcome.STOPPED, WorkflowReportReceipt.Failure.OTHER,
        WorkflowReportReceipt.Measurement(null,null,null,0,0))
    private val empty = WorkflowReportOutbox.State()

    @Test fun duplicatesAndFullQueueDoNotOverwritePendingReports() {
        val a = WorkflowReportOutbox.enqueue(empty,report(1))
        assertEquals(WorkflowReportOutbox.Admission.ADDED,a.result)
        assertEquals(WorkflowReportOutbox.Admission.ALREADY_PENDING,
            WorkflowReportOutbox.enqueue(a.state,report(1)).result)
        assertEquals(WorkflowReportOutbox.Admission.CONFLICT,
            WorkflowReportOutbox.enqueue(a.state,report(1).copy(version=11301)).result)
        var state = empty
        repeat(WorkflowReportOutbox.CAPACITY) { state = WorkflowReportOutbox.enqueue(state,report(it)).state }
        val full = WorkflowReportOutbox.enqueue(state,report(100))
        assertEquals(WorkflowReportOutbox.Admission.FULL,full.result)
        assertEquals(state,full.state)
    }
    @Test fun retryWaitsAndRetainsReportAtLimit() {
        var state = WorkflowReportOutbox.enqueue(empty,report(1)).state
        var now = 1000L
        repeat(WorkflowReportOutbox.MAX_ATTEMPTS) {
            val attempt = WorkflowReportOutbox.begin(state,now)!!
            state = attempt.state
            assertEquals(report(1),attempt.report)
            assertNull(WorkflowReportOutbox.begin(state,now))
            now = state.pending.single().nextAtMs
        }
        assertNull(WorkflowReportOutbox.begin(state,now))
        assertEquals(WorkflowReportOutbox.Status.RETRY_LIMIT,
            WorkflowReportOutbox.status(state,report(1).reportId))
        assertEquals(1,state.pending.size)
    }
    @Test fun wrongOrUnpersistedReceiptNeverRemovesReport() {
        val a = WorkflowReportOutbox.enqueue(empty,report(1)).state
        val state = WorkflowReportOutbox.enqueue(a,report(2)).state
        val first = report(1).reportId
        val second = report(2).reportId
        assertEquals(state,WorkflowReportOutbox.acknowledge(state,first,first,true))
        val sent = WorkflowReportOutbox.begin(state,1000L)!!.state
        assertEquals(sent,WorkflowReportOutbox.acknowledge(sent,first,second,true))
        assertEquals(sent,WorkflowReportOutbox.acknowledge(sent,first,first,false))
        val received = WorkflowReportOutbox.acknowledge(sent,first,first,true)
        assertEquals(listOf(report(2)),received.pending.map { it.report })
        assertEquals(WorkflowReportOutbox.Status.RECEIVED,WorkflowReportOutbox.status(received,first))
        assertEquals(WorkflowReportOutbox.Admission.ALREADY_RECEIVED,
            WorkflowReportOutbox.enqueue(received,report(1)).result)
    }
}
