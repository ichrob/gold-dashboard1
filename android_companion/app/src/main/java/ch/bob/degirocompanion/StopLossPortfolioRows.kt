package ch.bob.degirocompanion

import java.util.Locale

/** Conservative parser for a locally observed, structurally grouped portfolio.
 * Input is an adapter contract, not OCR or transaction history. The adapter must
 * establish that all rows belong to the currently selected open-position list.
 * Unknown quantity/identity is incomplete evidence, never a zero position.
 */
internal object StopLossPortfolioRows {
    data class Row(val isin: String?, val quantity: String?)
    data class View(val selectedPortfolio: Boolean, val allRowsObserved: Boolean,
        val rows: List<Row>)
    fun evidence(view: View): StopLossProductTest.Portfolio {
        if (!view.selectedPortfolio || !view.allRowsObserved || view.rows.size > 500)
            return StopLossProductTest.Portfolio(false, emptyList())
        val parsed = view.rows.map { row ->
            val raw = row.quantity?.trim() ?: return StopLossProductTest.Portfolio(false, emptyList())
            // Integer units only until the broker's locale and fractional format are verified.
            if (!Regex("[+-]?[0-9]{1,12}").matches(raw))
                return StopLossProductTest.Portfolio(false, emptyList())
            val quantity = raw.toLongOrNull() ?: return StopLossProductTest.Portfolio(false, emptyList())
            val isin = row.isin?.trim()?.uppercase(Locale.ROOT)
            StopLossProductTest.Holding(isin, quantity != 0L)
        }
        return StopLossProductTest.Portfolio(true, parsed)
    }
}
