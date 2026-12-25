package ch.bob.degirocompanion

import org.junit.Test
import java.time.Instant
import ch.bob.degirocompanion.ReadOnlyExecutionEvidence.State
import ch.bob.degirocompanion.CachedOrderJournalAdapter.Retrieval

class OfflineOrderEvidenceTest {
    private val key = ReadOnlyExecutionEvidence.Key("a".repeat(24), "b".repeat(24), "ZZ0000000008", "BUY", 3L, "EUR")
    private val now = Instant.parse("2026-12-24T19:00:00Z").toEpochMilli()
    @Test fun fixedOcrMarkerMustMatchExactly() {
        val m = "Bob Test 353515"
        val yes = listOf(m, "Bob Test 35351 5", "Bob Test 3 5 3 5 1 5", " Bob Test 353\t515  ", "Klicken\nBob Test 35351 5\nSTOPP")
        val no = listOf("Bob Test 353514", "Bob Test 35351", "Bob Test 3535155", "Bob Test 353515x", "Bob Test 35351O", "Bob Test 35351\n5", "Bob Test 353515\nBob Test 333333", "Bob Test 353515\nBob Test 353515", "xBob Test 353515", "Bob Test 353-515")
        for (v in yes) check(WorkflowSelfTestActivity.matchesFixtureMarker(v,m))
        for (v in no) check(!WorkflowSelfTestActivity.matchesFixtureMarker(v,m))
        check(!WorkflowSelfTestActivity.matchesFixtureMarker(m,"Bob Test 353516"))
        check(!WorkflowSelfTestActivity.matchesFixtureMarker(m,"Bob Test 35351 5"))
    }
    @Test fun fixedTraceAndProof() {
        check(OfflineOrderTraceLab.run() == 18)
        check(OfflineOrderTraceLab.verified(OfflineOrderTraceLab.proof()))
        for (bad in listOf(null, "", "LOCAL_CLICK_OK", "FIXED_SYNTHETIC_TRACE_V1:17/18", "FIXED_SYNTHETIC_TRACE_V1:18/18:REAL", "FIXED_SYNTHETIC_TRACE_V0:18/18")) check(!OfflineOrderTraceLab.verified(bad))
        check(CachedOrderJournalAdapter.selfTest() == 8)
        check(CachedOrderJournalAdapter.verified(CachedOrderJournalAdapter.proof()))
        check(!CachedOrderJournalAdapter.verified(null))
        check(!CachedOrderJournalAdapter.verified("FIXED_CACHED_JOURNAL_V1:7/8"))
    }
    @Test fun executionStatesAndContradictions() {
        data class Case(val status: String, val filled: Long, val execution: Long?, val want: State,
                        val sourceAt: Long = 99000L, val provenance: Boolean = true, val k: ReadOnlyExecutionEvidence.Key = key)
        val cases = listOf(
            Case("ACCEPTED", 0, null, State.OPEN), Case("PARTIAL",1,98000,State.PARTIAL),
            Case("EXECUTED",3,98000,State.FILLED), Case("EXECUTED",1,98000,State.UNVERIFIED),
            Case("EXECUTED",3,null,State.UNVERIFIED), Case("EXECUTED",3,98000,State.UNVERIFIED,provenance=false),
            Case("EXECUTED",3,98000,State.UNVERIFIED,k=key.copy(accountKey="another-account")),
            Case("EXECUTED",3,102000,State.UNVERIFIED), Case("REJECTED",0,null,State.REJECTED),
            Case("CANCELED",0,null,State.CANCELLED), Case("PARTIAL_CANCELED",2,98000,State.PARTIAL_CANCELLED),
            Case("FAILED",0,null,State.UNKNOWN), Case("EXECUTED",4,98000,State.UNVERIFIED),
            Case("EXECUTED",3,100,State.STALE,sourceAt=1000), Case("EXECUTED",3,98000,State.UNVERIFIED,sourceAt=101000),
            Case("PARTIAL",0,null,State.UNVERIFIED),Case("ACCEPTED",0,98000,State.UNVERIFIED),
            Case("REJECTED",0,98000,State.UNVERIFIED), Case("CANCELED",0,98000,State.UNVERIFIED),
            Case("EXPIRED",0,0,State.UNVERIFIED)
        )
        val source = ReadOnlyExecutionEvidence.Source.AUTHORIZED_BROKER_CACHE
        for ((i,c) in cases.withIndex()) {
            val e = ReadOnlyExecutionEvidence.Evidence(c.k,source,c.sourceAt,c.status,c.filled,c.execution,c.provenance)
            val actual = ReadOnlyExecutionEvidence.classify(key,e,100000,10000)
            check(actual == c.want) { "case $i: $actual != ${c.want}" }
        }
        check(ReadOnlyExecutionEvidence.classify(key,null,100000,10000) == State.UNVERIFIED)
        val badKey = key.copy(isin="ZZ0000000004")
        val e = ReadOnlyExecutionEvidence.Evidence(badKey,source,99000,"EXECUTED",3,98000,true)
        check(ReadOnlyExecutionEvidence.classify(badKey,e,100000,10000) == State.UNVERIFIED)
    }
    private class Fixture {
        val row = mutableMapOf<String,Any?>("key" to "b".repeat(24), "isin" to "ZZ0000000008", "type" to "BUY", "currency" to "EUR",
            "placedQuantity" to "3.0", "quantity" to "3", "status" to "EXECUTED", "executedAt" to "2026-12-24T18:59:00Z")
        val orders = mutableMapOf<String,Any?>("code" to "READ_OK", "checkedAt" to "2026-12-24T18:59:30Z", "conflictingOrderIdentifiers" to 0, "rows" to listOf(row))
        val account = mapOf("accountKey" to "a".repeat(24), "journal" to mapOf("orders" to orders))
        val snapshot = mutableMapOf<String,Any?>("completeConnections" to true, "accounts" to listOf(account))
        val root = mutableMapOf<String,Any?>("readOnly" to true, "realOrders" to false, "provider" to "SnapTrade Personal", "code" to "READ_OK", "snapshot" to snapshot)
        var authorized = true
        fun open() { row["quantity"] = "0"; row["executedAt"] = null; row["status"] = "ACCEPTED" }
    }
    @Test fun cachedStatusAndCompleteness() {
        for (i in 0..32) {
            val f=Fixture(); var retrieval=Retrieval.RECENT_CACHE; var reported=State.FILLED
            fun blocked(r: Retrieval) { retrieval=r; reported=State.UNVERIFIED }
            when(i) {
                0 -> Unit
                1 -> { f.row["quantity"]="1"; f.row["status"]="PARTIAL"; reported=State.PARTIAL }
                2 -> { f.open(); reported=State.OPEN }
                3 -> { f.open(); f.row["status"]="REJECTED"; reported=State.REJECTED }
                4 -> { f.row["quantity"]="2"; f.row["status"]="PARTIAL_CANCELED"; reported=State.PARTIAL_CANCELLED }
                5 -> { f.orders["checkedAt"]="2026-12-24T18:00:00Z"; f.row["executedAt"]="2026-12-24T17:59:00Z"; retrieval=Retrieval.STALE_CACHE }
                6 -> { f.authorized=false; blocked(Retrieval.UNAVAILABLE) }
                7 -> { f.root["realOrders"]=true; blocked(Retrieval.UNAVAILABLE) }
                8 -> { f.root["code"]="UNAVAILABLE"; blocked(Retrieval.UNAVAILABLE) }
                9 -> { f.snapshot["completeConnections"]=false; blocked(Retrieval.UNAVAILABLE) }
                10 -> { f.orders["code"]="UNAVAILABLE"; blocked(Retrieval.UNAVAILABLE) }
                11 -> { f.orders["rows"]=emptyList<Any>(); blocked(Retrieval.MISSING) }
                12 -> { f.orders["rows"]=listOf(f.row,f.row); blocked(Retrieval.AMBIGUOUS) }
                13 -> { f.orders["conflictingOrderIdentifiers"]=1; blocked(Retrieval.AMBIGUOUS) }
                14 -> { f.orders.remove("conflictingOrderIdentifiers"); blocked(Retrieval.INVALID) }
                15 -> { f.row["currency"]="CHF"; blocked(Retrieval.INVALID) }
                16 -> { f.row["type"]="SELL"; blocked(Retrieval.INVALID) }
                17 -> { f.row["quantity"]="2"; blocked(Retrieval.INVALID) }
                18 -> { f.row["quantity"]="4"; blocked(Retrieval.INVALID) }
                19 -> { f.row["quantity"]="2.5"; blocked(Retrieval.INVALID) }
                20 -> { f.row["executedAt"]=null; f.row["date"]="2026-12-24T18:59:00Z"; blocked(Retrieval.INVALID) }
                21 -> { f.row["executedAt"]="2026-12-24"; blocked(Retrieval.INVALID) }
                22 -> { f.orders["checkedAt"]="2026-12-24T19:01:00Z"; blocked(Retrieval.INVALID) }
                23 -> { f.row["executedAt"]="2026-12-24T18:59:45Z"; blocked(Retrieval.INVALID) }
                24 -> { f.snapshot["accounts"]=listOf(f.account,f.account); blocked(Retrieval.AMBIGUOUS) }
                25 -> { f.row["key"]="c".repeat(24); blocked(Retrieval.MISSING) }
                26 -> { f.row["status"]="FAILED"; reported=State.UNKNOWN }
                27 -> { f.open(); f.row["executedAt"]="2026-12-24T18:59:00Z"; blocked(Retrieval.INVALID) }
                28 -> { f.open(); f.row["executedAt"]="malformed"; blocked(Retrieval.INVALID) }
                29 -> { f.open(); f.row["status"]="REJECTED"; f.row["executedAt"]="2026-12-24T18:59:00Z"; blocked(Retrieval.INVALID) }
                30 -> { f.open(); f.row["status"]="CANCELED"; f.row["executedAt"]="2026-12-24T18:59:00Z"; blocked(Retrieval.INVALID) }
                31 -> { f.open(); f.row.remove("executedAt"); reported=State.OPEN }
                32 -> { f.open(); f.row["executedAt"]=0; blocked(Retrieval.INVALID) }
            }
            val result=CachedOrderJournalAdapter.evaluate(f.root,key,now,600000,f.authorized)
            check(result.retrieval==retrieval && result.reportedState==reported && !result.liveVerified) { "cache case $i" }
        }
    }
}
