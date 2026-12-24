package ch.bob.degirocompanion
import org.junit.Assert.*
import org.junit.Test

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
}
