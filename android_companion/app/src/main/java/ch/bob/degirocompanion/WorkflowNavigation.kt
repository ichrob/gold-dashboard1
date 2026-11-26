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

    private val credentialPrompt = Regex(
        """(?iu)\b(?:passwort|password|passcode|pin|tan|fingerabdruck|biometric|anmelden|login|log in|sign in)\b"""
    )
    private val bindingOrder = Regex("""(?iu)\b(?:order (?:bestätigen|platzieren)|(?:confirm|place) order)\b""")

    fun blockedEvidence(frame: WorkflowFrame): Set<String> = LocalWorkflow.protectionEvidence(frame) + buildSet {
        if (frame.nodes.none { isTab(it.label) } && !marketPage(frame)) add("NO_NAV_ANCHOR")
        if (frame.nodes.any { bindingOrder.containsMatchIn(it.label) }) add("BINDING_ORDER")
    }

    // Preserve node indices for Android dispatch. Only a resolved Favorites control
    // is actionable in this view, regardless of unrelated labels in the window.
    fun favoritesFrame(frame: WorkflowFrame, children: (Int) -> List<Int>? = { emptyList() }): WorkflowFrame {
        if (frame.app != WorkflowAppRoute.DEGIRO) return frame
        if (!LocalWorkflow.protected(frame)) return resolveContainers(frame, children)
        if ((frame.nodes.none { isTab(it.label) } && !marketPage(frame)) || frame.nodes.any {
            it.password || credentialPrompt.containsMatchIn(it.label) || VerificationChallenge.detected(it.label) ||
                bindingOrder.containsMatchIn(it.label)
        }) return frame
        val markers = setOf("märkte", "portfolio", "news", "terminkalender", "indizes", "mit namen, isin oder symbol suchen", "produkt suchen")
        val structural = frame.copy(nodes = frame.nodes.map { node ->
            val label = when {
                isTab(node.label) || LocalWorkflow.normalize(node.label) in markers -> node.label
                node.label.isBlank() -> ""
                else -> "·"
            }
            node.copy(label=label, id="", inputValue=null)
        })
        val resolved = resolveContainers(structural, children)
        return resolved.copy(nodes = resolved.nodes.map { node ->
            node.copy(clickable=node.clickable && !node.editable && isTab(node.label), editable=false)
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
