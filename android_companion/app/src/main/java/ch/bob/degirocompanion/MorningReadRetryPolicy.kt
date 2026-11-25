package ch.bob.degirocompanion

/** Preserve a usable product observation and continue to the next ISIN. */
internal object MorningReadRetryPolicy {
    fun retry(code: String, hasDraft: Boolean, missingFields: Collection<String>, attempt: Int): Boolean {
        if (code == "COMPLETE" || (code == "QUOTES_UNAVAILABLE" && hasDraft) || attempt >= 2) return false
        if (hasDraft && (code == "PARTIAL" || missingFields.isNotEmpty() && missingFields.all { it == "Hebel" })) return false
        return true
    }
}
