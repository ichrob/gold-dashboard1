package ch.bob.degirocompanion

/** One-use schema permission from the existing authenticated snapshot receipt.
 * No token, PIN, screen content, clock, network request or retry is stored here. */
internal object DiagnosticCapabilityPolicy {
    const val INTERRUPTION_REASON = "pinProbeInterruptionReasonV1"
    private val reportId = Regex("[a-f0-9]{32}")

    data class PreparedProbe<T>(val fields: Map<String, T>?, val confirmedForNextAttempt: Boolean)

    fun <T> prepare(probe: Map<String, T>?, confirmed: Boolean): PreparedProbe<T> =
        PreparedProbe(if (confirmed) probe?.toMap() else probe?.minus("interruptionReason"), false)

    fun afterAcknowledgement(
        current: Boolean,
        samePairing: Boolean,
        sentReportId: String,
        currentReportId: String?,
        receivedReportId: Any?,
        ok: Any?,
        saved: Any?,
        advertised: Any?
    ): Boolean {
        if (!samePairing || !reportId.matches(sentReportId) || currentReportId != sentReportId ||
            receivedReportId != sentReportId || ok != true || saved != true) return current
        // Missing/false capabilities on a valid old-server receipt are safe.
        // A consumed permission is renewed only by this exact current receipt.
        return advertised == true
    }
}
