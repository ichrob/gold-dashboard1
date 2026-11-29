package ch.bob.degirocompanion

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import android.os.Handler
import android.os.Looper
import java.time.LocalDate
import java.time.ZoneId
import java.time.Instant
import java.util.concurrent.atomic.AtomicBoolean
import org.json.JSONObject
import org.json.JSONArray

/** Opt-in local background pilot. No production dispatch/transfer yet. */
internal object NativeArchiveMaintenance {
    private const val PREF = "bob_native_archive_maintenance_v1"
    const val PERIODIC = 8296
    const val TEST = 8297
    private val zone = ZoneId.of("Europe/Zurich")
    private fun prefs(context: Context) = context.getSharedPreferences(PREF, Context.MODE_PRIVATE)
    private fun scheduler(context: Context) = context.getSystemService(JobScheduler::class.java)
    fun enabled(context: Context) = prefs(context).getBoolean("enabled", false)
    fun weekend(day: LocalDate) = day.dayOfWeek.value >= 6
    fun status(context: Context): String {
        val p = prefs(context)
        val queued = scheduler(context).getPendingJob(PERIODIC) != null
        val state = if (enabled(context) && queued) "Automatik eingeplant"
            else if (enabled(context)) "Automatik nicht eingeplant" else "Automatik AUS"
        return "$state · nur lokaler Archivtest. " +
            (p.getString("last", null) ?: "Noch kein Testnachweis.")
    }
    fun enable(context: Context): Boolean {
        val info = JobInfo.Builder(PERIODIC, ComponentName(context, NativeArchiveJob::class.java))
            .setRequiredNetworkType(JobInfo.NETWORK_TYPE_UNMETERED)
            .setRequiresCharging(true)
            .setRequiresStorageNotLow(true)
            .setPersisted(true)
            .setPeriodic(24L * 60 * 60 * 1000, 4L * 60 * 60 * 1000)
            .build()
        val p = prefs(context)
        if (!p.edit().putBoolean("enabled", true).commit()) return false
        val accepted = scheduler(context).schedule(info) == JobScheduler.RESULT_SUCCESS
        if (!accepted) p.edit().putBoolean("enabled", false).commit()
        return accepted
    }
    fun test(context: Context): Boolean {
        if (!enabled(context)) return false
        if (scheduler(context).getPendingJob(TEST) != null) return true
        val info = JobInfo.Builder(TEST, ComponentName(context, NativeArchiveJob::class.java))
            .setRequiresStorageNotLow(true).setMinimumLatency(0).build()
        return scheduler(context).schedule(info) == JobScheduler.RESULT_SUCCESS
    }
    fun stop(context: Context) {
        prefs(context).edit().putBoolean("enabled", false).commit()
        scheduler(context).cancel(PERIODIC)
        scheduler(context).cancel(TEST)
    }
    fun allowed(context: Context, jobId: Int) = enabled(context) &&
        (jobId == TEST || (jobId == PERIODIC && weekend(LocalDate.now(zone))))
    fun report(context: Context, value: String) {
        if (enabled(context)) prefs(context).edit().putString("last", value).apply()
    }
}

class NativeArchiveJob : JobService() {
    companion object { private val busy = AtomicBoolean(false) }
    private val active = mutableMapOf<Int, AtomicBoolean>()
    override fun onStartJob(params: JobParameters): Boolean {
        if (!NativeArchiveMaintenance.allowed(this, params.jobId) ||
            !busy.compareAndSet(false, true)) return false
        val cancelled = AtomicBoolean(false)
        active[params.jobId] = cancelled
        val context = applicationContext
        Thread {
            val abort = { cancelled.get() || !NativeArchiveMaintenance.enabled(context) }
            val report = try {
                // A fixed synthetic package only. Never enumerate device files.
                val raw = "1\tBob synthetic archive\n".repeat(20000).toByteArray(Charsets.UTF_8)
                val hash = NativeArchiveCore.hash(raw)
                val metadata = JSONObject().put("version", "bob-evidence-archive-v3")
                    .put("scope", "reviewed-evidence-tables-not-full-database-backup")
                    .put("evidenceDeleted", false).put("deletionPermitted", false)
                    .put("restoreVerified", false)
                    .put("tables", JSONArray().put(JSONObject().put("file", "0.copy")
                        .put("bytes", raw.size).put("rows", 20000).put("sha256", hash)))
                    .toString().toByteArray(Charsets.UTF_8)
                val (archive, proof) = NativeArchiveCore.assembleTemporary(context.cacheDir,
                    metadata, NativeArchiveCore.hash(metadata),
                    listOf(NativeArchiveCore.Part(raw.size.toLong(), 20000L, hash)),
                    { raw.inputStream() }, abort)
                try {
                    check(!abort())
                    "Synthetischer ZIP-Test: ${proof.sourceBytes} → ${proof.archiveBytes} Bytes; SHA-256 geprüft."
                } finally { archive.delete() }
            } catch (_: Exception) {
                "Lokaler Archivtest nicht abgeschlossen."
            } finally { busy.set(false) }
            Handler(Looper.getMainLooper()).post {
                if (active[params.jobId] === cancelled) {
                    active.remove(params.jobId)
                    if (!abort()) NativeArchiveMaintenance.report(context, "${Instant.now()} · $report")
                    jobFinished(params, false)
                }
            }
        }.start()
        return true
    }
    override fun onStopJob(params: JobParameters): Boolean {
        active.remove(params.jobId)?.set(true)
        return false
    }
}
