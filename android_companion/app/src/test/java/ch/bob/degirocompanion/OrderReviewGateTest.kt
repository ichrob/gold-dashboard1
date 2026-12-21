package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class OrderReviewGateTest {
    private class Ledger : OrderReviewLedger {
        val events = mutableListOf<OrderReviewAudit>()
        val reserved = mutableSetOf<String>()
        var failAudit = false
        override fun reserveOnce(orderId: String) = reserved.add(orderId)
        override fun audit(event: OrderReviewAudit) {
            if (failAudit) error("disk unavailable")
            events.add(event)
        }
    }
    private val ledger = Ledger()
    private var now = 100_000L
    private val gate = OrderReviewGate(ledger, { now }, { 1_800_000_000_000L + now })
    private val values = OrderReviewValues("DE000FB1KRE4","BUY",3,"LIMIT",1300,1300,
        "EUR","DAY","XSTU",100,4000,10000,0)
    private val request = OrderReviewRequest("order-1",values,50,100,5000,10000)
    private fun screen(v: OrderReviewValues? = values, window: String = "verified-window",
                       complete: Boolean = true, warning: Boolean = false) =
        OrderReviewObservation(v,window,complete,warning,now)
    private fun prepare(dry: Boolean = true) = requireNotNull(gate.prepare(request,screen(),dry).snapshot)
    private fun go(s: OrderReviewGate.Snapshot) {
        assertTrue(gate.approve(s.id,s.hash))
        now++
    }

    @Test fun dryRunNeverReservesOrExecutes() {
        val s=prepare()
        assertEquals(64,s.hash.length)
        go(s)
        assertEquals("DRY_RUN_NO_CLICK",gate.consume(screen()).code)
        assertTrue(ledger.reserved.isEmpty())
        assertEquals("SIMULATED",ledger.events.last().result)
        assertEquals("NO_SNAPSHOT",gate.consume(screen()).code)
    }

    @Test fun missingOrIncorrectFieldsBlock() {
        val variants = listOf(null,values.copy(isin="DE000FB1KRE5"),values.copy(side="SELL"),
            values.copy(quantity=1),values.copy(type="MARKET"),values.copy(limitMinor=1301),
            values.copy(quoteMinor=1400),values.copy(currency="CHF"),values.copy(venue="OTHER"),
            values.copy(validity="GTC"),values.copy(feeMinor=200),values.copy(totalMinor=3900),
            values.copy(availableMinor=0),values.copy(dayUsedMinor=1))
        variants.forEach {
            assertNull(gate.prepare(request,screen(it)).snapshot)
            assertEquals("BLOCKED",ledger.events.last().result)
        }
        assertNull(gate.prepare(request,screen(complete=false)).snapshot)
        assertNull(gate.prepare(request,screen(warning=true)).snapshot)
    }

    @Test fun matchingInvalidIdentityOrExcludedVenueStillBlocks() {
        listOf(values.copy(isin="DE000FB1KRE5"),values.copy(venue="SG OTC"),
            values.copy(venue="Swiss DOTS"),values.copy(venue="Over-The-Counter")).forEach {
            assertEquals("INVALID_FIELDS_OR_LIMITS",gate.prepare(request.copy(expected=it),screen(it)).code)
        }
    }

    @Test fun screenCapturedBeforeOrAtGoCannotBeReplayed() {
        val before=screen()
        val first=prepare()
        now+=150
        go(first)
        assertEquals("STALE_SCREEN",gate.consume(before).code)
        val second=prepare()
        assertTrue(gate.approve(second.id,second.hash))
        assertEquals("STALE_SCREEN",gate.consume(screen()).code)
        assertTrue(ledger.reserved.isEmpty())
    }

    @Test fun capsAndStaleReadBlock() {
        assertEquals("BUDGET_EXCEEDED",gate.prepare(request.copy(maxOrderMinor=3999),screen()).code)
        assertEquals("BUDGET_EXCEEDED",gate.prepare(request.copy(maxDayMinor=3999),screen()).code)
        val old=screen()
        now+=2001
        assertEquals("STALE_SCREEN",gate.prepare(request,old).code)
    }

    @Test fun goMustBeExplicitAndMatch() {
        val s=prepare()
        assertEquals("NO_OWNER_GO",gate.consume(screen()).code)
        assertFalse(gate.approve(s.id,s.hash))
        val other=prepare()
        assertFalse(gate.approve(other.id,"wrong hash"))
        assertEquals("NO_SNAPSHOT",gate.consume(screen()).code)
    }

    @Test fun expiryAndChangesInvalidateApproval() {
        val s=prepare();go(s)
        now+=45_000
        assertEquals("SNAPSHOT_EXPIRED",gate.consume(screen()).code)
        val s2=prepare();go(s2)
        assertEquals("SNAPSHOT_CHANGED",gate.consume(screen(values.copy(quoteMinor=1301))).code)
        val s3=prepare();go(s3)
        assertEquals("SNAPSHOT_CHANGED",gate.consume(screen(window="other-window")).code)
    }

    @Test fun duplicateOrderIsBlockedEvenWithNewGate() {
        val s=prepare(false);go(s)
        assertEquals("OWNER_HANDOFF_ONLY",gate.consume(screen()).code)
        val restarted=OrderReviewGate(ledger,{now},{now})
        val second=requireNotNull(restarted.prepare(request,screen(),false).snapshot)
        assertTrue(restarted.approve(second.id,second.hash))
        now++
        assertEquals("DUPLICATE_OR_LEDGER_ERROR",restarted.consume(screen()).code)
        assertEquals(1,ledger.reserved.size)
    }

    @Test fun unavailableClockDiscardsApprovalAndBlocksHandoff() {
        var failClock = false
        val protected = OrderReviewGate(ledger, { if (failClock) error("clock unavailable"); now }, { now })
        failClock = true
        assertEquals("CLOCK_ERROR",protected.prepare(request,screen(),false).code)
        failClock = false
        val first = requireNotNull(protected.prepare(request,screen(),false).snapshot)
        failClock = true
        assertFalse(protected.approve(first.id,first.hash))
        failClock = false
        assertEquals("NO_SNAPSHOT",protected.consume(screen()).code)
        val second = requireNotNull(protected.prepare(request,screen(),false).snapshot)
        assertTrue(protected.approve(second.id,second.hash))
        now++
        failClock = true
        assertEquals("CLOCK_ERROR",protected.consume(screen()).code)
        failClock = false
        assertEquals("NO_SNAPSHOT",protected.consume(screen()).code)
        assertTrue(ledger.reserved.isEmpty())
    }

    @Test fun auditFailureBlocksAndConsumesApproval() {
        ledger.failAudit=true
        assertEquals("AUDIT_FAILED",gate.prepare(request,screen()).code)
        ledger.failAudit=false
        val s=prepare();go(s)
        ledger.failAudit=true
        assertEquals("AUDIT_FAILED",gate.consume(screen()).code)
        assertTrue(ledger.reserved.isEmpty())
    }
}
