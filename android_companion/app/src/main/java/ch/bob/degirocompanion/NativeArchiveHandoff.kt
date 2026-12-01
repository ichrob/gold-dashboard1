package ch.bob.degirocompanion

import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.InputStream
import java.net.URL
import javax.net.ssl.HttpsURLConnection

/** Native receiver. A separate authenticated control channel must issue the
 * job-specific grant; the diagnostics credential is never an archive grant.
 * Not scheduled for production until consent, delivery and restore are verified.
 */
internal object NativeArchiveHandoff {
    private const val BASE = "https://bob-push-service.onrender.com/archive-handoff/v1/"
    private const val MAX_MANIFEST = 2 * 1024 * 1024
    private const val CHUNK = 1024 * 1024
    private val idPattern = Regex("[0-9a-f]{32}")
    private val hashPattern = Regex("[0-9a-f]{64}")
    private val grantPattern = Regex("[A-Za-z0-9_-]{43,128}")

    class Grant(val jobId: String, internal val bearer: String,
                val manifestSha256: String, val expiresAt: Long) {
        init {
            require(idPattern.matches(jobId) && grantPattern.matches(bearer) &&
                hashPattern.matches(manifestSha256))
        }
        fun valid(now: Long): Boolean = expiresAt > now && expiresAt - now <= 300L
    }

    interface Parts {
        fun manifest(): ByteArray
        fun part(index: Int, offset: Long, length: Int): ByteArray
    }

    class HttpsParts(private val grant: Grant, private val cancelled: () -> Boolean) : Parts {
        private fun request(suffix: String, limit: Int, exact: Boolean): ByteArray {
            val now = System.currentTimeMillis() / 1000
            check(grant.valid(now) && !cancelled())
            val conn = URL(BASE + grant.jobId + suffix).openConnection() as HttpsURLConnection
            try {
                conn.instanceFollowRedirects = false
                conn.requestMethod = "GET"
                conn.connectTimeout = 8000
                conn.readTimeout = 8000
                conn.useCaches = false
                conn.setRequestProperty("Authorization", "Bearer " + grant.bearer)
                conn.setRequestProperty("Accept", "application/octet-stream")
                conn.setRequestProperty("Accept-Encoding", "identity")
                conn.setRequestProperty("Cache-Control", "no-store")
                check(conn.responseCode == 200)
                val rawLength = conn.getHeaderField("Content-Length") ?: error("length")
                require(Regex("[0-9]{1,9}").matches(rawLength))
                val size = rawLength.toInt()
                require(size in 1..limit && (!exact || size == limit))
                require(conn.getHeaderField("Transfer-Encoding") == null &&
                    (conn.getHeaderField("Content-Encoding") ?: "identity") == "identity" &&
                    conn.getHeaderField("Content-Type") == "application/octet-stream")
                val result = ByteArrayOutputStream(size)
                conn.inputStream.use { input ->
                    val buffer = ByteArray(64 * 1024)
                    while (result.size() < size) {
                        check(!cancelled() && grant.valid(System.currentTimeMillis() / 1000))
                        val n = input.read(buffer, 0, minOf(buffer.size, size - result.size()))
                        require(n > 0)
                        result.write(buffer, 0, n)
                    }
                }
                check(!cancelled() && grant.valid(System.currentTimeMillis() / 1000))
                return result.toByteArray()
            } finally { conn.disconnect() }
        }
        override fun manifest() = request("/manifest", MAX_MANIFEST, false)
        override fun part(index: Int, offset: Long, length: Int): ByteArray {
            require(index in 0..63 && offset >= 0 && length in 1..CHUNK &&
                offset <= NativeArchiveCore.MAX_BYTES - length)
            return request("/segment/$index/$offset/$length", length, true)
        }
    }

    private fun integer(obj: JSONObject, key: String): Long {
        val v = obj.get(key)
        require(v is Int || v is Long)
        return (v as Number).toLong()
    }

    private fun parse(raw: ByteArray, hash: String): List<NativeArchiveCore.Part> {
        require(raw.size in 1..MAX_MANIFEST && NativeArchiveCore.hash(raw) == hash)
        val obj = JSONObject(String(raw, Charsets.UTF_8))
        require(obj.get("version") == "bob-evidence-archive-v3" &&
            obj.get("scope") == "reviewed-evidence-tables-not-full-database-backup" &&
            obj.get("evidenceDeleted") == false && obj.get("deletionPermitted") == false &&
            obj.get("restoreVerified") == false)
        val rows = obj.getJSONArray("tables")
        require(rows.length() in 1..64)
        var total = 0L
        return (0 until rows.length()).map { i ->
            val item = rows.getJSONObject(i)
            require(item.get("file") == "$i.copy")
            val bytes = integer(item, "bytes")
            val count = integer(item, "rows")
            val sha = item.get("sha256")
            require(bytes in 0..NativeArchiveCore.MAX_BYTES && count in 0..bytes &&
                sha is String && hashPattern.matches(sha))
            total += bytes
            require(total <= NativeArchiveCore.MAX_BYTES)
            NativeArchiveCore.Part(bytes, count, sha)
        }
    }

    /** Holds at most one network chunk in addition to the ZIP stream buffer.
     * The manifest hash binds every segment; no caller-supplied table proofs.
     * The returned ZIP is a private temporary file, not upload/restore proof.
     */
    fun receive(directory: File, grant: Grant, parts: Parts,
                cancelled: () -> Boolean,
                now: () -> Long = { System.currentTimeMillis() / 1000 }):
        Pair<File, NativeArchiveCore.Proof> {
        val abort = { cancelled() || !grant.valid(now()) }
        check(!abort())
        val manifest = parts.manifest()
        check(!abort())
        val proofs = parse(manifest, grant.manifestSha256)
        return NativeArchiveCore.assembleTemporary(directory, manifest, grant.manifestSha256,
            proofs, { index ->
                val size = proofs[index].bytes
                object : InputStream() {
                    private var offset = 0L
                    private var position = 0
                    private var chunk = ByteArray(0)
                    override fun read(): Int {
                        val b = ByteArray(1)
                        return if (read(b, 0, 1) == -1) -1 else b[0].toInt() and 255
                    }
                    override fun read(b: ByteArray, off: Int, len: Int): Int {
                        if (len == 0) return 0
                        check(!abort())
                        if (offset >= size) return -1
                        if (position == chunk.size) {
                            val n = minOf(CHUNK.toLong(), size - offset).toInt()
                            chunk = parts.part(index, offset, n)
                            require(chunk.size == n) { "short archive chunk" }
                            position = 0
                        }
                        val n = minOf(len, chunk.size - position)
                        chunk.copyInto(b, off, position, position + n)
                        position += n
                        offset += n
                        return n
                    }
                }
            }, abort)
    }
}
