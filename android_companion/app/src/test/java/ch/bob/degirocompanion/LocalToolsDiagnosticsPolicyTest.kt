package ch.bob.degirocompanion

import ch.bob.degirocompanion.LocalToolsDiagnosticsPolicy.Event
import ch.bob.degirocompanion.LocalToolsDiagnosticsPolicy.Receipt
import ch.bob.degirocompanion.LocalToolsDiagnosticsPolicy.SurfaceState
import ch.bob.degirocompanion.LocalToolsDiagnosticsPolicy.ToolState
import org.junit.Assert.*
import org.junit.Test

class LocalToolsDiagnosticsPolicyTest {
    @Test fun distinguishesMissingDisabledEnabledAndUnknown() {
        assertEquals(ToolState.MISSING, LocalToolsDiagnosticsPolicy.toolState(false, null))
        assertEquals(ToolState.DISABLED, LocalToolsDiagnosticsPolicy.toolState(true, false))
        assertEquals(ToolState.ENABLED, LocalToolsDiagnosticsPolicy.toolState(true, true))
        assertEquals(ToolState.INSTALL_UNKNOWN, LocalToolsDiagnosticsPolicy.toolState(null, true))
        assertEquals(ToolState.SERVICE_UNKNOWN, LocalToolsDiagnosticsPolicy.toolState(true, null))
        assertTrue(ToolState.MISSING.complete)
        assertFalse(ToolState.SERVICE_UNKNOWN.complete)
        assertFalse(ToolState.INSTALL_UNKNOWN.complete)
    }

    @Test fun checksEveryNewBuildButNotSameOrUnknownBuild() {
        assertTrue(LocalToolsDiagnosticsPolicy.needsBuildCheck(11822L, 11821L))
        assertTrue(LocalToolsDiagnosticsPolicy.needsBuildCheck(11821L, 0L))
        assertTrue(LocalToolsDiagnosticsPolicy.needsBuildCheck(11820L, 11821L))
        assertFalse(LocalToolsDiagnosticsPolicy.needsBuildCheck(11821L, 11821L))
        assertTrue(LocalToolsDiagnosticsPolicy.needsBuildCheck(11821L, 11821L, false))
        assertFalse(LocalToolsDiagnosticsPolicy.needsBuildCheck(null, 11821L, false))
        assertFalse(LocalToolsDiagnosticsPolicy.needsBuildCheck(0L, 11821L, false))
        assertFalse(LocalToolsDiagnosticsPolicy.needsBuildCheck(null, 11821L))
        assertFalse(LocalToolsDiagnosticsPolicy.needsBuildCheck(0L, 0L))
    }

    @Test fun surfaceRequiresAttachmentUniqueMarkersAndDeclaredProbe() {
        fun state(attached: Boolean, capped: Boolean, markers: List<Int>, probe: Boolean) =
            LocalToolsDiagnosticsPolicy.surfaceState(attached, capped, markers, probe, 14, 14, 14, 0)
        assertEquals(SurfaceState.OK, state(true, false, listOf(1,1,1), true))
        assertEquals(SurfaceState.PENDING, state(false, false, listOf(1), true))
        assertEquals(SurfaceState.INCOMPLETE, state(true, true, listOf(1), true))
        assertEquals(SurfaceState.INCOMPLETE, state(true, false, listOf(1,0), true))
        assertEquals(SurfaceState.INCOMPLETE, state(true, false, listOf(1,2), true))
        assertEquals(SurfaceState.INCOMPLETE, state(true, false, listOf(1), false))
        assertEquals(SurfaceState.INCOMPLETE, state(true, false, emptyList(), true))
    }

    @Test fun surfaceRequiresAllFixedControlsAndNoUnlabelledOrUnexpectedClickables() {
        fun state(valid: Int, clickable: Int, unlabelled: Int) =
            LocalToolsDiagnosticsPolicy.surfaceState(true, false, List(21) { 1 }, true, 14, valid, clickable, unlabelled)
        assertEquals(SurfaceState.OK, state(14, 14, 0))
        assertEquals(SurfaceState.INCOMPLETE, state(13, 14, 0))
        assertEquals(SurfaceState.INCOMPLETE, state(14, 15, 0))
        assertEquals(SurfaceState.INCOMPLETE, state(14, 13, 0))
        assertEquals(SurfaceState.INCOMPLETE, state(14, 14, 1))
    }

    @Test fun boundedLogOnlyRetainsTypedEventsAndNoArbitraryContent() {
        var raw = "1|1|sensitive unstructured text\n0|9|STATUS_CHANGED\n1|-1|STATUS_CHANGED"
        for (i in 1..40) {
            raw = LocalToolsDiagnosticsPolicy.appendJournal(raw, Receipt(i.toLong(), 11821L, Event.STATUS_CHANGED))
        }
        val history = LocalToolsDiagnosticsPolicy.decodeJournal(raw)
        assertEquals(LocalToolsDiagnosticsPolicy.MAX_EVENTS, history.size)
        assertEquals(17L, history.first().at)
        assertEquals(40L, history.last().at)
        assertTrue(history.all { it.build == 11821L && it.event == Event.STATUS_CHANGED })
        assertFalse(raw.contains("sensitive"))
        assertTrue(raw.length < 4096)
        assertTrue(LocalToolsDiagnosticsPolicy.POLL_MS >= 10_000L)
    }
}
