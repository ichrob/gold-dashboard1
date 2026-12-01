package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class StopLossPortfolioSurfaceTest {
    private fun node(label: String, click: Boolean = false, selected: Boolean = false) =
        WorkflowNode(label, "", false, click, selected = selected)
    private val id = "US0378331005"
    private val frame = WorkflowFrame(WorkflowAppRoute.DEGIRO, 1, listOf(
        node(""), node("Portfolio", true, true), node(""), node("Offene Positionen (1)"),
        node(id, true), node("Anzahl: 1")))
    private val parents = listOf(-1, 0, 0, 2, 2, 4)
    private fun replace(i: Int, n: WorkflowNode) = frame.copy(nodes = frame.nodes.toMutableList().apply { set(i, n) })

    @Test fun completeFixtureIdentifiesOnlyPassiveProductTarget() {
        val r = StopLossPortfolioSurface.inspect(frame, parents)
        assertEquals("OPEN_DETAIL", r.code)
        assertEquals(StopLossPortfolioSurface.Target(4, id), r.target)
        assertTrue(WorkflowExistingSession.permitsHeldProduct(frame, parents, r.target!!))
        assertFalse(WorkflowExistingSession.permitsHeldProduct(frame, parents, r.target.copy(index = 1)))
    }
    @Test fun unverifiedCountOrGroupingNeverAuthorizesClick() {
        for (f in listOf(replace(3, node("Letzte Transaktionen")), replace(3, node("Offene Positionen (2)")),
            replace(5, node("Anzahl: —")), replace(1, node("Portfolio", true)))) {
            assertNull(StopLossPortfolioSurface.inspect(f, parents).target)
        }
        assertNull(StopLossPortfolioSurface.inspect(frame, listOf(-1, 0, 0, 2, 0, 4)).target)
    }
    @Test fun rowWithTradingControlsNeverAuthorizesClick() {
        val f = frame.copy(nodes = frame.nodes + node("Verkaufen", true))
        assertNull(StopLossPortfolioSurface.inspect(f, parents + 4).target)
    }
    @Test fun detailNeedsOriginalProductSurfaceAndIdentity() {
        val detail = WorkflowFrame(WorkflowAppRoute.DEGIRO, 2, listOf(node(id), node("Produktdetails"), node("Geld 4,00")))
        assertEquals(StopLossProductTest.Detail(true, id), StopLossPortfolioSurface.detail(detail))
        assertNull(StopLossPortfolioSurface.detail(frame))
        assertNull(StopLossPortfolioSurface.detail(detail.copy(nodes = detail.nodes + node("Order bestätigen"))))
    }
}
