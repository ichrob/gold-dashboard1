package ch.bob.degirocompanion

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class OrderSummaryEvidenceTest {
    @Test fun requiresSeparateFooterWithoutOrderPlacement() {
        assertTrue(OrderSummaryEvidence.budgetSummary(listOf("Gesamtbetrag der Order","Orderdauer")))
        assertFalse(OrderSummaryEvidence.budgetSummary(listOf("Order bestätigen")))
        assertFalse(OrderSummaryEvidence.budgetSummary(listOf("Bestätigen","Abbrechen")))
        assertTrue(OrderSummaryEvidence.footerVisible(listOf("Abbrechen","Bestätigen")))
        assertFalse(OrderSummaryEvidence.footerVisible(listOf("Bestätigen")))
        assertFalse(OrderSummaryEvidence.footerVisible(listOf("Order platzieren","Bestätigen","Abbrechen")))
        assertTrue(OrderSummaryEvidence.safeSummaryViewport(listOf("Auswirkung auf Finanzrahmen")))
        assertFalse(OrderSummaryEvidence.safeSummaryViewport(listOf("Unbekannte Seite")))
    }
    @Test fun detectsSummaryBeforeScrollingToFooter() {
        assertTrue(OrderSummaryEvidence.visible(listOf("Orderdauer","Gesamtbetrag der Order","Kauf 1")))
        assertTrue(OrderSummaryEvidence.visible(listOf("Gesamtbetrag der Order","Bestätigen","Abbrechen")))
        assertTrue(OrderSummaryEvidence.visible(listOf("Order bestätigen")))
        assertFalse(OrderSummaryEvidence.visible(listOf("Bestätigen","Abbrechen")))
        assertFalse(OrderSummaryEvidence.visible(listOf("Order platzieren","Orderdauer","Gesamtbetrag der Order")))
    }
}
