package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class ProductReturnTransitionTest {
    private val isin="DE000FD0S0G4"
    private val oldPage=listOf("Übersicht","Kursdaten","Geld EUR 10,20","Brief EUR 10,30",isin)
        .map { MorningReadPolicy.Node(it) } + MorningReadPolicy.Node("Order platzieren",clickable=true)
    private val search=listOf(
        MorningReadPolicy.Node("Märkte"),
        MorningReadPolicy.Node("Nach Produkttyp durchsuchen"),
        MorningReadPolicy.Node("",id="product-search",editable=true,focused=true)
    )
    private fun poll(nodes:List<MorningReadPolicy.Node>,time:Long=1100,window:Int=7):
        ProductReturnTransition.State {
        val t=ProductReturnTransition()
        t.begin(isin,7,1000)
        return t.poll(nodes,window,time)
    }

    @Test fun rebuildingSearchWaitsWithoutContinuingOrSendingBack() {
        val partial=listOf(MorningReadPolicy.Node("",id="product-search",editable=true))
        val t=ProductReturnTransition();t.begin(isin,7,1000)
        assertEquals(ProductReturnTransition.State.WAITING,t.poll(partial,7,1500))
        assertFalse(t.safeBackRetry(partial,7,2400))
        assertEquals(ProductReturnTransition.State.WAITING,t.poll(partial,7,8999))
        assertEquals(ProductReturnTransition.State.FAILED,t.poll(partial,7,10000))
        assertEquals(ProductReturnTransition.Failure.TIMEOUT,t.failure)
        t.begin(isin,7,10000)
        assertEquals(ProductReturnTransition.State.WAITING,t.poll(partial,7,10500))
        assertEquals(ProductReturnTransition.State.READY,t.poll(search,7,11000))
    }
    @Test fun partialSearchNeverHidesProtectedInputOrWindowChange() {
        val partial=listOf(MorningReadPolicy.Node("",id="product-search",editable=true))
        for(extra in listOf(MorningReadPolicy.Node("Passwort",password=true),
            MorningReadPolicy.Node("Limitpreis"),MorningReadPolicy.Node("",editable=true,id="quantity"),
            MorningReadPolicy.Node("Produktdetails"))) {
            assertEquals(ProductReturnTransition.State.FAILED,poll(partial+extra))
        }
        val t=ProductReturnTransition();t.begin(isin,7,1000)
        assertEquals(ProductReturnTransition.State.FAILED,t.poll(partial,8,1100))
        assertEquals(ProductReturnTransition.Failure.WINDOW,t.failure)
    }

    @Test fun alreadyReturnedSearchCanContinueWithoutAnotherBack() {
        val recent=search + listOf("Zuletzt", "Alle löschen", "DE000SX7PE82", "DE000FG9NLJ8")
            .map { MorningReadPolicy.Node(it) }
        val t=ProductReturnTransition()
        assertTrue(t.confirmSearch(recent,isin,7,1000))
        assertEquals(ProductReturnTransition.State.IDLE,t.poll(oldPage,7,1001))
        assertFalse(t.confirmSearch(oldPage,isin,7,1000))
        for (bad in listOf(MorningReadPolicy.Node("Order bestätigen"),
            MorningReadPolicy.Node("Passwort"),MorningReadPolicy.Node("",sensitive=true),
            MorningReadPolicy.Node("",id="order-quantity",editable=true)))
            assertFalse(t.confirmSearch(recent+bad,isin,7,1000))
    }

    @Test fun realSamsungMarketsRecentHomeCanCompleteReturnWithoutVisibleTabLabel() {
        // User's 22 Nov 06:42 screenshot: Markets home has the full search
        // prompt, browse category and recent Gold items. The bottom
        // navigation label may be absent from the accessibility snapshot.
        val recentHome=listOf(
            MorningReadPolicy.Node("Mit Namen, ISIN oder Symbol suchen",clickable=true),
            MorningReadPolicy.Node("Nach Produkttyp durchsuchen"),
            MorningReadPolicy.Node("Zuletzt"),
            MorningReadPolicy.Node("Alle löschen"),
            MorningReadPolicy.Node("DE000FB084D1"),
            MorningReadPolicy.Node("DE000SX7PE74"),
            MorningReadPolicy.Node("DE000PJ77NE7"),
            MorningReadPolicy.Node("K",clickable=true),
            MorningReadPolicy.Node("V",clickable=true)
        )
        assertEquals(ProductReturnTransition.State.READY,poll(recentHome,1800))
        // Multiple recent ISINs belong to the search list, NOT to a
        // product detail; acceptance never clicks those rows or K/V.
        assertEquals(ProductReturnTransition.State.READY,poll(recentHome,1800,8))
        for (required in listOf("Mit Namen, ISIN oder Symbol suchen",
                "Nach Produkttyp durchsuchen","Zuletzt","Alle löschen")) {
            assertNotEquals(ProductReturnTransition.State.READY,
                poll(recentHome.filterNot { it.text==required },1800))
        }
        for (danger in listOf(
            MorningReadPolicy.Node("Kursdaten"),
            MorningReadPolicy.Node("Produktdetails"),
            MorningReadPolicy.Node("Limitpreis"),
            MorningReadPolicy.Node("Passwort",password=true),
            MorningReadPolicy.Node("",editable=true,id="order-quantity"),
            MorningReadPolicy.Node("",sensitive=true))) {
            assertEquals(ProductReturnTransition.State.FAILED,poll(recentHome+danger,1800))
        }
        // An unsupported generic preview remains passive and times out.
        val generic=listOf(MorningReadPolicy.Node("Zuletzt"),
                           MorningReadPolicy.Node("Alle löschen"),
                           MorningReadPolicy.Node("Mit Namen, ISIN oder Symbol suchen"))
        assertEquals(ProductReturnTransition.State.WAITING,poll(generic,1800))
        assertEquals(ProductReturnTransition.State.FAILED,poll(generic,10000))
    }

    @Test fun slowerReturnWithinNineSecondsOnlyAcceptsGenuineSearch() {
        val recent=listOf(
            MorningReadPolicy.Node("Mit Namen, ISIN oder Symbol suchen",clickable=true),
            MorningReadPolicy.Node("Nach Produkttyp durchsuchen"),
            MorningReadPolicy.Node("Zuletzt"),MorningReadPolicy.Node("Alle löschen")
        )
        val t=ProductReturnTransition()
        t.begin(isin,7,1000)
        assertEquals(ProductReturnTransition.State.WAITING,t.poll(oldPage,7,5999))
        assertEquals(ProductReturnTransition.State.WAITING,t.poll(oldPage,7,8999))
        assertEquals(ProductReturnTransition.State.READY,t.poll(recent,7,9800))
        val stillOld=ProductReturnTransition()
        stillOld.begin(isin,7,1000)
        assertEquals(ProductReturnTransition.State.FAILED,stillOld.poll(oldPage,7,10000))
        assertEquals(ProductReturnTransition.Failure.TIMEOUT,stillOld.failure)
    }

    @Test fun boundedSecondBackRequiresSameVisibleProductAndSafeReadOnlyPage() {
        val t=ProductReturnTransition()
        t.begin(isin,7,1000)
        assertEquals(ProductReturnTransition.State.WAITING,t.poll(oldPage,7,1200))
        assertFalse(t.safeBackRetry(oldPage,7,1800))
        assertTrue(t.safeBackRetry(oldPage,7,2400))
        assertFalse(t.safeBackRetry(oldPage,7,3700))
        assertEquals(ProductReturnTransition.State.WAITING,t.poll(oldPage,7,4300))
        assertEquals(ProductReturnTransition.State.FAILED,t.poll(oldPage,7,11400))
    }

    @Test fun retryNeverActsOnOtherIsinWindowOrderOrSearch() {
        fun allowed(nodes:List<MorningReadPolicy.Node>,window:Int=7):Boolean {
            val t=ProductReturnTransition();t.begin(isin,7,1000)
            t.poll(nodes,window,2400)
            return t.safeBackRetry(nodes,window,2400)
        }
        assertFalse(allowed(search))
        assertFalse(allowed(oldPage,8))
        assertFalse(allowed(oldPage+MorningReadPolicy.Node("DE000FE2JJ20")))
        assertFalse(allowed(oldPage+MorningReadPolicy.Node("Order bestätigen")))
        assertFalse(allowed(oldPage+MorningReadPolicy.Node("Passwort")))
        assertFalse(allowed(oldPage+MorningReadPolicy.Node("",editable=true)))
        assertFalse(allowed(oldPage.filterNot { it.text==isin }))
    }

    @Test fun previousProductIsNeverPassedToNextTargetEvenOnTimeout() {
        val t=ProductReturnTransition()
        assertEquals(ProductReturnTransition.State.IDLE,t.poll(oldPage,7,1000))
        t.begin(isin,7,1000)
        assertEquals(ProductReturnTransition.State.WAITING,t.poll(oldPage,7,1001))
        assertEquals(ProductReturnTransition.State.WAITING,t.poll(oldPage,7,8999))
        assertEquals(ProductReturnTransition.State.FAILED,t.poll(oldPage,7,10000))
        assertEquals(ProductReturnTransition.State.IDLE,t.poll(oldPage,7,10001))
    }
    @Test fun onlyVerifiedMarketsSearchReleasesNextProduct() {
        val t=ProductReturnTransition();t.begin(isin,7,1000)
        assertEquals(ProductReturnTransition.State.WAITING,t.poll(oldPage,7,1100))
        assertEquals(ProductReturnTransition.State.READY,t.poll(search,7,1200))
        assertEquals(ProductReturnTransition.State.IDLE,t.poll(oldPage,7,1300))
    }
    @Test fun genericSearchInputWithoutMarketsEvidenceNeverReleases() {
        val partial=listOf(MorningReadPolicy.Node("",id="product-search",editable=true))
        assertEquals(ProductReturnTransition.State.WAITING,poll(partial))
        assertEquals(ProductReturnTransition.State.FAILED,poll(partial,10000))
        assertEquals(ProductReturnTransition.State.FAILED,poll(
            search+MorningReadPolicy.Node("",id="order-quantity",editable=true)))
    }
    @Test fun globalOrderLauncherBesideVerifiedSearchIsNotAnOrderForm() {
        val isolated=search+MorningReadPolicy.Node("Order platzieren",clickable=true)
        assertEquals(ProductReturnTransition.State.READY,poll(isolated))
    }
    @Test fun oldOverviewRemainsPassiveUntilSearchOrFailClosed() {
        val old=listOf(MorningReadPolicy.Node("Übersicht"),
            MorningReadPolicy.Node(isin),
            MorningReadPolicy.Node("Order platzieren",clickable=true))
        assertEquals(ProductReturnTransition.State.WAITING,poll(old,2399))
        assertEquals(ProductReturnTransition.State.WAITING,poll(old,2400))
        assertEquals(ProductReturnTransition.State.FAILED,poll(old,10000))
    }
    @Test fun realOrderFormsAndChangedIdentityAlwaysFailClosed() {
        for(extra in listOf(MorningReadPolicy.Node("Order bestätigen"),
            MorningReadPolicy.Node("Limitpreis"),MorningReadPolicy.Node("Passwort"),
            MorningReadPolicy.Node("",editable=true),MorningReadPolicy.Node("",sensitive=true),
            MorningReadPolicy.Node("DE000FE2JJ20"))) {
            assertEquals(ProductReturnTransition.State.FAILED,poll(oldPage+extra))
        }
    }
    @Test fun searchWithOrderConfirmationIsNeverAccepted() {
        val form=search + MorningReadPolicy.Node("Order bestätigen")
        assertEquals(ProductReturnTransition.State.FAILED,poll(form))
        assertEquals(ProductReturnTransition.State.FAILED,poll(
            search+MorningReadPolicy.Node("Limitpreis")))
    }
    @Test fun unknownWindowCannotBeTreatedAsSearchWithoutEvidence() {
        assertEquals(ProductReturnTransition.State.FAILED,poll(oldPage,1100,8))
        assertEquals(ProductReturnTransition.State.FAILED,poll(oldPage,999))
        // Window IDs are not proof; a verified Markets search has its own
        // independent content validation.
        assertEquals(ProductReturnTransition.State.READY,poll(search,1100,8))
    }
}
