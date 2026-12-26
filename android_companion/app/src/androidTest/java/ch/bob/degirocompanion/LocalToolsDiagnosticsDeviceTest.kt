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
                val controls = LocalAutomationToolsActivity.actionIds
                assertEquals(14, controls.size)
                assertEquals(14, controls.distinct().size)
                for (id in controls) {
                    val control = activity.findViewById<Button>(id)
                    assertNotNull(control)
                    assertTrue(control.isEnabled && control.isClickable && control.isShown)
                    assertTrue(control.hasOnClickListeners())
                    assertTrue(control.text.isNotBlank() || !control.contentDescription.isNullOrBlank())
                }
                val refresh = activity.findViewById<Button>(R.id.bob_tools_refresh)
                assertTrue(refresh.performClick())
                val surface = activity.findViewById<TextView>(R.id.bob_tools_selfcheck)
                assertTrue(surface.text.toString().contains("lokale Bedienelemente 14/14"))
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

    @Test fun incompleteBuildCheckRecoversWithoutDuplicateJournalEntries() {
        // Debug instrumentation only; synthetic status observations, not external app tests.
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val store = context.getSharedPreferences("bob_local_tools_diagnostics_v1", 0)
        val build = LocalToolsDiagnostics.build(context) ?: error("Test build unavailable")
        assertTrue(store.edit().clear().commit())
        try {
            val unknown = LocalToolsDiagnostics.tools.associate { it.key to LocalToolsDiagnosticsPolicy.ToolState.SERVICE_UNKNOWN }
            val known = LocalToolsDiagnostics.tools.associate { it.key to LocalToolsDiagnosticsPolicy.ToolState.DISABLED }
            val first = LocalToolsDiagnostics.Snapshot(100L, build, unknown)
            LocalToolsDiagnostics.checkAfterUpdate(context, first)
            assertEquals(false, LocalToolsDiagnostics.lastBuildCheck(context)?.complete)
            LocalToolsDiagnostics.checkAfterUpdate(context, first.copy(at = 200L))
            assertEquals(1, LocalToolsDiagnostics.journal(context)?.size)
            LocalToolsDiagnostics.checkAfterUpdate(context, LocalToolsDiagnostics.Snapshot(300L, build, known))
            assertEquals(true, LocalToolsDiagnostics.lastBuildCheck(context)?.complete)
            assertEquals(300L, LocalToolsDiagnostics.lastBuildCheck(context)?.at)
            LocalToolsDiagnostics.checkAfterUpdate(context, LocalToolsDiagnostics.Snapshot(400L, build, known))
            assertEquals(listOf(LocalToolsDiagnosticsPolicy.Event.BUILD_CHECK_UNCERTAIN,
                LocalToolsDiagnosticsPolicy.Event.BUILD_CHECK_RECOVERED),
                LocalToolsDiagnostics.journal(context)?.map { it.event })
        } finally {
            assertTrue(store.edit().clear().commit())
        }
    }


    @Test fun workshopRunsOnlyOwnFixtureAndPersistsBuildSpecificResult() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val preferences = context.getSharedPreferences("bob_local_workshop_v1", 0)
        assertTrue(preferences.edit().clear().commit())
        try {
            ActivityScenario.launch(LocalAutomationToolsActivity::class.java).use { scenario ->
                val instrumentation = InstrumentationRegistry.getInstrumentation()
                instrumentation.waitForIdleSync()
                var ready = false
                repeat(12) {
                    if (!ready) {
                        scenario.onActivity { activity ->
                            ready = LocalWorkshopStore.read(activity)?.build == LocalToolsDiagnostics.build(activity)
                        }
                        if (!ready) Thread.sleep(250)
                    }
                }
                assertTrue("Automatic workshop result must be persisted", ready)
                scenario.onActivity { activity ->
                    val probe = activity.findViewById<TextView>(R.id.bob_tools_probe_status)
                    assertTrue(probe.text.toString().contains("noch kein Ereignis"))
                    val fixture = LocalWorkshopFixture.exercise(activity)
                    assertTrue(fixture.text && fixture.click && fixture.sequence)
                    val result = LocalWorkshopStore.read(activity) ?: error("Missing workshop receipt")
                    assertEquals(LocalToolsDiagnostics.build(activity), result.build)
                    assertEquals(LocalWorkshopPolicy.Check.values().size, result.passedCount)
                    for (check in listOf(LocalWorkshopPolicy.Check.FIXTURE_TEXT,
                        LocalWorkshopPolicy.Check.FIXTURE_CLICK, LocalWorkshopPolicy.Check.FIXTURE_SEQUENCE,
                        LocalWorkshopPolicy.Check.REPORT_CODEC, LocalWorkshopPolicy.Check.POLICY)) {
                        assertTrue(check.name, result.passed(check))
                    }
                    assertTrue(LocalWorkshopPolicy.report(result, true).contains(LocalWorkshopPolicy.FORMAT))
                    assertNull(LocalWorkshopPolicy.forBuild(result, result.build + 1))
                    val button = activity.findViewById<Button>(R.id.bob_tools_workshop)
                    assertTrue(button.performClick())
                    assertEquals(LocalWorkshopPolicy.Reason.MANUAL, LocalWorkshopStore.read(activity)?.reason)
                    assertTrue(probe.text.toString().contains("noch kein Ereignis"))
                }
            }
        } finally {
            assertTrue(preferences.edit().clear().commit())
        }
    }
}
