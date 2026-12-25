package ch.bob.degirocompanion

import java.math.BigDecimal
import java.time.OffsetDateTime

/** Existing authorised cache only. Retrieval time is never a broker event/source timestamp. */
internal object CachedOrderJournalAdapter {
    enum class Retrieval { UNAVAILABLE, MISSING, AMBIGUOUS, INVALID, STALE_CACHE, RECENT_CACHE }
    class Result(@JvmField val retrieval: Retrieval, @JvmField val reportedState: ReadOnlyExecutionEvidence.State,
                 @JvmField val retrievedAtMs: Long?, @JvmField val reportedExecutionAtMs: Long?) {
        @JvmField val liveVerified = false
    }
    private val unverified = ReadOnlyExecutionEvidence.State.UNVERIFIED
    private fun key(s: String?) = s?.matches(Regex("[a-f0-9]{24}")) == true
    private fun whole(o: Any?): Long? {
        if (o !is Number && o !is String) return null
        val s = o.toString()
        if (s.length > 40 || !s.matches(Regex("[0-9]+(\\.[0-9]+)?"))) return null
        return try { BigDecimal(s).longValueExact() } catch (_: RuntimeException) { null }
    }
    private fun stamp(o: Any?): Long? {
        if (o !is String || o.length > 40) return null
        return try { OffsetDateTime.parse(o).toInstant().toEpochMilli() } catch (_: RuntimeException) { null }
    }
    private fun blocked(r: Retrieval, at: Long? = null) = Result(r, unverified, at, null)
    /** Caller must supply the existing authorised reader's provenance; never an imported/user-controlled flag. */
    @JvmStatic fun evaluate(root: Map<*, *>?, expected: ReadOnlyExecutionEvidence.Key?, nowMs: Long,
                            maxRetrievalAgeMs: Long, authorizedSnapshot: Boolean): Result {
        if (!authorizedSnapshot || root == null || root["readOnly"] != true || root["realOrders"] != false ||
            root["provider"] != "SnapTrade Personal" || root["code"] != "READ_OK") return blocked(Retrieval.UNAVAILABLE)
        if (expected == null || !ReadOnlyExecutionEvidence.valid(expected) || !key(expected.accountKey) ||
            !key(expected.orderId) || nowMs <= 0 || maxRetrievalAgeMs !in 1L..600000L) return blocked(Retrieval.INVALID)
        val snapshot = root["snapshot"] as? Map<*, *> ?: return blocked(Retrieval.UNAVAILABLE)
        if (snapshot["completeConnections"] != true) return blocked(Retrieval.UNAVAILABLE)
        val accounts = snapshot["accounts"] as? List<*> ?: return blocked(Retrieval.INVALID)
        if (accounts.size > 100) return blocked(Retrieval.INVALID)
        var account: Map<*, *>? = null
        for (a in accounts) {
            val m = a as? Map<*, *> ?: return blocked(Retrieval.INVALID)
            if (expected.accountKey == m["accountKey"]) {
                if (account != null) return blocked(Retrieval.AMBIGUOUS)
                account = m
            }
        }
        if (account == null) return blocked(Retrieval.MISSING)
        val journal = account["journal"] as? Map<*, *>
        val orders = journal?.get("orders") as? Map<*, *> ?: return blocked(Retrieval.UNAVAILABLE)
        if (orders["code"] != "READ_OK") return blocked(Retrieval.UNAVAILABLE)
        val checked = stamp(orders["checkedAt"]) ?: return blocked(Retrieval.INVALID)
        if (checked <= 0 || checked > nowMs) return blocked(Retrieval.INVALID)
        val conflicts = whole(orders["conflictingOrderIdentifiers"]) ?: return blocked(Retrieval.INVALID, checked)
        if (conflicts != 0L) return blocked(Retrieval.AMBIGUOUS, checked)
        val rows = orders["rows"] as? List<*> ?: return blocked(Retrieval.INVALID, checked)
        if (rows.size > 10000) return blocked(Retrieval.INVALID, checked)
        var matched: Map<*, *>? = null
        for (r in rows) {
            val m = r as? Map<*, *> ?: return blocked(Retrieval.INVALID, checked)
            if (expected.orderId == m["key"]) {
                if (matched != null) return blocked(Retrieval.AMBIGUOUS, checked)
                matched = m
            }
        }
        // Missing data in a finite window never proves rejection or cancellation.
        if (matched == null) return blocked(Retrieval.MISSING, checked)
        if (expected.isin != matched["isin"] || expected.side != matched["type"] ||
            expected.currency != matched["currency"]) return blocked(Retrieval.INVALID, checked)
        val placed = whole(matched["placedQuantity"]) ?: return blocked(Retrieval.INVALID, checked)
        val filled = whole(matched["quantity"]) ?: return blocked(Retrieval.INVALID, checked)
        if (placed != expected.quantity || filled > placed) return blocked(Retrieval.INVALID, checked)
        val executionRaw = matched["executedAt"]
        if (filled == 0L && executionRaw != null) return blocked(Retrieval.INVALID, checked)
        val execution = stamp(executionRaw)
        if (filled > 0 && (execution == null || execution <= 0 || execution > checked)) return blocked(Retrieval.INVALID, checked)
        val status = matched["status"] as? String ?: return blocked(Retrieval.INVALID, checked)
        val state = ReadOnlyExecutionEvidence.reportedState(status, filled, placed)
        if (state == unverified) return blocked(Retrieval.INVALID, checked)
        val retrieval = if (nowMs - checked > maxRetrievalAgeMs) Retrieval.STALE_CACHE else Retrieval.RECENT_CACHE
        return Result(retrieval, state, checked, if (filled > 0) execution else null)
    }
    const val PROOF_KEY = "offline_cache_adapter_proof"
    const val SELF_TEST_TOTAL = 8
    private fun fixtureCase(n: Int): Boolean {
        val accountKey = "a".repeat(24); val orderKey = "b".repeat(24); val isin = "ZZ0000000008"
        val now = OffsetDateTime.parse("2026-12-24T19:00:00Z").toInstant().toEpochMilli()
        val row = mutableMapOf<String, Any?>("key" to orderKey, "isin" to isin, "type" to "BUY", "currency" to "EUR",
            "placedQuantity" to "3", "quantity" to "3", "status" to "EXECUTED", "executedAt" to "2026-12-24T18:59:00Z")
        val orders = mutableMapOf<String, Any?>("code" to "READ_OK", "checkedAt" to "2026-12-24T18:59:30Z",
            "conflictingOrderIdentifiers" to 0, "rows" to listOf(row))
        val account = mapOf("accountKey" to accountKey, "journal" to mapOf("orders" to orders))
        val snapshot = mapOf("completeConnections" to true, "accounts" to listOf(account))
        val root = mapOf("readOnly" to true, "realOrders" to false, "provider" to "SnapTrade Personal", "code" to "READ_OK", "snapshot" to snapshot)
        var authorized = true
        var wanted = Retrieval.RECENT_CACHE
        var state = ReadOnlyExecutionEvidence.State.FILLED
        when (n) {
            0 -> Unit
            1 -> { row["quantity"] = "0"; row["status"] = "ACCEPTED"; row.remove("executedAt"); state = ReadOnlyExecutionEvidence.State.OPEN }
            2 -> { row["quantity"] = "1"; row["status"] = "PARTIAL"; state = ReadOnlyExecutionEvidence.State.PARTIAL }
            3 -> { orders["checkedAt"] = "2026-12-24T18:00:00Z"; row["executedAt"] = "2026-12-24T17:59:00Z"; wanted = Retrieval.STALE_CACHE }
            4 -> { authorized = false; wanted = Retrieval.UNAVAILABLE; state = unverified }
            5 -> { orders["rows"] = emptyList<Any>(); wanted = Retrieval.MISSING; state = unverified }
            6 -> { row.remove("executedAt"); wanted = Retrieval.INVALID; state = unverified }
            7 -> { orders["conflictingOrderIdentifiers"] = 1; wanted = Retrieval.AMBIGUOUS; state = unverified }
            else -> return false
        }
        val result = evaluate(root, ReadOnlyExecutionEvidence.Key(accountKey, orderKey, isin, "BUY", 3L, "EUR"), now, 600000L, authorized)
        return result.retrieval == wanted && result.reportedState == state && !result.liveVerified
    }
    @JvmStatic fun selfTest() = (0 until SELF_TEST_TOTAL).count(::fixtureCase)
    @JvmStatic fun proof() = "FIXED_CACHED_JOURNAL_V1:${selfTest()}/$SELF_TEST_TOTAL"
    @JvmStatic fun verified(proof: String?) = selfTest() == SELF_TEST_TOTAL && proof == "FIXED_CACHED_JOURNAL_V1:$SELF_TEST_TOTAL/$SELF_TEST_TOTAL"
}
