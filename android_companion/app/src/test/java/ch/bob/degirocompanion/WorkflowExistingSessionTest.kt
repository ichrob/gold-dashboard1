package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class WorkflowExistingSessionTest {
    private fun node(label: String, clickable: Boolean = false) = WorkflowNode(label, "", false, clickable)
    private fun frame(vararg nodes: WorkflowNode) = WorkflowFrame(WorkflowAppRoute.DEGIRO, 1, nodes.toList())
    private val product = "DE000FB1KRE4"
    private val dismiss = WorkflowStep(WorkflowAction.CLICK, "Close dialog", expected = product)

    @Test fun productNavigationNeedsNoMarketHome() {
        val page = frame(node("Close dialog", true), node(product), node("Produktdetails"), node("Kaufen", true))
        assertNull(WorkflowExistingSession.block(page))
        assertTrue(WorkflowExistingSession.permits(page, dismiss, 0))
        assertFalse(WorkflowExistingSession.permits(page, WorkflowStep(WorkflowAction.CLICK, "Kaufen"), 3))
    }
    @Test fun ambiguousCloseAndTransactionConfirmationNeverGranted() {
        assertFalse(WorkflowExistingSession.permits(frame(node("Close dialog", true)), dismiss, 0))
        assertFalse(WorkflowExistingSession.permits(frame(node("Bestätigen", true)),
            WorkflowStep(WorkflowAction.CLICK, "Bestätigen"), 0))
        val order = frame(node("Close dialog", true), node(product), node("Produktdetails"), node("Order bestätigen"))
        assertNotNull(WorkflowExistingSession.block(order))
        assertFalse(WorkflowExistingSession.permits(order, dismiss, 0))
    }
    @Test fun loginIsNotBypassedAndReadOnlyNavigationIsRetained() {
        assertNotNull(WorkflowExistingSession.block(frame(node("PassCode"))))
        assertNotNull(WorkflowExistingSession.block(frame(node("PIN eingeben"))))
        val page = frame(node("Favoriten", true))
        assertTrue(WorkflowExistingSession.permits(page, WorkflowStep(WorkflowAction.CLICK, "Favoriten", selectsTab=true), 0))
        assertTrue(WorkflowExistingSession.permits(page, WorkflowStep(WorkflowAction.WAIT, "Favoriten"), 0))
        assertFalse(WorkflowExistingSession.permits(page.copy(app="other.app"), dismiss, 0))
    }

    @Test fun diagnosisReportsEvidenceWithoutClaimingOpenLoginOrExposingLabel() {
        val label = "PassCode private test marker"
        val result = WorkflowExistingSession.block(frame(node(label)))
        assertNotNull(result)
        assertFalse(result!!.contains(label))
        assertFalse(result.contains("bitte selbst in DEGIRO anmelden"))
        assertFalse(WorkflowExistingSession.permits(frame(node(label)),
            WorkflowStep(WorkflowAction.WAIT, "Favoriten"), 0))
    }

    @Test fun orderLabelDoesNotClaimAnObservedOrderFormOrGrantActions() {
        val page = frame(node("Order bestätigen", true))
        val diagnosis = WorkflowExistingSession.block(page)!!
        assertTrue(diagnosis.startsWith("Order- oder Zahlungsformular"))
        assertTrue(diagnosis.contains("tatsächliches Formular nicht bestätigt"))
        assertFalse(WorkflowExistingSession.permits(page, WorkflowStep(WorkflowAction.CLICK, "Order bestätigen"), 0))
        assertEquals("ORDER_FORM_LABEL_EVIDENCE", StopLossDiagnostic.sessionBlockCode(diagnosis))
    }

    @Test fun normalPassivePageHasNoProtectionDiagnosis() {
        val page = frame(node("Portfolio", true), node("Produktdetails"), node(product))
        assertNull(WorkflowExistingSession.block(page))
    }
}
