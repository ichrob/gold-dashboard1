package ch.bob.degirocompanion

/** Preserve a usable product observation and continue to the next ISIN. */
internal object MorningReadRetryPolicy {
    fun retry(code: String, hasDraft: Boolean, missingFields: Collection<String>, attempt: Int): Boolean {
        if (code == "COMPLETE" || (code == "QUOTES_UNAVAILABLE" && hasDraft) || attempt >= 2) return false
        // One additional bounded read for a missing leverage; retain the first
        // observation if the retry loses any previously observed fields.
        if (hasDraft && code == "PARTIAL" && missingFields.toSet() == setOf("Hebel")) return true
        if (hasDraft && (code == "PARTIAL" || missingFields.isNotEmpty() && missingFields.all { it == "Hebel" })) return false
        return true
    }
}
