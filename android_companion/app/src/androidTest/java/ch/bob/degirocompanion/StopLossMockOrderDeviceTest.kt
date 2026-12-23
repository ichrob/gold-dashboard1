package ch.bob.degirocompanion

import android.content.Intent
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.Until
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

/** Local Android View-tree integration. NO broker package, account or order. */
@RunWith(AndroidJUnit4::class)
class StopLossMockOrderDeviceTest {
    private val instrumentation=InstrumentationRegistry.getInstrumentation()
    private val device=UiDevice.getInstance(instrumentation)
    private val context=instrumentation.targetContext

    private fun exercise(case:String, expected:String) {
        val launch=Intent(context,StopLossMockOrderActivity::class.java)
            .putExtra("mock_scenario",case)
            .putExtra("mock_isin","DE000PM96QY2")
            .putExtra("mock_quantity",7)
            .putExtra("mock_stop_cents",1243L)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK)
        context.startActivity(launch)
        val start=device.wait(Until.findObject(By.text("Testoberfläche automatisch bedienen")),10_000)
        assertNotNull("Synthetic form start missing",start)
        start.click()
        val result=device.wait(Until.findObject(By.textContains("TEST BESTANDEN")),15_000)
        assertNotNull("Synthetic form failed to reach expected safe result",result)
        if(expected.isNotBlank()) {
            val body=device.wait(Until.findObject(By.textContains(expected)),5_000)
            assertNotNull("Expected stop/field output not found: $expected",body)
        }
        assertTrue(result.text.contains("0 Brokerzugriffe"))
        assertTrue(result.text.contains("0 Orders"))
    }
    @Test fun limitReviewRequiresLocalGoAndFinishesInTheOfflineApp() {
        ActivityScenario.launch(StopLossSimulationActivity::class.java).use { scenario ->
            scenario.onActivity { activity ->
                val views = arrayListOf<android.view.View>()
                activity.window.decorView.findViewsWithText(views, "Limit-Auftrag im Trockenlauf prüfen",
                    android.view.View.FIND_VIEWS_WITH_TEXT)
                assertTrue(views.single().performClick())
            }
            val check = device.wait(Until.findObject(By.res("android", "button1")), 5_000)
            assertNotNull(check)
            check.click()
            val go = device.wait(Until.findObject(By.text(java.util.regex.Pattern.compile(
                "Go · Trockenlauf", java.util.regex.Pattern.CASE_INSENSITIVE))), 5_000)
            assertNotNull("Expected local snapshot approval", go)
            go.click()
            assertNotNull(device.wait(Until.findObject(By.text("Trockenlauf bestanden · 0 Orders")), 5_000))
            assertEquals(context.packageName, device.currentPackageName)
        }
    }

    @Test fun offlineBudgetDisplaysRecognitionPressAndVerifiedSingleClickBeforeReturning() {
        ActivityScenario.launchActivityForResult(StopLossMockOrderActivity::class.java).use { scenario ->
            val phases = linkedSetOf<String>()
            var pressVisible = false
            var successDisabled = false
            lateinit var button: android.widget.Button
            lateinit var status: android.widget.TextView
            scenario.onActivity { activity ->
                LocalBudgetTestScreen.show(activity)
                val root = activity.findViewById<android.widget.FrameLayout>(android.R.id.content)
                    .getChildAt(0) as android.widget.LinearLayout
                button = (0 until root.childCount).map { root.getChildAt(it) }
                    .filterIsInstance<android.widget.Button>().single()
                status = root.getChildAt(root.childCount - 1) as android.widget.TextView
                assertEquals("Bestätigen", button.text.toString())
            }
            val until = android.os.SystemClock.elapsedRealtime() + 6000L
            while (android.os.SystemClock.elapsedRealtime() < until) {
                instrumentation.runOnMainSync {
                    val message = status.text.toString()
                    phases.add(message)
                    if (message == "Bestätigen wird gedrückt …") {
                        pressVisible = button.isShown && button.scaleX < 1f &&
                            button.scaleY < 1f
                    }
                    if (message == "Testklick bestätigt · 0 Orders") {
                        successDisabled = button.isShown && !button.isEnabled
                    }
                }
                if (successDisabled) break
                android.os.SystemClock.sleep(25L)
            }
            assertTrue(phases.contains("Bestätigen erkannt und sichtbar."))
            assertTrue("No visible pressed state", pressVisible)
            assertTrue("No verified visible local success", successDisabled)
            val result = scenario.result
            assertEquals(android.app.Activity.RESULT_OK, result.resultCode)
            val data = result.resultData!!
            assertEquals("LOCAL_CLICK_OK", data.getStringExtra("outcome"))
            assertEquals("Bestätigen", data.getStringExtra("observed_label"))
            assertEquals(1, data.getIntExtra("click_count", -1))
            assertTrue(data.getBooleanExtra("local_only", false))
        }
    }

    @Test fun writesAndVerifiesCalculatedModelValuesOnActualMockViews() {
        exercise("HAPPY_PATH","12,43")
    }
    @Test fun wrongIsinIsBlockedBeforeAnyMockWrite() {
        exercise("WRONG_ISIN","Sperre in OPEN_FORM: PRODUKT_ISIN_NICHT_ERKANNT")
    }
    @Test fun aMockBuyFormNeverPassesSellVerification() {
        exercise("BUY_SELECTED","Sperre in VERIFY_FORM: VERKAUF_NICHT_BESTAETIGT")
    }
    @Test fun ambiguousRealMockViewCaptionsBlockWriting() {
        exercise("AMBIGUOUS_STOP_FIELD","Sperre in WRITE_STOP: STOP_FELD_NICHT_EINDEUTIG")
    }
}
