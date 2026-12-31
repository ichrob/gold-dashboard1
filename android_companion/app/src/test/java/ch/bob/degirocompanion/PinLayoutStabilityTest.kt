package ch.bob.degirocompanion
import org.junit.Assert.*
import org.junit.Test

class PinLayoutStabilityTest {
    @Test fun slowerScansKeepStableTimingOnlyBeforeEntry() {
        val series=PinStableObservation<String>()
        var now=0L
        repeat(3) { sample ->
            now+=750L
            assertEquals(sample==2,series.observe("same",now))
            now+=LoginObservationClock.delay(750L,true)
        }
        assertEquals(1000L,LoginObservationClock.delay(750L,false))
        assertEquals(250L,LoginObservationClock.delay(2000L,true))
        assertEquals(1000L,LoginObservationClock.delay(-1L,true))
        assertFalse(series.observe("same",5000L))
    }
    @Test fun onlyOneRefreshWhileWaitingAndWithTimeForFreshVerification() {
        assertTrue(LoginObservationClock.refreshOnce(true,false,52000L))
        assertFalse(LoginObservationClock.refreshOnce(true,true,51000L))
        assertFalse(LoginObservationClock.refreshOnce(false,false,51000L))
        assertFalse(LoginObservationClock.refreshOnce(true,false,29000L))
        assertFalse(LoginObservationClock.refreshOnce(true,false,53000L))
    }
    @Test fun requiresThreeEqualSamplesOverTwoSeconds() {
        val p = PinStableObservation<String>()
        assertFalse(p.observe("a", 0)); assertFalse(p.observe("a", 1000))
        assertTrue(p.observe("a", 2000))
        assertFalse(p.observe("b", 3000)); assertFalse(p.observe("b", 4000))
        assertTrue(p.observe("b", 5000))
    }
    @Test fun invalidWindowsGapsAndRepeatedClockReadingsCannotReuseStability() {
        val p = PinStableObservation<String>()
        p.observe("a", 0); p.observe("a", 1000)
        assertFalse(p.observe(null, 2000)); assertFalse(p.observe("a", 3000))
        assertFalse(p.observe("a", 6000)); assertFalse(p.observe("a", 6000))
        assertFalse(p.observe("a", 7000)); assertTrue(p.observe("a", 8000))
        p.clear(); assertFalse(p.observe("a", 9000))
    }
    @Test fun movedBoundsAreNeverPromotedEvenWhenStable() {
        val p = PinBoundsRecovery("original", 12000)
        assertEquals(PinBoundsRecovery.Decision.READY, p.observe("original", 0))
        for (time in 1000L..11000L step 1000)
            assertEquals(PinBoundsRecovery.Decision.WAIT, p.observe("moved", time))
        assertEquals(PinBoundsRecovery.Decision.EXPIRED, p.observe("moved", 12000))
        assertTrue(p.movementPending)
        assertEquals(PinBoundsRecovery.Decision.EXPIRED, p.observe("original", 13000))
    }
    @Test fun returnsOnlyAfterOriginalBoundsSettleAndCannotExtendDeadline() {
        val p = PinBoundsRecovery("original", 12000)
        p.observe("moved", 1000)
        assertEquals(PinBoundsRecovery.Decision.WAIT, p.observe("original", 2000))
        assertEquals(PinBoundsRecovery.Decision.WAIT, p.observe("original", 3000))
        assertEquals(PinBoundsRecovery.Decision.READY, p.observe("original", 4000))
        assertFalse(p.movementPending)
        assertEquals(PinBoundsRecovery.Decision.WAIT, p.observe("moved again", 11000))
        assertEquals(PinBoundsRecovery.Decision.EXPIRED, p.observe("original", 12000))
    }
}
