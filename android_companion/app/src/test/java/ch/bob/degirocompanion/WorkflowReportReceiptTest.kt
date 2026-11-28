package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class WorkflowReportReceiptTest {
    private val id = "0123456789abcdef0123456789abcdef"
    private val missing = WorkflowReportReceipt.Measurement(null,null,null,0,0)
    private val report = WorkflowReportReceipt.Envelope(id,11300,1795791369000L,
        WorkflowReportReceipt.Outcome.STOPPED, WorkflowReportReceipt.Failure.OTHER, missing)

    @Test fun missingMeasurementIsNotZeroAndOnlyTechnicalFieldsLeaveDevice() {
        val fields = report.fields()
        assertEquals(setOf("schemaVersion","reportId","appVersionCode","finishedAtMs",
            "outcome","failureCode","clickAttempts","clicksAccepted","clicksRejected",
            "confirmed","total"), fields.keys)
        assertNull(fields["clickAttempts"])
        assertEquals(0,fields["confirmed"])
        assertEquals(0,report.copy(measurement=missing.copy(attempts=0)).fields()["clickAttempts"])
    }
    @Test fun receiptRequiresExactPersistedIdentity() {
        assertTrue(WorkflowReportReceipt.matchesReceipt(report,id,true))
        assertFalse(WorkflowReportReceipt.matchesReceipt(report,id,false))
        assertFalse(WorkflowReportReceipt.matchesReceipt(report,null,true))
        assertFalse(WorkflowReportReceipt.matchesReceipt(report,"1123456789abcdef0123456789abcdef",true))
        assertFalse(WorkflowReportReceipt.matchesReceipt(report.copy(reportId="invalid"),"invalid",true))
    }
    @Test fun invalidMeasurementsAndContradictoryOutcomeAreRejected() {
        assertFalse(missing.copy(attempts=-1).valid())
        assertFalse(missing.copy(attempts=2,accepted=2,rejected=1).valid())
        assertFalse(missing.copy(confirmed=1,total=0).valid())
        assertFalse(report.copy(outcome=WorkflowReportReceipt.Outcome.VERIFIED).valid())
        assertFalse(report.copy(failure=WorkflowReportReceipt.Failure.NONE).valid())
        assertFalse(report.copy(version=0).valid())
        assertFalse(report.copy(version=2100000001).valid())
        assertFalse(report.copy(finishedAtMs=1L).valid())
        val verified = report.copy(outcome=WorkflowReportReceipt.Outcome.VERIFIED,
            failure=WorkflowReportReceipt.Failure.NONE)
        assertFalse(verified.valid())
        assertFalse(verified.copy(measurement=missing.copy(total=2,confirmed=1)).valid())
        assertTrue(verified.copy(measurement=missing.copy(total=2,confirmed=2)).valid())
    }
    @Test fun unknownErrorTextIsNeverExported() {
        assertEquals(WorkflowReportReceipt.Failure.OTHER,WorkflowReportReceipt.failure("private arbitrary text"))
        assertEquals(WorkflowReportReceipt.Failure.TIMEOUT,WorkflowReportReceipt.failure("TIMEOUT"))
    }
}
