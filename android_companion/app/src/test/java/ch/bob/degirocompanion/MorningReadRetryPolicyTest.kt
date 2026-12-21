package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class MorningReadRetryPolicyTest {
    @Test fun explicitSourceAbsenceDoesNotRepeatAnAlreadyReadPage() {
        assertFalse(MorningReadRetryPolicy.retry("QUOTES_UNAVAILABLE",true,listOf("Geld","Brief","Anzeigezeit","Hebel"),1))
        assertTrue(MorningReadRetryPolicy.retry("QUOTES_UNAVAILABLE",false,listOf("Geld","Brief"),1))
    }
    @Test fun retriesMissingLeverageOnceThenPreservesPartialObservation() {
        assertTrue(MorningReadRetryPolicy.retry("PARTIAL",true,listOf("Hebel"),1))
        assertFalse(MorningReadRetryPolicy.retry("PARTIAL",true,listOf("Hebel"),2))
    }
    @Test fun authenticatedDailyPlanRepeatsAnyMissingFieldOnce() {
        for(field in listOf("Geld", "Brief", "Anzeigezeit", "Hebel", "KO-Schwelle", "Basispreis", "Bv", "Währung")) {
            assertTrue(MorningReadRetryPolicy.retry("PARTIAL",true,listOf(field),1,true))
            assertFalse(MorningReadRetryPolicy.retry("PARTIAL",true,listOf(field),2,true))
        }
        assertFalse(MorningReadRetryPolicy.retry("COMPLETE",true,emptyList(),1,true))
        assertFalse(MorningReadRetryPolicy.retry("QUOTES_UNAVAILABLE",true,listOf("Geld","Brief","Anzeigezeit"),1,true))
        assertTrue(MorningReadRetryPolicy.retry("QUOTES_UNAVAILABLE",true,listOf("Geld","Basispreis"),1,true))
        assertFalse(MorningReadRetryPolicy.retry("QUOTES_UNAVAILABLE",true,listOf("Basispreis"),2,true))
    }
    @Test fun keepsOneSidedQuoteAndRetriesOnlyFailedCapture() {
        assertFalse(MorningReadRetryPolicy.retry("PARTIAL",true,listOf("Brief","Hebel"),1))
        assertTrue(MorningReadRetryPolicy.retry("RESULT_MISSING",false,
            listOf("Geld","Brief","Anzeigezeit","Hebel"),1))
        assertTrue(MorningReadRetryPolicy.retry("RETURN_FAILED",false,
            listOf("Geld"),1))
        assertFalse(MorningReadRetryPolicy.retry("RETURN_FAILED",false,
            listOf("Geld"),2))
        assertFalse(MorningReadRetryPolicy.retry("COMPLETE",true,emptyList(),1))
    }
}
