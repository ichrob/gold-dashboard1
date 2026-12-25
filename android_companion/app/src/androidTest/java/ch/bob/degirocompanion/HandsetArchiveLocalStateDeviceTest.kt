package ch.bob.degirocompanion

import android.content.Context
import android.os.SystemClock
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

/** Offline disposable APK only: no actual archive, network or broker action. */
@RunWith(AndroidJUnit4::class)
class HandsetArchiveLocalStateDeviceTest {
    @Test fun labCannotAcquireRuntimePermitAndLocalSearchInvalidatesFence() {
        val c=ApplicationProvider.getApplicationContext<Context>()
        assertEquals("ch.bob.degirocompanion.stable.voicetest",c.packageName)
        // Worker/instrumentation thread is never a snapshot authority.
        assertNull(HandsetArchiveAndroidLocalState.captureIfIdle(c))
        InstrumentationRegistry.getInstrumentation().runOnMainSync {
            // Even a main-thread attempt cannot activate the lab APK.
            assertNull(HandsetArchiveAndroidLocalState.captureIfIdle(c))
            val token=HandsetArchiveActivityFence.observe()
            val permit=HandsetArchiveActivityFence.permit(token,SystemClock.elapsedRealtime())!!
            try {
                // GoldSearchRun is only in-memory test state, no service,
                // gesture or broker action is started by this method.
                GoldSearchRun.start()
                assertTrue(HandsetArchiveAndroidLocalState.foregroundBusy())
                assertFalse(token.current())
                assertFalse(permit.valid(SystemClock.elapsedRealtime()))
            } finally { GoldSearchRun.clear() }
            assertFalse(permit.valid(SystemClock.elapsedRealtime()))
        }
    }
}
