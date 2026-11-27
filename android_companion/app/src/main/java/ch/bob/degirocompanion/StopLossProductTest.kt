package ch.bob.degirocompanion

import java.util.Locale

/** Phase 1 only: identity evidence from a current portfolio and a product detail.
 * No screen interpretation, clicks, order actions or broker requests in this module.
 * The caller must establish the active DEGIRO view, freshness and completeness.
 */
internal object StopLossProductTest {
    const val TITLE = "Stop-Loss"
    enum class Code { PORTFOLIO_NOT_VERIFIED, NO_HOLDING, MULTIPLE_HOLDINGS,
        HOLDING_ID_MISSING, OPEN_DETAIL, DETAIL_NOT_VERIFIED, DETAIL_MISMATCH, SUCCESS }
    data class Holding(val isin: String?, val hasOpenQuantity: Boolean)
    data class Portfolio(val currentAndComplete: Boolean, val holdings: List<Holding>)
    data class Detail(val currentProductView: Boolean, val isin: String?)
    data class Result(val code: Code, val isin: String? = null)
    private fun identity(raw: String?): String? {
        val id = raw?.trim()?.uppercase(Locale.ROOT) ?: return null
        if (!Regex("[A-Z]{2}[A-Z0-9]{9}[0-9]").matches(id)) return null
        // ISO 6166 check digit: expand letters then apply Luhn.
        val digits = id.map { if (it in 'A'..'Z') (it - 'A' + 10).toString() else it.toString() }.joinToString("")
        val sum = digits.reversed().mapIndexed { i, c ->
            val n = c - '0'
            val d = if (i % 2 == 1) n * 2 else n
            if (d > 9) d - 9 else d
        }.sum()
        return id.takeIf { sum % 10 == 0 }
    }
    fun select(portfolio: Portfolio): Result {
        if (!portfolio.currentAndComplete) return Result(Code.PORTFOLIO_NOT_VERIFIED)
        val held = portfolio.holdings.filter { it.hasOpenQuantity }
        if (held.isEmpty()) return Result(Code.NO_HOLDING)
        // Do not infer identity from the newest transaction or choose among several positions.
        if (held.size != 1) return Result(Code.MULTIPLE_HOLDINGS)
        val isin = identity(held.single().isin) ?: return Result(Code.HOLDING_ID_MISSING)
        return Result(Code.OPEN_DETAIL, isin)
    }
    fun verify(portfolio: Portfolio, detail: Detail): Result {
        val selected = select(portfolio)
        if (selected.code != Code.OPEN_DETAIL) return selected
        val actual = identity(detail.isin)
        if (!detail.currentProductView || actual == null) return Result(Code.DETAIL_NOT_VERIFIED)
        return if (actual == selected.isin) Result(Code.SUCCESS, actual) else Result(Code.DETAIL_MISMATCH)
    }
}
