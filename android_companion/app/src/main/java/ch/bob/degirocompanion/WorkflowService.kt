package ch.bob.degirocompanion

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.AccessibilityServiceInfo
import android.app.KeyguardManager
import android.graphics.Bitmap
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.Display
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.latin.TextRecognizerOptions

/** Locally started service; automatic cloud proposals require a per-app owner opt-in. */
class WorkflowService : AccessibilityService() {
    companion object {
        internal var instance: WorkflowService? = null
        internal var run: WorkflowRun? = null
        internal var observation: WorkflowFrame? = null
        internal var observationAt = 0L
        internal var epoch = 0
        internal var screenshotText = ""
        internal var message = "Kein Auftrag aktiv"
        internal var demonstrationAllEvents = 0
        internal var demonstrationEvents = 0
        internal var demonstrationCheck = "NONE"
        internal var demonstrationChoices: Map<Int, List<String>> = emptyMap()
        internal var demonstrationError = ""
        internal var demonstrationDraft: Pair<String, List<WorkflowStep>>? = null
        internal fun endDemonstration() { instance?.let { if (it.demonstration != null) it.finish("Vormachen beendet · Entwurf prüfen") } }
        internal fun stop() { WorkflowLoginHandoff.clear(); epoch++; instance?.finish("Gestoppt"); run?.stop("Gestoppt"); run = null; observation = null; screenshotText = "" }
    }
    internal data class ObservationStage(val app: String, val steps: List<WorkflowStep>)
    private data class ObservationChain(val stages: List<ObservationStage>, val index: Int, val deadline: Long)
    private var observationChain: ObservationChain? = null
    private val handler = Handler(Looper.getMainLooper())
    private var learnedRoutes: List<List<WorkflowStep>>? = null
    private val windowListFlag = AccessibilityServiceInfo.FLAG_RETRIEVE_INTERACTIVE_WINDOWS
    private val foregroundWait = WorkflowForegroundWait()
    private var suppressProgress = false
    private var progressView: android.widget.TextView? = null
    private fun showProgress(text: String) {
        if (suppressProgress) return
        progressView?.let { if (it.text != text) it.text = text; return }
        val view = android.widget.TextView(this).apply {
            setTextColor(android.graphics.Color.WHITE)
            setBackgroundColor(0xDB263238.toInt())
            setPadding(12, 5, 12, 5)
            textSize = 12f
            importantForAccessibility = android.view.View.IMPORTANT_FOR_ACCESSIBILITY_NO
            this.text = text
        }
        val manager = getSystemService(WINDOW_SERVICE) as android.view.WindowManager
        val params = android.view.WindowManager.LayoutParams(
            (resources.displayMetrics.widthPixels * 0.75f).toInt(),
            android.view.WindowManager.LayoutParams.WRAP_CONTENT,
            android.view.WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            android.view.WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                android.view.WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE,
            android.graphics.PixelFormat.TRANSLUCENT
        ).apply { gravity = android.view.Gravity.TOP or android.view.Gravity.END }
        runCatching { manager.addView(view, params) }.onSuccess { progressView = view }
    }
    private fun clearProgress() {
        progressView?.let { view ->
            val manager = getSystemService(WINDOW_SERVICE) as android.view.WindowManager
            runCatching { manager.removeViewImmediate(view) }
        }
        progressView = null
    }
    private var selected = ""
    internal fun hasActiveSession(): Boolean = selected.isNotEmpty()
    private data class StopLossPortfolioRun(val started: Long, val startedElapsed: Long = SystemClock.elapsedRealtime(),
        var attempts: Int = 0, var accepted: Int = 0, var code: String = "PORTFOLIO_NOT_CONFIRMED",
        var detailAttempted: Boolean = false, var evidence: String = "", var savedProgress: String = "",
        var portfolio: StopLossObservation.Evidence<StopLossProductTest.Portfolio>? = null)
    private fun stopLossLocalFrame(root: AccessibilityNodeInfo, refs: List<AccessibilityNodeInfo>) =
        WorkflowFrame(root.packageName?.toString().orEmpty(), root.windowId, refs.map {
            WorkflowNode(if (it.isPassword) "" else WorkflowNavigation.nodeLabel(it.text, it.hintText, it.contentDescription),
                it.viewIdResourceName.orEmpty(), it.isEditable && it.isEnabled, it.isClickable && it.isEnabled, it.isPassword,
                if (it.isEditable && !it.isPassword) { if (it.isShowingHintText) "" else it.text?.toString().orEmpty() } else null,
                selected = it.isSelected || it.isChecked)
        })
    private var stopLossPortfolioRun: StopLossPortfolioRun? = null
    private fun saveStopLossProgress(test: StopLossPortfolioRun) {
        val fingerprint = "${test.code}|${test.attempts}|${test.accepted}|${test.evidence}"
        if (test.savedProgress != fingerprint && StopLossPortfolioReport.save(this, test.started,
                test.code, test.attempts, test.accepted, finished = false, evidence = test.evidence))
            test.savedProgress = fingerprint
    }
    internal fun finishStopLossOnReturn() {
        if (stopLossPortfolioRun != null) finish("Zu Bob zurückgekehrt")
    }
    internal fun beginStopLossPortfolio(): Boolean {
        if (!WorkflowSecuritySettings.permitsExecution(WorkflowSecuritySettings.load(this))) return false
        if (!beginInternal(WorkflowAppRoute.DEGIRO, null, false, "", StopLossProductTest.TITLE)) return false
        stopLossPortfolioRun = StopLossPortfolioRun(System.currentTimeMillis()).also(::saveStopLossProgress)
        useExistingDegiroSession()
        message = "Stop-Loss · Portfolio prüfen"
        return true
    }
    private var existingDegiroSession = false
    internal fun useExistingDegiroSession() {
        existingDegiroSession = selected == WorkflowAppRoute.DEGIRO
    }
    private var ownerLimits = WorkflowOwnerLimits()
    private var ownerSecurity = WorkflowSecurityPreferences()
    private var until = 0L
    private var rememberRun = true
    private var recipeGoal = ""
    private var displayRequest = ""
    private var recipeTitle = ""
    private var recorded = true
    private var screenshotReportId: String? = null
    internal fun attachScreenshotReport(id: String?) {
        if (automatic && !recorded && WorkflowReportNotice.validId(id)) screenshotReportId = id
    }
    private var capture = false
    private var captureObservation: WorkflowAutoObservation? = null
    private var demonstration: WorkflowDemonstration? = null
    private var demonstrationSeen = false
    private var symbolPending = false
    private var symbolMatch: Pair<WorkflowFrame, Int>? = null
    private var symbolBounds = emptyList<SymbolBox>()
    private var symbolMatchedAt = 0L
    private var symbolIssuedStep = -1
    private data class VisualTab(val generation: Int, val window: Int, val bounds: android.graphics.Rect,
        val x: Int, val y: Int, val at: Long, val focused: WorkflowNavigation.FocusedPlan? = null,
        val method:WorkflowNavigation.TapMethod?=null)
    private var visualTab: VisualTab? = null
    private var visualRequestAt = -10000L
    private var visualPending = false
    private var visualRetryAttempts = 0
    private val focusedMethodsTried=mutableSetOf<WorkflowNavigation.TapMethod>()
    private var favoritesCropAttempt = 0
    private var firstTapWindowObserved = false
    private var firstForeignWindow: String? = null
    private var lastFavoritesMethod:String?=null
    private fun beginFavoritesMethod(method:String) {
        if (lastFavoritesMethod!=null) noteFavorites("FAVORITES_PREVIOUS_UNCONFIRMED")
        lastFavoritesMethod=method
        noteFavorites(method)
    }
    private var visualWaitAttempt = -1
    private var visualWaitSince = 0L
    private val favoritesRetryCycle = FavoritesRetryCycle()
    private var refreshedIncompleteFrame = false
    private var resolveFavoritesTab = false
    private var testReport: FavoritesTestReport? = null
    private val favoritesObservations = linkedMapOf<String, Int>()
    private fun noteFavorites(code: String) {
        testReport?.event(FavoritesTestReport.label(code))
        if (resolveFavoritesTab) favoritesObservations[code] = ((favoritesObservations[code] ?: 0) + 1).coerceAtMost(65535)
    }
    private var generation = 0
    internal var repairId: String? = null
        private set
    private var replaySteps: List<WorkflowStep>? = null
    private var automatic = false
    private var autoCloud = false
    private var autoObservation: WorkflowAutoObservation? = null
    private var healthActive = false
    private var healthSource = "NONE"
    private var promptWaitAt: Long? = null
    private var planning = false
    private var proposalContext: List<WorkflowNode>? = null
    private val poll = object : Runnable {
        override fun run() {
            if (selected.isEmpty()) return
            if (selected == packageName && !WorkflowSelfTestActivity.active) { finish("Gestoppt: andere App im Vordergrund"); return }
            if (SystemClock.elapsedRealtime() >= until) { finish(if (repairId != null && resolveFavoritesTab) "Zeitlimit: Zehn Minuten beendet · Favoriten nicht bestätigt" else "Sitzung beendet"); return }
            val unlocked = !(getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked
            if (!unlocked) { finish("Gestoppt: Bildschirm gesperrt"); return }
            val root = rootInActiveWindow
            if (resolveFavoritesTab && !firstTapWindowObserved && run?.favoritesClickAttempts == 1) {
                val observed = root?.packageName?.toString().orEmpty()
                val window = if (observed == selected) "DEGIRO"
                    else foregroundWait.favoritesWindow(observed, packageName).removePrefix("FAVORITES_WINDOW_")
                noteFavorites("FIRST_TAP_WINDOW_" + window)
                firstTapWindowObserved = true
            }
            if (resolveFavoritesTab && firstTapWindowObserved) {
                if (root?.packageName?.toString() == selected) {
                    val attempts = run?.favoritesClickAttempts ?: 0
                    val accepted = favoritesObservations["CLICK_ACCEPTED"] ?: 0
                    showProgress("Favoriten · Tippversuche: $attempts · angenommen: $accepted\nBob prüft, ob sich die Favoriten geöffnet haben.")
                } else {
                    if (root?.packageName?.toString() == packageName && progressView != null) suppressProgress = true
                    clearProgress()
                }
            }
            if (root == null) {
                run?.observePostClick(null)?.forEach(::noteFavorites)
                stopLossPortfolioRun?.let { if (it.evidence.isBlank()) { it.code = "NO_WINDOW"; saveStopLossProgress(it) } }
                favoritesRetryCycle.reset()
                noteFavorites("NO_WINDOW")
            }
            else if (root.packageName?.toString() != selected) {
                run?.observePostClick(WorkflowFrame(root.packageName?.toString().orEmpty(),root.windowId,emptyList()))
                    ?.forEach(::noteFavorites)
                stopLossPortfolioRun?.let { if (it.evidence.isBlank()) { it.code = "DEGIRO_NOT_FOREGROUND"; saveStopLossProgress(it) } }
                favoritesRetryCycle.reset()
                noteFavorites("OTHER_WINDOW")
                testReport?.event("Fensterpaket · ${root.packageName}")
            }
            if (automatic && selected == WorkflowAppRoute.DEGIRO && (autoObservation?.seen == true || planning)) {
                if (root?.packageName?.toString() != selected) {
                    val observed = root?.packageName?.toString().orEmpty()
                    if (observed == packageName && progressView != null) {
                        suppressProgress = true
                        clearProgress()
                    }
                    autoObservation?.interruptStability()
                    val favoritesCapture = resolveFavoritesTab && run != null &&
                        observed == "com.samsung.android.app.smartcapture"
                    val postTap = resolveFavoritesTab && (run?.favoritesClickAttempts ?: 0) > 0
                    val kind = foregroundWait.favoritesWindow(observed, packageName)
                    if (postTap) {
                        if (firstForeignWindow == null && run?.favoritesClickAttempts == 1) {
                            firstForeignWindow = kind
                            testReport?.event("Erste Fensterabweichung nach Tipp · ${FavoritesTestReport.label(kind)}")
                        }
                        noteFavorites(kind)
                        visualTab = null
                    }
                    val transient = favoritesCapture || (postTap && kind != "FAVORITES_WINDOW_OTHER")
                    if (foregroundWait.expired(SystemClock.elapsedRealtime(), transient)) {
                        val label = if (observed.isBlank()) null else runCatching {
                            packageManager.getApplicationLabel(packageManager.getApplicationInfo(observed, 0)).toString()
                        }.getOrNull()
                        val source = if (observed.isBlank()) "kein Fensterpaket gemeldet" else
                            listOfNotNull(label?.takeIf { it.isNotBlank() && it != observed }, observed).joinToString(" · ")
                        finish("Gestoppt: DEGIRO-Fenster nicht bestätigt. Android meldete zuletzt: $source")
                        return
                    }
                    message = if (favoritesCapture) "Samsung Smart-Aufnahme aktiv · Bob wartet auf die Rückkehr zu DEGIRO"
                        else "Fensterwechsel · Bob wartet auf DEGIRO"
                    handler.postDelayed(this, 250)
                    return
                }
                val paused = foregroundWait.captureDuration(SystemClock.elapsedRealtime())
                if (paused > 0) {
                    if (resolveFavoritesTab && (run?.favoritesClickAttempts ?: 0) > 0)
                        noteFavorites("FAVORITES_WINDOW_RETURNED")
                    run?.resumeAfterCapture(paused)
                }
                foregroundWait.reset()
            }
            val now = SystemClock.elapsedRealtime()
            promptWaitAt?.let { last ->
                autoObservation?.resumeAfterPrompt(now - last)
                run?.resumeAfterCapture(now - last)
            }
            promptWaitAt = null
            autoObservation?.let {
                it.next(null, SystemClock.elapsedRealtime(), unlocked)
                if (it.reason.isNotEmpty()) { finish("Gestoppt: " + it.reason); return }
            }
            if (!WorkflowSecuritySettings.permitsExecution(ownerSecurity) && run?.finished == false) {
                finish("Besitzer-Hochschutz: Allgemeine Bedienung auf Nur lesen gestellt"); return
            }
            run?.tick(null, SystemClock.elapsedRealtime(), unlocked) { _, _ -> false }
            run?.let { if (it.finished) { finish(it.status); return } }
            if (root != null && root.packageName?.toString() != selected) {
                if (demonstration != null && demonstrationSeen) { finish("Vormachen beendet: andere App geöffnet"); return }
                if (automatic && (autoObservation?.seen == true || planning)) { finish("Gestoppt: andere App im Vordergrund"); return }
                run?.tick(WorkflowFrame(root.packageName?.toString().orEmpty(), root.windowId, emptyList()), SystemClock.elapsedRealtime(), unlocked) { _, _ -> false }
                run?.let { if (it.finished) { finish(it.status); return } }
                handler.postDelayed(this, 500); return
            }
            if (root != null) {
                val tree = readTree(root)
                if (!tree.complete) {
                    stopLossPortfolioRun?.let { it.code = "TREE_" + tree.error; saveStopLossProgress(it) }
                    favoritesRetryCycle.reset()
                    noteFavorites("TREE_" + tree.error)
                    val delay = WorkflowTree.retryDelay(tree.error, refreshedIncompleteFrame, repairId != null && resolveFavoritesTab)
                    if (delay == null) { finish("Bildschirm nicht vollständig lesbar: " + WorkflowTree.explanation(tree.error)); return }
                    if (!refreshedIncompleteFrame) {
                        if (Build.VERSION.SDK_INT >= 33) clearCache() else root.refresh()
                    }
                    refreshedIncompleteFrame = true
                    autoObservation?.interruptStability()
                    run?.resumeAfterCapture(0L)
                    message = "Android hat die Ansicht unvollständig geliefert. Bob liest sie erneut."
                    handler.postDelayed(this, delay)
                    return
                }
                refreshedIncompleteFrame = false
                val visibleIndices=tree.nodes.indices.filter { tree.nodes[it].isVisibleToUser }
                val refs=visibleIndices.map { tree.nodes[it] }
                val rawFrame = stopLossLocalFrame(root, refs)
                stopLossPortfolioRun?.let { test ->
                    val blocked = WorkflowExistingSession.block(rawFrame)
                    test.evidence = StopLossDiagnostic.describe(rawFrame)
                    if (blocked != null || !WorkflowSecuritySettings.permitsExecution(WorkflowSecuritySettings.load(this@WorkflowService))) {
                        test.code = if (blocked != null) StopLossDiagnostic.blockCode(rawFrame) else "OWNER_READ_ONLY"
                        finish("Stop-Loss · Ansicht oder Bedienung gesperrt"); return
                    }
                    if (test.detailAttempted) {
                        val detail = StopLossPortfolioSurface.detail(rawFrame)
                        if (detail != null) {
                            val observed = SystemClock.elapsedRealtime()
                            val result = StopLossObservation.verify(rawFrame, test.portfolio,
                                StopLossObservation.Evidence(detail, rawFrame.app, rawFrame.window, observed),
                                observed, test.startedElapsed)
                            test.code = result.identity?.code?.name ?: result.code.name
                            finish(if (test.code == "SUCCESS") "Stop-Loss · gehaltenes Produkt geöffnet und ISIN bestätigt"
                                else "Stop-Loss · Produktidentität nicht bestätigt")
                            return
                        }
                        test.code = "PRODUCT_DETAIL_UNCONFIRMED"
                        saveStopLossProgress(test)
                        handler.postDelayed(this, 500); return
                    }
                    val decision = StopLossObservation.portfolioNavigation(rawFrame)
                    if (decision.code == StopLossObservation.Code.READ_PORTFOLIO) {
                        val parents = WorkflowTree.visibleParents(tree.parents, visibleIndices) { false }
                        val position = StopLossPortfolioSurface.inspect(rawFrame, parents)
                        test.code = position.code
                        val chosen = position.target
                        val portfolio = position.portfolio
                        if (chosen != null && portfolio != null) {
                            // Re-read the entire current tree immediately before the passive detail click.
                            val freshRoot = rootInActiveWindow
                            if (freshRoot != null && freshRoot.packageName?.toString() == rawFrame.app &&
                                freshRoot.windowId == rawFrame.window && freshRoot == root &&
                                !(getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked &&
                                WorkflowSecuritySettings.permitsExecution(WorkflowSecuritySettings.load(this@WorkflowService))) {
                                val freshTree = readTree(freshRoot)
                                if (freshTree.complete) {
                                    val visible = freshTree.nodes.indices.filter { freshTree.nodes[it].isVisibleToUser }
                                    val freshRefs = visible.map { freshTree.nodes[it] }
                                    val freshFrame = stopLossLocalFrame(freshRoot, freshRefs)
                                    val freshParents = WorkflowTree.visibleParents(freshTree.parents, visible) { false }
                                    val target = freshRefs.getOrNull(chosen.index)
                                    if (freshFrame == rawFrame && freshParents == parents && target != null &&
                                        WorkflowExistingSession.permitsHeldProduct(freshFrame, freshParents, chosen) &&
                                        target.isVisibleToUser && target.isEnabled && target.isClickable &&
                                        !target.isEditable && !target.isPassword && !target.isLongClickable &&
                                        !target.isContextClickable && !target.isCheckable) {
                                        val observed = SystemClock.elapsedRealtime()
                                        test.portfolio = StopLossObservation.Evidence(portfolio, freshFrame.app, freshFrame.window, observed)
                                        test.detailAttempted = true
                                        test.attempts++
                                        if (target.performAction(AccessibilityNodeInfo.ACTION_CLICK)) {
                                            test.accepted++
                                            test.code = "PRODUCT_DETAIL_UNCONFIRMED"
                                        } else {
                                            test.code = "PRODUCT_DETAIL_CLICK_REJECTED"
                                            finish("Stop-Loss · Produktöffnung abgelehnt"); return
                                        }
                                    } else test.code = "PORTFOLIO_TARGET_CHANGED"
                                } else test.code = "PORTFOLIO_TREE_UNVERIFIED"
                            } else test.code = "PORTFOLIO_TARGET_CHANGED"
                        }
                        saveStopLossProgress(test)
                        message = "Stop-Loss · ${test.code} · Klickversuche: ${test.attempts}"
                        handler.postDelayed(this, 500); return
                    }
                    if (test.attempts == 0 && decision.code == StopLossObservation.Code.OPEN_PORTFOLIO) {
                        val index = decision.nodeIndex ?: return
                        val step = WorkflowStep(WorkflowAction.CLICK, "Portfolio", namedClick = true)
                        val target = refs.getOrNull(index)
                        val freshRoot = rootInActiveWindow
                        if (freshRoot != null && freshRoot.packageName?.toString() == rawFrame.app &&
                            freshRoot.windowId == rawFrame.window && freshRoot == root &&
                            target != null && WorkflowExistingSession.permits(rawFrame, step, index) &&
                            target.refresh() && target.isVisibleToUser && target.isEnabled && target.isClickable &&
                            !target.isEditable && !target.isPassword &&
                            LocalWorkflow.normalize(WorkflowNavigation.nodeLabel(target.text, target.hintText, target.contentDescription)) == "portfolio") {
                            test.attempts++
                            if (target.performAction(AccessibilityNodeInfo.ACTION_CLICK)) {
                                test.accepted++
                                test.code = "PORTFOLIO_CLICK_UNCONFIRMED"
                            } else {
                                test.code = "PORTFOLIO_CLICK_REJECTED"
                                finish("Stop-Loss · Android hat den Tipp abgelehnt"); return
                            }
                        } else test.code = "PORTFOLIO_TARGET_CHANGED"
                    } else if (test.attempts == 0) test.code = decision.code.name
                    saveStopLossProgress(test)
                    message = "Stop-Loss · ${test.code} · Klickversuche: ${test.attempts}"
                    handler.postDelayed(this, 500); return
                }
                if (existingDegiroSession) WorkflowExistingSession.block(rawFrame)?.let {
                    observation = null
                    finish("Geschützte Ansicht: $it")
                    return
                }
                testReport?.event("DEGIRO-Fenster ${rawFrame.window} · ${rawFrame.nodes.size} sichtbare Elemente · Favoriten-Beschriftung ${rawFrame.nodes.count { WorkflowNavigation.isTab(it.label) }}")
                var frame = if (resolveFavoritesTab) {
                    val indices = refs.withIndex().associate { it.value to it.index }
                    WorkflowNavigation.favoritesFrame(rawFrame) { index ->
                        val parent = refs[index]
                        if (parent.childCount > 4) null else (0 until parent.childCount).map { child ->
                            indices[parent.getChild(child)] ?: return@favoritesFrame null
                        }
                    }
                } else rawFrame
                if ((automatic || run?.finished == false) && LocalWorkflow.protected(frame) && (resolveFavoritesTab ||
                    frame.nodes.any { it.password || VerificationChallenge.detected(it.label) })) {
                    autoObservation?.interruptStability()
                    run?.resumeAfterCapture(0L)
                    favoritesRetryCycle.reset()
                    noteFavorites("PROTECTED_FRAME")
                    WorkflowNavigation.blockedEvidence(rawFrame).forEach(::noteFavorites)
                    promptWaitAt = SystemClock.elapsedRealtime()
                    observation = null; visualTab = null
                    message = "Auftrag aktiv · warte auf die Rückkehr zur bedienbaren Ansicht"
                    handler.postDelayed(this, 500)
                    return
                }
                var visual: VisualTab? = null
                var visualRetryIndex: Int? = null
                val retryRun = run
                val regionBounds = android.graphics.Rect().also { if (resolveFavoritesTab) root.getBoundsInScreen(it) }
                val region: (Int)->WorkflowNavigation.Region = { visualNavigationRegion(refs,regionBounds,it) }
                val visualBlock = if (resolveFavoritesTab && retryRun != null &&
                    retryRun.steps.getOrNull(retryRun.index)?.selectsTab == true) {
                    when {
                        repairId == null || !automatic -> "VISUAL_CONTEXT"
                        Build.VERSION.SDK_INT < 34 -> "VISUAL_API_UNSUPPORTED"
                        else -> WorkflowNavigation.visualRetryBlock(rawFrame, frame, retryRun.favoritesClickAttempts, visualRetryAttempts,region)
                    }
                } else "VISUAL_CONTEXT"
                val regionSafe = resolveFavoritesTab && visualRegionSafe(rawFrame, refs, regionBounds)
                val contextBlock = if (resolveFavoritesTab) WorkflowNavigation.marketVisualBlock(rawFrame,region) else "VISUAL_CONTEXT"
                val focusedCheck = if (visualBlock=="VISUAL_ACTION_BLOCK" && regionSafe &&
                    retryRun!=null && retryRun.favoritesClickAttempts>=1 && visualRetryAttempts<3)
                    focusedVisualCheck(rawFrame,frame,refs,regionBounds,tree,visibleIndices) else null
                val focusedPlan=focusedCheck?.plan
                focusedCheck?.let { check ->
                    noteFavorites(check.code)
                    check.evidence.forEach(::noteFavorites)
                }
                val effectiveVisualBlock = if (focusedPlan!=null) null else visualBlock ?: if (!regionSafe) "VISUAL_REGION_BLOCK" else null
                val retryVisual = effectiveVisualBlock == null
                if (resolveFavoritesTab && retryRun != null && retryRun.favoritesClickAttempts >= 1) {
                    noteFavorites(effectiveVisualBlock ?: "VISUAL_READY")
                    if (effectiveVisualBlock == "VISUAL_ACTION_BLOCK" || retryVisual)
                        WorkflowNavigation.actionEvidence(rawFrame,includeAllowed=retryVisual,region=region).forEach(::noteFavorites)
                    if (effectiveVisualBlock in setOf("VISUAL_INPUT_BLOCK","VISUAL_ACTION_BLOCK","VISUAL_LABEL_BLOCK","VISUAL_FORM_BLOCK","VISUAL_REGION_BLOCK"))
                        noteFavorites("VISUAL_SENSITIVE")
                    if (retryVisual) noteFavorites("VISUAL_CONTEXT_ALLOWED")
                }
                val semanticTab = frame.nodes.withIndex().filter { WorkflowNavigation.isTab(it.value.label) && it.value.clickable }.singleOrNull()
                if (resolveFavoritesTab && automatic && repairId != null && Build.VERSION.SDK_INT >= 34 &&
                    (contextBlock == null || focusedPlan!=null) && regionSafe &&
                    (semanticTab == null && frame.nodes.none { WorkflowNavigation.isTab(it.label) && it.clickable } &&
                        rawFrame.nodes.none { it.editable || (LocalWorkflow.privateCaptureLabel(it.label) &&
                            LocalWorkflow.normalize(it.label) !in setOf("order","orders")) } ||
                        retryVisual && semanticTab != null)) {
                    val now = SystemClock.elapsedRealtime()
                    val bounds = android.graphics.Rect().also { root.getBoundsInScreen(it) }
                    val match = visualTab?.takeIf { it.generation == generation && it.window == frame.window &&
                        it.bounds == bounds && it.focused==focusedPlan && now - it.at in 0L..2200L }
                    if (match != null) {
                        if (retryVisual && semanticTab != null) {
                            val button = android.graphics.Rect().also { refs[semanticTab.index].getBoundsInScreen(it) }
                            // A second independent observation must point inside the SAME
                            // small bottom-navigation control, never an arbitrary screen position.
                            if (button.contains(match.x, match.y) && bounds.contains(button) &&
                                visualPointClear(rawFrame, refs, match.x, match.y) &&
                                button.top >= bounds.top + bounds.height() * 2 / 3 &&
                                button.width() <= bounds.width() / 2 && button.height() <= bounds.height() / 3) {
                                visual = match
                                visualRetryIndex = semanticTab.index
                            } else {
                                visualTab = null
                                noteFavorites("VISUAL_GEOMETRY")
                            }
                        } else {
                            visual = match
                            val nodes = frame.nodes.mapIndexed { index, node ->
                                if (WorkflowNavigation.isTab(node.label) && android.graphics.Rect().also {
                                        refs[index].getBoundsInScreen(it)
                                    }.contains(match.x, match.y)) node.copy(label="", selected=false) else node
                            }
                            frame = frame.copy(nodes = nodes + WorkflowNode("Favoriten", "bob:visual-tab", false, true))
                        }
                    } else if (!visualPending && now - visualRequestAt >= 2500L) {
                        noteFavorites("VISUAL_CAPTURE_REQUESTED")
                        readVisualTab(root, bounds, rawFrame, focusedPlan)
                    }
                } else visualTab = null
                if (resolveFavoritesTab) {
                    val tabs = frame.nodes.filter { WorkflowNavigation.isTab(it.label) }
                    val actionable = tabs.count { it.clickable }
                    noteFavorites(when {
                        frame.nodes.isEmpty() -> "EMPTY_FRAME"
                        tabs.isEmpty() -> "LABEL_MISSING"
                        actionable == 0 -> "LABEL_PASSIVE"
                        actionable > 1 -> "AMBIGUOUS"
                        else -> "TARGET_READY"
                    })
                }
                if (frame.app == selected && !LocalWorkflow.protected(frame)) {
                    observation = frame; observationAt = SystemClock.elapsedRealtime()
                    // A new window can expose its tree before the app has drawn it.
                    // Wait for stable content before capturing, just as automatic planning does.
                    if (capture && captureObservation?.next(frame, SystemClock.elapsedRealtime(), unlocked) != null) {
                        capture = false; captureObservation = null; captureScreen(generation, frame.window)
                    }
                }
                demonstration?.let { recorder ->
                    demonstrationSeen = true
                    if (LocalWorkflow.protected(frame)) { finish("Geschützte Ansicht: Aufzeichnung beendet"); return }
                    recorder.observe(frame)
                    if (recorder.error.isNotEmpty()) { finish(recorder.error); return }
                    message = "Vormachen aktiv · ${recorder.steps.size} Schritte · zurück zu Bob beendet die Aufzeichnung"
                }
                if (ConnectionErrorPolicy.errorPage(frame.nodes.map { it.label })) {
                    finish("Verbindungsfehler: Auftrag angehalten"); return
                }
                if (automatic && LocalWorkflow.protected(frame)) { finish("Geschützte Ansicht: Auftrag gestoppt"); return }
                if (automatic && run == null && !planning) {
                    val ready = autoObservation?.next(frame, SystemClock.elapsedRealtime(), unlocked)
                    testReport?.event(if (ready == null) "Warte auf stabilen Bildschirm" else "Bildschirm stabil · lokalen Ablauf vorbereiten")
                    if (ready != null) prepareAutomatic(ready)
                    if (autoObservation?.reason?.isNotEmpty() == true) { finish("Gestoppt: " + autoObservation?.reason); return }
                    if (selected.isEmpty()) return
                }
                if (planning && proposalContext != WorkflowAuto.context(frame)) {
                    finish("Ansicht während KI-Anfrage geändert; nichts ausgeführt"); return
                }
                run?.recoverMissing(frame, SystemClock.elapsedRealtime()) {
                    learnedRoutes ?: WorkflowLibrary.verifiedRoutes(this@WorkflowService, selected).also { learnedRoutes = it }
                }
                var actionFrame = frame
                val active = run
                val step = active?.steps?.getOrNull(active.index)
                if (step?.target?.startsWith("Symbol: ") == true && symbolIssuedStep != active?.index) {
                    if (step.action != WorkflowAction.CLICK || LocalWorkflow.protected(frame)) { finish("Symbolauftrag nicht zulässig"); return }
                    val bounds = refs.map { n -> android.graphics.Rect().let { n.getBoundsInScreen(it); SymbolBox(it.left, it.top, it.right, it.bottom) } }
                    val match = symbolMatch
                    if (match != null) {
                        if (frame != match.first || bounds != symbolBounds || SystemClock.elapsedRealtime() - symbolMatchedAt > 1200) {
                            finish("Ansicht geändert: Symbol erneut prüfen"); return
                        }
                        actionFrame = frame.copy(nodes = frame.nodes.mapIndexed { i, node -> if (i == match.second) node.copy(label = step.target) else node })
                    } else {
                        if (!symbolPending) captureSymbol(frame, bounds, step.target)
                        if (selected.isNotEmpty()) handler.postDelayed(this, 500)
                        return
                    }
                }
                if (!WorkflowSecuritySettings.permitsExecution(ownerSecurity) && run?.finished == false) {
                    finish("Besitzer-Hochschutz: Allgemeine Bedienung auf Nur lesen gestellt"); return
                }
                // Give the independent visual route a bounded opportunity before another
                // semantic retry; the run still checks the destination and its overall deadline.
                val nowForRetry = SystemClock.elapsedRealtime()
                if (retryVisual && active != null && visualWaitAttempt != active.favoritesClickAttempts) {
                    visualWaitAttempt = active.favoritesClickAttempts
                    visualWaitSince = nowForRetry
                }
                val semanticAttempts = favoritesObservations["SEMANTIC_CLICK_ATTEMPT"] ?: 0
                val preparingVisual = retryVisual && visualRetryIndex == null &&
                    nowForRetry - visualWaitSince in 0L..18_000L
                // A visual veto is not a permanent pause for the separately verified
                // semantic Favorites target. After the cooldown, re-read Android's
                // tree and revalidate the target in a NEW observation. No visual
                // gate is relaxed, and no order/other action is introduced.
                val repairTab = resolveFavoritesTab && repairId != null && automatic &&
                    active != null && step?.selectsTab==true && WorkflowNavigation.isTab(step.target)
                val safeSemantic = repairTab && WorkflowNavigation.semanticRetryEligible(rawFrame,frame,region)
                val cycle = if (repairTab) favoritesRetryCycle.next(nowForRetry,active!!.favoritesClickAttempts,
                    safeSemantic && !preparingVisual && visualRetryIndex==null)
                    else FavoritesRetryCycle.Decision.WAIT
                val needsCycle = repairTab && semanticAttempts>=1 && visualRetryIndex==null
                if (needsCycle && !preparingVisual && cycle==FavoritesRetryCycle.Decision.REFRESH &&
                    step!=null && !WorkflowNavigation.selected(step,frame)) {
                    visualTab=null
                    val refreshed=runCatching {
                        if (Build.VERSION.SDK_INT>=33) clearCache()
                        val nextRoot=rootInActiveWindow
                        nextRoot!=null && nextRoot.packageName?.toString()==selected &&
                            nextRoot.windowId==rawFrame.window && nextRoot.refresh()
                    }.getOrDefault(false)
                    if (!refreshed) {
                        favoritesRetryCycle.reset()
                        noteFavorites("RETRY_CONTEXT_WAIT")
                    } else noteFavorites("RETRY_REEVALUATE")
                    message="Favoriten nicht erreicht · Bob liest den Bedienbaum neu"
                    handler.postDelayed(this,500)
                    return
                }
                val tabNode = semanticTab?.let { refs.getOrNull(it.index) }
                val supportsSelect = tabNode?.actionList?.any { it.id == AccessibilityNodeInfo.ACTION_SELECT } == true
                val missedClicks = minOf(semanticAttempts, favoritesObservations["POST_CLICK_TARGET_UNSELECTED"] ?: 0,
                    favoritesObservations["POST_CLICK_DESTINATION_MISSING"] ?: 0)
                val retryMethod = when {
                    !needsCycle -> favoritesRetryCycle.firstMethod(safeSemantic, supportsSelect,
                        active?.favoritesClickAttempts == 0)
                    safeSemantic && missedClicks > 0 && "FAVORITES_TAP_SELECT" in favoritesObservations &&
                        "FAVORITES_TAP_SEMANTIC" !in favoritesObservations -> FavoritesRetryCycle.Method.CLICK
                    safeSemantic && missedClicks > 0 && supportsSelect &&
                        "FAVORITES_TAP_SELECT" !in favoritesObservations -> FavoritesRetryCycle.Method.SELECT
                    else -> FavoritesRetryCycle.Method.OBSERVE
                }
                val pauseMethod = needsCycle && (cycle!=FavoritesRetryCycle.Decision.RETRY ||
                    retryMethod == FavoritesRetryCycle.Method.OBSERVE)
                active?.deferTabRetry = preparingVisual || pauseMethod
                if (preparingVisual) noteFavorites("VISUAL_WAITING")
                if (pauseMethod) noteFavorites("VISUAL_METHOD_PAUSED")
                if (needsCycle && !safeSemantic) noteFavorites("RETRY_CONTEXT_WAIT")
                // A same-app window transition can invalidate the snapshot while
                // preparing a semantic retry. Discard it before tick marks an
                // action as issued; the next loop reads and validates a new tree.
                // The deadline was checked above. No click occurs on this path.
                if (repairTab && safeSemantic && visual==null && !preparingVisual && !pauseMethod) {
                    val latestRoot=rootInActiveWindow
                    if (WorkflowNavigation.staleFavoritesWindow(repairTab,safeSemantic,rawFrame,
                            latestRoot?.packageName?.toString(),latestRoot?.windowId)) {
                        visualTab=null
                        favoritesRetryCycle.reset()
                        noteFavorites("WINDOW_CHANGED_BEFORE_ACTION")
                        noteFavorites("ACTION_WINDOW_CHANGED")
                        noteFavorites("RETRY_CONTEXT_WAIT")
                        message="DEGIRO-Fenster gewechselt · Bob liest die Ansicht neu"
                        handler.postDelayed(this,500)
                        return
                    }
                }
                active?.observePostClick(actionFrame)?.forEach(::noteFavorites)
                active?.tick(actionFrame, nowForRetry, unlocked) { step, index ->
                    if (existingDegiroSession && !WorkflowExistingSession.permits(rawFrame, step, index))
                        return@tick false
                    val n = refs.getOrNull(index)
                    // Frame and action originate from the same freshly read tree.
                    val currentRoot = rootInActiveWindow
                    val visualTarget = visual
                    if (visualTarget != null && (index == refs.size || index == visualRetryIndex) && step.selectsTab &&
                        currentRoot?.windowId == frame.window && currentRoot.packageName?.toString() == selected) {
                        val isRetry = index == visualRetryIndex
                        if (isRetry) {
                            // Re-read the actual tree immediately before the alternative gesture.
                            // An app/window transition or a new form cancels the action.
                            val freshTree = readTree(currentRoot)
                            if (!freshTree.complete ||
                                (getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked) {
                                noteFavorites("VISUAL_FRAME_CHANGED")
                                return@tick false
                            }
                            val freshVisible=freshTree.nodes.indices.filter { freshTree.nodes[it].isVisibleToUser }
                            val freshRefs=freshVisible.map { freshTree.nodes[it] }
                            val freshFrame = WorkflowFrame(selected, currentRoot.windowId,
                                freshRefs.map {
                                    WorkflowNode(if (it.isPassword) "" else WorkflowNavigation.nodeLabel(it.text, it.hintText, it.contentDescription),
                                        it.viewIdResourceName.orEmpty(), it.isEditable && it.isEnabled, it.isClickable && it.isEnabled, it.isPassword,
                                        if (it.isEditable && !it.isPassword) { if (it.isShowingHintText) "" else it.text?.toString().orEmpty() } else null,
                                        selected=it.isSelected || it.isChecked)
                                })
                            val freshButton = freshRefs.getOrNull(index)?.let { node ->
                                android.graphics.Rect().also { node.getBoundsInScreen(it) }
                            }
                            val freshBounds = android.graphics.Rect().also { currentRoot.getBoundsInScreen(it) }
                            val freshWindow = rootInActiveWindow
                            val freshIndices = freshRefs.withIndex().associate { it.value to it.index }
                            val freshResolved = WorkflowNavigation.favoritesFrame(freshFrame) { parentIndex ->
                                val parent = freshRefs[parentIndex]
                                if (parent.childCount > 4) null else (0 until parent.childCount).map { child ->
                                    freshIndices[parent.getChild(child)] ?: return@favoritesFrame null
                                }
                            }
                            val freshBlock = WorkflowNavigation.visualRetryBlock(freshFrame, freshResolved,
                                active.favoritesClickAttempts, visualRetryAttempts) { visualNavigationRegion(freshRefs,freshBounds,it) }
                            val freshFocused=visualTarget.focused?.let {
                                focusedVisualCheck(freshFrame,freshResolved,freshRefs,freshBounds,freshTree,freshVisible).plan
                            }
                            val sameEvidence=if (visualTarget.focused!=null) freshFocused==visualTarget.focused &&
                                freshFocused?.targetIndex==index else freshBlock==null && freshFrame==rawFrame
                            if (!sameEvidence ||
                                !visualRegionSafe(freshFrame, freshRefs, freshBounds) ||
                                !visualPointClear(freshFrame, freshRefs, visualTarget.x, visualTarget.y) ||
                                freshResolved.nodes.getOrNull(index)?.let { !it.clickable || !WorkflowNavigation.isTab(it.label) } != false ||
                                freshBounds != visualTarget.bounds || freshButton == null ||
                                !freshButton.contains(visualTarget.x, visualTarget.y) || !freshBounds.contains(freshButton) ||
                                freshButton.top < freshBounds.top + freshBounds.height() * 2 / 3 ||
                                freshButton.width() > freshBounds.width() / 2 || freshButton.height() > freshBounds.height() / 3 ||
                                freshWindow?.windowId != currentRoot.windowId || freshWindow.packageName?.toString() != selected ||
                                SystemClock.elapsedRealtime() - visualTarget.at !in 0L..2200L) {
                                noteFavorites(freshBlock ?: "VISUAL_FRAME_CHANGED")
                                return@tick false
                            }
                            if (Build.VERSION.SDK_INT < 34 || !appOwnsTap(currentRoot.windowId, visualTarget.x, visualTarget.y)) {
                                noteFavorites("FAVORITES_POINT_OUTSIDE_APP")
                                return@tick false
                            }
                            visualRetryAttempts++
                            testReport?.event("Visueller Alternativtipp $visualRetryAttempts/3 nach semantischen Klicks")
                        } else testReport?.event("Tipp auf visuell erkanntes Ziel angefordert")
                        noteFavorites("VISUAL_CLICK_ATTEMPT")
                        if (visualTarget.focused!=null) {
                            val method=visualTarget.method
                            if (method==null || !focusedMethodsTried.add(method)) {
                                noteFavorites("FOCUSED_METHOD_EXHAUSTED")
                                return@tick false
                            }
                            noteFavorites("FOCUSED_VISUAL_CLICK")
                            beginFavoritesMethod("FAVORITES_TAP_"+method.name)
                        } else beginFavoritesMethod("FAVORITES_TAP_LEGACY_OCR")
                        visualTab = null
                        val token = generation
                        active.dispatchClick(step) {
                            val path = android.graphics.Path().apply { moveTo(visualTarget.x.toFloat(), visualTarget.y.toFloat()) }
                            val stroke = android.accessibilityservice.GestureDescription.StrokeDescription(path, 0, 80)
                            dispatchGesture(android.accessibilityservice.GestureDescription.Builder().addStroke(stroke).build(),
                                object : GestureResultCallback() {
                                    override fun onCompleted(gestureDescription: android.accessibilityservice.GestureDescription) {
                                        if (generation == token) noteFavorites("VISUAL_GESTURE_COMPLETED")
                                    }
                                    override fun onCancelled(gestureDescription: android.accessibilityservice.GestureDescription) {
                                        if (generation == token) noteFavorites("VISUAL_GESTURE_CANCELLED")
                                    }
                                }, handler)
                        }.also { noteFavorites(if (it) "CLICK_ACCEPTED" else "CLICK_REJECTED") }
                    } else if (n == null || currentRoot?.windowId != frame.window || currentRoot.packageName?.toString() != selected) {
                        noteFavorites("WINDOW_CHANGED_BEFORE_ACTION")
                        WorkflowNavigation.actionContextEvidence(n!=null,currentRoot!=null,selected,frame.window,
                            currentRoot?.packageName?.toString(),currentRoot?.windowId).forEach(::noteFavorites)
                        false
                    }
                    else if (step.action == WorkflowAction.CLICK) active.dispatchClick(step) {
                        if (step.selectsTab && retryMethod == FavoritesRetryCycle.Method.SELECT && n == tabNode) {
                            if (!needsCycle) noteFavorites("SEMANTIC_CLICK_ATTEMPT")
                            beginFavoritesMethod("FAVORITES_TAP_SELECT")
                            active.requireTabDestination = true
                            n.performAction(AccessibilityNodeInfo.ACTION_SELECT)
                        } else {
                            if (needsCycle && step.selectsTab && (retryMethod != FavoritesRetryCycle.Method.CLICK || n != tabNode))
                                return@dispatchClick false
                            if (step.selectsTab) {
                                if (active.favoritesClickAttempts == 1) {
                                    noteFavorites(if (supportsSelect) "FIRST_SELECT_OFFERED" else "FIRST_SELECT_ABSENT")
                                    noteFavorites(if (safeSemantic) "FIRST_SELECT_CONTEXT_READY" else "FIRST_SELECT_CONTEXT_MISSING")
                                    testReport?.event("Erste Reiteraktion · Auswahl angeboten: $supportsSelect · geprüfter Marktkontext: $safeSemantic")
                                }
                                noteFavorites("SEMANTIC_CLICK_ATTEMPT")
                                beginFavoritesMethod("FAVORITES_TAP_SEMANTIC")
                                if (needsCycle) noteFavorites("RETRY_SEMANTIC")
                            }
                            n.performAction(AccessibilityNodeInfo.ACTION_CLICK)
                        }
                    }.also { success ->
                        if (step.selectsTab) noteFavorites(if (success) "CLICK_ACCEPTED" else "CLICK_REJECTED")
                        if (success && step.target.startsWith("Symbol: ")) { symbolIssuedStep = run?.index ?: -1; symbolMatch = null }
                    }
                    else n.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, Bundle().apply {
                        putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, step.value)
                    })
                }
                run?.let {
                    testReport?.event("Schritt ${it.index + 1} · ${it.status}")
                    if (it.finished) {
                        if (it.confirmedTabClick) {
                            lastFavoritesMethod?.let { method -> noteFavorites("FAVORITES_CONFIRMED_"+method.removePrefix("FAVORITES_TAP_")) }
                            if (lastFavoritesMethod!=null && lastFavoritesMethod !in setOf("FAVORITES_TAP_SEMANTIC", "FAVORITES_TAP_SELECT"))
                                noteFavorites("VISUAL_DESTINATION_CONFIRMED")
                        }
                        finish(it.status); return
                    }
                    val next = it.steps.getOrNull(it.index)?.target.orEmpty()
                    val view = if (frame.app == WorkflowAppRoute.DEGIRO) DegiroGuide.screen(frame) else "gewählte App"
                    message = "Ziel: " + it.steps.last().target + " · Ansicht: " + view +
                        " · Schritt " + (it.index + 1) + "/" + it.steps.size + " · " + next + " · " + it.status
                    message = "Klickversuche: ${it.clickAttempts} · angenommen: ${it.clicksAccepted} · abgelehnt: ${it.clicksRejected}\n" + message
                    if (it.correction.isNotBlank()) {
                        message += " · " + it.correction
                    }
                    if (frame.app == WorkflowAppRoute.DEGIRO && !resolveFavoritesTab) showProgress(message)

                }
                if (frame.app == selected && LocalWorkflow.protected(frame)) { finish("Geschützte Ansicht: Lesen und Bedienung gestoppt"); return }
            }
            handler.postDelayed(this, 500)
        }
    }
    internal fun begin(app: String, steps: List<WorkflowStep>?, screenshot: Boolean = false, goal: String = "", title: String = "", request: String = ""): Boolean {
        if (!LocalWorkflow.allowedApp(app)) { stop(); return false }
        return beginInternal(app,steps,screenshot,goal,title,request)
    }
    // No caller-selected target or commands: only the non-exported local test surface.
    internal fun beginSelfTest(screenshot: Boolean): Boolean {
        if (!WorkflowSelfTestActivity.active) return false
        val steps = if (screenshot) null else listOf(
            WorkflowStep(WorkflowAction.CLICK,"Suche",opensSearch=true),
            WorkflowStep(WorkflowAction.WRITE,WorkflowSearch.FIELD,WorkflowCenterPolicy.LOCAL_TEST_INPUT),
            WorkflowCenterPolicy.localConfirmationStep())
        return beginInternal(packageName,steps,screenshot,"","")
    }
    private fun beginInternal(app: String, steps: List<WorkflowStep>?, screenshot: Boolean, goal: String, title: String, request: String = ""): Boolean {
        epoch++ // Invalidate activity proposals from every preceding owner request.
        finish("Neue Sitzung")
        ownerLimits = WorkflowOwnerSettings.load(this)
        ownerSecurity = WorkflowSecuritySettings.load(this)
        if (steps != null && !WorkflowSecuritySettings.permitsExecution(ownerSecurity)) {
            message = "Besitzer-Hochschutz: Nur lesen aktiviert"; return false
        }
        if (steps != null && steps.size > ownerLimits.maxSteps) { message = "Auftrag über eingestellter Schrittgrenze"; return false }
        run = null
        rememberRun = getSharedPreferences("workflow_memory", MODE_PRIVATE).getBoolean("remember", true)
        recipeGoal = goal; recipeTitle = title; displayRequest = request.ifBlank { goal }; recorded = false
        selected = app; until = SystemClock.elapsedRealtime() + if (steps == null) 45_000L else ownerLimits.sessionMs
        capture = screenshot; captureObservation = if (screenshot) WorkflowAutoObservation(app, SystemClock.elapsedRealtime()) else null
        observation = null; screenshotText = ""
        run = steps?.let { WorkflowRun(app, it, SystemClock.elapsedRealtime(), ownerLimits) }
        healthActive = steps != null
        healthSource = if (steps == null) "NONE" else "LOCAL"
        if (healthActive) WorkflowHealth.record(this,"STARTED",healthSource,0,steps!!.size)
        serviceInfo = serviceInfo.apply { packageNames = arrayOf(app, packageName) }
        message = if (steps == null) "Lese die gewählte App; danach zu Bob zurückkehren" else "Auftrag gestartet"
        handler.post(poll)
        return true
    }
    internal fun beginDemonstration(app: String): Boolean {
        if (!begin(app, null)) return false
        WorkflowDraftStore.clear(this); demonstration = WorkflowDemonstration(app, ownerLimits.maxSteps); demonstrationSeen = false
        demonstrationAllEvents = 0; demonstrationEvents = 0; demonstrationCheck = "STARTED"
        serviceInfo = serviceInfo.apply {
            eventTypes = eventTypes or AccessibilityEvent.TYPE_VIEW_CLICKED or AccessibilityEvent.TYPE_VIEW_TEXT_CHANGED
            notificationTimeout = 0
        }
        until = SystemClock.elapsedRealtime() + ownerLimits.sessionMs
        message = "Vormachen aktiv · nur gewählte App · keine automatische Ausführung"
        return true
    }
    internal fun beginAutomatic(app: String, goal: String, cloud: Boolean, caseId: String? = null): Boolean {
        if (!WorkflowSecuritySettings.permitsExecution(WorkflowSecuritySettings.load(this))) {
            stop(); message = "Besitzer-Hochschutz: Nur lesen aktiviert"; return false
        }
        val explicit = LocalWorkflow.parse(goal, WorkflowOwnerSettings.load(this).maxSteps)
        val named = if (explicit == null) WorkflowLanguage.namedButton(goal) else null
        if (!LocalWorkflow.allowedApp(app) || (named == null && explicit == null && !WorkflowAiPolicy.safe(goal, 500))) { stop(); return false }
        val learned = if (named != null && !WorkflowNavigation.isTab(named)) WorkflowSymbols.plan(this,app,"Tippe auf $named") else null
        val command = learned?.let(WorkflowAiPolicy::commands) ?: named?.let {
            val tab = WorkflowNavigation.isTab(it)
            WorkflowAiPolicy.commands(listOf(WorkflowStep(WorkflowAction.CLICK, it, selectsTab=tab, namedClick=!tab)))
        } ?: goal
        if (!begin(app, null, goal=command, title=goal.take(60), request=goal)) return false
        automatic = true; autoCloud = cloud && WorkflowSecuritySettings.permitsCloud(ownerSecurity)
        healthActive = true
        until = SystemClock.elapsedRealtime() + ownerLimits.sessionMs
        val plan = LocalWorkflow.parse(command, ownerLimits.maxSteps)
        if (named != null || WorkflowRepair.applies(app, plan)) replaySteps = plan
        resolveFavoritesTab = WorkflowRepair.applies(app, plan)
        if (resolveFavoritesTab) testReport = FavoritesTestReport.start(this)
        // Direct owner commands and saved replays enter the same repair context.
        // The existing visual target and protected-view checks still apply.
        repairId = caseId ?: if (resolveFavoritesTab) WorkflowRepair.openId(this) else null
        val now = SystemClock.elapsedRealtime()
        val repairDuration = WorkflowNavigation.TEST_DURATION_MS.takeIf { resolveFavoritesTab && repairId != null }
        if (repairDuration != null && Build.VERSION.SDK_INT >= 34) {
            serviceInfo = serviceInfo.apply { flags = flags or windowListFlag }
        }
        if (repairDuration != null) until = now + repairDuration
        WorkflowHealth.record(this,"STARTED","NONE",0,0)
        autoObservation = if (repairDuration != null)
            WorkflowAutoObservation(app, now, plan?.singleOrNull(), repairDuration)
        else WorkflowAutoObservation(app, now, plan?.singleOrNull())
        message = "Automatisch: öffne App und lese den Bildschirm"
        return true
    }
    internal fun beginObservationRoutine(stages: List<ObservationStage>): Boolean {
        val limits = WorkflowOwnerSettings.load(this)
        if (stages.size !in 2..12 || stages.sumOf { it.steps.size } > limits.maxSteps ||
            stages.any { !WorkflowCenterPolicy.automaticStage(it.app,it.steps) ||
                LocalWorkflow.parse(WorkflowAiPolicy.commands(it.steps),limits.maxSteps) != it.steps ||
                packageManager.getLaunchIntentForPackage(it.app) == null }) return false
        return startObservationStage(ObservationChain(stages.toList(),0,SystemClock.elapsedRealtime()+limits.sessionMs))
    }

    private fun startObservationStage(chain: ObservationChain): Boolean {
        val stage = chain.stages.getOrNull(chain.index) ?: return false
        val locked = (getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked
        if (locked || SystemClock.elapsedRealtime() >= chain.deadline ||
            !WorkflowSecuritySettings.permitsExecution(WorkflowSecuritySettings.load(this))) return false
        val intent = packageManager.getLaunchIntentForPackage(stage.app) ?: return false
        if (!begin(stage.app,stage.steps,request="Automatische Beobachtungsroutine")) return false
        observationChain = chain
        until = minOf(until,chain.deadline)
        message = "Beobachtungsroutine · Abschnitt " + (chain.index+1) + "/" + chain.stages.size
        return runCatching {
            startActivity(intent.addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK))
            true
        }.getOrElse { observationChain = null; finish("App konnte nicht geöffnet werden"); false }
    }

    internal fun awaitingReplayResult(request: String) = automatic && displayRequest == request

    internal fun beginReplay(app: String, steps: List<WorkflowStep>, request: String, title: String = "", caseId: String? = null): Boolean {
        val text = WorkflowAiPolicy.commands(steps)
        if (LocalWorkflow.parse(text, WorkflowOwnerSettings.load(this).maxSteps) != steps || !beginAutomatic(app,text,false,caseId)) return false
        if (title.isNotBlank()) recipeTitle = title
        replaySteps = steps; displayRequest = request.ifBlank { text }
        return true
    }
    private fun prepareAutomatic(frame: WorkflowFrame) {
        replaySteps?.let {
            val mustPressTab = resolveFavoritesTab || repairId != null
            val steps = WorkflowReplay.prepare(it, frame, requireTabClick = mustPressTab)
            if (steps.isEmpty()) { finish("Ziel bereits erreicht · keine weitere Aktion nötig"); return }
            val approached = WorkflowApproach.prepare(steps, frame, WorkflowLibrary.verifiedRoutes(this, selected))
                ?: steps.takeIf { resolveFavoritesTab || it.singleOrNull()?.namedClick == true }
            if (approached == null) {
                finish("Ziel noch nicht sichtbar und kein eindeutiger gespeicherter Weg vorhanden. Den Weg einmal unter Bob etwas beibringen vormachen oder die nötigen Schritte angeben.")
                return
            }
            run = WorkflowRun(selected,approached,SystemClock.elapsedRealtime(), ownerLimits, requireTabClick = mustPressTab || (resolveFavoritesTab && approached.size > steps.size), favoritesDeadline = until.takeIf { repairId != null && resolveFavoritesTab }, verifyFavoritesView = resolveFavoritesTab); healthSource = "LOCAL"
            message = if (approached.size > steps.size) "Bob prüft den Navigationsweg und anschließend die Zielansicht" else "Prüfe deinen Auftrag auf dem aktuellen Bildschirm"
            return
        }
        WorkflowSymbols.plan(this, selected, recipeGoal)?.let {
            run = WorkflowRun(selected, it, SystemClock.elapsedRealtime(), ownerLimits); healthSource = "LOCAL"
            message = "Prüfe gelerntes Symbol auf dem aktuellen Bildschirm"; return
        }
        LocalWorkflow.parse(recipeGoal, ownerLimits.maxSteps)?.let { requested ->
            val approached = WorkflowApproach.prepare(requested, frame, WorkflowLibrary.verifiedRoutes(this, selected))
            if (approached != null && approached.size > requested.size) {
                run = WorkflowRun(selected, approached, SystemClock.elapsedRealtime(), ownerLimits, requireTabClick=resolveFavoritesTab); healthSource = "LOCAL"
                message = "Bob prüft den Navigationsweg und anschließend die Zielansicht"
                return
            }
        }
        WorkflowAuto.local(recipeGoal, frame, ownerLimits.maxSteps)?.let {
            run = WorkflowRun(selected, it, SystemClock.elapsedRealtime(), ownerLimits)
            healthSource = "LOCAL"
            message = "Automatisch lokal erkannt · prüfe jeden Schritt"; return
        }
        WorkflowLibrary.match(this, selected, recipeGoal)?.second?.let { LocalWorkflow.parse(it, ownerLimits.maxSteps) }?.let {
            run = WorkflowRun(selected, it, SystemClock.elapsedRealtime(), ownerLimits)
            healthSource = "CACHE"
            message = "Automatisch: bestätigter gespeicherter Ablauf · keine KI nötig"; return
        }
        if (!autoCloud) { finish("Lokal kein passender Ablauf; KI-Hilfe für diese App ist ausgeschaltet"); return }
        val nodes = WorkflowAuto.context(frame)
        if (nodes.isEmpty()) { finish("Keine freigegebenen Such-/Filterelemente erkannt; Details manuell prüfen"); return }
        val app = selected; val goal = recipeGoal; val token = generation
        healthSource = "AI"
        planning = true; proposalContext = nodes
        message = "Automatisch: eine KI-Anfrage · danach lokale Prüfung"
        Thread {
            val result = runCatching { WorkflowPlanner.request(applicationContext,app,goal,nodes) }
            handler.post {
                if (token != generation || selected != app || !planning) return@post
                val root = rootInActiveWindow
                if (root?.packageName?.toString() != app || root.windowId != frame.window ||
                    (getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked ||
                    observation?.let { WorkflowAuto.context(it) } != nodes) {
                    finish("Ansicht geändert; KI-Antwort verworfen"); return@post
                }
                planning = false
                val answer = result.getOrNull()
                if (answer?.first == "proposal" && answer.second.isNotEmpty()) {
                    run = WorkflowRun(app, answer.second, SystemClock.elapsedRealtime(), ownerLimits)
                    message = "KI-Vorschlag geprüft · führe lokal aus"
                } else finish(WorkflowPlanner.error(answer?.first.orEmpty()) + " · kein Anbieterwechsel")
            }
        }.start()
    }
    private fun finish(reason: String) {
        val reportId = screenshotReportId
        screenshotReportId = null
        stopLossPortfolioRun?.let {
            val endCode = StopLossDiagnostic.endCode(reason, it.code)
            val saved = StopLossPortfolioReport.save(this, it.started, it.code, it.attempts, it.accepted,
                endCode = endCode, evidence = it.evidence)
            android.widget.Toast.makeText(this, if (saved) "Stop-Loss beendet · Bericht in Bob verfügbar"
                else "Stop-Loss · Bericht konnte nicht gespeichert werden", android.widget.Toast.LENGTH_LONG).show()
        }
        stopLossPortfolioRun = null
        existingDegiroSession = false
        testReport?.close("Abschluss · ${WorkflowFailure.code(reason)} · ${run?.favoritesClickAttempts ?: 0} Tippversuche · ${run?.index ?: 0} Schritte bestätigt")
        testReport = null
        val chain = observationChain
        observationChain = null
        val chainSuccess = chain != null && reason.startsWith("Erfolgreich:") && run?.let(WorkflowAiPolicy::verified) == true
        demonstration?.let {
            demonstrationDraft = it.app to it.draft(); demonstrationChoices = it.choices.toMap()
            demonstrationError = it.error.ifBlank {
                if (reason == "Vormachen beendet · Entwurf prüfen" || reason == "Vormachen beendet: andere App geöffnet") "" else reason
            }
            WorkflowDraftStore.save(this)
        }
        demonstration = null; demonstrationSeen = false
        val favoritesReport = if (resolveFavoritesTab) favoritesObservations.toMap() else null
        val localReport = favoritesReport?.entries?.joinToString("\n") { (code, count) ->
            val label = when (code) {
                "NO_WINDOW" -> "Kein aktives Fenster"
                "OTHER_WINDOW" -> "Andere App im Vordergrund"
                "TREE_CHANGED" -> "Ansicht beim Lesen verändert"
                "TREE_DEPTH_LIMIT" -> "Ansicht zu tief verschachtelt"
                "TREE_CHILD_LIMIT" -> "Zu viele direkte Unterelemente"
                "TREE_NODE_LIMIT" -> "Zu viele Bildschirmelemente"
                "PROTECTED_FRAME" -> "Geschützte Ansicht"
                "EMPTY_FRAME" -> "Keine sichtbaren Elemente"
                "LABEL_MISSING" -> "Favoriten-Beschriftung fehlt"
                "LABEL_PASSIVE" -> "Favoriten sichtbar, ohne bedienbaren Knopf"
                "AMBIGUOUS" -> "Mehrere bedienbare Favoriten-Knöpfe"
                "OCR_TAB_FOUND" -> "Favoriten in der unteren Leiste per Texterkennung gefunden"
                "OCR_TAB_MISSING" -> "Favoriten-Leiste im Bild nicht eindeutig"
                "OCR_UNAVAILABLE" -> "Lokale Bildschirmaufnahme oder Texterkennung nicht verfügbar"
                "TARGET_READY" -> "Eindeutiger Favoriten-Knopf sichtbar"
                "WINDOW_CHANGED_BEFORE_ACTION" -> "Fenster vor Ausführung gewechselt oder Ziel veraltet"
                "CLICK_ACCEPTED" -> "Android hat den Tipp angenommen"
                "CLICK_REJECTED" -> "Android hat den Tipp abgelehnt"
                else -> FavoritesTestReport.label(code)
            }
            "$label: $count"
        }?.ifEmpty { "Keine Bildschirmprüfung erfasst" }.orEmpty()
        val notify = automatic && reason != "Neue Sitzung"
        if (WorkflowRepair.applies(selected, replaySteps)) {
            val completed = run
            if (completed != null && WorkflowAiPolicy.verified(completed)) {
                WorkflowRepair.confirmed(this, repairId, completed.confirmedTabClick, lastFavoritesMethod)
            } else if (reason != "Ziel bereits erreicht · keine weitere Aktion nötig") {
                WorkflowRepair.failed(this, reason, firstWindow = firstForeignWindow)
                if (completed == null) {
                    val stopped = WorkflowRun(selected, replaySteps!!, SystemClock.elapsedRealtime(), ownerLimits)
                    stopped.stop(reason)
                    WorkflowResultStore.record(this, stopped, reason, displayRequest, favoritesReport=localReport,
                        reportId=reportId, notifyOwner=reportId!=null)
                    recorded = true
                }
            }
        }
        firstForeignWindow = null
        favoritesCropAttempt = 0
        firstTapWindowObserved = false
        favoritesObservations.clear()
        val retryPlan = if (resolveFavoritesTab) replaySteps ?: LocalWorkflow.parse(recipeGoal, ownerLimits.maxSteps) else null
        val explicitReplay = replaySteps
        // Preserve a replay that failed before a WorkflowRun could be prepared.
        if (!recorded && run == null && explicitReplay != null && explicitReplay.isNotEmpty()) {
            val stopped = WorkflowRun(selected, explicitReplay, SystemClock.elapsedRealtime(), ownerLimits)
            stopped.stop(reason)
            WorkflowResultStore.record(this, stopped, reason, displayRequest, favoritesReport=localReport,
                        reportId=reportId, notifyOwner=reportId!=null)
            recorded = true
        }
        learnedRoutes = null; clearProgress()
        foregroundWait.reset(); suppressProgress = false
        repairId = null
        replaySteps = null; automatic = false; planning = false; autoCloud = false; autoObservation = null; proposalContext = null
        symbolPending = false; symbolMatch = null; symbolBounds = emptyList(); symbolIssuedStep = -1
        refreshedIncompleteFrame = false
        resolveFavoritesTab = false
        promptWaitAt = null
        visualTab = null; visualPending = false; visualRequestAt = -10000L; visualRetryAttempts = 0
        focusedMethodsTried.clear(); lastFavoritesMethod=null
        visualWaitAttempt = -1; visualWaitSince = 0L; favoritesRetryCycle.reset()
        generation++; handler.removeCallbacks(poll); selected = ""; capture = false; captureObservation = null
        run?.let { if (!it.finished) it.stop(reason) }; message = reason
        run?.let {
            if (!recorded) {
                recorded = true
                WorkflowResultStore.record(this, it, reason, displayRequest, retryPlan, localReport,
                    reportId=reportId, notifyOwner=reportId!=null)
                if (WorkflowAiPolicy.verified(it)) it.steps.filter { step -> step.target.startsWith("Symbol: ") }.forEach { step -> WorkflowSymbols.verified(this, it.app, step.target) }
                if (healthSource == "CACHE" && !WorkflowAiPolicy.verified(it)) WorkflowLibrary.failed(this, it, recipeGoal)
                if (retryPlan == null || it.confirmedTabClick) {
                    val confirmed = if (explicitReplay == it.steps && recipeTitle.isNotBlank())
                        runCatching { WorkflowLibrary.confirmNamed(this, it, recipeTitle) }.getOrDefault(" · Speichern fehlgeschlagen")
                    else ""
                    message += confirmed
                    if (confirmed.isEmpty() && rememberRun) message +=
                        runCatching { WorkflowLibrary.record(this, it, recipeGoal, recipeTitle) }.getOrDefault(" · Speichern fehlgeschlagen")
                }
            }
        }
        if (healthActive) {
            healthActive = false
            val current = run
            WorkflowHealth.record(this, if (current != null && WorkflowAiPolicy.verified(current)) "SUCCEEDED" else "STOPPED",
                healthSource, current?.index ?: 0, current?.steps?.size ?: 0,
                if (current != null && WorkflowAiPolicy.verified(current)) "NONE" else WorkflowFailure.code(reason),
                current?.takeIf { it.countsFavorites }?.favoritesClickAttempts ?: if (retryPlan?.any { it.selectsTab } == true) 0 else null,
                favoritesReport)
        }
        run?.let { message += "\nKlickversuche: ${it.clickAttempts} · angenommen: ${it.clicksAccepted} · abgelehnt: ${it.clicksRejected}" }
        if (favoritesReport != null) {
            message += "\nFavoriten-Klickversuche: ${run?.favoritesClickAttempts ?: 0}"
            message += "\nDiagnose: " + localReport
        }
        if (notify) android.widget.Toast.makeText(this, message, android.widget.Toast.LENGTH_LONG).show()
        serviceInfo?.let {
            serviceInfo = it.apply {
                flags = flags and windowListFlag.inv()
                packageNames = arrayOf(packageName)
                notificationTimeout = 150
            }
        }
        if (chainSuccess && chain != null) {
            val next = chain.index + 1
            if (next == chain.stages.size) {
                message = "Beobachtungsroutine vollständig bestätigt"
                android.widget.Toast.makeText(this,message,android.widget.Toast.LENGTH_LONG).show()
            } else {
                val ticket = epoch
                val transitionGeneration = generation
                handler.postDelayed({
                    if (epoch == ticket && generation == transitionGeneration && instance === this &&
                        rootInActiveWindow?.packageName?.toString() == chain.stages[chain.index].app) {
                        if (!startObservationStage(chain.copy(index=next))) message = "Routine angehalten · nächster Abschnitt nicht startbar"
                    }
                }, 250)
            }
        }
    }
    override fun onServiceConnected() { instance = this; finish("Bereit · lokal starten") }
    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        val recorder = demonstration
        if (recorder != null) demonstrationAllEvents++
        if (recorder != null && event?.packageName?.toString() == selected &&
            event.eventType in listOf(AccessibilityEvent.TYPE_VIEW_CLICKED, AccessibilityEvent.TYPE_VIEW_TEXT_CHANGED)) {
            demonstrationEvents++
            val frame = observation
            val source = event.source
            if (frame == null || frame.app != selected || !symbolSafe(frame)) { demonstrationCheck = "FRAME_REJECTED"; return }
            demonstrationCheck = if (source == null) "NO_SOURCE" else "SOURCE_${event.eventType}_${source.isEditable}_${source.isEnabled}"
            if (event.eventType == AccessibilityEvent.TYPE_VIEW_CLICKED && source == null) {
                val label = event.text.map { it.toString() }.singleOrNull()
                val candidate = frame.nodes.singleOrNull { it.clickable && !it.editable && it.label == label }
                if (candidate != null) recorder.click(candidate.id.ifBlank { candidate.label }, frame)
            } else if (source != null && !source.isPassword && source.isEnabled) {
                val target = source.viewIdResourceName.orEmpty().ifBlank {
                    source.contentDescription?.toString().orEmpty().ifBlank { if (!source.isEditable) source.text?.toString().orEmpty() else source.hintText?.toString().orEmpty() }
                }
                if (event.eventType == AccessibilityEvent.TYPE_VIEW_CLICKED && !source.isEditable) recorder.click(target, frame)
                if (event.eventType == AccessibilityEvent.TYPE_VIEW_TEXT_CHANGED && source.isEditable)
                    recorder.write(target, if (source.isShowingHintText) "" else source.text?.toString().orEmpty())
            }
            if (recorder.error.isNotEmpty()) finish(recorder.error)
            return
        }
        // User touch aborts execution; observation mode permits the owner to navigate.
        if (promptWaitAt == null && event?.eventType == AccessibilityEvent.TYPE_TOUCH_INTERACTION_START && (run?.finished == false || (automatic && autoObservation?.seen == true)))
            finish("Gestoppt: eigene Bildschirmbedienung")
    }
    override fun onInterrupt() { WorkflowLoginHandoff.clear(); finish("Dienst unterbrochen") }
    override fun onDestroy() { WorkflowLoginHandoff.clear(); finish("Dienst beendet"); instance = null; observation = null; screenshotText = ""; super.onDestroy() }
    private fun symbolSafe(frame: WorkflowFrame): Boolean {
        val root = rootInActiveWindow ?: return false
        if (root.packageName?.toString() != frame.app || root.windowId != frame.window ||
            (getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked) return false
        return safeTree(root, frame.app, frame.window)
    }
    private fun readTree(root: AccessibilityNodeInfo) = WorkflowTree.read(root,
        childCount = { it.childCount }, child = { node, index -> node.getChild(index) })
    private fun safeTree(root: AccessibilityNodeInfo, app: String, window: Int): Boolean {
        val tree = readTree(root)
        if (!tree.complete) return false
        return tree.nodes.all { node ->
            val text = node.text?.toString().orEmpty() + " " + node.contentDescription?.toString().orEmpty() + " " + node.hintText?.toString().orEmpty()
            !node.isPassword && !LocalWorkflow.privateCaptureLabel(text)
        }
    }

    private fun captureSymbol(frame: WorkflowFrame, bounds: List<SymbolBox>, target: String) {
        val learned = WorkflowSymbols.find(this, frame.app, target)
        if (learned == null) { finish("Symbol nicht mehr gespeichert; bitte erneut erklären"); return }
        if (Build.VERSION.SDK_INT < 30 || !symbolSafe(frame)) { finish("Symbolprüfung nicht verfügbar oder Ansicht geschützt"); return }
        val candidates = frame.nodes.indices.filter { frame.nodes[it].clickable && !frame.nodes[it].editable }
        if (candidates.isEmpty() || candidates.size > 80) { finish("Kein eindeutig bedienbares Symbol erkannt"); return }
        val token = generation
        symbolPending = true; message = "Vergleiche gelerntes Symbol lokal mit dem aktuellen Bildschirm"
        takeScreenshot(Display.DEFAULT_DISPLAY, mainExecutor, object : TakeScreenshotCallback {
            override fun onFailure(errorCode: Int) { if (token == generation) finish("Symbol-Screenshot nicht verfügbar; nichts angetippt") }
            override fun onSuccess(result: ScreenshotResult) {
                val buffer = result.hardwareBuffer
                val wrapped = Bitmap.wrapHardwareBuffer(buffer, result.colorSpace)
                val original = wrapped?.copy(Bitmap.Config.ARGB_8888, false)
                wrapped?.recycle(); buffer.close()
                if (original == null) { if (token == generation) finish("Symbol-Screenshot nicht lesbar"); return }
                if (token != generation || observation != frame || !symbolSafe(frame)) {
                    original.recycle(); if (token == generation) finish("Ansicht geändert; Symbolprüfung verworfen"); return
                }
                Thread {
                    val matched = runCatching {
                        val factor = minOf(1.0, 720.0 / original.width)
                        val image = Bitmap.createScaledBitmap(original, (original.width * factor).toInt(), (original.height * factor).toInt(), true)
                        try {
                            val boxes = candidates.map { index -> bounds[index].let { b -> SymbolBox((b.left * factor).toInt(), (b.top * factor).toInt(), (b.right * factor).toInt(), (b.bottom * factor).toInt()) } }
                            WorkflowSymbolMatch.match(learned.pattern, WorkflowSymbols.gray(image), image.width, image.height, boxes)?.let { candidates[it] }
                        } finally { if (image !== original) image.recycle() }
                    }.getOrNull()
                    original.recycle()
                    handler.post {
                        if (token != generation) return@post
                        symbolPending = false
                        if (observation != frame || !symbolSafe(frame)) { finish("Ansicht geändert; Symbolprüfung verworfen"); return@post }
                        if (matched == null) { finish("Symbol fehlt oder ist nicht eindeutig. Bitte erneut erklären; nichts angetippt."); return@post }
                        symbolMatch = frame to matched; symbolBounds = bounds; symbolMatchedAt = SystemClock.elapsedRealtime()
                    }
                }.start()
            }
        })
    }
    // No typed input is captured or interpreted. The only permitted empty search
    // editor must be outside the local bottom strip, with no focus.
    private fun visualNavigationRegion(refs:List<AccessibilityNodeInfo>, bounds:android.graphics.Rect, index:Int):WorkflowNavigation.Region {
        val node=refs.getOrNull(index) ?: return WorkflowNavigation.Region.UNKNOWN
        val rect=android.graphics.Rect().also { node.getBoundsInScreen(it) }
        fun box(r:android.graphics.Rect)=WorkflowNavigation.NavigationBox(r.left,r.top,r.right,r.bottom)
        return WorkflowNavigation.navigationRegion(box(bounds),box(rect),node.isFocused || node.isAccessibilityFocused)
    }

    private fun visualRegionSafe(frame: WorkflowFrame, refs: List<AccessibilityNodeInfo>,
        bounds: android.graphics.Rect): Boolean {
        if (frame.nodes.size != refs.size || bounds.isEmpty) return false
        val strip = android.graphics.Rect(bounds.left, bounds.top + bounds.height()*3/4, bounds.right, bounds.bottom)
        return frame.nodes.indices.all { i ->
            if (!frame.nodes[i].editable) true else {
                val r = android.graphics.Rect().also { refs[i].getBoundsInScreen(it) }
                !r.isEmpty && !refs[i].isFocused && !android.graphics.Rect.intersects(r,strip)
            }
        }
    }

    private fun visualPointClear(frame: WorkflowFrame, refs: List<AccessibilityNodeInfo>, x: Int, y: Int): Boolean =
        frame.nodes.size == refs.size && frame.nodes.indices.none { i ->
            val n = frame.nodes[i]
            (n.editable || n.password || LocalWorkflow.privateCaptureLabel(n.label)) &&
                android.graphics.Rect().also { refs[i].getBoundsInScreen(it) }.contains(x,y)
        }

    private fun focusedVisualCheck(raw:WorkflowFrame,resolved:WorkflowFrame,refs:List<AccessibilityNodeInfo>,
        bounds:android.graphics.Rect,tree:WorkflowTree.Result<AccessibilityNodeInfo>,
        visible:List<Int>):WorkflowNavigation.FocusedCheck {
        fun box(r:android.graphics.Rect)=WorkflowNavigation.NavigationBox(r.left,r.top,r.right,r.bottom)
        val boxes=refs.map { n -> box(android.graphics.Rect().also { n.getBoundsInScreen(it) }) }
        val focused=refs.indices.filter { refs[it].isFocused || refs[it].isAccessibilityFocused }.toSet()
        // Only known structural Android layout classes with no actionable
        // capabilities qualify. A clickable parent with ACTION_CLICK, a
        // WebView, custom widget or unknown relationship remains competing.
        val layouts=setOf("android.widget.LinearLayout","android.widget.FrameLayout",
            "android.widget.RelativeLayout","android.widget.GridLayout","android.view.ViewGroup",
            "androidx.constraintlayout.widget.ConstraintLayout")
        val harmlessActions=setOf(AccessibilityNodeInfo.ACTION_FOCUS,AccessibilityNodeInfo.ACTION_CLEAR_FOCUS,
            AccessibilityNodeInfo.ACTION_ACCESSIBILITY_FOCUS,AccessibilityNodeInfo.ACTION_CLEAR_ACCESSIBILITY_FOCUS)
        fun structural(n:AccessibilityNodeInfo)=n.className?.toString() in layouts &&
            n.text.isNullOrBlank() && n.hintText.isNullOrBlank() && n.contentDescription.isNullOrBlank() &&
            !n.isEditable && !n.isPassword && !n.isLongClickable && !n.isContextClickable &&
            !n.isCheckable && !n.isScrollable && n.actionList.all { it.id in harmlessActions }
        val parents=WorkflowTree.visibleParents(tree.parents,visible) { index ->
            val n=tree.nodes[index]
            !n.isVisibleToUser && structural(n) && !n.isClickable && !n.isFocused &&
                !n.isAccessibilityFocused && !n.isSelected
        }
        val structure=refs.mapIndexed { index,n ->
            val kind=when {
                n.className?.toString() in layouts -> WorkflowNavigation.BlockKind.LAYOUT
                n.className?.toString()=="android.webkit.WebView" -> WorkflowNavigation.BlockKind.WEB
                n.className?.toString()?.startsWith("android.widget.")==true -> WorkflowNavigation.BlockKind.WIDGET
                else -> WorkflowNavigation.BlockKind.OTHER
            }
            WorkflowNavigation.NodeStructure(parents[index],structural(n),kind,
                n.actionList.any { it.id==AccessibilityNodeInfo.ACTION_CLICK })
        }
        return WorkflowNavigation.focusedVisualCheck(raw,resolved,box(bounds),boxes,focused,structure,favoritesCropAttempt)
    }

    private fun visualCaptureStillSafe(expected: WorkflowFrame, bounds: android.graphics.Rect,
        focused:WorkflowNavigation.FocusedPlan?=null): Boolean {
        val root = rootInActiveWindow ?: return false
        if (root.windowId != expected.window || root.packageName?.toString() != expected.app ||
            (getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked) return false
        val tree = readTree(root)
        if (!tree.complete) return false
        val visible=tree.nodes.indices.filter { tree.nodes[it].isVisibleToUser }
        val refs=visible.map { tree.nodes[it] }
        val frame = WorkflowFrame(expected.app, root.windowId, refs.map {
            WorkflowNode(if (it.isPassword) "" else WorkflowNavigation.nodeLabel(it.text, it.hintText, it.contentDescription),
                it.viewIdResourceName.orEmpty(), it.isEditable && it.isEnabled, it.isClickable && it.isEnabled, it.isPassword,
                if (it.isEditable && !it.isPassword) { if (it.isShowingHintText) "" else it.text?.toString().orEmpty() } else null,
                selected=it.isSelected || it.isChecked)
        })
        val currentBounds = android.graphics.Rect().also { root.getBoundsInScreen(it) }
        if (currentBounds!=bounds || !visualRegionSafe(frame,refs,bounds)) return false
        if (focused==null) return frame==expected &&
            WorkflowNavigation.marketVisualBlock(frame) { visualNavigationRegion(refs,bounds,it) }==null
        val indices=refs.withIndex().associate { it.value to it.index }
        val resolved=WorkflowNavigation.favoritesFrame(frame) { index ->
            val parent=refs[index]
            if (parent.childCount>4) null else (0 until parent.childCount).map { child ->
                indices[parent.getChild(child)] ?: return@favoritesFrame null
            }
        }
        return focusedVisualCheck(frame,resolved,refs,bounds,tree,visible).plan==focused
    }

    @android.annotation.TargetApi(34)
    private fun systemOverlapsCrop(windowId: Int, crop: WorkflowNavigation.NavigationBox): String {
        val snapshot = windows
        val app = snapshot.singleOrNull { it.id == windowId } ?: return "FAVORITES_SYSTEM_UNKNOWN"
        val rect = android.graphics.Rect(crop.left, crop.top, crop.right, crop.bottom)
        val covered = snapshot.any { other ->
            other.layer >= app.layer && other.type == android.view.accessibility.AccessibilityWindowInfo.TYPE_SYSTEM &&
                android.graphics.Region().also { other.getRegionInScreen(it) }.op(rect, android.graphics.Region.Op.INTERSECT)
        }
        return if (covered) "FAVORITES_SYSTEM_CROP_OVERLAP" else "FAVORITES_SYSTEM_CROP_CLEAR"
    }

    @android.annotation.TargetApi(34)
    private fun appOwnsTap(windowId: Int, x: Int, y: Int): Boolean {
        val snapshot = windows
        val app = snapshot.singleOrNull { it.id == windowId } ?: return false
        fun contains(w: android.view.accessibility.AccessibilityWindowInfo) =
            android.graphics.Region().also { w.getRegionInScreen(it) }.contains(x, y)
        return app.type == android.view.accessibility.AccessibilityWindowInfo.TYPE_APPLICATION &&
            contains(app) && snapshot.none { it.id != windowId && it.layer >= app.layer && contains(it) }
    }

    @android.annotation.TargetApi(34)
    private fun readVisualTab(root: AccessibilityNodeInfo, bounds: android.graphics.Rect, expected: WorkflowFrame,
        focused:WorkflowNavigation.FocusedPlan?=null) {
        if (!visualCaptureStillSafe(expected,bounds,focused)) {
            noteFavorites("VISUAL_FRAME_CHANGED")
            return
        }
        val token = generation
        val window = root.windowId
        val local = android.graphics.Rect().also { root.getBoundsInWindow(it) }
        val dx = bounds.left - local.left
        val dy = bounds.top - local.top
        // A cropped target must map to the exact current Android window, not
        // an inferred screen offset or a resized capture.
        val captureBounds=if (focused!=null) windows.filter { it.id==window }.singleOrNull()?.let { info ->
            android.graphics.Rect().also { info.getBoundsInScreen(it) }
        } else null
        if (focused!=null && (captureBounds==null || captureBounds.isEmpty ||
                captureBounds.left!=dx || captureBounds.top!=dy || !captureBounds.contains(bounds))) {
            visualRequestAt=SystemClock.elapsedRealtime()
            noteFavorites("FOCUSED_VISUAL_GEOMETRY")
            return
        }
        if (focused != null) noteFavorites(systemOverlapsCrop(window, focused.target))
        visualPending = true
        visualRequestAt = SystemClock.elapsedRealtime()
        takeScreenshotOfWindow(window, mainExecutor, object : TakeScreenshotCallback {
            override fun onFailure(errorCode: Int) {
                if (generation == token) { visualPending = false; testReport?.event("Android-Bildaufnahme abgelehnt · Fehlercode $errorCode"); noteFavorites("OCR_UNAVAILABLE") }
            }
            override fun onSuccess(result: ScreenshotResult) {
                val buffer = result.hardwareBuffer
                val wrapped = Bitmap.wrapHardwareBuffer(buffer, result.colorSpace)
                val capturedAt = SystemClock.elapsedRealtime()
                val h = wrapped?.height ?: 0
                val crop = try {
                    if (generation != token || wrapped == null || !visualCaptureStillSafe(expected,bounds,focused)) null else {
                        // Only the verified target is copied for OCR on this alternative.
                        // Respect Android's window capture refusal; never persist the bitmap.
                        val left=focused?.let { it.target.left-dx } ?: 0
                        val top=focused?.let { it.target.top-dy } ?: wrapped.height*3/4
                        val width=focused?.target?.width ?: wrapped.width
                        val height=focused?.target?.height ?: wrapped.height-top
                        if (focused!=null && (captureBounds==null || captureBounds.width()!=wrapped.width ||
                                captureBounds.height()!=wrapped.height)) null
                        else if (left<0 || top<0 || width<=0 || height<=0 ||
                            left+width>wrapped.width || top+height>wrapped.height) null
                        else Bitmap.createBitmap(wrapped,left,top,width,height).let { strip ->
                            try { strip.copy(Bitmap.Config.ARGB_8888, false) } finally { if (strip !== wrapped) strip.recycle() }
                        }
                    }
                } finally { wrapped?.recycle(); buffer.close() }
                if (crop == null) {
                    if (generation == token) { visualPending = false; noteFavorites("VISUAL_FRAME_CHANGED") }
                    return
                }
                val reader = TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS)
                val top = h - crop.height
                val scale = if (focused != null && crop.width <= 512 && crop.height <= 192) 2 else 1
                val input = if (scale == 2) Bitmap.createScaledBitmap(crop, crop.width * 2, crop.height * 2, true) else crop
                reader.process(InputImage.fromBitmap(input, 0)).addOnSuccessListener { resultText ->
                    if (generation != token) return@addOnSuccessListener
                    val current = rootInActiveWindow
                    if (current?.windowId != window || current.packageName?.toString() != selected ||
                        (getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked) {
                        noteFavorites("VISUAL_FRAME_CHANGED")
                        return@addOnSuccessListener
                    }
                    if (focused!=null) {
                        // OCR has to independently recognize the exact target INSIDE
                        // its own crop. No text from surrounding controls is interpreted.
                        val lines = resultText.textBlocks.flatMap { it.lines }
                        val hits = lines.flatMap { line ->
                            val exact = line.elements.filter { WorkflowNavigation.isTab(it.text) }
                            when {
                                exact.isNotEmpty() -> exact.map { it.boundingBox }
                                WorkflowNavigation.ocrTabFragmentCount(line.elements.map { it.text }) == 1 ->
                                    listOf(line.boundingBox)
                                else -> emptyList()
                            }
                        }
                        val box = hits.singleOrNull()
                        val hit = box?.takeIf { it.left >= 0 && it.top >= 0 && it.right <= input.width &&
                            it.bottom <= input.height && it.width() > 0 && it.height() > 0 }?.let {
                            android.graphics.Rect(it.left / scale, it.top / scale,
                                (it.right + scale - 1) / scale, (it.bottom + scale - 1) / scale)
                        }
                        if (!visualCaptureStillSafe(expected,bounds,focused)) {
                            noteFavorites("VISUAL_FRAME_CHANGED")
                        } else if (hit != null) {
                            val word=WorkflowNavigation.NavigationBox(focused.target.left+hit.left,
                                focused.target.top+hit.top,focused.target.left+hit.right,focused.target.top+hit.bottom)
                            val point=WorkflowNavigation.focusedTapPoints(focused,word)
                                .firstOrNull { it.method !in focusedMethodsTried }
                            noteFavorites("OCR_TAB_FOUND")
                            noteFavorites("FOCUSED_VISUAL_TEXT")
                            if (point==null) {
                                visualTab=null
                                // Do not scan an unchanged exhausted crop at poll speed.
                                visualRequestAt=SystemClock.elapsedRealtime()+10_000L
                                noteFavorites("FOCUSED_METHOD_EXHAUSTED")
                            } else {
                                visualTab=VisualTab(token,window,bounds,point.x,point.y,capturedAt,focused,point.method)
                                noteFavorites("FOCUSED_METHOD_READY")
                            }
                        } else {
                            noteFavorites(when {
                                lines.isEmpty() -> "OCR_CROP_EMPTY"
                                hits.isEmpty() -> "OCR_CROP_NO_TAB"
                                hits.size > 1 -> "OCR_CROP_AMBIGUOUS"
                                else -> "OCR_CROP_INVALID_BOX"
                            })
                            noteFavorites("OCR_TAB_MISSING")
                            if (hits.isEmpty() && WorkflowNavigation.TapMethod.STAR !in focusedMethodsTried &&
                                crop.width in 12..512 && crop.height in 12..320) {
                                val pixels = IntArray(crop.width * crop.height)
                                crop.getPixels(pixels, 0, crop.width, 0, 0, crop.width, crop.height)
                                val center = FavoritesStar.locate(pixels, crop.width, crop.height)
                                val caption = if (center == -1 && WorkflowNavigation.TapMethod.CAPTION !in focusedMethodsTried)
                                    FavoritesCaption.locate(pixels, crop.width, crop.height) else -1
                                val point = if (center >= 0) center else caption
                                if (point >= 0) {
                                    val method = if (center >= 0) WorkflowNavigation.TapMethod.STAR else WorkflowNavigation.TapMethod.CAPTION
                                    visualTab = VisualTab(token, window, bounds,
                                        focused.target.left + point % crop.width, focused.target.top + point / crop.width,
                                        capturedAt, focused, method)
                                    noteFavorites("FOCUSED_METHOD_READY")
                                } else {
                                    noteFavorites(when (center) {
                                        FavoritesStar.NO_LIGHT_PIXELS -> "STAR_NO_LIGHT_PIXELS"
                                        FavoritesStar.MULTIPLE_MATCHES -> "STAR_MULTIPLE_MATCHES"
                                        else -> "STAR_OUTLINE_MISSING"
                                    })
                                    favoritesCropAttempt++
                                }
                            } else if (hits.isEmpty() && WorkflowNavigation.TapMethod.STAR !in focusedMethodsTried) {
                                noteFavorites("STAR_CROP_SIZE")
                                favoritesCropAttempt++
                            }
                        }
                    } else {
                        val words = resultText.textBlocks.flatMap { it.lines }.flatMap { it.elements }.mapNotNull { word ->
                            word.boundingBox?.let { WorkflowNavigation.Caption(word.text,it.centerX(),top + it.centerY(),it.height()) }
                        }
                        val hit = WorkflowNavigation.visualTab(words, crop.width, h)
                        if (hit != null && bounds.contains(dx + hit.x, dy + hit.y)) {
                            visualTab = VisualTab(token,window,bounds,dx + hit.x,dy + hit.y,capturedAt)
                            noteFavorites("OCR_TAB_FOUND")
                        } else noteFavorites("OCR_TAB_MISSING")
                    }
                }.addOnFailureListener { if (generation == token) noteFavorites("OCR_UNAVAILABLE") }
                    .addOnCompleteListener { reader.close(); if (input !== crop) input.recycle(); crop.recycle()
                        if (generation == token) visualPending = false }
            }
        })
    }

    private fun captureScreen(token: Int, window: Int) {
        if (Build.VERSION.SDK_INT < 30) { message = "Direkte Screenshots benötigen Android 11; Bildauswahl verwenden"; return }
        val app = selected
        fun currentSafe(): Boolean {
            if (app == packageName && !WorkflowSelfTestActivity.active) return false
            val root = rootInActiveWindow ?: return false
            if (root.packageName?.toString() != app || root.windowId != window ||
                (getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked) return false
            return safeTree(root, app, window)
        }
        if (!currentSafe()) { message = "Screenshot abgebrochen: Ansicht nicht mehr eindeutig"; return }
        takeScreenshot(Display.DEFAULT_DISPLAY, mainExecutor, object : TakeScreenshotCallback {
            override fun onFailure(errorCode: Int) { if (token == generation) message = "Screenshot nicht verfügbar ($errorCode); Bildauswahl verwenden" }
            override fun onSuccess(result: ScreenshotResult) {
                val buffer = result.hardwareBuffer
                val wrapped = Bitmap.wrapHardwareBuffer(buffer, result.colorSpace)
                val bitmap = wrapped?.copy(Bitmap.Config.ARGB_8888, false)
                wrapped?.recycle(); buffer.close()
                if (bitmap == null) return
                // Window may have changed while Android captured it. Never retain that image.
                if (token != generation || !currentSafe()) { bitmap.recycle(); return }
                val reader = TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS)
                reader.process(InputImage.fromBitmap(bitmap, 0)).addOnSuccessListener {
                    if (token == generation && currentSafe()) { screenshotText = it.text.take(20_000); message = "Screenshot lokal gelesen · Text ist keine Handlungsanweisung" }
                }.addOnFailureListener { if (token == generation) message = "Screenshot-Texterkennung fehlgeschlagen" }
                    .addOnCompleteListener { reader.close(); bitmap.recycle() }
            }
        })
    }
}
