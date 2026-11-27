package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class WorkflowReportNoticeTest {
    @Test fun exactReportIdentityNeverFallsBackToAnotherReport() {
        val first = WorkflowReportNotice.newId()
        val second = WorkflowReportNotice.newId()
        assertTrue(WorkflowReportNotice.validId(first))
        assertTrue(WorkflowReportNotice.matches(first, first))
        assertFalse(WorkflowReportNotice.matches(first, second))
        assertFalse(WorkflowReportNotice.matches("not-a-report", "not-a-report"))
        assertFalse(WorkflowReportNotice.matches(null, null))
    }
}
