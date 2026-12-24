package ch.bob.degirocompanion

import android.app.Activity
import android.content.Intent
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

/** Disposable emulator only; no broker, credentials, orders or real-device data. */
@RunWith(AndroidJUnit4::class)
class BobOwnerV25DeviceTest {
    private val context = InstrumentationRegistry.getInstrumentation().targetContext
    private val nonce = "01234567-1234-1234-1234-123456789abc"
    private fun assertLab() = assertEquals("ch.bob.degirocompanion.stable.voicetest",context.packageName)
    private fun request(bits: Int): BobSecurityV25Protocol.Message =
        BobSecurityV25Protocol.parse(BobSecurityV25Protocol.change(nonce,BobSecurityV25Store.read(context),bits))
    private fun write(bits: Int) = BobSecurityV25Store.commit(context,request(bits),true,true,true)
    private fun denied(block: () -> Unit) {
        try { block(); fail("unauthorized or stale write succeeded") }
        catch (_: IllegalArgumentException) { }
    }

    @Test fun actualAndroidPreferencesAndAdditivePolicy() {
        assertLab()
        val prefs = BobSecurityV25Store.prefs(context)
        val prior = prefs.getString("state",null)
        try {
            assertTrue(prefs.edit().remove("state").commit())
            val initial = BobSecurityV25Store.read(context)
            assertEquals(BobSecurityV25Protocol.DEFAULT,initial.bits)
            val baseLocalOnly = WorkflowSecuritySettings.loadBase(context).offlineAiOnly
            assertEquals(initial.bits or BobSecurityV25Protocol.LOCAL_AI,write(3).bits)
            assertTrue(BobSecurityV25Store.localAiOnly(context))
            assertTrue(WorkflowSecuritySettings.load(context).offlineAiOnly)
            assertEquals(1,write(1).bits)
            assertEquals(baseLocalOnly,WorkflowSecuritySettings.load(context).offlineAiOnly)
            assertEquals(9,write(9).bits)
            assertTrue(BobSecurityV25Store.practiceLocked(context))
            assertEquals(1,write(1).bits)
            assertFalse(BobSecurityV25Store.practiceLocked(context))
            assertEquals(5,write(5).bits)
            denied { write(7) }
            assertEquals(5,BobSecurityV25Store.read(context).bits)
            assertEquals(1,write(1).bits)
            val before = BobSecurityV25Store.read(context)
            val next = request(0)
            denied { BobSecurityV25Store.commit(context,next,false,true,true) }
            denied { BobSecurityV25Store.commit(context,next,true,false,true) }
            denied { BobSecurityV25Store.commit(context,next,true,true,false) }
            assertTrue(BobSecurityV25Store.read(context).equalsState(before))
            assertEquals(0,write(0).bits)
            denied { BobSecurityV25Store.commit(context,next,true,true,true) }
            val current = BobSecurityV25Store.read(context)
            val restored = BobSecurityV25Store.commit(context,BobSecurityV25Protocol.parse(BobSecurityV25Protocol.restore(nonce,current)),true,true,true)
            assertEquals(1,restored.bits)
            assertTrue(BobSecurityV25Store.read(context).equalsState(restored))
            assertTrue(prefs.edit().putString("state","corrupt").commit())
            assertTrue(BobSecurityV25Store.practiceLocked(context))
            assertTrue(BobSecurityV25Store.localAiOnly(context))
        } finally {
            val edit=prefs.edit()
            if(prior==null) edit.remove("state") else edit.putString("state",prior)
            assertTrue(edit.commit())
        }
    }

    @Test fun foreignCallerCannotReadOrWriteEvenWithWellFormedRequest() {
        assertLab()
        val before=BobSecurityV25Store.read(context)
        for(raw in listOf(BobSecurityV25Protocol.read(nonce),BobSecurityV25Protocol.change(nonce,before,before.bits xor 1))){
            val intent=Intent(BobSecurityV25Protocol.ACTION).setClassName(context.packageName,BobOwnerV25Activity::class.java.name)
                .putExtra(BobSecurityV25Protocol.EXTRA,raw)
            ActivityScenario.launchActivityForResult<BobOwnerV25Activity>(intent).use { scenario ->
                assertEquals(Activity.RESULT_CANCELED,scenario.result.resultCode)
                assertNull(scenario.result.resultData)
            }
            assertTrue(BobSecurityV25Store.read(context).equalsState(before))
        }
    }
}
