package ch.bob.degirocompanion

/** Narrow adapter to the existing product and combined read-only reports.
 * The learned UI recipe and the product report are independent evidence.
 * A preview never installs a hook, starts a reader or claims a successful integration. */
internal object WorkflowIntegrationReview {
    enum class State { UNSUPPORTED, SOURCE_MISSING, INCOMPATIBLE, EVIDENCE_OPEN, EVIDENCE_READY }
    data class Assessment(val state: State, val goal: WorkflowReviewGoals.Goal? = null)
    fun goal(targetId: String): WorkflowReviewGoals.Goal? = when (targetId) {
        "server.product-evaluation" -> WorkflowReviewGoals.Goal.PRODUCT_QUALITY
        "server.market-analysis" -> WorkflowReviewGoals.Goal.COMBINED_REVIEW
        else -> null
    }
    fun assess(targetId: String, sourceApp: String?, report: WorkflowProductEvidence.Report?,
               readerRunning: Boolean): Assessment {
        val goal = goal(targetId) ?: return Assessment(State.UNSUPPORTED)
        if (sourceApp == null) return Assessment(State.SOURCE_MISSING)
        if (sourceApp != WorkflowAppRoute.DEGIRO) return Assessment(State.INCOMPATIBLE)
        val ready = !readerRunning && report?.readyForFurtherReview == true
        return Assessment(if (ready) State.EVIDENCE_READY else State.EVIDENCE_OPEN, goal)
    }
    fun label(state: State) = when (state) {
        State.UNSUPPORTED -> "Ausführungsschnittstelle fehlt"
        State.SOURCE_MISSING -> "Quelle geändert oder fehlt"
        State.INCOMPATIBLE -> "Baustein gehört nicht zum DEGIRO-Produktleser"
        State.EVIDENCE_OPEN -> "Lesender Prüfpfad vorhanden · Produktnachweise offen"
        State.EVIDENCE_READY -> "Lesender Prüfpfad vorhanden · Produktstand zur Weiterprüfung bereit"
    }
}
