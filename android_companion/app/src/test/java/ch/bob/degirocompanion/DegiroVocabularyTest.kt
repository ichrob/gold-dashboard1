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
        assertEquals(v.Meaning.BUY_BUTTON,v.meaning("K",v.Scope.SEARCH_RESULT))
        assertEquals(v.Meaning.SELL_BUTTON,v.meaning("V",v.Scope.SEARCH_RESULT))
        assertNull(v.meaning("K",v.Scope.PRODUCT_QUOTE))
        assertNull(v.meaning("V",v.Scope.PRODUCT_QUOTE))
    }

    @Test fun issuerTermsAreScopedAndTheirNumbersHaveSeparateMeanings() {
        val sg=v.Scope.SG_PRODUCT_TITLE
        val bnp=v.Scope.BNP_PRODUCT_TITLE
        assertEquals(v.Meaning.BARRIER,v.meaning("BAR",sg))
        assertEquals(v.Meaning.BARRIER,v.meaning("Barriere",sg))
        assertEquals(v.Meaning.STRIKE,v.meaning("BP",sg))
        assertEquals(v.Meaning.RATIO_DENOMINATOR,v.meaning("Bv",sg))
        assertEquals(v.Meaning.LEVERAGE,v.meaning("LV",sg))
        assertEquals(v.Meaning.BARRIER,v.meaning("SL",bnp))
        assertEquals(v.Meaning.STRIKE,v.meaning("STR",bnp))
        assertEquals(v.Meaning.RATIO_DENOMINATOR,v.meaning("R",bnp))
        assertEquals(v.Meaning.LEVERAGE,v.meaning("Leverage",bnp))
        assertNull(v.meaning("R",sg))
        assertNull(v.meaning("BP",bnp))
        assertNull(v.meaning("SL",sg))
        assertNull(v.meaning("BAR",v.Scope.ACCOUNT))
        assertNull(v.meaning("BP",v.Scope.PRODUCT_QUOTE))
        assertNull(v.meaning("R",v.Scope.PRODUCT_QUOTE))
        assertNull(v.meaning("J",v.Scope.PRODUCT_QUOTE))
    }

    @Test fun isinWknAndTickerAreDistinctIdentifiers() {
        assertEquals(v.Meaning.ISIN,v.meaning("ISIN",v.Scope.PRODUCT_QUOTE))
        assertEquals(v.Meaning.WKN,v.meaning("WKN",v.Scope.PRODUCT_QUOTE))
        assertEquals(v.Meaning.SYMBOL,v.meaning("Ticker",v.Scope.PRODUCT_QUOTE))
        assertEquals(v.Meaning.VENUE,v.meaning("OTC",v.Scope.PRODUCT_QUOTE))
        assertEquals(v.Meaning.ACCOUNT_GAIN_LOSS,v.meaning("G/V",v.Scope.ACCOUNT))
        assertNull(v.meaning("G/V",v.Scope.PRODUCT_QUOTE))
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
