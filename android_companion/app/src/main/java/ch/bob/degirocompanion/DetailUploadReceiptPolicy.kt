package ch.bob.degirocompanion

import org.json.JSONObject

/** Exact receipt for a previously uploaded run, not a quote or trade approval.
 * JSONObject's optBoolean/optInt coerce strings and truncate decimal numbers;
 * those conversions must never authorize removal of an original report.
 */
internal object DetailUploadReceiptPolicy {
    private val batch = Regex("[a-f0-9]{32}")

    fun confirms(response: JSONObject, expectedBatch: String, expectedRevision: Int): Boolean {
        if (!batch.matches(expectedBatch) || expectedRevision !in 1..10000) return false
        if (response.opt("ok") != true || response.opt("saved") != true) return false
        if ((response.opt("batchId") as? String) != expectedBatch) return false
        // Android and the JVM JSON parser may represent a JSON integer as Int
        // or Long. Check the value before any narrowing; all other types fail.
        val revision = when (val raw = response.opt("revision")) {
            is Int -> raw.toLong()
            is Long -> raw
            else -> return false
        }
        return revision in 1L..10000L && revision == expectedRevision.toLong()
    }
}
