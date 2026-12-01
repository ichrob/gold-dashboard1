package ch.bob.degirocompanion

import org.junit.Assert.assertEquals
import org.junit.Test
import java.time.Instant
import java.time.ZoneId

class WorkflowErrorTimeTest {
    private val zurich = ZoneId.of("Europe/Zurich")
    @Test fun showsRecordedLocalDateTimeAndVersion() {
        val at = Instant.parse("2026-11-27T04:28:50Z").toEpochMilli()
        assertEquals("27.11.2026 · 05:28:50\nDEGIRO · APP_CHANGED · V11277",
            WorkflowErrorTime.entry(at,"DEGIRO","APP_CHANGED",11277,zurich))
        assertEquals("27.11.2026 · 05:28:50",WorkflowErrorTime.stampIso("2026-11-27T04:28:50Z",zurich))
        assertEquals("01.07.2026 · 08:00:00",WorkflowErrorTime.stampIso("2026-07-01T06:00:00Z",zurich))
    }
    @Test fun missingTimesAreNotInvented() {
        assertEquals("Zeit unbekannt",WorkflowErrorTime.stamp(0,zurich))
        assertEquals("Zeit unbekannt",WorkflowErrorTime.stamp(-1,zurich))
        assertEquals("Zeit unbekannt",WorkflowErrorTime.stampIso("invalid",zurich))
        assertEquals("Zeit unbekannt\nDEGIRO · OTHER",WorkflowErrorTime.entry(0,"DEGIRO","OTHER",0,zurich))
    }
}
