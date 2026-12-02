package ch.bob.degirocompanion

import android.app.job.JobInfo
import android.app.job.JobScheduler
import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.time.ZonedDateTime

@RunWith(AndroidJUnit4::class)
class NativeResearchScheduleTest {
    @Test fun localOptInAndStopKeepShadowJobSeparate() {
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
            assertFalse(NativeResearchSchedule.record(c, 2251))
            val now = ZonedDateTime.parse("2026-12-02T20:15:00+01:00[Europe/Zurich]")
            assertTrue(NativeResearchSchedule.record(c, info.id, now))
            assertTrue(NativeResearchSchedule.status(c).contains("2026-12-02T20:15"))
        } finally {
            NativeResearchSchedule.stop(c)
        }
        assertNull(scheduler.getPendingJob(NativeResearchSchedule.JOB_ID))
        assertFalse(NativeResearchSchedule.record(c, NativeResearchSchedule.JOB_ID))
    }
}
