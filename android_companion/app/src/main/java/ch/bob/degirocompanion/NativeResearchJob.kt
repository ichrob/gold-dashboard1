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

    private const val WINDOW_RECEIPTS = "windowReceiptsV1"
    private const val MAX_WINDOW_RECEIPTS = 8

    private fun validWindowReceipt(receipt: org.json.JSONObject, observed: java.time.Instant): Boolean {
        val start = receipt.optLong("startMs", 0L)
        val code = receipt.optString("code", "")
        val end = receipt.optLong("endMs", 0L)
        val upper = observed.toEpochMilli() + 60000L
        return code in windowCodes && start in 1577836800000L..upper &&
            java.time.Instant.ofEpochMilli(start).atZone(zone).let { it.dayOfWeek.value <= 5 && it.hour == 20 } &&
            ((code == "pending" && receipt.isNull("endMs")) ||
                (code != "pending" && end in start..upper))
    }

    private fun receipt(startMs: Long, code: String, endMs: Long = 0L) =
        org.json.JSONObject().put("startMs", startMs).put("code", code)
            .put("endMs", if (endMs == 0L) org.json.JSONObject.NULL else endMs)

    // Local-only bounded history of eligible starts, not ordinary 15-minute ticks.
    // The legacy singleton is imported only before the ring has first been written.
    @Synchronized fun windowReceipts(c: Context, observed: java.time.Instant = java.time.Instant.now()): List<org.json.JSONObject> {
        val p = prefs(c)
        val raw = p.getString(WINDOW_RECEIPTS, null)
        if (raw != null) {
            val entries = runCatching { org.json.JSONArray(raw) }.getOrNull() ?: return emptyList()
            if (entries.length() > MAX_WINDOW_RECEIPTS) return emptyList()
            return (0 until entries.length()).mapNotNull { entries.optJSONObject(it) }
                .filter { validWindowReceipt(it, observed) }
                .map { receipt(it.getLong("startMs"), it.getString("code"), it.optLong("endMs", 0L)) }
        }
        val start = runCatching { ZonedDateTime.parse(p.getString("lastWindow", null) ?: return emptyList())
            .toInstant().toEpochMilli() }.getOrNull() ?: return emptyList()
        val code = p.getString("windowResult", null) ?: return emptyList()
        val legacy = receipt(start, code, p.getLong("windowEndMs", 0L))
        return if (validWindowReceipt(legacy, observed)) listOf(legacy) else emptyList()
    }

    private fun encodeReceipts(receipts: List<org.json.JSONObject>) =
        org.json.JSONArray().apply { receipts.forEach { put(it) } }.toString()

    @Synchronized fun windowOutcome(c: Context, started: ZonedDateTime, code: String,
                                    ended: java.time.Instant = java.time.Instant.now()): Boolean {
        val p = prefs(c)
        val start = started.withZoneSameInstant(zone)
        if (code !in windowCodes || code == "pending" ||
            p.getString("lastWindow", null) != start.toString() ||
            ended.isBefore(start.toInstant())) return false
        val entries = windowReceipts(c, ended)
        val startMs = start.toInstant().toEpochMilli()
        val newest = entries.lastOrNull() ?: return false
        if (newest.getLong("startMs") != startMs || newest.getString("code") != "pending") return false
        val finished = receipt(startMs, code, ended.toEpochMilli())
        return p.edit().putString(WINDOW_RECEIPTS, encodeReceipts(entries.dropLast(1) + finished))
            .putString("windowResult", code)
            .putLong("windowEndMs", ended.toEpochMilli()).commit()
    }

    fun windowReceipt(c: Context, observed: java.time.Instant = java.time.Instant.now()): org.json.JSONObject? =
        windowReceipts(c, observed).lastOrNull()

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
            " · Fensterquittung: " + windowReceipts(c).joinToString("; ") {
                val start = java.time.Instant.ofEpochMilli(it.getLong("startMs")).atZone(zone).toLocalTime()
                val end = if (it.isNull("endMs")) "ausstehend" else
                    java.time.Instant.ofEpochMilli(it.getLong("endMs")).atZone(zone).toLocalTime().toString()
                "$start → $end · ${it.getString("code")}"
            }.ifEmpty { "keine" }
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
        if (local.dayOfWeek.value <= 5 && local.hour == 20) {
            val startMs = local.toInstant().toEpochMilli()
            val p = prefs(c)
            val prior = runCatching { p.getString("lastWindow", null)?.let { ZonedDateTime.parse(it) } }.getOrNull()
            // Do not replace the history on a duplicate or backwards device-clock start.
            if (prior != null && !local.toInstant().isAfter(prior.toInstant())) return false
            if (prior?.withZoneSameInstant(zone)?.toLocalDate() == local.toLocalDate() &&
                p.getLong("windowEndMs", 0L) > startMs) return false
            val entries = windowReceipts(c, local.toInstant()).filter {
                java.time.Instant.ofEpochMilli(it.getLong("startMs")).atZone(zone).toLocalDate() == local.toLocalDate()
            }
            // A repeated callback for the exact same start must not overwrite its receipt.
            if (entries.any { it.getLong("startMs") == startMs }) return false
            val next = (entries + receipt(startMs, "pending")).takeLast(MAX_WINDOW_RECEIPTS)
            edit.putString(WINDOW_RECEIPTS, encodeReceipts(next))
                .putString("lastWindow", local.toString()).putString("windowResult", "pending")
                .remove("windowEndMs")
        }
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
