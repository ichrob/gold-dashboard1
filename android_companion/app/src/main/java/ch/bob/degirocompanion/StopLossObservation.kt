package ch.bob.degirocompanion

/** Read-only bridge from the existing WorkflowFrame to the Stop-Loss identity test.
 * Never infer holdings, row quantities, view identity or completeness from a tab label.
 * Returns decisions, not executable gestures. Only local verified evidence may be supplied.
 */
internal object StopLossObservation {
    enum class Code { WRONG_APP, PROTECTED_VIEW, PORTFOLIO_TARGET_MISSING,
        PORTFOLIO_TARGET_AMBIGUOUS, OPEN_PORTFOLIO, READ_PORTFOLIO,
        PORTFOLIO_EVIDENCE_MISSING, DETAIL_EVIDENCE_MISSING, IDENTITY_RESULT }
    data class Decision(val code: Code, val nodeIndex: Int? = null,
        val identity: StopLossProductTest.Result? = null)
    data class Evidence<T>(val value: T, val app: String, val window: Int, val observedAt: Long)
    private fun <T> current(frame: WorkflowFrame, evidence: Evidence<T>?, now: Long,
        startedAt: Long): T? {
        if (evidence == null || evidence.app != frame.app || evidence.window != frame.window ||
            evidence.observedAt < startedAt || evidence.observedAt > now ||
            now - evidence.observedAt > 5_000L) return null
        return evidence.value
    }
    private fun blocked(frame: WorkflowFrame): Decision? = when {
        frame.app != WorkflowAppRoute.DEGIRO -> Decision(Code.WRONG_APP)
        LocalWorkflow.protected(frame) -> Decision(Code.PROTECTED_VIEW)
        else -> null
    }

    fun portfolioNavigation(frame: WorkflowFrame): Decision {
        blocked(frame)?.let { return it }
        val targets = frame.nodes.withIndex().filter {
            LocalWorkflow.normalize(it.value.label) == "portfolio"
        }
        if (targets.any { it.value.selected }) return Decision(Code.READ_PORTFOLIO)
        val clickable = targets.filter { it.value.clickable && !it.value.editable }
        return when (clickable.size) {
            0 -> Decision(Code.PORTFOLIO_TARGET_MISSING)
            1 -> Decision(Code.OPEN_PORTFOLIO, clickable.single().index)
            else -> Decision(Code.PORTFOLIO_TARGET_AMBIGUOUS)
        }
    }
    fun select(frame: WorkflowFrame, portfolio: Evidence<StopLossProductTest.Portfolio>?,
        now: Long, startedAt: Long): Decision {
        blocked(frame)?.let { return it }
        val value = current(frame, portfolio, now, startedAt)
            ?: return Decision(Code.PORTFOLIO_EVIDENCE_MISSING)
        return Decision(Code.IDENTITY_RESULT, identity = StopLossProductTest.select(value))
    }
    // Portfolio and detail can occupy different windows. Bound both observations
    // to the same local run and require portfolio evidence before the detail.
    // A caller must invalidate the run on any observed position change.
    fun verify(frame: WorkflowFrame, portfolio: Evidence<StopLossProductTest.Portfolio>?,
        detail: Evidence<StopLossProductTest.Detail>?, now: Long, startedAt: Long): Decision {
        blocked(frame)?.let { return it }
        val value = current(frame, detail, now, startedAt)
            ?: return Decision(Code.DETAIL_EVIDENCE_MISSING)
        if (portfolio == null || portfolio.app != frame.app ||
            portfolio.observedAt < startedAt || portfolio.observedAt > detail!!.observedAt ||
            now - portfolio.observedAt > 30_000L)
            return Decision(Code.PORTFOLIO_EVIDENCE_MISSING)
        return Decision(Code.IDENTITY_RESULT, identity = StopLossProductTest.verify(portfolio.value, value))
    }
}
