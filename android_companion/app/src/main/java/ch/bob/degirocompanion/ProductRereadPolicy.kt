package ch.bob.degirocompanion

/** Display-only projection of an already authenticated detail plan.
 * No market prices, broker credentials, new polling or order permissions.
 * A locally observed field is not an independently verified original.
 */
internal object ProductRereadPolicy {
    data class State(val batch: String, val capturedAt: Long,
                     val entries: List<SelectiveDetailPlan.Entry>?)

    fun valid(state: State): Boolean =
        state.batch.matches(Regex("[a-f0-9]{32}")) && state.capturedAt > 0 &&
            (state.entries == null ||
                SelectiveDetailPlan.validate(state.entries, state.entries.map { it.isin }) != null)

    fun current(state: State, now: Long): Boolean =
        valid(state) && now >= state.capturedAt && now - state.capturedAt <= 86400000L

    fun accept(previous: State?, incoming: State): State? {
        if (!valid(incoming)) return previous
        if (previous != null && previous.capturedAt > incoming.capturedAt) return previous
        return incoming
    }

    /** Only update the requested fields of the same authenticated list.
     * A failed or partial read must not clear another field or another ISIN.
     */
    fun afterRead(state: State, batch: String, isin: String, attempted: Set<String>,
                  missing: Set<String>, observed: Boolean): State {
        val rows = state.entries ?: return state
        if (!valid(state) || batch != state.batch || !SeriesEvidence.validIsin(isin) ||
            attempted.isEmpty() || !SelectiveDetailPlan.fields.containsAll(attempted) ||
            !attempted.containsAll(missing)) return state
        val old = rows.firstOrNull { it.isin == isin }
        val prior = old?.missingFields.orEmpty().toSet()
        val remaining = if (observed) (prior - attempted) + missing else prior + attempted
        val replacement = SelectiveDetailPlan.Entry(isin, remaining.sorted())
        val updated = if (old == null) {
            if (remaining.isEmpty()) rows else rows + replacement
        } else rows.mapNotNull {
            if (it.isin != isin) it else replacement.takeIf { remaining.isNotEmpty() }
        }
        val candidate = state.copy(entries = updated)
        return if (valid(candidate)) candidate else state
    }

    fun suggestions(state: State?, batch: String, available: List<String>, now: Long): List<String> {
        if (state == null || state.batch != batch || !current(state, now)) return emptyList()
        return state.entries.orEmpty().map { it.isin }.filter { it in available }.distinct().take(3)
    }
}
