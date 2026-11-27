package ch.bob.degirocompanion

/** Strict local read-only portfolio recognition. The schema is provisional until
 * an original handset observation confirms it; no inference from transactions.
 * All rows must be visible in a structurally grouped list with an explicit count.
 */
internal object StopLossPortfolioSurface {
    data class Target(val index: Int, val isin: String)
    data class Result(val code: String, val portfolio: StopLossProductTest.Portfolio? = null,
        val target: Target? = null)
    private val count = Regex("(?i)^offene positionen\\s*\\((\\d{1,3})\\)$")
    private val id = Regex("(?i)^(?:ISIN\\s*:?\\s*)?([A-Z]{2}[A-Z0-9]{9}[0-9])$")
    private val quantity = Regex("(?i)^Anzahl\\s*:?\\s*([+-]?\\d{1,12})$")
    private val forbidden = Regex("(?i)kaufen|verkaufen|order|zahlung|überweisen|bestätigen|löschen|buy|sell|confirm")
    fun inspect(frame: WorkflowFrame, parents: List<Int>): Result {
        if (WorkflowExistingSession.block(frame) != null ||
            frame.nodes.size != parents.size || parents.indices.any { parents[it] !in -1 until it })
            return Result("PORTFOLIO_TREE_UNVERIFIED")
        if (StopLossObservation.portfolioNavigation(frame).code != StopLossObservation.Code.READ_PORTFOLIO)
            return Result("PORTFOLIO_NOT_SELECTED")
        val counts = frame.nodes.indices.mapNotNull { i -> count.matchEntire(frame.nodes[i].label.trim())?.groupValues?.get(1)?.toIntOrNull()?.let { i to it } }
        val header = counts.singleOrNull() ?: return Result("PORTFOLIO_COUNT_MISSING")
        val expected = header.second
        val list = parents[header.first]
        if (list < 0 || frame.nodes[list].clickable || frame.nodes[list].editable) return Result("PORTFOLIO_LIST_UNVERIFIED")
        if (expected !in 0..500) return Result("PORTFOLIO_COUNT_INVALID")
        fun ancestry(index: Int): List<Int> {
            val out = mutableListOf<Int>(); var p = parents[index]
            while (p >= 0) { out.add(p); p = parents[p] }
            return out
        }
        val chains = parents.indices.map(::ancestry)
        val ids = frame.nodes.indices.mapNotNull { i ->
            id.matchEntire(frame.nodes[i].label.trim())?.groupValues?.get(1)?.uppercase(java.util.Locale.ROOT)?.let { i to it }
        }
        if (ids.size != expected) return Result("PORTFOLIO_ROWS_INCOMPLETE")
        val grouped = mutableListOf<Pair<Int, StopLossPortfolioRows.Row>>()
        for ((index, isin) in ids) {
            val row = (listOf(index) + chains[index]).firstOrNull { candidate ->
                val n = frame.nodes[candidate]
                n.clickable && !n.editable && !n.password &&
                    id.matchEntire(n.label.trim()) != null &&
                    (id.matchEntire(n.label.trim())?.groupValues?.get(1)?.equals(isin, true) == true)
            } ?: return Result("PORTFOLIO_ROW_TARGET_UNVERIFIED")
            if (parents[row] != list) return Result("PORTFOLIO_ROW_OUTSIDE_LIST")
            val descendants = frame.nodes.indices.filter { it == row || row in chains[it] }
            if (descendants.any { i -> frame.nodes[i].editable || frame.nodes[i].password ||
                    forbidden.containsMatchIn(frame.nodes[i].label) || (i != row && frame.nodes[i].clickable) })
                return Result("PORTFOLIO_ROW_CONTROLS_UNVERIFIED")
            val quantities = descendants.mapNotNull { quantity.matchEntire(frame.nodes[it].label.trim())?.groupValues?.get(1) }
            val units = quantities.singleOrNull() ?: return Result("PORTFOLIO_ROW_QUANTITY_MISSING")
            grouped.add(row to StopLossPortfolioRows.Row(isin, units))
        }
        if (grouped.map { it.first }.distinct().size != expected)
            return Result("PORTFOLIO_ROW_DUPLICATE")
        val portfolio = StopLossPortfolioRows.evidence(StopLossPortfolioRows.View(true, true, grouped.map { it.second }))
        val selection = StopLossProductTest.select(portfolio)
        if (selection.code != StopLossProductTest.Code.OPEN_DETAIL)
            return Result(selection.code.name, portfolio)
        val target = grouped.singleOrNull { it.second.isin == selection.isin && it.second.quantity?.toLongOrNull() != 0L }
            ?: return Result("PORTFOLIO_TARGET_UNVERIFIED")
        return Result("OPEN_DETAIL", portfolio, Target(target.first, selection.isin!!))
    }

    fun detail(frame: WorkflowFrame): StopLossProductTest.Detail? {
        if (WorkflowExistingSession.block(frame) != null) return null
        val labels = frame.nodes.map { it.label }
        val ids = labels.mapNotNull { id.matchEntire(it.trim())?.groupValues?.get(1)?.uppercase(java.util.Locale.ROOT) }.distinct()
        val isin = ids.singleOrNull() ?: return null
        if (!ProductScreenEvidence.productSurface(labels, isin)) return null
        return StopLossProductTest.Detail(true, isin)
    }
}
