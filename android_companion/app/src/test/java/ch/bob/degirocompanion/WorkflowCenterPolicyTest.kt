package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class WorkflowCenterPolicyTest {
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
        assertTrue(WorkflowCenterPolicy.complete("run-1","run-1",true,2,2))
        assertFalse(WorkflowCenterPolicy.complete("run-1","run-2",true,2,2))
        assertFalse(WorkflowCenterPolicy.complete("run-1","run-1",false,2,2))
        assertFalse(WorkflowCenterPolicy.complete("run-1","run-1",true,1,2))
        assertFalse(WorkflowCenterPolicy.complete("run-1","run-1",true,0,0))
    }
}
