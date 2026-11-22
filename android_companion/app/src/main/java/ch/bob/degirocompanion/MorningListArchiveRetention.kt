package ch.bob.degirocompanion

/**
 * Private, bounded history of Gold-list captures that the server explicitly
 * acknowledged receiving. The active outbox and legacy/unconfirmed files are
 * deliberately outside this retention policy.
 */
internal object MorningListArchiveRetention {
    private const val MAX_RECEIVED_ARCHIVES = 3
    private const val RETENTION_MS = 7L * 24 * 60 * 60 * 1000
    private val confirmedName = Regex("^morning-list-received-[a-f0-9]{32}\\.json$")

    data class Entry(val name: String, val modifiedAtMs: Long)

    fun isConfirmedName(name: String) = confirmedName.matches(name)

    fun toDelete(entries: List<Entry>, nowMs: Long): Set<String> {
        val eligible = entries.filter {
            isConfirmedName(it.name) && it.modifiedAtMs > 0L &&
                it.modifiedAtMs <= nowMs
        }.sortedWith(compareByDescending<Entry> { it.modifiedAtMs }.thenBy { it.name })
        return eligible.filterIndexed { index, entry ->
            index >= MAX_RECEIVED_ARCHIVES ||
                nowMs - entry.modifiedAtMs > RETENTION_MS
        }.map { it.name }.toSet()
    }
}
