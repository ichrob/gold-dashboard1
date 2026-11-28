package ch.bob.degirocompanion

/** Pure, bounded delivery state. Persist each transition atomically before
 * sending; a caller must provide the existing authenticated transport.
 * No local report text is retained here. No timer or network side effects. */
internal object WorkflowReportOutbox {
    const val CAPACITY = 32
    const val MAX_ATTEMPTS = 8
    private const val FIRST_DELAY_MS = 30_000L
    private const val MAX_DELAY_MS = 3_600_000L
    data class Pending(val report: WorkflowReportReceipt.Envelope,
                       val attempts: Int = 0, val nextAtMs: Long = 0)
    data class State(val pending: List<Pending> = emptyList(),
                     val received: List<String> = emptyList())
    enum class Admission { ADDED, ALREADY_PENDING, ALREADY_RECEIVED, CONFLICT, FULL, INVALID }
    data class Added(val state: State, val result: Admission)
    data class Attempt(val state: State, val report: WorkflowReportReceipt.Envelope)
    fun enqueue(state: State, report: WorkflowReportReceipt.Envelope): Added {
        if (!report.valid()) return Added(state, Admission.INVALID)
        val existing = state.pending.firstOrNull { it.report.reportId == report.reportId }
        if (existing != null) return Added(state, if (existing.report == report)
            Admission.ALREADY_PENDING else Admission.CONFLICT)
        if (report.reportId in state.received) return Added(state, Admission.ALREADY_RECEIVED)
        // Never silently overwrite an undelivered report.
        if (state.pending.size >= CAPACITY) return Added(state, Admission.FULL)
        return Added(state.copy(pending = state.pending + Pending(report)), Admission.ADDED)
    }
    fun due(state: State, nowMs: Long): Pending? = state.pending.firstOrNull {
        it.attempts < MAX_ATTEMPTS && it.nextAtMs <= nowMs && it.report.valid()
    }
    /** Reserve and persist the attempt BEFORE I/O, including crash recovery. */
    fun begin(state: State, nowMs: Long): Attempt? {
        if (nowMs < 0) return null
        val next = due(state, nowMs) ?: return null
        val count = next.attempts + 1
        val delay = (FIRST_DELAY_MS * (1L shl (count - 1))).coerceAtMost(MAX_DELAY_MS)
        val retryAt = if (nowMs > Long.MAX_VALUE - delay) Long.MAX_VALUE else nowMs + delay
        val updated = next.copy(attempts = count, nextAtMs = retryAt)
        return Attempt(state.copy(pending = state.pending.map {
            if (it.report.reportId == next.report.reportId) updated else it
        }), next.report)
    }
    /** A response must match the report actually sent, not another queued ID. */
    fun acknowledge(state: State, sentId: String, receivedId: String?, persisted: Boolean): State {
        val entry = state.pending.firstOrNull { it.report.reportId == sentId } ?: return state
        if (entry.attempts == 0 || !WorkflowReportReceipt.matchesReceipt(entry.report, receivedId, persisted))
            return state
        return state.copy(pending = state.pending.filterNot { it.report.reportId == sentId },
            received = (state.received + sentId).distinct().takeLast(CAPACITY))
    }
    enum class Status { PENDING, RETRY_LIMIT, RECEIVED, UNKNOWN }
    fun status(state: State, id: String): Status {
        if (id in state.received) return Status.RECEIVED
        val entry = state.pending.firstOrNull { it.report.reportId == id } ?: return Status.UNKNOWN
        return if (entry.attempts >= MAX_ATTEMPTS) Status.RETRY_LIMIT else Status.PENDING
    }
}
