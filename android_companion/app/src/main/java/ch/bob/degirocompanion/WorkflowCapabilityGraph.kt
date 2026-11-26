package ch.bob.degirocompanion

/** Local capability graph: only explicit, previously verified navigation transitions.
 * A label is a prerequisite, not a claim that the next screen has been reached.
 * The normal executor must still observe every transition. */
internal object WorkflowCapabilityGraph {
    data class Result(val prefix: List<WorkflowStep>? = null, val ambiguous: Boolean = false)
    private const val MAX_EDGES = 256
    private const val MAX_EXPANSIONS = 512
    private const val MAX_HOPS = 4
    private val navigation = setOf("menü", "menü öffnen", "hauptmenü", "navigation öffnen",
        "zurück", "produkte", "produktdetails", "details", "übersicht", "märkte", "favoriten",
        "portfolio", "suche", "suchfeld", "filter", "strukturierte produkte",
        "menu", "back", "products", "details", "overview", "markets", "favorites", "search", "filters")
    private fun label(value: String) = LocalWorkflow.normalize(value)
    private fun edge(step: WorkflowStep): Boolean =
        step.action == WorkflowAction.CLICK && !step.opensSearch && !step.selectsTab &&
            step.value.isEmpty() && label(step.target) in navigation &&
            LocalWorkflow.safeText(step.expected) && label(step.target) != label(step.expected) &&
            LocalWorkflow.parse(WorkflowAiPolicy.commands(listOf(step))) == listOf(step)

    fun find(frame: WorkflowFrame, target: WorkflowStep, routes: List<List<WorkflowStep>>, budget: Int): Result {
        if (budget < 2 || !LocalWorkflow.allowedApp(frame.app) || LocalWorkflow.protected(frame) ||
            target.action == WorkflowAction.WAIT || !LocalWorkflow.safeText(target.target)) return Result()
        // Never extract navigation from recipes that depend on previously entered data.
        val edges = routes.asSequence().filter { r -> r.isNotEmpty() && r.all { it.action == WorkflowAction.CLICK } }
            .flatMap { it.asSequence() }.filter(::edge).distinct().take(MAX_EDGES + 1).toList()
        if (edges.size > MAX_EDGES) return Result(ambiguous = true)
        val byStart = edges.groupBy { label(it.target) }
        val wanted = label(target.target)
        val found = mutableListOf<List<WorkflowStep>>()
        var expansions = 0
        var exhausted = false

        fun visit(path: List<WorkflowStep>, seen: Set<String>) {
            if (found.size > 1 || exhausted) return
            if (++expansions > MAX_EXPANSIONS) { exhausted = true; return }
            val at = label(path.last().expected)
            if (at == wanted) {
                if (path.size >= 2 && path !in found) found.add(path)
                return
            }
            if (path.size >= minOf(MAX_HOPS, budget) || at in seen) return
            for (next in byStart[at].orEmpty()) visit(path + next, seen + at)
        }
        for (first in edges) {
            if (LocalWorkflow.target(first, frame) != null) visit(listOf(first), setOf(label(first.target)))
        }
        return if (exhausted || found.size > 1) Result(ambiguous = true)
            else Result(prefix = found.singleOrNull())
    }
}
