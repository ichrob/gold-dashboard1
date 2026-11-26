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

    // This is a read-only classification for the explicitly requested Favorites tab.
    // It never makes a different button, order, credential or destructive action executable.
    private val formMarker = Regex("(?iu)order bestätigen|confirm order|orderzusammenfassung|orderdetails|orderübersicht|orderart|ordertyp|limitpreis|stückzahl|anzahl kaufen|order summary")
    private val identityMarker = Regex("(?iu)passwort|password|passcode|\\bpin\\b|\\btan\\b|anmelden|sign in|log.?in|fingerabdruck|biometric")
    enum class Region { OUTSIDE, OVERLAP, UNKNOWN }
    data class NavigationBox(val left:Int,val top:Int,val right:Int,val bottom:Int) {
        val valid get() = left < right && top < bottom
        fun contains(other:NavigationBox) = valid && other.valid && left<=other.left &&
            top<=other.top && right>=other.right && bottom>=other.bottom
        fun intersects(other:NavigationBox) = valid && other.valid && left<other.right &&
            other.left<right && top<other.bottom && other.top<bottom
    }
    fun navigationRegion(window:NavigationBox, control:NavigationBox, focused:Boolean):Region {
        if (focused || !window.contains(control)) return Region.UNKNOWN
        val strip=window.copy(top=window.top+(window.bottom-window.top)*3/4)
        return if (control.intersects(strip)) Region.OVERLAP else Region.OUTSIDE
    }
    private val isolatedMarketControls=setOf("kaufen","verkaufen","buy","sell","order platzieren","place order","alle löschen","clear all")
    // A closed diagnostic vocabulary, never the original label, identifier or coordinates.
    fun actionEvidence(raw:WorkflowFrame, region:(Int)->Region):Set<String> = buildSet {
        for ((i,node) in raw.nodes.withIndex()) {
            if (!node.clickable || !LocalWorkflow.privateCaptureLabel(node.label)) continue
            val label=LocalWorkflow.normalize(node.label)
            if (label in setOf("order","orders")) continue
            val family=when {
                identityMarker.containsMatchIn(label) -> "IDENTITY"
                formMarker.containsMatchIn(label) -> "FORM"
                label in setOf("kaufen","verkaufen","buy","sell") -> "TRADE"
                label in setOf("order platzieren","place order") -> "LAUNCHER"
                label in setOf("alle löschen","clear all") -> "CLEAR"
                else -> "OTHER"
            }
            add("VISUAL_ACTION_"+family)
            add("VISUAL_ACTION_REGION_"+region(i).name)
        }
    }
    fun marketVisualBlock(raw: WorkflowFrame, region:(Int)->Region = { Region.UNKNOWN }): String? {
        if (raw.app != WorkflowAppRoute.DEGIRO || !marketPage(raw) || !raw.contains("Portfolio"))
            return "VISUAL_MARKET_MISSING"
        if (LocalWorkflow.protected(raw)) return "VISUAL_PROTECTED"
        if (LoginDialogPolicy.modalEvidence(raw.nodes.map { it.label }.toSet()) ||
            raw.nodes.any { formMarker.containsMatchIn(it.label) || identityMarker.containsMatchIn(it.label) ||
                VerificationChallenge.detected(it.label) }) return "VISUAL_FORM_BLOCK"
        // Only the exact empty Markets search prompt is a recognized non-secret editor.
        // The device service additionally requires it to be unfocused and outside the OCR strip.
        if (raw.nodes.any { it.editable && (LocalWorkflow.normalize(it.label) != "mit namen, isin oder symbol suchen" ||
                it.inputValue != "") }) return "VISUAL_INPUT_BLOCK"
        val recent = raw.contains("Nach Produkttyp durchsuchen") || (raw.contains("Zuletzt") && raw.contains("Alle löschen"))
        val orderLauncher = raw.nodes.filter { LocalWorkflow.normalize(it.label) in setOf("order platzieren","place order") }
        for ((i,node) in raw.nodes.withIndex()) {
            if (!LocalWorkflow.privateCaptureLabel(node.label)) continue
            val label = LocalWorkflow.normalize(node.label)
            if (label in setOf("order","orders")) continue
            // Exact ordinary navigation-adjacent controls in the independently identified
            // Markets landing; never click these, never ignore a form/credential marker.
            if (recent && !node.editable && label == "alle löschen") continue
            if (recent && !node.editable && orderLauncher.size == 1 && label in setOf("order platzieren","place order")) continue
            if (!node.editable && !node.clickable && label in setOf("kaufen","verkaufen","buy","sell")) continue
            // A known action elsewhere on the verified market page is NOT a target
            // for this task. It may coexist with a strictly separate bottom strip.
            // A duplicated launcher or any unclassified action remains blocked.
            if (node.clickable && !node.editable && !node.password &&
                label in isolatedMarketControls && region(i)==Region.OUTSIDE &&
                (label !in setOf("order platzieren","place order") || orderLauncher.size==1)) continue
            return if (node.clickable) "VISUAL_ACTION_BLOCK" else "VISUAL_LABEL_BLOCK"
        }
        return null
    }

    // An accepted accessibility click is not proof of a destination change. Only the
    // explicitly started favorites repair may try a second, visually corroborated route.
    // Use raw observations for all safety checks, and the SAME resolved navigation
    // nodes that are used by the normal click path for target identification.
    fun visualRetryBlock(raw: WorkflowFrame, resolved: WorkflowFrame,
        attempts: Int, visualAttempts: Int, region:(Int)->Region = { Region.UNKNOWN }): String? {
        if (raw.app != WorkflowAppRoute.DEGIRO || resolved.app != raw.app ||
            resolved.window != raw.window || resolved.nodes.size != raw.nodes.size) return "VISUAL_CONTEXT"
        if (attempts < 2) return "VISUAL_TOO_EARLY"
        if (visualAttempts >= 3) return "VISUAL_LIMIT"
        if (LocalWorkflow.protected(raw) || LocalWorkflow.protected(resolved)) return "VISUAL_PROTECTED"
        marketVisualBlock(raw,region)?.let { return it }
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
