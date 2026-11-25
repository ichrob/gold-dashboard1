package ch.bob.degirocompanion

/** Confirm the named register by its selected control or by the DEGIRO destination view. */
internal object WorkflowNavigation {
    fun isTab(label: String) = LocalWorkflow.normalize(label) in setOf("favoriten", "favorites", "watchlist")

    // Some Android tab bars expose the caption and the clickable container as separate nodes.
    // Only transfer the caption within a fully visible, unambiguous tab in DEGIRO's navigation.
    fun resolveContainers(frame: WorkflowFrame, children: (Int) -> List<Int>?): WorkflowFrame {
        if (frame.app != WorkflowAppRoute.DEGIRO || !frame.contains("Märkte") ||
            !frame.contains("Portfolio") || LocalWorkflow.protected(frame)) return frame
        val nodes = frame.nodes.toMutableList()
        for ((index, control) in frame.nodes.withIndex()) {
            if (!control.clickable || control.label.isNotBlank() || control.editable || control.password) continue
            val group = children(index) ?: continue
            if (group.size !in 1..3 || group.any { child ->
                val node = frame.nodes[child]
                node.clickable || node.editable || node.password || children(child)?.isEmpty() != true
            }) continue
            val caption = group.singleOrNull { frame.nodes[it].label.isNotBlank() } ?: continue
            val label = frame.nodes[caption]
            if (!isTab(label.label)) continue
            nodes[index] = control.copy(label=label.label, selected=control.selected || label.selected)
            // The caption belongs to the control. It is not a separate page heading.
            nodes[caption] = label.copy(label="", selected=false)
        }
        return frame.copy(nodes=nodes)
    }

    fun selected(step: WorkflowStep, frame: WorkflowFrame): Boolean {
        if (!isTab(step.target) || LocalWorkflow.protected(frame)) return false
        val matches = frame.nodes.filter {
            LocalWorkflow.normalize(it.label) == LocalWorkflow.normalize(step.target) || it.id == step.target
        }
        if (matches.singleOrNull()?.let { it.selected && !it.editable && !it.password } == true) return true
        val tab = matches.filter { it.clickable && !it.editable }.singleOrNull() ?: return false
        if (tab.selected) return true
        if (frame.app != WorkflowAppRoute.DEGIRO || !frame.contains("Märkte") || !frame.contains("Portfolio")) return false
        val hasHeading = matches.any { !it.clickable && !it.editable && it !== tab }
        return hasHeading && frame.contains("Produkt suchen")
    }
}
