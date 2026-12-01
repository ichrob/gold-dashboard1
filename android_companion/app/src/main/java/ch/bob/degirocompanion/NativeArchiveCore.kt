package ch.bob.degirocompanion

import java.io.File
import java.io.InputStream
import java.io.OutputStream
import java.security.MessageDigest
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import java.util.zip.ZipOutputStream

/** Bounded native ZIP core. Caller must bind parts to an authenticated manifest.
 * No network, shell, database, real-source deletion or restore authorization.
 * The output is a temporary file owned by the caller; never an existing archive.
 */
internal object NativeArchiveCore {
    const val MAX_BYTES = 16L * 1024 * 1024
    private const val BLOCK = 64 * 1024
    data class Part(val bytes: Long, val rows: Long, val sha256: String)
    data class Proof(val sourceBytes: Long, val archiveBytes: Long, val sha256: String)
    fun hex(bytes: ByteArray) = bytes.joinToString("") { "%02x".format(it.toInt() and 255) }
    fun hash(bytes: ByteArray) = hex(MessageDigest.getInstance("SHA-256").digest(bytes))

    private fun verify(input: InputStream, output: OutputStream?, part: Part, cancelled: () -> Boolean) {
        val digest = MessageDigest.getInstance("SHA-256")
        val buffer = ByteArray(BLOCK)
        var size = 0L
        var rows = 0L
        var last = -1
        input.use {
            while (true) {
                check(!cancelled()) { "cancelled" }
                val n = it.read(buffer)
                if (n < 0) break
                require(n > 0)
                size += n
                require(size <= part.bytes) { "segment-size" }
                digest.update(buffer, 0, n)
                for (i in 0 until n) if (buffer[i] == 10.toByte()) rows++
                last = buffer[n - 1].toInt()
                output?.write(buffer, 0, n)
            }
        }
        require(size == part.bytes && rows == part.rows &&
            hex(digest.digest()) == part.sha256 && (size == 0L || last == 10)) { "segment-proof" }
    }

    fun assembleTemporary(directory: File, manifest: ByteArray, expectedManifest: String,
                          parts: List<Part>, open: (Int) -> InputStream,
                          cancelled: () -> Boolean = { false }): Pair<File, Proof> {
        require(manifest.size in 1..(2 * 1024 * 1024) && hash(manifest) == expectedManifest)
        require(parts.size in 1..64 && parts.all {
            it.bytes in 0..MAX_BYTES && it.rows in 0..it.bytes &&
                Regex("[0-9a-f]{64}").matches(it.sha256)
        })
        val total = parts.sumOf { it.bytes }
        require(total <= MAX_BYTES && directory.isDirectory &&
            directory.usableSpace >= 2 * total + MAX_BYTES)
        val file = File.createTempFile("bob-native-archive-", ".zip", directory)
        var success = false
        try {
            ZipOutputStream(file.outputStream().buffered()).use { zip ->
                zip.setLevel(6)
                parts.forEachIndexed { index, part ->
                    check(!cancelled())
                    zip.putNextEntry(ZipEntry("$index.copy"))
                    verify(open(index), zip, part, cancelled)
                    zip.closeEntry()
                }
                zip.putNextEntry(ZipEntry("manifest.json"))
                zip.write(manifest)
                zip.closeEntry()
            }
            require(file.length() <= MAX_BYTES + 2 * 1024 * 1024)
            ZipFile(file).use { zip ->
                require(zip.size() == parts.size + 1)
                val metadata = requireNotNull(zip.getEntry("manifest.json"))
                require(metadata.size == manifest.size.toLong())
                require(zip.getInputStream(metadata).use { it.readBytes() }.contentEquals(manifest))
                parts.forEachIndexed { index, part ->
                    val entry = requireNotNull(zip.getEntry("$index.copy"))
                    require(entry.size == part.bytes)
                    verify(zip.getInputStream(entry), null, part, cancelled)
                }
            }
            val digest = MessageDigest.getInstance("SHA-256")
            file.inputStream().use {
                val buffer = ByteArray(BLOCK)
                while (true) {
                    check(!cancelled())
                    val n = it.read(buffer)
                    if (n < 0) break
                    digest.update(buffer, 0, n)
                }
            }
            success = true
            return file to Proof(total, file.length(), hex(digest.digest()))
        } finally {
            if (!success) file.delete()
        }
    }
}
