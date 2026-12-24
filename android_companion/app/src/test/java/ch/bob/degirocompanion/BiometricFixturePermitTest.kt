package ch.bob.degirocompanion
import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

class BiometricFixturePermitTest {
    private val id = "6446fa47-1003-4028-937c-2cb4488295c7"
    @Test fun onlyFreshSuccessfulBioForExactOwnedFixtureOnce() {
        assertNull(BiometricFixturePermit.fromBiometricResult(id, 1000, false))
        assertNull(BiometricFixturePermit.fromBiometricResult("invalid", 1000, true))
        val p = BiometricFixturePermit.fromBiometricResult(id, 1000, true)!!
        assertFalse(p.claimClick(1001, BiometricFixturePermit.PACKAGE, true, true))
        assertFalse(p.claimStart(999))
        assertTrue(p.claimStart(1001))
        assertFalse(p.claimStart(1002))
        assertFalse(p.claimClick(1002, "nl.degiro.trader", true, true))
        assertFalse(p.claimClick(1002, BiometricFixturePermit.PACKAGE, false, true))
        assertFalse(p.claimClick(1002, BiometricFixturePermit.PACKAGE, true, false))
        val expired = BiometricFixturePermit.fromBiometricResult(id, 1000, true)!!
        assertTrue(expired.claimStart(1001))
        assertFalse(expired.claimClick(21001, BiometricFixturePermit.PACKAGE, true, true))
        assertTrue(p.claimClick(1002, BiometricFixturePermit.PACKAGE, true, true))
        assertFalse(p.claimClick(1003, BiometricFixturePermit.PACKAGE, true, true))
    }

    @Test fun concurrentCallsCanClaimStartAndClickOnlyOnce() {
        val pool = Executors.newFixedThreadPool(8)
        try {
            fun race(claim: () -> Boolean): Int {
                val ready = CountDownLatch(8)
                val start = CountDownLatch(1)
                val futures = (1..8).map {
                    pool.submit<Boolean> {
                        ready.countDown()
                        check(start.await(5, TimeUnit.SECONDS))
                        claim()
                    }
                }
                try { assertTrue(ready.await(5, TimeUnit.SECONDS)) }
                finally { start.countDown() }
                return futures.count { it.get(5, TimeUnit.SECONDS) }
            }
            repeat(12) {
                val permit = BiometricFixturePermit.fromBiometricResult(id, 1000, true)!!
                assertEquals(1, race { permit.claimStart(1001) })
                assertEquals(1, race { permit.claimClick(1002, BiometricFixturePermit.PACKAGE, true, true) })
            }
        } finally { pool.shutdownNow() }
    }
}
