package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.time.LocalDate
import java.util.zip.ZipFile

class NativeArchiveCoreTest {
    @get:Rule val tmp = TemporaryFolder()
    private val raw = "1\tBob test\n".repeat(10000).toByteArray()
    private val manifest = "{\"pilot\":true}".toByteArray()
    private val part = NativeArchiveCore.Part(raw.size.toLong(), 10000, NativeArchiveCore.hash(raw))

    @Test fun roundTrip() {
        val (file, proof) = NativeArchiveCore.assembleTemporary(tmp.root, manifest,
            NativeArchiveCore.hash(manifest), listOf(part), { raw.inputStream() })
        assertEquals(raw.size.toLong(), proof.sourceBytes)
        assertTrue(proof.archiveBytes < proof.sourceBytes)
        assertEquals(NativeArchiveCore.hash(file.readBytes()), proof.sha256)
        ZipFile(file).use { zip ->
            assertArrayEquals(raw, zip.getInputStream(zip.getEntry("0.copy")).use { it.readBytes() })
            assertArrayEquals(manifest, zip.getInputStream(zip.getEntry("manifest.json")).use { it.readBytes() })
        }
    }

    @Test fun corruptOrShortIsRejectedWithoutArchive() {
        for (bad in listOf(raw.copyOf().also { it[0] = 120 }, raw.copyOf(raw.size - 1))) {
            assertThrows(IllegalArgumentException::class.java) {
                NativeArchiveCore.assembleTemporary(tmp.root, manifest, NativeArchiveCore.hash(manifest),
                    listOf(part), { bad.inputStream() })
            }
            assertEquals(0, tmp.root.listFiles()!!.size)
        }
    }

    @Test fun wrongManifestIsRejectedBeforeOpeningSource() {
        assertThrows(IllegalArgumentException::class.java) {
            NativeArchiveCore.assembleTemporary(tmp.root, manifest, "0".repeat(64), listOf(part),
                { error("must not open") })
        }
    }

    @Test fun limitIsEnforcedBeforeOpeningSource() {
        assertThrows(IllegalArgumentException::class.java) {
            NativeArchiveCore.assembleTemporary(tmp.root, manifest, NativeArchiveCore.hash(manifest),
                listOf(part.copy(bytes = NativeArchiveCore.MAX_BYTES + 1)), { error("must not open") })
        }
    }

    @Test fun cancellationRemovesUnfinishedArchive() {
        assertThrows(IllegalStateException::class.java) {
            NativeArchiveCore.assembleTemporary(tmp.root, manifest, NativeArchiveCore.hash(manifest),
                listOf(part), { raw.inputStream() }, { true })
        }
        assertEquals(0, tmp.root.listFiles()!!.size)
    }

    @Test fun onlyZurichWeekendDatesAreEligible() {
        assertFalse(NativeArchiveMaintenance.weekend(LocalDate.parse("2026-11-27")))
        assertTrue(NativeArchiveMaintenance.weekend(LocalDate.parse("2026-11-28")))
        assertTrue(NativeArchiveMaintenance.weekend(LocalDate.parse("2026-11-29")))
        assertFalse(NativeArchiveMaintenance.weekend(LocalDate.parse("2026-11-30")))
    }
}
