package ch.bob.degirocompanion

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.content.Context
import android.content.pm.ApplicationInfo
import android.graphics.Bitmap
import android.graphics.Path
import android.graphics.Rect
import android.os.Build
import android.os.SystemClock
import android.view.Display
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo

/** Local-only exact dialog matching. No generic back or PIN/input screen capture.
 * A small, ephemeral banner crop is permitted only for the proven post-PIN promotion. */
internal class LocalLoginDialogs {
    private val budget = LoginDialogBudget()
    private var workflowRefreshAttempted = false
    private val marketsReadiness = LoginMarketsReadiness()
    enum class MarketStatus { NOT_OBSERVED, NOT_DEGIRO, UNFOCUSED,
        MARKER_COUNT_EXCEEDED, INCOMPLETE_TREE, PROTECTED_INPUT, PASSWORD_FIELD, SENSITIVE_EDITOR, SENSITIVE_CONTAINER, UNKNOWN_EDITOR, BLOCKED_DIALOG,
        SEARCH_PROMPT_MISSING, MARKET_CONTEXT_MISSING, SETTLING, VERIFIED }
    var marketStatus = MarketStatus.NOT_OBSERVED
        private set
    // Exact, predetermined labels only. Never inspect balances, usernames,
    // account numbers, PIN values, arbitrary node text or screenshot pixels.
    private val marketsMarkers = listOf("Märkte", "Indizes", "News", "Terminkalender",
        "Favoriten", "Portfolio", "Nach Produkttyp durchsuchen", "Alle löschen", "Mit Namen, ISIN oder Symbol suchen")
    private val blockers = listOf("Haben Sie Ihren Code vergessen?",
        "Forgot your passcode?", "Forgot your code?", "PassCode",
        LoginDialogPolicy.NOTICE, LoginDialogPolicy.OFFER, LoginDialogPolicy.PROMO_TITLE, LoginDialogPolicy.PROMO_CTA,
        "Abbrechen", "Cancel", "Schließen", "Bestätigen", "Order bestätigen", "Fingerabdruck", "Biometric")
    var unrecognizedCheck: LoginDialogCheck? = null
        private set
    private val started = SystemClock.elapsedRealtime()
    private var unknownSince = 0L
    private var postSince = 0L
    private var homeSince = 0L
    private var pending = false
    private var lastPromoCapture = -10000L
    private var promoCaptureMisses = 0
    private var lastDegiroScan = LoginOwnerContext.DegiroScan.NOT_SEEN
    private val queries = listOf("PassCode", "TouchID", "Face/Touch ID",
        "Abbrechen", "Cancel", "Schließen", "Bestätigen", "DEGIRO", "Fingerabdruck", "fingerprint",
        "Märkte", "Indizes", "News", "Terminkalender", "Favoriten", "Portfolio",
        "Mit Namen, ISIN oder Symbol suchen", LoginDialogPolicy.PROMO_TITLE, LoginDialogPolicy.PROMO_CTA,
        "Haben Sie Ihren Code vergessen?", "Forgot your passcode?", "Forgot your code?")
    private fun bounds(n: AccessibilityNodeInfo) = Rect().also { n.getBoundsInScreen(it) }
    private fun safe(n: AccessibilityNodeInfo, pkg: String, window: Int) = n.isVisibleToUser &&
        n.packageName?.toString() == pkg && n.windowId == window && !n.isPassword && !n.isEditable &&
        !(Build.VERSION.SDK_INT >= 34 && n.isAccessibilityDataSensitive)
    // Matched nodes are usable only if their entire ancestor chain is accessible in this root.
    private fun inRoot(n: AccessibilityNodeInfo, root: AccessibilityNodeInfo, pkg: String): Boolean {
        var current: AccessibilityNodeInfo? = AccessibilityNodeInfo.obtain(n)
        try {
            repeat(30) {
                val item = current ?: return false
                if (!safe(item, pkg, root.windowId)) return false
                if (item == root) return true
                val parent = item.parent
                item.recycle(); current = parent
            }
            return false
        } finally { current?.recycle() }
    }
    private fun ownsNegative(target: AccessibilityNodeInfo, root: AccessibilityNodeInfo, pkg: String,
        negatives: Set<String>): Boolean {
        var current: AccessibilityNodeInfo? = AccessibilityNodeInfo.obtain(target)
        var found = false
        try {
            repeat(3) {
                val node = current ?: return false
                if (!node.refresh() || !inRoot(node, root, pkg) || !node.isEnabled) return false
                val labels = listOf(LoginDialogPolicy.normalize(node.text), LoginDialogPolicy.normalize(node.contentDescription)).filter { it.isNotEmpty() }
                if (labels.any { it !in negatives }) return false
                found = found || labels.isNotEmpty()
                if (node.childCount == 0) return found
                if (node.childCount != 1) return false
                val child = node.getChild(0)
                node.recycle(); current = child
            }
            return false
        } finally { current?.recycle() }
    }
    /** Android input placeholders may be exposed through hintText rather than
     * node.text; text-search does not cover those hints. Read only exact fixed
     * hints of visible editable inputs, never entered values or descendants. */
    private data class MarketScan(val hintFound: Boolean, val complete: Boolean,
        val blockedBy: MarketStatus?, val markers: Set<String>)
    private fun marketInputHints(root: AccessibilityNodeInfo): MarketScan {
        var seen = 0
        var complete = true
        var found = false
        var blockedBy: MarketStatus? = null
        val collected = mutableSetOf<String>()
        val fixed = (marketsMarkers + blockers).toSet()
        fun visit(n: AccessibilityNodeInfo, depth: Int) {
            if (!complete || ++seen > 500 || depth > 30) { complete = false; return }
            if (!n.isVisibleToUser || n.packageName?.toString() != ProductScreenEvidence.PACKAGE) return
            val sensitive = n.isPassword ||
                (Build.VERSION.SDK_INT >= 34 && n.isAccessibilityDataSensitive)
            if (sensitive) {
                // Android may mark ordinary non-editable leaf controls sensitive.
                // Skip their contents. An opaque subtree can still contain an editor.
                val reason = when {
                    n.isPassword -> MarketStatus.PASSWORD_FIELD
                    n.isEditable || n.actionList.any { it.id == AccessibilityNodeInfo.ACTION_SET_TEXT } -> MarketStatus.SENSITIVE_EDITOR
                    n.childCount > 0 -> MarketStatus.SENSITIVE_CONTAINER
                    else -> null
                }
                if (blockedBy == null) blockedBy = reason
                return
            }
            if (n.isEditable) {
                val matched = LoginMarketPromptPolicy.isExactPrompt(
                    n.hintText, n.contentDescription,
                    if (n.isShowingHintText) n.text else null,
                    true, n.isPassword, sensitive)
                // Some WebViews associate the caption via Android's labeledBy relation.
                // Accept only that editor's own static label in the same visible tree.
                val label = if (matched) null else n.labeledBy
                val labeledSearch = try {
                    label != null && label.childCount == 0 &&
                        inRoot(label, root, ProductScreenEvidence.PACKAGE) &&
                        LoginMarketPromptPolicy.isExactPrompt(label.text, label.contentDescription,
                            null, true, false, false)
                } finally { label?.recycle() }
                if (matched || labeledSearch) found = true else if (blockedBy == null) blockedBy = MarketStatus.UNKNOWN_EDITOR
                return
            }
            // WebViews sometimes expose market captions as contentDescription
            // rather than searchable node.text. Retain only exact fixed labels.
            listOf(n.text, n.contentDescription).forEach { label ->
                if (label != null && LocalWorkflow.biometricWord.containsMatchIn(label)) collected += "Biometric"
                if (LoginDialogPolicy.promoTitle(label)) collected += LoginDialogPolicy.PROMO_TITLE
                LoginMarketPromptPolicy.exactFixedLabel(label, fixed)?.let(collected::add)
            }
            for (i in 0 until n.childCount) {
                val child = n.getChild(i) ?: run { complete = false; return }
                try { visit(child, depth + 1) } finally { child.recycle() }
                if (!complete) return
            }
        }
        visit(root, 0)
        return MarketScan(
            LoginMarketPromptPolicy.usable(found, complete, blockedBy != null),
            complete, blockedBy, collected)
    }

    /** Fast bounded witness for complex WebViews with more than 300 nodes.
     * Query Android only for fixed market / dialog markers. This neither
     * clicks the search nor reads/edit any PIN field. */
    private fun marketsVisible(service: AccessibilityService, root: AccessibilityNodeInfo, now: Long, passive: Boolean = false): Boolean {
        if (root.packageName?.toString() != ProductScreenEvidence.PACKAGE ||
            !safe(root, ProductScreenEvidence.PACKAGE, root.windowId)) {
            marketStatus = MarketStatus.NOT_DEGIRO
            marketsReadiness.clear()
            return false
        }
        val windows = service.windows
        val foreground = try {
            windows.count { it.id == root.windowId && it.isActive && it.isFocused } == 1
        } finally { windows.forEach { it.recycle() } }
        if (!foreground) { marketStatus = MarketStatus.UNFOCUSED; marketsReadiness.clear(); return false }
        val observed = mutableSetOf<String>()
        var bounded = true
        for (marker in marketsMarkers + blockers) {
            val matches = root.findAccessibilityNodeInfosByText(marker)
            try {
                if (matches.size > 32) { bounded = false; break }
                for (node in matches) {
                    if (safe(node, ProductScreenEvidence.PACKAGE, root.windowId) &&
                        listOf(node.text, node.contentDescription).any {
                            LoginDialogPolicy.normalize(it).equals(marker, ignoreCase = true) ||
                                (marker == LoginDialogPolicy.PROMO_TITLE && LoginDialogPolicy.promoTitle(it))
                        }) {
                        observed += marker
                        break
                    }
                }
            } finally { matches.forEach { it.recycle() } }
        }
        val scan = marketInputHints(root)
        observed += scan.markers
        if (scan.hintFound) observed += "Mit Namen, ISIN oder Symbol suchen"
        val clearOfDialogs = !LoginDialogPolicy.modalEvidence(observed)
        val valid = foreground && bounded && clearOfDialogs && scan.complete && scan.blockedBy == null
        val state = marketsReadiness.observe(now, root.windowId, valid, observed)
        marketStatus = when {
            !bounded -> MarketStatus.MARKER_COUNT_EXCEEDED
            !scan.complete -> MarketStatus.INCOMPLETE_TREE
            scan.blockedBy != null -> scan.blockedBy
            !clearOfDialogs -> MarketStatus.BLOCKED_DIALOG
            "Mit Namen, ISIN oder Symbol suchen" !in observed -> MarketStatus.SEARCH_PROMPT_MISSING
            !LoginDialogPolicy.verifiedMarkets(observed, false) -> MarketStatus.MARKET_CONTEXT_MISSING
            state == LoginMarketsReadiness.State.VERIFIED -> MarketStatus.VERIFIED
            else -> MarketStatus.SETTLING
        }
        if (state == LoginMarketsReadiness.State.VERIFIED) {
            if (!passive) PinReadinessProbe.finishLogin("LOCAL_PIN_HOME_VISIBLE")
            return true
        }
        return state == LoginMarketsReadiness.State.SETTLING
    }
    // Observe fixed market markers only. No dialog handlers or input actions.
    fun ownerMarkets(service: AccessibilityService): Boolean {
        val root = service.rootInActiveWindow ?: run { marketsReadiness.clear(); return false }
        return try {
            marketsVisible(service, root, SystemClock.elapsedRealtime(), passive = true) &&
                marketStatus == MarketStatus.VERIFIED
        } finally { root.recycle() }
    }
    private fun fail(code: String): Boolean { marketsReadiness.clear(); PinReadinessProbe.finishLogin(code); return true }
    /** true consumes this tick, including unknown/blocked dialogs. */
    fun inspect(service: AccessibilityService, afterEntry: Boolean): Boolean {
        if (!PinReadinessProbe.loginDialogsAllowed) return false
        val now = SystemClock.elapsedRealtime()
        if (afterEntry && postSince == 0L) postSince = now
        if (pending) return true
        val root = service.rootInActiveWindow ?: run {
            marketStatus = MarketStatus.NOT_OBSERVED
            homeSince = 0L
            return true
        }
        val nodes = mutableListOf<AccessibilityNodeInfo>()
        try {
            val pkg = root.packageName?.toString().orEmpty()
            val degiro = pkg == ProductScreenEvidence.PACKAGE
            val owner = when (pkg) {
                ProductScreenEvidence.PACKAGE -> LoginDialogCheck.Owner.DEGIRO
                "com.android.systemui" -> LoginDialogCheck.Owner.SYSTEM_UI
                "com.samsung.android.biometrics.app.setting" -> LoginDialogCheck.Owner.SAMSUNG_BIOMETRICS
                else -> LoginDialogCheck.Owner.OTHER
            }
            val trustedSystem = pkg in setOf("com.android.systemui", "com.samsung.android.biometrics.app.setting") &&
                runCatching { service.packageManager.getApplicationInfo(pkg, 0).flags and ApplicationInfo.FLAG_SYSTEM != 0 }.getOrDefault(false)
            if (!degiro && !trustedSystem) {
                if (!afterEntry && pkg == service.packageName && now - started < 3_000) return true
                if (budget.awaitingFingerprintReturn(now, afterEntry)) {
                    budget.resetObservation(); homeSince = 0L
                    return true
                }
                unrecognizedCheck = LoginDialogCheck.ownerRejected(owner, afterEntry, ownerContext(service, root, now))
                return fail("LOCAL_PIN_DIALOG_UNRECOGNIZED")
            }
            if (!safe(root, pkg, root.windowId)) return fail("LOCAL_PIN_DIALOG_BLOCKED")
            if (degiro) lastDegiroScan = LoginOwnerContext.DegiroScan.WAIT_FOCUS
            val shown = service.windows
            val foreground: AccessibilityWindowInfo
            val associated: Boolean
            try {
                foreground = shown.singleOrNull { it.id == root.windowId && it.isActive && it.isFocused }
                    ?.let { AccessibilityWindowInfo.obtain(it) } ?: return true
                associated = degiro || shown.any { w ->
                    if (w.id == root.windowId || w.layer >= foreground.layer || w.type != AccessibilityWindowInfo.TYPE_APPLICATION) false
                    else { val below = w.root; try { below?.packageName?.toString() == ProductScreenEvidence.PACKAGE } finally { below?.recycle() } }
                }
            } finally { shown.forEach { it.recycle() } }
            try {
                // Prefer a verified, stable Markets witness before scanning the
                // whole accessibility tree. Large legitimate market pages can
                // exceed the bounded 300-node dialog scanner.
                if (degiro && marketsVisible(service, root, now)) return true
                // A WebView can expose a stale editor or a partial tree during a page change.
                // Refresh once, then let the next tick run the full Markets verification.
                if (degiro && !workflowRefreshAttempted && WorkflowLoginHandoff.pending(now) &&
                    (marketStatus == MarketStatus.UNKNOWN_EDITOR || marketStatus == MarketStatus.INCOMPLETE_TREE)) {
                    workflowRefreshAttempted = true
                    marketsReadiness.clear()
                    if (Build.VERSION.SDK_INT >= 33) service.clearCache() else root.refresh()
                    WorkflowService.message = "Bob liest die DEGIRO-Ansicht erneut und setzt den Auftrag nach erkannter Anmeldung fort."
                    return true
                }
                // A successful local PIN entry must not be declared verified
                // until a real market-search view is seen. Allow the WebView
                // extra bounded time to load, without ever repeating the PIN.
                if (afterEntry && now - postSince >= 30_000)
                    return fail("LOCAL_PIN_RESULT_UNVERIFIED")
                // A verified Markets transition may follow an acknowledged
                // dialog close. Check that transition before treating the
                // previous dialog's timeout as an unchanged visible dialog.
                if (budget.expired(now)) return fail("LOCAL_PIN_DIALOG_UNCHANGED")
                val complete = LoginDialogNodeScan.collect(root, object : LoginDialogNodeScan.Access<AccessibilityNodeInfo> {
                    override fun safe(node: AccessibilityNodeInfo) = this@LocalLoginDialogs.safe(node, pkg, root.windowId)
                    override fun labels(node: AccessibilityNodeInfo) = listOf(node.text, node.contentDescription)
                    override fun childCount(node: AccessibilityNodeInfo) = node.childCount
                    override fun child(node: AccessibilityNodeInfo, index: Int) = node.getChild(index)
                    override fun release(node: AccessibilityNodeInfo) { node.recycle() }
                }, { value -> value in LoginDialogPolicy.promoCloseLabels || queries.any { value.contains(it, ignoreCase = true) } }) { node ->
                    nodes += AccessibilityNodeInfo.obtain(node)
                }
                if (!complete) {
                    // The full Markets WebView may exceed the deliberately
                    // small *dialog* scan limit while it settles. During the
                    // explicitly armed one-start flow, wait for the independent
                    // fixed-label Markets witness on the next bounded tick.
                    // No dialog or PIN action is dispatched from an incomplete
                    // tree. Unknown views still time out and stop safely.
                    if (degiro && (LoginToReadHandoff.pending(now) || WorkflowLoginHandoff.pending(now))) {
                        marketsReadiness.clear()
                        return true
                    }
                    return fail("LOCAL_PIN_DIALOG_BLOCKED")
                }
                val labels = nodes.flatMap { listOf(LoginDialogPolicy.normalize(it.text), LoginDialogPolicy.normalize(it.contentDescription)) }.toSet()
                if (degiro) lastDegiroScan = LoginOwnerContext.scanStage(labels)
                val kind = LoginDialogPolicy.identify(degiro, trustedSystem, associated, labels, afterEntry, owner)
                if (kind == null) {
                    budget.resetObservation()
                    val waiting = budget.waiting
                    val suspicious = trustedSystem || LoginDialogPolicy.promoPresent(labels) || labels.any { it in setOf("Abbrechen", "Cancel", "Schließen", LoginDialogPolicy.OFFER, LoginDialogPolicy.NOTICE) }
                    if (suspicious) {
                        homeSince = 0L
                        if (unknownSince == 0L) unknownSince = now
                        if (now - unknownSince >= 6_000) {
                            unrecognizedCheck = LoginDialogCheck.markersRejected(owner, afterEntry, trustedSystem, associated, labels)
                            return fail("LOCAL_PIN_DIALOG_UNRECOGNIZED")
                        }
                        return true
                    }
                    unknownSince = 0L
                    if (waiting != null) budget.gone()
                    val home = degiro && LoginDialogPolicy.verifiedMarkets(labels, afterEntry)
                    // Logged-in DEGIRO can already be showing Markets at Start:
                    // let the one-start flow proceed without touching any PIN key.
                    // Otherwise use the existing local one-attempt login flow.
                    if (afterEntry || home) {
                        if (!home) homeSince = 0L
                        else if (homeSince == 0L) homeSince = now
                        else if (now - homeSince >= 1_000) return fail("LOCAL_PIN_HOME_VISIBLE")
                        return true
                    }
                    return false
                }
                unknownSince = 0L; homeSince = 0L
                if (budget.waiting != null) {
                    if (budget.waiting == kind) return true
                    budget.gone()
                }
                val promo = kind == LoginDialogPolicy.Kind.PORTFOLIO_PROMO
                val promoCrop = if (promo) promoCrop(root, nodes) ?: return fail("LOCAL_PIN_DIALOG_BLOCKED") else null
                val negatives = when (kind) {
                    LoginDialogPolicy.Kind.NOTICE -> setOf("Schließen")
                    LoginDialogPolicy.Kind.PORTFOLIO_PROMO -> LoginDialogPolicy.promoCloseLabels
                    else -> setOf("Abbrechen", "Cancel")
                }
                val candidates = mutableListOf<AccessibilityNodeInfo>()
                try {
                    for (label in nodes.filter { LoginDialogPolicy.normalize(it.text) in negatives || LoginDialogPolicy.normalize(it.contentDescription) in negatives }) {
                        var target: AccessibilityNodeInfo? = AccessibilityNodeInfo.obtain(label)
                        try {
                            // A lone text child may belong to its button; never widen to a shared container.
                            for (depth in 0..2) {
                                val n = target ?: break
                                if (!inRoot(n, root, pkg) || !n.isEnabled) break
                                val ownLabels = listOf(LoginDialogPolicy.normalize(n.text), LoginDialogPolicy.normalize(n.contentDescription)).filter { it.isNotEmpty() }
                                if (ownLabels.any { it !in negatives }) break
                                if (n.isClickable && n.actionList.any { it.id == AccessibilityNodeInfo.ACTION_CLICK }) {
                                    if (candidates.none { it == n }) candidates += AccessibilityNodeInfo.obtain(n)
                                    break
                                }
                                val parent = n.parent ?: break
                                if (parent.childCount != 1) { parent.recycle(); break }
                                n.recycle(); target = parent
                            }
                        } finally { target?.recycle() }
                    }
                    // Only a small isolated close control inside the banner area is eligible.
                    val eligible = if (promoCrop != null) candidates.filter { promoCrop.contains(bounds(it)) } else candidates
                    if (promoCrop != null && candidates.isEmpty()) {
                        return capturePromoCross(service, root, foreground, promoCrop, now)
                    }
                    val target = eligible.singleOrNull() ?: return fail("LOCAL_PIN_DIALOG_BLOCKED")
                    val box = bounds(target)
                    if (promo && (box.width() > bounds(root).width() / 5 || box.height() > bounds(root).width() / 5))
                        return fail("LOCAL_PIN_DIALOG_BLOCKED")
                    if (promoCrop != null && currentPromoCrop(root) != promoCrop) return fail("LOCAL_PIN_DIALOG_BLOCKED")
                    val signature = "$kind:${root.windowId}:${target.viewIdResourceName}:${target.className}:$box"
                    if (!budget.stable(signature, now)) return true
                    if (!budget.reserve(kind, now)) return fail("LOCAL_PIN_DIALOG_REPEATED")
                    // Re-read the complete fixed-label match immediately before the one action.
                    if (!target.refresh() || !ownsNegative(target, root, pkg, negatives) || bounds(target) != box || !target.isEnabled || !target.isClickable || target.actionList.none { it.id == AccessibilityNodeInfo.ACTION_CLICK })
                        return fail("LOCAL_PIN_DIALOG_BLOCKED")
                    val currentLabels = nodes.filter { it.refresh() && inRoot(it, root, pkg) }.flatMap {
                        listOf(LoginDialogPolicy.normalize(it.text), LoginDialogPolicy.normalize(it.contentDescription)) }.toSet()
                    if (LoginDialogPolicy.identify(degiro, trustedSystem, associated, currentLabels, afterEntry, owner) != kind)
                        return fail("LOCAL_PIN_DIALOG_BLOCKED")
                    if (promoCrop != null && currentPromoCrop(root) != promoCrop) return fail("LOCAL_PIN_DIALOG_BLOCKED")
                    if (!dispatch(service, target, root, foreground, box, trustedSystem)) return fail("LOCAL_PIN_DIALOG_ACTION_FAILED")
                    budget.accepted(kind)
                    return true
                } finally { candidates.forEach { it.recycle() } }
            } finally { foreground.recycle() }
        } finally { nodes.forEach { it.recycle() }; root.recycle() }
    }
    // The banner area is derived from the current heading and call-to-action, not a saved device coordinate.
    private fun promoCrop(root: AccessibilityNodeInfo, nodes: List<AccessibilityNodeInfo>): Rect? {
        fun matches(predicate: (CharSequence?) -> Boolean) = nodes.filter { n ->
            safe(n, ProductScreenEvidence.PACKAGE, root.windowId) && inRoot(n, root, ProductScreenEvidence.PACKAGE) &&
                listOf(n.text, n.contentDescription).any(predicate)
        }.map(::bounds).distinct().singleOrNull()
        val title = matches(LoginDialogPolicy::promoTitle) ?: return null
        val cta = matches { LoginDialogPolicy.normalize(it) == LoginDialogPolicy.PROMO_CTA } ?: return null
        val frame = bounds(root); val w = frame.width()
        if (w !in 240..2400 || !frame.contains(title) || !frame.contains(cta) || title.isEmpty || cta.isEmpty ||
            cta.top <= title.bottom || title.centerX() !in frame.left + w / 4..frame.right - w / 4) return null
        val area = Rect(frame.left + w * 72 / 100, (title.top - w * 45 / 100).coerceAtLeast(frame.top),
            frame.left + w * 97 / 100, title.top - w * 8 / 100)
        return area.takeIf { !it.isEmpty && frame.contains(it) }
    }
    private fun currentPromoCrop(root: AccessibilityNodeInfo): Rect? {
        val scan = marketInputHints(root)
        if (!scan.complete || scan.blockedBy != null || !LoginDialogPolicy.promoConfirmed(scan.markers)) return null
        val nodes = mutableListOf<AccessibilityNodeInfo>()
        try {
            val complete = LoginDialogNodeScan.collect(root, object : LoginDialogNodeScan.Access<AccessibilityNodeInfo> {
                override fun safe(node: AccessibilityNodeInfo) = this@LocalLoginDialogs.safe(node, ProductScreenEvidence.PACKAGE, root.windowId)
                override fun labels(node: AccessibilityNodeInfo) = listOf(node.text, node.contentDescription)
                override fun childCount(node: AccessibilityNodeInfo) = node.childCount
                override fun child(node: AccessibilityNodeInfo, index: Int) = node.getChild(index)
                override fun release(node: AccessibilityNodeInfo) { node.recycle() }
            }, { LoginDialogPolicy.promoTitle(it) || it == LoginDialogPolicy.PROMO_CTA }) { nodes += AccessibilityNodeInfo.obtain(it) }
            return if (complete) promoCrop(root, nodes) else null
        } finally { nodes.forEach { it.recycle() } }
    }
    @android.annotation.TargetApi(34)
    private fun capturePromoCross(service: AccessibilityService, root: AccessibilityNodeInfo,
        foreground: AccessibilityWindowInfo, crop: Rect, now: Long): Boolean {
        marketsReadiness.clear()
        if (Build.VERSION.SDK_INT < 34 || currentPromoCrop(root) != crop || foreground.displayId != Display.DEFAULT_DISPLAY)
            return fail("LOCAL_PIN_DIALOG_BLOCKED")
        if (now - lastPromoCapture < 650) return true
        val frame = bounds(root)
        val window = root.windowId
        val report = PinReadinessProbe.reportId
        lastPromoCapture = now; pending = true
        fun active() = PinReadinessProbe.loginDialogsAllowed && PinReadinessProbe.reportId == report
        try {
            service.takeScreenshotOfWindow(window, service.mainExecutor, object : AccessibilityService.TakeScreenshotCallback {
                override fun onFailure(errorCode: Int) { pending = false; if (active()) fail("LOCAL_PIN_DIALOG_BLOCKED") }
                override fun onSuccess(result: AccessibilityService.ScreenshotResult) {
                    val buffer = result.hardwareBuffer
                    val candidate = try {
                        if (!active()) null else Bitmap.wrapHardwareBuffer(buffer, result.colorSpace)?.let { source ->
                            try {
                                if (source.width != frame.width() || source.height != frame.height()) null else {
                                    val region = Bitmap.createBitmap(source, crop.left - frame.left, crop.top - frame.top, crop.width(), crop.height())
                                    try {
                                        val readable = region.copy(Bitmap.Config.ARGB_8888, false)
                                        try { readable?.let { LoginPromoCross.locate(it.width, it.height, frame.width(), it::getPixel) } }
                                        finally { readable?.recycle() }
                                    } finally { if (region !== source) region.recycle() }
                                }
                            } finally { source.recycle() }
                        }
                    } catch (_: RuntimeException) { null } finally { buffer.close(); pending = false }
                    if (!active()) return
                    if (candidate == null) {
                        budget.resetObservation()
                        if (++promoCaptureMisses >= 3) fail("LOCAL_PIN_DIALOG_BLOCKED")
                        return
                    }
                    promoCaptureMisses = 0
                    val fresh = service.rootInActiveWindow ?: return
                    try {
                        if (fresh.windowId != window || !safe(fresh, ProductScreenEvidence.PACKAGE, window) ||
                            bounds(fresh) != frame || currentPromoCrop(fresh) != crop) { budget.resetObservation(); return }
                        val x = crop.left + candidate.x; val y = crop.top + candidate.y
                        val box = Rect(x - 5, y - 5, x + 5, y + 5)
                        if (!crop.contains(box)) return
                        val at = SystemClock.elapsedRealtime()
                        if (!budget.stable("PROMO_VISUAL:$window:$x:$y:$crop", at)) return
                        val windows = service.windows
                        try {
                            val current = windows.singleOrNull { it.id == window && it.isActive && it.isFocused } ?: return
                            val kind = LoginDialogPolicy.Kind.PORTFOLIO_PROMO
                            if (!budget.reserve(kind, at)) { fail("LOCAL_PIN_DIALOG_REPEATED"); return }
                            if (!dispatch(service, null, fresh, current, box, false)) { fail("LOCAL_PIN_DIALOG_ACTION_FAILED"); return }
                            budget.accepted(kind)
                        } finally { windows.forEach { it.recycle() } }
                    } finally { fresh.recycle() }
                }
            })
        } catch (_: RuntimeException) { pending = false; return fail("LOCAL_PIN_DIALOG_BLOCKED") }
        return true
    }
    // Failure-only metadata: do not query labels or search for actionable nodes in another app.
    private fun ownerContext(service: AccessibilityService, root: AccessibilityNodeInfo, now: Long): LoginOwnerContext {
        var focusedKind = LoginOwnerContext.RootKind.UNAVAILABLE
        var sameWindow = false
        runCatching {
            val shown = service.windows
            try {
                val focused = shown.filter { it.isActive && it.isFocused }
                if (focused.size > 1) focusedKind = LoginOwnerContext.RootKind.AMBIGUOUS
                else focused.singleOrNull()?.let { window ->
                    sameWindow = window.id == root.windowId
                    val focusedRoot = window.root
                    try {
                        if (focusedRoot != null) focusedKind = LoginOwnerContext.classify(
                            focusedRoot.packageName?.toString(), service.packageName)
                    } finally { focusedRoot?.recycle() }
                }
            } finally { shown.forEach { it.recycle() } }
        }
        val pkg = root.packageName?.toString()
        val kind = LoginOwnerContext.classify(pkg, service.packageName)
        // The OTHER category hid the remaining cause. Record only this root's Android
        // package metadata; no app inventory, labels or field contents are inspected.
        val packageEvidence = if (kind == LoginOwnerContext.RootKind.OTHER && LoginPackageEvidence.validName(pkg)) {
            val info = runCatching { service.packageManager.getApplicationInfo(pkg!!, 0) }.getOrNull()
            val resolution = when {
                info == null || info.packageName != pkg -> LoginPackageEvidence.Resolution.NOT_RESOLVED
                info.flags and ApplicationInfo.FLAG_SYSTEM != 0 -> LoginPackageEvidence.Resolution.INSTALLED_SYSTEM
                else -> LoginPackageEvidence.Resolution.INSTALLED_APP
            }
            LoginPackageEvidence.create(pkg, resolution)
        } else null
        return LoginOwnerContext(kind, focusedKind, sameWindow, budget.fingerprintProgress(now), packageEvidence, lastDegiroScan)
    }
    private fun dispatch(service: AccessibilityService, target: AccessibilityNodeInfo?, root: AccessibilityNodeInfo,
        foreground: AccessibilityWindowInfo, box: Rect, system: Boolean): Boolean {
        if (!PinReadinessProbe.loginDialogsAllowed || (service.getSystemService(Context.KEYGUARD_SERVICE) as android.app.KeyguardManager).isKeyguardLocked ||
            !LocalPinVault.available(service) || PhoneRemote.active() ||
            MorningReadRun.running || GoldSearchRun.running || ProductReadRequest.active(SystemClock.elapsedRealtime()) ||
            !service.getSharedPreferences("product_reader", Context.MODE_PRIVATE).getBoolean("enabled", false)) return false
        val screen = bounds(root)
        val point = SearchTapPolicy.center(SearchTapPolicy.Box(box.left, box.top, box.right, box.bottom),
            SearchTapPolicy.Box(screen.left, screen.top, screen.right, screen.bottom)) ?: return false
        val shown = service.windows
        try {
            val current = shown.singleOrNull { it.id == foreground.id && it.isActive && it.isFocused } ?: return false
            if (Build.VERSION.SDK_INT >= 30 && current.displayId != Display.DEFAULT_DISPLAY) return false
            if (shown.any { it.id != current.id && it.layer >= current.layer && Rect().also { r -> it.getBoundsInScreen(r) }.contains(point.first, point.second) }) return false
        } finally { shown.forEach { it.recycle() } }
        val active = service.rootInActiveWindow ?: return false
        try { if (active.windowId != root.windowId || active.packageName != root.packageName || !safe(active, root.packageName.toString(), root.windowId)) return false }
        finally { active.recycle() }
        // System dialogs: only the exposed negative action, never a coordinate fallback.
        if (system) return target?.performAction(AccessibilityNodeInfo.ACTION_CLICK) == true
        pending = true
        val run = PinReadinessProbe.reportId
        val path = Path().apply { moveTo(point.first.toFloat(), point.second.toFloat()) }
        val accepted = service.dispatchGesture(GestureDescription.Builder().addStroke(GestureDescription.StrokeDescription(path, 0, 60)).build(),
            object : AccessibilityService.GestureResultCallback() {
                override fun onCompleted(gestureDescription: GestureDescription?) { pending = false }
                override fun onCancelled(gestureDescription: GestureDescription?) {
                    pending = false
                    if (PinReadinessProbe.running && PinReadinessProbe.reportId == run) fail("LOCAL_PIN_DIALOG_ACTION_FAILED")
                }
            }, null)
        if (!accepted) pending = false
        return accepted
    }
}
