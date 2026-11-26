package ch.bob.degirocompanion

/** Confirm the named register by its selected control or by the DEGIRO destination view. */
internal object WorkflowNavigation {
    const val TEST_DURATION_MS = 600_000L
    fun nodeLabel(text: CharSequence?, hint: CharSequence?, description: CharSequence?): String {
        val label = text?.takeUnless { it.isBlank() } ?: hint?.takeUnless { it.isBlank() } ?: description
        return label?.take(500)?.toString().orEmpty()
    }

    fun marketPage(frame: WorkflowFrame) = frame.contains("Märkte") && frame.contains("News") && frame.contains("Terminkalender") &&
        frame.contains("Indizes") && frame.contains("Mit Namen, ISIN oder Symbol suchen") && !frame.contains("Produkt suchen")

    // An accepted accessibility click is not proof of a destination change. Only the
    // explicitly started favorites repair may try a second, visually corroborated route.
    // Use raw observations for all safety checks, and the SAME resolved navigation
    // nodes that are used by the normal click path for target identification.
    fun visualRetryBlock(raw: WorkflowFrame, resolved: WorkflowFrame,
        attempts: Int, visualAttempts: Int): String? {
        if (raw.app != WorkflowAppRoute.DEGIRO || resolved.app != raw.app ||
            resolved.window != raw.window || resolved.nodes.size != raw.nodes.size) return "VISUAL_CONTEXT"
        if (attempts < 2) return "VISUAL_TOO_EARLY"
        if (visualAttempts >= 3) return "VISUAL_LIMIT"
        if (LocalWorkflow.protected(raw) || LocalWorkflow.protected(resolved)) return "VISUAL_PROTECTED"
        if (!marketPage(raw) || !raw.contains("Portfolio")) return "VISUAL_MARKET_MISSING"
        if (raw.nodes.any { it.password || it.editable ||
            (it.label.isNotBlank() && LocalWorkflow.privateCaptureLabel(it.label) &&
                LocalWorkflow.normalize(it.label) !in setOf("order", "orders")) }) return "VISUAL_SENSITIVE"
        val tabs = resolved.nodes.withIndex().filter { isTab(it.value.label) && it.value.clickable }
        val tab = tabs.singleOrNull() ?: return "VISUAL_TARGET_AMBIGUOUS"
        val original = raw.nodes[tab.index]
        if (!original.clickable || original.editable || original.password ||
            tab.value.editable || tab.value.password) return "VISUAL_TARGET_AMBIGUOUS"
        if (tab.value.selected) return "VISUAL_ALREADY_SELECTED"
        return null
    }
    fun canRetryVisually(frame: WorkflowFrame, attempts: Int, visualAttempts: Int): Boolean =
        visualRetryBlock(frame, frame, attempts, visualAttempts) == null


    fun blockedEvidence(frame: WorkflowFrame): Set<String> = LocalWorkflow.protectionEvidence(frame)

    // Only the requested tab may receive an action in this DEGIRO view.
    fun favoritesFrame(frame: WorkflowFrame, children: (Int) -> List<Int>? = { emptyList() }): WorkflowFrame {
        if (frame.app != WorkflowAppRoute.DEGIRO || LocalWorkflow.protected(frame)) return frame
        val resolved = resolveContainers(frame, children)
        if (frame.nodes.none { it.label.isNotBlank() && !LocalWorkflow.safeText(it.label) }) return resolved
        return resolved.copy(nodes = resolved.nodes.map { node ->
            if (node.editable || (node.clickable && !isTab(node.label)))
                node.copy(clickable=false, editable=false, inputValue=null)
            else node
        })
    }

    data class Caption(val text: String, val x: Int, val y: Int, val height: Int)
    fun visualTab(words: List<Caption>, width: Int, height: Int): Caption? {
        val row = words.filter { it.x in 0 until width && it.y in height * 3 / 4 until height && it.height > 0 }
        val tab = row.singleOrNull { isTab(it.text) } ?: return null
        fun aligned(word: Caption) = kotlin.math.abs(word.y - tab.y) <= maxOf(word.height, tab.height)
        val left = row.any { aligned(it) && it.x < tab.x && LocalWorkflow.normalize(it.text) in setOf("märkte","markte","markets") }
        val right = row.any { aligned(it) && it.x > tab.x && LocalWorkflow.normalize(it.text) in setOf("portfolio","inbox") }
        return tab.takeIf { left && right }
    }

    fun isTab(label: String) = LocalWorkflow.normalize(label) in setOf("favoriten", "favorites", "watchlist")

    // Some Android tab bars expose the caption and the clickable container as separate nodes.
    // Only transfer the caption within a fully visible, unambiguous tab in DEGIRO's navigation.
    fun resolveContainers(frame: WorkflowFrame, children: (Int) -> List<Int>?): WorkflowFrame {
        if (frame.app != WorkflowAppRoute.DEGIRO || frame.nodes.none { isTab(it.label) } || LocalWorkflow.protected(frame)) return frame
        val nodes = frame.nodes.toMutableList()
        for ((index, control) in frame.nodes.withIndex()) {
            if (!control.clickable || (control.label.isNotBlank() && !isTab(control.label)) || control.editable || control.password) continue
            // Discover the actual nesting at runtime. Reject the whole branch if any
            // descendant is hidden, interactive, ambiguous or outside the search budget.
            val pending = java.util.ArrayDeque<Pair<Int,Int>>()
            pending.add(index to 0)
            val seen = mutableSetOf(index)
            var caption: Int? = null
            var valid = true
            while (pending.isNotEmpty() && valid) {
                val (parent, depth) = pending.removeFirst()
                val group = children(parent)
                if (group == null || group.size > 4) { valid = false; break }
                for (child in group) {
                    val node = frame.nodes.getOrNull(child)
                    if (node == null || !seen.add(child) || seen.size > 32 || depth >= 5 ||
                        node.clickable || node.editable || node.password) { valid = false; break }
                    if (node.label.isNotBlank()) {
                        if (caption != null || !isTab(node.label)) { valid = false; break }
                        caption = child
                    }
                    pending.add(child to depth + 1)
                }
            }
            if (!valid || caption == null) continue
            val label = frame.nodes[caption]
            if (!isTab(label.label) || (control.label.isNotBlank() &&
                LocalWorkflow.normalize(control.label) != LocalWorkflow.normalize(label.label))) continue
            nodes[index] = control.copy(label=label.label, selected=control.selected || label.selected)
            // The caption belongs to the control. It is not a separate page heading.
            nodes[caption] = label.copy(label="", selected=false)
        }
        return frame.copy(nodes=nodes)
    }

    fun selected(step: WorkflowStep, frame: WorkflowFrame): Boolean {
        if (!isTab(step.target) || LocalWorkflow.protected(frame)) return false
        val matches = frame.nodes.filter {
            isTab(it.label) || it.id == step.target
        }
        if (matches.singleOrNull()?.let { it.selected && !it.editable && !it.password } == true) return true
        val tab = matches.filter { it.clickable && !it.editable }.singleOrNull() ?: return false
        if (tab.selected) return true
        if (frame.app != WorkflowAppRoute.DEGIRO || !frame.contains("Märkte") || !frame.contains("Portfolio")) return false
        val hasHeading = matches.any { !it.clickable && !it.editable && it !== tab }
        return hasHeading && frame.contains("Produkt suchen")
    }
}
