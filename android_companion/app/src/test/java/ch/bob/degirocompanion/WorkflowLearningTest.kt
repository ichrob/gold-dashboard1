package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class WorkflowLearningTest {
    @Test fun onlyCompleteVerifiedResultsCountAsSuccess() {
        assertEquals(WorkflowLearning.Outcome.VERIFIED, WorkflowLearning.outcome(true,2,2,"NONE"))
        assertEquals(WorkflowLearning.Outcome.FAILED, WorkflowLearning.outcome(true,1,2,"NONE"))
        assertEquals(WorkflowLearning.Outcome.FAILED, WorkflowLearning.outcome(true,0,0,"NONE"))
        assertEquals(WorkflowLearning.Outcome.FAILED, WorkflowLearning.outcome(false,2,2,"TIMEOUT"))
        assertEquals(WorkflowLearning.Outcome.INTERRUPTED, WorkflowLearning.outcome(false,0,1,"APP_CHANGED"))
        assertEquals(WorkflowLearning.Outcome.INTERRUPTED, WorkflowLearning.outcome(false,0,1,"USER_STOP"))
    }
    @Test fun countersAreBoundedAndIndependent() {
        val count = WorkflowLearning.Counts().add(WorkflowLearning.Outcome.FAILED).add(WorkflowLearning.Outcome.INTERRUPTED)
        assertEquals(WorkflowLearning.Counts(0,1,1),count)
        val max = WorkflowLearning.Counts(verified=WorkflowLearning.MAX_COUNT)
        assertEquals(max,max.add(WorkflowLearning.Outcome.VERIFIED))
    }
    @Test fun recurringFailuresUseFixedBoundedCodesAndExcludeInterruptions() {
        val previous = mapOf("TIMEOUT" to WorkflowLearning.MAX_COUNT, "unknown raw value" to 5)
        val failed = WorkflowLearning.failureCounts(previous,WorkflowLearning.Outcome.FAILED,"TIMEOUT")
        assertEquals(mapOf("TIMEOUT" to WorkflowLearning.MAX_COUNT),failed)
        val unknown = WorkflowLearning.failureCounts(failed,WorkflowLearning.Outcome.FAILED,"arbitrary text")
        assertEquals(1,unknown["OTHER"])
        assertEquals(unknown,WorkflowLearning.failureCounts(unknown,WorkflowLearning.Outcome.INTERRUPTED,"USER_STOP"))
        assertEquals(unknown,WorkflowLearning.failureCounts(unknown,WorkflowLearning.Outcome.VERIFIED,"NONE"))
    }
    @Test fun categoriesAreRequestTypesNotInferredClickMethods() {
        fun kind(vararg steps: WorkflowStep) = WorkflowLearning.kind(steps.toList())
        val click = WorkflowStep(WorkflowAction.CLICK,"Favoriten",selectsTab=true)
        assertEquals(WorkflowLearning.Kind.NAVIGATION,kind(click))
        assertEquals(WorkflowLearning.Kind.SYMBOL,kind(WorkflowStep(WorkflowAction.CLICK,"Symbol: Stern")))
        assertEquals(WorkflowLearning.Kind.INPUT,kind(WorkflowStep(WorkflowAction.WRITE,"Suche","Text")))
        assertEquals(WorkflowLearning.Kind.OBSERVATION,kind(WorkflowStep(WorkflowAction.WAIT,"Übersicht")))
        assertEquals(WorkflowLearning.Kind.COMBINED,kind(click,click))
        assertEquals((1..15).toList(),WorkflowToolCatalog.tools.map { it.number })
    }
}
