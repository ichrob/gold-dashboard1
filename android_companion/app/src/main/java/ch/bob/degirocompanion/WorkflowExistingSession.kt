package ch.bob.degirocompanion

/** The broker owns authentication. Reusing an open app is not an authentication grant.
 * This path permits only observation and recognized non-transactional navigation.
 */
internal object WorkflowExistingSession {
    private val login = Regex("(?iu)passwort|password|passcode|\\bpin\\b|\\btan\\b|anmelden|sign in|log.?in|fingerabdruck|fingerprint|biometric|touch.?id|face.?id")
    private val orderForm = Regex("(?iu)order bestätigen|confirm order|orderzusammenfassung|orderdetails|orderübersicht|orderart|ordertyp|limitpreis|stückzahl|anzahl kaufen|order summary|order type|limit price|quantity|zahlung bestätigen")
    private val passive = setOf("märkte", "markt", "markets", "favoriten", "favorites", "watchlist",
        "portfolio", "inbox", "news", "terminkalender", "indizes", "suche", "suchen", "search",
        "zurück", "back", "produktdetails", "produktinformationen", "kursdaten")
    private val close = setOf("close dialog", "dialog schließen", "schließen", "close")
    private val isinPattern = Regex("(?<![A-Z0-9])[A-Z]{2}[A-Z0-9]{9}[0-9](?![A-Z0-9])")

    fun block(frame: WorkflowFrame): String? {
        if (frame.app != WorkflowAppRoute.DEGIRO) return "andere App"
        // Keep the existing decision, but identify the actual branch without exposing UI text.
        if (frame.nodes.any { it.password })
            return "PASSWORD_FIELD · tatsächliches Passwortfeld erkannt"
        if (LocalWorkflow.protected(frame))
            return "VERIFICATION_MARKER · Verifizierungsmerkmal erkannt"
        if (LoginDialogPolicy.modalEvidence(frame.nodes.map { it.label }.toSet()))
            return "MODAL_MARKER · Dialogmerkmal erkannt"
        if (frame.nodes.any { login.containsMatchIn(it.label) })
            return "LOGIN_LABEL_MATCH · Anmeldebeschriftung erkannt; tatsächliche Anmeldung nicht nachgewiesen"
        if (frame.nodes.any { orderForm.containsMatchIn(it.label) })
            return "ORDER_LABEL_MATCH · Order- oder Zahlungsmerkmal erkannt; Formular nicht nachgewiesen"
        return null
    }

    private fun productIds(text: String) = isinPattern.findAll(text.uppercase())
        .map { it.value }.filter(SeriesEvidence::validIsin).toSet()

    /** Dedicated, read-only held-product test; no generic click permission.
     * Re-evaluate the entire current portfolio schema, never trust a supplied row index alone. */
    fun permitsHeldProduct(frame: WorkflowFrame, parents: List<Int>, target: StopLossPortfolioSurface.Target): Boolean {
        if (block(frame) != null) return false
        val actual = StopLossPortfolioSurface.inspect(frame, parents)
        return actual.code == "OPEN_DETAIL" && actual.target == target
    }

    fun permits(frame: WorkflowFrame, step: WorkflowStep, index: Int): Boolean {
        if (block(frame) != null) return false
        if (step.action == WorkflowAction.WAIT) return true
        if (step.selectsTab) return WorkflowNavigation.isTab(step.target)
        val node = frame.nodes.getOrNull(index) ?: return false
        if (step.action == WorkflowAction.WRITE)
            return step.target == WorkflowSearch.FIELD && DegiroGoal.acceptsQuery(step.value) &&
                WorkflowSearch.fields(frame).singleOrNull() == index
        if (step.action != WorkflowAction.CLICK || !node.clickable || node.editable) return false
        val label = LocalWorkflow.normalize(node.label)
        if (label in passive) return true
        if (label !in close) return false
        // A generic dismiss button alone never proves a product dialog.
        val expected = productIds(step.expected).singleOrNull() ?: return false
        val visible = frame.nodes.flatMap { productIds(it.label) }.toSet()
        val productContext = frame.nodes.any { LocalWorkflow.normalize(it.label) in
            setOf("produktdetails", "produktinformationen", "kursdaten", "isin") }
        return visible == setOf(expected) && productContext
    }
}
