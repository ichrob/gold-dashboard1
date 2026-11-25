package ch.bob.degirocompanion

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import org.json.JSONArray
import org.json.JSONObject
import java.time.LocalDateTime

/** Daily reminders only. No background accessibility, app launch or order authority. */
internal object WorkflowReminders {
    private const val JOB = 804271
    private const val CHANNEL = "bob_workflow_reminders"
    private fun prefs(c: Context) = c.getSharedPreferences("workflow_reminders_v1", Context.MODE_PRIVATE)
    fun ensureScheduled(c: Context): Boolean {
        val scheduler = c.getSystemService(JobScheduler::class.java) ?: return false
        if (scheduler.getPendingJob(JOB) != null) return true
        val job = JobInfo.Builder(JOB, ComponentName(c, WorkflowReminderJob::class.java))
            .setPersisted(true).setPeriodic(15 * 60 * 1000L).build()
        return scheduler.schedule(job) == JobScheduler.RESULT_SUCCESS
    }
    fun time(c: Context, key: String) = prefs(c).getString(key, null)?.substringBefore('|')
    fun days(c: Context, key: String) = prefs(c).getString(key,null)?.split('|')?.getOrNull(2) ?: "1234567"
    fun dayLabel(c: Context, key: String): String {
        val mask = days(c, key)
        return if (mask == "1234567") "Täglich" else java.time.DayOfWeek.values()
            .filter { mask.contains(it.value.toString()) }
            .joinToString(" ") { it.getDisplayName(java.time.format.TextStyle.SHORT, java.util.Locale.GERMAN) }
    }
    fun all(c: Context) = prefs(c).all.keys.sorted()
    fun remove(c: Context, key: String): Boolean {
        val ok = prefs(c).edit().remove(key).commit()
        return ok
    }
    fun save(c: Context, key: String, hour: Int, minute: Int, mask: String = "1234567"): Boolean {
        if (!mask.matches(Regex("[1-7]{1,7}")) || mask.toSet().size != mask.length || !WorkflowNamedActions.validName(key) || hour !in 0..23 || minute !in 0..59) return false
        val now = LocalDateTime.now()
        val time = "%02d:%02d".format(java.util.Locale.ROOT, hour, minute)
        val last = if (now.hour * 60 + now.minute >= hour * 60 + minute) now.toLocalDate().toString() else ""
        if (!ensureScheduled(c)) return false
        return prefs(c).edit().putString(key, "$time|$last|$mask").commit()
    }
    fun deliver(c: Context) {
        val manager = c.getSystemService(NotificationManager::class.java) ?: return
        manager.createNotificationChannel(NotificationChannel(CHANNEL, "Bob Arbeitsabläufe", NotificationManager.IMPORTANCE_DEFAULT))
        if (!manager.areNotificationsEnabled() || manager.getNotificationChannel(CHANNEL)?.importance == NotificationManager.IMPORTANCE_NONE) return
        val now = LocalDateTime.now()
        val day = now.toLocalDate().toString()
        val library = c.getSharedPreferences("local_workflows_v1", Context.MODE_PRIVATE)
        val due = prefs(c).all.mapNotNull { (key, raw) ->
            val parts = (raw as? String)?.split('|') ?: return@mapNotNull null
            val time = runCatching { java.time.LocalTime.parse(parts[0]) }.getOrNull() ?: return@mapNotNull null
            val mask = parts.getOrNull(2) ?: "1234567"
            if (!mask.contains(now.dayOfWeek.value.toString()) || !library.contains(key) || parts.getOrNull(1) == day || now.toLocalTime() < time) null
            else key to "${parts[0]}|$day|$mask"
        }
        if (due.isEmpty()) return
        // Generic lock-screen notification: never expose workflow names or values.
        val launch = PendingIntent.getActivity(c, JOB, Intent(c, WorkflowActivity::class.java).putExtra("showWorkflowSchedules",true),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val note = Notification.Builder(c, CHANNEL).setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("Bob Arbeitszentrale").setContentText("Geplanter Ablauf ist fällig. Zum Öffnen tippen.")
            .setVisibility(Notification.VISIBILITY_PRIVATE).setAutoCancel(true).setContentIntent(launch).build()
        manager.notify(JOB, note)
        val edit = prefs(c).edit()
        due.forEach { (key,record) -> edit.putString(key, record) }
        edit.commit()
    }
}
class WorkflowReminderJob : JobService() {
    override fun onStartJob(params: JobParameters?): Boolean {
        runCatching { WorkflowLibrary.audit(this) }
        runCatching { WorkflowReminders.deliver(this) }
        return false
    }
    override fun onStopJob(params: JobParameters?) = false
}

/** Routines contain ordered references and fingerprints, never remote or background execution. */
internal object WorkflowRoutines {
    data class Stage(val key: String, val fingerprint: String)
    private fun prefs(c: Context) = c.getSharedPreferences("workflow_routines_v1", Context.MODE_PRIVATE)
    fun keys(c: Context) = prefs(c).all.keys.sorted()
    fun load(c: Context, name: String): List<Stage>? = runCatching {
        val a = JSONArray(prefs(c).getString(name,null) ?: return null)
        require(a.length() in 2..12)
        (0 until a.length()).map { i ->
            val d = a.getJSONObject(i)
            Stage(d.getString("key"), d.getString("fingerprint")).also {
                require(WorkflowNamedActions.validName(it.key) && it.fingerprint.matches(Regex("[a-f0-9]{64}")))
            }
        }
    }.getOrNull()
    fun save(c: Context, name: String, stages: List<Stage>): Boolean {
        if (!WorkflowNamedActions.validName(name) || stages.size !in 2..12 || prefs(c).contains(name) || keys(c).size >= 100) return false
        val a = JSONArray()
        stages.forEach { a.put(JSONObject().put("key",it.key).put("fingerprint",it.fingerprint)) }
        return prefs(c).edit().putString(name,a.toString()).commit()
    }
    fun delete(c: Context, name: String) = prefs(c).edit().remove(name).commit()
}
