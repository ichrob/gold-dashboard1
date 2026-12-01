package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class WorkflowCenterPolicyTest {
    @Test fun localDialogRequiresActualExactFixtureInput() {
        assertTrue(WorkflowCenterPolicy.localTestInputMatches("Gold"))
        for (invalid in listOf("", "Silber", "gold", "Gold ", "GoldGold")) {
            assertFalse(WorkflowCenterPolicy.localTestInputMatches(invalid))
        }
    }

    @Test fun localConfirmationRequiresUniqueTargetAndNewResult() {
        val step = WorkflowCenterPolicy.localConfirmationStep()
        assertEquals(WorkflowAction.CLICK, step.action)
        assertEquals("Bestätigen", step.target)
        assertEquals("Übungsdialog bestätigt", step.expected)
        val node = WorkflowNode(step.target, "local_test", false, true)
        val frame = WorkflowFrame("ch.bob.degirocompanion", 1, listOf(node))
        assertEquals(0, LocalWorkflow.target(step, frame))
        assertNull(LocalWorkflow.target(step, frame.copy(nodes = listOf(node, node))))
        assertFalse(WorkflowCenterPolicy.automaticStage(WorkflowAppRoute.DEGIRO, listOf(step)))
        assertFalse(WorkflowCenterPolicy.automaticStage("com.example.app", listOf(step)))
        assertFalse(LocalWorkflow.allowedApp(frame.app))
    }

    @Test fun variableChangesOnlyOneWriteAndDoesNotAlterOriginal() {
        val original = LocalWorkflow.parse("Warte auf \"Suche\"\nSchreibe \"Gold\" in \"Suchfeld\"")!!
        val changed = WorkflowCenterPolicy.replaceValue(original,1,"Silber",12)!!
        assertEquals(original.first(),changed.first())
        assertEquals("Gold",original[1].value)
        assertEquals("Silber",changed[1].value)
        assertNull(WorkflowCenterPolicy.replaceValue(original,0,"Silber",12))
        assertNull(WorkflowCenterPolicy.replaceValue(original,1,"\" in \"Anderes Feld",12))
        assertNull(WorkflowCenterPolicy.replaceValue(original,1,"Passwort",12))
        assertNull(WorkflowCenterPolicy.replaceValue(original,1,"Silber",1))
    }
    @Test fun changedStageAndUnrelatedResultCannotAdvance() {
        val a = WorkflowCenterPolicy.fingerprint("com.example.one","Warte auf \"Suche\"")
        assertEquals(64,a.length)
        assertEquals(a,WorkflowCenterPolicy.fingerprint("com.example.one","Warte auf \"Suche\""))
        assertNotEquals(a,WorkflowCenterPolicy.fingerprint("com.example.two","Warte auf \"Suche\""))
        assertNotEquals(a,WorkflowCenterPolicy.fingerprint("com.example.one","Warte auf \"Filter\""))
        val edited = WorkflowCenterPolicy.fingerprint("com.example.one","Warte auf \"Filter\"")
        assertFalse(WorkflowCenterPolicy.complete("run-1","run-1",a,edited,true,2,2))
        assertTrue(WorkflowCenterPolicy.complete("run-1","run-1",a,a,true,2,2))
        assertFalse(WorkflowCenterPolicy.complete("run-1","run-2",a,a,true,2,2))
        assertFalse(WorkflowCenterPolicy.complete("run-1","run-1",a,a,false,2,2))
        assertFalse(WorkflowCenterPolicy.complete("run-1","run-1",a,a,true,1,2))
        assertFalse(WorkflowCenterPolicy.complete("run-1","run-1",a,a,true,0,0))
    }
    @Test fun failedRouteInvalidationIsExactAndNeverGrantsVerification() {
        val app = "com.example.reader"
        val goal = "Suche öffnen"
        val commands = "Warte auf \"Suche\""
        val failed = LocalWorkflow.parse(commands)!!
        val alternative = "Warte auf \"Filter\""
        fun matches(saved: String = commands, savedApp: String = app, savedGoal: String = goal,
                    version: Int = 1, verifiedAt: Long = 25L,
                    failedSteps: List<WorkflowStep> = failed, failedGoal: String = goal) =
            WorkflowCenterPolicy.failedRouteMatches(version, verifiedAt, savedApp, savedGoal,
                saved, app, failedGoal, failedSteps)
        assertTrue(matches())
        assertFalse(matches(saved = alternative))
        assertFalse(matches(savedApp = "com.example.other"))
        assertFalse(matches(savedGoal = "Depot anzeigen"))
        assertFalse(matches(version = 2))
        assertFalse(matches(verifiedAt = 0))
        assertFalse(matches(saved = "invalid"))
        assertFalse(matches(failedSteps = emptyList()))
        assertFalse(matches(failedGoal = ""))
    }

    @Test fun automaticOnlyForObservationOutsideBroker() {
        val wait = WorkflowStep(WorkflowAction.WAIT,"Suche")
        val write = WorkflowStep(WorkflowAction.WRITE,"Suchfeld","Gold")
        val click = WorkflowStep(WorkflowAction.CLICK,"Suche",expected="Suchfeld")
        assertTrue(WorkflowCenterPolicy.automaticStage("com.example.reader",listOf(wait)))
        assertFalse(WorkflowCenterPolicy.automaticStage(WorkflowAppRoute.DEGIRO,listOf(wait)))
        assertFalse(WorkflowCenterPolicy.automaticStage("com.example.reader",listOf(wait,write)))
        assertFalse(WorkflowCenterPolicy.automaticStage("com.example.reader",listOf(click)))
        assertFalse(WorkflowCenterPolicy.automaticStage("com.example.reader",emptyList()))
        assertFalse(WorkflowCenterPolicy.automaticStage("com.example.reader",listOf(WorkflowStep(WorkflowAction.WAIT,"Passwort"))))
        assertEquals(25L,WorkflowCenterPolicy.invalidateVerification(25L,true))
        assertEquals(0L,WorkflowCenterPolicy.invalidateVerification(25L,false))
    }
}
