package ch.bob.degirocompanion

import android.widget.Button
import android.widget.TextView
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

/** Only the actual Bob tools activity; no foreign app, account or broker input. */
@RunWith(AndroidJUnit4::class)
class LocalToolsDiagnosticsDeviceTest {
    @Test fun actualOwnScreenReportsStructureAndReceivesHarmlessProbe() {
        ActivityScenario.launch(LocalAutomationToolsActivity::class.java).use { scenario ->
            val instrumentation = InstrumentationRegistry.getInstrumentation()
            instrumentation.waitForIdleSync()
            // Wait for attachment and the posted UI hierarchy scan (bounded).
            var ready = false
            repeat(12) {
                if (!ready) {
                    scenario.onActivity { activity ->
                        val status = activity.findViewById<TextView>(R.id.bob_tools_selfcheck)
                        ready = status.text.toString().contains("Struktur OK")
                    }
                    if (!ready) Thread.sleep(250)
                }
            }
            assertTrue("Own attached screen must have all fixed markers", ready)
            scenario.onActivity { activity ->
                val probe = activity.findViewById<Button>(R.id.bob_tools_probe)
                val probeState = activity.findViewById<TextView>(R.id.bob_tools_probe_status)
                assertTrue(probe.isEnabled)
                assertTrue(probe.hasOnClickListeners())
                assertTrue(probeState.text.toString().contains("noch kein Ereignis"))
                // Test-only invocation of the private, harmless local diagnostic control.
                assertTrue(probe.performClick())
                assertTrue(probeState.text.toString().contains("Ereignis empfangen (1)"))
                assertTrue(probeState.text.toString().contains("Quelle nicht feststellbar"))
                assertNotNull(activity.findViewById<Button>(R.id.bob_tools_report))
                val check = LocalToolsDiagnostics.lastBuildCheck(activity)
                assertNotNull(check)
                assertEquals(LocalToolsDiagnostics.build(activity), check?.build)
                assertTrue(LocalToolsDiagnostics.journal(activity)?.any {
                    it.event == LocalToolsDiagnosticsPolicy.Event.PROBE_RECEIVED
                } == true)
            }
        }
    }
}
