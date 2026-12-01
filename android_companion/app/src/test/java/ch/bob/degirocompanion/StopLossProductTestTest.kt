package ch.bob.degirocompanion

import org.junit.Assert.assertEquals
import org.junit.Test

class StopLossProductTestTest {
    private val a = "US0378331005"
    private val b = "US5949181045"
    private fun holding(isin: String? = a, open: Boolean = true) =
        StopLossProductTest.Holding(isin, open)
    private fun portfolio(vararg holdings: StopLossProductTest.Holding, verified: Boolean = true) =
        StopLossProductTest.Portfolio(verified, holdings.toList())
    @Test fun staleOrIncompletePortfolioCannotSelect() {
        assertEquals(StopLossProductTest.Code.PORTFOLIO_NOT_VERIFIED,
            StopLossProductTest.select(portfolio(holding(), verified = false)).code)
    }
    @Test fun closedPositionDoesNotCount() {
        assertEquals(StopLossProductTest.Code.NO_HOLDING,
            StopLossProductTest.select(portfolio(holding(open = false))).code)
    }
    @Test fun onlyOpenPositionSelected() {
        assertEquals(StopLossProductTest.Result(StopLossProductTest.Code.OPEN_DETAIL, a),
            StopLossProductTest.select(portfolio(holding(b, false), holding(a.lowercase()))))
    }
    @Test fun multiplePositionsNeverGuess() {
        assertEquals(StopLossProductTest.Code.MULTIPLE_HOLDINGS,
            StopLossProductTest.select(portfolio(holding(), holding(b))).code)
    }
    @Test fun missingOrInvalidIdentityCannotSelect() {
        for (id in listOf(null, "", "US0378331006", "SG Gold Turbo")) {
            assertEquals(StopLossProductTest.Code.HOLDING_ID_MISSING,
                StopLossProductTest.select(portfolio(holding(id))).code)
        }
    }
    @Test fun detailRequiresActualViewAndSameIdentity() {
        val p = portfolio(holding())
        assertEquals(StopLossProductTest.Code.DETAIL_NOT_VERIFIED,
            StopLossProductTest.verify(p, StopLossProductTest.Detail(false, a)).code)
        assertEquals(StopLossProductTest.Code.DETAIL_NOT_VERIFIED,
            StopLossProductTest.verify(p, StopLossProductTest.Detail(true, null)).code)
        assertEquals(StopLossProductTest.Code.DETAIL_MISMATCH,
            StopLossProductTest.verify(p, StopLossProductTest.Detail(true, b)).code)
        assertEquals(StopLossProductTest.Result(StopLossProductTest.Code.SUCCESS, a),
            StopLossProductTest.verify(p, StopLossProductTest.Detail(true, a)))
    }
    @Test fun noSuccessFromDetailAlone() {
        assertEquals(StopLossProductTest.Code.PORTFOLIO_NOT_VERIFIED,
            StopLossProductTest.verify(portfolio(holding(), verified = false),
                StopLossProductTest.Detail(true, a)).code)
    }
}
