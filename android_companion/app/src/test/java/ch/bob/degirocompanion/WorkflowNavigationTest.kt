package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class WorkflowNavigationTest {
    @Test fun emptyLargestCropCanBeFollowedByASecondSafeViewOfTheSameTab() {
        val tab = WorkflowNavigation.NavigationBox(0, 0, 160, 120)
        val excluded = WorkflowNavigation.NavigationBox(0, 0, 100, 46)
        val crops = WorkflowNavigation.clearFavoritesCrops(listOf(tab), excluded)
        val a = crops[0]
        val b = crops[1]
        assertFalse(a == b)
        assertTrue(tab.contains(a) && tab.contains(b))
        assertFalse(a.intersects(excluded) || b.intersects(excluded))
        val star = WorkflowNavigation.NavigationBox(114, 8, 146, 40)
        assertFalse(a.contains(star))
        assertTrue(b.contains(star))
        assertEquals(2, crops.size)
        assertTrue(WorkflowNavigation.clearFavoritesCrops(listOf(tab), tab).isEmpty())
    }

    @Test fun combinedMaskRetainsAThinSafeStripWithoutReadingTheObstruction() {
        val tab = WorkflowNavigation.NavigationBox(0, 0, 64, 64)
        val excluded = WorkflowNavigation.NavigationBox(0, 12, 25, 64)
        val parts = WorkflowNavigation.clearFavoritesCrops(listOf(tab), excluded)
        for (y in 0 until tab.height) for (x in 0 until tab.width) {
            val pixel = WorkflowNavigation.NavigationBox(x, y, x + 1, y + 1)
            assertEquals(!excluded.contains(pixel), parts.any { it.contains(pixel) })
        }
    }

    @Test fun twoOverlapsPreserveAFreeStripAcrossBothCroppingDecisions() {
        val tab = WorkflowNavigation.NavigationBox(0, 0, 142, 108)
        val left = WorkflowNavigation.NavigationBox(0, 0, 35, 25)
        val right = WorkflowNavigation.NavigationBox(92, 23, 142, 108)
        val star = WorkflowNavigation.NavigationBox(55, 18, 88, 51)
        val first = WorkflowNavigation.clearFavoritesCrops(listOf(tab), left)
        val result = WorkflowNavigation.clearFavoritesCrops(first, right)
        assertTrue(result.any { it.contains(star) })
        assertTrue(result.all { tab.contains(it) && !it.intersects(left) && !it.intersects(right) })
    }

    @Test fun captionAloneNeverAuthorizesATapAndOnlyAStarAboveItCanMatch() {
        assertFalse(WorkflowNavigation.starAboveCaption(-1, 6550, 100))
        assertFalse(WorkflowNavigation.starAboveCaption(6550, 6550, 100))
        assertFalse(WorkflowNavigation.starAboveCaption(7550, 6550, 100))
        assertFalse(WorkflowNavigation.starAboveCaption(3002, 6550, 100))
        assertTrue(WorkflowNavigation.starAboveCaption(3050, 6550, 100))
        assertTrue(WorkflowNavigation.starAboveCaption(3050, -1, 100))
    }

    @Test fun fullCaptionMustBeUniqueAndUnclipped() {
        val rows = listOf(0xf80000020000L,0xf8000002c000L,0xc0000000c000L,0xc1ecde7af71fL,
            0xc3ecde7af79fL,0xf82cb362ccd3L,0xf9ffb362cfd1L,0xc3f7b362cfd1L,
            0xc337b362cc11L,0xc3371362cc91L,0xc3f31e627791L,0xc1f30c627311L)
        val width = 128
        val pixels = IntArray(width * 80) { 0xff202e35.toInt() }
        fun draw(top: Int) {
            // Stretch to the measured word aspect ratio from the normalized mask.
            for (y in 0 until 12) for (x in 0 until 72) {
                if ((rows[y] and (1L shl (47 - x * 48 / 72))) != 0L)
                    pixels[(top + y) * width + 20 + x] = 0xffdddddd.toInt()
            }
        }
        draw(10)
        assertTrue(FavoritesCaption.locate(pixels, width, 80) >= 0)
        draw(50)
        assertEquals(-1, FavoritesCaption.locate(pixels, width, 80))
    }

    @Test fun footerCaptionRejectsBlankAndAndroidNavigationRing() {
        val width = 128
        val pixels = IntArray(width * 64) { 0xff202e35.toInt() }
        assertEquals(-1, FavoritesCaption.locate(pixels, width, 64))
        for (y in 0 until 64) for (x in 0 until width) {
            val radiusSquared = (x - 64) * (x - 64) + (y - 32) * (y - 32)
            if (radiusSquared in 180..240) pixels[y * width + x] = 0xffdddddd.toInt()
        }
        assertEquals(-1, FavoritesCaption.locate(pixels, width, 64))
    }

    @Test fun outlinedStarRequiresExactlyOneCompleteSymbol() {
        val rows = listOf(0x0180,0x0380,0x03c0,0x03c0,0x07c0,0xfe7e,0xfe7f,0x700e,
            0x381c,0x0c30,0x0c30,0x19b0,0x1fd8,0x1e78,0x3c38,0x1018)
        val pixels = IntArray(96 * 48) { 0xff202e35.toInt() }
        fun draw(offset: Int) {
            for (y in 0 until 32) for (x in 0 until 32)
                if ((rows[y / 2] and (0x8000 ushr (x / 2))) != 0)
                    pixels[(8 + y) * 96 + offset + x] = 0xffdddddd.toInt()
        }
        assertEquals(FavoritesStar.NO_LIGHT_PIXELS, FavoritesStar.locate(pixels, 96, 48))
        draw(8)
        assertTrue(FavoritesStar.locate(pixels, 96, 48) >= 0)
        val masked = pixels.copyOf()
        // Exclude one blank corner of the outline's bounding box. The two
        // surviving rectangles each cut a tip, their union retains the icon.
        for (y in 0 until 14) for (x in 0 until 14) masked[y * 96 + x] = 0
        assertTrue(FavoritesStar.locate(masked, 96, 48) >= 0)
        val center = FavoritesStar.locate(masked, 96, 48)
        masked[center] = 0
        assertTrue(FavoritesStar.locate(masked, 96, 48) < 0)
        draw(56)
        assertEquals(FavoritesStar.MULTIPLE_MATCHES, FavoritesStar.locate(pixels, 96, 48))
    }

    @Test fun samsungUpperStarMustEndAtVerifiedBandAndTapVisibleInk() {
        val rows = listOf(
            "..............####..............",
            "..............####..............",
            "..............####..............",
            ".............######.............",
            ".............######.............",
            ".............######.............",
            ".............######.............",
            "............########............",
            "............###..###............",
            "............###..###............",
            "...........####..####...........",
            "##############....##############",
            "##############....##############",
            "##############....##############",
            ".######..................######.",
            "..######................######..",
            "....#####..............#####....",
            ".....#####............#####.....",
            "......######........######......",
            "........####........####........",
            "........###..........###........",
            "........###..........###........",
            "........###....##....###........"
        )
        val width = 100
        val height = 60
        val dark = 0xff202a30.toInt()
        val pixels = IntArray(width * height) { dark }
        val band = 5 + rows.size
        for (y in band until band + 8) pixels.fill(0, y * width, (y + 1) * width)
        fun draw(left: Int) {
            rows.forEachIndexed { y, row -> row.forEachIndexed { x, c ->
                if (c == '#') pixels[(5 + y) * width + left + x] = -1
            } }
        }
        draw(10)
        val point = FavoritesStar.locate(pixels, width, height)
        assertTrue(point >= 0 && point / width < band)
        assertEquals(-1, pixels[point])
        val ordinaryClipping = pixels.map { if (it == 0) dark else it }.toIntArray()
        assertTrue(FavoritesStar.locate(ordinaryClipping, width, height) < 0)
        val cutSide = pixels.copyOf()
        for (y in 0 until band) cutSide[y * width + 20] = 0
        assertTrue(FavoritesStar.locate(cutSide, width, height) < 0)
        draw(55)
        assertEquals(FavoritesStar.MULTIPLE_MATCHES, FavoritesStar.locate(pixels, width, height))
    }

    @Test fun ocrFragmentsMustSpellOneExactTabWithinOneLine() {
        assertEquals(1, WorkflowNavigation.ocrTabFragmentCount(listOf("Favo", "riten")))
        assertEquals(1, WorkflowNavigation.ocrTabFragmentCount(listOf("Watch", "list")))
        assertEquals(0, WorkflowNavigation.ocrTabFragmentCount(listOf("Favo", "riten", "kaufen")))
        assertEquals(0, WorkflowNavigation.ocrTabFragmentCount(listOf("Favo")))
        assertEquals(2, WorkflowNavigation.ocrTabFragmentCount(listOf("Favoriten", "Favorites")))
    }

    @Test fun explicitSelectionRequiresEligibleFirstAttemptAndAndroidSupport() {
        val cycle = FavoritesRetryCycle()
        for (eligible in listOf(false, true)) for (supports in listOf(false, true)) {
            assertEquals(if (eligible && supports) FavoritesRetryCycle.Method.SELECT else FavoritesRetryCycle.Method.OBSERVE,
                cycle.firstMethod(eligible, supports, true))
            assertEquals(FavoritesRetryCycle.Method.OBSERVE, cycle.firstMethod(eligible, supports, false))
        }
    }

    private val step = WorkflowStep(WorkflowAction.CLICK,"Favoriten",selectsTab=true)
    private val frame = WorkflowFrame("org.bob.fixture",1,listOf(WorkflowNode("Favoriten","tab",false,true)))
    @Test fun postClickEvidenceSeparatesWindowSelectionAndDestination() {
        val baseline=WorkflowFrame(WorkflowAppRoute.DEGIRO,1,
            listOf(WorkflowNode("Favoriten","tab",false,true)))
        assertEquals(setOf("POST_CLICK_ROOT_MISSING"),
            WorkflowNavigation.postClickEvidence(step,baseline,null))
        assertEquals(setOf("POST_CLICK_WINDOW_SAME","POST_CLICK_TARGET_UNSELECTED","POST_CLICK_DESTINATION_MISSING"),
            WorkflowNavigation.postClickEvidence(step,baseline,baseline))
        val selected=baseline.copy(nodes=listOf(WorkflowNode("Favoriten","tab",false,true,selected=true)))
        assertEquals(setOf("POST_CLICK_WINDOW_CHANGED","POST_CLICK_TARGET_SELECTED","POST_CLICK_DESTINATION_MISSING"),
            WorkflowNavigation.postClickEvidence(step,baseline,selected.copy(window=2)))
        val destination=baseline.copy(nodes=baseline.nodes+listOf(
            WorkflowNode("Favoriten","heading",false,false), WorkflowNode("Märkte","",false,false),
            WorkflowNode("Portfolio","",false,false), WorkflowNode("Produkt suchen","",false,false)))
        assertEquals(setOf("POST_CLICK_WINDOW_SAME","POST_CLICK_TARGET_UNSELECTED","POST_CLICK_DESTINATION_VISIBLE"),
            WorkflowNavigation.postClickEvidence(step,baseline,destination))
        assertEquals(setOf("POST_CLICK_APP_CHANGED","POST_CLICK_WINDOW_CHANGED"),
            WorkflowNavigation.postClickEvidence(step,baseline,WorkflowFrame("org.other",2,emptyList())))
    }
    @Test fun stableFavoritesHeaderAndFooterVerifyOneTapFromMarketsWithoutSelectedFlag() {
        val tab = WorkflowNode("Favoriten", "", false, true)
        val market = WorkflowFrame(WorkflowAppRoute.DEGIRO, 1, listOf(tab) +
            listOf("Märkte", "Portfolio", "News", "Terminkalender", "Indizes", "Mit Namen, ISIN oder Symbol suchen")
                .map { WorkflowNode(it, "", false, false) })
        val page = market.copy(nodes = market.nodes.take(3) + tab)
        val window = WorkflowNavigation.NavigationBox(0, 0, 600, 1000)
        val footer = listOf(120, 0, 360).map { WorkflowNavigation.NavigationBox(it, 900, it + 120, 980) }
        val heading = WorkflowNavigation.NavigationBox(30, 75, 200, 125)
        assertFalse(WorkflowNavigation.favoritesPageLayout(page, window, footer + footer[0]))
        assertFalse(WorkflowNavigation.favoritesPageLayout(page.copy(app = "other"), window, footer + heading))
        val layout = WorkflowNavigation.favoritesPageLayout(page, window, footer + heading)
        assertTrue(layout)
        val visible = page.copy(favoritesPageLayout = layout)
        val run = WorkflowRun(market.app, listOf(step), 0, requireTabClick = true, verifyFavoritesView = true)
        var taps = 0
        run.tick(market, 1, true) { _, _ -> taps++; true }
        for ((i, reading) in listOf(visible, market, visible, visible.copy(window=2)).withIndex()) {
            run.tick(reading, 500L * (i + 1), true) { _, _ -> error("Unexpected retry") }
            assertFalse(run.confirmedTabClick)
        }
        run.tick(visible.copy(window=2), 2500, true) { _, _ -> error("Unexpected retry") }
        assertTrue(run.confirmedTabClick)
        assertEquals(1, taps)
    }

    @Test fun developerTestRequiresSelectedTabAndDestinationTogetherAfterClick() {
        val baseline = frame.copy(app = WorkflowAppRoute.DEGIRO)
        val selected = baseline.nodes.single().copy(selected = true)
        val body = listOf("Favoriten", "Märkte", "Portfolio", "Produkt suchen").map {
            WorkflowNode(it, "", false, false)
        }
        val run = WorkflowRun(baseline.app, listOf(step), 0, requireTabClick = true, verifyFavoritesView = true)
        var taps = 0
        run.tick(baseline, 1, true) { _, _ -> taps++; true }
        run.tick(baseline.copy(nodes = listOf(selected)), 2, true) { _, _ -> error("Unexpected retry") }
        assertFalse(run.confirmedTabClick)
        run.tick(baseline.copy(nodes = baseline.nodes + body), 3, true) { _, _ -> error("Unexpected retry") }
        assertFalse(run.confirmedTabClick)
        run.tick(baseline.copy(nodes = listOf(selected) + body), 4, true) { _, _ -> error("Unexpected retry") }
        assertTrue(run.confirmedTabClick)
        assertEquals(1, taps)
    }

    @Test fun actionContextEvidenceSeparatesMissingRootTargetAndChangedContext() {
        val app=WorkflowAppRoute.DEGIRO
        assertEquals(emptySet<String>(),WorkflowNavigation.actionContextEvidence(true,true,app,1,app,1))
        assertEquals(setOf("ACTION_TARGET_MISSING","ACTION_ROOT_MISSING"),
            WorkflowNavigation.actionContextEvidence(false,false,app,1,null,null))
        assertEquals(setOf("ACTION_APP_CHANGED","ACTION_WINDOW_CHANGED"),
            WorkflowNavigation.actionContextEvidence(true,true,app,1,"org.other.app",2))
        assertEquals(setOf("ACTION_WINDOW_CHANGED"),
            WorkflowNavigation.actionContextEvidence(true,true,app,1,app,2))
    }
    @Test fun staleFavoritesWindowOnlyDefersAnAuthorizedSameAppSemanticTest() {
        val market=frame.copy(app=WorkflowAppRoute.DEGIRO)
        assertTrue(WorkflowNavigation.staleFavoritesWindow(true,true,market,market.app,2))
        assertFalse(WorkflowNavigation.staleFavoritesWindow(false,true,market,market.app,2))
        assertFalse(WorkflowNavigation.staleFavoritesWindow(true,false,market,market.app,2))
        assertFalse(WorkflowNavigation.staleFavoritesWindow(true,true,market,market.app,1))
        assertFalse(WorkflowNavigation.staleFavoritesWindow(true,true,market,null,null))
        assertFalse(WorkflowNavigation.staleFavoritesWindow(true,true,market,"org.other.app",2))
        assertFalse(WorkflowNavigation.staleFavoritesWindow(true,true,frame,frame.app,2))
    }
    @Test fun visualRetryRequiresRepeatedFailureAndUnambiguousPassiveMarket() {
        val market = WorkflowFrame(WorkflowAppRoute.DEGIRO, 1,
            listOf("Märkte","News","Terminkalender","Indizes","Mit Namen, ISIN oder Symbol suchen",
                "Portfolio","Orders","Favoriten").map { WorkflowNode(it,"",false,true) })
        assertFalse(WorkflowNavigation.canRetryVisually(market,0,0))
        assertTrue(WorkflowNavigation.canRetryVisually(market,1,0))
        assertTrue(WorkflowNavigation.canRetryVisually(market,2,0))
        assertFalse(WorkflowNavigation.canRetryVisually(market,2,3))
        assertFalse(WorkflowNavigation.canRetryVisually(market.copy(app="org.example.app"),2,0))
        for (extra in listOf(
            WorkflowNode("Favoriten","other",false,true),
            WorkflowNode("Order bestätigen","order",false,true),
            WorkflowNode("PIN","pin",true,false,password=true),
            WorkflowNode("Betrag","amount",true,false),
            WorkflowNode("Produkt suchen","search",false,false),
            WorkflowNode("Biometric","verify",false,false))) {
            assertFalse(WorkflowNavigation.canRetryVisually(market.copy(nodes=market.nodes+extra),2,0))
        }
        assertFalse(WorkflowNavigation.canRetryVisually(market.copy(nodes=market.nodes.map {
            if (WorkflowNavigation.isTab(it.label)) it.copy(selected=true) else it
        }),2,0))
    }

    @Test fun visualRetryUsesTheSameResolvedContainerAsSemanticClick() {
        val raw = WorkflowFrame(WorkflowAppRoute.DEGIRO, 1,
            listOf("Märkte","News","Terminkalender","Indizes","Mit Namen, ISIN oder Symbol suchen",
                "Portfolio","Orders").map { WorkflowNode(it,"",false,true) } +
                listOf(WorkflowNode("","tab",false,true), WorkflowNode("Favoriten","caption",false,false)))
        fun resolve(f: WorkflowFrame) = WorkflowNavigation.favoritesFrame(f) { i ->
            if (i == 7) listOf(8) else emptyList()
        }
        val resolved = resolve(raw)
        assertEquals(7, LocalWorkflow.target(step,resolved))
        assertEquals("VISUAL_TARGET_AMBIGUOUS", WorkflowNavigation.visualRetryBlock(raw,raw,2,0))
        assertNull(WorkflowNavigation.visualRetryBlock(raw,resolved,2,0))
        assertEquals("VISUAL_TOO_EARLY", WorkflowNavigation.visualRetryBlock(raw,resolved,0,0))
        assertEquals("VISUAL_LIMIT", WorkflowNavigation.visualRetryBlock(raw,resolved,2,3))
        val withOrder = raw.copy(nodes=raw.nodes+WorkflowNode("Order bestätigen","order",false,true))
        assertEquals("VISUAL_FORM_BLOCK", WorkflowNavigation.visualRetryBlock(withOrder,resolve(withOrder),2,0))
        val withPassword = raw.copy(nodes=raw.nodes+WorkflowNode("","password",true,false,password=true))
        assertEquals("VISUAL_PROTECTED", WorkflowNavigation.visualRetryBlock(withPassword,resolve(withPassword),2,0))
        val withEditor = raw.copy(nodes=raw.nodes+WorkflowNode("Betrag","editor",true,false))
        assertEquals("VISUAL_INPUT_BLOCK", WorkflowNavigation.visualRetryBlock(withEditor,resolve(withEditor),2,0))
        assertEquals("VISUAL_CONTEXT", WorkflowNavigation.visualRetryBlock(raw,resolved.copy(window=2),2,0))
    }

    @Test fun marketContextDistinguishesOrdinaryControlsFromFormsAndUnknownEditors() {
        val market = WorkflowFrame(WorkflowAppRoute.DEGIRO,1,
            listOf("Märkte","News","Terminkalender","Indizes","Mit Namen, ISIN oder Symbol suchen",
                "Portfolio","Favoriten","Nach Produkttyp durchsuchen","Zuletzt").map { WorkflowNode(it,"",false,true) })
        val ordinary = market.copy(nodes=market.nodes+listOf(
            WorkflowNode("Alle löschen","recent",false,true),
            WorkflowNode("Order platzieren","launcher",false,true),
            WorkflowNode("Kaufen","caption",false,false)))
        assertNull(WorkflowNavigation.visualRetryBlock(ordinary,WorkflowNavigation.favoritesFrame(ordinary),2,0))
        val search = ordinary.copy(nodes=ordinary.nodes.map {
            if(it.label=="Mit Namen, ISIN oder Symbol suchen") it.copy(editable=true,inputValue="") else it
        })
        assertNull(WorkflowNavigation.marketVisualBlock(search))
        assertEquals("VISUAL_INPUT_BLOCK",WorkflowNavigation.marketVisualBlock(search.copy(nodes=search.nodes.map {
            if(it.editable) it.copy(inputValue="entered") else it
        })))
        for (label in listOf("Order bestätigen","Limitpreis","Stückzahl","Passwort","Login")) {
            assertEquals("VISUAL_FORM_BLOCK",WorkflowNavigation.marketVisualBlock(ordinary.copy(nodes=ordinary.nodes+
                WorkflowNode(label,"",false,true))))
        }
        assertEquals("VISUAL_ACTION_BLOCK",WorkflowNavigation.marketVisualBlock(ordinary.copy(nodes=ordinary.nodes+
            WorkflowNode("Verkaufen","",false,true))))
        assertEquals("VISUAL_LABEL_BLOCK",WorkflowNavigation.marketVisualBlock(ordinary.copy(nodes=ordinary.nodes+
            WorkflowNode("Unbekannte Order-Beschreibung","",false,false))))
        assertEquals("VISUAL_ACTION_BLOCK",WorkflowNavigation.marketVisualBlock(ordinary.copy(nodes=ordinary.nodes+
            WorkflowNode("Order platzieren","second",false,true))))
    }

    @Test fun spatialContextSeparatesKnownMarketActionsWithoutAuthorizingThem() {
        val market = WorkflowFrame(WorkflowAppRoute.DEGIRO,1,
            listOf("Märkte","News","Terminkalender","Indizes","Mit Namen, ISIN oder Symbol suchen",
                "Portfolio","Favoriten").map { WorkflowNode(it,"",false,true) })
        val window=WorkflowNavigation.NavigationBox(0,0,800,1600)
        val outside=WorkflowNavigation.NavigationBox(30,400,240,500)
        val overlap=WorkflowNavigation.NavigationBox(30,1150,240,1300)
        val bad=WorkflowNavigation.NavigationBox(0,0,0,0)
        fun region(box:WorkflowNavigation.NavigationBox,focused:Boolean=false)=WorkflowNavigation.navigationRegion(window,box,focused)
        assertEquals(WorkflowNavigation.Region.OUTSIDE,region(outside))
        assertEquals(WorkflowNavigation.Region.OVERLAP,region(overlap))
        assertEquals(WorkflowNavigation.Region.UNKNOWN,region(bad))
        assertEquals(WorkflowNavigation.Region.UNKNOWN,region(outside,true))
        for (label in listOf("Kaufen","Verkaufen","Order platzieren","Alle löschen")) {
            val raw=market.copy(nodes=market.nodes+WorkflowNode(label,"action",false,true))
            val resolved=WorkflowNavigation.favoritesFrame(raw)
            val idx=raw.nodes.lastIndex
            assertEquals("VISUAL_ACTION_BLOCK",WorkflowNavigation.visualRetryBlock(raw,resolved,2,0))
            assertEquals("VISUAL_ACTION_BLOCK",WorkflowNavigation.visualRetryBlock(raw,resolved,2,0) {
                if(it==idx) region(overlap) else WorkflowNavigation.Region.UNKNOWN
            })
            assertNull(WorkflowNavigation.visualRetryBlock(raw,resolved,2,0) {
                if(it==idx) region(outside) else WorkflowNavigation.Region.UNKNOWN
            })
            assertFalse(resolved.nodes[idx].clickable)
            assertEquals(6,LocalWorkflow.target(step,resolved))
            val evidence=WorkflowNavigation.actionEvidence(raw,includeAllowed=true) { region(outside) }
            assertTrue(evidence.contains("VISUAL_ACTION_REGION_OUTSIDE"))
            assertTrue(evidence.any { it in setOf("VISUAL_ACTION_TRADE","VISUAL_ACTION_LAUNCHER","VISUAL_ACTION_CLEAR") })
        }
        for (label in listOf("Order bestätigen","Login","Stückzahl","Unbekannte Order-Aktion","Bezahlen")) {
            val raw=market.copy(nodes=market.nodes+WorkflowNode(label,"action",false,true))
            assertNotNull(WorkflowNavigation.marketVisualBlock(raw) { region(outside) })
        }
        val duplicate=market.copy(nodes=market.nodes+List(2){ WorkflowNode("Order platzieren","",false,true) })
        assertEquals("VISUAL_ACTION_BLOCK",WorkflowNavigation.marketVisualBlock(duplicate) { region(outside) })
    }

    @Test fun focusedVisualDistinguishesBroadStripFromActualTargetOverlap() {
        val raw=WorkflowFrame(WorkflowAppRoute.DEGIRO,1,
            listOf("Märkte","News","Terminkalender","Indizes","Mit Namen, ISIN oder Symbol suchen",
                "Portfolio","Favoriten","Order platzieren").map { WorkflowNode(it,"",false,true) })
        fun box(l:Int,t:Int,r:Int,b:Int)=WorkflowNavigation.NavigationBox(l,t,r,b)
        val window=box(0,0,800,1600)
        val boxes=listOf(box(15,1450,150,1550),box(0,100,120,160),box(130,100,240,160),
            box(0,200,120,260),box(0,280,400,330),box(470,1450,600,1550),
            box(170,1450,310,1550),box(650,1220,790,1400))
        fun check(f:WorkflowFrame=raw,b:List<WorkflowNavigation.NavigationBox> = boxes,
            focused:Set<Int> = emptySet())=WorkflowNavigation.focusedVisualCheck(f,
                WorkflowNavigation.favoritesFrame(f),window,b,focused)
        val broad=WorkflowNavigation.visualRetryBlock(raw,WorkflowNavigation.favoritesFrame(raw),2,0) {
            WorkflowNavigation.navigationRegion(window,boxes[it],false)
        }
        assertEquals("VISUAL_ACTION_BLOCK",broad)
        val proof=check()
        assertEquals("FOCUSED_VISUAL_READY",proof.code)
        assertEquals(boxes[6],proof.plan?.target)
        assertEquals(6,proof.plan?.targetIndex)
        assertEquals("FOCUSED_VISUAL_TARGET_OVERLAP",check(b=boxes.toMutableList().apply {
            this[7]=box(200,1400,350,1510)
        }).code)
        assertEquals("FOCUSED_VISUAL_GEOMETRY",check(b=boxes.toMutableList().apply {
            this[6]=box(170,1000,310,1100)
        }).code)
        assertEquals("FOCUSED_VISUAL_ANCHORS",check(b=boxes.toMutableList().apply {
            this[5]=box(470,400,600,500)
        }).code)
        assertNull(check(focused=setOf(7)).plan)
        for (label in listOf("Order bestätigen","Login","Stückzahl","Unbekannte Order-Aktion","Favoriten","Order platzieren")) {
            val f=raw.copy(nodes=raw.nodes+WorkflowNode(label,"",false,true))
            assertNull(check(f,boxes+box(400,500,440,540)).plan)
        }
        val overlap=raw.copy(nodes=raw.nodes+WorkflowNode("Andere Aktion","",false,true))
        assertEquals("FOCUSED_VISUAL_COMPETING_CONTROL",check(overlap,boxes+box(200,1450,260,1500)).code)
    }

    @Test fun neighborAnchorRequiresProvenParentageForDifferentCaptionBounds() {
        val base=WorkflowFrame(WorkflowAppRoute.DEGIRO,1,
            listOf("Märkte","News","Terminkalender","Indizes","Mit Namen, ISIN oder Symbol suchen",
                "Portfolio","Favoriten","Order platzieren").map { WorkflowNode(it,"",false,true) })
        fun box(l:Int,t:Int,r:Int,b:Int)=WorkflowNavigation.NavigationBox(l,t,r,b)
        val window=box(0,0,800,1600)
        val raw=base.copy(nodes=base.nodes+WorkflowNode("Portfolio","caption",false,false))
        val boxes=listOf(box(15,1450,150,1550),box(0,100,120,160),box(130,100,240,160),
            box(0,200,120,260),box(0,280,400,330),box(470,1450,600,1550),
            box(170,1450,310,1550),box(650,1220,790,1400),box(485,1510,585,1540))
        val links=raw.nodes.indices.map { WorkflowNavigation.NodeStructure(if(it==8) 5 else -1,false) }
        fun check(f:WorkflowFrame=raw,b:List<WorkflowNavigation.NavigationBox> = boxes,
            structure:List<WorkflowNavigation.NodeStructure> = links) =
            WorkflowNavigation.focusedVisualCheck(f,WorkflowNavigation.favoritesFrame(f),window,b,emptySet(),structure)
        val nested=check()
        assertEquals(boxes[5],nested.plan?.portfolio)
        assertTrue("FOCUSED_ANCHOR_NESTED" in nested.evidence)
        val unknown=check(structure=emptyList())
        assertNull(unknown.plan)
        assertTrue("FOCUSED_ANCHOR_RIGHT_AMBIGUOUS" in unknown.evidence)
        assertNull(check(f=raw.copy(nodes=raw.nodes.mapIndexed { i,n -> if(i==8)n.copy(clickable=true) else n })).plan)
        val separate=check(b=boxes.toMutableList().apply { this[8]=box(620,1450,690,1540) })
        assertNull(separate.plan)
        assertTrue("FOCUSED_ANCHOR_RIGHT_AMBIGUOUS" in separate.evidence)
        val missing=check(b=boxes.toMutableList().apply { this[5]=box(470,400,600,500);this[8]=box(480,450,590,480) })
        assertNull(missing.plan)
        assertTrue("FOCUSED_ANCHOR_RIGHT_MISSING" in missing.evidence)
        val leftMissing=check(b=boxes.toMutableList().apply { this[0]=box(15,400,150,500) })
        assertNull(leftMissing.plan)
        assertTrue("FOCUSED_ANCHOR_LEFT_MISSING" in leftMissing.evidence)
        assertNull(check(b=boxes.toMutableList().apply { this[7]=box(200,1400,350,1510) }).plan)
    }

    @Test fun structuralContainersAndAdjacentTabsDoNotBecomeCompetingActions() {
        val base=WorkflowFrame(WorkflowAppRoute.DEGIRO,1,
            listOf("Märkte","News","Terminkalender","Indizes","Mit Namen, ISIN oder Symbol suchen",
                "Portfolio","Favoriten","Order platzieren").map { WorkflowNode(it,"",false,true) })
        fun box(l:Int,t:Int,r:Int,b:Int)=WorkflowNavigation.NavigationBox(l,t,r,b)
        val window=box(0,0,800,1600)
        val boxes=listOf(box(15,1450,170,1550),box(0,100,120,160),box(130,100,240,160),
            box(0,200,120,260),box(0,280,400,330),box(310,1450,600,1550),
            box(170,1450,310,1550),box(650,1220,790,1400),box(0,1440,800,1570),box(190,1470,290,1500))
        val raw=base.copy(nodes=base.nodes+listOf(WorkflowNode("","layout",false,true),
            WorkflowNode("","childLayout",false,true)))
        val structure=raw.nodes.indices.map { i ->
            WorkflowNavigation.NodeStructure(when(i){6->8;9->6;else->-1},i==8||i==9)
        }
        fun check(f:WorkflowFrame=raw,links:List<WorkflowNavigation.NodeStructure> = structure,
            bounds:List<WorkflowNavigation.NavigationBox> = boxes,focus:Set<Int> = emptySet()) =
            WorkflowNavigation.focusedVisualCheck(f,WorkflowNavigation.favoritesFrame(f),window,bounds,focus,links)
        val allowed=check()
        assertNotNull(allowed.plan)
        assertEquals(setOf("FOCUSED_ADJACENT_ALLOWED","FOCUSED_LAYOUT_ALLOWED"),allowed.evidence)
        assertEquals(listOf(8,9),allowed.plan!!.layoutProof.map { it.first })
        val activeParent=check(links=structure.mapIndexed { i,n -> if(i==8)n.copy(layoutOnly=false) else n })
        assertNull(activeParent.plan)
        assertTrue("FOCUSED_BLOCK_ANCESTOR" in activeParent.evidence)
        val activeChild=check(links=structure.mapIndexed { i,n -> if(i==9)n.copy(layoutOnly=false) else n })
        assertNull(activeChild.plan)
        assertTrue("FOCUSED_BLOCK_DESCENDANT" in activeChild.evidence)
        val unrelated=check(links=structure.mapIndexed { i,n -> if(i==6)n.copy(parent=-1) else n })
        assertNull(unrelated.plan)
        assertTrue("FOCUSED_BLOCK_OTHER" in unrelated.evidence)
        assertNull(check(focus=setOf(8)).plan)
        assertNull(check(f=raw.copy(nodes=raw.nodes.mapIndexed { i,n -> if(i==8)n.copy(label="Andere Aktion") else n })).plan)
        assertNull(check(bounds=boxes.toMutableList().apply { this[8]=box(0,0,0,0) }).plan)
        val overlapping=check(bounds=boxes.toMutableList().apply { this[5]=box(300,1450,600,1550) })
        assertNull(overlapping.plan)
        // Keep both disjoint anchors intact; the extra partial overlap must
        // reach recordBlock, rather than fail the earlier anchor proof.
        for ((label,expected) in listOf(
            "Portfolio" to "FOCUSED_PARTIAL_CLICK_NEIGHBOR",
            "Andere Aktion" to "FOCUSED_PARTIAL_CLICK_OTHER_NAMED",
            "" to "FOCUSED_PARTIAL_CLICK_UNNAMED")) {
            val extra=raw.copy(nodes=raw.nodes+WorkflowNode(label,"overlap",false,true))
            val correlated=check(f=extra,bounds=boxes+box(300,1450,340,1550),
                links=structure+WorkflowNavigation.NodeStructure(-1,false,clickAction=true))
            if (label=="Andere Aktion") {
                assertEquals(box(170,1450,296,1550),correlated.plan?.target)
                assertTrue("FOCUSED_CLEAR_CROP" in correlated.evidence)
                val covered=check(f=extra,bounds=boxes+boxes[6],
                    links=structure+WorkflowNavigation.NodeStructure(-1,false,clickAction=true))
                assertNull(covered.plan)
                val twice=extra.copy(nodes=extra.nodes+WorkflowNode("Weitere Aktion","",false,true))
                val both=check(f=twice,bounds=boxes+listOf(box(300,1450,340,1550),box(150,1450,180,1550)),
                    links=structure+List(2) { WorkflowNavigation.NodeStructure(-1,false,clickAction=true) })
                assertEquals(box(184,1450,296,1550),both.plan?.target)
                continue
            }
            assertNull(correlated.plan)
            assertEquals("FOCUSED_VISUAL_COMPETING_CONTROL",correlated.code)
            assertEquals(setOf(expected),correlated.evidence.filter { it.startsWith("FOCUSED_PARTIAL_CLICK_") }.toSet())
        }
        val launcherOverlap=check(bounds=boxes.toMutableList().apply { this[7]=box(300,1450,420,1550) },
            links=structure.mapIndexed { i,n -> if(i==7)n.copy(clickAction=true) else n })
        assertNull(launcherOverlap.plan)
        assertEquals("FOCUSED_VISUAL_TARGET_OVERLAP",launcherOverlap.code)
        assertTrue("FOCUSED_PARTIAL_CLICK_LAUNCHER" in launcherOverlap.evidence)
        val clipped=check(bounds=boxes.toMutableList().apply { this[1]=box(-20,100,120,160) })
        assertNotNull(clipped.plan)
        assertTrue("FOCUSED_DISJOINT_CLIPPED" in clipped.evidence)
        val invalid=check(bounds=boxes.toMutableList().apply { this[1]=box(0,0,0,0) })
        assertNull(invalid.plan)
        assertTrue("FOCUSED_BLOCK_UNKNOWN_BOUNDS" in invalid.evidence)
        val clippedOverlap=check(bounds=boxes.toMutableList().apply { this[1]=box(-20,1440,400,1600) })
        assertNull(clippedOverlap.plan)
        val multiple=check(links=structure.mapIndexed { i,n -> when(i) {
            8 -> n.copy(layoutOnly=false,kind=WorkflowNavigation.BlockKind.LAYOUT,clickAction=true)
            9 -> n.copy(parent=WorkflowTree.UNKNOWN_PARENT,layoutOnly=false,kind=WorkflowNavigation.BlockKind.WEB,clickAction=false)
            else -> n
        } })
        assertNull(multiple.plan)
        assertTrue(multiple.evidence.containsAll(setOf("FOCUSED_MULTIPLE_BLOCKERS",
            "FOCUSED_BLOCK_ANCESTOR","FOCUSED_BLOCK_OTHER","FOCUSED_BLOCK_KIND_LAYOUT",
            "FOCUSED_BLOCK_KIND_WEB","FOCUSED_BLOCK_HAS_CLICK","FOCUSED_BLOCK_NO_CLICK",
            "FOCUSED_BLOCK_PARENT_UNKNOWN","FOCUSED_BLOCK_UNNAMED",
            "FOCUSED_BLOCK_COVERS_TARGET","FOCUSED_BLOCK_PARTIAL_TARGET")))
        // An explicit click capability is competing even if Android's
        // separate clickable flag is missing or contradictory.
        val contradictory=check(f=raw.copy(nodes=raw.nodes.mapIndexed { i,n ->
            if(i==9)n.copy(clickable=false) else n
        }),links=structure.mapIndexed { i,n -> if(i==9)n.copy(clickAction=true) else n })
        assertNull(contradictory.plan)
        assertTrue("FOCUSED_BLOCK_HAS_CLICK" in contradictory.evidence)
    }

    @Test fun isolatedTapMethodsAreDistinctAndRemainInProvenTarget() {
        fun box(l:Int,t:Int,r:Int,b:Int)=WorkflowNavigation.NavigationBox(l,t,r,b)
        val target=box(170,1450,310,1550)
        val plan=WorkflowNavigation.FocusedPlan(1,6,target,box(650,1220,790,1400),
            box(15,1450,150,1550),box(470,1450,600,1550))
        val word=box(190,1520,290,1544)
        val points=WorkflowNavigation.focusedTapPoints(plan,word)
        assertEquals(listOf(WorkflowNavigation.TapMethod.LABEL,WorkflowNavigation.TapMethod.CENTER,
            WorkflowNavigation.TapMethod.UPPER_INTERIOR),points.map { it.method })
        assertEquals(3,points.map { it.x to it.y }.distinct().size)
        assertTrue(points.all { it.x in target.left until target.right && it.y in target.top until target.bottom })
        val tried=mutableSetOf<WorkflowNavigation.TapMethod>()
        repeat(3) {
            val next=WorkflowNavigation.focusedTapPoints(plan,word).firstOrNull { it.method !in tried }
            assertNotNull(next)
            tried.add(next!!.method)
        }
        assertNull(WorkflowNavigation.focusedTapPoints(plan,word).firstOrNull { it.method !in tried })
        assertTrue(WorkflowNavigation.focusedTapPoints(plan,box(150,1520,250,1540)).isEmpty())
        assertTrue(WorkflowNavigation.focusedTapPoints(plan.copy(launcher=box(220,1470,330,1540)),word).isEmpty())
        assertEquals(listOf(WorkflowNavigation.TapMethod.LABEL),
            WorkflowNavigation.focusedTapPoints(plan,box(190,1490,290,1510)).map { it.method })
    }

    @Test fun competingControlSwitchesMethodOnlyAfterObservedMisses() {
        val cycle = FavoritesRetryCycle()
        assertEquals(FavoritesRetryCycle.Method.CLICK, cycle.method(true, 1, true, false))
        assertEquals(FavoritesRetryCycle.Method.SELECT, cycle.method(true, 2, true, false))
        assertEquals(FavoritesRetryCycle.Method.OBSERVE, cycle.method(true, 2, true, true))
        assertEquals(FavoritesRetryCycle.Method.CLICK, cycle.method(true, 2, false, false))
        assertEquals(FavoritesRetryCycle.Method.OBSERVE, cycle.method(true, 18, false, false))
        assertEquals(FavoritesRetryCycle.Method.CLICK, cycle.method(false, 18, false, false))
    }

    @Test fun nativeSelectionAloneDoesNotConfirmTheDestination() {
        val tab = WorkflowNode("Favoriten","",false,true)
        val page = WorkflowFrame(WorkflowAppRoute.DEGIRO, 1,
            listOf(tab, WorkflowNode("Märkte","",false,true), WorkflowNode("Portfolio","",false,true)))
        val run = WorkflowRun(page.app, listOf(step), 0, requireTabClick=true)
        run.requireTabDestination = true
        run.tick(page, 0, true) { _, _ -> true }
        val selected = page.copy(nodes=listOf(tab.copy(selected=true)) + page.nodes.drop(1))
        run.tick(selected, 100, true) { _, _ -> error("unexpected retry") }
        assertFalse(run.confirmedTabClick)
        run.tick(selected.copy(nodes=selected.nodes + listOf(WorkflowNode("Favoriten","",false,false),
            WorkflowNode("Produkt suchen","",false,false))), 200, true) { _, _ -> error("unexpected retry") }
        assertTrue(run.confirmedTabClick)
    }

    @Test fun activeRetryRechecksContextAndKeepsVisualVeto() {
        val raw=WorkflowFrame(WorkflowAppRoute.DEGIRO,1,
            listOf("Märkte","News","Terminkalender","Indizes","Mit Namen, ISIN oder Symbol suchen",
                "Portfolio","Favoriten","Order platzieren").map { WorkflowNode(it,"",false,true) })
        fun region(i:Int)=if(i==7) WorkflowNavigation.Region.OVERLAP else WorkflowNavigation.Region.UNKNOWN
        val resolved=WorkflowNavigation.favoritesFrame(raw)
        assertEquals("VISUAL_ACTION_BLOCK",WorkflowNavigation.visualRetryBlock(raw,resolved,2,0,::region))
        assertTrue(WorkflowNavigation.semanticRetryEligible(raw,resolved,::region))
        assertEquals(6,LocalWorkflow.target(step,resolved))
        assertFalse(resolved.nodes[7].clickable)
        for (extra in listOf("Order bestätigen","Login","Stückzahl","Unbekannte Order-Aktion","Favoriten","Order platzieren")) {
            val changed=raw.copy(nodes=raw.nodes+WorkflowNode(extra,"",false,true))
            assertFalse(WorkflowNavigation.semanticRetryEligible(changed,WorkflowNavigation.favoritesFrame(changed),::region))
        }
        val cycle=FavoritesRetryCycle()
        val run=WorkflowRun(raw.app,listOf(step),0,requireTabClick=true,favoritesDeadline=600000)
        var refreshes=0
        for(now in 0L..180000L step 500L) {
            val decision=cycle.next(now,run.favoritesClickAttempts,true)
            if(decision==FavoritesRetryCycle.Decision.REFRESH) { refreshes++; continue }
            run.deferTabRetry=decision!=FavoritesRetryCycle.Decision.RETRY
            run.tick(resolved,now,true) { action,index ->
                assertEquals(6,index)
                run.dispatchClick(action) { true }
            }
        }
        assertTrue(run.favoritesClickAttempts>2)
        assertTrue(refreshes>0)
        assertTrue(run.favoritesClickAttempts<12)
        val before=run.favoritesClickAttempts
        val success=resolved.copy(nodes=resolved.nodes.mapIndexed { index,n -> if(index==6) n.copy(selected=true) else n })
        run.tick(success,181000,true) { _,_-> error("No click after success") }
        assertTrue(run.confirmedTabClick)
        assertEquals(before,run.favoritesClickAttempts)
    }
    @Test fun retryCooldownRestartsOnLostContextAndNeedsFreshObservation() {
        val c=FavoritesRetryCycle()
        assertEquals(FavoritesRetryCycle.Decision.WAIT,c.next(0,2,true))
        assertEquals(FavoritesRetryCycle.Decision.REFRESH,c.next(20000,2,true))
        assertEquals(FavoritesRetryCycle.Decision.WAIT,c.next(20500,2,false))
        assertEquals(FavoritesRetryCycle.Decision.WAIT,c.next(22500,2,true))
        assertEquals(FavoritesRetryCycle.Decision.REFRESH,c.next(40500,2,true))
        assertEquals(FavoritesRetryCycle.Decision.WAIT,c.next(41000,2,true))
        assertEquals(FavoritesRetryCycle.Decision.RETRY,c.next(42500,2,true))
        assertEquals(FavoritesRetryCycle.Decision.WAIT,c.next(43000,3,true))
        c.reset()
        assertEquals(FavoritesRetryCycle.Decision.RETRY,c.next(44000,0,true))
    }

    @Test fun visualFavoriteRequiresUniqueCaptionInTheBottomNavigationRow() {
        fun word(text: String,x: Int,y: Int) = WorkflowNavigation.Caption(text,x,y,18)
        val tab = word("Favoriten",212,1410)
        val row = listOf(word("Märkte",71,1410),tab,word("Portfolio",497,1410),word("Inbox",638,1410))
        assertEquals(tab,WorkflowNavigation.visualTab(row,709,1536))
        assertNull(WorkflowNavigation.visualTab(row.drop(1),709,1536))
        assertNull(WorkflowNavigation.visualTab(row + tab.copy(x=330),709,1536))
        assertNull(WorkflowNavigation.visualTab(row.map { it.copy(y=230) },709,1536))
    }
    @Test fun protectionReportIdentifiesActualRulesWithoutStoringPrivateText() {
        val view = WorkflowFrame(WorkflowAppRoute.DEGIRO,2,listOf(
            WorkflowNode("Order 123456","",false,false),
            WorkflowNode("PIN 1234","",true,false,password=true),
            WorkflowNode("Log-in","",false,true)))
        assertEquals(setOf("PASSWORD_FIELD"),
            WorkflowNavigation.blockedEvidence(view))
    }
    @Test fun ordinaryLabelsAllowTheSameNavigationAcrossWorkflowApps() {
        for (app in listOf(WorkflowAppRoute.DEGIRO,"org.example.notes")) {
            for (word in listOf("PIN","TAN","Passwort","Login","Kaufen","Order bestätigen","Löschen","Berechtigung")) {
                val frame = WorkflowFrame(app, 1, listOf(WorkflowNode(word,"",false,false), WorkflowNode("Favoriten","tab",false,true)))
                assertFalse(LocalWorkflow.protected(frame))
                assertEquals(1,LocalWorkflow.target(step,frame))
            }
            for (word in listOf("Fingerabdruck","BIOMETRIC")) {
                assertTrue(LocalWorkflow.protected(WorkflowFrame(app,1,listOf(WorkflowNode(word,"",false,false)))))
            }
        }
    }
    @Test fun emptyHintPreservesAccessibilityDescription() {
        assertEquals("Favoriten",WorkflowNavigation.nodeLabel("", "  ", "Favoriten"))
        assertEquals("Produkt suchen",WorkflowNavigation.nodeLabel(null, "Produkt suchen", "Eingabe"))
        assertEquals("Portfolio",WorkflowNavigation.nodeLabel("Portfolio", "", "Favoriten"))
    }
    @Test fun captionInsideAlreadyNamedButtonCannotProveDestination() {
        fun caption(text: String) = WorkflowNode(text,"",false,false)
        val raw = WorkflowFrame(WorkflowAppRoute.DEGIRO,1,listOf(caption("Märkte"),caption("Portfolio"),
            frame.nodes.single(),caption("Favoriten"),caption("Produkt suchen")))
        fun resolve(page: WorkflowFrame) = WorkflowNavigation.resolveContainers(page) {
            if (it == 2) listOf(3) else emptyList()
        }
        assertEquals(2,LocalWorkflow.target(step,resolve(raw)))
        assertFalse(WorkflowNavigation.selected(step,resolve(raw)))
        assertTrue(WorkflowNavigation.selected(step,resolve(raw.copy(nodes=raw.nodes+caption("Favoriten")))))
    }

    @Test fun resolvesSplitCaptionOnceAndVerifiesTheRealSelection() {
        fun caption(text: String) = WorkflowNode(text,"",false,false)
        val raw = WorkflowFrame(WorkflowAppRoute.DEGIRO,1,listOf(caption("Märkte"),caption("Portfolio"),
            WorkflowNode("", "tab",false,true),caption("Favoriten"),caption("")))
        fun resolve(f: WorkflowFrame) = WorkflowNavigation.resolveContainers(f) { if (it == 2) listOf(3,4) else emptyList() }
        val source = resolve(raw)
        assertEquals(2,LocalWorkflow.target(step,source))
        assertFalse(WorkflowNavigation.selected(step,source.copy(nodes=source.nodes+caption("Produkt suchen"))))
        val run = WorkflowRun(source.app,listOf(step),0,requireTabClick=true)
        run.tick(source,1,true) { _, index -> index == 2 }
        val changed = raw.nodes.mapIndexed { index,node -> if (index == 2) node.copy(selected=true) else node }
        run.tick(resolve(raw.copy(nodes=changed+caption("Favoriten"))),2,true) { _, _ -> fail("Second click"); false }
        assertTrue(run.confirmedTabClick)
        for (other in listOf("Order bestätigen","Sonstiges")) {
            assertNull(LocalWorkflow.target(step,resolve(raw.copy(nodes=raw.nodes.dropLast(1)+caption(other)))))
        }
    }
    @Test fun marketOrderListLinkDoesNotBlockTheFavoritesControl() {
        val labels = listOf("Märkte","News","Terminkalender","Indizes","Mit Namen, ISIN oder Symbol suchen","Portfolio","Orders","Favorites")
        val overview = WorkflowFrame(WorkflowAppRoute.DEGIRO,1,labels.map { WorkflowNode(it,"",false,true) })
        assertFalse(LocalWorkflow.protected(overview))
        assertEquals(labels.lastIndex,LocalWorkflow.target(step,WorkflowNavigation.favoritesFrame(overview)))
        val orderForm = overview.copy(nodes=overview.nodes+WorkflowNode("Order bestätigen","",false,true))
        val scoped = WorkflowNavigation.favoritesFrame(orderForm)
        assertEquals(listOf(labels.lastIndex), scoped.nodes.indices.filter { scoped.nodes[it].clickable })
        for (label in listOf("Order", "Order platzieren", "Order bestätigen", "Confirm order")) {
            val frame = overview.copy(nodes=listOf(WorkflowNode(label,"",false,true)))
            val search = WorkflowNavigation.favoritesFrame(frame)
            assertFalse(LocalWorkflow.protected(search))
            assertTrue(search.nodes.none { it.clickable })
            val withTab = frame.copy(nodes=frame.nodes + WorkflowNode("Favoriten","tab",false,true))
            val run = WorkflowRun(frame.app,listOf(step),0,requireTabClick=true)
            run.tick(WorkflowNavigation.favoritesFrame(withTab),1,true) { action,index ->
                assertEquals(1,index)
                run.dispatchClick(action) { true }
            }
            assertEquals(1,run.favoritesClickAttempts)
        }
        assertTrue(LocalWorkflow.protected(WorkflowNavigation.favoritesFrame(overview.copy(nodes=overview.nodes+
            WorkflowNode("","pin",true,false,password=true)))))
    }
    @Test fun unrelatedActionsDoNotVetoAnExplicitFavoritesClick() {
        val raw = WorkflowFrame(WorkflowAppRoute.DEGIRO, 4, listOf(
            WorkflowNode("Verkaufen","trade",false,true), WorkflowNode("","tab",false,true),
            WorkflowNode("Favoriten","caption",false,false)))
        val view = WorkflowNavigation.favoritesFrame(raw) { if (it == 1) listOf(2) else emptyList() }
        assertEquals(listOf(1),view.nodes.indices.filter { view.nodes[it].clickable })
        val run = WorkflowRun(raw.app,listOf(step),0,requireTabClick=true)
        var clicks = 0
        run.tick(view,1,true) { action, index -> run.dispatchClick(action) { clicks++; index == 1 } }
        assertEquals(1,clicks)
        assertEquals(1,run.favoritesClickAttempts)
        for (prompt in listOf("Fingerabdruck","Biometric")) {
            val dialog = raw.copy(nodes=raw.nodes + WorkflowNode(prompt,"",false,false))
            assertTrue(LocalWorkflow.protected(WorkflowNavigation.favoritesFrame(dialog)))
        }
    }
    @Test fun selectionNeedsActualStateChangeAndOnlyOneClick() {
        val run = WorkflowRun(frame.app,listOf(step),0)
        var clicks = 0
        run.tick(frame,1,true) { _, _ -> clicks++; true }
        run.tick(frame.copy(window=2),2,true) { _, _ -> clicks++; true }
        assertFalse(run.finished)
        assertEquals(1,clicks)
        run.tick(frame.copy(nodes=frame.nodes.map { it.copy(selected=true) }),3,true) { _, _ -> clicks++; true }
        assertTrue(WorkflowAiPolicy.verified(run))
        assertTrue(run.confirmedTabClick)
        assertEquals(1,clicks)
    }
    @Test fun alreadySelectedDoesNotToggleAndAmbiguousOrProtectedViewsDoNotClick() {
        val selected = WorkflowRun(frame.app,listOf(step),0)
        selected.tick(frame.copy(nodes=frame.nodes.map { it.copy(selected=true) }),1,true) { _, _ -> fail("Unnecessary click"); false }
        assertTrue(WorkflowAiPolicy.verified(selected))
        assertFalse(selected.confirmedTabClick)
        val repair = WorkflowRun(frame.app,listOf(step),0,requireTabClick=true)
        val alreadyOpen = frame.copy(nodes=frame.nodes.map { it.copy(selected=true) })
        var requests = 0
        repair.tick(alreadyOpen,1,true) { _, _ -> requests++; true }
        assertEquals(1,requests)
        assertFalse(repair.finished)
        repair.tick(alreadyOpen,501,true) { _, _ -> fail("Duplicate request"); false }
        assertTrue(WorkflowAiPolicy.verified(repair))
        assertTrue(repair.confirmedTabClick)
        for (view in listOf(frame.copy(nodes=frame.nodes+frame.nodes),frame.copy(nodes=frame.nodes+WorkflowNode("Biometric","",false,false)))) {
            val run = WorkflowRun(frame.app,listOf(step),0)
            run.tick(view,1,true) { _, _ -> fail("Unsafe click"); false }
            assertFalse(WorkflowAiPolicy.verified(run))
        }
    }
    @Test fun degiroDestinationNeedsHeadingSearchAndNavigationAfterOneClick() {
        val source = frame.copy(app=WorkflowAppRoute.DEGIRO)
        val run = WorkflowRun(source.app,listOf(step),0,requireTabClick=true)
        var clicks = 0
        run.tick(source,1,true) { _, _ -> clicks++; true }
        fun caption(text: String) = WorkflowNode(text,"",false,false)
        val list = source.nodes + listOf("Favoriten","Portfolio","Märkte").map(::caption)
        run.tick(source.copy(nodes=list),2,true) { _, _ -> fail("No replay"); false }
        assertFalse(run.finished)
        run.tick(source.copy(nodes=list + caption("Produkt suchen")),3,true) { _, _ -> fail("No replay"); false }
        assertTrue(run.confirmedTabClick)
        assertEquals(1,clicks)
        assertTrue(WorkflowNavigation.selected(step,source.copy(nodes=list + caption("Produkt suchen") + caption("Order bestätigen"))))
    }
    @Test fun verifiesPendingClickAfterCaptureWithoutAnotherClick() {
        val source = frame.copy(app=WorkflowAppRoute.DEGIRO)
        val run = WorkflowRun(source.app,listOf(step),0,requireTabClick=true)
        var clicks = 0
        run.tick(source,1,true) { _, _ -> clicks++;true }
        run.resumeAfterCapture(8000)
        run.tick(source.copy(nodes=source.nodes.map { it.copy(selected=true) }),9000,true) { _, _ -> clicks++;true }
        assertEquals(1,clicks)
        assertTrue(run.confirmedTabClick)
    }
    @Test fun automaticallyRechecksFavoritesWithoutSelectionFlagOrManualRestart() {
        val tab = frame.nodes.single()
        val labels = listOf("Märkte", "News", "Terminkalender", "Indizes", "Mit Namen, ISIN oder Symbol suchen")
        val market = frame.copy(app=WorkflowAppRoute.DEGIRO,nodes=listOf(tab)+labels.map { WorkflowNode(it,"",false,false) })
        val run = WorkflowRun(market.app,listOf(step),0,requireTabClick=true)
        var clicks = 0
        fun tick(view: WorkflowFrame?, t: Long) = run.tick(view,t,true) { _,_ -> clicks++; true }
        tick(market,1)
        tick(market,500)
        tick(market,2600)
        assertEquals(2, clicks)
        tick(null,21000)
        assertFalse(run.finished)
        tick(market.copy(nodes=listOf(tab.copy(selected=true))),21100)
        assertTrue(run.confirmedTabClick)
        assertEquals(2, clicks)
        val unknown = market.copy(nodes=listOf(tab))
        val bounded = WorkflowRun(unknown.app,listOf(step),0)
        var count = 0
        for (t in listOf(1L,3000L,21000L,42000L,85000L)) bounded.tick(unknown,t,true) { _,_ -> count++; true }
        assertEquals(1,count)
        assertTrue(bounded.finished)
        assertFalse(bounded.confirmedTabClick)
    }
    @Test fun tenMinuteTestStopsAtSuccessOrDeadlineAndSpacesItsRetries() {
        val market = frame.copy(app=WorkflowAppRoute.DEGIRO,nodes=frame.nodes+WorkflowNode("Märkte","",false,true,selected=true))
        fun run() = WorkflowRun(market.app,listOf(step),0,requireTabClick=true,favoritesDeadline=600000)
        val test = run()
        val clicks = mutableListOf<Long>()
        for (t in 0L..601000L step 500L) test.tick(market,t,true) { action,_ -> test.dispatchClick(action) { clicks.add(t) } }
        assertTrue(test.finished && !test.confirmedTabClick)
        assertEquals(clicks.size, test.favoritesClickAttempts)
        assertTrue(clicks.size > 2 && clicks.last() in 580000L until 600000L)
        assertTrue(clicks.zipWithNext().all { (a,b) -> b-a >= 10000L })
        val success = run()
        success.tick(market,1,true) { _,_ -> true }
        success.tick(frame.copy(app=market.app,nodes=frame.nodes.map { it.copy(selected=true) }),400000,true) { _,_ -> error("duplicate") }
        assertTrue(success.finished && success.confirmedTabClick)
        success.tick(market,450000,true) { _,_ -> error("continued after success") }
    }
    @Test fun waitingForVisualRetryDoesNotRepeatSemanticClickOrPreventSuccess() {
        val market = frame.copy(app=WorkflowAppRoute.DEGIRO,
            nodes=frame.nodes+WorkflowNode("Märkte","",false,true,selected=true))
        val run = WorkflowRun(market.app,listOf(step),0,requireTabClick=true,favoritesDeadline=600000)
        var clicks = 0
        fun tick(view: WorkflowFrame,t: Long) = run.tick(view,t,true) { action,_ ->
            run.dispatchClick(action) { clicks++; true }
        }
        tick(market,1)
        tick(market,1000)
        run.deferTabRetry = true
        tick(market,12000)
        assertEquals(1,clicks)
        run.deferTabRetry = false
        tick(market,19000)
        assertEquals(2,clicks)
        run.deferTabRetry = true
        tick(market.copy(nodes=frame.nodes.map { it.copy(selected=true) }),20000)
        assertTrue(run.finished && run.confirmedTabClick)
        assertEquals(2,clicks)
        val expired = WorkflowRun(market.app,listOf(step),0,requireTabClick=true,favoritesDeadline=600000)
        expired.deferTabRetry = true
        expired.tick(market,1,true) { _,_ -> true }
        expired.tick(market,600000,true) { _,_ -> error("late click") }
        assertTrue(expired.finished && !expired.confirmedTabClick)
    }

    @Test fun countsDispatchedFavoritesClicksIncludingRejectedRequests() {
        val run = WorkflowRun(WorkflowAppRoute.DEGIRO,listOf(step),0)
        assertEquals(0,run.favoritesClickAttempts)
        run.dispatchClick(WorkflowStep(WorkflowAction.CLICK,"Menü",expected="Favoriten")) { true }
        assertEquals(0,run.favoritesClickAttempts)
        assertTrue(run.dispatchClick(step) { true })
        assertFalse(run.dispatchClick(step) { false })
        assertEquals(2,run.favoritesClickAttempts)
        assertFalse(run.confirmedTabClick)
    }
    @Test fun unchangedViewTimesOutWithoutClaimingSuccess() {
        val run = WorkflowRun(frame.app,listOf(step),0)
        run.tick(frame,1,true) { _, _ -> true }
        run.tick(frame,21000,true) { _, _ -> fail("Repeated click"); false }
        assertTrue(run.finished)
        assertFalse(WorkflowAiPolicy.verified(run))
        assertNull(LocalWorkflow.parse("Wähle Register \"Kaufen\""))
        assertEquals(listOf(step),LocalWorkflow.parse(WorkflowAiPolicy.commands(listOf(step))))
    }
}
