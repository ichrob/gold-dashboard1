package ch.bob.degirocompanion

/** A single, process-local grant for our separate synthetic navigation fixture only. */
internal class BiometricFixturePermit private constructor(val id: String, private val issued: Long) {
    private var started = false
    private var attempted = false
    fun fresh(now: Long) = issued > 0 && now >= issued && now - issued <= TTL_MS
    @Synchronized
    fun claimStart(now: Long): Boolean {
        if (started || !fresh(now)) return false
        started = true
        return true
    }
    @Synchronized
    fun claimClick(now: Long, app: String, sameSigner: Boolean, matchingMarker: Boolean): Boolean {
        if (!started || attempted || !fresh(now) || app != PACKAGE || !sameSigner || !matchingMarker) return false
        attempted = true
        return true
    }
    val marker get() = "Bob Testlauf: " + id
    val destination get() = "Testziel erreicht: " + id

    companion object {
        const val PACKAGE = "org.bob.workflowfixture"
        const val BUTTON = "Testseite öffnen"
        const val MODE = "biometric_navigation"
        const val EXTRA_ID = "fixture_run_id"
        const val TTL_MS = 20_000L
        fun fromBiometricResult(id: String, at: Long, strongBiometricSuccess: Boolean): BiometricFixturePermit? {
            if (!strongBiometricSuccess || at <= 0 ||
                !Regex("[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}").matches(id)) return null
            return BiometricFixturePermit(id, at)
        }
    }
}
