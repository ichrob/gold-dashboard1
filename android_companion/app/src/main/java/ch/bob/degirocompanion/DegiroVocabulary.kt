package ch.bob.degirocompanion

import java.util.Locale

/**
 * Exact, context-scoped vocabulary for DEGIRO's product reader.
 * A word's meaning is NOT evidence that its associated field exists, is fresh,
 * comes from the issuer, or is executable on the owner's account.
 */
internal object DegiroVocabulary {
    enum class Scope { PRODUCT_QUOTE, SG_PRODUCT_TITLE, BNP_PRODUCT_TITLE, SEARCH_RESULT, ACCOUNT }
    enum class Meaning {
        ISIN, WKN, SYMBOL, BID, ASK, LAST, LEVERAGE, BARRIER, STRIKE,
        RATIO_DENOMINATOR, PRODUCT_VOLUME, VENUE, MATURITY,
        BUY_BUTTON, SELL_BUTTON, ACCOUNT_GAIN_LOSS
    }

    // Deliberately exclude Kaufkurs/Verkaufskurs: whether the user buys or
    // the market maker buys changes their meaning. K/V are action buttons.
    const val QUOTE_TOKEN = "(?:Geld(?:[ -]?kurs)?|Brief(?:[ -]?kurs)?|Zuletzt|Bid(?:[ -]?(?:Price|Preis))?|Ask(?:[ -]?(?:Price|Preis))?|Last(?:[ -]?Price)?)"

    private fun simple(value: String) =
        value.trim().trimEnd(':', '：').replace(Regex("[\\s._-]+"), "")
            .uppercase(Locale.ROOT)

    fun quoteLabel(value: String): String? = when(simple(value)) {
        "GELD", "GELDKURS", "BID", "BIDPRICE", "BIDPREIS" -> "Geld"
        "BRIEF", "BRIEFKURS", "ASK", "ASKPRICE", "ASKPREIS" -> "Brief"
        "ZULETZT", "LAST", "LASTPRICE" -> "Zuletzt"
        else -> null
    }

    fun meaning(value: String, scope: Scope): Meaning? {
        val label=simple(value)
        if(scope==Scope.PRODUCT_QUOTE) {
            return when(quoteLabel(value)) {
                "Geld" -> Meaning.BID
                "Brief" -> Meaning.ASK
                "Zuletzt" -> Meaning.LAST
                else -> when(label) {
                    "ISIN" -> Meaning.ISIN
                    "WKN" -> Meaning.WKN
                    "SYMBOL", "TICKER" -> Meaning.SYMBOL
                    "HEBEL", "LEVERAGE", "LV" -> Meaning.LEVERAGE
                    "GELDVOL", "GELDVOLUMEN", "BIDVOLUME",
                    "BRIEFVOL", "BRIEFVOLUMEN", "ASKVOLUME" -> Meaning.PRODUCT_VOLUME
                    "BÖRSE", "BOERSE", "HANDELSPLATZ", "VENUE", "OTC" -> Meaning.VENUE
                    else -> null
                }
            }
        }
        if(scope==Scope.ACCOUNT)
            return when(label) {
                "G/V", "GV", "TAGG/V", "TAGGV", "GESAMTG/V", "GESAMTGV" ->
                    Meaning.ACCOUNT_GAIN_LOSS
                else -> null
            }
        if(scope==Scope.SEARCH_RESULT)
            return when(label) { "K" -> Meaning.BUY_BUTTON; "V" -> Meaning.SELL_BUTTON; else -> null }
        if(scope==Scope.SG_PRODUCT_TITLE || scope==Scope.BNP_PRODUCT_TITLE) {
            val sg=scope==Scope.SG_PRODUCT_TITLE
            return when(label) {
                "ISIN" -> Meaning.ISIN
                "LV", "HEBEL", "LEVERAGE" -> Meaning.LEVERAGE
                "BAR", "BARRIERE", "KO", "KOSCHWELLE", "KOLEVEL" -> if(sg) Meaning.BARRIER else null
                "SL", "STOPLOSS", "STOPLOSSLEVEL", "STOPLOSSNIVEAU" -> if(!sg) Meaning.BARRIER else null
                "BP", "BASISPREIS" -> if(sg) Meaning.STRIKE else null
                "STR", "STRIKE" -> if(!sg) Meaning.STRIKE else null
                "BV", "BEZUGSVERHÄLTNIS", "BEZUGSVERHAELTNIS" ->
                    if(sg) Meaning.RATIO_DENOMINATOR else null
                "R" -> if(!sg) Meaning.RATIO_DENOMINATOR else null
                "RATIO" -> Meaning.RATIO_DENOMINATOR
                "OPENEND", "UNLIMITED" -> Meaning.MATURITY
                else -> null
            }
        }
        return null
    }

    fun isUnavailable(value: String): Boolean =
        value.trim().lowercase(Locale.ROOT) in setOf(
            "", "-", "—", "–", "n/a", "n.v.", "nicht verfügbar", "no data available")

    /** Only an explicit labelled *product* numeric field may call this.
     * No OCR digit repair, no percentages and no acceptance of bare thousand
     * separators without a decimal fraction. Output uses a decimal comma. */
    fun displayedDecimal(value: String): String? {
        val raw=value.replace('\u00a0',' ').trim()
            .replace(Regex("(?i)^(?:€|EUR|CHF|USD)\\s*"), "")
            .replace(Regex("(?i)\\s*(?:€|EUR|CHF|USD)$"), "").trim()
        if(isUnavailable(raw) || raw.contains('%') || raw.contains('x',true))return null
        return when {
            Regex("^[0-9]{1,5}[.,][0-9]{2,4}$").matches(raw) ->
                raw.replace('.',',')
            Regex("^[0-9]{1,3}(?:[. '\\u2019][0-9]{3})+,[0-9]{2,4}$").matches(raw) ->
                raw.replace(Regex("[. '\\u2019]"),"")
            Regex("^[0-9]{1,3}(?:,[0-9]{3})+\\.[0-9]{2,4}$").matches(raw) ->
                raw.replace(",","").replace('.',',')
            else -> null
        }
    }

    /** 20K or 1.5M is a quantity ONLY on an explicitly labelled volume
     * row, never a share price, leverage, money balance or KO barrier. */
    fun displayedVolumeUnits(value: String): Long? {
        if(isUnavailable(value))return null
        val m=Regex("(?i)^\\s*([0-9]{1,6}(?:[.,][0-9]{1,3})?)\\s*([KM])?\\s*$")
            .matchEntire(value) ?: return null
        val number=m.groupValues[1].replace(',','.').toDoubleOrNull() ?: return null
        val multiplier=when(m.groupValues[2].uppercase(Locale.ROOT)) {
            "K" -> 1_000
            "M" -> 1_000_000
            else -> 1
        }
        val count=number*multiplier
        if(!count.isFinite() || count<0 || count>1_000_000_000 ||
            count!=count.toLong().toDouble()) return null
        return count.toLong()
    }
}
