package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class ProductRereadReportPolicyTest {
    private val first = "DE000FB0CVV9"
    private val second = "DE000SQ02JQ6"
    private val batch = "a".repeat(32)

    @Test fun aSingleReportSeparatesRecoveredAndStillMissing() {
        val result = ProductRereadReportPolicy.report(listOf(first,second),listOf(
            ProductRereadReportPolicy.Row(first,"COMPLETE",2,emptyList()),
            ProductRereadReportPolicy.Row(second,"PARTIAL",2,listOf("Basispreis","Bv"))),false)!!
        assertTrue(result.contains("$first: nach Wiederholung"))
        assertTrue(result.contains("$second: nicht vollständig gelesen (2/2 Versuche); fehlt: Basispreis, Bv"))
        assertTrue(result.contains("keine Kurs- oder Handelsfreigabe"))
    }
    @Test fun sourceAbsenceIsNotAnEndOfProductOrReaderFailure() {
        val result = ProductRereadReportPolicy.report(listOf(first,second),listOf(
            ProductRereadReportPolicy.Row(first,"QUOTES_UNAVAILABLE",1,listOf("Geld","Brief")),
            ProductRereadReportPolicy.Row(second,"COMPLETE",1,emptyList())),false)!!
        assertTrue(result.contains("$first: keine Geld-/Briefanzeige (kein Nachweis einer Beendigung)"))
        assertTrue(result.contains("$second: fehlende Felder gezielt nachgelesen"))
        assertFalse(result.contains("nicht vollständig gelesen"))
    }
    @Test fun interruptedRunDoesNotPretendUnvisitedProductWasRead() {
        val result = ProductRereadReportPolicy.report(listOf(first,second),listOf(
            ProductRereadReportPolicy.Row(first,"PARTIAL",1,listOf("Hebel"))),true)!!
        assertTrue(result.contains("Leselauf unterbrochen"))
        assertTrue(result.contains("$second: nicht erreicht"))
        assertFalse(result.contains("$second: nicht vollständig gelesen"))
    }
    @Test fun rejectsForeignOrDuplicateRowsAndInvalidAttempt() {
        assertNull(ProductRereadReportPolicy.report(listOf(first),listOf(
            ProductRereadReportPolicy.Row(second,"COMPLETE",2,emptyList())),false))
        val row=ProductRereadReportPolicy.Row(first,"COMPLETE",2,emptyList())
        assertNull(ProductRereadReportPolicy.report(listOf(first),listOf(row,row),false))
        assertNull(ProductRereadReportPolicy.report(listOf(first),listOf(row.copy(attempts=3)),false))
    }
    @Test fun noticeIsClaimedOncePerSession() {
        val key=ProductRereadReportPolicy.sessionKey(batch,0)!!
        assertTrue(ProductRereadReportPolicy.shouldPublish(null,key))
        assertFalse(ProductRereadReportPolicy.shouldPublish(key,key))
        assertTrue(ProductRereadReportPolicy.shouldPublish(key,ProductRereadReportPolicy.sessionKey(batch,1)!!))
        assertNull(ProductRereadReportPolicy.sessionKey("invalid",0))
    }
}
