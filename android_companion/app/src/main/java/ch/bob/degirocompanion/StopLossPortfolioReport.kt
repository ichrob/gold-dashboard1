package ch.bob.degirocompanion

import android.content.Context

/** Durable, local report. Never stores screen labels, positions, or credentials. */
internal object StopLossPortfolioReport {
    private const val PREFS = "stop_loss_portfolio_test_v1"
    private fun prefs(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    fun save(context: Context, started: Long, code: String, attempts: Int, accepted: Int,
             finished: Boolean = true, endCode: String = "", evidence: String = ""): Boolean {
        val end = System.currentTimeMillis()
        val text = "Stop-Loss · gehaltenes Produkt öffnen\n" +
            "Start: ${WorkflowErrorTime.stamp(started)}\n" +
            (if (finished) "Ende: " else "Letzter Prüfstand: ") + WorkflowErrorTime.stamp(end) + "\n" +
            "Status: " + (if (finished) "BEENDET" else "LAUFEND / letzter gespeicherter Stand") + "\n" +
            "Prüfschritt: $code\n" +
            (if (endCode.isNotBlank()) "Abschlussgrund: $endCode\n" else "") +
            (if (evidence.isNotBlank()) "Ansichtsdiagnose: $evidence\n" else "") +
            "Klickversuche: $attempts · Android angenommen: $accepted · abgelehnt: ${attempts - accepted}\n" +
            (if (finished && code == "SUCCESS") "Gehaltenes Produkt geöffnet und ISIN bestätigt."
             else "Produktöffnung nicht bestätigt.")
        return prefs(context).edit().putString("report", text).putLong("started", started)
            .putBoolean("finished", finished).commit()
    }
    fun latest(context: Context): String = prefs(context).getString("report", null)
        ?: "Noch kein Stop-Loss-Test gestartet."
    fun started(context: Context): Long = prefs(context).getLong("started", 0L)
    fun finished(context: Context): Boolean = prefs(context).getBoolean("finished", false)
}
