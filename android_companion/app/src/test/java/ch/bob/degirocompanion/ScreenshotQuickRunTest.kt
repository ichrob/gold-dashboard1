package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class ScreenshotQuickRunTest {
    private val app = WorkflowAppRoute.DEGIRO
    @Test fun onlyRecognizedReadOrTabCanStartWithoutExtraDialog() {
        val tab = WorkflowStep(WorkflowAction.CLICK,"Favoriten",selectsTab=true)
        assertTrue(ScreenshotQuickRun.direct(app,listOf(tab)))
        assertTrue(ScreenshotQuickRun.direct(app,listOf(WorkflowStep(WorkflowAction.WAIT,"Produktdetails"))))
        assertFalse(ScreenshotQuickRun.direct(app,listOf(WorkflowStep(WorkflowAction.CLICK,"Bestätigen"))))
        assertFalse(ScreenshotQuickRun.direct(app,listOf(WorkflowStep(WorkflowAction.WRITE,"Suchfeld","Gold"))))
        assertFalse(ScreenshotQuickRun.direct(app,listOf(tab,tab)))
        assertFalse(ScreenshotQuickRun.direct("other.app",listOf(tab)))
    }
    @Test fun neverPresentOldOrUnrelatedResultAsCurrent() {
        assertTrue(ScreenshotQuickRun.matchingResult(app,"Favoriten",100,app,"Favoriten",101))
        assertFalse(ScreenshotQuickRun.matchingResult(app,"Favoriten",100,app,"Favoriten",99))
        assertFalse(ScreenshotQuickRun.matchingResult(app,"Favoriten",100,app,"Andere Aufgabe",101))
        assertFalse(ScreenshotQuickRun.matchingResult(app,"Favoriten",100,"other.app","Favoriten",101))
    }
}
