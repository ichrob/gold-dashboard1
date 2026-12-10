package ch.bob.degirocompanion

import org.json.JSONObject
import org.json.JSONArray
import org.junit.Assert.*
import org.junit.Test

class DetailRunPreflightPlanTest {
    private val isin = "DE000FE2JJ20"
    private fun run() = JSONObject().put("batchId", "a".repeat(32)).put("revision", 1)
        .put("isins", JSONArray().put(isin)).put("events", JSONArray()).put("results", JSONArray())

    @Test fun legacyAndExactPlansRemainEligible() {
        assertTrue(DetailRunPreflight.accepts(run()))
        assertTrue(DetailRunPreflight.accepts(run().put("requestedFields",
            JSONObject().put(isin, JSONArray().put("Geld").put("Brief")))))
    }
    @Test fun invalidPlansStayOnDevice() {
        for (fields in listOf(JSONArray(), JSONArray().put(1), JSONArray().put("size"),
                              JSONArray().put("Geld").put("Geld"))) {
            assertFalse(DetailRunPreflight.accepts(run().put("requestedFields", JSONObject().put(isin, fields))))
        }
        for (plan in listOf(JSONObject(), JSONObject().put("wrong", JSONArray().put("Geld")),
                            JSONObject().put(isin, "Geld"), JSONArray())) {
            assertFalse(DetailRunPreflight.accepts(run().put("requestedFields", plan)))
        }
    }
}
