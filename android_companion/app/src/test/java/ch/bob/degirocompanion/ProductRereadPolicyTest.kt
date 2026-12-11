package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class ProductRereadPolicyTest {
    private val batch = "a".repeat(32)
    private val first = "DE000FB0CVV9"
    private val second = "DE000SQ02JQ6"
    private val now = 100000L
    private val plan = ProductRereadPolicy.State(batch, now, listOf(
        SelectiveDetailPlan.Entry(first, listOf("Geld","Brief","Anzeigezeit")),
        SelectiveDetailPlan.Entry(second, listOf("KO-Schwelle"))))

    @Test fun onlyActuallyObservedRequestedFieldsClear() {
        val partial = ProductRereadPolicy.afterRead(plan,batch,first,setOf("Geld","Brief"),setOf("Brief"),true)
        assertEquals(setOf("Brief","Anzeigezeit"), partial.entries!![0].missingFields.toSet())
        assertEquals(plan.entries!![1],partial.entries[1])
        val done = ProductRereadPolicy.afterRead(partial,batch,first,setOf("Brief","Anzeigezeit"),emptySet(),true)
        assertEquals(listOf(second),done.entries!!.map { it.isin })
    }

    @Test fun failedReadAndForeignBatchNeverClear() {
        val failed = ProductRereadPolicy.afterRead(plan,batch,first,setOf("Geld"),emptySet(),false)
        assertEquals(plan.entries!![0].missingFields.toSet(),failed.entries!![0].missingFields.toSet())
        assertEquals(plan,ProductRereadPolicy.afterRead(plan,"b".repeat(32),first,setOf("Geld"),emptySet(),true))
        assertEquals(plan,ProductRereadPolicy.afterRead(plan,batch,first,setOf("Geld"),setOf("Brief"),true))
    }

    @Test fun newListAndUnknownPlanReplaceOldMarksButOldReceiptCannotRollBack() {
        val unknown = ProductRereadPolicy.State("b".repeat(32),now+1,null)
        assertEquals(unknown,ProductRereadPolicy.accept(plan,unknown,now+1))
        assertEquals(unknown,ProductRereadPolicy.accept(unknown,plan,now+1))
        assertEquals(emptyList<String>(),ProductRereadPolicy.suggestions(unknown,unknown.batch,listOf(first),now+1))
        val invalid = plan.copy(entries = plan.entries!! + plan.entries[0])
        assertEquals(plan,ProductRereadPolicy.accept(plan,invalid,now))
    }

    @Test fun onlyCurrentMatchingListIsPreselected() {
        assertEquals(listOf(first),ProductRereadPolicy.suggestions(plan,batch,listOf(first),now))
        assertEquals(emptyList<String>(),ProductRereadPolicy.suggestions(plan,batch,listOf(first),now+86400001L))
        assertEquals(emptyList<String>(),ProductRereadPolicy.suggestions(plan,"b".repeat(32),listOf(first),now))
        assertEquals(emptyList<String>(),ProductRereadPolicy.suggestions(plan,batch,listOf(first),now-1))
    }

    private val at = java.time.Instant.parse("2026-12-11T07:00:00Z").toEpochMilli()
    private val start = plan.copy(capturedAt = at - 1000)
    private val prices = setOf("Geld", "Brief", "Anzeigezeit")
    private fun read(display: String?, capture: Long = at, unavailable: Boolean = false,
                     initial: ProductRereadPolicy.State = start): ProductRereadPolicy.State {
        val draft = buildString {
            appendLine("ISIN: $first")
            appendLine("Erfasst: ${java.time.Instant.ofEpochMilli(capture)}")
            if (unavailable) appendLine("Kursstatus (Anzeige ungeprüft): Geld/Brief nicht angezeigt")
            else {
                appendLine("Geld (Anzeige ungeprüft): 1,00")
                appendLine("Brief (Anzeige ungeprüft): 1,01")
            }
            if (display != null) appendLine("Anzeigezeit (Anzeige ungeprüft): $display")
        }
        return ProductRereadPolicy.recorded(initial, batch, first, prices,
            if (unavailable) prices else emptySet(), draft, at + 1000)
    }

    @Test fun repeatedReceiptCannotRestoreMarksOrChangeListIdentity() {
        val result = read("11/12/2026 08:00")
        assertEquals(listOf(second), result.entries!!.map { it.isin })
        for (other in listOf(start, start.copy(batch = "c".repeat(32)), start.copy(entries = null),
            start.copy(capturedAt = at + 10000), start.copy(capturedAt = at))) {
            assertEquals(result, ProductRereadPolicy.accept(result, other, at))
        }
        assertEquals(start, ProductRereadPolicy.accept(start.copy(entries = null), start, at))
        val fresh = start.copy(batch = "b".repeat(32), capturedAt = at)
        assertEquals(fresh, ProductRereadPolicy.accept(result, fresh, at))
    }

    @Test fun displayTimeExpiresIndependentlyOfListAndTerms() {
        val result = read("11/12/2026 08:00")
        val limit = at + 14L * 3600000
        assertEquals(listOf(second), ProductRereadPolicy.visible(result, limit)!!.map { it.isin })
        val expired = ProductRereadPolicy.visible(result, limit + 1)!!
        assertEquals(prices, expired.single { it.isin == first }.missingFields.toSet())
        assertEquals(listOf("KO-Schwelle"), expired.single { it.isin == second }.missingFields)
        assertEquals(listOf(first), ProductRereadPolicy.suggestions(result, batch, listOf(first), limit + 1))
        val onlyClock = ProductRereadPolicy.recorded(result,batch,first,setOf("Anzeigezeit"),
            emptySet(),"ISIN: $first\nErfasst: 2026-12-11T21:01:00Z\nAnzeigezeit (Anzeige ungeprüft): 11/12/2026 22:01",
            limit + 60000)
        // Even after expiry a fresh time alone cannot date the stale pair.
        assertEquals(at, onlyClock.observations.getValue(first).displayed)
        assertEquals(prices,
            ProductRereadPolicy.visible(onlyClock, limit + 60000)!!.single { it.isin == first }.missingFields.toSet())
        val renewedAt = limit + 120000
        val renewed = ProductRereadPolicy.recorded(onlyClock,batch,first,prices,emptySet(),buildString {
            appendLine("ISIN: $first")
            appendLine("Erfasst: 2026-12-11T21:02:00Z")
            appendLine("Geld (Anzeige ungeprüft): 1,00")
            appendLine("Brief (Anzeige ungeprüft): 1,01")
            appendLine("Anzeigezeit (Anzeige ungeprüft): 11/12/2026 22:02")
        }, renewedAt)
        assertEquals(renewedAt, renewed.observations.getValue(first).displayed)
        assertEquals(listOf(second), ProductRereadPolicy.visible(renewed, renewedAt)!!.map { it.isin })
        val old = read("10/12/2026 17:59")
        assertEquals(prices, ProductRereadPolicy.visible(old, at)!!.single { it.isin == first }.missingFields.toSet())
    }

    @Test fun missingInvalidOrFutureClockCannotClearTime() {
        for (raw in listOf(null, "31/02/2026 08:00", "11/12/2026 08:01", "08:00",
                "25/10/2026 02:30", "29/03/2026 02:30")) {
            val state = read(raw)
            assertNull(state.observations.getValue(first).displayed)
            assertEquals(listOf("Anzeigezeit"),
                ProductRereadPolicy.visible(state, at)!!.single { it.isin == first }.missingFields)
        }
        assertEquals(start, read("11/12/2026 08:00", at + 2000))
        assertEquals(start, read("11/12/2026 08:00", at - 2000))
    }

    @Test fun noQuotesIsNotProofOfClosureOrAnAutomaticRetry() {
        val silent = read(null, unavailable = true)
        assertTrue(silent.observations.getValue(first).unavailable)
        assertEquals(listOf(second), ProductRereadPolicy.suggestions(silent,batch,listOf(first,second),at))
        val fixed = read("11/12/2026 08:00", at+1000, initial = silent)
        assertFalse(fixed.observations.getValue(first).unavailable)
        assertEquals(fixed, read(null, unavailable = true, initial = fixed))
        assertEquals(listOf(second), ProductRereadPolicy.visible(fixed, at+1000)!!.map { it.isin })
    }

    @Test fun validUnmarkedProductRequiresAuthenticatedRefreshOfCurrentList() {
        val clear = start.copy(entries = emptyList())
        assertEquals(clear, read("11/12/2026 08:00", initial = clear))
        assertEquals(clear, ProductRereadPolicy.confirmRefresh(clear, "c".repeat(32), listOf(first), at))
        assertEquals(clear, ProductRereadPolicy.confirmRefresh(clear, batch, listOf(first, first), at))
        assertEquals(clear, ProductRereadPolicy.confirmRefresh(clear, batch, listOf("invalid"), at))
        val other = ProductRereadPolicy.confirmRefresh(clear, batch, listOf(second), at)
        assertEquals(other, read("11/12/2026 08:00", initial = other))
        val allowed = ProductRereadPolicy.confirmRefresh(clear, batch, listOf(first), at)
        assertTrue(ProductRereadPolicy.visible(allowed, at)!!.isEmpty())
        val observed = read("11/12/2026 08:00", initial = allowed)
        assertTrue(ProductRereadPolicy.visible(observed, at)!!.isEmpty())
        val expired = at + 14L * 3600000 + 1
        assertEquals(listOf(first), ProductRereadPolicy.suggestions(observed, batch, listOf(first), expired))
        val next = clear.copy(batch = "d".repeat(32), capturedAt = at + 1)
        assertEquals(next, ProductRereadPolicy.accept(observed, next, at + 1))
    }

    @Test fun newerClockOrSingleSideDoesNotExtendExistingPairBeforeExpiry() {
        val saved = read("11/12/2026 08:00")
        val limit = at + 14L * 3600000
        for (side in listOf("", "Geld", "Brief")) {
            val fields = if (side.isEmpty()) setOf("Anzeigezeit") else setOf(side, "Anzeigezeit")
            val draft = buildString {
                appendLine("ISIN: $first")
                appendLine("Erfasst: 2026-12-11T20:59:00Z")
                appendLine("Anzeigezeit (Anzeige ungeprüft): 11/12/2026 21:59")
                if (side.isNotEmpty()) appendLine("$side (Anzeige ungeprüft): 1,00")
            }
            val updated = ProductRereadPolicy.recorded(saved, batch, first, fields, emptySet(), draft, limit - 60000)
            assertEquals(at, updated.observations.getValue(first).displayed)
            assertEquals(limit - 60000, updated.observations.getValue(first).captured)
            assertEquals(listOf(second), ProductRereadPolicy.visible(updated, limit)!!.map { it.isin })
            assertEquals(prices, ProductRereadPolicy.visible(updated, limit + 1)!!
                .single { it.isin == first }.missingFields.toSet())
        }
    }

    @Test fun noDisplaySuppressesOnlyQuoteFieldsNotIndependentTerms() {
        val mixed = start.copy(entries = listOf(
            SelectiveDetailPlan.Entry(first, prices.toList() + listOf("Basispreis", "Bv"))))
        val silent = read(null, unavailable = true, initial = mixed)
        fun pending(s: ProductRereadPolicy.State) =
            ProductRereadPolicy.pending(s, ProductRereadPolicy.visible(s, at)!!.single()).toSet()
        fun hints(s: ProductRereadPolicy.State) =
            ProductRereadPolicy.suggestions(s, batch, listOf(first), at)
        assertEquals(setOf("Basispreis", "Bv"), pending(silent))
        assertEquals(listOf(first), hints(silent))
        val partial = ProductRereadPolicy.afterRead(silent, batch, first, setOf("Bv"), emptySet(), true)
        assertEquals(setOf("Basispreis"), pending(partial))
        assertEquals(listOf(first), hints(partial))
        val complete = ProductRereadPolicy.afterRead(partial, batch, first, setOf("Basispreis"), emptySet(), true)
        assertTrue(pending(complete).isEmpty())
        assertTrue(hints(complete).isEmpty())
        assertTrue(complete.observations.getValue(first).unavailable)
    }
}
