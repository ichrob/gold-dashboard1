package ch.bob.degirocompanion

import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/** Real JSON/commit paths with isolated synthetic prefs. No HTTP, broker or UI actions. */
@RunWith(AndroidJUnit4::class)
class DetailUploadReceiptDeviceTest {
    private val instrumentation=InstrumentationRegistry.getInstrumentation()
    private val names=mutableSetOf<String>()
    private val prefix="detail_receipt_fixture_"+java.util.UUID.randomUUID().toString()+"_"
    private val context=object:ContextWrapper(instrumentation.targetContext) {
        override fun getSharedPreferences(name:String,mode:Int):SharedPreferences {
            names.add(prefix+name)
            return baseContext.getSharedPreferences(prefix+name,mode)
        }
        override fun getApplicationContext():Context=this
    }
    private val dataField=MorningReadRun::class.java.getDeclaredField("data").apply { isAccessible=true }
    private val runningField=MorningReadRun::class.java.getDeclaredField("running").apply { isAccessible=true }
    private var oldData:Any?=null
    private var oldRunning=false
    private val batch = "a".repeat(32)
    private fun receipt(literal: String) = JSONObject(
        """{"ok":true,"saved":true,"batchId":"$batch","revision":$literal}""")

    private fun pref(name:String)=context.getSharedPreferences(name,Context.MODE_PRIVATE)
    private fun pair(marker:String="synthetic-pair-A") {
        assertTrue(pref("phone_diagnostics_v1").edit().clear().putBoolean("enabled",true)
            .putBoolean("paired",true).putString("secret",marker).commit())
    }
    private fun original(note:String="original",revision:Int=19)=JSONObject()
        .put("batchId",batch).put("revision",revision).put("synthetic",note).toString()
    private fun seed(raw:String,running:Boolean=false) {
        dataField.set(null,JSONObject(raw));runningField.setBoolean(null,running)
        assertTrue(pref("morning_reader_v1").edit().clear().putString(RunOutbox.CURRENT,raw)
            .putString(RunOutbox.RESUME,"previous checkpoint").putString("saved_run_other","older original")
            .putString("lastDelivered","previous receipt").putString("lastDeliveredBatch","older batch")
            .putInt("lastDeliveredRevision",7).commit())
        assertTrue(pref("detail_delivery_status").edit().clear().putString("streamBatch","older stream")
            .putInt("streamRevision",7).commit())
    }
    private fun saved()=listOf(pref("morning_reader_v1").all.toMap(),pref("detail_delivery_status").all.toMap())
    @Before fun isolateRunState() = instrumentation.runOnMainSync {
        oldData=dataField.get(null);oldRunning=runningField.getBoolean(null)
        dataField.set(null,null);runningField.setBoolean(null,false)
    }
    @After fun restoreRunState() = instrumentation.runOnMainSync {
        dataField.set(null,oldData);runningField.setBoolean(null,oldRunning)
        names.forEach { instrumentation.targetContext.getSharedPreferences(it,Context.MODE_PRIVATE).edit().clear().commit() }
    }

    @Test fun androidDecimalAndStringCoercionsCannotAcknowledgeOriginals() {
        for (literal in listOf("19.0", "19.9", "19e0", "\"19\"", "\"19.9\"", "4294967315")) {
            val response = receipt(literal)
            assertEquals("Former coercion / $literal", 19, response.optInt("revision"))
            assertFalse(literal, DetailUploadReceiptPolicy.confirms(response, batch, 19))
        }
        val response = receipt("19").put("ok", "true").put("saved", "true")
        assertTrue(response.optBoolean("ok") && response.optBoolean("saved"))
        assertFalse(DetailUploadReceiptPolicy.confirms(response, batch, 19))
    }

    @Test fun androidExactIntegerReceiptMatchesAndMalformedBoundsFail() {
        for (value in listOf(1, 19, 10000))
            assertTrue(DetailUploadReceiptPolicy.confirms(receipt(value.toString()), batch, value))
        for (literal in listOf("-1", "0", "10001", "9223372036854775807", "null", "true"))
            assertFalse(literal, DetailUploadReceiptPolicy.confirms(receipt(literal), batch, 19))
        assertFalse(DetailUploadReceiptPolicy.confirms(receipt("19").put("batchId", 123L), batch, 19))
    }

    @Test fun malformedReceiptCannotChangeRealStoredOriginalOrCheckpoint() = instrumentation.runOnMainSync {
        val raw=original();seed(raw);pair()
        val session=requireNotNull(PhoneDiagnostics.reserveDetailSession(context))
        val before=saved()
        for(response in listOf(receipt("19.9"),receipt("4294967315"),receipt("19").put("saved","true"))) {
            assertFalse(ProductDetailDelivery.commitOriginalReceipt(context,session,RunOutbox.CURRENT to raw,response))
            assertEquals(before,saved())
        }
        assertEquals("DetailSession",session.toString())
    }

    @Test fun disabledOrRepairedSessionCannotCommitAnOldResponse() = instrumentation.runOnMainSync {
        val raw=original();seed(raw);pair()
        val session=requireNotNull(PhoneDiagnostics.reserveDetailSession(context))
        val before=saved()
        PhoneDiagnostics.disable(context)
        assertFalse(ProductDetailDelivery.commitOriginalReceipt(context,session,RunOutbox.CURRENT to raw,receipt("19")))
        assertEquals(before,saved())
        pair("synthetic-pair-B")
        assertTrue(PhoneDiagnostics.paired(context))
        assertFalse(ProductDetailDelivery.commitOriginalReceipt(context,session,RunOutbox.CURRENT to raw,receipt("19")))
        assertEquals(before,saved())
    }

    @Test fun exactSentKeyAndTextCannotBeSubstitutedByMatchingIds() = instrumentation.runOnMainSync {
        val raw=original();seed(raw);pair()
        val session=requireNotNull(PhoneDiagnostics.reserveDetailSession(context))
        // Same IDs/revision, changed original: a fresh lookup would incorrectly acknowledge it.
        for(replacement in listOf(original("changed text"),original("newer revision",20))) {
            pref("morning_reader_v1").edit().putString(RunOutbox.CURRENT,replacement).commit()
            val before=saved()
            assertFalse(ProductDetailDelivery.commitOriginalReceipt(context,session,RunOutbox.CURRENT to raw,receipt("19")))
            assertEquals(before,saved())
        }
        // A newer run archived the sent CURRENT. Do not search and delete another key.
        pref("morning_reader_v1").edit().putString("saved_run_moved",raw).commit()
        val before=saved()
        assertFalse(ProductDetailDelivery.commitOriginalReceipt(context,session,RunOutbox.CURRENT to raw,receipt("19")))
        assertEquals(before,saved())
    }

    @Test fun exactOriginalCommitsAtomicallyAndBrowserTransferKeepsItsOwnPath() = instrumentation.runOnMainSync {
        val raw=original();seed(raw);pair()
        val session=requireNotNull(PhoneDiagnostics.reserveDetailSession(context))
        assertTrue(ProductDetailDelivery.commitOriginalReceipt(context,session,RunOutbox.CURRENT to raw,receipt("19")))
        val p=pref("morning_reader_v1")
        assertFalse(p.contains(RunOutbox.CURRENT))
        assertEquals(raw,p.getString(RunOutbox.RESUME,null))
        assertEquals("older original",p.getString("saved_run_other",null))
        assertEquals(batch,p.getString("lastDeliveredBatch",null))
        assertEquals(19,p.getInt("lastDeliveredRevision",0))
        assertEquals("older stream",pref("detail_delivery_status").getString("streamBatch",null))
        // Existing explicit browser callback is not made dependent on native pairing.
        seed(raw);PhoneDiagnostics.disable(context)
        assertTrue(MorningReadRun.acknowledge(context,batch,19))
        assertFalse(p.contains(RunOutbox.CURRENT))
        assertEquals(raw,p.getString(RunOutbox.RESUME,null))
    }

    @Test fun streamingReceiptNeedsSameRunSameSnapshotAndSamePairing() = instrumentation.runOnMainSync {
        val raw=original();seed(raw,running=true);pair()
        val session=requireNotNull(PhoneDiagnostics.reserveDetailSession(context))
        val snapshot=requireNotNull(MorningReadRun.streamSnapshot(context))
        val before=saved()
        // Replacement run with byte-identical content is still another in-process run.
        dataField.set(null,JSONObject(raw))
        assertFalse(ProductDetailDelivery.commitStreamReceipt(context,session,snapshot,receipt("19")))
        assertEquals(before,saved())
        dataField.set(null,snapshot.source)
        snapshot.source.put("synthetic","newer snapshot")
        assertFalse(ProductDetailDelivery.commitStreamReceipt(context,session,snapshot,receipt("19")))
        assertEquals(before,saved())
        seed(raw,running=true)
        val current=requireNotNull(MorningReadRun.streamSnapshot(context))
        pair("synthetic-pair-B")
        assertFalse(ProductDetailDelivery.commitStreamReceipt(context,session,current,receipt("19")))
        assertEquals(before,saved())
        val fresh=requireNotNull(PhoneDiagnostics.reserveDetailSession(context))
        val originals=pref("morning_reader_v1").all.toMap()
        assertTrue(ProductDetailDelivery.commitStreamReceipt(context,fresh,current,receipt("19")))
        assertEquals(batch,pref("detail_delivery_status").getString("streamBatch",null))
        assertEquals(19,pref("detail_delivery_status").getInt("streamRevision",0))
        assertEquals(originals,pref("morning_reader_v1").all.toMap())
    }
}
