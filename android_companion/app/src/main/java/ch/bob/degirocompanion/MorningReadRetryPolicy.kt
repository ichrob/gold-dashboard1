package ch.bob.degirocompanion

/** Preserve a usable product observation and continue to the next ISIN. */
internal object MorningReadRetryPolicy {
    fun retry(code: String, hasDraft: Boolean, missingFields: Collection<String>, attempt: Int,
              automaticMissingFields: Boolean = false): Boolean {
        if (code == "COMPLETE" || attempt != 1) return false
        // A missing quote display is not a failed capture or proof of a closure.
        // Retry only if separately requested product terms are still missing.
        if (code == "QUOTES_UNAVAILABLE" && hasDraft) return automaticMissingFields &&
            missingFields.any { it !in setOf("Geld", "Brief", "Anzeigezeit") }
        if (automaticMissingFields && hasDraft && code == "PARTIAL") return missingFields.isNotEmpty()
        // One additional bounded read for a missing leverage; retain the first
        // observation if the retry loses any previously observed fields.
        if (hasDraft && code == "PARTIAL" && missingFields.toSet() == setOf("Hebel")) return true
        if (hasDraft && (code == "PARTIAL" || missingFields.isNotEmpty() && missingFields.all { it == "Hebel" })) return false
        return true
    }
}
