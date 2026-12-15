package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class MorningListArchiveRetentionTest {
    private val now = 1_800_000_000_000L
    private fun received(char: Char) = "morning-list-confirmed-" + char.toString().repeat(32) + ".json"
    private fun old(char: Char) = "morning-list-previous-" + char.toString().repeat(32) + ".json"

    @Test fun repeatBatchPreservesBothExactOriginals() {
        val dir = java.nio.file.Files.createTempDirectory("list-archive").toFile()
        try {
            val pending = java.io.File(dir, "morning-list-pending.json")
            val archive = java.io.File(dir, received('a'))
            val first = byteArrayOf(0, 13, 10, -1)
            val second = byteArrayOf(1, 0, 10)
            pending.writeBytes(first)
            MorningListArchiveRetention.archiveOriginal(pending, archive)
            pending.writeBytes(second)
            MorningListArchiveRetention.archiveOriginal(pending, archive)
            assertFalse(pending.exists())
            assertArrayEquals(first, archive.readBytes())
            assertArrayEquals(second, dir.listFiles()!!.single { it != archive }.readBytes())
        } finally {
            dir.deleteRecursively()
        }
    }

    @Test fun existingCompressedBatchNeverOverwrittenByReusedBatchId() {
        val dir = java.nio.file.Files.createTempDirectory("compressed-list-retention").toFile()
        try {
            val pending = java.io.File(dir, "morning-list-pending.json")
            val archive = java.io.File(dir, received('a'))
            val compressed = java.io.File(dir, archive.name + ".gz")
            compressed.writeBytes(byteArrayOf(1, 2, 3))
            pending.writeBytes(byteArrayOf(4, 5, 6))
            MorningListArchiveRetention.archiveOriginal(pending, archive)
            assertFalse(archive.exists())
            assertArrayEquals(byteArrayOf(1, 2, 3), compressed.readBytes())
            assertArrayEquals(byteArrayOf(4, 5, 6), dir.listFiles()!!.single { it != compressed }.readBytes())
        } finally { dir.deleteRecursively() }
    }

    @Test fun onlyExplicitConfirmationsOutsideNewestThreeEnterBackupReview() {
        val candidates = listOf(
            MorningListArchiveRetention.Entry(old('a'), now - 30L * 86400000),
            MorningListArchiveRetention.Entry("morning-list-pending.json", now - 30L * 86400000),
            MorningListArchiveRetention.Entry("morning-list-received-not-a-batch.json", now - 30L * 86400000),
            MorningListArchiveRetention.Entry(received('a'), now - 8L * 86400000)
        )
        assertEquals(emptySet<String>(), MorningListArchiveRetention.forBackupReview(candidates, now))
        assertTrue(MorningListArchiveRetention.isConfirmedName(received('a')))
        assertFalse(MorningListArchiveRetention.isConfirmedName(old('a')))
    }

    @Test fun receivedWasAmbiguousAndCannotUpgradeRejectedCapture() {
        val legacy = "morning-list-received-" + "a".repeat(32) + ".json"
        assertFalse(MorningListArchiveRetention.isConfirmedName(legacy))
        assertEquals("rejected",MorningListArchiveRetention.prefix("previous",true))
        assertEquals("rejected",MorningListArchiveRetention.prefix("legacy",true))
        assertEquals("superseded",MorningListArchiveRetention.prefix("superseded",true))
        assertEquals("confirmed",MorningListArchiveRetention.prefix("confirmed",false))
        assertEquals("previous",MorningListArchiveRetention.prefix("previous",false))
        val dir=java.nio.file.Files.createTempDirectory("ambiguous-archive").toFile()
        try {
            val old=java.io.File(dir,legacy)
            old.writeBytes(byteArrayOf(1))
            val pending=java.io.File(dir,"morning-list-pending.json")
            pending.writeBytes(byteArrayOf(2))
            MorningListArchiveRetention.archiveOriginal(pending,java.io.File(dir,received('a')))
            assertFalse(java.io.File(dir,received('a')).exists())
            assertArrayEquals(byteArrayOf(1),old.readBytes())
            assertArrayEquals(byteArrayOf(2),dir.listFiles()!!.single { it != old }.readBytes())
        } finally { dir.deleteRecursively() }
    }

    @Test fun reviewsArchivesBeyondThreeRecentReceipts() {
        val candidates = (0..4).map { index ->
            MorningListArchiveRetention.Entry(received(('a'.code + index).toChar()),
                now - index * 3600000L)
        }
        val removed = MorningListArchiveRetention.forBackupReview(candidates, now)
        assertEquals(setOf(received('d'), received('e')), removed)
        assertFalse(received('a') in removed)
    }

    @Test fun uncertainTimestampsAreNotADeletionReason() {
        val entries = listOf(
            MorningListArchiveRetention.Entry(received('a'), 0L),
            MorningListArchiveRetention.Entry(received('b'), now + 5000L),
            MorningListArchiveRetention.Entry(received('c'), now - 1000L)
        )
        assertEquals(emptySet<String>(), MorningListArchiveRetention.forBackupReview(entries, now))
    }
}
