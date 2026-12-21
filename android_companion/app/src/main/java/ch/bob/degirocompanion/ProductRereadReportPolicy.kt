package ch.bob.degirocompanion

/** Pure, read-only summary. Report only the planned ISINs and persisted result
 * fields: no prices, accounts, drafts, or claims about trade eligibility. */
internal object ProductRereadReportPolicy {
    data class Row(val isin: String, val code: String, val attempts: Int, val missing: List<String>)
    private val quotes = setOf("Geld", "Brief", "Anzeigezeit")
    fun sessionKey(batch: String, resumeCount: Int): String? =
        if (batch.matches(Regex("[a-f0-9]{32}")) && resumeCount in 0..100) "$batch:$resumeCount" else null
    fun shouldPublish(last: String?, current: String): Boolean = last != current
    fun report(planned: List<String>, rows: List<Row>, interrupted: Boolean): String? {
        if (planned.size !in 1..10 || planned.distinct() != planned ||
            planned.any { !SeriesEvidence.validIsin(it) } ||
            rows.map { it.isin }.distinct().size != rows.size ||
            rows.any { it.isin !in planned || it.attempts !in 1..2 ||
                !SelectiveDetailPlan.fields.containsAll(it.missing) }) return null
        val byId=rows.associateBy { it.isin }
        val lines=planned.mapNotNull { isin ->
            val row=byId[isin]
            when {
                row==null && interrupted -> "$isin: nicht erreicht (Lauf unterbrochen)"
                row==null -> "$isin: kein Ergebnis gespeichert"
                row.code=="COMPLETE" && row.missing.isEmpty() && row.attempts==1 ->
                    "$isin: fehlende Felder gezielt nachgelesen (lokal erfasst)"
                row.code=="COMPLETE" && row.missing.isEmpty() ->
                    "$isin: nach Wiederholung lokal vollständig erfasst"
                row.code=="QUOTES_UNAVAILABLE" -> {
                    val terms=row.missing.filterNot { it in quotes }
                    "$isin: keine Geld-/Briefanzeige" +
                        if (terms.isEmpty()) " (kein Nachweis einer Beendigung)"
                        else "; fehlende Produktwerte: " + terms.joinToString(", ")
                }
                else -> "$isin: nicht vollständig gelesen (" +
                    row.attempts + "/2 Versuche)" +
                    if(row.missing.isEmpty()) "" else "; fehlt: " + row.missing.joinToString(", ")
            }
        }
        if(lines.isEmpty()) return null
        return (if(interrupted) "Leselauf unterbrochen.\n" else "") +
            lines.joinToString("\n") + "\nLokaler Lesestand, keine Kurs- oder Handelsfreigabe."
    }
}
