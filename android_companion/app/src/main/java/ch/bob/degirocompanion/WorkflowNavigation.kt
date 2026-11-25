package ch.bob.degirocompanion

/** Confirm the named register by its selected control or by the DEGIRO destination view. */
internal object WorkflowNavigation {
    fun isTab(label: String) = LocalWorkflow.normalize(label) in setOf("favoriten", "favorites", "watchlist")

    fun selected(step: WorkflowStep, frame: WorkflowFrame): Boolean {
        if (!isTab(step.target) || LocalWorkflow.protected(frame)) return false
        val matches = frame.nodes.filter {
            LocalWorkflow.normalize(it.label) == LocalWorkflow.normalize(step.target) || it.id == step.target
        }
        if (matches.singleOrNull()?.let { it.selected && !it.editable && !it.password } == true) return true
        val tab = matches.filter { it.clickable && !it.editable }.singleOrNull() ?: return false
        if (frame.app != WorkflowAppRoute.DEGIRO || !frame.contains("Märkte") || !frame.contains("Portfolio")) return false
        val hasHeading = matches.any { !it.clickable && !it.editable && it !== tab }
        return hasHeading && frame.contains("Produkt suchen")
    }
}
