package ch.bob.degirocompanion

import org.junit.Assert.assertEquals
import org.junit.Test

class StopLossPortfolioRowsTest {
    private val row = StopLossPortfolioRows.Row("US0378331005", "1")
    private fun select(vararg rows: StopLossPortfolioRows.Row, selected: Boolean = true, complete: Boolean = true) =
        StopLossProductTest.select(StopLossPortfolioRows.evidence(
            StopLossPortfolioRows.View(selected, complete, rows.toList())))
    @Test fun incompleteAndNonPortfolioViewsNeverProveHoldings() {
        assertEquals(StopLossProductTest.Code.PORTFOLIO_NOT_VERIFIED, select(row, selected = false).code)
        assertEquals(StopLossProductTest.Code.PORTFOLIO_NOT_VERIFIED, select(row, complete = false).code)
    }
    @Test fun unknownQuantityDoesNotBecomeZero() {
        for (value in listOf(null, "", "—", "1,00", "1.000", "1 EUR", "9999999999999")) {
            assertEquals(StopLossProductTest.Code.PORTFOLIO_NOT_VERIFIED,
                select(row.copy(quantity = value)).code)
        }
    }
    @Test fun zeroQuantityDoesNotCountButNonzeroSignedQuantityDoes() {
        assertEquals(StopLossProductTest.Code.NO_HOLDING, select(row.copy(quantity = "0")).code)
        assertEquals(StopLossProductTest.Code.OPEN_DETAIL, select(row.copy(quantity = "-1")).code)
    }
    @Test fun missingIsinAndSeveralPositionsRemainUnresolved() {
        assertEquals(StopLossProductTest.Code.HOLDING_ID_MISSING, select(row.copy(isin = null)).code)
        assertEquals(StopLossProductTest.Code.MULTIPLE_HOLDINGS, select(row, row).code)
    }
    @Test fun completeSingleHoldingProducesIdentity() {
        assertEquals(StopLossProductTest.Result(StopLossProductTest.Code.OPEN_DETAIL, "US0378331005"),
            select(row, row.copy(quantity = "0")))
    }
}
