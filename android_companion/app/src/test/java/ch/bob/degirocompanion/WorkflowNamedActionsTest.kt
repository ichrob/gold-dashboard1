package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class WorkflowNamedActionsTest {
    private val app = "com.example.reader"
    private val first = "Warte auf \"Suche\""
    private val second = "Schreibe \"Gold\" in \"Suchfeld\""

    @Test fun localGoalRequests() {
        assertTrue(WorkflowNamedActions.portfolioRequest("Prüfe mein Depot."))
        assertTrue(WorkflowNamedActions.portfolioRequest("Zeige mir mein Portfolio"))
        assertTrue(WorkflowNamedActions.matchesGoal("Morgenliste", "Öffne Favoriten", "Gehe zu Favoriten"))
        assertFalse(WorkflowNamedActions.matchesGoal("Gold", "Suche Gold", "Suche Silber"))
        assertFalse(WorkflowNamedActions.portfolioRequest("Öffne Orders und verkaufe"))
        assertEquals(listOf("Gold suchen", "Favoriten prüfen"),
            WorkflowNamedActions.planGoals("Plane Gold suchen, und dann Favoriten prüfen."))
        assertEquals(emptyList<String>(), WorkflowNamedActions.planGoals("Plane zuerst dann"))
        assertNull(WorkflowNamedActions.planGoals("Schreibe Plane Gold suchen"))
    }

    @Test fun combinedOwnerIntegrationRecognizesSpokenRequest() {
        val request = WorkflowNamedActions.IntegrationRequest("morgendliche Einlesung", false)
        assertEquals(request, WorkflowNamedActions.integrationRequest(
            "Speichere das, was wir gerade entwickelt haben, und integriere es in die morgendliche Einlesung."))
        assertEquals(request, WorkflowNamedActions.integrationRequest(
            "Speichere den letzten Auftrag und füge ihn in die morgendliche Einlesung ein"))
        assertEquals(WorkflowNamedActions.IntegrationRequest("Morgenliste", true),
            WorkflowNamedActions.integrationRequest("Speichere die neue Fähigkeit und hänge sie an Morgenliste an"))
        assertNull(WorkflowNamedActions.integrationRequest("Schreibe Speichere den letzten Auftrag und integriere ihn in Morgenliste"))
        assertNull(WorkflowNamedActions.integrationRequest("Speichere den letzten Auftrag und füge ihn in Morgenliste"))
        assertNull(WorkflowNamedActions.integrationRequest("Speichere den letzten Auftrag als Morgenliste"))
    }

    @Test fun explicitOwnerCommands() {
        assertEquals(WorkflowNamedActions.request("Starte Ablauf Morgenroutine"),
            WorkflowNamedActions.request("Teste den Ablauf Morgenroutine"))
        assertNull(WorkflowNamedActions.request("Schreibe Teste den Ablauf Morgenroutine in Suchfeld"))
        assertEquals("Morgenroutine", WorkflowNamedActions.insertionName("Füge diesen neuen Schritt in meine Morgenroutine ein"))
        assertNull(WorkflowNamedActions.insertionName("Tippe auf Morgenroutine"))
        assertEquals(WorkflowNamedActions.Request(true, "Morgenroutine"),
            WorkflowNamedActions.request("Speichere den letzten Auftrag als Morgenroutine"))
        assertEquals(WorkflowNamedActions.Request(false, "Morgenroutine"),
            WorkflowNamedActions.request("Starte Ablauf \"Morgenroutine\""))
        assertNull(WorkflowNamedActions.request("Schreibe Starte Ablauf Morgenroutine in Suchfeld"))
        assertFalse(WorkflowNamedActions.validName(WorkflowNamedActions.request("Starte Ablauf")!!.name))
        assertFalse(WorkflowNamedActions.validName("a\nb"))
        assertEquals(listOf("Morgenroutine"), WorkflowNamedActions.matches(listOf("Morgenroutine"), " morgenroutine "))
        assertEquals(2, WorkflowNamedActions.matches(listOf("Test","test"), "TEST").size)
    }

    @Test fun onlyFullyVerifiedSameAppHistory() {
        assertNotNull(WorkflowNamedActions.verifiedPlan(app,app,true,1,1,first,12))
        assertNull(WorkflowNamedActions.verifiedPlan(app,app,false,1,1,first,12))
        assertNull(WorkflowNamedActions.verifiedPlan(app,app,true,0,1,first,12))
        assertNull(WorkflowNamedActions.verifiedPlan(app,app,true,2,2,first,12))
        assertNull(WorkflowNamedActions.verifiedPlan(app,"com.other.reader",true,1,1,first,12))
        assertNull(WorkflowNamedActions.verifiedPlan(app,app,true,1,1,"Tippe auf \"Order\" -> \"Erfolg\"",12))
    }

    @Test fun compositionPreservesOrderAndLimits() {
        val suffix = LocalWorkflow.parse(second)!!
        val combined = WorkflowNamedActions.append(app,app,first,suffix,12)!!
        assertEquals(LocalWorkflow.parse(first)!! + suffix, LocalWorkflow.parse(combined))
        assertNull(WorkflowNamedActions.append(app,app,first,suffix,1))
        assertNull(WorkflowNamedActions.append(app,"com.other.reader",first,suffix,12))
        assertNull(WorkflowNamedActions.append(app,app,"Tippe auf \"Order\" -> \"Erfolg\"",suffix,12))
        val longer = List(13) { first }.joinToString("\n")
        assertNotNull(WorkflowNamedActions.verifiedPlan(app,app,true,13,13,longer,48))
        assertNull(WorkflowNamedActions.verifiedPlan(app,app,true,13,13,longer,12))
    }

    @Test fun registeredIntegrationTargetsAreStableAndUnambiguous() {
        val targets = WorkflowIntegrationTargets.all
        assertEquals(targets.size, targets.map { it.id }.distinct().size)
        for (target in targets) {
            assertEquals(target, WorkflowIntegrationTargets.byId(target.id))
            assertEquals(target, WorkflowIntegrationTargets.resolve(target.title))
            for (alias in target.aliases) assertEquals(target, WorkflowIntegrationTargets.resolve(alias))
        }
        assertEquals("server.research", WorkflowIntegrationTargets.resolve("Forschungszentrale")?.id)
        assertEquals("server.archive", WorkflowIntegrationTargets.resolve("Archivierung")?.id)
        assertEquals("phone.morning-reader", WorkflowIntegrationTargets.resolve("Morgendliche Einlesung")?.id)
        assertNull(WorkflowIntegrationTargets.resolve("Unbekannter Ablauf"))
        assertNull(WorkflowIntegrationTargets.byId("arbitrary.execution"))
    }

    @Test fun routineInsertionIsAutomaticOnlyForUniqueStageEnd() {
        val route = LocalWorkflow.parse("Tippe auf \"Menü\" -> \"Suche\"")!!
        val unrelated = LocalWorkflow.parse("Warte auf \"Ergebnis\"")!!
        val addition = LocalWorkflow.parse("Schreibe \"Gold\" in \"Suche\"")!!
        assertEquals(1, WorkflowNamedActions.suggestedRoutineInsertion(listOf(route, unrelated), addition))
        assertEquals(2, WorkflowNamedActions.suggestedRoutineInsertion(listOf(emptyList(), route), addition))
        assertNull(WorkflowNamedActions.suggestedRoutineInsertion(listOf(route, route), addition))
        assertNull(WorkflowNamedActions.suggestedRoutineInsertion(listOf(route + unrelated), addition))
        assertNull(WorkflowNamedActions.suggestedRoutineInsertion(listOf(unrelated), addition))
        assertNull(WorkflowNamedActions.suggestedRoutineInsertion(listOf(route), emptyList()))
        assertEquals(WorkflowNamedActions.IntegrationRequest("Abendroutine", false),
            WorkflowNamedActions.integrationRequest("Speichere das Gelernte und integriere es in die Abendroutine."))
    }

    @Test fun anyNamedRoutineCanBeExtendedWithoutRewritingItsStages() {
        val a = WorkflowRoutines.Stage("A", "a")
        val b = WorkflowRoutines.Stage("B", "b")
        val c = WorkflowRoutines.Stage("C", "c")
        val current = mapOf("A" to "a", "B" to "b", "C" to "c")
        val original = listOf(a, b)
        assertEquals(listOf(c, a, b), WorkflowNamedActions.extendRoutine(original, c, current, 0))
        assertEquals(listOf(a, c, b), WorkflowNamedActions.extendRoutine(original, c, current, 1))
        assertEquals(listOf(a, b, c), WorkflowNamedActions.extendRoutine(original, c, current, 2))
        assertEquals(listOf(a, b), original)
        assertNull(WorkflowNamedActions.extendRoutine(original, a, current, 1))
        assertNull(WorkflowNamedActions.extendRoutine(original, c, current - "A", 1))
        assertNull(WorkflowNamedActions.extendRoutine(original, c, current - "C", 1))
        assertNull(WorkflowNamedActions.extendRoutine(original, c, current, 3))
        assertNull(WorkflowNamedActions.extendRoutine(List(12) { a }, c, current, 12))
        for (target in listOf("Abendroutine", "Marktanalyse", "Produktprüfung", "Archivierung")) {
            assertEquals(target, WorkflowNamedActions.integrationRequest(
                "Speichere den letzten Auftrag und integriere ihn in $target")?.target)
        }
    }

    @Test fun wholeRoutinesCanBeComposedWithIndividualRecipes() {
        val a = WorkflowRoutines.Stage("Suche", "a")
        val b = WorkflowRoutines.Stage("Lesen", "b")
        val c = WorkflowRoutines.Stage("Filter", "c")
        val modules = listOf(
            WorkflowNamedActions.Module("Morgenroutine", "", listOf(a,b)),
            WorkflowNamedActions.Module("Filter", "", listOf(c)))
        val current = mapOf("Suche" to "a", "Lesen" to "b", "Filter" to "c")
        val goals = WorkflowNamedActions.planGoals("Kombiniere Morgenroutine, danach Filter")!!
        assertEquals(listOf(a,b,c), WorkflowNamedActions.compose(goals,modules,current).stages)
        assertEquals(goals, WorkflowNamedActions.sequenceGoals("Morgenroutine, danach Filter"))
        assertTrue(WorkflowNamedActions.compose(goals,modules,current - "Lesen").stages.isEmpty())
        assertTrue(WorkflowNamedActions.compose(goals,modules,current + ("Lesen" to "changed")).error.isNotBlank())
        assertTrue(WorkflowNamedActions.compose(goals,modules + modules.first(),current).error.isNotBlank())
        assertTrue(WorkflowNamedActions.compose(listOf("Morgenroutine","Unbekannt"),modules,current).stages.isEmpty())
        assertTrue(WorkflowNamedActions.compose(List(7) { "Morgenroutine" },modules,current).error.isNotBlank())
    }

    @Test fun fusionUsesOriginalParserAndPreservesAllSteps() {
        val parts = listOf(app to first, app to second)
        val merged = WorkflowNamedActions.fuse(app,parts,12)!!
        assertEquals(LocalWorkflow.parse(first)!! + LocalWorkflow.parse(second)!!,LocalWorkflow.parse(merged))
        assertNull(WorkflowNamedActions.fuse(app,parts,1))
        assertNull(WorkflowNamedActions.fuse(app,listOf(app to first,"com.other.reader" to second),12))
        assertNull(WorkflowNamedActions.fuse(app,listOf(app to first,app to "Tippe auf \"Order\" -> \"Erfolg\""),12))
        assertNull(WorkflowNamedActions.fuse(app,emptyList(),12))
    }

    @Test fun insertionSuggestionRequiresUniqueExactObservedBoundary() {
        val a = LocalWorkflow.parse("Tippe auf \"Menü\" -> \"Suche\"")!!
        val b = LocalWorkflow.parse("Warte auf \"Suche\"")!!
        val c = LocalWorkflow.parse("Schreibe \"Gold\" in \"Suche\"")!!
        assertEquals(1, WorkflowNamedActions.suggestedInsertion(a, c))
        assertEquals(1, WorkflowNamedActions.suggestedInsertion(b, c))
        assertNull(WorkflowNamedActions.suggestedInsertion(a + b, c))
        assertNull(WorkflowNamedActions.suggestedInsertion(a, LocalWorkflow.parse(second)!!))
        assertNull(WorkflowNamedActions.suggestedInsertion(a, emptyList()))
    }

    @Test fun screenshotInsertionAtBeginningMiddleAndEnd() {
        val base = "$first\nWarte auf \"Ergebnis\""
        val original = LocalWorkflow.parse(base)!!
        val learned = LocalWorkflow.parse(second)!!
        for (position in 0..2) {
            val result = WorkflowNamedActions.insert(app,app,base,learned,position,12)!!
            assertEquals(original.take(position) + learned + original.drop(position), LocalWorkflow.parse(result))
        }
        assertNull(WorkflowNamedActions.insert(app,app,base,learned,3,12))
        assertNull(WorkflowNamedActions.insert(app,app,base,learned,1,2))
        assertNull(WorkflowNamedActions.insert(app,"com.other.reader",base,learned,1,12))
        assertNull(WorkflowNamedActions.insert(app,app,base,emptyList(),1,12))
    }
}
