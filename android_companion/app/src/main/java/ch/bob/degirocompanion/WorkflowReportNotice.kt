package ch.bob.degirocompanion

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent

/** One replaceable local notice. Opening it is a user tap, not an app launch
 * from the accessibility service. No screen, account or task text on lockscreen. */
internal object WorkflowReportNotice {
    const val EXTRA = "localWorkflowReportId"
    private const val CHANNEL = "bob_workflow_results"
    private const val ID = 804272
    fun validId(value: String?): Boolean = value != null &&
        Regex("[0-9a-f]{32}").matches(value)

    fun newId(): String = java.util.UUID.randomUUID().toString().replace("-", "")

    fun matches(expected: String?, actual: String?): Boolean =
        validId(expected) && expected == actual

    fun publish(c: Context, reportId: String) {
        if (!validId(reportId)) return
        runCatching {
            val manager = c.getSystemService(NotificationManager::class.java) ?: return
            manager.createNotificationChannel(NotificationChannel(CHANNEL,
                "Bob Auftragsberichte", NotificationManager.IMPORTANCE_DEFAULT))
            if (!manager.areNotificationsEnabled() ||
                manager.getNotificationChannel(CHANNEL)?.importance == NotificationManager.IMPORTANCE_NONE) return
            val intent = Intent(c, WorkflowActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
                putExtra(EXTRA, reportId)
            }
            val open = PendingIntent.getActivity(c, ID, intent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
            val notice = Notification.Builder(c, CHANNEL)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle("Bob · Auftragsbericht")
                .setContentText("Bericht bereit. Zum Öffnen tippen.")
                .setVisibility(Notification.VISIBILITY_SECRET)
                .setAutoCancel(true).setContentIntent(open).build()
            manager.notify(ID, notice)
        }
    }
}
