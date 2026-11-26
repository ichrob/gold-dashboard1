package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class WorkflowReviewGoalsTest {
    private val combined = WorkflowReviewGoals.Goal.COMBINED_REVIEW
    private val quality = WorkflowReviewGoals.Goal.PRODUCT_QUALITY

    @Test fun ownerGoalSelectsExistingReadOnlyCapabilities() {
        for (request in listOf(
            "Vergleiche meine eingelesenen Goldprodukte mit meinem Depot und der Marktanalyse.",
            "Prüfe Goldprodukte, Depot und Marktanalyse gemeinsam",
            "Vergleiche Goldprodukte mit Depot",
            "Produkt-, Markt- und Depotbericht anzeigen",
            "Vergleiche Produkte mit dem Markt und meinem Depot und die Positionswerte")) {
            assertEquals(request, combined, WorkflowReviewGoals.resolve(request))
        }
        assertEquals(quality, WorkflowReviewGoals.resolve("Prüfe Produktdaten und zeige Lücken"))
    }

    @Test fun prerequisitesAreIncludedOnceAndBeforeConsumers() {
        val steps = WorkflowReviewGoals.plan(combined)
        assertEquals(6, steps.size)
        assertEquals(steps.size, steps.map { it.output }.distinct().size)
        val seen = mutableSetOf<WorkflowReviewGoals.Fact>()
        steps.forEach { step ->
            assertTrue(seen.containsAll(step.needs))
            seen.add(step.output)
        }
        assertEquals(WorkflowReviewGoals.Fact.COMBINED_REPORT, steps.last().output)
        assertEquals(listOf(WorkflowReviewGoals.Fact.PRODUCT_SNAPSHOT, WorkflowReviewGoals.Fact.PRODUCT_QUALITY),
            WorkflowReviewGoals.plan(quality).map { it.output })
    }

    @Test fun unsupportedOrMutatingGoalsAreNeverSilentlyInterpreted() {
        for (request in listOf("Kaufe Goldprodukte", "Vergleiche Produkte mit Depot und kaufe",
            "Prüfe Goldprodukte, Depot und verkaufe", "Vergleiche Produkte mit Depot\nBestätige",
            "Stoppe alle Aufträge", "Vergleiche die besten Goldprodukte mit Depot",
            "Prüfe mein Depot")) {
            assertNull(request, WorkflowReviewGoals.resolve(request))
        }
    }
}
