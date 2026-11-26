package ch.bob.degirocompanion

/** Reuse only verified navigation prefixes in this app. Never replay old input values to reach a new target. */
internal object WorkflowApproach {
    fun menuStep(target: WorkflowStep, frame: WorkflowFrame): WorkflowStep? {
        if (frame.app != WorkflowAppRoute.DEGIRO || !target.selectsTab || !WorkflowNavigation.isTab(target.target) ||
            LocalWorkflow.protected(frame) || frame.contains(target.target) ||
            !frame.contains("Märkte") || !frame.contains("Portfolio")) return null
        val menu = frame.nodes.singleOrNull { it.clickable && !it.editable && !it.password &&
            LocalWorkflow.normalize(it.label) in setOf("menü", "menü öffnen", "hauptmenü", "navigation öffnen") } ?: return null
        return WorkflowStep(WorkflowAction.CLICK, menu.label, expected=target.target)
    }
    fun prepare(steps: List<WorkflowStep>, frame: WorkflowFrame, routes: List<List<WorkflowStep>>): List<WorkflowStep>? {
        if (steps.isEmpty() || LocalWorkflow.protected(frame)) return null
        val target = steps.first()
        if (target.action == WorkflowAction.WAIT || LocalWorkflow.candidates(target, frame).isNotEmpty()) return steps
        val candidates = routes.flatMap { route ->
            route.indices.filter { LocalWorkflow.normalize(route[it].target) == LocalWorkflow.normalize(target.target) }.flatMap { end ->
                (0 until end).mapNotNull { start ->
                    val prefix = route.subList(start, end)
                    if (prefix.all { it.action == WorkflowAction.CLICK && (it.opensSearch || it.selectsTab || it.expected.isNotBlank()) } &&
                        LocalWorkflow.target(prefix.first(), frame) != null && prefix.size + steps.size <= 12)
                        prefix + steps else null
                }
            }
        }.distinct()
        // Multiple learned ways may mean different screens/accounts: do not choose by chance.
        if (candidates.isNotEmpty()) return candidates.singleOrNull()
        // Combine separate learned navigation capabilities when no single stored route suffices.
        val graph = WorkflowCapabilityGraph.find(frame, target, routes, 12 - steps.size)
        if (graph.ambiguous) return null
        graph.prefix?.let { prefix ->
            val combined = prefix + steps
            if (LocalWorkflow.parse(WorkflowAiPolicy.commands(combined)) == combined) return combined
        }
        DegiroGuide.approach(steps, frame)?.let { return it }
        if (steps.size == 1) menuStep(target, frame)?.let { return listOf(it, target) }
        // A complete loading screen can precede DEGIRO's navigation bar. WorkflowRun
        // observes until the normal step deadline and issues at most one verified click.
        return steps.takeIf {
            frame.app == WorkflowAppRoute.DEGIRO && steps.size == 1 && target.action == WorkflowAction.CLICK &&
                target.selectsTab && WorkflowNavigation.isTab(target.target)
        }
    }
}
