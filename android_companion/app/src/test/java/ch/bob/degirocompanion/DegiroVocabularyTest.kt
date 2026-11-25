package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class DegiroVocabularyTest {
    private val v=DegiroVocabulary

    @Test fun quoteLabelsAreCanonicalButDoNotBecomeTradeButtons() {
        for(word in listOf("Geld","GELD","Bid","Bid Price","Bid-Preis"))
            assertEquals("Geld",v.quoteLabel(word))
        for(word in listOf("Brief","ASK","Ask Price","Ask-Preis"))
            assertEquals("Brief",v.quoteLabel(word))
        for(word in listOf("Zuletzt","Last","Last Price"))
            assertEquals("Zuletzt",v.quoteLabel(word))
        for(word in listOf("K", "V", "Kauf", "Verkauf", "Kaufkurs", "G/V", "Geld Vol."))
            assertNull("not a quote label: "+word,v.quoteLabel(word))
        assertEquals(DegiroVocabulary.Meaning.BUY_BUTTON,v.meaning("K",DegiroVocabulary.Scope.SEARCH_RESULT))
        assertEquals(DegiroVocabulary.Meaning.SELL_BUTTON,v.meaning("V",DegiroVocabulary.Scope.SEARCH_RESULT))
        assertNull(v.meaning("K",DegiroVocabulary.Scope.PRODUCT_QUOTE))
        assertNull(v.meaning("V",DegiroVocabulary.Scope.PRODUCT_QUOTE))
    }

    @Test fun issuerTermsAreScopedAndTheirNumbersHaveSeparateMeanings() {
        val sg=DegiroVocabulary.Scope.SG_PRODUCT_TITLE
        val bnp=DegiroVocabulary.Scope.BNP_PRODUCT_TITLE
        assertEquals(DegiroVocabulary.Meaning.BARRIER,v.meaning("BAR",sg))
        assertEquals(DegiroVocabulary.Meaning.BARRIER,v.meaning("Barriere",sg))
        assertEquals(DegiroVocabulary.Meaning.STRIKE,v.meaning("BP",sg))
        assertEquals(DegiroVocabulary.Meaning.RATIO_DENOMINATOR,v.meaning("Bv",sg))
        assertEquals(DegiroVocabulary.Meaning.LEVERAGE,v.meaning("LV",sg))
        assertEquals(DegiroVocabulary.Meaning.BARRIER,v.meaning("SL",bnp))
        assertEquals(DegiroVocabulary.Meaning.STRIKE,v.meaning("STR",bnp))
        assertEquals(DegiroVocabulary.Meaning.RATIO_DENOMINATOR,v.meaning("R",bnp))
        // Ratio is the common spelled-out term in both issuers' titles.
        // R and Bv are issuer-specific shorthand, never "LV".
        assertEquals(DegiroVocabulary.Meaning.RATIO_DENOMINATOR,v.meaning("Ratio",bnp))
        assertEquals(DegiroVocabulary.Meaning.RATIO_DENOMINATOR,v.meaning("Ratio",sg))
        assertEquals(DegiroVocabulary.Meaning.LEVERAGE,v.meaning("Leverage",bnp))
        assertNull(v.meaning("R",sg))
        assertNull(v.meaning("BP",bnp))
        assertNull(v.meaning("SL",sg))
        assertNull(v.meaning("BAR",DegiroVocabulary.Scope.ACCOUNT))
        assertNull(v.meaning("BP",DegiroVocabulary.Scope.PRODUCT_QUOTE))
        assertNull(v.meaning("R",DegiroVocabulary.Scope.PRODUCT_QUOTE))
        assertNull(v.meaning("J",DegiroVocabulary.Scope.PRODUCT_QUOTE))
    }

    @Test fun isinWknAndTickerAreDistinctIdentifiers() {
        assertEquals(DegiroVocabulary.Meaning.ISIN,v.meaning("ISIN",DegiroVocabulary.Scope.PRODUCT_QUOTE))
        assertEquals(DegiroVocabulary.Meaning.WKN,v.meaning("WKN",DegiroVocabulary.Scope.PRODUCT_QUOTE))
        assertEquals(DegiroVocabulary.Meaning.SYMBOL,v.meaning("Ticker",DegiroVocabulary.Scope.PRODUCT_QUOTE))
        assertEquals(DegiroVocabulary.Meaning.VENUE,v.meaning("OTC",DegiroVocabulary.Scope.PRODUCT_QUOTE))
        assertEquals(DegiroVocabulary.Meaning.ACCOUNT_GAIN_LOSS,v.meaning("G/V",DegiroVocabulary.Scope.ACCOUNT))
        assertNull(v.meaning("G/V",DegiroVocabulary.Scope.PRODUCT_QUOTE))
    }

    @Test fun sourceAbsenceAndTypedDecimalsCannotCreateMissingQuotes() {
        assertTrue(v.isUnavailable("—"))
        assertTrue(v.isUnavailable("No data available"))
        assertTrue(v.isUnavailable("n/a"))
        assertFalse(v.isUnavailable("0,001"))
        assertEquals("0,001",v.displayedDecimal("€ 0,001"))
        assertEquals("32,92",v.displayedDecimal("EUR 32.92"))
        assertEquals("3883,48",v.displayedDecimal("3.883,48"))
        assertEquals("3883,48",v.displayedDecimal("3,883.48"))
        assertEquals("0,62",v.displayedDecimal("CHF 0,62"))
        for(bad in listOf("—","0,00%", "9.99x","20K","1.234e4",
            "12/11/2026","5 000", "-0,01", "1.2.3"))
            assertNull(bad,v.displayedDecimal(bad))
    }

    @Test fun volumeSuffixesNeverImplyPriceOrLeverage() {
        assertEquals(20_000L,v.displayedVolumeUnits("20K"))
        assertEquals(1_500_000L,v.displayedVolumeUnits("1,5M"))
        assertEquals(0L,v.displayedVolumeUnits("0"))
        assertNull(v.displayedVolumeUnits("—"))
        assertNull(v.displayedVolumeUnits("9.99x"))
        assertNull(v.displayedVolumeUnits("€ 32,92"))
    }
}
