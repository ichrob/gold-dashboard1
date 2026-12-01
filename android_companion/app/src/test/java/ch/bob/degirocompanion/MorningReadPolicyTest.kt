package ch.bob.degirocompanion
import org.junit.Assert.*
import org.junit.Test
class MorningReadPolicyTest {
    @Test fun passiveFieldCaptionsDoNotBlockVerifiedMarketNavigation() {
        fun node(t:String)=MorningReadPolicy.Node(t)
        val market=listOf(node("Märkte"),node("Indizes"),node("Favoriten"),
            node("Portfolio"),node("Nach Produkttyp durchsuchen"),
            MorningReadPolicy.Node("Mit Namen, ISIN oder Symbol suchen",clickable=true))
        val fields=listOf(node("Orderart"),node("Limitpreis"),node("Stückzahl"))
        val target="DE000FG4JXV7"
        assertTrue(MorningReadPolicy.safeStatusReturn(market+fields,target))
        val decision=MorningReadPolicy.discoverGold(market+fields)
        assertEquals(MorningReadPolicy.Kind.SEARCH,decision.kind)
        assertEquals(5,decision.index)
        for (unsafe in listOf(
            market+fields+MorningReadPolicy.Node("Order platzieren",clickable=true),
            market+fields+node("Order bestätigen")+node("Abbrechen"),
            market+fields+MorningReadPolicy.Node("Limitpreis",editable=true),
            market+fields+MorningReadPolicy.Node("",password=true),
            market+fields+MorningReadPolicy.Node("",sensitive=true),
            market.filterNot { it.text=="Indizes" }+fields
        )) assertFalse(MorningReadPolicy.safeStatusReturn(unsafe,target))
    }

    @Test fun samsungGoldCategoryScrollRequiresKeyboardDismissalBeforeAttempt() {
        val kinds=MorningReadPolicy.Kind.values().toList()
        for(kind in kinds) {
            val expected=kind in setOf(MorningReadPolicy.Kind.CATEGORY,
                MorningReadPolicy.Kind.CATEGORY_SCROLL,MorningReadPolicy.Kind.COLLECT)
            assertEquals("Gold action $kind",expected,
                MorningReadPolicy.goldNeedsKeyboardDismissal(kind,false))
        }
        assertTrue(MorningReadPolicy.goldNeedsKeyboardDismissal(
            MorningReadPolicy.Kind.RESULT,true))
        assertFalse(MorningReadPolicy.goldNeedsKeyboardDismissal(
            MorningReadPolicy.Kind.READ,true))
        val query=listOf(
            MorningReadPolicy.Node("Gold",id="search-input",editable=true,
                hint="Mit Namen, ISIN oder Symbol suchen"),
            MorningReadPolicy.Node("Alle",clickable=true,selected=true,parent=2),
            MorningReadPolicy.Node("",row="Alle\nAktien\nETFs\nAnleihen\nInvestmentfonds",
                scrollRight=true))
        val scroll=MorningReadPolicy.discoverGold(query)
        assertEquals(MorningReadPolicy.Kind.CATEGORY_SCROLL,scroll.kind)
        assertTrue(MorningReadPolicy.goldNeedsKeyboardDismissal(scroll.kind,false))
        assertEquals(MorningReadPolicy.Kind.BLOCK,
            MorningReadPolicy.discoverGold(query+
                MorningReadPolicy.Node("Order bestätigen")).kind)
    }

    @Test fun nineRowsAtVerifiedFooterGetExactlyOneFourthCapture() {
        fun id(n:Int):String {
            val prefix="DE000ZX"+n.toString().padStart(4,'0')
            return ('0'..'9').map { prefix+it }.single { SeriesEvidence.validIsin(it) }
        }
        val expected=(1..10).map(::id)
        val seen=expected.take(9).toSet()
        // The real Samsung footer exposes only its final visible rows,
        // not all ten names in the entire scrolled search list.
        val visible=listOf(expected[7],expected[8])
        val footer=listOf(MorningReadPolicy.Node("Datenquellen und -anbieter"))
        val collect=MorningReadPolicy.Action(MorningReadPolicy.Kind.COLLECT,isins=visible)
        assertTrue(MorningListEndPolicy.needsFooterRecapture(
            footer,3,seen,visible,collect))
        assertFalse(MorningListEndPolicy.needsFooterRecapture(
            footer,2,seen,visible,collect))
        assertFalse(MorningListEndPolicy.needsFooterRecapture(
            footer,4,seen,visible,collect))
        assertFalse(MorningListEndPolicy.needsFooterRecapture(
            footer,3,seen-expected[8],visible,collect))
        assertFalse(MorningListEndPolicy.needsFooterRecapture(
            footer,3,seen,expected,
            collect.copy(isins=expected)))
        assertFalse(MorningListEndPolicy.needsFooterRecapture(
            footer,3,seen,visible,collect.copy(isins=emptyList())))
        assertFalse(MorningListEndPolicy.needsFooterRecapture(
            footer,3,seen,emptyList(),collect.copy(isins=emptyList())))
        assertFalse(MorningListEndPolicy.needsFooterRecapture(
            footer,3,seen,visible+visible[0],
            collect.copy(isins=visible+visible[0])))
        assertFalse(MorningListEndPolicy.needsFooterRecapture(
            footer,3,seen,visible,
            MorningReadPolicy.Action(MorningReadPolicy.Kind.SEARCH,isins=visible)))
        assertFalse(MorningListEndPolicy.needsFooterRecapture(
            listOf(MorningReadPolicy.Node("Produktliste")),3,seen,visible,collect))
        for(unsafe in listOf(MorningReadPolicy.Node("Order bestätigen"),
                MorningReadPolicy.Node("Fingerabdruck",password=true),
                MorningReadPolicy.Node("",editable=true),
                MorningReadPolicy.Node("",sensitive=true))) {
            assertFalse(MorningListEndPolicy.needsFooterRecapture(
                footer+unsafe,3,seen,visible,collect))
        }
    }

    @Test fun visibleTenIsinsNeedExtraPhotoWhenLastRowsAreIncomplete() {
        fun id(n:Int):String {
            val prefix="DE000ZZ"+n.toString().padStart(4,'0')
            return ('0'..'9').map { prefix+it }.single { SeriesEvidence.validIsin(it) }
        }
        val seen=(1..10).map(::id).toSet()
        val covered=seen.take(8).toSet()
        assertEquals(10,seen.size)
        assertTrue(MorningListEndPolicy.needsEdgeCapture(3,seen,covered))
        assertTrue(MorningListEndPolicy.needsEdgeCapture(2,seen,covered))
        assertFalse(MorningListEndPolicy.needsEdgeCapture(4,seen,covered))
        assertFalse(MorningListEndPolicy.needsEdgeCapture(3,seen,seen))
        assertFalse(MorningListEndPolicy.needsEdgeCapture(3,seen.take(9).toSet(),covered))
        assertFalse(MorningListEndPolicy.needsEdgeCapture(3,seen,covered+"DE000INVALID"))
    }

    @Test fun matchingIsinLabelsDoNotCountAnIncompleteAppRowAsCovered() {
        fun id(n:Int):String {
            val prefix="DE000ZZ"+n.toString().padStart(4,'0')
            return ('0'..'9').map { prefix+it }.single { SeriesEvidence.validIsin(it) }
        }
        val ids=(1..10).map(::id)
        val complete=ids.map { "SG Gold Turbo $it Société Générale OTC EUR" }
        assertEquals(ids.toSet(),
            MorningListEndPolicy.completeAppRowCoverage(complete,complete,ids))

        // This was the live v10963 mismatch: ten repeated identity labels can
        // coexist with only nine server-valid complete rows. The missing footer
        // must keep the tenth row uncovered so a bounded fourth image is allowed.
        val incomplete=complete.toMutableList().also {
            it[9]="SG Gold Turbo ${ids[9]}"
        }
        assertTrue(MorningListEndPolicy.completeAppRowCoverage(
            incomplete,incomplete,ids).isEmpty())
        assertTrue(MorningListEndPolicy.completeAppRowCoverage(
            complete,complete.reversed(),ids).isEmpty())
        assertTrue(MorningListEndPolicy.completeAppRowCoverage(
            complete,complete,ids.dropLast(1)).isEmpty())
    }

    @Test fun returnFromExactVisibleQuotePageSurvivesMissingLauncherButNeverWeakensProtection() {
        val isin="DE000FE6B3G9"
        val page=listOf(
            MorningReadPolicy.Node("Kursdaten"),
            MorningReadPolicy.Node("Symbol | ISIN"),
            MorningReadPolicy.Node(isin),
            MorningReadPolicy.Node("Geld CHF 4,84"))
        assertTrue(MorningReadPolicy.returnAfterRead(page,isin,7,7,"RETURN_FAILED"))
        // Invalid broker quote pairs never become accepted quotes. A recognized
        // read-only product window may still be exited to reach the next ISIN.
        assertTrue(MorningReadPolicy.returnAfterRead(page,isin,7,7,"INVALID_QUOTES"))
        assertFalse(MorningReadPolicy.returnAfterRead(page,isin,7,8,"INVALID_QUOTES"))
        assertFalse(MorningReadPolicy.returnAfterRead(page+MorningReadPolicy.Node("DE000SX7PE82"),isin,7,7,"INVALID_QUOTES"))
        assertTrue(MorningReadPolicy.returnAfterRead(page+MorningReadPolicy.Node("Order bestätigen"),isin,7,7,"INVALID_QUOTES"))
        assertFalse(MorningReadPolicy.returnAfterRead(page+MorningReadPolicy.Node("Fingerabdruck"),isin,7,7,"INVALID_QUOTES"))
        assertFalse(MorningReadPolicy.returnAfterRead(page+MorningReadPolicy.Node("",editable=true,id="order-quantity"),isin,7,7,"INVALID_QUOTES"))
        assertFalse(MorningReadPolicy.returnAfterRead(listOf(MorningReadPolicy.Node(isin)),isin,7,7,"INVALID_QUOTES"))
        assertFalse(MorningReadPolicy.returnAfterRead(page,isin,7,8,"RETURN_FAILED"))
        assertFalse(MorningReadPolicy.returnAfterRead(page,isin,7,7,"IDENTITY_CHANGED"))
        assertFalse(MorningReadPolicy.returnAfterRead(page,isin,7,7,"USER_STOP"))
        assertFalse(MorningReadPolicy.returnAfterRead(page+MorningReadPolicy.Node("DE000SX7PE82"),isin,7,7,"RETURN_FAILED"))
        assertTrue(MorningReadPolicy.returnAfterRead(page+MorningReadPolicy.Node("Order bestätigen"),isin,7,7,"RETURN_FAILED"))
        assertTrue(MorningReadPolicy.returnAfterRead(page+MorningReadPolicy.Node("Limitpreis"),isin,7,7,"RETURN_FAILED"))
        assertFalse(MorningReadPolicy.returnAfterRead(page+MorningReadPolicy.Node("Fingerabdruck"),isin,7,7,"RETURN_FAILED"))
        assertFalse(MorningReadPolicy.returnAfterRead(page+MorningReadPolicy.Node("",editable=true,id="order-quantity"),isin,7,7,"RETURN_FAILED"))
        assertFalse(MorningReadPolicy.returnAfterRead(page+MorningReadPolicy.Node("",sensitive=true),isin,7,7,"RETURN_FAILED"))
        assertFalse(MorningReadPolicy.returnAfterRead(listOf(MorningReadPolicy.Node(isin)),isin,7,7,"RETURN_FAILED"))
    }


    @Test fun abortedRunSurfaceRequiresReadOnlyMarketsOrMatchingProduct() {
        fun node(t:String)=MorningReadPolicy.Node(t)
        val isin="DE000FG4JXV7"
        val markets=listOf(node("Märkte"),node("Top Ergebnisse"))
        val product=listOf(node("Übersicht"),node(isin))
        assertTrue(MorningReadPolicy.safeStatusReturn(markets,isin))
        assertTrue(MorningReadPolicy.safeStatusReturn(product,isin))
        assertFalse(MorningReadPolicy.safeStatusReturn(listOf(node("Übersicht")),isin))
        assertFalse(MorningReadPolicy.safeStatusReturn(product+node("DE000SX7PE82"),isin))
        assertFalse(MorningReadPolicy.safeStatusReturn(markets+node("Order bestätigen"),isin))
        assertFalse(MorningReadPolicy.safeStatusReturn(product+node("Fingerabdruck"),isin))
        assertFalse(MorningReadPolicy.safeStatusReturn(markets+
            MorningReadPolicy.Node("",editable=true,id="order-quantity"),isin))
        assertFalse(MorningReadPolicy.safeStatusReturn(product+
            MorningReadPolicy.Node("",sensitive=true),isin))
    }

    @Test fun exactProductPromptWithoutAndroidHintFlagStillIdentifiesSearch() {
        val prompt="Mit Namen, ISIN oder Symbol suchen"
        val hint=MorningReadPolicy.inputHint("",prompt,false)
        val input=MorningReadPolicy.Node(prompt,editable=true,hint=hint)
        val launcher=MorningReadPolicy.Node("",description="Order platzieren",clickable=true)
        assertEquals(MorningReadPolicy.Kind.QUERY,MorningReadPolicy.discoverGold(listOf(input,launcher)).kind)
        for(text in listOf("Suche","Gold","DE000FD0S0G4","Order suchen",prompt+" Order bestätigen"))
            assertEquals("",MorningReadPolicy.inputHint("",text,false))
        assertEquals("Limitpreis",MorningReadPolicy.inputHint("Limitpreis",prompt,false))
        assertEquals(MorningReadPolicy.Kind.BLOCK,MorningReadPolicy.discoverGold(listOf(input,launcher,node("Stückzahl"))).kind)
    }
    @Test fun launcherExceptionUsesSemanticInputIdentityNotOneLongPlaceholder() {
        val launcher=MorningReadPolicy.Node("",description="Order platzieren",clickable=true)
        for(input in listOf(
                MorningReadPolicy.Node("",editable=true,id="nl.degiro.trader:id/search_src_text"),
                MorningReadPolicy.Node("",editable=true,hint="Suche"),
                MorningReadPolicy.Node("",editable=true,description="Search products"))) {
            assertEquals(MorningReadPolicy.Kind.QUERY,MorningReadPolicy.discoverGold(listOf(launcher,input)).kind)
            for(extra in listOf(node("Order bestätigen"),node("Limitpreis"),node("Stückzahl"),node("Fingerabdruck"),
                    node("").copy(editable=true),node("").copy(sensitive=true)))
                assertEquals(MorningReadPolicy.Kind.BLOCK,MorningReadPolicy.discoverGold(listOf(launcher,input,extra)).kind)
        }
        for(input in listOf(MorningReadPolicy.Node("Suche",editable=true),
                MorningReadPolicy.Node("",editable=true,id="nl.degiro.trader:id/amount")))
            assertEquals(MorningReadPolicy.Kind.BLOCK,MorningReadPolicy.discoverGold(listOf(launcher,input)).kind)
    }
    @Test fun eachLocalResearchIsinReplacesGoldOrPreviousIsinThroughSafeSearch() {
        val first="DE000FD0S0G4"
        val next="DE000FE6B3G9"
        val input=MorningReadPolicy.Node("Gold",
            id="nl.degiro.trader:id/search_src_text",editable=true,
            focused=false,hint="Mit Namen, ISIN oder Symbol suchen")
        val selected=MorningReadPolicy.Node("Hebelprodukte",selected=true)
        assertEquals(MorningReadPolicy.Kind.FOCUS,
            MorningReadPolicy.detailDecision(listOf(input,selected),
                first,false,keyboardReady=false,resultOpened=false).kind)
        assertEquals(MorningReadPolicy.Kind.QUERY,
            MorningReadPolicy.detailDecision(listOf(input.copy(focused=true),selected),
                first,false,keyboardReady=true,resultOpened=false).kind)
        val result=MorningReadPolicy.Node(
            "SG Gold Turbo Mini Call $first",clickable=true,
            row="SG Gold Turbo Mini Call $first")
        assertEquals(MorningReadPolicy.Kind.RESULT,
            MorningReadPolicy.detailDecision(listOf(input.copy(text=first,
                focused=true),selected,result),first,false,
                keyboardReady=true,resultOpened=false).kind)
        // BACK must return to a verified search before replacing the
        // previous product with the next ISIN. Reused old input is safe.
        assertEquals(MorningReadPolicy.Kind.FOCUS,
            MorningReadPolicy.detailDecision(listOf(input.copy(text=first),selected),
                next,false,keyboardReady=false,resultOpened=false).kind)
        assertEquals(MorningReadPolicy.Kind.QUERY,
            MorningReadPolicy.detailDecision(listOf(input.copy(text=first,
                focused=true),selected),next,false,
                keyboardReady=true,resultOpened=false).kind)
        // The research-only route must keep the keyboard gate for EVERY
        // following ISIN, rather than reusing a hidden Samsung IME.
        assertEquals(MorningReadPolicy.Kind.FOCUS,
            MorningReadPolicy.localResearchDecision(
                listOf(input.copy(text=first,focused=true),selected),
                next,keyboardReady=false,resultOpened=false).kind)
        assertEquals(MorningReadPolicy.Kind.QUERY,
            MorningReadPolicy.localResearchDecision(
                listOf(input.copy(text=first,focused=true),selected),
                next,keyboardReady=true,resultOpened=false).kind)
        assertEquals(MorningReadPolicy.Kind.BLOCK,
            MorningReadPolicy.detailDecision(listOf(input,selected,
                MorningReadPolicy.Node("Order bestätigen")),first,false).kind)
        assertEquals(MorningReadPolicy.Kind.BLOCK,
            MorningReadPolicy.detailDecision(listOf(input,selected,
                MorningReadPolicy.Node("Stückzahl",editable=true)),first,false).kind)
    }

    @Test fun submitOnlyRecognizedSearchWithMatchingQueryAndNoResult() {
        val input=MorningReadPolicy.Node("Gold",editable=true,hint="Mit Namen, ISIN oder Symbol suchen",imeEnter=true)
        assertEquals(MorningReadPolicy.Kind.SUBMIT,MorningReadPolicy.discoverGold(listOf(input)).kind)
        assertEquals(MorningReadPolicy.Kind.QUERY,MorningReadPolicy.discoverGold(listOf(input.copy(text=""))).kind)
        assertEquals(MorningReadPolicy.Kind.WAIT,MorningReadPolicy.discoverGold(listOf(input.copy(imeEnter=false))).kind)
        assertEquals(MorningReadPolicy.Kind.BLOCK,MorningReadPolicy.discoverGold(listOf(input.copy(hint=""))).kind)
        assertEquals(MorningReadPolicy.Kind.BLOCK,MorningReadPolicy.discoverGold(listOf(input, node("Limitpreis"))).kind)
        val result=node("Gold Turbo DE000FD0S0G4",true)
        assertEquals(MorningReadPolicy.Kind.COLLECT,MorningReadPolicy.discoverGold(listOf(input,result)).kind)
        assertEquals(MorningReadPolicy.Kind.RESULT,MorningReadPolicy.decide(listOf(input.copy(text=isin),result),isin).kind)
    }
    @Test fun submitIsAttemptedOnceUntilQueryOrWindowChanges() {
        val progress=SearchClickProgress()
        val input=MorningReadPolicy.Node("Gold",editable=true,hint="Suche",imeEnter=true)
        val nodes=listOf(input)
        val proposed=MorningReadPolicy.discoverGold(nodes)
        assertEquals(MorningReadPolicy.Kind.SUBMIT,progress.select(nodes,proposed,1,100).kind)
        progress.record(0,100)
        assertEquals(MorningReadPolicy.Kind.WAIT,progress.select(nodes,proposed,1,2000).kind)
        assertEquals(MorningReadPolicy.Kind.SUBMIT,progress.select(nodes,proposed,2,3000).kind)
        progress.clear()
        assertEquals(MorningReadPolicy.Kind.SUBMIT,progress.select(nodes,proposed,1,4000).kind)
    }
    private val isin="DE000FD0S0G4"
    private fun node(text:String,click:Boolean=false)=MorningReadPolicy.Node(text,clickable=click)
    @Test fun splitSearchTextAndActionOnlyContainersCanOpenSearch() {
        val label="Mit Namen,\nISIN oder\u00a0Symbol suchen"
        val wrapper=node("").copy(row=label,clickAction=true)
        assertEquals(MorningReadPolicy.Kind.SEARCH,MorningReadPolicy.decide(listOf(wrapper),isin).kind)
        assertEquals(MorningReadPolicy.Kind.SEARCH,MorningReadPolicy.decide(listOf(node(label).copy(clickAction=true)),isin).kind)
        assertEquals("SEARCH_NOT_ACTIONABLE",MorningReadPolicy.decide(listOf(node(label)),isin).code)
        assertEquals("SEARCH_NOT_ACTIONABLE",MorningReadPolicy.decide(listOf(wrapper.copy(enabled=false)),isin).code)
        assertEquals("SEARCH_TREE_EMPTY",MorningReadPolicy.decide(listOf(node("")),isin).code)
        assertEquals("SEARCH_MISSING",MorningReadPolicy.decide(listOf(node("Märkte")),isin).code)
        for(extra in listOf("\nPortfolio","\nKaufen","\nIndizes"))
            assertEquals(MorningReadPolicy.Kind.WAIT,MorningReadPolicy.decide(listOf(wrapper.copy(row=label+extra)),isin).kind)
        assertEquals(MorningReadPolicy.Kind.BLOCK,MorningReadPolicy.decide(listOf(wrapper,node("Limitpreis")),isin).kind)
    }
    @Test fun nestedSearchWrappersAreOneTargetButSiblingSearchesRemainAmbiguous() {
        val label="Mit Namen, ISIN oder Symbol suchen"
        val outer=node("").copy(row=label,clickAction=true)
        val inner=node(label,true).copy(parent=0)
        assertEquals(1,MorningReadPolicy.decide(listOf(outer,inner),isin).index)
        assertEquals("SEARCH_AMBIGUOUS",MorningReadPolicy.decide(listOf(outer,inner.copy(parent=-1)),isin).code)
        assertEquals(0,MorningReadPolicy.decide(listOf(outer,inner.copy(enabled=false)),isin).index)
        val input=node("").copy(editable=true,hint=label,parent=0)
        assertEquals(MorningReadPolicy.Kind.QUERY,MorningReadPolicy.decide(listOf(outer.copy(containsInput=true),input),isin).kind)
        // A wholly blank wrapper does not make an unrelated clickable parent a search.
        assertEquals(MorningReadPolicy.Kind.WAIT,MorningReadPolicy.decide(listOf(node("",true),node(label).copy(parent=0)),isin).kind)
        val market=listOf(node("Märkte"),node("Suche",true),node(label,true))
        assertEquals(2,MorningReadPolicy.decide(market,isin).index)
        assertEquals(2,MorningReadPolicy.discoverGold(market).index)
        assertEquals("SEARCH_AMBIGUOUS",MorningReadPolicy.decide(market+node(label,true),isin).code)
    }
    @Test fun onlySearchFieldCanReceiveIsin() {
        val input=MorningReadPolicy.Node("",id="nl.degiro.trader:id/search_src_text",editable=true)
        assertEquals(MorningReadPolicy.Kind.QUERY,MorningReadPolicy.decide(listOf(input),isin).kind)
        assertEquals(MorningReadPolicy.Kind.BLOCK,MorningReadPolicy.decide(listOf(input.copy(id="amount")),isin).kind)
        assertEquals(MorningReadPolicy.Kind.SEARCH,MorningReadPolicy.decide(listOf(node("Suche",true)),isin).kind)
        assertEquals(MorningReadPolicy.Kind.WAIT,MorningReadPolicy.decide(listOf(node("Suche",true),node("Search",true)),isin).kind)
    }
    @Test fun resultNeedsExactSingleIsinWithoutSearchInputAncestorOrOrderAction() {
        val input=MorningReadPolicy.Node(isin,id="search",editable=true)
        val exact=node("SG Gold $isin",true)
        assertEquals(1,MorningReadPolicy.decide(listOf(input,exact),isin).index)
        for(bad in listOf(node("DE000FG77MY4",true),node("$isin DE000FG77MY4",true),node("Kauf $isin",true),exact.copy(containsInput=true)))
            assertEquals(MorningReadPolicy.Kind.WAIT,MorningReadPolicy.decide(listOf(input,bad),isin).kind)
    }
    @Test fun searchLabelOnChildCanIdentifyOnlyItsOwnClickableIcon() {
        val icon=MorningReadPolicy.Node("",clickable=true,row="Suchen")
        assertEquals(MorningReadPolicy.Kind.SEARCH,MorningReadPolicy.decide(listOf(icon,node("Suchen")),isin).kind)
        assertEquals(MorningReadPolicy.Kind.WAIT,MorningReadPolicy.decide(listOf(icon.copy(row="Suchen\nKauf")),isin).kind)
        assertEquals(MorningReadPolicy.Kind.WAIT,MorningReadPolicy.decide(listOf(icon.copy(containsInput=true)),isin).kind)
        assertEquals(MorningReadPolicy.Kind.SEARCH,MorningReadPolicy.decide(listOf(node("Search instruments",true)),isin).kind)
    }
    @Test fun semanticDescriptionsAndHintsSurviveEmptyOrEnteredText() {
        val icon=node("",true).copy(description="Suchen")
        assertEquals(MorningReadPolicy.Kind.SEARCH,MorningReadPolicy.decide(listOf(icon),isin).kind)
        val input=node("").copy(editable=true,hint="Search instruments")
        assertTrue(MorningReadPolicy.isSearchInput("","","Search instruments"))
        assertFalse(MorningReadPolicy.isSearchInput("amount","","Search orders"))
        assertEquals(MorningReadPolicy.Kind.QUERY,MorningReadPolicy.decide(listOf(input),isin).kind)
        assertEquals(MorningReadPolicy.Kind.RESULT,MorningReadPolicy.decide(listOf(input.copy(text=isin),node(isin,true)),isin).kind)
        for(bad in listOf(icon.copy(description="Order bestätigen"),icon.copy(hint="Fingerabdruck"),input.copy(hint="Search orders")))
            assertEquals(MorningReadPolicy.Kind.BLOCK,MorningReadPolicy.decide(listOf(bad),isin).kind)
    }
    @Test fun protectedLoginAndOrderViewsAlwaysStop() {
        for(n in listOf(node("Fingerabdruck"),node("Orderart"),node("Fingerabdruck"),node("Gold").copy(sensitive=true)))
            assertEquals(MorningReadPolicy.Kind.BLOCK,MorningReadPolicy.decide(listOf(node(isin),node("Übersicht"),n),isin).kind)
    }
    @Test fun markedSearchPlaceholderCanIdentifyInputWithoutViewId() {
        for(label in listOf("Suche", "Search instruments", "Name, ISIN oder Symbol", "Mit Namen, ISIN oder Symbol suchen")) {
            val hint=MorningReadPolicy.inputHint("",label,true)
            val input=node("").copy(editable=true,hint=hint)
            assertEquals(MorningReadPolicy.Kind.QUERY,MorningReadPolicy.decide(listOf(input),isin).kind)
            assertEquals(if(label=="Mit Namen, ISIN oder Symbol suchen") label else "",MorningReadPolicy.inputHint("",label,false))
        }
        for(label in listOf("Fingerabdruck", "Limitpreis", "Search orders", "ISIN", isin)) {
            assertEquals("",MorningReadPolicy.inputHint("",label,true))
            assertEquals(MorningReadPolicy.Kind.BLOCK,MorningReadPolicy.decide(listOf(node("").copy(editable=true)),isin).kind)
        }
    }
    @Test fun marketSearchLabelSupportsButtonHintAndDescriptionWithoutBypassingProtection() {
        val label="Mit Namen, ISIN oder Symbol suchen"
        for(button in listOf(node(label,true),node("",true).copy(description=label),node("",true).copy(row=label))) {
            assertEquals(MorningReadPolicy.Kind.SEARCH,MorningReadPolicy.decide(listOf(node("Märkte"),button),isin).kind)
            assertEquals("PROTECTED_ORDER_TYPE",MorningReadPolicy.decide(listOf(button,node("Orderart")),isin).code)
        }
        val input=node("").copy(editable=true,hint=label)
        assertTrue(MorningReadPolicy.isSearchInput("","",label))
        assertEquals(MorningReadPolicy.Kind.QUERY,MorningReadPolicy.decide(listOf(input),isin).kind)
        assertEquals(MorningReadPolicy.Kind.RESULT,MorningReadPolicy.decide(listOf(input.copy(text=isin),node(isin,true)),isin).kind)
        assertEquals(MorningReadPolicy.Kind.WAIT,MorningReadPolicy.decide(listOf(node("Andere "+label,true)),isin).kind)
        assertEquals("PROTECTED_ORDER_PRICE",MorningReadPolicy.decide(listOf(input,node("Limitpreis")),isin).code)
        assertEquals("PROTECTED_LOGIN",MorningReadPolicy.decide(listOf(input,node("Fingerabdruck")),isin).code)
    }
    @Test fun protectionCausesAreDistinctWithoutExportingScreenText() {
        val cases=listOf(
            node("").copy(password=true,sensitive=true,editable=true) to "PROTECTED_PASSWORD",
            node("").copy(sensitive=true,editable=true) to "PROTECTED_SENSITIVE_INPUT",
            node("").copy(sensitive=true) to "PROTECTED_SENSITIVE_CONTENT",
            node("Fingerabdruck") to "PROTECTED_LOGIN",
            node("Orderart") to "PROTECTED_ORDER_TYPE",
            node("").copy(editable=true) to "UNRECOGNIZED_INPUT")
        for((blocked,code) in cases) {
            val action=MorningReadPolicy.decide(listOf(node("Suchen",true),blocked),isin)
            assertEquals(MorningReadPolicy.Kind.BLOCK,action.kind)
            assertEquals(code,action.code)
        }
        assertEquals("PROTECTED_PASSWORD",MorningReadPolicy.decide(listOf(node("Suchen").copy(editable=true,password=true)),isin).code)
    }
    @Test fun everyExistingOrderMarkerStillBlocksAndExportsOnlyFixedCause() {
        val cases=listOf("Order platzieren" to "CONFIRM", "Order bestätigen" to "CONFIRM",
            "Place order" to "CONFIRM", "Confirm order" to "CONFIRM",
            "Orderart" to "TYPE", "Ordertyp" to "TYPE", "Limitpreis" to "PRICE",
            "Stückzahl" to "QUANTITY", "Anzahl kaufen" to "QUANTITY")
        for ((label,cause) in cases) for (n in listOf(node(label),node("").copy(description=label),node("").copy(hint=label))) {
            val action=MorningReadPolicy.decide(listOf(node("Suchen",true),n),isin)
            assertEquals(MorningReadPolicy.Kind.BLOCK,action.kind)
            assertEquals("PROTECTED_ORDER_"+cause,action.code)
            assertEquals(-1,action.index)
        }
    }
    @Test fun isolatedMarketLauncherAllowsOnlyExplicitProductSearch() {
        val search=node("Mit Namen, ISIN oder Symbol suchen",true)
        val launcher=node("",true).copy(description="Order platzieren")
        val home=listOf(node("Märkte"),node("Indizes"),search,launcher)
        val action=MorningReadPolicy.decide(home,isin)
        assertEquals(MorningReadPolicy.Kind.SEARCH,action.kind)
        assertEquals(2,action.index)
        // A generic toolbar search icon does not compete with the exact product label.
        assertEquals(2,MorningReadPolicy.decide(home+node("Suche",true),isin).index)
        for (bad in listOf(
            home+node("Order bestätigen",true), home+node("Confirm order",true),
            home+node("Orderart"),home+node("Limitpreis"),home+node("Stückzahl"),
            home+node("").copy(editable=true),home+node("").copy(password=true),
            home+node("").copy(sensitive=true),home+node("Fingerabdruck"),
            home+search,home+launcher,
            home.filterNot { it.text=="Indizes" },home.filterNot { it.text=="Märkte" },
            home.take(3)+launcher.copy(clickable=false),
            home.take(3)+launcher.copy(row="Order platzieren\nKauf"),
            home.take(3)+launcher.copy(description="Order bestätigen"),
            home.take(2)+search.copy(row="Mit Namen, ISIN oder Symbol suchen\nOrder platzieren")+launcher,
            home.take(2)+search.copy(clickable=false)+launcher,
            home.take(2)+search.copy(editable=true)+launcher,
            home.take(2)+node("Suche",true)+launcher,
            home+node(isin).copy(editable=true,hint="Betrag"))) {
            assertEquals(MorningReadPolicy.Kind.BLOCK,MorningReadPolicy.decide(bad,isin).kind)
        }
        // An order launcher on product/results views remains blocked.
        assertEquals(MorningReadPolicy.Kind.BLOCK,MorningReadPolicy.decide(listOf(node(isin),node("Übersicht"),launcher),isin).kind)
    }
    private fun recentProductsMarketHome():List<MorningReadPolicy.Node> {
        val launcher=MorningReadPolicy.Node("Order platzieren",
            clickable=true,row="Order platzieren")
        val title="SG Gold Turbo Unlimited Mini Call BAR 3942 BP 3902.92 Bv 10"
        return listOf(
            MorningReadPolicy.Node("Märkte"),
            MorningReadPolicy.Node("Nach Produkttyp durchsuchen"),
            MorningReadPolicy.Node("ZULETZT"),
            MorningReadPolicy.Node("Alle löschen",clickable=true),
            MorningReadPolicy.Node("Mit Namen, ISIN oder Symbol suchen",
                clickable=true,row="Mit Namen, ISIN oder Symbol suchen"),
            MorningReadPolicy.Node(title+"\\nDE000FD0S0G4",row=title+"\\nDE000FD0S0G4"),
            MorningReadPolicy.Node("K",clickable=true),
            MorningReadPolicy.Node("V",clickable=true),
            launcher)
    }
    @Test fun normalRecentProductsPageWithGlobalLauncherRestoresOnlySearch() {
        val landing=recentProductsMarketHome()
        val action=MorningReadPolicy.detailDecision(landing,"DE000FE6B3G9",true,
            resultOpened=false)
        assertEquals(MorningReadPolicy.Kind.SEARCH,action.kind)
        assertEquals(4,action.index)
        assertEquals(MorningReadPolicy.Kind.SEARCH,
            MorningReadPolicy.decide(landing,"DE000FE6B3G9").kind)
        // Different target after an earlier partial product must use the same
        // safe, explicitly labelled search. No product/K/V/order click.
        assertEquals(4,MorningReadPolicy.detailDecision(landing,
            "DE000FG77MY4",true).index)
    }
    @Test fun recentSearchLabelCanActivateItsSinglePurposeParent() {
        val base=recentProductsMarketHome()
        val wrapper=MorningReadPolicy.Node("",clickable=true,row=base[4].text)
        val page=base.mapIndexed { i,n -> if(i==4)n.copy(clickable=false,parent=base.size) else n }+wrapper
        val target="DE000FE6B3G9"
        assertEquals(base.size,MorningReadPolicy.detailDecision(page,target,true).index)
        assertEquals(MorningReadPolicy.Kind.BLOCK,MorningReadPolicy.detailDecision(
            page+MorningReadPolicy.Node("K",clickable=true,parent=base.size),target,true).kind)
    }
    @Test fun recentMarketsSearchSurvivesVirtualizedListLabels() {
        val original=recentProductsMarketHome()
        val target="DE000FE6B3G9"
        val missingRecentHeader=original.mapIndexed { i,n ->
            if(i==2)n.copy(text="",row="") else n
        }
        val missingClearControl=original.mapIndexed { i,n ->
            if(i==3)n.copy(text="",row="") else n
        }
        for(page in listOf(missingRecentHeader,missingClearControl)) {
            val decision=MorningReadPolicy.detailDecision(page,target,true)
            assertEquals(MorningReadPolicy.Kind.SEARCH,decision.kind)
            assertEquals(4,decision.index)
        }
        // Both independent Markets/Recent identification anchors absent
        // cannot ever license the search action.
        val ambiguous=original.mapIndexed { i,n ->
            if(i in setOf(1,2,3))n.copy(text="",row="") else n
        }
        assertEquals(MorningReadPolicy.Kind.BLOCK,
            MorningReadPolicy.detailDecision(ambiguous,target,true).kind)
    }
    @Test fun recentMarketExceptionFailsClosedForOrderFormsAndAmbiguity() {
        val view=recentProductsMarketHome()
        val target="DE000FE6B3G9"
        val unsafe=listOf(
            view+MorningReadPolicy.Node("Order bestätigen"),
            view+MorningReadPolicy.Node("Limitpreis"),
            view+MorningReadPolicy.Node("Stückzahl"),
            view+MorningReadPolicy.Node("Ordertyp"),
            view+MorningReadPolicy.Node("",password=true),
            view+MorningReadPolicy.Node("",sensitive=true),
            view+MorningReadPolicy.Node("",editable=true,hint="Betrag"),
            view+view[8],
            view.mapIndexed { i,n -> if(i==8)n.copy(clickable=false) else n },
            view.mapIndexed { i,n -> if(i==8)n.copy(row="Order platzieren\\nKauf") else n },
            view.mapIndexed { i,n -> if(i==8)n.copy(description="Order bestätigen") else n },
            view.mapIndexed { i,n -> if(i==4)n.copy(row=n.row+"\\nK") else n },
            view.mapIndexed { i,n -> if(i==4)n.copy(clickable=false) else n },
            view.mapIndexed { i,n -> if(i==4)n.copy(text="Suche",row="Suche") else n },
            view.mapIndexed { i,n -> if(i==0)n.copy(text="Portfolio") else n },
            view.mapIndexed { i,n -> if(i==8)n.copy(parent=5) else n },
            view+MorningReadPolicy.Node("Orderdetails"),
            view+MorningReadPolicy.Node("Kursdaten"))
        for ((i,bad) in unsafe.withIndex()) {
            val action=MorningReadPolicy.detailDecision(bad,target,true)
            // Unsafe views may WAIT or BACK safely, but may never start a
            // search, product read or trading-related click. Genuine forms
            // must fail closed rather than be interpreted as recent Markets.
            assertTrue("unsafe recent page case $i: ${action.kind}",
                action.kind in setOf(MorningReadPolicy.Kind.BLOCK,
                    MorningReadPolicy.Kind.WAIT,MorningReadPolicy.Kind.BACK))
        }
    }

    @Test fun explicitProductInputWorksBesideIsolatedGlobalLauncher() {
        val input=node("").copy(editable=true,hint="Mit Namen, ISIN oder Symbol suchen")
        val launcher=node("",true).copy(description="Order platzieren")
        val page=listOf(launcher,input,node("Nach Produkttyp durchsuchen"))
        val query=MorningReadPolicy.discoverGold(page)
        assertEquals(MorningReadPolicy.Kind.QUERY,query.kind)
        assertEquals(1,query.index)
        val row=node("Gold Turbo $isin",true)
        val results=listOf(launcher,input.copy(text="Gold"),row)
        assertEquals(listOf(isin),MorningReadPolicy.discoverGold(results).isins)
        assertEquals(2,MorningReadPolicy.decide(listOf(launcher,input.copy(text=isin),row),isin).index)
        assertEquals("GOLD_IDENTITIES_MISSING",MorningReadPolicy.discoverGold(results.take(2)).code)
        for(extra in listOf(node("Order bestätigen",true),node("Orderart"),node("Limitpreis"),
                node("Stückzahl"),node("Fingerabdruck"),node("").copy(password=true),
                node("").copy(sensitive=true),node("").copy(editable=true)))
            assertEquals(MorningReadPolicy.Kind.BLOCK,MorningReadPolicy.discoverGold(page+extra).kind)
        for(bad in listOf(
                listOf(launcher,input.copy(hint="Betrag")),
                listOf(launcher.copy(description="Order bestätigen"),input),
                listOf(launcher.copy(row="Order platzieren\nKaufen"),input),
                listOf(launcher.copy(clickable=false),input),
                listOf(launcher,input.copy(parent=0)),
                listOf(launcher.copy(parent=1),input),
                listOf(launcher,input.copy(enabled=false)),page+launcher))
            assertEquals(MorningReadPolicy.Kind.BLOCK,MorningReadPolicy.discoverGold(bad).kind)
    }
    @Test fun detailNeedsIdentityAndNeverClicksBuy() {
        assertEquals(MorningReadPolicy.Kind.READ,MorningReadPolicy.decide(listOf(node(isin),node("Übersicht"),node("KAUF",true)),isin).kind)
        assertEquals(MorningReadPolicy.Kind.BACK,MorningReadPolicy.decide(listOf(node("DE000FG77MY4"),node("Übersicht")),isin).kind)
        assertEquals(MorningReadPolicy.Kind.WAIT,MorningReadPolicy.decide(listOf(node("KAUF",true)),isin).kind)
    }
    @Test fun repeatedLauncherRowLabelsAreNotAnOrderForm() {
        val input=node("").copy(editable=true,hint="Mit Namen, ISIN oder Symbol suchen")
        val launcher=node("Order platzieren",true).copy(description="Order platzieren",
            row="Order platzieren\nOrder platzieren")
        assertEquals(MorningReadPolicy.Kind.QUERY,MorningReadPolicy.discoverGold(listOf(launcher,input)).kind)
        assertEquals(MorningReadPolicy.LauncherIssue.NONE,MorningReadPolicy.launcherSearchIssue(listOf(launcher,input)))
        val mixed=launcher.copy(row="Order platzieren\nOrder bestätigen")
        assertEquals(MorningReadPolicy.Kind.BLOCK,MorningReadPolicy.discoverGold(listOf(mixed,input)).kind)
        assertEquals(MorningReadPolicy.LauncherIssue.LAUNCHER_ROW,MorningReadPolicy.launcherSearchIssue(listOf(mixed,input)))
        assertEquals(MorningReadPolicy.LauncherIssue.INPUT_COUNT,MorningReadPolicy.launcherSearchIssue(listOf(launcher)))
        assertEquals(MorningReadPolicy.LauncherIssue.INPUT_LABEL,MorningReadPolicy.launcherSearchIssue(listOf(launcher,input.copy(hint="Betrag"))))
        assertEquals(MorningReadPolicy.LauncherIssue.MARKER_COUNT,MorningReadPolicy.launcherSearchIssue(listOf(launcher,launcher,input)))
    }
    @Test fun knownSymbolHandsDetailToReaderButNeverOverridesVisibleIdentityOrProtection() {
        val header=node("12345678 • Societe Generale OTC | R")
        val page=listOf(header,node("Übersicht"),node("KAUF",true))
        val lookup: (String)->String? = { if(it=="12345678") isin else null }
        assertEquals(MorningReadPolicy.Kind.READ,MorningReadPolicy.decide(page,isin,lookup).kind)
        assertEquals(MorningReadPolicy.Kind.BACK,MorningReadPolicy.decide(page,isin).kind)
        for (stored in listOf(null,ProductSymbolMemory.CONFLICT,"DE000FG77MY4","DE000FD0S0G5"))
            assertEquals(MorningReadPolicy.Kind.BACK,MorningReadPolicy.decide(page,isin) { stored }.kind)
        for (extra in listOf(node("DE000FG77MY4"),node("87654321 • Societe Generale OTC | R")))
            assertEquals(MorningReadPolicy.Kind.BACK,MorningReadPolicy.decide(page+extra,isin,lookup).kind)
        for (extra in listOf(node("Fingerabdruck"),node("Order bestätigen"),node("Limitpreis"),node("").copy(sensitive=true)))
            assertEquals(MorningReadPolicy.Kind.BLOCK,MorningReadPolicy.decide(page+extra,isin,lookup).kind)
        assertEquals(MorningReadPolicy.Kind.WAIT,MorningReadPolicy.decide(listOf(header),isin,lookup).kind)
        assertEquals(MorningReadPolicy.Kind.BACK,MorningReadPolicy.decide(listOf(header.copy(text="",row=header.text),node("Übersicht")),isin,lookup).kind)
        // Search results must still show the exact ISIN before a click is allowed.
        val input=node(isin).copy(editable=true,hint="Suche")
        assertEquals("RESULT_MISSING",MorningReadPolicy.decide(page+input,isin,lookup).code)
    }
    @Test fun listNavigationAndReaderRequireVisibleIsinBeforePublishing() {
        val texts=listOf("12345678 • Societe Generale OTC | R","Übersicht")
        val lookup: (String)->String? = { isin }
        assertEquals(MorningReadPolicy.Kind.READ,MorningReadPolicy.decide(texts.map { node(it) },isin,lookup).kind)
        fun lines(values:List<String>)=values.mapIndexed { index,text -> QuoteLayout.Line(text,0,index*50,250,index*50+30) }
        val header=lines(texts)
        val reader=ProductPageReader()
        val hint=ProductSymbolMemory.resolve(header,lookup)
        assertEquals(ProductPageReader.Move.FORWARD,reader.inspect(1,header,"",false,true,true,identityHint=hint).move)
        val quotes=lines(listOf("Geld EUR 10,20","Brief EUR 10,30"))
        assertEquals(ProductPageReader.Move.BACKWARD,reader.inspect(1,quotes,"",false,true,true).move)
        repeat(3) {
            val wait=reader.inspect(1,header,"",false,false,false,identityHint=hint)
            assertEquals(ProductPageReader.Move.NONE,wait.move)
            assertEquals("",wait.result.draft)
        }
        val refused=reader.inspect(1,header,"",false,false,false,identityHint=hint)
        assertEquals(ProductPageReader.Move.ABORT,refused.move)
        assertEquals("",refused.result.draft)
        reader.inspect(1,header,"",false,true,true,identityHint=hint)
        val verified=reader.inspect(1,lines(listOf("Geld EUR 10,20","Brief EUR 10,30",isin)),"",false,true,true)
        assertEquals(ProductPageReader.Move.FINISHED,verified.move)
        assertTrue(verified.result.draft.contains("ISIN: $isin"))
    }

    private fun samsungSearchResult():List<MorningReadPolicy.Node> {
        val target="DE000SQ02JQ6"
        val title="SG Gold Turbo Unlimited Mini Call BAR 2144 BP 2122.67 Bv 10"
        val card="$title | $target\nSociete Generale OTC EUR\nK\nV"
        return listOf(
            MorningReadPolicy.Node(target,editable=true,hint="Mit Namen, ISIN oder Symbol suchen"),
            MorningReadPolicy.Node(""),
            MorningReadPolicy.Node("Hebelprodukte",parent=1),
            MorningReadPolicy.Node("",row=card,parent=1),
            MorningReadPolicy.Node(title,row=title,parent=3),
            MorningReadPolicy.Node(target,parent=3),
            MorningReadPolicy.Node("Societe Generale OTC EUR",parent=3),
            MorningReadPolicy.Node("K",clickable=true,parent=3),
            MorningReadPolicy.Node("V",clickable=true,parent=3))
    }
    @Test fun samsungResultTitleIsSafeTargetNotKOrV() {
        val target="DE000SQ02JQ6"
        val view=samsungSearchResult()
        assertEquals("RESULT_MISSING",MorningReadPolicy.decide(view,target).code)
        assertEquals(4,MorningReadPolicy.resultTapIndex(view,target))
    }
    @Test fun passiveResearchHandoffOnlyWaitsOnStandaloneLauncherWithNoInput() {
        val page=listOf(
            MorningReadPolicy.Node("Märkte"),
            MorningReadPolicy.Node("Hebelprodukte"),
            MorningReadPolicy.Node("Top Ergebnisse"),
            MorningReadPolicy.Node("Order platzieren",clickable=true,
                row="Order platzieren"))
        assertTrue(MorningReadPolicy.passiveGoldSearchRebuild(page))
        // One actionable launcher plus a passive WebView duplicate remains
        // an inert Gold-search rebuild, not a live order confirmation.
        val duplicate=MorningReadPolicy.Node("Order platzieren",
            row="Order platzieren")
        assertTrue(MorningReadPolicy.passiveGoldSearchRebuild(page+duplicate))
        assertFalse(MorningReadPolicy.passiveGoldSearchRebuild(
            page+duplicate.copy(clickable=true)))
        assertFalse(MorningReadPolicy.passiveGoldSearchRebuild(
            page+duplicate.copy(row="Order platzieren\\nLimitpreis")))
        assertFalse(MorningReadPolicy.passiveGoldSearchRebuild(
            page+duplicate.copy(parent=3)))
        assertFalse(MorningReadPolicy.passiveGoldSearchRebuild(
            page+duplicate.copy(parent=0)+MorningReadPolicy.Node("Kauf",parent=4)))
        // This classifies a transient view only; it never returns an Action
        // containing a tap, input, order or product index.
        assertFalse(MorningReadPolicy.passiveGoldSearchRebuild(
            page+MorningReadPolicy.Node("Gold",id="search-input",
                editable=true,hint="Mit Namen, ISIN oder Symbol suchen")))
        assertFalse(MorningReadPolicy.passiveGoldSearchRebuild(
            page+MorningReadPolicy.Node("",containsInput=true)))
        for(n in listOf(
            MorningReadPolicy.Node("Order bestätigen"),
            MorningReadPolicy.Node("Orderart"),
            MorningReadPolicy.Node("Limitpreis"),
            MorningReadPolicy.Node("Stückzahl"),
            MorningReadPolicy.Node("Orderdetails"),
            MorningReadPolicy.Node("Kursdaten"),
            MorningReadPolicy.Node("Biometric"),
            MorningReadPolicy.Node("Fingerabdruck",password=true),
            MorningReadPolicy.Node("",sensitive=true),
            MorningReadPolicy.Node("",row="Order bestätigen"),
            MorningReadPolicy.Node("Order platzieren",clickable=true))) {
            assertFalse("Protected node: $n",
                MorningReadPolicy.passiveGoldSearchRebuild(page+n))
        }
        assertFalse(MorningReadPolicy.passiveGoldSearchRebuild(
            page.filterNot { it.text in setOf("Märkte","Hebelprodukte","Top Ergebnisse") }))
        assertFalse(MorningReadPolicy.passiveGoldSearchRebuild(
            page.mapIndexed { i,n -> if(i==3)n.copy(clickable=false) else n }))
        assertFalse(MorningReadPolicy.passiveGoldSearchRebuild(
            page.mapIndexed { i,n -> if(i==3)n.copy(row="Order platzieren\\nK") else n }))
        assertFalse(MorningReadPolicy.passiveGoldSearchRebuild(
            page+MorningReadPolicy.Node("Suche",editable=true)))
        val product=MorningReadPolicy.Node(
            "Gold Turbo DE000SQ02JQ6",row="Gold Turbo DE000SQ02JQ6")
        assertFalse(MorningReadPolicy.passiveGoldSearchRebuild(
            listOf(page[0],page[1],product,page[3].copy(parent=2))))
        assertFalse(MorningReadPolicy.passiveGoldSearchRebuild(
            page+MorningReadPolicy.Node("K",parent=3)))
        assertFalse(MorningReadPolicy.passiveGoldSearchRebuild(emptyList()))
    }

    @Test fun quarantinedGoldResearchRecoversOnlyIsolatedMarketsSearchNextToLauncher() {
        val target="DE000SQ02JQ6"
        val gold=MorningReadPolicy.Node("SG Gold Turbo Mini Call $target",
            row="SG Gold Turbo Mini Call $target")
        val launcher=MorningReadPolicy.Node("Order platzieren",clickable=true,
            row="Order platzieren")
        val markets=listOf(
            MorningReadPolicy.Node("Märkte"),
            MorningReadPolicy.Node("Hebelprodukte",selected=true),
            MorningReadPolicy.Node("Top Ergebnisse"),gold,
            MorningReadPolicy.Node("K",clickable=true),
            MorningReadPolicy.Node("V",clickable=true),
            launcher)
        val search=MorningReadPolicy.Node("Suche",clickable=true,row="Suche")
        val safe=markets+search
        val action=MorningReadPolicy.localResearchDecision(
            safe,target,keyboardReady=false,resultOpened=false)
        assertEquals(MorningReadPolicy.Kind.SEARCH,action.kind)
        assertEquals("GOLD_GLOBAL_LAUNCHER_SEARCH",action.code)
        assertEquals(safe.lastIndex,action.index)
        assertEquals(MorningReadPolicy.Kind.WAIT,
            MorningReadPolicy.localResearchDecision(
                markets,target,keyboardReady=false,resultOpened=false).kind)
        for((i,unsafe) in listOf(
            safe+MorningReadPolicy.Node("Order bestätigen"),
            safe+MorningReadPolicy.Node("Orderart"),
            safe+MorningReadPolicy.Node("Limitpreis"),
            safe+MorningReadPolicy.Node("Stückzahl"),
            safe+MorningReadPolicy.Node("PIN",password=true),
            safe+MorningReadPolicy.Node("",sensitive=true),
            safe+MorningReadPolicy.Node("Kaufbetrag",editable=true),
            safe+launcher,
            safe.map { if(it==launcher)it.copy(clickable=false) else it },
            safe.map { if(it==launcher)it.copy(row="Order platzieren\\nKauf") else it },
            safe.map { if(it==launcher)it.copy(parent=3) else it },
            safe.map { if(it==search)it.copy(parent=3) else it },
            safe+MorningReadPolicy.Node("Suche",clickable=true),
            safe.filterNot { it.text=="Hebelprodukte" },
            safe.filterNot { it.text=="Top Ergebnisse" || it==gold },
            safe.filterNot { it.text=="Märkte" || it.text=="Top Ergebnisse" },
            safe+MorningReadPolicy.Node("Orderübersicht"),
            safe.map { if(it==search)it.copy(row="Suche\\nKaufen") else it }
        ).withIndex()) {
            val decision=MorningReadPolicy.localResearchDecision(
                unsafe,target,keyboardReady=false,resultOpened=false)
            assertEquals("unsafe Gold launcher view $i",MorningReadPolicy.Kind.BLOCK,decision.kind)
        }
    }

    @Test fun clearedFocusedBrokerSearchAcceptsFirstIsinAfterGoldResultsDisappear() {
        val field=MorningReadPolicy.Node("",editable=true,focused=true,
            hint="Mit Namen, ISIN oder Symbol suchen")
        val recent=listOf(field,MorningReadPolicy.Node("Zuletzt"))
        val action=MorningReadPolicy.localResearchDecision(recent,"DE000SQ02JQ6",true,false)
        assertEquals(MorningReadPolicy.Kind.QUERY,action.kind)
        assertEquals(0,action.index)
        assertNotEquals(MorningReadPolicy.Kind.QUERY,
            MorningReadPolicy.localResearchDecision(recent,"DE000SQ02JQ6",false,false).kind)
        assertNotEquals(MorningReadPolicy.Kind.QUERY,
            MorningReadPolicy.localResearchDecision(recent+MorningReadPolicy.Node("Limitpreis"),"DE000SQ02JQ6",true,false).kind)
    }

    @Test fun openedResearchOverviewWithNumericHeaderMaySeekExactIdentity() {
        val target="DE000SQ02JQ6"
        val view=listOf(MorningReadPolicy.Node("123456789 • Societe Generale OTC | R"),
            MorningReadPolicy.Node("SG Gold Knock-Out Warrant Call BAR 3400 BP 3400 Bv 10"),
            MorningReadPolicy.Node("Übersicht"), MorningReadPolicy.Node("Dokumente"),
            MorningReadPolicy.Node("Kauf",clickable=true),MorningReadPolicy.Node("Verkauf",clickable=true),
            MorningReadPolicy.Node("Order platzieren",clickable=true))
        fun action(v:List<MorningReadPolicy.Node>,opened:Boolean)=
            MorningReadPolicy.localResearchDecision(v,target,false,opened,seekOpenedSymbol=opened)
        assertEquals(MorningReadPolicy.Kind.READ,action(view,true).kind)
        assertNotEquals(MorningReadPolicy.Kind.READ,action(view,false).kind)
        assertNotEquals(MorningReadPolicy.Kind.READ,action(view+MorningReadPolicy.Node("DE000FB0CVV9"),true).kind)
        assertEquals(MorningReadPolicy.Kind.BLOCK,action(view+MorningReadPolicy.Node("Order bestätigen"),true).kind)
    }

    @Test fun opticalFocusRequiresOneGoldWordAboveTheVerifiedPreview() {
        fun label(t:String,y:Int)=GoldPreviewFocus.Label(t,24,y)
        val gold=label("Gold",30)
        val words=listOf(gold,label("Hebelprodukte",90),label("Gold",220))
        val lines=listOf(label("Alle Ergebnisse in Hebelprodukte ›",130),label("Top Ergebnisse",180))
        assertEquals(gold,GoldPreviewFocus.query(words,lines))
        assertNull(GoldPreviewFocus.query(words.drop(1),lines))
        assertNull(GoldPreviewFocus.query(words+label("Gold",42),lines))
        assertNull(GoldPreviewFocus.query(words,lines.drop(1)))
        assertFalse(MorningReadPolicy.opticalFocusAllowed(listOf(MorningReadPolicy.Node("Order bestätigen"))))
    }

    @Test fun hiddenKeyboardFindsGoldByScreenPositionDespiteToolbarLoupeAndTreeOrder() {
        fun node(text:String,top:Int,clickable:Boolean=false)=MorningReadPolicy.Node(
            text,clickable=clickable,bounds=SearchInputCluster.Box(10,top,160,top+18))
        val screen=listOf(node("Suche",32,true),node("Hebelprodukte",140),
            node("Alle Ergebnisse in Hebelprodukte",210),node("Top Ergebnisse",280),
            node("Gold",330),node("Gold",90),node("Order platzieren",650,true))
        fun decide(view:List<MorningReadPolicy.Node>)=
            MorningReadPolicy.localResearchDecision(view,"DE000SQ02JQ6",false,false)
        assertEquals(5,decide(screen).index)
        assertEquals(MorningReadPolicy.Kind.SEARCH,decide(screen).kind)
        assertNotEquals(5,decide(screen+node("Gold",92)).index)
        assertEquals(MorningReadPolicy.Kind.BLOCK,decide(screen+node("Order bestätigen",420)).kind)
    }

    @Test fun visibleGoldSearchTextAboveLeveragePreviewMayReopenKeyboard() {
        val target="DE000SQ02JQ6"
        // Synthetic accessibility tree with top Gold search and four
        // preview rows, including one excluded factor instrument.
        val nodes=listOf(
            MorningReadPolicy.Node("",row="Gold Hebelprodukte Top Ergebnisse DE000SQ02JQ6 DE000PU0D101"),
            MorningReadPolicy.Node("Märkte",parent=0),
            MorningReadPolicy.Node("",parent=0,row="Gold"),
            MorningReadPolicy.Node("Gold",parent=2,row="Gold"),
            MorningReadPolicy.Node("×",parent=2,clickable=true),
            MorningReadPolicy.Node("Hebelprodukte",parent=0,selected=true),
            MorningReadPolicy.Node("Alle Ergebnisse in Hebelprodukte",parent=0),
            MorningReadPolicy.Node("Top Ergebnisse",parent=0),
            MorningReadPolicy.Node("SG Gold Turbo Mini Call $target",
                row="SG Gold Turbo Mini Call $target",parent=0),
            MorningReadPolicy.Node(
                "BNP GOLD (COMEX) DEC. 26 Faktor 15 Long R 1 | DE000PU0D101",
                parent=0),
            MorningReadPolicy.Node("Order platzieren",clickable=true,
                row="Order platzieren",parent=0)
        )
        val a=MorningReadPolicy.localResearchDecision(
            nodes,target,keyboardReady=false,resultOpened=false)
        assertEquals(MorningReadPolicy.Kind.SEARCH,a.kind)
        assertEquals("GOLD_GLOBAL_LAUNCHER_SEARCH",a.code)
        assertEquals(3,a.index)
        assertNotEquals(9,a.index)
        assertNotEquals(10,a.index)
        val bareRoot = nodes.toMutableList().apply { this[0] = this[0].copy(row="") }
        val visibleSearch = MorningReadPolicy.localResearchDecision(bareRoot,target,false,false)
        assertEquals(MorningReadPolicy.Kind.SEARCH,visibleSearch.kind)
        assertEquals(3,visibleSearch.index)
        val plainPreview=nodes.dropLast(1)
        val plainAction=MorningReadPolicy.localResearchDecision(plainPreview,target,false,false)
        assertEquals(MorningReadPolicy.Kind.SEARCH,plainAction.kind)
        assertEquals(3,plainAction.index)
        val ambiguous=nodes.toMutableList().apply {
            add(5,MorningReadPolicy.Node("Gold",parent=2,row="Gold"))
        }
        assertNotEquals(MorningReadPolicy.Kind.SEARCH,
            MorningReadPolicy.localResearchDecision(ambiguous,target,false,false).kind)
        val noGold=nodes.mapIndexed { i,n -> if(i==3)n.copy(text="",row="") else n }
        assertNotEquals(MorningReadPolicy.Kind.SEARCH,
            MorningReadPolicy.localResearchDecision(noGold,target,false,false).kind)
        val noFull=nodes.filterNot { it.text=="Alle Ergebnisse in Hebelprodukte" }
        assertNotEquals(MorningReadPolicy.Kind.SEARCH,
            MorningReadPolicy.localResearchDecision(noFull,target,false,false).kind)
        for(unsafe in listOf(
            MorningReadPolicy.Node("Order bestätigen"),
            MorningReadPolicy.Node("Orderart"),
            MorningReadPolicy.Node("Limitpreis"),
            MorningReadPolicy.Node("Stückzahl"),
            MorningReadPolicy.Node("",editable=true,hint="Anzahl"),
            MorningReadPolicy.Node("",password=true)
        ))assertEquals(MorningReadPolicy.Kind.BLOCK,
            MorningReadPolicy.localResearchDecision(
                nodes+unsafe,target,keyboardReady=false,resultOpened=false).kind)
    }

    @Test fun virtualizedGoldSearchIsNeverAnOrderConfirmationJustBecauseOfLauncher() {
        val target="DE000SQ02JQ6"
        val gold=MorningReadPolicy.Node("SG Gold Turbo Mini Call $target",
            row="SG Gold Turbo Mini Call $target")
        val launcher=MorningReadPolicy.Node("Order platzieren",
            clickable=true,row="Order platzieren")
        val base=listOf(MorningReadPolicy.Node("Märkte"),
            MorningReadPolicy.Node("Hebelprodukte"),
            MorningReadPolicy.Node("Top Ergebnisse"), gold, launcher)
        // Samsung may drop either the header, bottom Markets label, or
        // product row while recreating the same, owner-started Gold search.
        for(visible in listOf(base,
                base.filterNot { it.text=="Top Ergebnisse" },
                base.filterNot { it.text=="Märkte" },
                base.filterNot { it==gold })) {
            val action=MorningReadPolicy.localResearchDecision(
                visible,target,keyboardReady=false,resultOpened=false)
            assertEquals(MorningReadPolicy.Kind.WAIT,action.kind)
            assertEquals("GOLD_SEARCH_REBUILDING",action.code)
        }
        val exact=MorningReadPolicy.Node(
            "Mit Namen, ISIN oder Symbol suchen",clickable=false)
        val noInput=base.filterNot { it==gold }
        val search=MorningReadPolicy.localResearchDecision(
            noInput+exact,target,keyboardReady=false,resultOpened=false)
        assertEquals(MorningReadPolicy.Kind.SEARCH,search.kind)
        assertEquals("GOLD_GLOBAL_LAUNCHER_SEARCH",search.code)
        assertEquals(noInput.size,search.index)
        // Neither a launcher nor a generic Markets header authorizes
        // treating an order screen as a search in the absence of Gold proof.
        for(unsafe in listOf(
            base.filterNot { it.text=="Top Ergebnisse" || it==gold },
            base.filterNot { it.text=="Hebelprodukte" },
            base+MorningReadPolicy.Node("Orderdetails"),
            base+MorningReadPolicy.Node("Order bestätigen"),
            base+MorningReadPolicy.Node("Stückzahl"),
            base+MorningReadPolicy.Node("Limitpreis"),
            base+MorningReadPolicy.Node("",editable=true,hint="Anzahl"),
            base+MorningReadPolicy.Node("",password=true),
            base+launcher)) {
            val d=MorningReadPolicy.localResearchDecision(
                unsafe,target,keyboardReady=false,resultOpened=false)
            assertEquals("Unsafe research context: $unsafe",
                MorningReadPolicy.Kind.BLOCK,d.kind)
        }
    }

    private fun goldUnsafeDiagnosticCase(index:Int) {
        val target="DE000SQ02JQ6"
        val gold=MorningReadPolicy.Node("SG Gold Turbo Mini Call $target",
            row="SG Gold Turbo Mini Call $target")
        val launcher=MorningReadPolicy.Node("Order platzieren",clickable=true,
            row="Order platzieren")
        val markets=listOf(
            MorningReadPolicy.Node("Märkte"),
            MorningReadPolicy.Node("Hebelprodukte",selected=true),
            MorningReadPolicy.Node("Top Ergebnisse"),gold,
            MorningReadPolicy.Node("K",clickable=true),
            MorningReadPolicy.Node("V",clickable=true),
            launcher)
        val search=MorningReadPolicy.Node("Suche",clickable=true,row="Suche")
        val safe=markets+search
        val unsafe=listOf(
            safe+MorningReadPolicy.Node("Order bestätigen"),
            safe+MorningReadPolicy.Node("Orderart"),
            safe+MorningReadPolicy.Node("Limitpreis"),
            safe+MorningReadPolicy.Node("Stückzahl"),
            safe+MorningReadPolicy.Node("PIN",password=true),
            safe+MorningReadPolicy.Node("",sensitive=true),
            safe+MorningReadPolicy.Node("Kaufbetrag",editable=true),
            safe+launcher,
            safe.map { if(it==launcher)it.copy(clickable=false) else it },
            safe.map { if(it==launcher)it.copy(row="Order platzieren\\nKauf") else it },
            safe.map { if(it==launcher)it.copy(parent=3) else it },
            safe.map { if(it==search)it.copy(parent=3) else it },
            safe+MorningReadPolicy.Node("Suche",clickable=true),
            safe.filterNot { it.text=="Hebelprodukte" },
            safe.filterNot { it.text=="Top Ergebnisse" || it==gold },
            safe.filterNot { it.text=="Märkte" || it.text=="Top Ergebnisse" },
            safe+MorningReadPolicy.Node("Orderübersicht"),
            safe.map { if(it==search)it.copy(row="Suche\\nKaufen") else it }
        )
        assertEquals(MorningReadPolicy.Kind.BLOCK,
            MorningReadPolicy.localResearchDecision(
                unsafe[index],target,keyboardReady=false,resultOpened=false).kind)
    }
    @Test fun goldUnsafeDiagnosticCase00() = goldUnsafeDiagnosticCase(0)
    @Test fun goldUnsafeDiagnosticCase01() = goldUnsafeDiagnosticCase(1)
    @Test fun goldUnsafeDiagnosticCase02() = goldUnsafeDiagnosticCase(2)
    @Test fun goldUnsafeDiagnosticCase03() = goldUnsafeDiagnosticCase(3)
    @Test fun goldUnsafeDiagnosticCase04() = goldUnsafeDiagnosticCase(4)
    @Test fun goldUnsafeDiagnosticCase05() = goldUnsafeDiagnosticCase(5)
    @Test fun goldUnsafeDiagnosticCase06() = goldUnsafeDiagnosticCase(6)
    @Test fun goldUnsafeDiagnosticCase07() = goldUnsafeDiagnosticCase(7)
    @Test fun goldUnsafeDiagnosticCase08() = goldUnsafeDiagnosticCase(8)
    @Test fun goldUnsafeDiagnosticCase09() = goldUnsafeDiagnosticCase(9)
    @Test fun goldUnsafeDiagnosticCase10() = goldUnsafeDiagnosticCase(10)
    @Test fun goldUnsafeDiagnosticCase11() = goldUnsafeDiagnosticCase(11)
    @Test fun goldUnsafeDiagnosticCase12() = goldUnsafeDiagnosticCase(12)
    @Test fun goldUnsafeDiagnosticCase13() = goldUnsafeDiagnosticCase(13)
    @Test fun goldUnsafeDiagnosticCase14() = goldUnsafeDiagnosticCase(14)
    @Test fun goldUnsafeDiagnosticCase15() = goldUnsafeDiagnosticCase(15)
    @Test fun goldUnsafeDiagnosticCase16() = goldUnsafeDiagnosticCase(16)
    @Test fun goldUnsafeDiagnosticCase17() = goldUnsafeDiagnosticCase(17)

    @Test fun isolatedGlobalOrderLauncherCannotBlockSafeResultTitle() {
        val target="DE000SQ02JQ6"
        val original=samsungSearchResult()
        val launcher=MorningReadPolicy.Node("Order platzieren",clickable=true)
        val view=original+launcher
        assertEquals(MorningReadPolicy.Kind.WAIT,MorningReadPolicy.decide(view,target).kind)
        assertEquals("RESULT_MISSING",MorningReadPolicy.decide(view,target).code)
        // Only the existing product-title node, never the standalone
        // launcher or the K/V controls, may be the gesture target.
        assertEquals(4,MorningReadPolicy.resultTapIndex(view,target))
        assertEquals(4,MorningReadPolicy.resultTapIndex(original,target))
    }

    @Test fun typedIsinStillOpensOnlyProductTitleBesidePassiveOrderCopy() {
        val target="DE000SQ02JQ6"
        val titleScreen=samsungSearchResult()
        val realLauncher=MorningReadPolicy.Node("Order platzieren",clickable=true)
        val passive=MorningReadPolicy.Node("Order platzieren",clickable=false)
        val withDuplicate=titleScreen+realLauncher+passive
        // This ISIN is already typed. The existing strict result-title
        // selector must still work; only index 4 (the isolated product name)
        // may be tapped, NEVER the launcher or K/V buttons.
        assertEquals(4,MorningReadPolicy.resultTapIndex(withDuplicate,target))
        assertEquals(MorningReadPolicy.LauncherIssue.NONE,
            MorningReadPolicy.launcherSearchIssue(withDuplicate))
        // Two actionable order buttons are a different, unsafe page.
        assertNull(MorningReadPolicy.resultTapIndex(
            titleScreen+realLauncher+realLauncher,target))
        assertEquals(MorningReadPolicy.LauncherIssue.MARKER_COUNT,
            MorningReadPolicy.launcherSearchIssue(
                titleScreen+realLauncher+realLauncher))
        for(unsafe in listOf(
            MorningReadPolicy.Node("Order bestätigen"),
            MorningReadPolicy.Node("Orderart"),
            MorningReadPolicy.Node("Limitpreis"),
            MorningReadPolicy.Node("Stückzahl"),
            MorningReadPolicy.Node("",password=true),
            MorningReadPolicy.Node("",editable=true,id="order_quantity"),
            passive.copy(row="Order platzieren\\nKauf"),
            realLauncher.copy(parent=3))) {
            assertNull("Must not tap title on unsafe page: $unsafe",
                MorningReadPolicy.resultTapIndex(withDuplicate+unsafe,target))
        }
    }

    @Test fun orderFormAndAmbiguousLauncherNeverAuthorizeResultTap() {
        val target="DE000SQ02JQ6"
        val view=samsungSearchResult()
        val launcher=MorningReadPolicy.Node("Order platzieren",clickable=true)
        val base=view+launcher
        val rejected=listOf(
            base+MorningReadPolicy.Node("Order bestätigen"),
            base+MorningReadPolicy.Node("Orderart"),
            base+MorningReadPolicy.Node("Limitpreis"),
            base+MorningReadPolicy.Node("Stückzahl"),
            base+MorningReadPolicy.Node("",editable=true,id="order_quantity"),
            base+MorningReadPolicy.Node("",password=true),
            base+MorningReadPolicy.Node("",sensitive=true),
            base+launcher,
            view+launcher.copy(text="Order bestätigen"),
            view+launcher.copy(clickable=false),
            view+launcher.copy(row="Order platzieren\\nKauf"),
            view+launcher.copy(containsInput=true),
            view+launcher.copy(parent=0),
            view+launcher.copy(description="Jetzt kaufen"),
            view+MorningReadPolicy.Node("Order platzieren",clickable=true,parent=3)
        )
        for ((i,unsafe) in rejected.withIndex())
            assertNull("Unsafe launcher/result case $i",MorningReadPolicy.resultTapIndex(unsafe,target))
    }

    @Test fun samsungRejectsWrongSearchInput() {
        val view=samsungSearchResult().toMutableList().also { it[0]=it[0].copy(text="DE000FD0S0G4") }
        assertNull(MorningReadPolicy.resultTapIndex(view,"DE000SQ02JQ6"))
    }
    @Test fun samsungRejectsNoLeverageCategory() {
        val view=samsungSearchResult().toMutableList().also { it[2]=it[2].copy(text="Alle") }
        assertNull(MorningReadPolicy.resultTapIndex(view,"DE000SQ02JQ6"))
    }
    @Test fun samsungRejectsCardLacksIsin() {
        val view=samsungSearchResult().toMutableList().also { it[3]=it[3].copy(row="SG Gold Turbo Unlimited Mini Call BAR 2144 BP 2122.67 Bv 10\nK\nV") }
        assertNull(MorningReadPolicy.resultTapIndex(view,"DE000SQ02JQ6"))
    }
    @Test fun samsungRejectsTitleContainsBuy() {
        val view=samsungSearchResult().toMutableList().also { it[4]=it[4].copy(text=it[4].text+" Kaufen") }
        assertNull(MorningReadPolicy.resultTapIndex(view,"DE000SQ02JQ6"))
    }
    @Test fun samsungRejectsTitleRowContainsTradeControl() {
        val view=samsungSearchResult().toMutableList().also { it[4]=it[4].copy(row=it[4].row+"\nK") }
        assertNull(MorningReadPolicy.resultTapIndex(view,"DE000SQ02JQ6"))
    }
    @Test fun samsungRejectsMismatchedVisibleIsin() {
        val view=samsungSearchResult().toMutableList().also { it[5]=it[5].copy(text="DE000FD0S0G4") }
        assertNull(MorningReadPolicy.resultTapIndex(view,"DE000SQ02JQ6"))
    }
    @Test fun samsungRejectsPasswordInput() {
        val view=samsungSearchResult().toMutableList().also { it[0]=it[0].copy(password=true) }
        assertNull(MorningReadPolicy.resultTapIndex(view,"DE000SQ02JQ6"))
    }
    @Test fun samsungRejectsUnrecognizedInput() {
        val view=samsungSearchResult().toMutableList().also { it[0]=it[0].copy(hint="Limitpreis") }
        assertNull(MorningReadPolicy.resultTapIndex(view,"DE000SQ02JQ6"))
    }
    @Test fun samsungRejectsOrderConfirmation() {
        assertNull(MorningReadPolicy.resultTapIndex(
            samsungSearchResult()+MorningReadPolicy.Node("Order bestätigen"),"DE000SQ02JQ6"))
    }
    @Test fun samsungRejectsDuplicatedProductTitle() {
        val view=samsungSearchResult()
        assertNull(MorningReadPolicy.resultTapIndex(
            view+view[4].copy(parent=3),"DE000SQ02JQ6"))
    }
    @Test fun isolatedTitleWithInlineIsinCanBeTappedButNotTradingControls() {
        val target="DE000SQ02JQ6"
        val title="SG Gold Turbo Unlimited Mini Call BAR 2144 BP 2122.67 Bv 10 | $target"
        val view=listOf(
            MorningReadPolicy.Node(target,editable=true,hint="Suche"),
            MorningReadPolicy.Node("Hebelprodukte"),
            MorningReadPolicy.Node(title,clickable=true,row=title),
            MorningReadPolicy.Node("K",clickable=true),
            MorningReadPolicy.Node("V",clickable=true))
        assertEquals(2,MorningReadPolicy.resultTapIndex(view,target))
        assertNull(MorningReadPolicy.resultTapIndex(view+MorningReadPolicy.Node("Fingerabdruck"),target))
        assertNull(MorningReadPolicy.resultTapIndex(view+MorningReadPolicy.Node("Limitpreis"),target))
    }
    private fun degiroFd0InlineIsinResult():List<MorningReadPolicy.Node> {
        val isin="DE000FD0S0G4"
        val title="SG Gold Turbo Unlimited Mini Call BAR 3942 BP 3902.92 Bv 10 | $isin"
        val aggregate="$title\nSociete Generale OTC EUR\nK\nV"
        return listOf(
            MorningReadPolicy.Node(isin,editable=true,hint="Mit Namen, ISIN oder Symbol suchen"),
            MorningReadPolicy.Node("Hebelprodukte"),
            MorningReadPolicy.Node("",row=aggregate),
            MorningReadPolicy.Node(title,row=aggregate,parent=2),
            MorningReadPolicy.Node("K",clickable=true,parent=2),
            MorningReadPolicy.Node("V",clickable=true,parent=2))
    }
    @Test fun visibleExactInlineIsinResultWithSeparateKVCanTapOnlyTitle() {
        val nodes=degiroFd0InlineIsinResult()
        assertEquals(3,MorningReadPolicy.resultTapIndex(nodes,"DE000FD0S0G4"))
    }
    @Test fun inlineIsinProductResultNeverClicksTradeActionsOrChangedIdentity() {
        val isin="DE000FD0S0G4"
        val view=degiroFd0InlineIsinResult()
        val rejected=listOf(
            view.mapIndexed { i,n -> if(i==0)n.copy(text="DE000FG8K0P8") else n },
            view.mapIndexed { i,n -> if(i==3)n.copy(text=n.text.replace(isin,"DE000FE6B3G9")) else n },
            view.mapIndexed { i,n -> if(i==3)n.copy(text=n.text+" Kaufen") else n },
            view.mapIndexed { i,n -> if(i==3)n.copy(description="Kaufen") else n },
            view.mapIndexed { i,n -> if(i==3)n.copy(row=n.row.replace("\nK\nV","\nKauf\nV")) else n },
            view.mapIndexed { i,n -> if(i==4)n.copy(clickable=false) else n },
            view.mapIndexed { i,n -> if(i==4)n.copy(parent=3) else n },
            view.mapIndexed { i,n -> if(i==1)n.copy(text="Alle") else n },
            view + MorningReadPolicy.Node("Order bestätigen"),
            view + MorningReadPolicy.Node("",password=true),
            view + view[3],
            view + MorningReadPolicy.Node("DE000FE6B3G9"))
        for((index,nodes) in rejected.withIndex())
            assertNull("Unsafe inline result $index",MorningReadPolicy.resultTapIndex(nodes,isin))
    }
    @Test fun capturedTenGoldRowsCanScrollToSearchWithoutWaitingForServerOcr() {
        val captured=setOf("DE000FB0CVV9","DE000SQ02JQ6","DE000FG8NHQ3",
            "DE000FG0SGZ2","DE000FD0S0G4","DE000FE2JJ20","DE000FG77MY4",
            "DE000FG8K0P8","DE000PJ8APE4","DE000FD0KVR8")
        assertEquals(10,captured.size)
        assertTrue(captured.all { SeriesEvidence.validIsin(it) })
        val title="SG Gold Turbo BEST Open-End Put BAR 4089.34 BP 4089.34 Bv 10 | DE000FB0CVV9"
        val nodes=listOf(
            MorningReadPolicy.Node("Hebelprodukte",selected=true),
            MorningReadPolicy.Node("",row=title),
            MorningReadPolicy.Node(title,parent=1))
        assertEquals(1,MorningReadPolicy.listReturnScrollTarget(nodes,setOf(1),captured))
        assertNull(MorningReadPolicy.listReturnScrollTarget(nodes,setOf(1),captured.drop(1).toSet()))
        assertNull(MorningReadPolicy.listReturnScrollTarget(nodes,setOf(1),captured-"DE000FB0CVV9"+"DE000FD0S0G4"))
        assertNull(MorningReadPolicy.listReturnScrollTarget(nodes,setOf(0),captured))
        assertNull(MorningReadPolicy.listReturnScrollTarget(nodes+nodes[1].copy(parent=-1),setOf(1,3),captured))
        assertNull(MorningReadPolicy.listReturnScrollTarget(nodes+MorningReadPolicy.Node("Gold",editable=true,hint="Suche"),setOf(1),captured))
        assertNull(MorningReadPolicy.listReturnScrollTarget(nodes+MorningReadPolicy.Node("Order bestätigen"),setOf(1),captured))
        assertNull(MorningReadPolicy.listReturnScrollTarget(nodes+MorningReadPolicy.Node("",password=true),setOf(1),captured))
        assertNull(MorningReadPolicy.listReturnScrollTarget(listOf(MorningReadPolicy.Node("Märkte"),nodes[1],nodes[2]),setOf(1),captured))
    }


    @Test fun quarantinedNineOfTenCanOnlyScrollBackwardTowardLegacyGoldSearch() {
        val local=setOf("DE000FB0CVV9","DE000SQ02JQ6","DE000FG8NHQ3",
            "DE000FG0SGZ2","DE000FD0S0G4","DE000FE2JJ20","DE000FG77MY4",
            "DE000FG8K0P8","DE000PJ8APE4")
        assertEquals(9,local.size)
        assertTrue(local.all(SeriesEvidence::validIsin))
        val title="SG Gold Turbo BEST Open-End Put BAR 4089.34 BP 4089.34 Bv 10 | DE000FB0CVV9"
        val view=listOf(
            MorningReadPolicy.Node("Hebelprodukte",selected=true),
            MorningReadPolicy.Node("",row=title),
            MorningReadPolicy.Node(title,parent=1))
        assertEquals(1,MorningReadPolicy.quarantinedGoldReturnScrollTarget(
            view,setOf(1),local))
        // The real 10/10 broker list verifier remains unchanged.
        assertNull(MorningReadPolicy.listReturnScrollTarget(view,setOf(1),local))
        assertNull(MorningReadPolicy.quarantinedGoldReturnScrollTarget(
            view,setOf(0),local))
        assertNull(MorningReadPolicy.quarantinedGoldReturnScrollTarget(
            view,setOf(1),local-"DE000FB0CVV9"))
        assertNull(MorningReadPolicy.quarantinedGoldReturnScrollTarget(
            view+MorningReadPolicy.Node("Gold",editable=true,hint="Suche"),
            setOf(1),local))
        for(bad in listOf(
            MorningReadPolicy.Node("Order bestätigen"),
            MorningReadPolicy.Node("Orderart"),
            MorningReadPolicy.Node("Limitpreis"),
            MorningReadPolicy.Node("Stückzahl"),
            MorningReadPolicy.Node("",password=true),
            MorningReadPolicy.Node("",sensitive=true),
            MorningReadPolicy.Node("Betrag",editable=true))) {
            assertNull(MorningReadPolicy.quarantinedGoldReturnScrollTarget(
                view+bad,setOf(1),local))
        }
    }

    @Test fun quarantinedGoldReturnScrollOnlyIgnoresOneIndependentOrderLauncher() {
        val title="SG Gold Turbo BEST Open-End Put BAR 4089.34 BP 4089.34 Bv 10 | DE000FB0CVV9"
        val local=setOf("DE000FB0CVV9","DE000SQ02JQ6")
        val base=listOf(
            MorningReadPolicy.Node("Hebelprodukte",selected=true),
            MorningReadPolicy.Node("",row=title),
            MorningReadPolicy.Node(title,parent=1))
        val launcher=MorningReadPolicy.Node("Order platzieren",clickable=true,
            row="Order platzieren")
        assertEquals(1,MorningReadPolicy.quarantinedGoldReturnScrollTarget(
            base+launcher,setOf(1),local))
        // The one actionable Markets launcher may have a purely passive
        // duplicate in the WebView tree. This is a SCROLL, never an order tap.
        val realRoot=MorningReadPolicy.Node("",row="$title\nOrder platzieren")
        val rooted=listOf(realRoot,base[0].copy(parent=0),base[1].copy(parent=0),
            base[2].copy(parent=2),launcher.copy(parent=0))
        assertEquals(2,MorningReadPolicy.quarantinedGoldReturnScrollTarget(rooted,setOf(2),local))
        val passive=launcher.copy(clickable=false)
        assertEquals(1,MorningReadPolicy.quarantinedGoldReturnScrollTarget(
            base+launcher+passive,setOf(1),local))
        val normalNav=base+launcher+passive+
            MorningReadPolicy.Node("Portfolio")+
            MorningReadPolicy.Node("",row="Märkte\nFavoriten\nPortfolio\nInbox")
        assertEquals(1,MorningReadPolicy.quarantinedGoldReturnScrollTarget(
            normalNav,setOf(1),local))
        for(privateExtra in listOf("Mein Portfolio","Portfolio 123 CHF",
                "Depotwert","Kontostand","Order bestätigen")) {
            assertNull("Forbidden: $privateExtra",
                MorningReadPolicy.quarantinedGoldReturnScrollTarget(
                    normalNav+MorningReadPolicy.Node(privateExtra),setOf(1),local))
        }
        val unsafe=listOf(
            base+launcher+launcher,
            base+launcher.copy(text="Order bestätigen"),
            base+launcher.copy(row="Order platzieren\\nKauf"),
            base+launcher.copy(clickable=false),
            base+launcher.copy(parent=1),
            base+launcher+passive.copy(row="Order platzieren\\nKauf"),
            base+launcher+passive.copy(parent=1),
            base+launcher+MorningReadPolicy.Node("Limitpreis"),
            base+launcher+MorningReadPolicy.Node("Stückzahl",editable=true))
        for(v in unsafe)
            assertNull(MorningReadPolicy.quarantinedGoldReturnScrollTarget(
                v,setOf(1),local))
    }

    private fun screenshotGoldTopResults():List<MorningReadPolicy.Node> {
        val title="SG Gold Turbo Unlimited Mini Call BAR 2166 BP 2135.51 Bv 10 | DE000SQ02JQ6"
        return listOf(
            MorningReadPolicy.Node("Gold",id="search-input",editable=true),
            MorningReadPolicy.Node("Hebelprodukte",selected=true,clickable=true),
            MorningReadPolicy.Node("Alle Ergebnisse in Hebelprodukte",clickable=true),
            MorningReadPolicy.Node("Top Ergebnisse"),
            MorningReadPolicy.Node(title,row=title),
            MorningReadPolicy.Node("K",clickable=true),
            MorningReadPolicy.Node("V",clickable=true))
    }

    @Test fun ownerGoldListCaptureCanRefocusOnlyItsSameVerifiedSearchInput() {
        fun valid(n:Int):String {
            val prefix="DE000ZX"+n.toString().padStart(4,'0')
            return ('0'..'9').map { prefix+it }
                .single { SeriesEvidence.validIsin(it) }
        }
        val captured=(1..10).map(::valid).toSet()
        val field=MorningReadPolicy.Node("Gold",id="search-input",editable=true,
            focused=false,clickAction=true)
        val verified=listOf(field,MorningReadPolicy.Node("Hebelprodukte",selected=true))
        assertEquals(0,MorningReadPolicy.postCaptureGoldSearchFocusIndex(
            verified,captured))
        // Samsung can omit the selected attribute after scrolling to header,
        // but the original Gold Top Results section still establishes context.
        assertEquals(0,MorningReadPolicy.postCaptureGoldSearchFocusIndex(
            listOf(field,MorningReadPolicy.Node("Hebelprodukte"),
                MorningReadPolicy.Node("Top Ergebnisse")),captured))
        // Previous failure: the device sees a nonempty valid subset while
        // the server independently rejects the tenth row. FOCUS is allowed,
        // but this never validates or imports any of these local candidates.
        assertEquals(0,MorningReadPolicy.postCaptureGoldSearchFocusIndex(verified,
            captured.take(9).toSet()))
        assertEquals(0,MorningReadPolicy.postCaptureGoldSearchFocusIndex(verified,
            captured.take(1).toSet()))
        assertNull(MorningReadPolicy.postCaptureGoldSearchFocusIndex(verified,
            emptySet()))
        assertNull(MorningReadPolicy.postCaptureGoldSearchFocusIndex(verified,
            captured.drop(1).toSet()+"INVALID"))
        assertNull(MorningReadPolicy.postCaptureGoldSearchFocusIndex(
            listOf(field),captured))
        // This is an ACTIVATE-only operation on the already captured list:
        // Samsung may omit tab selected-state when the search header returns.
        assertEquals(0,MorningReadPolicy.postCaptureGoldSearchFocusIndex(
            listOf(field,MorningReadPolicy.Node("Hebelprodukte")),captured))
        assertNull(MorningReadPolicy.postCaptureGoldSearchFocusIndex(
            verified.mapIndexed { i,n -> if(i==0)n.copy(text="DE000ZX000001") else n },captured))
        assertNull(MorningReadPolicy.postCaptureGoldSearchFocusIndex(
            verified.mapIndexed { i,n -> if(i==0)n.copy(id="",hint="",description="") else n },captured))
        assertNull(MorningReadPolicy.postCaptureGoldSearchFocusIndex(
            verified+field.copy(text=""),captured))
        assertNull(MorningReadPolicy.postCaptureGoldSearchFocusIndex(
            verified+MorningReadPolicy.Node("Fingerabdruck",password=true),captured))
        assertNull(MorningReadPolicy.postCaptureGoldSearchFocusIndex(
            verified+MorningReadPolicy.Node("Stückzahl",editable=true),captured))
        assertNull(MorningReadPolicy.postCaptureGoldSearchFocusIndex(
            verified+MorningReadPolicy.Node("Order bestätigen"),captured))
    }

    @Test fun quarantinedGoldSearchIgnoresDuplicateGlobalOrderLabelButNotOrderForms() {
        val target="DE000FD0S0G4"
        val field=MorningReadPolicy.Node("Gold",id="search-input",
            editable=true,focused=false,hint="Mit Namen, ISIN oder Symbol suchen")
        val preview=listOf(
            MorningReadPolicy.Node("Hebelprodukte",selected=true),
            MorningReadPolicy.Node("Top Ergebnisse"))
        val launcher=MorningReadPolicy.Node("Order platzieren",clickable=true)
        val duplicate=MorningReadPolicy.Node("Order platzieren",clickable=false)
        val page=listOf(field)+preview+launcher+duplicate
        val withNav=page+MorningReadPolicy.Node("Portfolio")+
            MorningReadPolicy.Node("",row="Märkte\nFavoriten\nPortfolio\nInbox")
        assertEquals(MorningReadPolicy.Kind.FOCUS,
            MorningReadPolicy.localResearchDecision(withNav,target,
                keyboardReady=false,resultOpened=false).kind)
        for(privateExtra in listOf("Mein Portfolio","Portfolio 123 CHF",
                "Depotwert","Kontostand","Order bestätigen")) {
            assertEquals("Forbidden: $privateExtra",MorningReadPolicy.Kind.BLOCK,
                MorningReadPolicy.localResearchDecision(
                    withNav+MorningReadPolicy.Node(privateExtra),
                    target,keyboardReady=false,resultOpened=false).kind)
        }
        val focus=MorningReadPolicy.localResearchDecision(page,target,
            keyboardReady=false,resultOpened=false)
        assertEquals(MorningReadPolicy.Kind.FOCUS,focus.kind)
        assertEquals(0,focus.index)
        // Native search recovery may have already supplied the same safe FOCUS.
        val query=MorningReadPolicy.localResearchDecision(
            listOf(field.copy(focused=true))+preview+launcher+duplicate,
            target,keyboardReady=true,resultOpened=false)
        assertEquals(MorningReadPolicy.Kind.QUERY,query.kind)
        assertEquals(0,query.index)
        // Without the real search EditText a rebuilding Gold preview can
        // only WAIT. No launcher, result row or synthetic field is clicked.
        val passive=MorningReadPolicy.localResearchDecision(
            preview+launcher+duplicate,target,keyboardReady=false,resultOpened=false)
        assertEquals(MorningReadPolicy.Kind.WAIT,passive.kind)
        assertEquals("GOLD_SEARCH_REBUILDING",passive.code)
        // Fail closed on every real order field or ambiguous extra input.
        for(unsafe in listOf(
            MorningReadPolicy.Node("Order bestätigen"),
            MorningReadPolicy.Node("Limitpreis"),
            MorningReadPolicy.Node("Stückzahl"),
            MorningReadPolicy.Node("Orderart"),
            MorningReadPolicy.Node("Fingerabdruck",password=true),
            MorningReadPolicy.Node("Konto",sensitive=true),
            MorningReadPolicy.Node("",editable=true,hint="Limit"))) {
            assertEquals("Must BLOCK $unsafe",MorningReadPolicy.Kind.BLOCK,
                MorningReadPolicy.localResearchDecision(page+unsafe,target,
                    keyboardReady=true,resultOpened=false).kind)
        }
        assertNotEquals(MorningReadPolicy.Kind.QUERY,
            MorningReadPolicy.localResearchDecision(
                listOf(field.copy(id="",hint=""))+preview+launcher+duplicate,
                target,keyboardReady=true,resultOpened=false).kind)
        assertNotEquals(MorningReadPolicy.Kind.QUERY,
            MorningReadPolicy.localResearchDecision(
                listOf(field)+preview.filterNot { it.text=="Hebelprodukte" }+
                    launcher+duplicate,target,keyboardReady=true,
                resultOpened=false).kind)
        assertNotEquals(MorningReadPolicy.Kind.QUERY,
            MorningReadPolicy.localResearchDecision(
                listOf(field)+preview+
                    launcher.copy(parent=0)+duplicate,
                target,keyboardReady=true,resultOpened=false).kind)
    }

    @Test fun nestedDuplicateSearchEditTextsAreOneSafeGoldSearchNotAnOrder() {
        val target="DE000FD0S0G4"
        val outer=MorningReadPolicy.Node("Gold",id="search-input",
            editable=true,hint="Mit Namen, ISIN oder Symbol suchen")
        val inner=outer.copy(parent=0,focused=false)
        val preview=listOf(
            MorningReadPolicy.Node("Hebelprodukte",selected=true),
            MorningReadPolicy.Node("Top Ergebnisse"),
            MorningReadPolicy.Node("Order platzieren",clickable=true,
                row="Order platzieren"))
        val nested=listOf(outer,inner)+preview
        val focus=MorningReadPolicy.localResearchDecision(
            nested,target,keyboardReady=false,resultOpened=false)
        assertEquals(MorningReadPolicy.Kind.FOCUS,focus.kind)
        assertEquals(1,focus.index)
        val query=MorningReadPolicy.localResearchDecision(
            nested.mapIndexed { i,n -> if(i==1)n.copy(focused=true) else n },
            target,keyboardReady=true,resultOpened=false)
        assertEquals(MorningReadPolicy.Kind.QUERY,query.kind)
        assertEquals(1,query.index)
        // Sibling search nodes are never interchangeable or guessed.
        val siblings=listOf(outer,inner.copy(parent=-1))+preview
        val wait=MorningReadPolicy.localResearchDecision(
            siblings,target,keyboardReady=false,resultOpened=false)
        assertEquals(MorningReadPolicy.Kind.WAIT,wait.kind)
        assertEquals("GOLD_SEARCH_REBUILDING",wait.code)
        // Neither quantity inputs nor real confirmation pages are ignored.
        for(unsafe in listOf(
            MorningReadPolicy.Node("",editable=true,hint="Betrag"),
            MorningReadPolicy.Node("Limitpreis"),
            MorningReadPolicy.Node("Order bestätigen"),
            MorningReadPolicy.Node("",password=true)
        )){
            assertEquals(MorningReadPolicy.Kind.BLOCK,
                MorningReadPolicy.localResearchDecision(
                    nested+unsafe,target,keyboardReady=false,resultOpened=false).kind)
        }
    }

    @Test fun nineRowResearchOnSamsungReusesTheAlreadyWorkingGoldField() {
        val target="DE000FD0S0G4"
        val search=MorningReadPolicy.Node("Gold",id="bob:search_input",
            editable=true,enabled=true,focused=false,clickAction=true)
        val page=listOf(search,
            MorningReadPolicy.Node("Hebelprodukte",selected=true),
            MorningReadPolicy.Node("Top Ergebnisse"),
            MorningReadPolicy.Node("K",clickable=true),
            MorningReadPolicy.Node("V",clickable=true))
        assertEquals(MorningReadPolicy.Kind.FOCUS,
            MorningReadPolicy.localResearchDecision(page,target,
                keyboardReady=false,resultOpened=false).kind)
        assertEquals(MorningReadPolicy.Kind.QUERY,
            MorningReadPolicy.localResearchDecision(
                page.mapIndexed { i,n -> if(i==0)n.copy(focused=true) else n },
                target,keyboardReady=true,resultOpened=false).kind)
        assertEquals(MorningReadPolicy.Kind.BLOCK,
            MorningReadPolicy.localResearchDecision(page+
                MorningReadPolicy.Node("Order bestätigen"),target,
                keyboardReady=true,resultOpened=false).kind)
        assertEquals(MorningReadPolicy.Kind.BLOCK,
            MorningReadPolicy.localResearchDecision(page+
                MorningReadPolicy.Node("PIN",editable=true,password=true),target,
                keyboardReady=true,resultOpened=false).kind)
    }

    @Test fun headerOnlyAfterScrollingBackAllowsOnlyExactGoldSearchField() {
        val target="DE000FD0S0G4"
        val field=MorningReadPolicy.Node("Gold",id="search-input",
            editable=true,focused=false,hint="Mit Namen, ISIN oder Symbol suchen")
        val header=listOf(field,
            MorningReadPolicy.Node("Hebelprodukte",selected=true),
            MorningReadPolicy.Node("Top Ergebnisse"))
        // No currently visible product rows. They were safely captured
        // before Bob scrolled to the search header while OCR was pending.
        assertEquals(MorningReadPolicy.Kind.FOCUS,
            MorningReadPolicy.localResearchDecision(header,target,
                keyboardReady=false,resultOpened=false).kind)
        assertEquals(MorningReadPolicy.Kind.QUERY,
            MorningReadPolicy.localResearchDecision(
                header.mapIndexed { i,n -> if(i==0)n.copy(focused=true) else n },
                target,keyboardReady=true,resultOpened=false).kind)
        val withLauncher=header+MorningReadPolicy.Node("Order platzieren",
            clickable=true,clickAction=true)
        assertEquals(MorningReadPolicy.Kind.FOCUS,
            MorningReadPolicy.localResearchDecision(withLauncher,target,
                keyboardReady=false,resultOpened=false).kind)
        for(bad in listOf(
            MorningReadPolicy.Node("Order bestätigen"),
            MorningReadPolicy.Node("Limitpreis"),
            MorningReadPolicy.Node("Fingerabdruck",password=true),
            MorningReadPolicy.Node("Stückzahl",editable=true),
            MorningReadPolicy.Node("",sensitive=true))) {
            assertEquals(MorningReadPolicy.Kind.BLOCK,
                MorningReadPolicy.localResearchDecision(header+bad,target).kind)
        }
        assertNotEquals(MorningReadPolicy.Kind.QUERY,
            MorningReadPolicy.localResearchDecision(
                header.mapIndexed { i,n -> if(i==0)n.copy(id="",hint="") else n },
                target,keyboardReady=true,resultOpened=false).kind)
        assertNotEquals(MorningReadPolicy.Kind.QUERY,
            MorningReadPolicy.localResearchDecision(header.filterNot {
                it.text=="Hebelprodukte"
            },target,keyboardReady=true,resultOpened=false).kind)
        assertNotEquals(MorningReadPolicy.Kind.QUERY,
            MorningReadPolicy.localResearchDecision(header.filterNot {
                it.text=="Top Ergebnisse"
            }.mapIndexed { i,n ->
                if(i==1)n.copy(selected=false) else n
            },target,keyboardReady=true,resultOpened=false).kind)
    }

    @Test fun quarantinedResearchCanFocusGoldOnVerifiedPreviewOnly() {
        val preview=screenshotGoldTopResults()
        val target="DE000FD0S0G4"
        assertEquals(MorningReadPolicy.Kind.FOCUS,
            MorningReadPolicy.localResearchDecision(preview,target,
                keyboardReady=false,resultOpened=false).kind)
        val focused=preview.mapIndexed { i,n ->
            if(i==0)n.copy(focused=true) else n
        }
        assertEquals(MorningReadPolicy.Kind.QUERY,
            MorningReadPolicy.localResearchDecision(focused,target,
                keyboardReady=true,resultOpened=false).kind)
        val untrusted=preview+MorningReadPolicy.Node("Order bestätigen")
        assertEquals(MorningReadPolicy.Kind.BLOCK,
            MorningReadPolicy.localResearchDecision(untrusted,target).kind)
        assertEquals(MorningReadPolicy.Kind.BLOCK,
            MorningReadPolicy.localResearchDecision(preview+
                MorningReadPolicy.Node("Stückzahl",editable=true),target).kind)
        assertNotEquals(MorningReadPolicy.Kind.QUERY,
            MorningReadPolicy.localResearchDecision(
                preview.mapIndexed { i,n ->
                    if(i==0)n.copy(id="invalid-input",hint="") else n
                },target).kind)
        val generic=listOf(
            MorningReadPolicy.Node("Strukturierte Produkte"),
            MorningReadPolicy.Node("Hebelprodukte"),
            MorningReadPolicy.Node("Turbos"),
            MorningReadPolicy.Node("279.325 von 279.325 turbos verfügbar"))
        assertNotEquals(MorningReadPolicy.Kind.FOCUS,
            MorningReadPolicy.localResearchDecision(generic,target).kind)
        assertNotEquals(MorningReadPolicy.Kind.QUERY,
            MorningReadPolicy.localResearchDecision(generic,target).kind)
    }

    @Test fun goldPreviewIsReadDirectlyInsteadOfOpeningGenericTurbos() {
        val preview=screenshotGoldTopResults()
        // This exact Gold > Hebelprodukte > Top Ergebnisse context is
        // sufficient to enter the existing read-only capture/scroll path.
        // It does NOT certify ten rows or permit trading.
        assertTrue(MorningReadPolicy.preferGoldPreviewRead(preview))
        assertEquals(MorningReadPolicy.Kind.COLLECT,
            MorningReadPolicy.captureGoldList(preview,false).kind)
        val catalogue=listOf(
            MorningReadPolicy.Node("Strukturierte Produkte"),
            MorningReadPolicy.Node("Hebelprodukte",selected=true),
            MorningReadPolicy.Node("Turbos"),
            MorningReadPolicy.Node("279.325 von 279.325 turbos verfügbar"),
            MorningReadPolicy.Node("BNP GOLD Unlimited Short DE000BY2C3U0"))
        assertFalse(MorningReadPolicy.preferGoldPreviewRead(catalogue))
        for(unsafe in listOf(
            MorningReadPolicy.Node("Order bestätigen"),
            MorningReadPolicy.Node("",password=true),
            MorningReadPolicy.Node("",sensitive=true),
            MorningReadPolicy.Node("Stückzahl",editable=true))) {
            assertFalse(MorningReadPolicy.preferGoldPreviewRead(preview+unsafe))
        }
        assertFalse(MorningReadPolicy.preferGoldPreviewRead(
            preview.filterNot { it.text=="Top Ergebnisse" }))
        assertFalse(MorningReadPolicy.preferGoldPreviewRead(
            preview.mapIndexed { i,n ->
                if(i==0) n.copy(text="Silber") else n
            }))
    }

    @Test fun goldSearchOpensOnlyIsolatedFullLeverageResultsLink() {
        val view=screenshotGoldTopResults()
        assertEquals(2,MorningReadPolicy.fullGoldResultsLink(view))
        assertEquals(2,MorningReadPolicy.fullGoldResultsLink(
            view.mapIndexed { i,n -> if(i==2)n.copy(row="Alle Ergebnisse in Hebelprodukte ›") else n }))
        val full=view.filterIndexed { index, _ -> index!=2 && index!=3 }
        assertTrue(MorningReadPolicy.fullGoldResultsView(full))
        assertTrue(MorningReadPolicy.fullGoldResultsView(full.filterNot { it.editable }))
        assertFalse(MorningReadPolicy.fullGoldResultsView(view))
        // Some Samsung WebViews replace the tab with a non-clickable
        // full-catalog heading, after the isolated link opens.
        val heading=full.filterNot { it.text=="Hebelprodukte" }+
            MorningReadPolicy.Node("Alle Ergebnisse in Hebelprodukte")
        assertTrue(MorningReadPolicy.fullGoldResultsView(heading))
        assertEquals(MorningReadPolicy.Kind.COLLECT,
            MorningReadPolicy.captureGoldList(heading,true,fullPage=true).kind)
        assertEquals(MorningReadPolicy.Kind.COLLECT,
            MorningReadPolicy.captureGoldList(full,true).kind)
    }

    @Test fun samsungTextChevronReusesSameSafeLinkTapWithoutClickFlag() {
        val base=screenshotGoldTopResults()
        val textOnly=base.mapIndexed { i,n ->
            if(i==2) n.copy(clickable=false,row="Alle Ergebnisse in Hebelprodukte ›")
            else n
        }
        assertTrue(MorningReadPolicy.fullGoldResultsLinkVisible(textOnly))
        assertEquals(2,MorningReadPolicy.fullGoldResultsLink(textOnly))
        // Existing semantic gesture also supports an exact clickable wrapper
        // whose child owns the text and the chevron.
        val wrapper=base.mapIndexed { i,n -> if(i==2)
            n.copy(text="",row="Alle Ergebnisse in Hebelprodukte ›",
                clickable=true,clickAction=true)
            else n
        } + MorningReadPolicy.Node("Alle Ergebnisse in Hebelprodukte",parent=2)
        assertEquals(2,MorningReadPolicy.fullGoldResultsLink(wrapper))
        val noGestureProof=base.mapIndexed { i,n -> if(i==2)
            n.copy(clickable=false,clickAction=false)
            else n
        }
        assertTrue(MorningReadPolicy.fullGoldResultsLinkVisible(noGestureProof))
        // The real Samsung screen draws the arrow separately from the text.
        // Exact standalone text is already a valid measured gesture target.
        assertEquals(2,MorningReadPolicy.fullGoldResultsLink(noGestureProof))
        // No click metadata alone never permits a wrapper containing K/V.
        assertNull(MorningReadPolicy.fullGoldResultsLink(
            noGestureProof.mapIndexed { i,n -> if(i==2)
                n.copy(row="Alle Ergebnisse in Hebelprodukte\\nK\\nV") else n
            }))
        assertNull(MorningReadPolicy.fullGoldResultsLink(
            noGestureProof.mapIndexed { i,n -> if(i==2)
                n.copy(text="Alle Ergebnisse in Hebelprodukte Kauf") else n
            }))
        assertFalse(MorningReadPolicy.fullGoldResultsLinkVisible(
            base.filterNot { it.text=="Top Ergebnisse" }))
    }

    @Test fun exactGlobalOrderLauncherNeverBlocksIsolatedReadOnlyListLink() {
        val base=screenshotGoldTopResults()
        val launcher=MorningReadPolicy.Node("Order platzieren",clickable=true,
            row="Order platzieren")
        val safe=base+launcher
        assertEquals(2,MorningReadPolicy.fullGoldResultsLink(safe))
        for(unsafe in listOf("Order bestätigen","Orderart","Limitpreis",
                "Stückzahl","Fingerabdruck","Biometric")) {
            assertNull(MorningReadPolicy.fullGoldResultsLink(safe+
                MorningReadPolicy.Node(unsafe)))
        }
        assertNull(MorningReadPolicy.fullGoldResultsLink(safe+launcher))
        assertNull(MorningReadPolicy.fullGoldResultsLink(
            safe.mapIndexed { i,n -> if(i==2)n.copy(parent=7) else n }))
        assertNull(MorningReadPolicy.fullGoldResultsLink(
            safe.mapIndexed { i,n -> if(i==7)n.copy(parent=2) else n }))
        assertNull(MorningReadPolicy.fullGoldResultsLink(
            safe.mapIndexed { i,n -> if(i==7)n.copy(row="Order platzieren\\nK") else n }))
    }

    @Test fun fullListLinkNeverSelectsTradingCardOrUnverifiedScreen() {
        val base=screenshotGoldTopResults()
        val changes=listOf(
            base+base[2],
            base.mapIndexed { i,n -> if(i==2)n.copy(clickable=false,
                text="",row="Alle Ergebnisse in Hebelprodukte") else n },
            base.mapIndexed { i,n -> if(i==2)n.copy(row="Alle Ergebnisse in Hebelprodukte\\nK\\nV") else n },
            base.mapIndexed { i,n -> if(i==2)n.copy(text="SG Gold Turbo Unlimited Mini Call",row="Alle Ergebnisse in Hebelprodukte") else n },
            base.mapIndexed { i,n -> if(i==0)n.copy(text="Silber") else n },
            base.mapIndexed { i,n -> if(i==0)n.copy(hint="",id="invalid-input") else n },
            base.mapIndexed { i,n -> if(i==1)n.copy(text="Zertifikate") else n },
            base.mapIndexed { i,n -> if(i==3)n.copy(text="Andere Ergebnisse") else n },
            base+MorningReadPolicy.Node("Order bestätigen"),
            base+MorningReadPolicy.Node("",password=true),
            base+MorningReadPolicy.Node("",sensitive=true),
            base+MorningReadPolicy.Node("",editable=true,id="order-quantity"),
            base.mapIndexed { i,n -> if(i==2)n.copy(text="Alle Ergebnisse in Hebelprodukte Kauf") else n }
        )
        for ((i,nodes) in changes.withIndex())
            assertNull("Unsafe full-results link case $i",
                MorningReadPolicy.fullGoldResultsLink(nodes))
    }

    @Test fun screenshot278459UnfilteredTurbosNeverBecomesGoldListOrSearchRetry() {
        // Samsung screenshot 19.11, 20:23 CH: the large global count is
        // NOT a Gold filter, even though visible BNP rows highlight GOLD.
        val catalog=listOf(
            MorningReadPolicy.Node("Strukturierte Produkte"),
            MorningReadPolicy.Node("Hebelprodukte",selected=true),
            MorningReadPolicy.Node("Zertifikate"),
            MorningReadPolicy.Node("Turbos"),
            MorningReadPolicy.Node("278.459 von 278.459 turbos verfügbar"),
            MorningReadPolicy.Node("BNP GOLD Unlimited Short SL DE000BY2C3U0"))
        assertTrue(MorningReadPolicy.genericTurboDirectory(catalog))
        assertFalse(MorningReadPolicy.fullGoldResultsView(catalog))
        assertEquals(MorningReadPolicy.GenericTurboRecovery.RETURN_ONCE,
            MorningReadPolicy.genericTurboRecovery(catalog,true,false))
        // If Bob starts while DEGIRO is already parked here, the same one
        // guarded BACK is permitted. It is NOT a trade or search result.
        assertEquals(MorningReadPolicy.GenericTurboRecovery.RETURN_FROM_START,
            MorningReadPolicy.genericTurboRecovery(catalog,false,false))
        assertEquals(MorningReadPolicy.GenericTurboRecovery.RETURN_STUCK,
            MorningReadPolicy.genericTurboRecovery(catalog,true,true))
        assertEquals(MorningReadPolicy.GenericTurboRecovery.RETURN_STUCK,
            MorningReadPolicy.genericTurboRecovery(catalog,false,true))
        for(protected in listOf(
            MorningReadPolicy.Node("Order bestätigen"),
            MorningReadPolicy.Node("Stückzahl",editable=true),
            MorningReadPolicy.Node("",password=true),
            MorningReadPolicy.Node("Gold",editable=true,hint="Suche"),
            MorningReadPolicy.Node("",sensitive=true))) {
            assertEquals(MorningReadPolicy.GenericTurboRecovery.NOT_GENERIC,
                MorningReadPolicy.genericTurboRecovery(catalog+protected,true,false))
        }
        assertEquals(MorningReadPolicy.GenericTurboRecovery.NOT_GENERIC,
            MorningReadPolicy.genericTurboRecovery(
                catalog.filterNot { it.text=="Turbos" },true,false))
        assertEquals(MorningReadPolicy.GenericTurboRecovery.NOT_GENERIC,
            MorningReadPolicy.genericTurboRecovery(
                screenshotGoldTopResults(),true,false))
    }

    @Test fun genericTurbosDirectoryIsNeverAGoldProductList() {
        val generic=listOf(
            MorningReadPolicy.Node("Strukturierte Produkte",selected=true),
            MorningReadPolicy.Node("Hebelprodukte"),
            MorningReadPolicy.Node("Zertifikate"),
            MorningReadPolicy.Node("Turbos"),
            MorningReadPolicy.Node("286.133 von 286.133 turbos verfügbar"),
            MorningReadPolicy.Node("BNP GOLD Unlimited Short DE000BY2C3U0"))
        assertTrue(MorningReadPolicy.genericTurboDirectory(generic))
        assertFalse(MorningReadPolicy.fullGoldResultsView(generic))
        assertTrue(MorningReadPolicy.genericTurboDirectory(
            generic.filterNot { it.text=="Strukturierte Produkte" }))
        assertTrue(MorningReadPolicy.genericTurboDirectory(generic.map {
            if(it.text=="286.133 von 286.133 turbos verfügbar")
                it.copy(text="18.541 von 18.541 turbos verfügbar") else it
        }))
        assertFalse(MorningReadPolicy.genericTurboDirectory(generic+
            MorningReadPolicy.Node("Top Ergebnisse")))
        val safeLauncher=MorningReadPolicy.Node("Order platzieren",clickable=true,
            row="Order platzieren")
        assertTrue(MorningReadPolicy.genericTurboDirectory(generic+safeLauncher))
        assertFalse(MorningReadPolicy.genericTurboDirectory(generic+safeLauncher+safeLauncher))
        assertFalse(MorningReadPolicy.genericTurboDirectory(generic+
            safeLauncher.copy(row="Order platzieren\\nK\\nV")))
        assertFalse(MorningReadPolicy.genericTurboDirectory(generic+
            safeLauncher.copy(parent=5)))
        assertFalse(MorningReadPolicy.genericTurboDirectory(generic+
            MorningReadPolicy.Node("Order bestätigen")))
        assertFalse(MorningReadPolicy.genericTurboDirectory(generic+safeLauncher+
            MorningReadPolicy.Node("Orderart")))
        assertFalse(MorningReadPolicy.genericTurboDirectory(generic+
            MorningReadPolicy.Node("Gold",editable=true,hint="Suche")))
        assertFalse(MorningReadPolicy.genericTurboDirectory(generic.filterNot { it.text=="Turbos" }))
        assertFalse(MorningReadPolicy.genericTurboDirectory(screenshotGoldTopResults()))
        assertFalse(MorningReadPolicy.fullGoldResultsView(screenshotGoldTopResults()))
    }

    @Test fun noFullResultsProofOnSameTopResultsPageOrProtectedCatalog() {
        val view=screenshotGoldTopResults()
        val full=view.filterIndexed { index, _ -> index!=2 && index!=3 }
        assertFalse(MorningReadPolicy.fullGoldResultsView(full+
            MorningReadPolicy.Node("Top Ergebnisse")))
        assertFalse(MorningReadPolicy.fullGoldResultsView(full+
            MorningReadPolicy.Node("Order bestätigen")))
        assertFalse(MorningReadPolicy.fullGoldResultsView(full+
            MorningReadPolicy.Node("",password=true)))
        assertFalse(MorningReadPolicy.fullGoldResultsView(full.mapIndexed { i,n ->
            // Removing the link and Top Results shifts the product row to 2.
            if(i==2)n.copy(text="Unbekannt",row="Unbekannt") else n
        }))
    }



    @Test fun turboBackRestoresOnlyVerifiedMarketsSearchOrGoldTab() {
        val home=listOf(
            MorningReadPolicy.Node("Märkte"),
            MorningReadPolicy.Node("Nach Produkttyp durchsuchen"),
            MorningReadPolicy.Node("Mit Namen, ISIN oder Symbol suchen",
                clickable=true),
            MorningReadPolicy.Node("ETF Kernauswahl"),
            MorningReadPolicy.Node("ZULETZT"))
        assertTrue(MorningReadPolicy.safeGoldSearchRecovery(home))
        assertEquals(MorningReadPolicy.Kind.SEARCH,
            MorningReadPolicy.discoverGold(home).kind)

        val gold=listOf(
            MorningReadPolicy.Node("Gold",id="search-input",
                editable=true,focused=true,containsInput=false),
            MorningReadPolicy.Node("Hebelprodukte",clickable=true),
            MorningReadPolicy.Node("Alle",selected=true))
        assertTrue(MorningReadPolicy.safeGoldSearchRecovery(gold))
        assertEquals(MorningReadPolicy.Kind.CATEGORY,
            MorningReadPolicy.discoverGold(gold).kind)
        // Android can expose the exact standard placeholder as the editable
        // input text while its search overlay becomes visible after BACK.
        val prompt=listOf(MorningReadPolicy.Node(
            "Mit Namen, ISIN oder Symbol suchen",id="search-input",
            editable=true,focused=true))
        assertTrue(MorningReadPolicy.safeGoldSearchRecovery(prompt))
        assertEquals(MorningReadPolicy.Kind.QUERY,
            MorningReadPolicy.discoverGold(prompt).kind)

        // The existing scroll/capture reader still accepts genuine Gold
        // Top Ergebnisse as candidate rows, never as a 10/10 server receipt.
        val preview=screenshotGoldTopResults()
        assertEquals(MorningReadPolicy.Kind.COLLECT,
            MorningReadPolicy.captureGoldList(preview,false).kind)
        assertFalse(MorningReadPolicy.safeGoldSearchRecovery(preview))
        assertFalse(MorningReadPolicy.safeGoldSearchRecovery(
            home+MorningReadPolicy.Node("Top Ergebnisse")))
        assertFalse(MorningReadPolicy.safeGoldSearchRecovery(
            home+MorningReadPolicy.Node("Order bestätigen")))
        assertFalse(MorningReadPolicy.safeGoldSearchRecovery(
            home+MorningReadPolicy.Node("Stückzahl",editable=true)))
        assertFalse(MorningReadPolicy.safeGoldSearchRecovery(
            home+MorningReadPolicy.Node("",password=true)))
        assertFalse(MorningReadPolicy.safeGoldSearchRecovery(
            home.filterNot { it.text=="Mit Namen, ISIN oder Symbol suchen" }))
        val generic=listOf(
            MorningReadPolicy.Node("Strukturierte Produkte"),
            MorningReadPolicy.Node("Hebelprodukte"),
            MorningReadPolicy.Node("Turbos"),
            MorningReadPolicy.Node("286.133 von 286.133 turbos verfügbar"),
            MorningReadPolicy.Node("Märkte"),
            MorningReadPolicy.Node("Nach Produkttyp durchsuchen"))
        assertFalse(MorningReadPolicy.safeGoldSearchRecovery(generic))
    }

}
