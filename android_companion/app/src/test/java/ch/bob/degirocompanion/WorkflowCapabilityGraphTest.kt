package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class WorkflowCapabilityGraphTest {
    private val frame = WorkflowFrame("org.bob.fixture", 1, listOf(WorkflowNode("Menü","menu",false,true)))
    private val menu = WorkflowStep(WorkflowAction.CLICK,"Menü",expected="Produkte")
    private val products = WorkflowStep(WorkflowAction.CLICK,"Produkte",expected="Filter")
    private val filter = WorkflowStep(WorkflowAction.CLICK,"Filter",expected="Ergebnis")
    private val routes = listOf(listOf(menu),listOf(products))

    @Test fun separateVerifiedRoutesReachOneNewGoal() {
        assertEquals(listOf(menu,products), WorkflowCapabilityGraph.find(frame,filter,routes,4).prefix)
        assertEquals(listOf(menu,products,filter), WorkflowApproach.prepare(listOf(filter),frame,routes))
        assertNull(WorkflowCapabilityGraph.find(frame,filter,routes,1).prefix)
        assertNull(WorkflowCapabilityGraph.find(frame,filter,listOf(listOf(menu)),4).prefix)
        assertEquals(listOf(menu,products),WorkflowCapabilityGraph.find(frame,filter,routes + routes,4).prefix)
    }

    @Test fun competingRoutesAndCyclesDoNotTriggerBlindActions() {
        val alternative = menu.copy(expected="Suche")
        val search = products.copy(target="Suche")
        val conflicting = routes + listOf(listOf(alternative),listOf(search))
        assertTrue(WorkflowCapabilityGraph.find(frame,filter,conflicting,4).ambiguous)
        assertNull(WorkflowApproach.prepare(listOf(filter),frame,conflicting))
        assertTrue(WorkflowCapabilityGraph.find(frame,filter,routes + listOf(listOf(menu.copy(expected="Filter"))),4).ambiguous)
        val cycle = listOf(listOf(menu),listOf(products.copy(expected="Menü")))
        assertNull(WorkflowCapabilityGraph.find(frame,filter,cycle,4).prefix)
    }

    @Test fun protectedViewsOldInputAndUnrecognizedActionsAreExcluded() {
        val protected = frame.copy(nodes=frame.nodes + WorkflowNode("PIN","pin",true,false,true))
        assertNull(WorkflowCapabilityGraph.find(protected,filter,routes,4).prefix)
        val oldInput = WorkflowStep(WorkflowAction.WRITE,"Suchfeld","Gold")
        assertNull(WorkflowCapabilityGraph.find(frame,filter,listOf(listOf(menu,oldInput),listOf(products)),4).prefix)
        val other = menu.copy(target="Bestätigen")
        val otherFrame = frame.copy(nodes=listOf(WorkflowNode("Bestätigen","button",false,true)))
        assertNull(WorkflowCapabilityGraph.find(otherFrame,filter,listOf(listOf(other),listOf(products)),4).prefix)
        assertNull(WorkflowCapabilityGraph.find(frame.copy(app="com.android.settings"),filter,routes,4).prefix)
    }
}
