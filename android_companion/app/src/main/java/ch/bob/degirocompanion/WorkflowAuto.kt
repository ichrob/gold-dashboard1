package ch.bob.degirocompanion

/** Only a reviewed fixed navigation vocabulary may leave the device automatically. */
internal object WorkflowAuto {
    val labels = setOf("suche", "suchen", "search", "suchbegriff", "suchfeld", "search query", "search field", "filter", "filtern")
    private val ids = setOf("search", "search_src_text", "search_field", "search_input", "search_edit_text", "search_view", "search_button", "search_query", "query", "filter")
    fun context(frame: WorkflowFrame): List<WorkflowNode> {
        if (!LocalWorkflow.allowedApp(frame.app) || LocalWorkflow.protected(frame)) return emptyList()
        return frame.nodes.filter { !it.password }.mapNotNull { n ->
            val label = if (!n.editable && LocalWorkflow.normalize(n.label) in labels) n.label else ""
            val id = if (n.id.substringAfterLast('/').lowercase() in ids && WorkflowAiPolicy.safe(n.id)) n.id else ""
            if ((label.isBlank() && id.isBlank()) || (n.editable && id.isBlank())) null
            else WorkflowNode(label, id, n.editable, n.clickable)
        }.distinct().take(24)
    }
    fun local(rawGoal: String, frame: WorkflowFrame, maxSteps: Int = 12): List<WorkflowStep>? {
        val goal = WorkflowLanguage.goal(rawGoal)
        // Explicit commands are owner-authored, not inferred from on-screen text.
        val explicit = LocalWorkflow.parse(goal, maxSteps)
        if (explicit != null && (explicit.size > 1 ||
            explicit.all { LocalWorkflow.target(it, frame) != null || it.action == WorkflowAction.WAIT }))
            return explicit
        WorkflowMessage.resolve(goal, frame.nodes.filter { !it.password }.map { it.label })?.let { commands ->
            LocalWorkflow.parse(commands, maxSteps)?.let { return it }
        }
        val write = Regex("""schreibe (.+?) in (?:das |die |den )?(?:suchfeld|suche|suchbegriff)""", RegexOption.IGNORE_CASE).matchEntire(goal.trim()) ?: return null
        val value = write.groupValues[1].trim().removeSurrounding("\"")
        if (!WorkflowAiPolicy.safe(value)) return null
        val fields = WorkflowSearch.fields(frame)
        if (fields.size > 1) return null
        if (fields.size == 1) return listOf(WorkflowStep(WorkflowAction.WRITE, WorkflowSearch.FIELD, value))
        val button = WorkflowSearch.buttons(frame).singleOrNull() ?: return null
        return listOf(WorkflowStep(WorkflowAction.CLICK, frame.nodes[button].label, opensSearch=true),
            WorkflowStep(WorkflowAction.WRITE, WorkflowSearch.FIELD, value))
    }
    fun autoPlan(rawGoal: String, nodes: List<WorkflowNode>, steps: List<WorkflowStep>): Boolean {
        val goal = WorkflowLanguage.goal(rawGoal)
        if (!WorkflowAiPolicy.valid(goal, nodes, steps)) return false
        // A partial navigation proposal must not count as a completed writing goal.
        val writeGoal = Regex("""schreibe (.+?)(?: in .+)?""", RegexOption.IGNORE_CASE).matchEntire(goal.trim())
        val explicit = LocalWorkflow.parse(goal)
        if (writeGoal == null && explicit == null) return false
        if (writeGoal == null && explicit != steps) return false
        if (writeGoal != null) {
            val requested = writeGoal.groupValues[1].trim().removeSurrounding("\"")
            if (steps.lastOrNull { it.action == WorkflowAction.WRITE }?.value != requested) return false
        }
        // Automatically inferred clicks are navigation only. New unobserved targets
        // require the manual reviewed editor; model text cannot enlarge the vocabulary.
        return steps.all { s ->
            when (s.action) {
                WorkflowAction.CLICK -> nodes.any { it.clickable && (s.target == it.id || s.target == it.label) } &&
                    LocalWorkflow.normalize(s.expected) in labels
                WorkflowAction.WRITE -> nodes.any { it.editable && it.id.isNotBlank() && s.target == it.id }
                WorkflowAction.WAIT -> LocalWorkflow.normalize(s.target) in labels || s.target in goal
            }
        }
    }
}

/** Stable-screen detector, bounded even when frames never settle. */
internal class WorkflowAutoObservation(val app: String, val started: Long, private val tab: WorkflowStep? = null, private val timeoutMs: Long = 20_000L) {
    var seen = false; private set
    var done = false; private set
    var reason = ""; private set
    private var previous: WorkflowFrame? = null
    private var pausedMs = 0L
    fun resumeAfterPrompt(duration: Long) { pausedMs += duration; interruptStability() }
    private var since = started
    fun interruptStability() { previous = null }
    fun stop(why: String) { done = true; reason = why }
    fun next(frame: WorkflowFrame?, now: Long, unlocked: Boolean): WorkflowFrame? {
        if (done) return null
        if (!unlocked) { stop("Bildschirm gesperrt"); return null }
        if (now - started - pausedMs > timeoutMs) { stop("Kein stabiler, lesbarer Bildschirm erkannt"); return null }
        if (frame == null) return null
        if (frame.app != app) {
            if (seen) stop("Andere App im Vordergrund")
            return null
        }
        seen = true
        if (LocalWorkflow.protected(frame)) { stop("Geschützte Ansicht"); return null }
        if (frame.nodes.isEmpty()) { previous = null; return null }
        // A live quote may change on every poll while the requested navigation control stays put.
        // Compare its identity in the same window, then return the complete current frame for execution.
        val target = tab?.takeIf { it.namedClick || (frame.app == WorkflowAppRoute.DEGIRO && it.selectsTab &&
            it.action == WorkflowAction.CLICK && WorkflowNavigation.isTab(it.target)) }
        val index = target?.let { LocalWorkflow.target(it, frame) ?: WorkflowApproach.menuStep(it, frame)?.let { menu -> LocalWorkflow.target(menu, frame) } }
        val observed = when {
            index != null -> frame.copy(nodes = listOf(frame.nodes[index]))
            target?.selectsTab == true -> frame.copy(nodes = emptyList())
            else -> frame
        }
        if (previous != observed) { previous = observed; since = now; return null }
        if (now - since < 1_000) return null
        done = true
        return frame
    }
}

/** Pause on a transient Android window without reading its contents or dispatching an action. */
internal class WorkflowForegroundWait {
    private var since: Long? = null
    fun favoritesWindow(observed: String, ownPackage: String): String = when (observed) {
        "" -> "FAVORITES_WINDOW_MISSING"
        "com.samsung.android.app.smartcapture" -> "FAVORITES_WINDOW_CAPTURE"
        ownPackage -> "FAVORITES_WINDOW_BOB"
        "com.android.systemui" -> "FAVORITES_WINDOW_SYSTEM"
        else -> "FAVORITES_WINDOW_OTHER"
    }
    private var captureOnly = true
    fun expired(now: Long, favoritesCapture: Boolean = false): Boolean {
        captureOnly = captureOnly && favoritesCapture
        val start = since ?: now.also { since = it }
        return now - start >= (if (captureOnly) 12_000L else 2500L)
    }
    fun captureDuration(now: Long): Long = if (captureOnly) since?.let { now - it } ?: 0L else 0L
    fun reset() { since = null; captureOnly = true }
}
