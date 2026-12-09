package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class ProductReadRequestTest {
    @Test fun catalogBudgetReadDoesNotConsumeRenewOrCancelARequest() {
        ProductReadRequest.cancel()
        assertNull(ProductReadRequest.requestedBudget())
        var cancellations = 0
        ProductReadRequest.onCancelled = { cancellations++ }
        try {
            ProductReadRequest.start(1000, 45000L, 15)
            val expected = ProductReadRequest.Budget(45000L, 15)
            repeat(100) { assertEquals(expected, ProductReadRequest.requestedBudget()) }
            assertEquals(0, cancellations)
            assertTrue(ProductReadRequest.attempt(1000))
            assertEquals(45000L, ProductReadRequest.remainingMillis(1000))
            assertEquals(expected, ProductReadRequest.requestedBudget())
            assertFalse(ProductReadRequest.active(46000))
            assertEquals(1, cancellations)
            assertNull(ProductReadRequest.requestedBudget())

            ProductReadRequest.start(100000, 45000L, 15)
            repeat(15) { assertTrue(ProductReadRequest.attempt(100000 + it * 1000L)) }
            repeat(100) { assertEquals(expected, ProductReadRequest.requestedBudget()) }
            assertEquals(1, cancellations)
            assertFalse(ProductReadRequest.attempt(115000))
            assertEquals(ProductReadRequest.End.ATTEMPT_LIMIT, ProductReadRequest.endReason)
            assertEquals(2, cancellations)
        } finally { ProductReadRequest.onCancelled = null; ProductReadRequest.cancel() }
    }

    @Test fun explicitStartNotifiesReaderWithoutWaitingForWindowEvents() {
        var starts = 0
        ProductReadRequest.onStarted = { starts++ }
        try {
            ProductReadRequest.start(1000)
            assertEquals(1, starts)
            ProductReadRequest.cancel()
            assertEquals(1, starts)
            ProductReadRequest.start(2000)
            assertEquals(2, starts)
        } finally { ProductReadRequest.onStarted = null; ProductReadRequest.cancel() }
    }
    @Test fun requestRequiresStartAndExpiresWithoutPersisting() {
        ProductReadRequest.cancel()
        assertFalse(ProductReadRequest.attempt(1000))
        ProductReadRequest.start(1000)
        assertTrue(ProductReadRequest.active(60999))
        assertFalse(ProductReadRequest.attempt(61000))
        assertEquals(ProductReadRequest.End.TIMEOUT, ProductReadRequest.endReason)
        ProductReadRequest.start(1000)
        assertFalse(ProductReadRequest.active(999))
        assertEquals(ProductReadRequest.End.CLOCK_CHANGED, ProductReadRequest.endReason)
    }
    @Test fun eventFloodIsThrottledAndHasFiniteBudget() {
        ProductReadRequest.start(1000)
        assertTrue(ProductReadRequest.attempt(1000))
        repeat(999) { assertFalse(ProductReadRequest.attempt(1001 + it.toLong())) }
        for (i in 1..29) assertTrue(ProductReadRequest.attempt(1000 + i * 1000L))
        assertFalse(ProductReadRequest.attempt(31000))
        assertEquals(ProductReadRequest.End.ATTEMPT_LIMIT, ProductReadRequest.endReason)
    }
    @Test fun resumedRequestKeepsOriginalDeadlineAndReleasesOnExpiryOrStop() {
        var releases = 0
        ProductReadRequest.onCancelled = { releases++ }
        try {
            ProductReadRequest.start(1000)
            assertEquals(60000L, ProductReadRequest.remainingMillis(1000))
            assertEquals(10000L, ProductReadRequest.remainingMillis(51000))
            assertEquals(0L, ProductReadRequest.remainingMillis(61000))
            assertEquals(1, releases)
            assertEquals(0L, ProductReadRequest.remainingMillis(62000))
            assertEquals(1, releases)
            ProductReadRequest.start(70000)
            ProductReadRequest.cancel()
            assertEquals(2, releases)
            assertEquals(0L, ProductReadRequest.remainingMillis(71000))
        } finally { ProductReadRequest.onCancelled = null; ProductReadRequest.cancel() }
    }
    @Test fun explicitGoldExtensionIsFiniteAndNeverChangesOrdinaryReadBudget() {
        ProductReadRequest.start(1000,120000L,60)
        assertEquals(120000L,ProductReadRequest.remainingMillis(1000))
        assertTrue(ProductReadRequest.active(120999))
        assertFalse(ProductReadRequest.active(121000))
        assertEquals(ProductReadRequest.End.TIMEOUT,ProductReadRequest.endReason)
        ProductReadRequest.start(1000,120000L,60)
        for(i in 0..59) assertTrue(ProductReadRequest.attempt(1000+i*1000L))
        assertFalse(ProductReadRequest.attempt(61000))
        assertEquals(ProductReadRequest.End.ATTEMPT_LIMIT,ProductReadRequest.endReason)
        ProductReadRequest.start(70000)
        assertEquals(60000L,ProductReadRequest.remainingMillis(70000))
        assertFalse(ProductReadRequest.active(130000))
        assertEquals(ProductReadRequest.End.TIMEOUT,ProductReadRequest.endReason)
        ProductReadRequest.cancel()
    }
    @Test fun invalidExtensionCannotCreateUnboundedReader() {
        for(bad in listOf(0L,120001L)) {
            try {
                ProductReadRequest.start(1000,bad,60)
                fail("Invalid duration accepted")
            } catch(_:IllegalArgumentException) { }
        }
        try {
            ProductReadRequest.start(1000,120000L,61)
            fail("Invalid attempt limit accepted")
        } catch(_:IllegalArgumentException) { }
        ProductReadRequest.cancel()
    }
    @Test fun bobStartAndHistoricalGoldButtonShareTheSameFiniteLease() {
        ProductReadRequest.startGoldList(1000)
        assertEquals(120000L,ProductReadRequest.remainingMillis(1000))
        assertTrue(ProductReadRequest.active(120999))
        assertFalse(ProductReadRequest.active(121000))
        assertEquals(ProductReadRequest.End.TIMEOUT,ProductReadRequest.endReason)
        ProductReadRequest.start(200000)
        assertEquals(60000L,ProductReadRequest.remainingMillis(200000))
        ProductReadRequest.cancel()
    }
    @Test fun cancellationAndNewStartDoNotReuseOldBudget() {
        ProductReadRequest.start(1000)
        assertTrue(ProductReadRequest.attempt(1000))
        ProductReadRequest.cancel()
        assertFalse(ProductReadRequest.attempt(2000))
        ProductReadRequest.start(3000)
        assertTrue(ProductReadRequest.attempt(3000))
        ProductReadRequest.cancel()
    }
}
