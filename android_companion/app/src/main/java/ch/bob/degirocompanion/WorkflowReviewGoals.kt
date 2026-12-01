package ch.bob.degirocompanion

/** A local, read-only goal planner. Dependencies describe required evidence,
 * not an assertion that a module succeeded. All existing checks remain in
 * the respective module; a plan is never a broker action. */
internal object WorkflowReviewGoals {
    enum class Fact { PRODUCT_SNAPSHOT, PRODUCT_QUALITY, MARKET_CONTEXT, DEPOT_CONTEXT, POSITION_CALCULATIONS, COMBINED_REPORT }
    data class Capability(val output: Fact, val needs: List<Fact>, val label: String)
    enum class Goal(val result: Fact) {
        PRODUCT_QUALITY(Fact.PRODUCT_QUALITY), COMBINED_REVIEW(Fact.COMBINED_REPORT)
    }
    private val catalog = listOf(
        Capability(Fact.PRODUCT_SNAPSHOT, emptyList(), "Vorhandenen Produktlesestand übernehmen"),
        Capability(Fact.PRODUCT_QUALITY, listOf(Fact.PRODUCT_SNAPSHOT), "ISINs und Datenqualität prüfen"),
        Capability(Fact.MARKET_CONTEXT, emptyList(), "Bestehende Marktanalyse auswerten"),
        Capability(Fact.DEPOT_CONTEXT, listOf(Fact.PRODUCT_QUALITY), "Vorhandene Depotdaten nach ISIN abgleichen"),
        Capability(Fact.POSITION_CALCULATIONS, listOf(Fact.DEPOT_CONTEXT), "Vorhandene Positionsberechnungen übernehmen"),
        Capability(Fact.COMBINED_REPORT, listOf(Fact.PRODUCT_QUALITY, Fact.MARKET_CONTEXT, Fact.POSITION_CALCULATIONS), "Gemeinsamen Bericht mit offenen Nachweisen anzeigen")
    ).associateBy { it.output }

    fun plan(goal: Goal): List<Capability> {
        val result = mutableListOf<Capability>()
        val visited = mutableSetOf<Fact>()
        fun add(fact: Fact) {
            if (!visited.add(fact)) return
            val step = catalog.getValue(fact)
            step.needs.forEach(::add)
            result.add(step)
        }
        add(goal.result)
        return result
    }

    enum class StageState { OBSERVED, OPEN, BLOCKED, PENDING }
    enum class Next { WAIT_FOR_READER, CHECK_READER, OPEN_REPORT, CLOSE }
    data class Progress(val capability: Capability, val state: StageState)
    data class Assessment(val stages: List<Progress>, val blockers: List<String>, val next: Next)

    /** Derive the next existing action from actual local evidence, not from the requested goal alone.
     * Opening a browser has not yet established any market/depot facts. */
    fun assess(goal: Goal, report: WorkflowProductEvidence.Report?, readerRunning: Boolean): Assessment {
        val source = report?.source
        val active = readerRunning || source?.running == true
        val blockers = buildList {
            if (active) add("Produktleser läuft noch.")
            if (report == null) add("Kein auswertbarer lokaler Lesestand vorhanden.")
            else {
                if (!report.sourceCurrent) add("Listenquelle veraltet oder Zeit unplausibel.")
                if (source?.researchOnly == true) add("Nur lokale Forschungsbeobachtung vorhanden.")
                if (source?.selective == true) add("Teilabruf statt vollständiger Produktprüfung.")
                if (source != null && source.ids.size != source.expected) add("ISIN-Liste unvollständig: ${source.ids.size}/${source.expected}.")
                if (source != null && report.completeCount != source.expected) add("Anzeigefelder unvollständig: ${report.completeCount}/${source.expected}.")
                if (source?.acknowledged != true) add("Übertragungsquittung für diesen Stand fehlt.")
            }
        }
        val ready = !active && report?.readyForFurtherReview == true && blockers.isEmpty()
        val stages = plan(goal).map { capability ->
            val state = when (capability.output) {
                Fact.PRODUCT_SNAPSHOT -> if (report != null) StageState.OBSERVED else StageState.OPEN
                Fact.PRODUCT_QUALITY -> if (report != null) StageState.OBSERVED else StageState.BLOCKED
                else -> if (ready) StageState.PENDING else StageState.BLOCKED
            }
            Progress(capability, state)
        }
        val next = when {
            active -> Next.WAIT_FOR_READER
            !ready -> Next.CHECK_READER
            goal == Goal.COMBINED_REVIEW -> Next.OPEN_REPORT
            else -> Next.CLOSE
        }
        return Assessment(stages, blockers, next)
    }

    /** A single, explicitly opened reader round-trip. No stored trading authority,
     * no background callback, and no automatic continuation after a cancelled return. */
    data class Continuation(val goal: Goal, val started: Long)
    enum class ReturnAction { CANCEL, SHOW_PROGRESS, OPEN_REPORT }
    fun returned(ticket: Continuation?, confirmed: Boolean, now: Long,
                 report: WorkflowProductEvidence.Report?, readerRunning: Boolean): ReturnAction {
        if (ticket == null || !confirmed || now < ticket.started ||
            now - ticket.started > 20 * 60 * 1000L) return ReturnAction.CANCEL
        return if (assess(ticket.goal, report, readerRunning).next == Next.OPEN_REPORT)
            ReturnAction.OPEN_REPORT else ReturnAction.SHOW_PROGRESS
    }

    /** Only changed, fully acknowledged evidence may complete a reader round-trip
     * automatically. An old successful checkpoint never counts as a new result. */
    data class EvidenceVersion(val batch: String, val revision: Int, val acknowledged: Boolean)
    fun version(report: WorkflowProductEvidence.Report?): EvidenceVersion? = report?.source?.let {
        EvidenceVersion(it.batch, it.revision, it.acknowledged)
    }
    data class AutoReturn(val started: Long, val baseline: EvidenceVersion?)
    enum class AutoAction { WAIT, RETURN, EXPIRED }
    fun automaticReturn(ticket: AutoReturn?, now: Long, report: WorkflowProductEvidence.Report?,
                        readerRunning: Boolean, foregroundUnlocked: Boolean): AutoAction {
        if (ticket == null || now < ticket.started || now - ticket.started > 20 * 60 * 1000L)
            return AutoAction.EXPIRED
        if (!foregroundUnlocked || readerRunning || report?.readyForFurtherReview != true)
            return AutoAction.WAIT
        val current = version(report) ?: return AutoAction.WAIT
        val previous = ticket.baseline
        val changed = previous == null || current.batch != previous.batch ||
            current.revision > previous.revision ||
            (current.revision == previous.revision && !previous.acknowledged && current.acknowledged)
        return if (changed) AutoAction.RETURN else AutoAction.WAIT
    }

    fun describe(assessment: Assessment): String = buildString {
        for ((index, stage) in assessment.stages.withIndex()) {
            if (index > 0) append('\n')
            append(index + 1).append(". ").append(stage.capability.label).append(" · ")
            append(when (stage.state) {
                StageState.OBSERVED -> "ausgewertet"
                StageState.OPEN -> "Nachweis fehlt"
                StageState.BLOCKED -> "Voraussetzung fehlt"
                StageState.PENDING -> "im Browser noch zu prüfen"
            })
        }
        if (assessment.blockers.isNotEmpty()) {
            append("\n\nOffene Voraussetzungen:\n")
            assessment.blockers.forEach { append("• ").append(it).append('\n') }
        }
    }

    private val product = "(?:meine |die )?(?:bereits )?(?:gelesenen |eingelesenen )?(?:goldprodukte|produktdaten|produkte)"
    private val depot = "(?:mein(?:em)? |das |dem )?(?:depot|portfolio)"
    private val market = "(?:die |der |dem |den )?(?:marktanalyse|marktrichtung|markt)"
    private val calculations = "(?:die )?(?:positionsberechnungen|positionswerte|gewinn- und verlustberechnungen)"
    private val compare = Regex("^(?:vergleiche|gleiche|prüfe) $product mit ($depot|$market)(?: und ($depot|$market|$calculations))?(?: und ($calculations))?(?: ab| gemeinsam)?$")
    private val together = Regex("^(?:prüfe|vergleiche) $product,? (?:und )?($depot|$market)(?:,? und ($depot|$market|$calculations))?(?: gemeinsam)?$")
    private val quality = setOf("produktdaten prüfen", "prüfe produktdaten", "prüfe produktdaten und zeige lücken",
        "produktlücken anzeigen", "zeige fehlende produktdaten")
    fun resolve(raw: String): Goal? {
        if (raw.length !in 1..240 || raw.any { it.isISOControl() }) return null
        val text = LocalWorkflow.normalize(raw).trimEnd('.', '!', '?')
        if (text in quality) return Goal.PRODUCT_QUALITY
        if (text in setOf("gemeinsamen produkt- und depotbericht anzeigen", "produkt-, markt- und depotbericht anzeigen",
                "prüfe goldprodukte und depot", "vergleiche goldprodukte mit depot")) return Goal.COMBINED_REVIEW
        return if (compare.matches(text) || together.matches(text)) Goal.COMBINED_REVIEW else null
    }
}
