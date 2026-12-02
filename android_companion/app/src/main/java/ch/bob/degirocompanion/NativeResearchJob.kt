package ch.bob.degirocompanion

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import java.time.ZonedDateTime
import java.time.ZoneId

/** Local opt-in shadow scheduler; cannot claim, calculate or transmit research. */
internal object NativeResearchSchedule {
    const val JOB_ID = 8298
    const val INTERVAL_MS = 900_000L
    private const val PREF = "bob_native_research_shadow_v1"
    private val zone = ZoneId.of("Europe/Zurich")
    private fun prefs(c: Context) = c.getSharedPreferences(PREF, Context.MODE_PRIVATE)
    private fun scheduler(c: Context) = c.getSystemService(JobScheduler::class.java)
    fun enabled(c: Context) = prefs(c).getBoolean("enabled", false)
    fun jobInfo(c: Context) = JobInfo.Builder(JOB_ID, ComponentName(c, NativeResearchJob::class.java))
        .setRequiredNetworkType(JobInfo.NETWORK_TYPE_UNMETERED)
        .setRequiresCharging(false)
        .setRequiresBatteryNotLow(true)
        .setPersisted(true)
        .setPeriodic(INTERVAL_MS)
        .build()

    fun enable(c: Context): Boolean {
        val p = prefs(c)
        if (!p.edit().putBoolean("enabled", true).commit()) return false
        val accepted = runCatching { scheduler(c).schedule(jobInfo(c)) == JobScheduler.RESULT_SUCCESS }
            .getOrDefault(false)
        if (!accepted) p.edit().putBoolean("enabled", false).commit()
        return accepted
    }

    fun stop(c: Context) {
        prefs(c).edit().putBoolean("enabled", false).commit()
        scheduler(c).cancel(JOB_ID)
    }

    fun status(c: Context): String {
        val p = prefs(c)
        val state = when {
            !enabled(c) -> "Aus"
            scheduler(c).getPendingJob(JOB_ID) == null -> "Nicht eingeplant"
            else -> "Eingeplant"
        }
        return "Forschung · nativer Test: $state · keine Berechnung. Letzter Start: " +
            (p.getString("lastStart", null) ?: "noch keiner") +
            " · letztes Werktagsfenster: " + (p.getString("lastWindow", null) ?: "noch keines")
    }

    // Only technical scheduling evidence, never a research result.
    // Included in the existing opt-in phone diagnostic snapshot.
    fun diagnostic(c: Context, observed: java.time.Instant = java.time.Instant.now()): org.json.JSONObject {
        val p = prefs(c)
        val active = p.getBoolean("enabled", false)
        val registered = active && scheduler(c).getPendingJob(JOB_ID) != null
        fun receiptTime(key: String): Long? = runCatching {
            val raw = p.getString(key, null) ?: return@runCatching null
            ZonedDateTime.parse(raw).toInstant().toEpochMilli().takeIf {
                it in 1577836800000L..(observed.toEpochMilli()+60000L)
            }
        }.getOrNull()
        val start = receiptTime("lastStart")
        val window = receiptTime("lastWindow")?.takeIf {
            start != null && it <= start &&
                java.time.Instant.ofEpochMilli(it).atZone(zone).let { local ->
                    local.dayOfWeek.value <= 5 && local.hour == 20
                }
        }
        return org.json.JSONObject()
            .put("enabled", active)
            .put("scheduled", registered)
            .put("lastStartMs", start ?: org.json.JSONObject.NULL)
            .put("lastWindowMs", window ?: org.json.JSONObject.NULL)
    }

    fun record(c: Context, id: Int, now: ZonedDateTime = ZonedDateTime.now(zone)): Boolean {
        if (id != JOB_ID || !enabled(c)) return false
        val local = now.withZoneSameInstant(zone)
        val edit = prefs(c).edit().putString("lastStart", local.toString())
        if (local.dayOfWeek.value <= 5 && local.hour == 20)
            edit.putString("lastWindow", local.toString())
        return edit.commit()
    }
}

class NativeResearchJob : JobService() {
    override fun onStartJob(params: JobParameters): Boolean {
        NativeResearchSchedule.record(this, params.jobId)
        return false
    }
    override fun onStopJob(params: JobParameters): Boolean = false
}
