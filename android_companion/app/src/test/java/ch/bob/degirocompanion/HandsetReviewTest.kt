package ch.bob.degirocompanion

import org.json.JSONObject
import org.json.JSONArray
import org.junit.Assert.*
import org.junit.Test
import java.time.Instant

class HandsetReviewTest {
    private val now=Instant.parse("2026-01-12T10:00:00Z").toEpochMilli()
    private val current="a".repeat(32)
    private val older="c".repeat(32)
    private val ids=(1..10).map { n ->
        val prefix="DE000XX"+n.toString().padStart(4,'0')
        (0..9).map { prefix+it }.single { SeriesEvidence.validIsin(it) }
    }
    private fun original(id:String,at:Long,last:Long=at)=JSONObject().put("batchId",id)
        .put("listUploadedAt",Instant.ofEpochMilli(at).toString())
        .put("events",JSONArray().put(JSONObject().put("at",Instant.ofEpochMilli(last).toString())))
    private fun preview()=original(current,now+1000)
        .put("revision",12).put("researchOnly",true).put("listSource","unverified-local-gold-preview")
        .put("events",JSONArray()).put("isins",JSONArray(ids)).put("results",JSONArray().apply {
            ids.forEach { put(JSONObject().put("isin",it).put("attempts",1).put("code","PARTIAL").put("draft","ISIN: "+it)) }
        })
    private fun both(raw:String)=mapOf(RunOutbox.CURRENT to raw,RunOutbox.RESUME to raw)
    @Test fun requiresExactCompletedLocalPreview() {
        val saved=both(preview().toString())
        assertTrue(MorningReadRun.completedPreview(saved,now,ids))
        assertFalse(MorningReadRun.completedPreview(saved,now,ids.drop(1)))
        assertFalse(MorningReadRun.completedPreview(saved,now-900001,ids))
        assertFalse(MorningReadRun.completedPreview(saved-RunOutbox.RESUME,now,ids))
        assertFalse(MorningReadRun.completedPreview(both(preview().put("results",JSONArray()).toString()),now,ids))
        assertFalse(MorningReadRun.completedPreview(both(preview().put("listBatchId",older).toString()),now,ids))
        assertFalse(MorningReadRun.deliveryCounts(saved).getBoolean("currentConfirmed"))
    }
    @Test fun retainCurrentCheckpointUnclearAndNewerRecords() {
        val p=RunOutbox.PREFIX
        val records=both(preview().toString())+mapOf(
            p+"ok" to original(older,now-90000).toString(),
            p+"late" to original(older,now-90000,now).toString(),
            p+"missing" to "{}",
            p+"broken" to "{",
            p+"same" to original(current,now-90000).toString(),
            p+"future" to original(older,now+1).toString(),
            "metadata" to original(older,now-1000).toString())
        assertEquals(setOf(p+"ok"),MorningReadRun.olderKeys(records,now))
        assertTrue(MorningReadRun.olderKeys(records-RunOutbox.CURRENT-RunOutbox.RESUME,now).isEmpty())
    }
}
