package ch.bob.degirocompanion

import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiScrollable
import androidx.test.uiautomator.UiSelector
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.Until
import android.os.PowerManager
import android.view.WindowManager
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

/** Local display-only test: no DEGIRO navigation, PIN entry or orders. */
@RunWith(AndroidJUnit4::class)
class BobScreenDemoUiTest {
    @Test fun tappingBuyAndSellOpensOnlyLocalDemoForms() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val device = UiDevice.getInstance(instrumentation)
        ActivityScenario.launch(SyntheticOrderSideActivity::class.java).use {
            assertNotNull(device.wait(Until.findObject(By.text("DEMO: KAUF")), 5_000))
            assertNotNull(device.findObject(By.text("DEMO: VERKAUF")))
            device.findObject(By.text("DEMO: KAUF")).click()
            val buy = device.wait(Until.findObject(
                By.text("DEMO: KAUF-ORDERMASKE – KEIN ECHTER HANDEL")), 5_000)
            assertNotNull(buy)

            device.findObject(By.text("DEMO: VERKAUF")).click()
            val sell = device.wait(Until.findObject(
                By.text("DEMO: VERKAUF-ORDERMASKE – KEIN ECHTER HANDEL")), 5_000)
            assertNotNull(sell)
            val notice = UiSelector().textContains("KEIN ORDER-VERSAND")
            val scroller = UiScrollable(UiSelector().scrollable(true))
            assertTrue("Offline submission notice must be reachable on compact displays",
                device.findObject(notice).exists() || scroller.scrollIntoView(notice))
            assertNull("There must be no real submission control",
                device.findObject(By.text("Order platzieren")))
            assertTrue("The foreground is still the Bob app, not DEGIRO",
                device.currentPackageName.startsWith("ch.bob.degirocompanion"))
        }
    }

    @Test fun demoHasTwoBoundedScreenHoldsAndReleasesOnStop() {
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            scenario.onActivity { activity ->
                val start = MainActivity::class.java.getDeclaredMethod("startTradeScreenDemo")
                    .apply { isAccessible = true }
                val stop = MainActivity::class.java.getDeclaredMethod(
                    "stopTradeScreenDemo", String::class.java
                ).apply { isAccessible = true }
                val lease = MainActivity::class.java.getDeclaredField("demoWakeLease")
                    .apply { isAccessible = true }
                val active = MainActivity::class.java.getDeclaredField("demoActive")
                    .apply { isAccessible = true }
                val status = MainActivity::class.java.getDeclaredField("demoStatus")
                    .apply { isAccessible = true }

                start.invoke(activity)
                assertTrue(active.getBoolean(activity))
                val wakeLock = lease.get(activity) as PowerManager.WakeLock
                assertTrue("Screen-dim wake lease was not acquired", wakeLock.isHeld)
                assertTrue(
                    activity.window.attributes.flags and
                        WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON != 0
                )
                assertTrue((status.get(activity) as String).contains("20 Minuten"))

                stop.invoke(activity, "UI-Test abgeschlossen")
                assertFalse(active.getBoolean(activity))
                assertFalse("Leased wake lock was not released", wakeLock.isHeld)
                assertNull(lease.get(activity))
                assertEquals(0, activity.window.attributes.flags and
                    WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                assertTrue((status.get(activity) as String).contains("UI-Test abgeschlossen"))
            }
        }
    }
}
