package ch.bob.degirocompanion

/**
 * Allowlisted technical envelope only. Local report text, commands, screen
 * contents and financial data must never be passed to the transport.
 * A missing measurement remains null, not a measured zero.
 */
internal object WorkflowReportReceipt {
    private val idPattern = Regex("[0-9a-f]{32}")
    private const val MAX_COUNT = 100000
    enum class Outcome { VERIFIED, STOPPED }
    enum class Failure { NONE, PROTECTED_VIEW, CONNECTION_ERROR, TIMEOUT,
        AMBIGUOUS_TARGET, ACTION_REJECTED, NO_LOCAL_PLAN, AI_UNCONFIRMED,
        SCREEN_UNSTABLE, USER_STOP, APP_CHANGED, OTHER }
    data class Measurement(
        val attempts: Int?, val accepted: Int?, val rejected: Int?,
        val confirmed: Int?, val total: Int?
    ) {
        fun valid(): Boolean {
            if (listOf(attempts, accepted, rejected, confirmed, total)
                    .any { it != null && it !in 0..MAX_COUNT }) return false
            if (attempts != null && accepted != null && accepted > attempts) return false
            if (attempts != null && rejected != null && rejected > attempts) return false
            if (attempts != null && accepted != null && rejected != null &&
                accepted + rejected > attempts) return false
            if (confirmed != null && total != null && confirmed > total) return false
            return true
        }
    }
    data class Envelope(
        val reportId: String, val version: Int, val finishedAtMs: Long,
        val outcome: Outcome, val failure: Failure, val measurement: Measurement
    ) {
        fun valid(): Boolean = idPattern.matches(reportId) && version in 1..2100000000 &&
            finishedAtMs >= 1577836800000L && measurement.valid() &&
            ((outcome == Outcome.VERIFIED) == (failure == Failure.NONE)) &&
            (outcome != Outcome.VERIFIED || (measurement.total != null &&
                measurement.total > 0 && measurement.confirmed == measurement.total))

        // No reflective serialization of the underlying local report.
        fun fields(): Map<String, Any?> {
            require(valid())
            return mapOf(
                "schemaVersion" to 1, "reportId" to reportId,
                "appVersionCode" to version, "finishedAtMs" to finishedAtMs,
                "outcome" to outcome.name, "failureCode" to failure.name,
                "clickAttempts" to measurement.attempts,
                "clicksAccepted" to measurement.accepted,
                "clicksRejected" to measurement.rejected,
                "confirmed" to measurement.confirmed, "total" to measurement.total
            )
        }
    }
    fun failure(code: String): Failure =
        Failure.values().firstOrNull { it.name == code } ?: Failure.OTHER

    /** Call only after a validated response from the authenticated existing
     * endpoint. HTTP success alone or a different report ID is not a receipt. */
    fun matchesReceipt(envelope: Envelope, receivedId: String?, persisted: Boolean): Boolean =
        envelope.valid() && persisted && receivedId == envelope.reportId
}
