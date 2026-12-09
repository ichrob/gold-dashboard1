package ch.bob.degirocompanion

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.io.File

/** The server and Android read this single checked-in contract fixture unchanged. */
internal object OwnerProductEvidenceFixtures {
    fun cases(): JSONArray {
        val root = requireNotNull(System.getProperty("bob.repoRoot")) { "Missing explicit fixture repository root" }
        val fixture = JSONObject(File(root, "testdata/owner_product_evidence_v1.json").readText(Charsets.UTF_8))
        check(fixture.getInt("fixtureVersion") == 1 && fixture.getString("contract") == "ownerProductEvidence/v1" && fixture.getBoolean("synthetic"))
        return fixture.getJSONArray("cases")
    }
    fun projection(name: String = "observed_without_blockades"): JSONObject {
        val values = cases()
        return (0 until values.length()).map { values.getJSONObject(it) }.first { it.getString("id") == name }
            .getJSONObject("ownerProductEvidence")
    }
}

class OwnerProductEvidenceTest {
    private val report = "a".repeat(32)
    private val other = "b".repeat(32)
    private val process = "c".repeat(32)
    private val at = 1796817600000L
    private fun clock(delta: Long = 0) = OwnerProductEvidence.Clock(at + delta, 1000L + delta, 7, process)
    private fun wire() = OwnerProductEvidenceFixtures.projection()
    private fun accept(value: Any? = wire(), now: OwnerProductEvidence.Clock = clock()) =
        requireNotNull(OwnerProductEvidence.acknowledge(true, report, report, report, true, true, value, now))

    @Test fun unchangedSharedWireFixtureHasExactlyTheExpectedDecisions() {
        val cases = OwnerProductEvidenceFixtures.cases()
        assertEquals(9, cases.length())
        for (index in 0 until cases.length()) {
            val case = cases.getJSONObject(index)
            // Pass the actual parsed value, not a toString/reparse that can turn 1.0 into 1.
            val decoded = OwnerProductEvidence.decode(case.get("ownerProductEvidence"))
            assertEquals(case.getString("id"), case.getBoolean("expectedValid"), decoded != null)
            if (decoded != null) {
                assertEquals(decoded, OwnerProductEvidence.decode(OwnerProductEvidence.encode(decoded)))
                assertTrue(OwnerProductEvidence.encode(decoded).toString().toByteArray(Charsets.UTF_8).size <= 3072)
            }
        }
    }

    @Test fun strictFieldsTypesCountsAndUniqueCodesFailClosed() {
        val invalid = mutableListOf<JSONObject>()
        invalid += wire().put("schemaVersion", 1.0)
        invalid += wire().put("readOnly", "true")
        invalid += wire().put("tradeApproved", 0)
        invalid += wire().also { it.getJSONObject("limits").put("quoteMaxAgeMs", true) }
        invalid += wire().also { it.getJSONObject("limits").put("barrierMaxAgeMs", 86400001) }
        invalid += wire().also { it.getJSONObject("limits").put("reportMaxAgeMs", 0) }
        invalid += wire().also { it.getJSONObject("limits").put("unexpected", "private") }
        invalid += wire().also { it.getJSONObject("observation").remove("auditAt") }
        invalid += wire().also { it.getJSONObject("observation").put("auditAt", JSONObject.NULL) }
        invalid += wire().also { it.getJSONObject("observation").put("total", 13) }
        invalid += wire().also { it.getJSONObject("observation").put("blocked", 4) }
        invalid += wire().also { it.getJSONObject("observation").put("blocked", 1) }
        invalid += wire().also { it.getJSONObject("observation").put("reason", "not-observed") }
        for (array in listOf(
            JSONArray().put(JSONObject().put("code", "quote").put("count", 1)).put(JSONObject().put("code", "quote").put("count", 1)),
            JSONArray().put(JSONObject().put("code", "quote").put("count", 2)),
            JSONArray().put(JSONObject().put("code", "quote").put("count", 1).put("private", "value")))) {
            invalid += wire().also { it.getJSONObject("observation").put("blocked", 1).put("codes", array) }
        }
        for (value in invalid) assertNull(OwnerProductEvidence.decode(value))
        val minimum = wire().also { it.getJSONObject("limits").put("quoteMaxAgeMs", 1).put("reportMaxAgeMs", 1) }
        assertEquals(1L, requireNotNull(OwnerProductEvidence.decode(minimum)).limits.quoteMaxAgeMs)
        val maximum = wire().also { it.getJSONObject("limits").put("barrierMaxAgeMs", 86400000) }
        assertEquals(86400000L, requireNotNull(OwnerProductEvidence.decode(maximum)).limits.barrierMaxAgeMs)
        val unordered = wire().also { it.getJSONObject("observation").put("blocked", 1).put("codes",
            JSONArray().put(JSONObject().put("code", "quote").put("count", 1)).put(JSONObject().put("code", "ko").put("count", 1))) }
        assertEquals(listOf("ko", "quote"), requireNotNull(OwnerProductEvidence.decode(unordered)).observation.codes.map { it.code })
    }

    @Test fun onlyAnExactCurrentReceiptOfTheSamePairingCanReplaceTheCache() {
        fun ack(same: Boolean = true, sent: String = report, current: String? = report,
                received: Any? = report, ok: Any? = true, saved: Any? = true) =
            OwnerProductEvidence.acknowledge(same, sent, current, received, ok, saved, wire(), clock())
        assertNotNull(ack())
        assertNull(ack(same = false))
        assertNull(ack(current = other))
        assertNull(ack(current = null))
        assertNull(ack(received = other))
        assertNull(ack(sent = "bad", current = "bad", received = "bad"))
        for (wrong in listOf(null, false, "true", 1)) {
            assertNull(ack(ok = wrong)); assertNull(ack(saved = wrong))
        }
        // A stale response must not even erase the current cache because its projection is missing.
        assertNull(OwnerProductEvidence.acknowledge(true, report, other, report, true, true, null, clock()))
    }

    @Test fun missingOrInvalidEvidenceOnAMatchingReceiptErasesEarlierValuesAndLimits() {
        val old = accept()
        assertNotNull(old.evidence)
        for (bad in listOf(null, JSONObject.NULL, "private raw response", wire().put("secret", "private"))) {
            val replacement = accept(bad)
            assertNull(replacement.evidence)
            assertNull(replacement.received)
            val stored = OwnerProductEvidence.store(replacement)
            assertFalse(stored.contains("2026-12-09"))
            assertFalse(stored.contains("90000"))
            assertFalse(stored.contains("private"))
            assertEquals(replacement, OwnerProductEvidence.restore(stored))
        }
    }

    @Test fun auditAgeBoundaryIsInclusiveAndThenIrreversiblyStale() {
        val original = accept()
        for (age in listOf(179999L, 180000L)) assertNull(OwnerProductEvidence.advance(original, clock(age)).unavailable)
        val stale = OwnerProductEvidence.advance(original, clock(180001L))
        assertEquals("source-stale", stale.unavailable)
        assertEquals(original.evidence, stale.evidence)
        assertEquals(stale, OwnerProductEvidence.advance(stale, clock(10000L)))
    }

    @Test fun wallClockRollbackCannotReviveAMonotonicallyExpiredObservation() {
        val original = accept()
        val rolledBack = clock(5000L).copy(elapsedMs = 181001L)
        val expired = OwnerProductEvidence.advance(original, rolledBack)
        assertEquals("source-stale", expired.unavailable)
        assertEquals(expired, OwnerProductEvidence.advance(expired, clock(1000L)))
        val forwardJump = OwnerProductEvidence.advance(original, clock(0).copy(wallMs = at + 180001L))
        assertEquals("source-stale", forwardJump.unavailable)
        assertEquals(forwardJump, OwnerProductEvidence.advance(forwardJump, clock(1000L)))
        // Reopening after process loss uses a different private process marker, not a renewed source clock.
        val restored = requireNotNull(OwnerProductEvidence.restore(OwnerProductEvidence.store(original)))
        val restarted = OwnerProductEvidence.advance(restored, clock(1000L).copy(process = other))
        assertEquals("local-time-unavailable", restarted.unavailable)
        assertEquals(original.evidence!!.limits, restarted.evidence!!.limits)
    }

    @Test fun futureSourcesAndUnknownOrChangedClockBasesRemainUnavailable() {
        val futureAudit = accept(now = clock(-1))
        assertEquals("source-future", futureAudit.unavailable)
        assertEquals(futureAudit, OwnerProductEvidence.advance(futureAudit, clock(1000L)))
        val futureList = wire().also { it.getJSONObject("observation").put("listAt", "2026-12-09T12:00:01Z") }
        assertEquals("source-future", accept(futureList).unavailable)
        val original = accept()
        for (now in listOf(clock().copy(boot = null), clock().copy(boot = 8), clock().copy(process = other),
                           clock().copy(elapsedMs = 999L), clock().copy(wallMs = at - 1))) {
            assertEquals("local-time-unavailable", OwnerProductEvidence.advance(original, now).unavailable)
        }
        assertEquals("local-time-unavailable", accept(now = clock().copy(boot = null)).unavailable)
    }

    @Test fun serverUnavailableNeverBecomesObservedButItsActualLimitsRemainKnown() {
        val value = OwnerProductEvidenceFixtures.projection("unavailable_with_original_limits")
        value.getJSONObject("limits").put("quoteMaxAgeMs", 1234).put("barrierMaxAgeMs", 5678).put("reportMaxAgeMs", 9012)
        val original = accept(value)
        assertEquals("unavailable", original.evidence!!.observation.state)
        assertEquals(1234L, original.evidence!!.limits.quoteMaxAgeMs)
        assertEquals(original, OwnerProductEvidence.advance(original, clock(0).copy(boot = null, process = other)))
        assertEquals(original, OwnerProductEvidence.restore(OwnerProductEvidence.store(original)))
    }

    @Test fun originalZoneAndFractionsArePreservedAndMalformedTimesRejected() {
        val originalTime = "2026-12-09T13:00:00.123456789+01:00"
        val value = wire().also { it.getJSONObject("observation").put("auditAt", originalTime) }
        val decoded = requireNotNull(OwnerProductEvidence.decode(value))
        assertEquals(at + 123L, requireNotNull(OwnerProductEvidence.timestampMillis(originalTime)))
        assertEquals(originalTime, OwnerProductEvidence.encode(decoded).getJSONObject("observation").getString("auditAt"))
        for (bad in listOf("2026-12-09", "2026-12-09T12:00:00", "2026-12-09T12:00Z", "2026-02-30T12:00:00Z",
                           "2026-12-09T12:00:00+24:00", "2026-12-09T12:00:60Z", "2026-12-09t12:00:00z",
                           "2026-12-09T12:00:00.1234567890Z", "x".repeat(4000), "é".repeat(2000))) {
            assertNull(OwnerProductEvidence.timestampMillis(bad))
            assertNull(OwnerProductEvidence.decode(wire().also { it.getJSONObject("observation").put("auditAt", bad) }))
        }
    }

    @Test fun localStorageRoundTripKeepsBindingAndMalformedStorageFailsClosed() {
        val state = accept(OwnerProductEvidenceFixtures.projection("observed_all_21_wire_codes"))
        val stored = OwnerProductEvidence.store(state)
        assertEquals(state, OwnerProductEvidence.restore(stored))
        assertEquals(report, requireNotNull(OwnerProductEvidence.restore(stored)).receiptId)
        for (bad in listOf(null, "not JSON", "é".repeat(4097), "[".repeat(1500) + "0" + "]".repeat(1500),
                           JSONObject(stored).put("private", "x").toString(),
                           JSONObject(stored).put("receiptId", "invalid").toString(),
                           JSONObject(stored).also { it.getJSONObject("received").put("elapsedMs", 1000.5) }.toString())) {
            assertNull(OwnerProductEvidence.restore(bad))
        }
    }
}
