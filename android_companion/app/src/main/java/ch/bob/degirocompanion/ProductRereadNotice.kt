package ch.bob.degirocompanion

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import java.time.Instant

/** One local Android notification per completed/aborted automatic read session.
 * No server push, polling, new permissions or background broker launch. */
internal object ProductRereadNotice {
    private const val CHANNEL="bob_product_reread"
    private const val ID=804273
    private fun prefs(c: Context)=c.getSharedPreferences("product_reread_notice_v1", Context.MODE_PRIVATE)

    // This channel controls local reports only. Web Push belongs to the browser.
    fun repair(screen:android.app.Activity) {
        val manager=screen.getSystemService(NotificationManager::class.java) ?: return
        manager.createNotificationChannel(NotificationChannel(CHANNEL,"Bob Produkt-Nachlese",
            NotificationManager.IMPORTANCE_DEFAULT))
        val channel=manager.getNotificationChannel(CHANNEL)
        val blocked=channel?.importance==NotificationManager.IMPORTANCE_NONE
        val appBlocked=!manager.areNotificationsEnabled()
        val title=when {
            appBlocked -> "Bob Handy darf keine Meldungen anzeigen"
            blocked -> "Produkt-Nachlese ist stummgeschaltet"
            else -> "Lokale Produktmeldungen sind zugelassen"
        }
        android.app.AlertDialog.Builder(screen).setTitle(title)
            .setMessage("Diese Einstellung betrifft die Produktberichte. Für Trade-Push prüfe in Chrome unter Website-Einstellungen die Benachrichtigungen für die Bob-Seite und in Bob die Trade-Glocke.")
            .setPositiveButton("Bob Handy") { _,_ ->
                val settings=if(blocked && !appBlocked)
                    Intent(android.provider.Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS)
                        .putExtra(android.provider.Settings.EXTRA_CHANNEL_ID,CHANNEL)
                else Intent(android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                runCatching { screen.startActivity(settings.putExtra(android.provider.Settings.EXTRA_APP_PACKAGE,screen.packageName)) }
                    .onFailure { android.widget.Toast.makeText(screen,"App-Info öffnen und Benachrichtigungen prüfen.",android.widget.Toast.LENGTH_LONG).show() }
            }
            .setNeutralButton("Chrome") { _,_ ->
                runCatching { screen.startActivity(Intent(android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                    .putExtra(android.provider.Settings.EXTRA_APP_PACKAGE,"com.android.chrome")) }
                    .onFailure { android.widget.Toast.makeText(screen,"Benachrichtigungen im verwendeten Browser prüfen.",android.widget.Toast.LENGTH_LONG).show() }
            }.setNegativeButton("Schließen",null).show()
    }

    @Synchronized
    fun publish(c: Context,batch: String,resumeCount: Int,report: String) {
        if(report.isBlank()) return
        val key=ProductRereadReportPolicy.sessionKey(batch,resumeCount) ?: return
        val p=prefs(c)
        if(!ProductRereadReportPolicy.shouldPublish(p.getString("lastSession",null),key)) return
        // Claim before posting. At-most-once even if Android terminates the
        // process while posting; the local report remains available in Bob.
        if(!p.edit().putString("lastSession",key).putString("report",report)
                .putString("at",Instant.now().toString()).putBoolean("posted",false).commit()) return
        runCatching {
            val manager=c.getSystemService(NotificationManager::class.java) ?: return
            manager.createNotificationChannel(NotificationChannel(CHANNEL,"Bob Produkt-Nachlese",
                NotificationManager.IMPORTANCE_DEFAULT))
            if(!manager.areNotificationsEnabled() ||
                manager.getNotificationChannel(CHANNEL)?.importance==NotificationManager.IMPORTANCE_NONE) return
            val open=PendingIntent.getActivity(c,ID,Intent(c,ProductReadActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
            manager.notify(ID,Notification.Builder(c,CHANNEL)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle("Bob · Produkt-Nachlese")
                .setContentText(report.lineSequence().first())
                .setStyle(Notification.BigTextStyle().bigText(report))
                .setVisibility(Notification.VISIBILITY_SECRET)
                .setAutoCancel(true).setContentIntent(open).build())
            p.edit().putBoolean("posted",true).apply()
        }
    }

    fun latest(c: Context): String {
        val p=prefs(c)
        val report=p.getString("report",null) ?: return ""
        val at=runCatching { Instant.parse(p.getString("at",null)).atZone(java.time.ZoneId.of("Europe/Zurich"))
            .format(java.time.format.DateTimeFormatter.ofPattern("dd.MM. HH:mm")) }.getOrDefault("unbekannt")
        return "Letzter automatischer Nachlesebericht ($at Zürich):\n$report" +
            if(p.getBoolean("posted",false)) "" else "\nAndroid-Benachrichtigung nicht bestätigt."
    }
}
