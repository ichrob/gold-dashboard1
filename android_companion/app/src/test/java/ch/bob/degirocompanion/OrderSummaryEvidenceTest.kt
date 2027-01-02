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
    @Test fun requiresBothFooterLabelsInsideTheCurrentViewport() {
        val viewport=OrderSummaryEvidence.Bounds(0, 100, 400, 800)
        fun label(text: String, top: Int, bottom: Int)=OrderSummaryEvidence.PositionedCaption(
            text, OrderSummaryEvidence.Bounds(30,top,370,bottom)
        )
        val cancel=label("Abbrechen", 630, 700)
        val confirm=label("Bestätigen", 710, 780)
        assertTrue(OrderSummaryEvidence.footerVisibleInViewport(listOf(cancel,confirm),viewport))
        assertFalse(OrderSummaryEvidence.footerVisibleInViewport(listOf(cancel,label("Bestätigen",810,880)),viewport))
        assertFalse(OrderSummaryEvidence.footerVisibleInViewport(listOf(cancel,label("Bestätigen",760,820)),viewport))
        assertFalse(OrderSummaryEvidence.footerVisibleInViewport(listOf(cancel,label("Bestätigen",0,0)),viewport))
        assertFalse(OrderSummaryEvidence.footerVisibleInViewport(listOf(label("Abbrechen",810,880),confirm),viewport))
        assertFalse(OrderSummaryEvidence.footerVisibleInViewport(listOf(cancel,confirm,label("Order platzieren",810,880)),viewport))
        assertFalse(OrderSummaryEvidence.footerVisibleInViewport(listOf(cancel,confirm),OrderSummaryEvidence.Bounds(0,0,0,0)))
    }
    @Test fun detectsSummaryBeforeScrollingToFooter() {
        assertTrue(OrderSummaryEvidence.visible(listOf("Orderdauer","Gesamtbetrag der Order","Kauf 1")))
        assertTrue(OrderSummaryEvidence.visible(listOf("Gesamtbetrag der Order","Bestätigen","Abbrechen")))
        assertTrue(OrderSummaryEvidence.visible(listOf("Order bestätigen")))
        assertFalse(OrderSummaryEvidence.visible(listOf("Bestätigen","Abbrechen")))
        assertFalse(OrderSummaryEvidence.visible(listOf("Order platzieren","Orderdauer","Gesamtbetrag der Order")))
    }
}
