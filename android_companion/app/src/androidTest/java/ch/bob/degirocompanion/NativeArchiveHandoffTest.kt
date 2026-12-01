package ch.bob.degirocompanion

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.util.zip.ZipFile

@RunWith(AndroidJUnit4::class)
class NativeArchiveHandoffTest {
    private val raw = "1\tBob synthetic row\n".repeat(120000).toByteArray()
    private val manifest = JSONObject().put("version", "bob-evidence-archive-v3")
        .put("scope", "reviewed-evidence-tables-not-full-database-backup")
        .put("evidenceDeleted", false).put("deletionPermitted", false).put("restoreVerified", false)
        .put("tables", JSONArray().put(JSONObject().put("file", "0.copy")
            .put("bytes", raw.size).put("rows", 120000).put("sha256", NativeArchiveCore.hash(raw))))
        .toString().toByteArray()
    private class FakeParts(private val metadata: ByteArray, private val bytes: ByteArray,
                            private val short: Boolean = false) : NativeArchiveHandoff.Parts {
        var calls = 0
        override fun manifest() = metadata
        override fun part(index: Int, offset: Long, length: Int): ByteArray {
            assertEquals(0, index)
            assertTrue(length <= 1024 * 1024)
            calls++
            return bytes.copyOfRange(offset.toInt(), offset.toInt() + length - if(short) 1 else 0)
        }
    }
    private fun grant(hash: String = NativeArchiveCore.hash(manifest), expiry: Long = 1100L) =
        NativeArchiveHandoff.Grant("a".repeat(32), "b".repeat(43), hash, expiry)
    private fun runWithDirectory(action: (File) -> Unit) {
        val dir = File(InstrumentationRegistry.getInstrumentation().targetContext.cacheDir,
            "native-handoff-test-" + java.util.UUID.randomUUID())
        check(dir.mkdir())
        try { action(dir) } finally { dir.deleteRecursively() }
    }

    @Test fun reconstructsThreeBoundedChunks() = runWithDirectory { dir ->
        val parts = FakeParts(manifest, raw)
        val (zipFile, proof) = NativeArchiveHandoff.receive(dir, grant(), parts, {false}, {1000L})
        assertEquals(3, parts.calls)
        assertEquals(raw.size.toLong(), proof.sourceBytes)
        ZipFile(zipFile).use { zip ->
            assertArrayEquals(raw, zip.getInputStream(zip.getEntry("0.copy")).use { it.readBytes() })
        }
    }

    @Test fun badManifestAndExpiredGrantDoNotFetchParts() = runWithDirectory { dir ->
        val parts = FakeParts(manifest, raw)
        assertThrows(IllegalArgumentException::class.java) {
            NativeArchiveHandoff.receive(dir, grant("0".repeat(64)), parts, {false}, {1000L})
        }
        assertThrows(IllegalStateException::class.java) {
            NativeArchiveHandoff.receive(dir, grant(expiry=999), parts, {false}, {1000L})
        }
        assertEquals(0, parts.calls)
        assertEquals(0, dir.listFiles()!!.size)
    }

    @Test fun rejectsCorruptAndShortChunks() = runWithDirectory { dir ->
        val bad = raw.copyOf().also { it[0] = 120 }
        for (parts in listOf(FakeParts(manifest, bad), FakeParts(manifest, raw, true))) {
            assertThrows(IllegalArgumentException::class.java) {
                NativeArchiveHandoff.receive(dir, grant(), parts, {false}, {1000L})
            }
            assertEquals(0, dir.listFiles()!!.size)
        }
    }
}
