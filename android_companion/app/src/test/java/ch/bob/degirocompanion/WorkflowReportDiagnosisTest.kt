package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class WorkflowReportDiagnosisTest {
    @Test fun distinguishesMissingMeasurementFromZeroAndAcceptedClicks() {
        val reason = "Zeitlimit: Ergebnis nicht bestätigt"
        assertTrue(WorkflowCenterPolicy.reportDiagnosis(reason,null,null,0,1).contains("keine vollständige Klickmessung"))
        assertTrue(WorkflowCenterPolicy.reportDiagnosis(reason,0,0,0,1).contains("Keine Klickaktion"))
        assertTrue(WorkflowCenterPolicy.reportDiagnosis(reason,2,0,0,1).contains("keine von Android angenommen"))
        assertTrue(WorkflowCenterPolicy.reportDiagnosis(reason,2,1,0,1).contains("Zielnachweis fehlt"))
        assertTrue(WorkflowCenterPolicy.reportDiagnosis("",1,1,1,1).contains("am Bildschirm bestätigt"))
    }
}
