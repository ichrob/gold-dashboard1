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
