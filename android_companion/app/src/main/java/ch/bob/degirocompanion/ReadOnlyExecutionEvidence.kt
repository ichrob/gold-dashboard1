package ch.bob.degirocompanion

/** Classification of separately authorised, read-only evidence. No network or order actions. */
internal object ReadOnlyExecutionEvidence {
    enum class State { UNVERIFIED, STALE, OPEN, PARTIAL, FILLED, REJECTED, CANCELLED, PARTIAL_CANCELLED, UNKNOWN }
    enum class Source { AUTHORIZED_BROKER_CACHE, OWNER_VERIFIED_EXPORT }
    data class Key(val accountKey: String?, val orderId: String?, val isin: String?, val side: String?,
                   val quantity: Long, val currency: String?)
    data class Evidence(val key: Key?, val source: Source?, val sourceAtMs: Long, val status: String?,
                        val filled: Long, val executionAtMs: Long?, val provenanceVerified: Boolean)
    private fun validIsin(isin: String?): Boolean {
        if (isin == null || !isin.matches(Regex("[A-Z]{2}[A-Z0-9]{9}[0-9]"))) return false
        val digits = buildString {
            for (c in isin) if (c in 'A'..'Z') append(c - 'A' + 10) else append(c)
        }
        var total = 0
        for ((position, c) in digits.reversed().withIndex()) {
            val n = (c - '0') * if (position % 2 == 1) 2 else 1
            total += n / 10 + n % 10
        }
        return total % 10 == 0
    }
    @JvmStatic fun valid(k: Key?): Boolean = k != null && !k.accountKey.isNullOrBlank() &&
        !k.orderId.isNullOrBlank() && validIsin(k.isin) && (k.side == "BUY" || k.side == "SELL") &&
        k.quantity > 0 && k.currency?.matches(Regex("[A-Z]{3}")) == true
    @JvmStatic fun classify(expected: Key?, e: Evidence?, nowMs: Long, maxAgeMs: Long): State {
        if (expected == null || !valid(expected) || e == null || expected != e.key || e.source == null ||
            !e.provenanceVerified || e.sourceAtMs <= 0 || nowMs < e.sourceAtMs ||
            maxAgeMs !in 1L..300000L || e.filled !in 0L..expected.quantity || e.status == null) return State.UNVERIFIED
        if (nowMs - e.sourceAtMs > maxAgeMs) return State.STALE
        if (e.filled == 0L && e.executionAtMs != null) return State.UNVERIFIED
        if (e.filled > 0 && (e.executionAtMs == null || e.executionAtMs <= 0 || e.executionAtMs > e.sourceAtMs)) return State.UNVERIFIED
        return reportedState(e.status, e.filled, expected.quantity)
    }
    @JvmStatic fun reportedState(status: String?, f: Long, q: Long): State {
        if (status == null || q <= 0 || f !in 0L..q) return State.UNVERIFIED
        return when (status) {
            "PENDING", "ACCEPTED", "QUEUED", "CONTINGENT_ORDER", "ACTIVATED", "TRIGGERED" -> if (f == 0L) State.OPEN else State.UNVERIFIED
            "PARTIAL", "PARTIALLY_EXECUTED" -> if (f > 0 && f < q) State.PARTIAL else State.UNVERIFIED
            "EXECUTED" -> if (f == q) State.FILLED else State.UNVERIFIED
            "REJECTED" -> if (f == 0L) State.REJECTED else State.UNVERIFIED
            "CANCELED", "EXPIRED" -> if (f == 0L) State.CANCELLED else State.UNVERIFIED
            "PARTIAL_CANCELED" -> if (f > 0 && f < q) State.PARTIAL_CANCELLED else State.UNVERIFIED
            else -> State.UNKNOWN
        }
    }
}
