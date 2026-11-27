package ch.bob.degirocompanion

import android.content.Context

/** Local compact partial-test report, with no portfolio contents or screen captures. */
internal object StopLossPortfolioReport {
    private const val PREFS = "stop_loss_portfolio_test_v1"
    fun save(context: Context, started: Long, code: String, attempts: Int, accepted: Int): Boolean {
        val end = System.currentTimeMillis()
        val text = "Stop-Loss · gehaltenes Produkt öffnen\n" +
            "Start: ${WorkflowErrorTime.stamp(started)}\nEnde: ${WorkflowErrorTime.stamp(end)}\n" +
            "Status: $code\nKlickversuche: $attempts · Android angenommen: $accepted · abgelehnt: ${attempts - accepted}\n" +
            (if (code == "SUCCESS") "Gehaltenes Produkt geöffnet und ISIN bestätigt." else "Produktöffnung nicht bestätigt.")
        return context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString("report", text).commit()
    }
    fun latest(context: Context): String = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        .getString("report", null) ?: "Noch kein Stop-Loss-Test beendet."
}
