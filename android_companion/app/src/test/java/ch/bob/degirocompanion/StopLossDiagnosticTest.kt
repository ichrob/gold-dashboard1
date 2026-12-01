package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class StopLossDiagnosticTest {
    private fun frame(vararg nodes: WorkflowNode) = WorkflowFrame(WorkflowAppRoute.DEGIRO, 1, nodes.toList())
    @Test fun distinguishesVisiblePortfolioFromActualSelectedTab() {
        val f = frame(WorkflowNode("Portfolio", "", false, true),
            WorkflowNode("Privater Beispieltext", "", false, false))
        val report = StopLossDiagnostic.describe(f)
        assertTrue(report.contains("Portfolio=1; bedienbar=1; ausgewählt=0"))
        assertFalse(report.contains("Privater Beispieltext"))
    }
    @Test fun separatesPasswordAndOrderEvidence() {
        assertEquals("PASSWORD_FIELD", StopLossDiagnostic.blockCode(frame(WorkflowNode("", "", true, false, password = true))))
        assertEquals("ORDER_FORM_LABEL_EVIDENCE", StopLossDiagnostic.blockCode(frame(WorkflowNode("Order bestätigen", "", false, true))))
    }
    @Test fun acceptsOldAndNewSessionDiagnosticLabels() {
        assertEquals("LOGIN_LABEL_EVIDENCE", StopLossDiagnostic.sessionBlockCode("Anmeldung oder Verifizierung erforderlich"))
        assertEquals("LOGIN_LABEL_EVIDENCE", StopLossDiagnostic.sessionBlockCode("ANMELDEHINWEIS · Beschriftungsmerkmal erkannt"))
        assertEquals("ORDER_FORM_LABEL_EVIDENCE", StopLossDiagnostic.sessionBlockCode("Order- oder Zahlungsformular"))
        assertEquals("UNCLASSIFIED_SESSION_BLOCK", StopLossDiagnostic.sessionBlockCode("unbekannter Zustand"))
        assertEquals("NONE", StopLossDiagnostic.sessionBlockCode(null))
    }
    @Test fun preservesTimeoutAndOwnerReturnAsDistinctEndReasons() {
        assertEquals("TIMEOUT", StopLossDiagnostic.endCode("Sitzung beendet", "PORTFOLIO_COUNT_MISSING"))
        assertEquals("OWNER_RETURNED", StopLossDiagnostic.endCode("Zu Bob zurückgekehrt", "PORTFOLIO_TARGET_MISSING"))
        assertEquals("SERVICE_INTERRUPTED", StopLossDiagnostic.endCode("Dienst unterbrochen", "NO_WINDOW"))
        assertEquals("PRODUCT_CONFIRMED", StopLossDiagnostic.endCode("Erfolgreich", "SUCCESS"))
    }
}
