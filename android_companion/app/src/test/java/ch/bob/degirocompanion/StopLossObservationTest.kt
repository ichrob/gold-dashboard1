package ch.bob.degirocompanion

import org.junit.Assert.assertEquals
import org.junit.Test

class StopLossObservationTest {
    private fun frame(vararg nodes: WorkflowNode, app: String = WorkflowAppRoute.DEGIRO) =
        WorkflowFrame(app, 42, nodes.toList())
    private fun node(label: String, clickable: Boolean = true, selected: Boolean = false) =
        WorkflowNode(label, "", false, clickable, selected = selected)
    private val p = StopLossProductTest.Portfolio(true,
        listOf(StopLossProductTest.Holding("US0378331005", true)))
    @Test fun marketsCollapsedHasOnePortfolioTarget() {
        val f = frame(node("Märkte"), node("Favoriten"), node("Portfolio"), node("Inbox"))
        assertEquals(StopLossObservation.Decision(StopLossObservation.Code.OPEN_PORTFOLIO, 2),
            StopLossObservation.portfolioNavigation(f))
    }
    @Test fun expandedOverviewWithPassivePortfolioLabelUsesUniqueButton() {
        val f = frame(node("Depotkontoübersicht"), node("Portfolio", false), node("Portfolio"))
        assertEquals(2, StopLossObservation.portfolioNavigation(f).nodeIndex)
    }
    @Test fun duplicateClickableTargetsCannotBeGuessed() {
        assertEquals(StopLossObservation.Code.PORTFOLIO_TARGET_AMBIGUOUS,
            StopLossObservation.portfolioNavigation(frame(node("Portfolio"), node("Portfolio"))).code)
    }
    @Test fun selectedTabIsNotHoldingEvidence() {
        val f = frame(node("Portfolio", selected = true))
        assertEquals(StopLossObservation.Code.READ_PORTFOLIO, StopLossObservation.portfolioNavigation(f).code)
        assertEquals(StopLossObservation.Code.PORTFOLIO_EVIDENCE_MISSING,
            StopLossObservation.select(f, null, 100, 0).code)
    }
    @Test fun wrongAppAndProtectedFrameCannotNavigate() {
        assertEquals(StopLossObservation.Code.WRONG_APP,
            StopLossObservation.portfolioNavigation(frame(node("Portfolio"), app = "example.other")).code)
        val f = frame(node("Portfolio"), WorkflowNode("", "", true, false, password = true))
        assertEquals(StopLossObservation.Code.PROTECTED_VIEW, StopLossObservation.portfolioNavigation(f).code)
    }
    @Test fun evidenceMustBeCurrentAndBoundToWindow() {
        val f = frame(node("Portfolio", selected = true))
        for (e in listOf(
            StopLossObservation.Evidence(p, f.app, 41, 9000L),
            StopLossObservation.Evidence(p, f.app, 42, 3000L),
            StopLossObservation.Evidence(p, f.app, 42, 11000L),
            StopLossObservation.Evidence(p, f.app, 42, 7999L))) {
            assertEquals(StopLossObservation.Code.PORTFOLIO_EVIDENCE_MISSING,
                StopLossObservation.select(f, e, 10000L, 8000L).code)
        }
        val good = StopLossObservation.Evidence(p, f.app, 42, 9000L)
        assertEquals(StopLossProductTest.Code.OPEN_DETAIL,
            StopLossObservation.select(f, good, 10000L, 8000L).identity?.code)
    }
    @Test fun detailMustMatchAndBeCurrent() {
        val f = frame(node("Produkt"))
        val portfolio = StopLossObservation.Evidence(p, f.app, 41, 8500L)
        val wrong = StopLossObservation.Evidence(StopLossProductTest.Detail(true, "US5949181045"), f.app, 42, 9000L)
        assertEquals(StopLossProductTest.Code.DETAIL_MISMATCH,
            StopLossObservation.verify(f, portfolio, wrong, 10000L, 8000L).identity?.code)
        assertEquals(StopLossObservation.Code.DETAIL_EVIDENCE_MISSING,
            StopLossObservation.verify(f, portfolio, wrong.copy(window = 41), 10000L, 8000L).code)
        assertEquals(StopLossObservation.Code.PORTFOLIO_EVIDENCE_MISSING,
            StopLossObservation.verify(f, portfolio.copy(observedAt = 7999L), wrong, 10000L, 8000L).code)
    }
}
