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

    private fun source() = WorkflowProductEvidence.Source(
        "a".repeat(32), 1, java.time.Instant.parse("2026-11-26T09:00:00Z"), 1,
        listOf("DE000FG14AV8"), listOf(WorkflowProductEvidence.Row(
            "DE000FG14AV8", "COMPLETE", WorkflowProductEvidence.required)),
        researchOnly = false, selective = false, running = false, acknowledged = true
    )

    @Test fun progressSeparatesObservedEvidenceFromPendingBrowserChecks() {
        val source = source()
        val now = source.listAt.plusSeconds(60)
        val report = WorkflowProductEvidence.audit(source, now)!!
        val result = WorkflowReviewGoals.assess(combined, report, false)
        assertEquals(WorkflowReviewGoals.Next.OPEN_REPORT, result.next)
        assertTrue(result.blockers.isEmpty())
        assertEquals(2, result.stages.count { it.state == WorkflowReviewGoals.StageState.OBSERVED })
        assertEquals(4, result.stages.count { it.state == WorkflowReviewGoals.StageState.PENDING })
        assertEquals(WorkflowReviewGoals.Next.CLOSE, WorkflowReviewGoals.assess(quality, report, false).next)
        assertEquals(WorkflowReviewGoals.Next.WAIT_FOR_READER, WorkflowReviewGoals.assess(combined, report, true).next)
    }

    @Test fun incompleteOrUnconfirmedInputsSelectExistingReaderWithoutStartingIt() {
        val source = source()
        val now = source.listAt.plusSeconds(60)
        val absent = WorkflowReviewGoals.assess(combined, null, false)
        assertEquals(WorkflowReviewGoals.Next.CHECK_READER, absent.next)
        assertEquals(WorkflowReviewGoals.StageState.OPEN, absent.stages.first().state)
        assertTrue(absent.stages.drop(1).all { it.state == WorkflowReviewGoals.StageState.BLOCKED })
        for (bad in listOf(source.copy(acknowledged = false), source.copy(researchOnly = true),
            source.copy(selective = true), source.copy(expected = 2), source.copy(rows = emptyList()),
            source.copy(listAt = now.minusSeconds(15 * 3600)))) {
            val report = WorkflowProductEvidence.audit(bad, now)!!
            val result = WorkflowReviewGoals.assess(combined, report, false)
            assertEquals(WorkflowReviewGoals.Next.CHECK_READER, result.next)
            assertTrue(result.blockers.isNotEmpty())
            assertTrue(result.stages.drop(2).all { it.state == WorkflowReviewGoals.StageState.BLOCKED })
        }
        val running = WorkflowProductEvidence.audit(source.copy(running = true), now)!!
        assertEquals(WorkflowReviewGoals.Next.WAIT_FOR_READER, WorkflowReviewGoals.assess(combined, running, false).next)
        assertEquals(WorkflowReviewGoals.Next.WAIT_FOR_READER, WorkflowReviewGoals.assess(combined, null, true).next)
    }

    @Test fun continuationRequiresExplicitReturnAndRechecksLatestEvidence() {
        val source = source()
        val now = source.listAt.plusSeconds(60)
        val report = WorkflowProductEvidence.audit(source, now)!!
        val ticket = WorkflowReviewGoals.Continuation(combined, 1000L)
        assertEquals(WorkflowReviewGoals.ReturnAction.OPEN_REPORT, WorkflowReviewGoals.returned(ticket, true, 2000L, report, false))
        assertEquals(WorkflowReviewGoals.ReturnAction.SHOW_PROGRESS, WorkflowReviewGoals.returned(ticket, true, 2000L, report, true))
        assertEquals(WorkflowReviewGoals.ReturnAction.SHOW_PROGRESS, WorkflowReviewGoals.returned(ticket, true, 2000L, null, false))
        val unacknowledged = WorkflowProductEvidence.audit(source.copy(acknowledged = false), now)!!
        assertEquals(WorkflowReviewGoals.ReturnAction.SHOW_PROGRESS, WorkflowReviewGoals.returned(ticket, true, 2000L, unacknowledged, false))
        assertEquals(WorkflowReviewGoals.ReturnAction.CANCEL, WorkflowReviewGoals.returned(ticket, false, 2000L, report, false))
        assertEquals(WorkflowReviewGoals.ReturnAction.CANCEL, WorkflowReviewGoals.returned(null, true, 2000L, report, false))
        assertEquals(WorkflowReviewGoals.ReturnAction.CANCEL, WorkflowReviewGoals.returned(ticket, true, 999L, report, false))
        assertEquals(WorkflowReviewGoals.ReturnAction.CANCEL, WorkflowReviewGoals.returned(ticket, true, 1000L + 20 * 60 * 1000L + 1L, report, false))
    }

    @Test fun automaticReturnRequiresChangedCompleteEvidenceAndUnlockedForeground() {
        val source = source()
        val now = source.listAt.plusSeconds(60)
        val report = WorkflowProductEvidence.audit(source, now)!!
        val old = WorkflowReviewGoals.version(report)
        val ticket = WorkflowReviewGoals.AutoReturn(1000L, old)
        val updated = WorkflowProductEvidence.audit(source.copy(revision = 2), now)!!
        val newBatch = WorkflowProductEvidence.audit(source.copy(batch = "b".repeat(32)), now)!!
        assertEquals(WorkflowReviewGoals.AutoAction.WAIT, WorkflowReviewGoals.automaticReturn(ticket, 2000L, report, false, true))
        assertEquals(WorkflowReviewGoals.AutoAction.RETURN, WorkflowReviewGoals.automaticReturn(ticket, 2000L, updated, false, true))
        assertEquals(WorkflowReviewGoals.AutoAction.RETURN, WorkflowReviewGoals.automaticReturn(ticket, 2000L, newBatch, false, true))
        assertEquals(WorkflowReviewGoals.AutoAction.WAIT, WorkflowReviewGoals.automaticReturn(ticket, 2000L, updated, true, true))
        assertEquals(WorkflowReviewGoals.AutoAction.WAIT, WorkflowReviewGoals.automaticReturn(ticket, 2000L, updated, false, false))
        assertEquals(WorkflowReviewGoals.AutoAction.EXPIRED, WorkflowReviewGoals.automaticReturn(null, 2000L, updated, false, true))
        assertEquals(WorkflowReviewGoals.AutoAction.EXPIRED, WorkflowReviewGoals.automaticReturn(ticket, 999L, updated, false, true))
        assertEquals(WorkflowReviewGoals.AutoAction.EXPIRED, WorkflowReviewGoals.automaticReturn(ticket, 1000L + 20 * 60 * 1000L + 1, updated, false, true))
        val notAck = WorkflowProductEvidence.audit(source.copy(acknowledged = false), now)!!
        val waiting = WorkflowReviewGoals.AutoReturn(1000L, WorkflowReviewGoals.version(notAck))
        assertEquals(WorkflowReviewGoals.AutoAction.WAIT, WorkflowReviewGoals.automaticReturn(waiting, 2000L, notAck, false, true))
        assertEquals(WorkflowReviewGoals.AutoAction.RETURN, WorkflowReviewGoals.automaticReturn(waiting, 2000L, report, false, true))
        val incomplete = WorkflowProductEvidence.audit(source.copy(revision = 3, rows = emptyList()), now)!!
        assertEquals(WorkflowReviewGoals.AutoAction.WAIT, WorkflowReviewGoals.automaticReturn(ticket, 2000L, incomplete, false, true))
        val newer = WorkflowReviewGoals.AutoReturn(1000L, WorkflowReviewGoals.version(updated))
        assertEquals(WorkflowReviewGoals.AutoAction.WAIT, WorkflowReviewGoals.automaticReturn(newer, 2000L, report, false, true))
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
