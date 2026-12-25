package ch.bob.degirocompanion

/**
 * Review thresholds for private Gold-list captures that the server explicitly
 * confirmed as a complete ten-row synchronized list. The active outbox and legacy/unconfirmed files are
 * deliberately outside this retention policy.
 */
internal object MorningListArchiveRetention {
    private const val KEEP_CONFIRMED = 3
    private val confirmedName = Regex("^morning-list-confirmed-[a-f0-9]{32}\\.json$")

    /**
     * Old "received" names also meant server-rejected or superseded, so never
     * infer confirmation from them. Only the exact synced/ten-row branch
     * passes "confirmed". No user/body flag can upgrade an archive.
     */
    fun prefix(requested: String, serverReceived: Boolean): String = when (requested) {
        "confirmed" -> "confirmed"
        "superseded" -> "superseded"
        "legacy", "previous" -> if (serverReceived) "rejected" else requested
        else -> throw IllegalArgumentException("Unknown archive classification")
    }

    fun archiveOriginal(pending: java.io.File, target: java.io.File) = synchronized(MorningListArchiveCompactor.lifecycleLock()) {
        // A previous "received" file may be a different payload with the same batch.
        val alternate = if (isConfirmedName(target.name)) java.io.File(target.parentFile,
            target.name.replace("morning-list-confirmed-", "morning-list-received-")) else null
        fun occupied(file: java.io.File) = java.nio.file.Files.exists(file.toPath(), java.nio.file.LinkOption.NOFOLLOW_LINKS) ||
            java.nio.file.Files.exists(java.io.File(file.parentFile, file.name + ".gz").toPath(), java.nio.file.LinkOption.NOFOLLOW_LINKS)
        val destination = if (occupied(target) || (alternate != null && occupied(alternate))) {
            java.io.File(target.parentFile, "morning-list-previous-" + java.util.UUID.randomUUID() + ".json")
        } else target
        java.nio.file.Files.move(pending.toPath(), destination.toPath())
        Unit
    }

    data class Entry(val name: String, val modifiedAtMs: Long)

    fun isConfirmedName(name: String) = confirmedName.matches(name)

    fun forBackupReview(entries: List<Entry>, nowMs: Long): Set<String> {
        val confirmed = entries.filter { isConfirmedName(it.name) }
        if (confirmed.any { it.modifiedAtMs <= 0L || it.modifiedAtMs > nowMs } ||
            confirmed.size <= KEEP_CONFIRMED) return emptySet()
        val cutoff = confirmed.sortedByDescending { it.modifiedAtMs }[KEEP_CONFIRMED-1].modifiedAtMs
        return confirmed.filter { it.modifiedAtMs < cutoff }.map { it.name }.toSet()
    }
}
