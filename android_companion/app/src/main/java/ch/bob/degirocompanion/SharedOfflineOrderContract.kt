package ch.bob.degirocompanion

import java.nio.charset.StandardCharsets
import java.security.MessageDigest

/** Fixed offline fixture only: no broker, external view, account or authorization. */
internal object SharedOfflineOrderContract {
    const val KEY = "shared_offline_order_v1"
    const val HASH_KEY = "shared_offline_order_sha256"
    const val PREPARATION = "BOB_OFFLINE_V1|FIXTURE-LOCAL-BUDGET|EUR|BUY_PAPER|1|407|500|93|FEES_NOT_MODELED"
    private val outcomes = setOf("FILLED", "REJECTED", "CANCELLED", "UNKNOWN", "OPEN")
    fun digest(ascii: String): String {
        val hash = MessageDigest.getInstance("SHA-256").digest(ascii.toByteArray(StandardCharsets.US_ASCII))
        return buildString(64) {
            for (b in hash) {
                val v = b.toInt() and 255
                append("0123456789abcdef"[v ushr 4])
                append("0123456789abcdef"[v and 15])
            }
        }
    }

    fun review(preparation: String?, checksum: String?): Boolean =
        preparation == PREPARATION && checksum == digest(PREPARATION)

    fun proof(outcome: String?, verifiedLocalClick: Boolean): String {
        require(verifiedLocalClick && outcome != null && outcome in outcomes) { "Fixed offline observation only" }
        return "$PREPARATION|LOCAL_CLICK=1|OBSERVED_PAPER=$outcome|FILLED=${if (outcome == "FILLED") 1 else 0}|REAL_ORDERS=0"
    }

    fun verify(outcome: String?, receipt: String?, checksum: String?): Boolean =
        receipt != null && outcome != null && outcome in outcomes && proof(outcome, true) == receipt && digest(receipt) == checksum
}
