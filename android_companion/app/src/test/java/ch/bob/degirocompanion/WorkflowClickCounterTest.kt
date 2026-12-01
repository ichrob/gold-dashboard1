package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class WorkflowClickCounterTest {
    @Test fun ordinaryClickAttemptsAndAndroidAcceptanceAreSeparateFromConfirmedSteps() {
        val step = WorkflowStep(WorkflowAction.CLICK, "Close dialog", expected = "Produktdetails")
        val run = WorkflowRun(WorkflowAppRoute.DEGIRO, listOf(step), 0L)
        assertEquals(0, run.clickAttempts)
        assertTrue(run.dispatchClick(step) { true })
        assertFalse(run.dispatchClick(step) { false })
        assertEquals(2, run.clickAttempts)
        assertEquals(1, run.clicksAccepted)
        assertEquals(1, run.clicksRejected)
        assertEquals(0, run.index)
        assertEquals(0, run.favoritesClickAttempts)
    }
    @Test fun favoritesKeepTheirOwnCounterWithoutDoubleCounting() {
        val step = WorkflowStep(WorkflowAction.CLICK, "Favoriten", selectsTab = true)
        val run = WorkflowRun(WorkflowAppRoute.DEGIRO, listOf(step), 0L)
        assertTrue(run.dispatchClick(step) { true })
        assertEquals(1, run.clickAttempts)
        assertEquals(1, run.favoritesClickAttempts)
        assertEquals(1, run.clicksAccepted)
    }
    @Test fun merelyObservingAResultDoesNotIncrementClicks() {
        val step = WorkflowStep(WorkflowAction.WAIT, "Produktdetails")
        val run = WorkflowRun(WorkflowAppRoute.DEGIRO, listOf(step), 0L)
        run.tick(WorkflowFrame(WorkflowAppRoute.DEGIRO, 1, listOf(
            WorkflowNode("Produktdetails", "", false, false))), 1L, true) { _, _ -> fail("No click expected"); false }
        assertTrue(run.finished)
        assertEquals(1, run.index)
        assertEquals(0, run.clickAttempts)
    }
}
