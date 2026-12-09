package ch.bob.degirocompanion

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class DetailUploadReceiptPolicyTest {
    private val batch = "a".repeat(32)
    private val revision = 19
    private fun receipt() = JSONObject()
        .put("ok", true).put("saved", true).put("batchId", batch).put("revision", revision)
    private fun confirmed(value: JSONObject) = DetailUploadReceiptPolicy.confirms(value, batch, revision)

    @Test fun coercedLegacyReceiptIsNotAnExactAcknowledgement() {
        val response = JSONObject("""{"ok":"true","saved":"true","batchId":"$batch","revision":19.9}""")
        // Reproduce the former acceptance path using the actual JSON library.
        assertTrue(response.optBoolean("ok") && response.optBoolean("saved") &&
            response.optString("batchId") == batch && response.optInt("revision") == revision)
        assertFalse(confirmed(response))
    }

    @Test fun exactIntegerReceiptsIncludingDuplicatesAreAccepted() {
        for (value in listOf(1, revision, 10000)) {
            for (number in listOf<Any>(value, value.toLong())) {
                val response = receipt().put("revision", number).put("duplicate", true)
                assertTrue(DetailUploadReceiptPolicy.confirms(response, batch, value))
            }
        }
        assertTrue(confirmed(JSONObject("""{"ok":true,"saved":true,"batchId":"$batch","revision":19}""")))
    }

    @Test fun booleansAndBatchIdentityHaveExactTypes() {
        for (key in listOf("ok", "saved")) {
            for (value in listOf<Any>("true", "TRUE", "false", false, 1, 1L, JSONObject.NULL)) {
                assertFalse("$key / $value", confirmed(receipt().put(key, value)))
            }
            assertFalse(confirmed(receipt().apply { remove(key) }))
        }
        for (value in listOf<Any>(false, 123, 123L, JSONObject.NULL, "", "b".repeat(32), batch.uppercase())) {
            assertFalse(confirmed(receipt().put("batchId", value)))
        }
        assertFalse(confirmed(receipt().apply { remove("batchId") }))
    }

    @Test fun fractionalStringOverflowMissingAndMismatchedRevisionsAreRejected() {
        val invalid = listOf<Any>(19.0, 19.9, 19.0f, "19", "19.0", "19e0", true,
            JSONObject.NULL, -1, 0, 18, 20, 10001, 4294967315L, Long.MAX_VALUE)
        for (value in invalid) assertFalse("revision / $value", confirmed(receipt().put("revision", value)))
        assertFalse(confirmed(receipt().apply { remove("revision") }))
        // Keep the wire spelling: serializing a decimal value can erase its .0.
        for (literal in listOf("19.0", "19.9", "19e0", "4294967315", "999999999999999999999999")) {
            assertFalse(literal, confirmed(JSONObject("""{"ok":true,"saved":true,"batchId":"$batch","revision":$literal}""")))
        }
    }

    @Test fun invalidExpectedIdentityCannotConfirmAnyReceipt() {
        for (expected in listOf("", "bad", batch.uppercase(), batch + "a")) {
            assertFalse(DetailUploadReceiptPolicy.confirms(receipt().put("batchId", expected), expected, revision))
        }
        for (expected in listOf(Int.MIN_VALUE, -1, 0, 10001, Int.MAX_VALUE)) {
            assertFalse(DetailUploadReceiptPolicy.confirms(receipt().put("revision", expected), batch, expected))
        }
    }

    @Test fun invalidReceiptsCannotAdvanceOriginalAcknowledgementOrResumeCheckpoint() {
        val original = mapOf(RunOutbox.CURRENT to "original revision 19",
            RunOutbox.RESUME to "earlier checkpoint", "saved_run_1" to "older original")
        for (response in listOf(receipt().put("saved", "true"), receipt().put("revision", 19.9),
            receipt().put("revision", 4294967315L), receipt().put("batchId", "b".repeat(32)))) {
            val before = response.toString()
            val after = if (confirmed(response))
                RunOutbox.acknowledge(original, RunOutbox.CURRENT, original.getValue(RunOutbox.CURRENT), false)
                else original
            assertSame(original, after)
            assertFalse(RunOutbox.currentConfirmed(after!!))
            assertEquals("earlier checkpoint", RunOutbox.resumable(after - RunOutbox.CURRENT))
            assertEquals(before, response.toString())
        }
        assertTrue(confirmed(receipt()))
        val after = RunOutbox.acknowledge(original, RunOutbox.CURRENT, original.getValue(RunOutbox.CURRENT), false)!!
        assertTrue(RunOutbox.currentConfirmed(after))
        assertEquals("original revision 19", after[RunOutbox.RESUME])
        assertEquals("older original", after["saved_run_1"])
    }
}
