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
    private fun full()=original(current,now).put("listBatchId",older)
        .put("listSource","degiro-gold-search").put("revision",23).put("isins",JSONArray(ids))
        .put("requestedFields",JSONObject().apply { ids.forEach { put(it,JSONArray(listOf("Hebel"))) } })
        .put("results",JSONArray().apply {
            ids.forEach { put(JSONObject().put("isin",it).put("attempts",1).put("code","COMPLETE")
                .put("missingFields",JSONArray()).put("draft","ISIN: $it\nHebel (Anzeige ungeprüft): 5")) }
        }).apply {
            getJSONArray("events").getJSONObject(0).put("isin",ids.last()).put("attempt",1).put("code","COMPLETE")
        }
    @Test fun requireMatchingListAndTenCompleteRows() {
        fun cutoff(run:JSONObject)=MorningReadRun.completeCutoff(run.toString(),older,now)
        assertEquals(now,cutoff(full()))
        assertNull(MorningReadRun.completeCutoff(full().toString(),null,now))
        assertNull(MorningReadRun.completeCutoff(full().toString(),current,now))
        assertNull(MorningReadRun.completeCutoff(full().toString(),older,now-1))
        assertNull(cutoff(full().put("researchOnly",true)))
        assertNull(cutoff(full().apply { getJSONArray("results").remove(9) }))
        for((field,value) in listOf("code" to "PARTIAL","code" to "QUOTES_UNAVAILABLE",
            "isin" to ids.first(),"missingFields" to JSONArray(listOf("Hebel")),
            "draft" to "ISIN: ${ids.last()}\nHebel (Anzeige ungeprüft):  ")) {
            assertNull(cutoff(full().apply { getJSONArray("results").getJSONObject(9).put(field,value) }))
        }
    }
    @Test fun nineRowsNeedTheExactSyncedDetailPlan() {
        val run=full()
        run.getJSONArray("isins").remove(9)
        run.getJSONArray("results").remove(9)
        run.getJSONObject("requestedFields").remove(ids.last())
        run.getJSONArray("events").getJSONObject(0).put("isin",ids[8])
        val proof=JSONObject().put("batchId",older).put("ok",true)
            .put("import",JSONObject().put("batchId",older).put("stage","synced").put("count",10))
            .put("detailIsins",JSONArray(ids.take(9))).put("detailPlan",JSONArray().apply {
                ids.take(9).forEach { put(JSONObject().put("isin",it).put("missingFields",JSONArray(listOf("Hebel")))) }
            })
        fun eligible()=MorningReadRun.completeCutoff(run.toString(),older,now,proof.toString())
        assertNull(MorningReadRun.completeCutoff(run.toString(),older,now))
        assertEquals(now,eligible())
        proof.getJSONObject("import").put("count",9)
        assertNull(eligible())
        proof.getJSONObject("import").put("count",10)
        proof.getJSONArray("detailIsins").put(0,ids.last())
        assertNull(eligible())
        proof.getJSONArray("detailIsins").put(0,ids.first())
        proof.getJSONArray("detailPlan").getJSONObject(0).put("missingFields",JSONArray(listOf("Brief")))
        assertNull(eligible())
        proof.getJSONArray("detailPlan").getJSONObject(0).put("missingFields",JSONArray(listOf("Hebel")))
        run.getJSONArray("results").getJSONObject(8).put("code","PARTIAL")
        assertNull(eligible())
    }

    @Test fun labelledPairNeverUsesLastOrVolume() {
        fun read(s:String)=QuoteLayout.extract(listOf(QuoteLayout.Line(s,0,0,510,40)))
        val pair=read("Geldkurs CHF 1,23 | Briefkurs CHF 1,28")
        assertEquals("1,23",pair["Geld"])
        assertEquals("1,28",pair["Brief"])
        assertNull(read("Zuletzt CHF 1,23")["Brief"])
        assertNull(read("Geldvolumen 1,23 | Briefvolumen 1,28")["Geld"])
        assertNull(read("Geld 1,23 | Geld 1,25")["Brief"])
    }
}
