package ch.bob.degirocompanion

import java.util.Locale

/** User-authored local plans only. Screen/OCR/file contents never enter this parser. */
internal enum class WorkflowAction { CLICK, WRITE, WAIT }
internal data class WorkflowStep(val action: WorkflowAction, val target: String, val value: String = "", val expected: String = "", val opensSearch: Boolean = false, val selectsTab: Boolean = false, val namedClick: Boolean = false)
internal data class WorkflowNode(val label: String, val id: String, val editable: Boolean, val clickable: Boolean, val password: Boolean = false, val inputValue: String? = null, val selected: Boolean = false)
internal data class WorkflowFrame(val app: String, val window: Int, val nodes: List<WorkflowNode>, val favoritesPageLayout: Boolean = false) {
    fun contains(text: String) = nodes.any { LocalWorkflow.normalize(it.label) == LocalWorkflow.normalize(text) }
}
internal object LocalWorkflow {
    fun normalize(s: String) = s.trim().lowercase(Locale.GERMAN).replace(Regex("\\s+"), " ")
    private val sensitive = Regex("(?i)(passwort|password|passcode|\\bpin\\b|\\btan\\b|fingerabdruck|biometric|anmelden|sign in|log.?in|kaufen|verkaufen|buy|sell|order|überweisen|transfer money|bezahlen|pay now|löschen|delete|uninstall|deinstallieren|berechtigung|permission|installieren)")
    val biometricWord = Regex("(?iu)fingerabdruck|biometric")
    fun protectionEvidence(frame: WorkflowFrame): Set<String> = buildSet {
        for (node in frame.nodes) {
            if (node.password) add("PASSWORD_FIELD")
            if (VerificationChallenge.detected(node.label)) add("VERIFICATION_CHALLENGE")
            for (match in biometricWord.findAll(node.label)) {
                val word = match.value.lowercase(Locale.ROOT)
                add("WORD_" + word.uppercase(Locale.ROOT))
            }
        }
    }
    fun privateCaptureLabel(text: String) = sensitive.containsMatchIn(text) || VerificationChallenge.detected(text)
    fun safeText(text: String) = text.length in 1..300 && !sensitive.containsMatchIn(text) && !VerificationChallenge.detected(text) && text.none { it.isISOControl() }
    fun allowedApp(app: String): Boolean = (app == "nl.degiro.trader") || Regex("[a-zA-Z][a-zA-Z0-9_]*(\\.[a-zA-Z0-9_]+)+").matches(app) &&
        !listOf("nl.degiro", "com.termux", "com.android.settings", "com.android.systemui", "com.android.packageinstaller", "com.google.android.packageinstaller", "com.samsung.android.biometrics", "ch.bob.degirocompanion").any { app.startsWith(it) }

    fun parse(input: String, maxSteps: Int = 12): List<WorkflowStep>? {
        if (input.length !in 1..5000) return null
        val lines = WorkflowLanguage.goal(input).lines().map { it.trim().replace('„', '"').replace('“', '"').replace('”', '"') }
        if (lines.size !in 1..maxSteps.coerceIn(1, WorkflowOwnerLimits.MAX_STEPS) || lines.any { it.isBlank() }) return null
        return lines.map { raw ->
            // Spoken forms remain exact grammars. Never interpret text read from a screen.
            val naturalClick = Regex("(?:tippe|klicke) auf ([^\"]+) und warte auf ([^\"]+)", RegexOption.IGNORE_CASE).matchEntire(raw)
            val naturalWrite = Regex("schreibe ([^\"]+) in ([^\"]+)", RegexOption.IGNORE_CASE).matchEntire(raw)
            val naturalWait = Regex("warte auf ([^\"]+)", RegexOption.IGNORE_CASE).matchEntire(raw)
            val line = when {
                naturalClick != null -> "Tippe auf \"${naturalClick.groupValues[1]}\" -> \"${naturalClick.groupValues[2]}\""
                naturalWrite != null -> "Schreibe \"${naturalWrite.groupValues[1]}\" in \"${naturalWrite.groupValues[2]}\""
                naturalWait != null -> "Warte auf \"${naturalWait.groupValues[1]}\""
                else -> raw
            }
            val click = Regex("(?:tippe|klicke)(?: auf)? \"([^\"]+)\" (?:->|→) \"([^\"]+)\"", RegexOption.IGNORE_CASE).matchEntire(line)
            val write = Regex("(?:schreibe|tippe) \"([^\"]+)\" in \"([^\"]+)\"", RegexOption.IGNORE_CASE).matchEntire(line)
            val wait = Regex("warte auf \"([^\"]+)\"", RegexOption.IGNORE_CASE).matchEntire(line)
            val openSearch = Regex("""Öffne Suchfeld über "([^"]+)"""", RegexOption.IGNORE_CASE).matchEntire(raw)
            val dynamicWrite = Regex("""Schreibe "([^"]+)" in das erkannte Suchfeld""", RegexOption.IGNORE_CASE).matchEntire(raw)
            val selectTab = Regex("""Wähle Register "([^"]+)"""", RegexOption.IGNORE_CASE).matchEntire(raw)
            val named = Regex("""Suche Schaltfläche "([^"]+)"""", RegexOption.IGNORE_CASE).matchEntire(raw)
            val step = when {
                named != null -> WorkflowStep(WorkflowAction.CLICK, named.groupValues[1], namedClick=true)
                selectTab != null && WorkflowNavigation.isTab(selectTab.groupValues[1]) ->
                    WorkflowStep(WorkflowAction.CLICK, selectTab.groupValues[1], selectsTab=true)
                openSearch != null && WorkflowSearch.safeButton(openSearch.groupValues[1]) ->
                    WorkflowStep(WorkflowAction.CLICK, openSearch.groupValues[1], opensSearch=true)
                dynamicWrite != null -> WorkflowStep(WorkflowAction.WRITE, WorkflowSearch.FIELD, dynamicWrite.groupValues[1])
                click != null -> WorkflowStep(WorkflowAction.CLICK, click.groupValues[1], expected = click.groupValues[2])
                write != null -> WorkflowStep(WorkflowAction.WRITE, write.groupValues[2], value = write.groupValues[1])
                wait != null -> WorkflowStep(WorkflowAction.WAIT, wait.groupValues[1])
                else -> return null
            }
            if (!safeText(step.target) || (step.value.isNotEmpty() && !safeText(step.value)) ||
                (step.expected.isNotEmpty() && !safeText(step.expected))) return null
            step
        }
    }

    fun candidates(step: WorkflowStep, frame: WorkflowFrame): List<Int> {
        if (protected(frame)) return emptyList()
        if (step.action == WorkflowAction.WRITE && step.target == WorkflowSearch.FIELD) return WorkflowSearch.fields(frame)
        if (step.opensSearch && !WorkflowSearch.safeButton(step.target)) return emptyList()
        if (step.selectsTab && !WorkflowNavigation.isTab(step.target)) return emptyList()
        return frame.nodes.indices.filter { i ->
            val n = frame.nodes[i]
            (normalize(n.label) == normalize(step.target) || n.id == step.target ||
                (step.selectsTab && WorkflowNavigation.isTab(n.label) && WorkflowNavigation.isTab(step.target))) &&
                when (step.action) { WorkflowAction.WRITE -> n.editable && n.id.isNotBlank(); WorkflowAction.CLICK -> n.clickable; WorkflowAction.WAIT -> true }
        }
    }
    fun target(step: WorkflowStep, frame: WorkflowFrame): Int? = candidates(step, frame).singleOrNull()
    fun protected(frame: WorkflowFrame) = frame.nodes.any { it.password || biometricWord.containsMatchIn(it.label) || VerificationChallenge.detected(it.label) }
}

/** Exactly-once actions; only observation is retried. Failed/uncertain clicks are never replayed. */
internal class WorkflowRun(val app: String, steps: List<WorkflowStep>, val started: Long,
    private val limits: WorkflowOwnerLimits = WorkflowOwnerLimits(), private val requireTabClick: Boolean = false, private val favoritesDeadline: Long? = null,
    private val verifyFavoritesView: Boolean = false) {
    var steps = steps.toList(); private set
    private var recoveredRoute = false
    private var extendedVerification = false
    private var repeatedTab = false
    private var marketSeenAt: Long? = null
    var correction = ""; private set

    fun recoverMissing(frame: WorkflowFrame, now: Long, routes: () -> List<List<WorkflowStep>>) {
        if (finished || recoveredRoute || issuedAt != null || now - lastProgress < 1500 ||
            frame.app != app || LocalWorkflow.protected(frame)) return
        val target = steps[index]
        if (target.action == WorkflowAction.WAIT || LocalWorkflow.candidates(target, frame).isNotEmpty()) return
        val remaining = steps.drop(index)
        val route = WorkflowApproach.prepare(remaining, frame, routes()) ?: return
        if (route.size <= remaining.size || index + route.size > limits.maxSteps) return
        steps = steps.take(index) + route
        recoveredRoute = true
        correction = "Ziel fehlt · geprüfter Zwischenweg über " + route.first().target
    }

    var index = 0; private set
    var status = "Warte auf die gewählte App"; private set
    var finished = false; private set
    val countsFavorites = app == WorkflowAppRoute.DEGIRO && steps.any { it.selectsTab && WorkflowNavigation.isTab(it.target) }
    var favoritesClickAttempts = 0; private set
    var clickAttempts = 0; private set
    var clicksAccepted = 0; private set
    var clicksRejected = 0; private set
    fun dispatchClick(step: WorkflowStep, click: () -> Boolean): Boolean {
        clickAttempts++
        if (countsFavorites && step.selectsTab && WorkflowNavigation.isTab(step.target)) favoritesClickAttempts++
        val accepted = click()
        if (accepted) clicksAccepted++ else clicksRejected++
        return accepted
    }
    // The device service can briefly defer a repeat while its independent visual
    // target is being verified. Destination checks and overall timeout still run.
    var requireTabDestination = false
    var deferTabRetry = false
    var confirmedTabClick = false; private set
    private var issuedAt: Long? = null
    private var lastFavoritesLayoutWindow: Int? = null
    private var baseline: WorkflowFrame? = null
    private val postClickEvidence = mutableSetOf<String>()
    private var lastProgress = started
    private var seenTarget = false
    private var expectedId = ""
    private var expectedIndex = -1
    init { if (steps.size !in 1..limits.maxSteps) stop("Auftrag über eingestellter Schrittgrenze") }
    fun stop(reason: String) { finished = true; status = reason }
    fun resumeAfterCapture(paused: Long) {
        lastFavoritesLayoutWindow = null
        lastProgress += paused
        marketSeenAt = null
    }
    fun observePostClick(frame:WorkflowFrame?):Set<String> {
        if (frame?.app != app) lastFavoritesLayoutWindow = null
        val step=steps.getOrNull(index) ?: return emptySet()
        val before=baseline ?: return emptySet()
        if (finished || issuedAt==null || step.action!=WorkflowAction.CLICK || !step.selectsTab) return emptySet()
        return WorkflowNavigation.postClickEvidence(step,before,frame).filterTo(linkedSetOf()) { postClickEvidence.add(it) }
    }
    fun tick(frame: WorkflowFrame?, now: Long, unlocked: Boolean, act: (WorkflowStep, Int) -> Boolean) {
        if (finished) return
        if (!unlocked) return stop("Gestoppt: Bildschirm gesperrt")
        val timedFavorites = favoritesDeadline != null && app == WorkflowAppRoute.DEGIRO &&
            steps.last().selectsTab && WorkflowNavigation.isTab(steps.last().target)
        if (timedFavorites && now >= favoritesDeadline!!) return stop("Zeitlimit: Zehn Minuten beendet · Favoriten nicht bestätigt")
        val testingTab = timedFavorites && steps[index].selectsTab
        if (!testingTab && !extendedVerification && app == WorkflowAppRoute.DEGIRO && steps.singleOrNull()?.selectsTab == true &&
            issuedAt != null && now - lastProgress > limits.stepTimeoutMs && now - started <= limits.sessionMs) {
            extendedVerification = true
            lastProgress = now
            marketSeenAt = null
            correction = "Automatische Nachprüfung · Bob liest die DEGIRO-Ansicht erneut"
            status = correction
        }
        if ((!timedFavorites && now - started > limits.sessionMs) || (!testingTab && now - lastProgress > limits.stepTimeoutMs)) {
            val reason = when {
                !steps[index].selectsTab -> "Ergebnis nicht bestätigt (Schritt ${index + 1})"
                issuedAt == null -> "Favoriten nicht als bedienbaren Reiter erkannt. Bob hat keinen Klick ausgelöst."
                else -> "Bob hat den Favoriten-Klick ausgelöst. Die Auswahl wurde von Android nicht bestätigt."
            }
            return stop("Zeitlimit: $reason")
        }
        if (frame == null) return
        if (frame.app != app) {
            if (seenTarget) stop("Gestoppt: andere App im Vordergrund")
            return
        }
        seenTarget = true
        if (LocalWorkflow.protected(frame)) return stop("Gestoppt: geschützte Ansicht; keine Aktion")
        val step = steps[index]
        if (issuedAt != null) {
            val verified = when (step.action) {
                WorkflowAction.CLICK -> (frame != baseline || (requireTabClick && step.selectsTab && now > issuedAt!!)) && when {
                    step.selectsTab && verifyFavoritesView -> WorkflowNavigation.postClickState(step, frame).let {
                        val before = baseline?.let { prior -> WorkflowNavigation.postClickState(step, prior) }
                        val changedToFavorites = frame.favoritesPageLayout && baseline?.let { previous ->
                            !previous.favoritesPageLayout && WorkflowNavigation.marketPage(previous)
                        } == true
                        val stablePage = changedToFavorites && lastFavoritesLayoutWindow == frame.window
                        lastFavoritesLayoutWindow = if (changedToFavorites) frame.window else null
                        (it.targetSelected && it.destinationVisible && before != it) || stablePage
                    }
                    step.selectsTab -> if (requireTabDestination) WorkflowNavigation.postClickState(step, frame).destinationVisible
                        else WorkflowNavigation.selected(step, frame)
                    step.opensSearch -> WorkflowSearch.fields(frame).size == 1
                    step.namedClick -> {
                        val previous = baseline
                        val target = LocalWorkflow.target(step,frame)
                        val selectedNow = target != null && frame.nodes[target].selected &&
                            previous?.nodes?.getOrNull(expectedIndex)?.selected == false
                        selectedNow || (target == null && previous != null &&
                            frame.nodes.any { !it.editable && it.label.isNotBlank() && !previous.contains(it.label) } &&
                            frame.nodes.none { LocalWorkflow.normalize(it.label) == LocalWorkflow.normalize(step.target) || it.id == step.target })
                    }
                    else -> frame.contains(step.expected)
                }
                WorkflowAction.WRITE -> {
                    val candidates = frame.nodes.withIndex().filter { it.value.editable &&
                        if (expectedId.isNotBlank()) it.value.id == expectedId else it.index == expectedIndex && frame.window == baseline?.window }
                    candidates.singleOrNull()?.value?.inputValue == step.value
                }
                WorkflowAction.WAIT -> frame.contains(step.target)
            }
            if (verified) {
                if (step.selectsTab) confirmedTabClick = true
                advance(now)
            } else if (step.selectsTab && app == WorkflowAppRoute.DEGIRO && (!repeatedTab || testingTab)) {
                // Repeat only this idempotent navigation, after the wrong destination is observed
                // continuously. Changing prices alone say nothing about the selected register.
                val markedMarket = frame.nodes.filter { it.selected && !it.editable &&
                    LocalWorkflow.normalize(it.label) in setOf("markt", "märkte", "markets") }.singleOrNull()
                val marketPage = WorkflowNavigation.marketPage(frame)
                if ((markedMarket == null && !marketPage) || frame.window != baseline?.window || LocalWorkflow.target(step, frame) == null) {
                    marketSeenAt = null
                } else {
                    val since = marketSeenAt ?: now
                    marketSeenAt = since
                    if (now - since >= 2000 && (!testingTab || now - issuedAt!! >= 10_000L)) {
                        if (testingTab && deferTabRetry) return
                        repeatedTab = true
                        baseline = frame
                        issuedAt = now
                        postClickEvidence.clear()
                        correction = "Markt weiterhin ausgewählt · Favoriten erneut öffnen"
                        status = correction
                        val node = LocalWorkflow.target(step,frame) ?: return
                        if (!act(step,node)) stop("Aktion abgelehnt; kein weiterer Favoriten-Klick")
                    }
                }
            }
            return
        }
        if (step.action == WorkflowAction.WAIT) {
            if (frame.contains(step.target)) advance(now)
            return
        }
        if (step.selectsTab && !requireTabClick && WorkflowNavigation.selected(step, frame)) {
            advance(now)
            return
        }
        val matches = LocalWorkflow.candidates(step, frame)
        if (matches.isEmpty()) { status = "Warte auf eindeutiges Ziel: ${step.target}"; return }
        val node = matches.singleOrNull() ?: return stop("Ziel ist mehrdeutig: ${step.target}")
        // A click needs a NEW expected observation, not text already present beforehand.
        if (step.action == WorkflowAction.CLICK && !step.selectsTab && !step.namedClick && (if (step.opensSearch)
            WorkflowSearch.fields(frame).isNotEmpty() else frame.contains(step.expected)))
            return stop("Ergebnis schon sichtbar: Bitte ein eindeutiges neues Klick-Ergebnis angeben")
        baseline = frame; expectedId = frame.nodes[node].id; expectedIndex = node
        issuedAt = now
        postClickEvidence.clear()
        status = "Schritt ${index + 1}: Aktion angefordert; prüfe Ergebnis"
        if (!act(step, node)) stop("Aktion abgelehnt; kein automatischer Wiederholungsklick")
    }
    private fun advance(now: Long) {
        index++; marketSeenAt = null; issuedAt = null; baseline = null; lastProgress = now
        if (index == steps.size) stop("Erfolgreich: alle $index Schritte am Bildschirm bestätigt")
        else status = "Schritt $index bestätigt; weiter mit ${index + 1}"
    }
}
