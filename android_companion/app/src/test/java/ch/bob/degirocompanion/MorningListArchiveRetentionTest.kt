package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class MorningListArchiveRetentionTest {
    private val now = 1_800_000_000_000L
    private fun received(char: Char) = "morning-list-received-" + char.toString().repeat(32) + ".json"
    private fun old(char: Char) = "morning-list-previous-" + char.toString().repeat(32) + ".json"

    @Test fun onlyAuthenticatedReceiptNamesCanBePruned() {
        val candidates = listOf(
            MorningListArchiveRetention.Entry(old('a'), now - 30L * 86400000),
            MorningListArchiveRetention.Entry("morning-list-pending.json", now - 30L * 86400000),
            MorningListArchiveRetention.Entry("morning-list-received-not-a-batch.json", now - 30L * 86400000),
            MorningListArchiveRetention.Entry(received('a'), now - 8L * 86400000)
        )
        assertEquals(setOf(received('a')), MorningListArchiveRetention.toDelete(candidates, now))
        assertTrue(MorningListArchiveRetention.isConfirmedName(received('a')))
        assertFalse(MorningListArchiveRetention.isConfirmedName(old('a')))
    }

    @Test fun keepsOnlyThreeRecentReceivedArchives() {
        val candidates = (0..4).map { index ->
            MorningListArchiveRetention.Entry(received(('a'.code + index).toChar()),
                now - index * 3600000L)
        }
        val removed = MorningListArchiveRetention.toDelete(candidates, now)
        assertEquals(setOf(received('d'), received('e')), removed)
        assertFalse(received('a') in removed)
    }

    @Test fun uncertainTimestampsAreNotADeletionReason() {
        val entries = listOf(
            MorningListArchiveRetention.Entry(received('a'), 0L),
            MorningListArchiveRetention.Entry(received('b'), now + 5000L),
            MorningListArchiveRetention.Entry(received('c'), now - 1000L)
        )
        assertEquals(emptySet<String>(), MorningListArchiveRetention.toDelete(entries, now))
    }
}
