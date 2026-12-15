package ch.bob.degirocompanion

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** A preview must end the session and remain distinguishable from an order receipt. */
class AndroidReleasePreviewTest {
    @Test fun previewFinishesWithoutClaimingAnOrder() {
        StopLossPrefillSession.finish("VORSCHAU_SICHTBAR")
        assertEquals(StopLossPrefillPolicy.Stage.DONE, StopLossPrefillSession.stage)
        assertNull(StopLossPrefillSession.current(1L))
        assertTrue(StopLossPrefillSession.status.contains("keine Order bestätigt"))
    }

    @Test fun missingPreviewRemainsUnconfirmed() {
        StopLossPrefillSession.finish("VORSCHAU_NICHT_ERREICHT")
        assertEquals(StopLossPrefillPolicy.Stage.DONE, StopLossPrefillSession.stage)
        assertNull(StopLossPrefillSession.current(1L))
        assertTrue(StopLossPrefillSession.status.contains("nicht nachgewiesen"))
    }
}
