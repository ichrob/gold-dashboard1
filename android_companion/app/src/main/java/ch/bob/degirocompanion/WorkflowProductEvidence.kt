package ch.bob.degirocompanion

import java.time.Instant

/** Typed local handoff. Completeness of displayed fields is not quote validation or trade approval. */
internal object WorkflowProductEvidence {
    val required = setOf("Geld", "Brief", "Anzeigezeit", "Hebel", "KO-Schwelle", "Basispreis", "Bv")
    data class Row(val isin: String, val code: String, val observedFields: Set<String>)
    data class Source(val batch: String, val revision: Int, val listAt: Instant,
                      val expected: Int, val ids: List<String>, val rows: List<Row>,
                      val researchOnly: Boolean, val selective: Boolean, val running: Boolean,
                      val acknowledged: Boolean)
    data class Gap(val isin: String, val missing: Set<String>, val observedComplete: Boolean)
    data class Report(val source: Source, val gaps: List<Gap>, val sourceCurrent: Boolean) {
        val completeCount get() = gaps.count { it.observedComplete }
        val readyForFurtherReview get() = sourceCurrent && !source.running && !source.researchOnly &&
            !source.selective && source.acknowledged && source.ids.size == source.expected &&
            completeCount == source.expected
    }

    fun audit(source: Source, now: Instant): Report? {
        if (!source.batch.matches(Regex("[a-f0-9]{32}")) || source.revision <= 0 ||
            source.expected !in 1..12 || source.ids.size !in 1..source.expected ||
            source.ids.distinct().size != source.ids.size || !source.ids.all(SeriesEvidence::validIsin) ||
            source.rows.size > source.ids.size || source.rows.map { it.isin }.distinct().size != source.rows.size ||
            source.rows.any { it.isin !in source.ids || !required.containsAll(it.observedFields) }) return null
        val age = runCatching { java.time.Duration.between(source.listAt, now).toMillis() }.getOrNull() ?: return null
        val byId = source.rows.associateBy { it.isin }
        val gaps = source.ids.map { isin ->
            val row = byId[isin]
            val missing = required - row?.observedFields.orEmpty()
            Gap(isin, missing, row?.code == "COMPLETE" && missing.isEmpty() && !source.selective)
        }
        return Report(source, gaps, age in 0..14*60*60*1000L)
    }

    fun text(report: Report): String = buildString {
        val s = report.source
        append("Leselauf ").append(s.batch.take(8)).append(" · Revision ").append(s.revision).append('\n')
        append("Listenquelle: ").append(s.listAt).append(" (UTC)\n")
        append(report.completeCount).append(" von ").append(s.expected).append(" lokal vollständig beobachtet\n")
        append(s.ids.size).append(" von ").append(s.expected).append(" ISINs vorhanden\n")
        append(if (s.running) "Leselauf aktiv" else "Leselauf nicht aktiv").append(" · ")
        append(if (s.acknowledged) "Übertragung dieses Stands quittiert" else "Keine Quittung für diesen Stand").append('\n')
        if (!report.sourceCurrent) append("Listenquelle veraltet oder Zeit unplausibel.\n")
        if (s.researchOnly) append("Nur lokale Recherche.\n")
        if (s.selective) append("Teilabruf: keine vollständige Produktprüfung.\n")
        for (g in report.gaps) {
            append('\n').append(g.isin).append(" · ")
            append(when {
                g.observedComplete -> "Anzeigefelder vorhanden (ungeprüft)"
                g.missing.isNotEmpty() -> "Fehlt: " + g.missing.sorted().joinToString()
                else -> "Vollständigkeit nicht bestätigt"
            })
        }
        append("\n\n").append(if (report.readyForFurtherReview)
            "An die fachliche Datenprüfung übergebbar." else "Voraussetzungen für eine vollständige Weiterprüfung fehlen.")
        append("\nKeine Kursaktualität, Produktfreigabe, Rangliste oder Order bestätigt.")
    }
}
