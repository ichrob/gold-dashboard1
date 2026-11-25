package ch.bob.degirocompanion
import org.junit.Assert.*
import org.junit.Test
class WorkflowApproachTest {
    private val frame = WorkflowFrame("org.bob.fixture", 1, listOf(WorkflowNode("Menü", "menu", false, true)))
    private val open = WorkflowStep(WorkflowAction.CLICK, "Menü", expected="Produkte")
    private val target = WorkflowStep(WorkflowAction.CLICK, "Produkte", expected="Suchfeld")
    @Test fun reachesMissingTargetThroughVerifiedNavigation() {
        assertEquals(listOf(open,target), WorkflowApproach.prepare(listOf(target),frame,listOf(listOf(open,target))))
        assertNull(WorkflowApproach.prepare(listOf(target),frame,emptyList()))
        assertEquals(listOf(open),WorkflowApproach.prepare(listOf(open),frame,emptyList()))
    }
    @Test fun waitsForLateDegiroTabThenClicksOnceAndChecksSelection() {
        val tab = WorkflowStep(WorkflowAction.CLICK, "Favoriten", selectsTab=true)
        val loading = frame.copy(app=WorkflowAppRoute.DEGIRO)
        val steps = requireNotNull(WorkflowApproach.prepare(listOf(tab), loading, emptyList()))
        val run = WorkflowRun(loading.app, steps, 0, requireTabClick=true)
        val button = WorkflowNode("Favoriten", "tab", false, true)
        val ready = loading.copy(nodes=listOf(button))
        var clicks = 0
        fun observe(page: WorkflowFrame, now: Long) = run.tick(page, now, true) { _, _ -> clicks++; true }
        observe(loading, 1)
        assertEquals(0, clicks)
        observe(ready, 500)
        observe(ready, 1000)
        assertEquals(0, run.index)
        observe(ready.copy(nodes=listOf(button.copy(selected=true))), 1500)
        assertEquals(1, clicks)
        assertTrue(run.confirmedTabClick)
        assertEquals(1, run.index)
        assertNull(WorkflowApproach.prepare(listOf(tab), frame, emptyList()))
    }
    @Test fun missingMiddleStepRetainsPreviousEvidenceAndUsesVerifiedRouteOnce() {
        val wait = WorkflowStep(WorkflowAction.WAIT,"Menü")
        val run = WorkflowRun(frame.app,listOf(wait,target),0)
        run.tick(frame, 1, true) { _, _ -> false }
        run.recoverMissing(frame, 2000) { listOf(listOf(open,target)) }
        assertEquals(1,run.index)
        assertEquals(listOf(wait,open,target),run.steps)
        run.recoverMissing(frame, 3000) { error("second recovery") }
    }
    @Test fun productDetailsReturnToVisibleNavigationBeforeFavorites() {
        val fav = WorkflowStep(WorkflowAction.CLICK,"Favoriten",selectsTab=true)
        val back = WorkflowNode("Zurück","back",false,true)
        val page = WorkflowFrame(WorkflowAppRoute.DEGIRO,1,listOf(back,
            WorkflowNode("ISIN","",false,false),WorkflowNode("Produktdetails","",false,false)))
        assertEquals(listOf(WorkflowStep(WorkflowAction.CLICK,"Zurück",expected="Favoriten"),fav),
            WorkflowApproach.prepare(listOf(fav),page,emptyList()))
        assertNull(DegiroGuide.approach(listOf(fav),page.copy(nodes=page.nodes+back)))
    }
    @Test fun unchangedMarketAllowsOneCorrectiveTabClick() {
        val tab = WorkflowStep(WorkflowAction.CLICK,"Favoriten",selectsTab=true)
        val market = WorkflowNode("Märkte","market",false,true,selected=true)
        val fav = WorkflowNode("Favoriten","fav",false,true)
        val page = WorkflowFrame(WorkflowAppRoute.DEGIRO,1,listOf(market,fav))
        val run = WorkflowRun(page.app,listOf(tab),0)
        var count = 0
        fun tick(at: Long, screen: WorkflowFrame = page) = run.tick(screen,at,true) { _,_ -> count++;true }
        for(at in listOf(1L,500L,2501L,3000L,6000L,8500L))tick(at)
        assertEquals(2,count)
        assertFalse(run.finished)
        tick(9000,page.copy(nodes=listOf(market.copy(selected=false),fav.copy(selected=true))))
        assertTrue(run.confirmedTabClick)
        assertTrue(run.finished)
    }
    @Test fun verifiedTabNavigationCanPrecedeTheRequestedTarget() {
        val tab = WorkflowStep(WorkflowAction.CLICK,"Favoriten",selectsTab=true)
        val page = frame.copy(nodes=listOf(WorkflowNode("Favoriten","tab",false,true)))
        assertEquals(listOf(tab,target),WorkflowApproach.prepare(listOf(target),page,listOf(listOf(tab,target))))
    }
    @Test fun neverReplaysUnrelatedValuesOrChoosesAmbiguousRoute() {
        val write = WorkflowStep(WorkflowAction.WRITE,"Suchfeld","Gold")
        assertNull(WorkflowApproach.prepare(listOf(target),frame,listOf(listOf(open,write,target))))
        val alternate = open.copy(expected="Andere Ansicht")
        assertNull(WorkflowApproach.prepare(listOf(target),frame,listOf(listOf(open,target),listOf(alternate,target))))
        assertNull(WorkflowApproach.prepare(listOf(target),frame.copy(nodes=frame.nodes+WorkflowNode("PIN","",true,false,true)),listOf(listOf(open,target))))
    }
}
