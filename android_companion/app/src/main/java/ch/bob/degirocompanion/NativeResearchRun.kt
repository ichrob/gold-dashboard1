package ch.bob.degirocompanion

import android.app.ActivityManager
import android.content.Context
import android.os.SystemClock
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.net.URL
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.MessageDigest
import java.security.PrivateKey
import java.security.Signature
import java.time.Instant
import java.time.ZoneId
import java.util.UUID
import javax.net.ssl.HttpsURLConnection

internal object ResearchIdentity {
    private const val alias = "bob-native-research-v1"
    private fun store() = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
    @Synchronized fun publicKey(): String {
        if (!store().containsAlias(alias)) {
            val generator = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_RSA, "AndroidKeyStore")
            generator.initialize(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_SIGN)
                .setKeySize(2048).setDigests(KeyProperties.DIGEST_SHA256)
                .setSignaturePaddings(KeyProperties.SIGNATURE_PADDING_RSA_PKCS1).build())
            generator.generateKeyPair()
        }
        return Base64.encodeToString(store().getCertificate(alias).publicKey.encoded, Base64.NO_WRAP)
    }
    fun sign(message: String): String {
        val signer = Signature.getInstance("SHA256withRSA")
        signer.initSign(store().getKey(alias, null) as PrivateKey)
        signer.update(message.toByteArray(Charsets.UTF_8))
        return Base64.encodeToString(signer.sign(), Base64.NO_WRAP)
    }
}

// Native execution is external-only. The dispatcher must explicitly authorize a pilot.
internal fun nativeResearchMode(body: String?): String {
    val mode = runCatching { JSONObject(checkNotNull(body)).opt("mode") }.getOrNull()
    return when (mode) {
        "pilot" -> "pilot"
        "paused" -> "paused"
        "normal" -> "normal-blocked"
        else -> "invalid"
    }
}

class NativeResearchRun(private val context: Context, private val active: () -> Boolean) {
    companion object {
        fun savedPilot(context: Context) = java.io.File(context.noBackupFilesDir, "research-pilot.json.gz")
    }

    // Closed set of technical phases; never report response bodies, URLs or secrets.
    internal var phase: String = "window"
        private set
    private val deadline = SystemClock.elapsedRealtime() + 540_000
    private var day = ""
    private var lease = ""
    private var cutoff = 0L
    private var manifest = ""
    private val dispatch = "https://bob-intraday-dispatch.robsimon.workers.dev"

    fun checkResources() {
        check(active() && SystemClock.elapsedRealtime() < deadline)
        val memory = ActivityManager.MemoryInfo()
        context.getSystemService(ActivityManager::class.java).getMemoryInfo(memory)
        check(!memory.lowMemory && memory.availMem >= 512L * 1024 * 1024)
    }

    private fun post(path: String, body: JSONObject? = null, raw: ByteArray? = null): String? {
        phase = "resources"
        checkResources()
        val requestPhase = when {
            path == "/native/mode" -> "mode-http"
            path == "/native/pilot/claim" -> "claim-http"
            path.startsWith("/native/pilot/page?") -> "page-http"
            path.startsWith("/native/pilot/report?") -> "report-http"
            else -> error("unsupported native research route")
        }
        val payload = raw ?: body?.toString()?.toByteArray(Charsets.UTF_8) ?: ByteArray(0)
        val stamp = Instant.now().epochSecond.toString()
        val message = listOf(stamp,"POST",path,day,lease)
        phase = "sign"
        val signature = ResearchIdentity.sign(message.joinToString("\n"))
        phase = requestPhase
        val conn = URL(dispatch + path).openConnection() as HttpsURLConnection
        try {
            conn.requestMethod = "POST"
            conn.instanceFollowRedirects = false
            conn.connectTimeout = 8000
            conn.readTimeout = 10000
            conn.doOutput = true
            conn.setFixedLengthStreamingMode(payload.size)
            conn.setRequestProperty("Content-Type","application/json")
            conn.setRequestProperty("X-Bob-Research-Executor","bob-handy")
            conn.setRequestProperty("X-Device-Time",stamp)
            conn.setRequestProperty("X-Device-Signature",signature)
            if (lease.isNotEmpty()) {
                conn.setRequestProperty("X-Report-Day",day)
                conn.setRequestProperty("X-Report-Lease",lease)
            }
            conn.outputStream.use { it.write(payload) }
            val status = conn.responseCode
            if (status == 204) return null
            check(status == 200) { if (path == "/native/mode") "mode-http" else "request-http" }
            val out = ByteArrayOutputStream()
            val limit = if (path.startsWith("/native/page?") || path.startsWith("/native/pilot/page?")) 1_500_000 else 131072
            conn.inputStream.use { input ->
                val buf = ByteArray(16384)
                while (true) {
                    val n = input.read(buf)
                    if (n < 0) break
                    check(n <= limit - out.size() && active())
                    out.write(buf,0,n)
                }
            }
            return out.toString("UTF-8")
        } finally { conn.disconnect() }
    }

    fun page(before: Long): String {
        val text = checkNotNull(post("/native/pilot/page?before=" + before))
        phase = "page-schema"
        val page = JSONObject(text)
        check(page.getString("manifest") == manifest &&
            Instant.parse(page.getString("asOf")).epochSecond == cutoff)
        phase = "compute"
        return text
    }

    fun run(): String {
        val now = Instant.now().atZone(ZoneId.of("Europe/Zurich"))
        if (now.hour != 20 || now.dayOfWeek.value > 5) return "Außerhalb des Forschungsfensters"
        cutoff = now.toEpochSecond()
        val response = post("/native/mode")
        phase = "mode-schema"
        return when (nativeResearchMode(response)) {
            "pilot" -> runPilot(now)
            "paused" -> "Forschung pausiert"
            "normal-blocked" -> "Externer Normalpfad noch nicht freigegeben"
            else -> "Ausführung zurückgestellt · mode-schema"
        }
    }

    private fun calculate(previous: String): String {
        checkResources()
        synchronized(Python::class.java) {
            if (!Python.isStarted()) Python.start(AndroidPlatform(context.applicationContext))
        }
        val result = Python.getInstance().getModule("bob_native_research").callAttr(
            "run", this, cutoff, previous).toString()
        checkResources()
        return result
    }

    private fun runPilot(now: java.time.ZonedDateTime): String {
        val claim = post("/native/pilot/claim") ?: return "Kein neuer Pilotauftrag · claim-empty"
        phase = "claim-schema"
        val job = JSONObject(claim)
        day = job.getString("day")
        lease = UUID.fromString(job.getString("lease")).toString()
        cutoff = job.getLong("cutoff")
        manifest = job.getString("manifest")
        check(day == now.toLocalDate().toString() && cutoff in 1L..now.toEpochSecond() &&
            manifest.matches(Regex("[a-f0-9]{64}")) && job.has("previous"))
        phase = "compute"
        val report = calculate(job.get("previous").toString()).toByteArray(Charsets.UTF_8)
        val digest = MessageDigest.getInstance("SHA-256").digest(report).joinToString("") { "%02x".format(it) }
        check(post("/native/pilot/report?sha=" + digest, raw = report) == null)
        phase = "local-store"
        val saved = android.util.AtomicFile(savedPilot(context))
        val output = saved.startWrite()
        try {
            val compressed = ByteArrayOutputStream()
            java.util.zip.GZIPOutputStream(compressed).use { it.write(report) }
            output.write(compressed.toByteArray())
            saved.finishWrite(output)
        } catch (e: Exception) {
            saved.failWrite(output)
            throw e
        }
        return "Samsung-Pilotbericht gespeichert · " + day
    }
}
