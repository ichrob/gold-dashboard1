package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class GoldWindowLeaseTest {
    @Test fun keyboardRequiresOriginalFocusedWindowAndLiveSession() {
        val w = GoldWindowLease()
        assertNull(w.candidate(""))
        w.anchor("a", 4)
        assertTrue(w.accepts("a", 4, true, true, false))
        assertFalse(w.accepts("b", 4, true, true, false))
        assertFalse(w.accepts("a", 5, true, true, false))
        assertFalse(w.accepts("a", 4, false, true, false))
        assertFalse(w.accepts("a", 4, true, false, false))
        assertFalse(w.accepts("a", 4, true, true, true))
        w.usable(5)
        assertNull(w.candidate("a"))
    }

    @Test fun interruptionInvalidatesTargetAndReportsOnceWithoutRenewal() {
        val w = GoldWindowLease()
        w.anchor("a", 5)
        assertFalse(w.unavailable(0, true))
        assertNull(w.candidate("a"))
        assertEquals("LIST_CAPTURE_WINDOW_CHANGED", w.failure)
        assertFalse(w.unavailable(5999, true))
        assertTrue(w.unavailable(6000, true))
        w.usable(5)
        assertEquals("", w.failure)
        assertFalse(w.unavailable(7000, false))
        assertFalse(w.unavailable(14000, false))
        assertEquals("SEARCH_TREE_EMPTY", w.failure)
        w.anchor("a", 5)
        w.reset()
        assertNull(w.candidate("a"))
        assertEquals("", w.failure)
    }

    @Test fun transientGapDoesNotTriggerWarning() {
        val w = GoldWindowLease()
        assertFalse(w.unavailable(100, false))
        w.usable(2)
        assertFalse(w.unavailable(7000, false))
        assertFalse(w.unavailable(200, false))
        assertTrue(w.unavailable(6200, false))
    }
}
