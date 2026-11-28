package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class WorkflowReportNoticeTest {
    @Test fun reportIdentityRejectsMalformedAndTruncatedValues() {
        val valid = "0123456789abcdef0123456789abcdef"
        assertTrue(WorkflowReportNotice.validId(valid))
        for (invalid in listOf("", valid.dropLast(1), valid + "0", valid.uppercase(), valid + "\n", "g" + valid.drop(1))) {
            assertFalse("Malformed report ID accepted", WorkflowReportNotice.validId(invalid))
            assertFalse(WorkflowReportNotice.matches(invalid, invalid))
        }
        assertFalse(WorkflowReportNotice.matches(valid, null))
        assertFalse(WorkflowReportNotice.matches(null, valid))
    }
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
