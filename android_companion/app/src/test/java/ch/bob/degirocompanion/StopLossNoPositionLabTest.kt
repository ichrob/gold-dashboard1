package ch.bob.degirocompanion

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.assertEquals
import org.junit.Test

class StopLossNoPositionLabTest {
    private val draft = StopLossPrefillDraft("DE000FB0A490", 1, 2590, 100L)

    @Test fun syntheticInputsNeverGrantAnOrder() {
        // Android local unit tests compile/run with the debug BuildConfig.
        assertTrue(BuildConfig.DEBUG)
        val session = StopLossPrefillSession
        assertTrue(session.armNoPositionLab(draft, 1000L))
        assertTrue(session.active(1050L))
        assertFalse(session.canAuthorize(draft, 1050L))
        assertFalse(session.authorizeSubmission(draft, 1050L))
        assertFalse(session.takeSubmissionAttempt(1050L))

        session.move(StopLossPrefillPolicy.Stage.VERIFY_QUANTITY)
        assertTrue(session.readyForOwner(1100L))
        assertFalse(session.active(1100L))
        assertFalse(session.canAuthorize(draft, 1100L))
        assertFalse(session.authorizeSubmission(draft, 1100L))
        assertEquals(StopLossPrefillPolicy.Stage.DONE, session.stage)
        assertTrue(session.status.contains("KEINE Order"))
    }

    @Test fun syntheticLabForcedIntoSubmitStageStillStopsWithoutOrder() {
        val session = StopLossPrefillSession
        assertTrue(session.armNoPositionLab(draft, 1000L))
        session.move(StopLossPrefillPolicy.Stage.SUBMIT_ORDER)
        assertFalse(session.active(1010L))
        assertFalse(session.takeSubmissionAttempt(1010L))
        assertFalse(session.authorizeSubmission(draft, 1010L))
    }

    @Test fun expiredSyntheticLabCannotInteractOrSend() {
        val session = StopLossPrefillSession
        assertTrue(session.armNoPositionLab(draft, 1000L))
        assertFalse(session.active(121000L))
        assertFalse(session.canAuthorize(draft, 121001L))
        assertFalse(session.authorizeSubmission(draft, 121001L))
        assertFalse(session.takeSubmissionAttempt(121001L))
    }
}
