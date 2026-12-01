package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

/** An explicitly requested, non-financial navigation dialog in an isolated test app. */
class WorkflowConfirmationNavigationTest {
    private val app = "com.example.navigationfixture"
    private val confirmation = WorkflowNode("Bestätigen", "fixture:id/confirm", false, true)
    private val destination = WorkflowNode("Übersicht", "fixture:id/overview", false, false)
    private fun frame(vararg nodes: WorkflowNode) = WorkflowFrame(app, 1, nodes.toList())
    private fun plan() = requireNotNull(LocalWorkflow.parse("Tippe auf \"Bestätigen\" -> \"Übersicht\""))

    @Test fun explicitConfirmationClicksOnceAndWaitsForNewDestination() {
        val run = WorkflowRun(app, plan(), 0L)
        val before = frame(confirmation)
        var clicks = 0
        val action: (WorkflowStep, Int) -> Boolean = { step, index ->
            assertEquals("Bestätigen", step.target)
            assertEquals(0, index)
            clicks++
            true
        }
        run.tick(before, 1L, true, action)
        run.tick(before, 2L, true, action)
        run.tick(frame(confirmation.copy(label = "Bestätigen"), WorkflowNode("Hinweis", "", false, false)), 3L, true, action)
        assertEquals(1, clicks)
        assertFalse(run.finished)
        run.tick(frame(destination), 4L, true, action)
        assertTrue(run.finished)
        assertEquals(1, run.index)
        assertEquals(1, clicks)
    }

    @Test fun missingOrNonClickableConfirmationIsNotDispatched() {
        val run = WorkflowRun(app, plan(), 0L)
        val action: (WorkflowStep, Int) -> Boolean = { _, _ -> fail("Unexpected click"); false }
        run.tick(frame(confirmation.copy(label = "Nicht bestätigen")), 1L, true, action)
        run.tick(frame(confirmation.copy(clickable = false)), 2L, true, action)
        assertFalse(run.finished)
        assertEquals(0, run.index)
    }

    @Test fun duplicateOrAlreadyVisibleResultStopsWithoutClick() {
        val action: (WorkflowStep, Int) -> Boolean = { _, _ -> fail("Unexpected click"); false }
        val ambiguous = WorkflowRun(app, plan(), 0L)
        ambiguous.tick(frame(confirmation, confirmation.copy(id = "other")), 1L, true, action)
        assertTrue(ambiguous.finished)
        assertEquals(0, ambiguous.index)
        val stale = WorkflowRun(app, plan(), 0L)
        stale.tick(frame(confirmation, destination), 1L, true, action)
        assertTrue(stale.finished)
        assertEquals(0, stale.index)
    }

    @Test fun protectedOrLockedScreenAndRejectedClickNeverRepeat() {
        val action: (WorkflowStep, Int) -> Boolean = { _, _ -> fail("Unexpected click"); false }
        val protected = WorkflowRun(app, plan(), 0L)
        protected.tick(frame(confirmation, WorkflowNode("", "", true, false, password = true)), 1L, true, action)
        assertTrue(protected.finished)
        val locked = WorkflowRun(app, plan(), 0L)
        locked.tick(frame(confirmation), 1L, false, action)
        assertTrue(locked.finished)
        val rejected = WorkflowRun(app, plan(), 0L)
        var clicks = 0
        val rejection: (WorkflowStep, Int) -> Boolean = { _, _ -> clicks++; false }
        rejected.tick(frame(confirmation), 1L, true, rejection)
        rejected.tick(frame(confirmation), 2L, true, rejection)
        assertTrue(rejected.finished)
        assertEquals(1, clicks)
        assertEquals(0, rejected.index)
    }
}
