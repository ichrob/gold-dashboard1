package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class LocalWorkshopPolicyTest {
    private val all = LocalWorkshopPolicy.Check.values().toSet()
    private val manual = LocalWorkshopPolicy.Reason.MANUAL

    @Test fun oneSuccessAndBoundedRetryPreserveFirstFailure() {
        var calls = 0
        val success = LocalWorkshopPolicy.run(11824, 100, manual) { calls++; all }
        assertEquals(1, calls)
        assertEquals("PASS", success.status)
        assertEquals(10, success.passedCount)
        calls = 0
        val recovered = LocalWorkshopPolicy.run(11824, 100, manual) {
            if (++calls == 1) all - LocalWorkshopPolicy.Check.FIXTURE_CLICK else all
        }
        assertEquals(2, calls)
        assertEquals("RECOVERED", recovered.status)
        assertTrue(LocalWorkshopPolicy.report(recovered, true).contains("erholt nach Fehler"))
        calls = 0
        val failed = LocalWorkshopPolicy.run(11824, 101, manual) { calls++; emptySet() }
        assertEquals(2, calls)
        assertEquals("FAIL", failed.status)
        assertEquals(0, failed.passedCount)
    }

    @Test fun exceptionDoesNotLeakOrPass() {
        val result = LocalWorkshopPolicy.run(11824, 100, manual) { error("private text") }
        assertEquals("FAIL", result.status)
        assertFalse(LocalWorkshopPolicy.report(result, false).contains("private text"))
        assertTrue(LocalWorkshopPolicy.report(result, false).contains("gespeichert: NEIN"))
    }

    @Test fun canonicalBoundedCodecAndOldBuildRejection() {
        val result = LocalWorkshopPolicy.run(11824, 100, manual) { all }
        assertEquals(result, LocalWorkshopPolicy.decode(LocalWorkshopPolicy.encode(result)))
        assertNull(LocalWorkshopPolicy.decode("1|11824|100|MANUAL|1023|1023|2"))
        assertNull(LocalWorkshopPolicy.decode("1|11824|100|MANUAL|1024|1023|1"))
        assertNull(LocalWorkshopPolicy.decode("1|11824|100|MANUAL|0|0|1"))
        assertNull(LocalWorkshopPolicy.decode("x".repeat(129)))
        assertNull(LocalWorkshopPolicy.forBuild(result, 11823))
        assertEquals(result, LocalWorkshopPolicy.forBuild(result, 11824))
        for (reason in LocalWorkshopPolicy.Reason.values()) {
            val record = LocalWorkshopPolicy.run(11824, 100, reason) { all }
            assertEquals(record, LocalWorkshopPolicy.decode(LocalWorkshopPolicy.encode(record)))
        }
    }

    @Test fun dueClockOnlyAllowsBoundedMonotonicInterval() {
        assertTrue(LocalWorkshopPolicy.due(null, 0))
        assertFalse(LocalWorkshopPolicy.due(null, -1))
        assertFalse(LocalWorkshopPolicy.due(100, 99))
        assertFalse(LocalWorkshopPolicy.due(100, 60099))
        assertTrue(LocalWorkshopPolicy.due(100, 60100))
        assertTrue(LocalWorkshopPolicy.due(100, 60101))
    }
}
