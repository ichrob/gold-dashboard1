package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class FinalReadReturnPolicyTest {
    private val isin = "DE000FB0CVK2"
    private val draft = "BOB APP-LESEENTWURF – NICHT VERIFIZIERT\nISIN: $isin\nGeld (Anzeige ungeprüft): 6,74"
    private fun allowed(
        code: String = "READ",
        evidence: String = draft,
        expected: String = isin,
        previous: Int? = 12,
        current: Int? = 12,
        pkg: String? = ProductScreenEvidence.PACKAGE,
        awake: Boolean = true,
        locked: Boolean = false,
        session: Boolean = true
    ) = FinalReadReturnPolicy.allowed(code, evidence, expected, previous,
        current, pkg, awake, locked, session)

    @Test fun abortedReadReturnsOnlyWithAnExplicitSafeLocalStatusScope() {
        assertTrue(FinalReadReturnPolicy.allowedAbort("RETURN_NOT_CONFIRMED",
            ProductScreenEvidence.PACKAGE,true,false,true,true))
        for(code in listOf("COMPLETE","USER_INTERRUPTED","SCREEN_LOCKED",
            "PROTECTED_VIEW","RETURN_FAILED")) {
            assertFalse(FinalReadReturnPolicy.allowedAbort(code,
                ProductScreenEvidence.PACKAGE,true,false,true,true))
        }
        assertFalse(FinalReadReturnPolicy.allowedAbort("RETURN_NOT_CONFIRMED",
            ProductScreenEvidence.PACKAGE,true,false,true,false))
        assertFalse(FinalReadReturnPolicy.allowedAbort("RETURN_NOT_CONFIRMED",
            "com.android.systemui",true,false,true,true))
        assertFalse(FinalReadReturnPolicy.allowedAbort("RETURN_NOT_CONFIRMED",
            ProductScreenEvidence.PACKAGE,false,false,true,true))
        assertFalse(FinalReadReturnPolicy.allowedAbort("RETURN_NOT_CONFIRMED",
            ProductScreenEvidence.PACKAGE,true,true,true,true))
        assertFalse(FinalReadReturnPolicy.allowedAbort("RETURN_NOT_CONFIRMED",
            ProductScreenEvidence.PACKAGE,true,false,false,true))
    }

    @Test fun successfulLastProductCanReturnToLocalStatusWithoutBrokerBack() {
        assertTrue(allowed())
    }

    private val lastDetail = listOf(
        MorningReadPolicy.Node(isin),
        MorningReadPolicy.Node("Übersicht"),
        MorningReadPolicy.Node("Kursdaten"),
        MorningReadPolicy.Node("Geld EUR 6,74")
    )
    private fun safeBack(
        code: String = "READ",
        evidence: String = draft,
        expected: String = isin,
        previous: Int? = 12,
        current: Int? = 12,
        pkg: String? = ProductScreenEvidence.PACKAGE,
        awake: Boolean = true,
        locked: Boolean = false,
        session: Boolean = true,
        nodes: List<MorningReadPolicy.Node> = lastDetail
    ): Boolean = FinalReadReturnPolicy.safeLastProductBack(
        code,evidence,expected,previous,current,pkg,awake,locked,session,nodes)

    private fun blocked(
        code: String = "READ",
        evidence: String = draft,
        expected: String = isin,
        previous: Int? = 12,
        current: Int? = 12,
        pkg: String? = ProductScreenEvidence.PACKAGE,
        awake: Boolean = true,
        locked: Boolean = false,
        session: Boolean = true,
        nodes: List<MorningReadPolicy.Node> = lastDetail
    ) = FinalReadReturnPolicy.lastBackBlock(code,evidence,expected,
        previous,current,pkg,awake,locked,session,nodes)

    @Test fun lastBackFailureIsCategorizedWithoutAnyExtraPermission() {
        assertEquals(FinalReadReturnPolicy.LastBackBlock.NONE,blocked())
        assertEquals(FinalReadReturnPolicy.LastBackBlock.READ,blocked(code="NO_QUOTES"))
        assertEquals(FinalReadReturnPolicy.LastBackBlock.SESSION,blocked(session=false))
        assertEquals(FinalReadReturnPolicy.LastBackBlock.DEVICE,blocked(locked=true))
        assertEquals(FinalReadReturnPolicy.LastBackBlock.DEVICE,blocked(awake=false))
        assertEquals(FinalReadReturnPolicy.LastBackBlock.FOREGROUND,blocked(pkg="com.android.systemui"))
        assertEquals(FinalReadReturnPolicy.LastBackBlock.WINDOW,blocked(previous=null))
        assertEquals(FinalReadReturnPolicy.LastBackBlock.WINDOW,blocked(current=13))
        assertEquals(FinalReadReturnPolicy.LastBackBlock.IDENTITY,blocked(evidence=""))
        assertEquals(FinalReadReturnPolicy.LastBackBlock.IDENTITY,blocked(expected="DE000FE2JJ20"))
        assertEquals(FinalReadReturnPolicy.LastBackBlock.SURFACE,blocked(nodes=listOf(MorningReadPolicy.Node("Märkte"))))
        assertEquals(FinalReadReturnPolicy.LastBackBlock.NONE,blocked(nodes=lastDetail+MorningReadPolicy.Node("Order bestätigen")))
        assertEquals(FinalReadReturnPolicy.LastBackBlock.SURFACE,blocked(nodes=lastDetail+MorningReadPolicy.Node("",editable=true)))
        // Every safeBack result must still equal the exact pre-existing boolean
        // permission. The diagnostic is only a reason for refusing that action.
        assertEquals(blocked()==FinalReadReturnPolicy.LastBackBlock.NONE,safeBack())
        assertEquals(blocked(nodes=lastDetail+MorningReadPolicy.Node("Fingerabdruck"))==FinalReadReturnPolicy.LastBackBlock.NONE,
                     safeBack(nodes=lastDetail+MorningReadPolicy.Node("Fingerabdruck")))
    }

    @Test fun verifiedLastProductMaySendOneNativeBack() {
        assertTrue(safeBack())
    }

    @Test fun verifiedGlobalLauncherOnRealDetailNoLongerBlocksFinalBack() {
        val readOnly=lastDetail + MorningReadPolicy.Node("Brief EUR 6,75")
        val global=MorningReadPolicy.Node("Order platzieren",clickable=true)
        val page=readOnly+global
        // Generic abort still treats the visible launcher as sensitive:
        // only an authenticated, completed, anchored READ can leave it.
        assertFalse(MorningReadPolicy.safeStatusReturn(page,isin))
        assertNotNull(MorningReadPolicy.detailLauncherIndex(page,isin,
            anchored=true,symbolProbe=true))
        assertTrue(MorningReadPolicy.safeCompletedLastProductBack(page,isin,12,12,"READ"))
        assertTrue(safeBack(nodes=page))
        assertEquals(FinalReadReturnPolicy.LastBackBlock.NONE,blocked(nodes=page))
        assertFalse(safeBack(code="NO_QUOTES",nodes=page))
        assertFalse(safeBack(session=false,nodes=page))
        assertFalse(safeBack(locked=true,nodes=page))
        assertFalse(safeBack(previous=13,nodes=page))
    }

    @Test fun launcherNeverAuthorizesBackFromOrderFormOrUnidentifiedProduct() {
        val readOnly=lastDetail + MorningReadPolicy.Node("Brief EUR 6,75")
        val launcher=MorningReadPolicy.Node("Order platzieren",clickable=true)
        val page=readOnly+launcher
        for(extra in listOf(
                MorningReadPolicy.Node("Order bestätigen"),
                MorningReadPolicy.Node("Orderart"),
                MorningReadPolicy.Node("Limitpreis"),
                MorningReadPolicy.Node("Stückzahl"),
                MorningReadPolicy.Node("Fingerabdruck"),
                MorningReadPolicy.Node("",editable=true,id="order_quantity"),
                MorningReadPolicy.Node("",password=true),
                MorningReadPolicy.Node("",sensitive=true),
                MorningReadPolicy.Node("DE000FE2JJ20"),
                launcher)) {
            assertFalse(safeBack(nodes=page+extra))
        }
        assertFalse(safeBack(nodes=page.filterNot { it.text==isin }))
        assertFalse(safeBack(nodes=page.filterNot { it.text=="Kursdaten" }))
        assertFalse(safeBack(nodes=readOnly+MorningReadPolicy.Node("Order platzieren (Kaufen)",clickable=true)))
        assertFalse(safeBack(nodes=page+MorningReadPolicy.Node("Kontodetails",parent=page.lastIndex)))
    }

    @Test fun finalBackFailsClosedForOrderLoginDifferentIdentityAndInputs() {
        assertTrue(safeBack(nodes=lastDetail+MorningReadPolicy.Node("Order bestätigen")))
        assertFalse(safeBack(nodes=lastDetail+listOf(MorningReadPolicy.Node("Order bestätigen"),MorningReadPolicy.Node("Abbrechen"))))
        assertTrue(safeBack(nodes=lastDetail+MorningReadPolicy.Node("Limitpreis")))
        assertFalse(safeBack(nodes=lastDetail+MorningReadPolicy.Node("Fingerabdruck")))
        assertFalse(safeBack(nodes=lastDetail+MorningReadPolicy.Node("",editable=true)))
        assertFalse(safeBack(nodes=lastDetail+MorningReadPolicy.Node("",sensitive=true)))
        assertFalse(safeBack(nodes=lastDetail+MorningReadPolicy.Node("DE000FE2JJ20")))
        assertFalse(safeBack(nodes=listOf(MorningReadPolicy.Node("Märkte"))))
        assertFalse(safeBack(nodes=emptyList()))
    }

    @Test fun finalBackRequiresSameAnchoredWindowExplicitSessionAndRealRead() {
        assertFalse(safeBack(code="NO_QUOTES"))
        assertFalse(safeBack(code="COMPLETE"))
        assertFalse(safeBack(evidence=""))
        assertFalse(safeBack(expected="DE000FE2JJ20"))
        assertFalse(safeBack(previous=null))
        assertFalse(safeBack(current=13))
        assertFalse(safeBack(pkg="com.android.systemui"))
        assertFalse(safeBack(session=false))
        assertFalse(safeBack(awake=false))
        assertFalse(safeBack(locked=true))
    }

    @Test fun noReturnForUnverifiedOrAbortedProduct() {
        for (code in listOf("NO_QUOTES", "RETURN_FAILED", "SEEK_LIMIT",
                "PROTECTED_VIEW", "USER_INTERRUPTED", "COMPLETE"))
            assertFalse(allowed(code = code))
        assertFalse(allowed(evidence = ""))
        assertFalse(allowed(evidence = draft.replace(isin, "DE000SX7PE82")))
        assertFalse(allowed(expected = "WRONG"))
        assertFalse(allowed(session = false))
    }

    @Test fun noReturnFromOtherAppChangedWindowOrLockedDevice() {
        assertFalse(allowed(previous = null))
        assertFalse(allowed(current = 13))
        assertFalse(allowed(pkg = "com.android.systemui"))
        assertFalse(allowed(pkg = null))
        assertFalse(allowed(awake = false))
        assertFalse(allowed(locked = true))
    }
}
