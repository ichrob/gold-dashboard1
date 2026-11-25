package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class DegiroVocabularyIntegrationTest {
    private fun line(value:String,y:Int) = QuoteLayout.Line(value,18,y,650,y+32)

    @Test fun bidAskLastSynonymsUseOriginalFieldsWithoutAccountNumbers() {
        val lines=listOf(line("CHF 503,79",45),
            line("DE000FH0S6S7 • Societe Generale OTC",195),
            line("Kursdaten",295),
            line("Last Price € 32,92 20/11/2026 19:28",395),
            line("Bid Price € 32,92",455),line("Ask € 32,93",520),
            line("Geld Vol. 20K",580),line("Schluss € 30,00",650),
            line("KAUF",850),line("VERKAUF",885))
        val fields=QuoteLayout.extract(lines)
        assertEquals("32,92",fields["Zuletzt"])
        assertEquals("32,92",fields["Geld"])
        assertEquals("32,93",fields["Brief"])
        assertEquals("20/11/2026 19:28",fields["Anzeigezeit"])
        assertNull(fields["Geld Vol."])
        assertFalse(fields.values.any { it.contains("503") || it.contains("20K") })
        val result=ProductScreenEvidence.read(ProductScreenEvidence.PACKAGE,lines,
            "2026-11-21T19:00:00Z")
        assertEquals(ProductScreenEvidence.Reason.NONE,result.reason)
        assertTrue(result.draft.contains("Geld (Anzeige ungeprüft): 32,92"))
        assertTrue(result.draft.contains("Brief (Anzeige ungeprüft): 32,93"))
        assertTrue(result.draft.contains("Anzeigezeit (Anzeige ungeprüft): 20/11/2026 19:28"))
        assertFalse(result.draft.contains("503,79"))
        assertFalse(result.draft.contains("Handelsfreigabe: ja"))
    }

    @Test fun bnPNoBidAskCannotUseLastPriceOrChartAsSubstitute() {
        val lines=listOf(line("CHF 503,79",50),
            line("DE000PJ77NE7 • BNP OTC",180),line("Kursdaten",300),
            line("Last EUR 0,001",390),line("Bid € —",460),
            line("Ask € —",520),line("Schluss € 0,001",590))
        val fields=QuoteLayout.extract(lines)
        assertEquals("0,001",fields["Zuletzt"])
        assertNull(fields["Geld"])
        assertNull(fields["Brief"])
        val result=ProductScreenEvidence.read(ProductScreenEvidence.PACKAGE,
            lines,"2026-11-21T19:01:00Z")
        assertEquals(ProductScreenEvidence.Reason.NONE,result.reason)
        assertTrue(result.draft.contains("Kursstatus (Anzeige ungeprüft): Geld/Brief nicht angezeigt"))
        assertFalse(result.draft.contains("Geld (Anzeige ungeprüft):"))
        assertFalse(result.draft.contains("Brief (Anzeige ungeprüft):"))
        assertFalse(result.draft.contains("Anzeigezeit (Anzeige ungeprüft):"))
    }

    @Test fun conflictingAliasQuotesStayUnconfirmed() {
        val fields=QuoteLayout.extract(listOf(line("Geld EUR 32,92",140),
            line("Bid EUR 32,93",220),line("Brief EUR 32,95",300)))
        assertNull(fields["Geld"])
        assertEquals("32,95",fields["Brief"])
        assertEquals(ProductScreenEvidence.Reason.QUOTES_INVALID,
            ProductScreenEvidence.read(ProductScreenEvidence.PACKAGE,
                listOf(line("DE000FH0S6S7",80),line("Bid EUR 33,00",180),
                    line("Ask EUR 32,00",235)),"2026-11-21T19:01:00Z").reason)
    }

    @Test fun alternativeSgAndBnpTitleWordsMapOnlyWithIssuerProductTitle() {
        val sg=listOf(line("SG Gold Future Turbo BEST Open-End Put",240),
            line("Barriere 3883.48 Basispreis 3883.48 Bezugsverhältnis 10 Leverage 9.99",280))
        val sgFields=QuoteLayout.productParameters(sg)
        assertEquals("3883,48",sgFields["KO-Schwelle"])
        assertEquals("3883,48",sgFields["Basispreis"])
        assertEquals("10",sgFields["Bv"])
        assertEquals("9,99",sgFields["Hebel"])
        assertTrue(QuoteLayout.productParameters(sg.drop(1)).isEmpty())
        val bnp=listOf(line("BNP GOLD Unlimited Long",240),
            line("Stop-Loss-Level 3692.9491 Strike 3692.9491 Ratio 10",280))
        val bnpFields=QuoteLayout.productParameters(bnp)
        assertEquals("3692,9491",bnpFields["KO-Schwelle"])
        assertEquals("3692,9491",bnpFields["Basispreis"])
        assertNull(bnpFields["Bv"])
        assertNull(bnpFields["Hebel"])
        val factor=listOf(line("BNP GOLD (COMEX) DEC. 26 Constant Leverage short R 1",240))
        assertTrue(QuoteLayout.productParameters(factor).isEmpty())
    }

    @Test fun wknAndActionButtonsNeverCreateIsinOrQuotes() {
        val lines=listOf(line("WKN PU0D10",130),line("K",200),
            line("V",260),line("G/V CHF 0,00",320),line("R",390))
        assertTrue(QuoteLayout.extract(lines).isEmpty())
        val result=ProductScreenEvidence.read(ProductScreenEvidence.PACKAGE,lines,
            "2026-11-21T19:02:00Z")
        assertEquals(ProductScreenEvidence.Reason.ISIN_MISSING,result.reason)
    }
}
