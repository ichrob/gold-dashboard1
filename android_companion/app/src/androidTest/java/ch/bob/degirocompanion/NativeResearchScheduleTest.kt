package ch.bob.degirocompanion

import android.app.job.JobInfo
import android.app.job.JobScheduler
import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.time.ZonedDateTime

@RunWith(AndroidJUnit4::class)
class NativeResearchScheduleTest {
    @Test fun localOptInAndStopKeepShadowJobSeparate() {
        // JobService callbacks run on the main looper. Keep simulated timestamps
        // and assertions in one main-thread transaction so a real scheduler
        // callback cannot replace the simulated receipt mid-test.
        var result: Result<Unit>? = null
        InstrumentationRegistry.getInstrumentation().runOnMainSync {
            result = runCatching { verifyScheduleAndReceipts() }
        }
        checkNotNull(result).getOrThrow()
    }

    @Test fun nativeResearchModeRequiresExplicitExternalPilot() {
        assertEquals("pilot", nativeResearchMode("""{"mode":"pilot"}"""))
        assertEquals("paused", nativeResearchMode("""{"mode":"paused"}"""))
        assertEquals("normal-blocked", nativeResearchMode("""{"mode":"normal"}"""))
        for (invalid in listOf(null, "", "{}", """{"mode":null}""",
                """{"mode":true}""", """{"mode":123}""", """{"mode":"other"}""",
                """{"mode":"PILOT"}""", """{"mode":" pilot "}""", "not json")) {
            assertEquals("invalid", nativeResearchMode(invalid))
        }
    }

    @Test fun appContainsResearchRuntimeAndZurichClock() {
        val c = ApplicationProvider.getApplicationContext<Context>()
        if (!com.chaquo.python.Python.isStarted()) {
            com.chaquo.python.Python.start(com.chaquo.python.android.AndroidPlatform(c))
        }
        val python = com.chaquo.python.Python.getInstance()
        val module = python.getModule("bob_native_research")
        assertTrue(module.containsKey("run"))
        val clock = python.getModule("zoneinfo").callAttr("ZoneInfo", "Europe/Zurich")
        assertEquals("Europe/Zurich", clock.toString())
    }

    private fun verifyScheduleAndReceipts() {
        val c = ApplicationProvider.getApplicationContext<Context>()
        val scheduler = c.getSystemService(JobScheduler::class.java)
        NativeResearchSchedule.stop(c)
        try {
            val info = NativeResearchSchedule.jobInfo(c)
            assertEquals(8298, info.id)
            assertEquals(900000L, info.intervalMillis)
            assertTrue(info.isPeriodic)
            assertTrue(info.isPersisted)
            assertTrue(info.isRequireBatteryNotLow)
            assertFalse(info.isRequireCharging)
            assertEquals(JobInfo.NETWORK_TYPE_UNMETERED, info.networkType)
            assertFalse(NativeResearchSchedule.record(c, info.id))
            assertTrue(NativeResearchSchedule.enable(c))
            assertNotNull(scheduler.getPendingJob(info.id))
            assertFalse(NativeResearchSchedule.executeEnabled(c))
            assertFalse(NativeResearchSchedule.record(c, 2251))
            val now = ZonedDateTime.parse("2026-12-02T20:15:00+01:00[Europe/Zurich]")
            assertTrue(NativeResearchSchedule.record(c, info.id, now))
            assertTrue(NativeResearchSchedule.status(c).contains("2026-12-02T20:15"))
            val diagnostic = NativeResearchSchedule.diagnostic(c, now.toInstant())
            assertEquals(setOf("enabled", "scheduled", "lastStartMs", "lastWindowMs"),
                diagnostic.keys().asSequence().toSet())
            assertTrue(diagnostic.getBoolean("enabled"))
            assertTrue(diagnostic.getBoolean("scheduled"))
            assertEquals(now.toInstant().toEpochMilli(), diagnostic.getLong("lastStartMs"))
            assertEquals(now.toInstant().toEpochMilli(), diagnostic.getLong("lastWindowMs"))
            val pending = checkNotNull(NativeResearchSchedule.windowReceipt(c, now.toInstant()))
            assertEquals(now.toInstant().toEpochMilli(), pending.getLong("startMs"))
            assertEquals("pending", pending.getString("code"))
            assertTrue(pending.isNull("endMs"))
            val finished = now.plusMinutes(1).toInstant()
            assertFalse(NativeResearchSchedule.windowOutcome(c, now, "arbitrary-private-text", finished))
            assertFalse(NativeResearchSchedule.windowOutcome(c, now, "mode-http", now.minusSeconds(1).toInstant()))
            assertTrue(NativeResearchSchedule.windowOutcome(c, now, "mode-http", finished))
            assertFalse(NativeResearchSchedule.windowOutcome(c, now, "completed", finished))
            val next = now.plusHours(1)
            NativeResearchSchedule.outcome(c, "previous-result")
            assertTrue(NativeResearchSchedule.status(c).contains("previous-result"))
            assertTrue(NativeResearchSchedule.record(c, info.id, next))
            assertTrue(NativeResearchSchedule.status(c).contains("Planerstart · ausstehend"))
            assertFalse(NativeResearchSchedule.status(c).contains("previous-result"))
            val later = NativeResearchSchedule.diagnostic(c, next.toInstant())
            assertEquals(next.toInstant().toEpochMilli(), later.getLong("lastStartMs"))
            assertEquals(now.toInstant().toEpochMilli(), later.getLong("lastWindowMs"))
            val retained = checkNotNull(NativeResearchSchedule.windowReceipt(c, next.toInstant()))
            assertEquals("mode-http", retained.getString("code"))
            assertEquals(now.toInstant().toEpochMilli(), retained.getLong("startMs"))
            assertEquals(finished.toEpochMilli(), retained.getLong("endMs"))
            assertFalse(NativeResearchSchedule.windowOutcome(c, next, "scheduler-stop", next.toInstant()))
            val tomorrow = now.plusDays(1)
            assertTrue(NativeResearchSchedule.record(c, info.id, tomorrow))
            assertFalse(NativeResearchSchedule.windowOutcome(c, now, "completed", tomorrow.toInstant()))
            assertTrue(NativeResearchSchedule.windowOutcome(c, tomorrow, "scheduler-stop", tomorrow.plusSeconds(1).toInstant()))
            val stoppedWindow = checkNotNull(NativeResearchSchedule.windowReceipt(c, tomorrow.plusMinutes(1).toInstant()))
            assertEquals("scheduler-stop", stoppedWindow.getString("code"))
            assertEquals(tomorrow.toInstant().toEpochMilli(), stoppedWindow.getLong("startMs"))
            assertNull(NativeResearchSchedule.windowReceipt(c, now.minusDays(1).toInstant()))
            val future = NativeResearchSchedule.diagnostic(c, now.minusDays(1).toInstant())
            assertTrue(future.isNull("lastStartMs"))
            assertTrue(future.isNull("lastWindowMs"))
        } finally {
            NativeResearchSchedule.stop(c)
        }
        assertNull(scheduler.getPendingJob(NativeResearchSchedule.JOB_ID))
        val stopped = NativeResearchSchedule.diagnostic(c)
        assertFalse(stopped.getBoolean("enabled"))
        assertFalse(stopped.getBoolean("scheduled"))
        assertFalse(NativeResearchSchedule.record(c, NativeResearchSchedule.JOB_ID))
    }
}
