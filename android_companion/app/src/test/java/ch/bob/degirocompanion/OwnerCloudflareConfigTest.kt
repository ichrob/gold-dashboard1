package ch.bob.degirocompanion

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.io.File

/** One unchanged wire fixture is consumed by the server and native tests. */
internal object OwnerCloudflareConfigFixtures {
    fun cases(): JSONArray {
        val root = requireNotNull(System.getProperty("bob.repoRoot")) { "Missing explicit fixture repository root" }
        val fixture = JSONObject(File(root, "testdata/owner_cloudflare_config_v1.json").readText(Charsets.UTF_8))
        check(fixture.getInt("fixtureVersion") == 1 && fixture.getString("contract") == "ownerCloudflareConfig/v1" && fixture.getBoolean("synthetic"))
        return fixture.getJSONArray("cases")
    }
    fun projection(name: String = "observed_disabled"): JSONObject {
        val values = cases()
        return (0 until values.length()).map { values.getJSONObject(it) }.first { it.getString("id") == name }
            .getJSONObject("ownerCloudflareConfig")
    }
}

class OwnerCloudflareConfigTest {
    private val report = "a".repeat(32)
    private val other = "b".repeat(32)
    private val process = "c".repeat(32)
    private val at = 1796817600000L
    private fun clock(delta: Long = 0) = OwnerProductEvidence.Clock(at + delta, 1000L + delta, 7, process)
    private fun wire() = OwnerCloudflareConfigFixtures.projection()
    private fun accept(value: Any? = wire(), now: OwnerProductEvidence.Clock = clock(),
                       previous: OwnerCloudflareConfig.State? = null, receipt: String = report) =
        requireNotNull(OwnerCloudflareConfig.acknowledge(true, receipt, receipt, receipt, true, true, value, now, previous))

    @Test fun unchangedSharedWireFixtureHasExactlyTheExpectedDecisions() {
        val cases = OwnerCloudflareConfigFixtures.cases()
        assertEquals(11, cases.length())
        for (index in 0 until cases.length()) {
            val case = cases.getJSONObject(index)
            // Do not serialize/reparse first: that can turn the invalid 1.0 into 1.
            val decoded = OwnerCloudflareConfig.decode(case.get("ownerCloudflareConfig"))
            assertEquals(case.getString("id"), case.getBoolean("expectedValid"), decoded != null)
            if (decoded != null) {
                assertEquals(decoded, OwnerCloudflareConfig.decode(OwnerCloudflareConfig.encode(decoded)))
                assertTrue(OwnerCloudflareConfig.encode(decoded).toString().toByteArray(Charsets.UTF_8).size <= 1024)
            }
        }
    }

    @Test fun fieldsTypesAndLifetimeAreStrictWithoutBooleanCoercions() {
        val invalid = mutableListOf<JSONObject>()
        invalid += wire().put("schemaVersion", true)
        invalid += wire().put("schemaVersion", 1.0)
        invalid += wire().put("readOnly", "true")
        invalid += wire().put("realOrders", 0)
        invalid += wire().put("source", "other")
        for (value in listOf<Any>(true, "30000", 30000.0, 0, -1, 86400001L))
            invalid += wire().also { it.getJSONObject("limits").put("reportMaxAgeMs", value) }
        invalid += wire().also { it.getJSONObject("limits").put("private", "secret") }
        invalid += wire().also { it.getJSONObject("observation").put("private", "secret") }
        for (key in listOf("classicDispatchEnabled", "classicWriterBound")) {
            for (value in listOf<Any>("false", "true", 0, 1, JSONObject.NULL))
                invalid += wire().also { it.getJSONObject("observation").put(key, value) }
            invalid += wire().also { it.getJSONObject("observation").remove(key) }
        }
        invalid += wire().also { it.getJSONObject("observation").put("observedAt", JSONObject.NULL) }
        invalid += wire().also { it.getJSONObject("observation").put("reason", "not-observed") }
        for (value in invalid) assertNull(OwnerCloudflareConfig.decode(value))
        for (bound in listOf(1L, 86400000L)) {
            val value = wire().also { it.getJSONObject("limits").put("reportMaxAgeMs", bound) }
            assertEquals(bound, requireNotNull(OwnerCloudflareConfig.decode(value)).reportMaxAgeMs)
        }
    }

    @Test fun unavailableUsesExactlyTheSixReasonsAndNeverMeansDisabled() {
        for (reason in listOf("not-observed", "source-unavailable", "invalid-evidence", "source-stale", "source-future", "clock-changed")) {
            val value = OwnerCloudflareConfigFixtures.projection("unavailable_not_observed")
            value.getJSONObject("observation").put("reason", reason)
            val accepted = accept(value)
            assertEquals(reason, accepted.unavailable)
            assertNull(accepted.evidence!!.observation.classicDispatchEnabled)
            assertNull(accepted.evidence!!.observation.classicWriterBound)
            assertEquals(accepted, OwnerCloudflareConfig.advance(accepted, clock(1000)))
        }
        val value = OwnerCloudflareConfigFixtures.projection("unavailable_not_observed")
        value.getJSONObject("limits").put("reportMaxAgeMs", 1234)
        assertEquals(1234L, accept(value).evidence!!.reportMaxAgeMs)
        value.getJSONObject("observation").put("classicDispatchEnabled", false)
        assertNull(OwnerCloudflareConfig.decode(value))
    }

    @Test fun onlyExactCurrentSamePairingAcknowledgementMayReplaceMetadata() {
        val old = accept()
        fun ack(same: Boolean = true, sent: String = report, current: String? = report,
                received: Any? = report, ok: Any? = true, saved: Any? = true) =
            OwnerCloudflareConfig.acknowledge(same, sent, current, received, ok, saved, null, clock(), old)
        assertNotNull(ack())
        assertNull(ack(same = false))
        assertNull(ack(current = other))
        assertNull(ack(current = null))
        assertNull(ack(received = other))
        assertNull(ack(sent = "bad", current = "bad", received = "bad"))
        for (wrong in listOf(null, false, "true", 1)) {
            assertNull(ack(ok = wrong)); assertNull(ack(saved = wrong))
        }
        assertEquals(false, old.evidence!!.observation.classicDispatchEnabled)
    }

    @Test fun missingAndMalformedMetadataClearAllFactsAndLimits() {
        val old = accept()
        for (value in listOf(null, JSONObject.NULL, "private response", wire().put("token", "secret"))) {
            val replacement = accept(value, clock(1000), old, other)
            assertNull(replacement.evidence)
            val stored = OwnerCloudflareConfig.store(replacement)
            for (removed in listOf("classicDispatchEnabled", "classicWriterBound", "reportMaxAgeMs", "secret", "private response"))
                assertFalse(stored.contains(removed))
            assertEquals(replacement, OwnerCloudflareConfig.restore(stored))
        }
    }

    @Test fun missingOrInvalidMetadataRetiresEvenAFreshOriginalAcrossPersistence() {
        val old = accept()
        for (value in listOf(null, wire().put("private", "invalid"))) {
            val removed = accept(value, clock(1000), old, other)
            val restored = requireNotNull(OwnerCloudflareConfig.restore(OwnerCloudflareConfig.store(removed)))
            assertNull(restored.evidence)
            assertEquals(at, restored.retired!!.throughMs)
            val same = accept(now = clock(2000), previous = restored)
            assertEquals(if (value == null) "not-observed" else "invalid-evidence", same.unavailable)
            val newer = wire().also { it.getJSONObject("observation").put("observedAt", "2026-12-09T12:00:02Z") }
            assertNull(accept(newer, clock(2000), restored).unavailable)
        }
    }

    @Test fun lifetimeIsInclusiveAndSameOrOlderSourceCannotReviveAfterRetirement() {
        val original = accept()
        for (age in listOf(29999L, 30000L)) assertNull(OwnerCloudflareConfig.advance(original, clock(age)).unavailable)
        val stale = OwnerCloudflareConfig.advance(original, clock(30001))
        assertEquals("source-stale", stale.unavailable)
        assertEquals(original.evidence, stale.evidence)
        assertEquals(stale, OwnerCloudflareConfig.advance(stale, clock(1000)))
        assertEquals("source-stale", accept(now = clock(1000), previous = stale, receipt = other).unavailable)
        val older = wire().also { it.getJSONObject("observation").put("observedAt", "2026-12-09T11:59:59Z") }
        assertEquals("source-stale", accept(older, clock(1000), stale, other).unavailable)
        val newer = wire().also { it.getJSONObject("observation").put("observedAt", "2026-12-09T12:00:31Z") }
        assertNull(accept(newer, clock(31000), stale, other).unavailable)
    }

    @Test fun repeatedAcknowledgementsAndMissingMetadataDoNotResetMonotonicAge() {
        val original = accept()
        val repeated = accept(now = clock(1000), previous = original, receipt = other)
        assertEquals(original.anchor, repeated.anchor)
        val elapsedExpired = clock(1000).copy(elapsedMs = 31001)
        assertEquals("source-stale", accept(now = elapsedExpired, previous = repeated).unavailable)
        val missing = accept(null, clock(1000), original, other)
        assertNull(missing.evidence)
        assertEquals("not-observed", accept(now = elapsedExpired, previous = missing).unavailable)
        val stale = OwnerCloudflareConfig.advance(original, clock(30001))
        for (value in listOf(null, wire().put("private", "invalid"))) {
            val erased = accept(value, clock(1000), stale, other)
            val restored = requireNotNull(OwnerCloudflareConfig.restore(OwnerCloudflareConfig.store(erased)))
            assertNull(restored.evidence)
            assertEquals("source-stale", accept(now = clock(1000), previous = restored).unavailable)
        }
    }

    @Test fun clockRollbackIsComparedWithTheLastLocalObservationAsWellAsTheReceipt() {
        val original = accept()
        val seen = OwnerCloudflareConfig.advance(original, clock(20000))
        assertNull(seen.unavailable)
        assertEquals(clock(20000), seen.lastClock)
        val restored = requireNotNull(OwnerCloudflareConfig.restore(OwnerCloudflareConfig.store(seen)))
        for (previous in listOf(seen, restored)) {
            for (now in listOf(clock(21000).copy(wallMs = at + 10000), clock(21000).copy(elapsedMs = 20000))) {
                val broken = OwnerCloudflareConfig.advance(previous, now)
                assertEquals("clock-changed", broken.unavailable)
                assertEquals(original.evidence, broken.evidence)
                assertEquals("clock-changed", accept(now = clock(22000), previous = broken, receipt = other).unavailable)
            }
        }
    }

    @Test fun futureAndChangedClockBasesStayUnavailableAcrossAnotherReceipt() {
        val future = accept(now = clock(-1))
        assertEquals("source-future", future.unavailable)
        val sameInstant = wire().also { it.getJSONObject("observation").put("observedAt", "2026-12-09T13:00:00+01:00") }
        assertEquals("source-future", accept(sameInstant, clock(1000), future, other).unavailable)
        val original = accept()
        for (now in listOf(clock().copy(boot = null), clock().copy(boot = 8), clock().copy(process = other),
                clock().copy(elapsedMs = 999), clock().copy(wallMs = at - 1))) {
            val changed = OwnerCloudflareConfig.advance(original, now)
            assertEquals("clock-changed", changed.unavailable)
            assertEquals("clock-changed", accept(now = clock(1000), previous = changed, receipt = other).unavailable)
        }
        val restored = requireNotNull(OwnerCloudflareConfig.restore(OwnerCloudflareConfig.store(original)))
        assertEquals("clock-changed", OwnerCloudflareConfig.advance(restored, clock(1000).copy(process = other)).unavailable)
        assertEquals(original.evidence!!.reportMaxAgeMs, restored.evidence!!.reportMaxAgeMs)
        for (now in listOf(clock(1000).copy(process = other), clock(1000).copy(boot = 8))) {
            for (value in listOf(null, wire().put("private", "invalid"))) {
                val erased = accept(value, now, restored, other)
                val persisted = requireNotNull(OwnerCloudflareConfig.restore(OwnerCloudflareConfig.store(erased)))
                assertNull(persisted.evidence)
                assertEquals("clock-changed", accept(now = now, previous = persisted).unavailable)
            }
        }
    }

    @Test fun originalFractionAndZoneRemainIntactAndMalformedTimesFailClosed() {
        val original = "2026-12-09T13:00:00.123456789+01:00"
        val raw = wire().also { it.getJSONObject("observation").put("observedAt", original) }
        val evidence = requireNotNull(OwnerCloudflareConfig.decode(raw))
        assertEquals(original, OwnerCloudflareConfig.encode(evidence).getJSONObject("observation").getString("observedAt"))
        for (bad in listOf("2026-12-09", "2026-12-09t12:00:00z", "2026-02-30T12:00:00Z", "2026-12-09T12:00:00+24:00",
                "2026-12-09T12:00:00+01:60", "2026-12-09T12:00:60Z", "2026-12-09T12:00:00.1234567890Z", "é".repeat(40))) {
            assertNull(OwnerCloudflareConfig.decode(wire().also { it.getJSONObject("observation").put("observedAt", bad) }))
        }
    }

    @Test fun boundedPrivateStoragePreservesRetirementAndRejectsCorruption() {
        val expired = OwnerCloudflareConfig.advance(accept(), clock(30001))
        val stored = OwnerCloudflareConfig.store(expired)
        assertTrue(stored.toByteArray(Charsets.UTF_8).size <= 2048)
        assertEquals(expired, OwnerCloudflareConfig.restore(stored))
        for (bad in listOf(null, "not JSON", "é".repeat(1025), "[".repeat(900) + "0" + "]".repeat(900),
                JSONObject(stored).put("private", true).toString(), JSONObject(stored).put("receiptId", "bad").toString(),
                JSONObject(stored).also { it.getJSONObject("anchor").put("elapsedMs", 1000.5) }.toString(),
                JSONObject(stored).also { it.getJSONObject("lastClock").put("wallMs", "1000") }.toString(),
                JSONObject(stored).also { it.getJSONObject("retired").put("reason", "unknown") }.toString())) {
            assertNull(OwnerCloudflareConfig.restore(bad))
        }
    }
}
