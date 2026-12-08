package ch.bob.degirocompanion

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import java.time.ZonedDateTime
import java.time.ZoneId

/** Existing shadow registrations require separate local consent for execution. */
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

    fun executeEnabled(c: Context) = enabled(c) && prefs(c).getBoolean("execute", false)

    fun enableExecution(c: Context): Boolean {
        if (!enable(c)) return false
        return prefs(c).edit().putBoolean("execute", true).commit()
    }

    fun outcome(c: Context, message: String) {
        prefs(c).edit().putString("lastResult", message).apply()
    }

    private val windowCodes = setOf("pending", "not-enabled", "window", "resources", "sign",
        "mode-http", "mode-schema", "paused", "normal-blocked", "claim-http", "claim-empty",
        "claim-schema", "page-http", "page-schema", "compute", "report-http",
        "local-store", "scheduler-stop", "completed", "unknown")

    // Keep a separate bounded receipt for the latest eligible window, not the latest timer tick.
    @Synchronized fun windowOutcome(c: Context, started: ZonedDateTime, code: String,
                                    ended: java.time.Instant = java.time.Instant.now()): Boolean {
        val p = prefs(c)
        val start = started.withZoneSameInstant(zone)
        if (code !in windowCodes || code == "pending" ||
            p.getString("lastWindow", null) != start.toString() ||
            p.getString("windowResult", null) != "pending" ||
            ended.isBefore(start.toInstant())) return false
        return p.edit().putString("windowResult", code)
            .putLong("windowEndMs", ended.toEpochMilli()).commit()
    }

    // Local-only until the existing strict opt-in receiver supports these fields.
    fun windowReceipt(c: Context, observed: java.time.Instant = java.time.Instant.now()): org.json.JSONObject? {
        val p = prefs(c)
        val start = runCatching { ZonedDateTime.parse(p.getString("lastWindow", null) ?: return null)
            .toInstant().toEpochMilli() }.getOrNull() ?: return null
        val code = p.getString("windowResult", null) ?: return null
        val end = p.getLong("windowEndMs", 0L)
        if (code !in windowCodes || start !in 1577836800000L..(observed.toEpochMilli()+60000L) ||
            (code == "pending" && end != 0L) ||
            (code != "pending" && end !in start..(observed.toEpochMilli()+60000L))) return null
        return org.json.JSONObject().put("startMs", start).put("code", code)
            .put("endMs", if (end == 0L) org.json.JSONObject.NULL else end)
    }

    fun stop(c: Context) {
        prefs(c).edit().putBoolean("enabled", false).putBoolean("execute", false).commit()
        scheduler(c).cancel(JOB_ID)
    }

    fun status(c: Context): String {
        val p = prefs(c)
        val state = when {
            !enabled(c) -> "Aus"
            scheduler(c).getPendingJob(JOB_ID) == null -> "Nicht eingeplant"
            else -> "Eingeplant"
        }
        val mode = if (executeEnabled(c)) "Geräteberechnung" else "Planertest"
        return "Forschung · $mode · $state · " + (p.getString("lastResult", null) ?: "keine Ergebnisquittung") + ". Letzter Start: " +
            (p.getString("lastStart", null) ?: "noch keiner") +
            " · letztes Werktagsfenster: " + (p.getString("lastWindow", null) ?: "noch keines") +
            " · Fensterquittung: " + (windowReceipt(c)?.optString("code") ?: "keine")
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
            .apply {
                if (executeEnabled(c)) runCatching { ResearchIdentity.publicKey() }
                    .getOrNull()?.let { put("pairingPublicKey", it) }
            }
    }

    @Synchronized fun record(c: Context, id: Int, now: ZonedDateTime = ZonedDateTime.now(zone)): Boolean {
        if (id != JOB_ID || !enabled(c)) return false
        val local = now.withZoneSameInstant(zone)
        val edit = prefs(c).edit().putString("lastStart", local.toString())
            .putString("lastResult", "Planerstart · ausstehend")
        if (local.dayOfWeek.value <= 5 && local.hour == 20)
            edit.putString("lastWindow", local.toString()).putString("windowResult", "pending")
                .remove("windowEndMs")
        return edit.commit()
    }
}

class NativeResearchJob : JobService() {
    private var current: java.util.concurrent.atomic.AtomicBoolean? = null
    private var currentStart: ZonedDateTime? = null
    override fun onStartJob(params: JobParameters): Boolean {
        val now = ZonedDateTime.now(ZoneId.of("Europe/Zurich"))
        if (params.jobId != NativeResearchSchedule.JOB_ID || !NativeResearchSchedule.enabled(this)) return false
        current?.set(false)
        currentStart?.let { NativeResearchSchedule.windowOutcome(this, it, "scheduler-stop") }
        current = null
        currentStart = null
        if (!NativeResearchSchedule.record(this, params.jobId, now)) return false
        if (!NativeResearchSchedule.executeEnabled(this)) {
            NativeResearchSchedule.outcome(this, "Planerstart · keine Ausführungsfreigabe")
            NativeResearchSchedule.windowOutcome(this, now, "not-enabled")
            return false
        }
        if (now.hour != 20 || now.dayOfWeek.value > 5) {
            NativeResearchSchedule.outcome(this, "Planerstart · außerhalb des Forschungsfensters")
            return false
        }
        val active = java.util.concurrent.atomic.AtomicBoolean(true)
        current = active
        currentStart = now
        Thread {
            val runner = NativeResearchRun(applicationContext) {
                active.get() && NativeResearchSchedule.executeEnabled(this)
            }
            var failurePhase: String? = null
            val result = try {
                runner.run()
            } catch (e: Exception) {
                failurePhase = runner.phase
                "Ausführung zurückgestellt · " + runner.phase
            }
            val code = failurePhase ?: when {
                result.startsWith("Samsung-Pilotbericht gespeichert · ") -> "completed"
                result == "Forschung pausiert" -> "paused"
                result == "Externer Normalpfad noch nicht freigegeben" -> "normal-blocked"
                result.endsWith("· claim-empty") -> "claim-empty"
                result.endsWith("· mode-schema") -> "mode-schema"
                result == "Außerhalb des Forschungsfensters" -> "window"
                else -> "unknown"
            }
            android.os.Handler(mainLooper).post {
                if (current === active && active.get()) {
                    NativeResearchSchedule.outcome(this, result)
                    NativeResearchSchedule.windowOutcome(this, now, code)
                    current = null
                    currentStart = null
                    jobFinished(params, false)
                }
            }
        }.start()
        return true
    }
    override fun onStopJob(params: JobParameters): Boolean {
        if (current != null) {
            current?.set(false)
            current = null
            currentStart?.let { NativeResearchSchedule.windowOutcome(this, it, "scheduler-stop") }
            currentStart = null
            NativeResearchSchedule.outcome(this, "Ausführung gestoppt · scheduler-stop")
        }
        return false
    }
}
