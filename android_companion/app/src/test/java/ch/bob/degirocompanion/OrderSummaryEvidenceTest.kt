package ch.bob.degirocompanion

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class OrderSummaryEvidenceTest {
    @Test fun detectsSummaryBeforeScrollingToFooter() {
        assertTrue(OrderSummaryEvidence.visible(listOf("Orderdauer","Gesamtbetrag der Order","Kauf 1")))
        assertTrue(OrderSummaryEvidence.visible(listOf("Gesamtbetrag der Order","Bestätigen","Abbrechen")))
        assertTrue(OrderSummaryEvidence.visible(listOf("Order bestätigen")))
        assertFalse(OrderSummaryEvidence.visible(listOf("Bestätigen","Abbrechen")))
        assertFalse(OrderSummaryEvidence.visible(listOf("Order platzieren","Orderdauer","Gesamtbetrag der Order")))
    }
}
