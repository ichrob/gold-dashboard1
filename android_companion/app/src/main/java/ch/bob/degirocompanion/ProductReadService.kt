package ch.bob.degirocompanion

import android.accessibilityservice.AccessibilityServiceInfo
import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.AccessibilityButtonController
import android.app.KeyguardManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Rect
import android.os.PowerManager
import android.os.SystemClock
import android.os.Handler
import android.os.Looper
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo
import android.widget.Toast
import java.time.Instant

/** Explicit one-minute reading request or accessibility button; only bounded scroll actions on validated product pages. */
class ProductReadService : AccessibilityService() {
    private val goldWindow = GoldWindowLease()
    private fun fullGoldRead() = GoldSearchRun.running && GoldSearchRun.searchOnlyQuery == null &&
        PhoneRemote.active()

    private fun missingGoldWindow(otherApp: Boolean) {
        if (!fullGoldRead()) return
        navigationStability.clear()
        if (goldWindow.unavailable(SystemClock.elapsedRealtime(), otherApp)) {
            Toast.makeText(this, "Goldliste wartet. Bitte DEGIRO im Vordergrund lassen.", Toast.LENGTH_LONG).show()
        }
    }

    private val navigationStability=ReadNavigationStability()
    private val symbolMemory by lazy { getSharedPreferences("degiro_symbol_identity_v1", MODE_PRIVATE) }
    private var writtenSearchNode: AccessibilityNodeInfo? = null
    private var writtenSearchQuery = ""
    private fun clearWrittenSearch() { writtenSearchNode?.recycle(); writtenSearchNode=null; writtenSearchQuery="" }
    private fun rememberWrittenSearch(node: AccessibilityNodeInfo, query: String) {
        clearWrittenSearch(); writtenSearchNode=AccessibilityNodeInfo.obtain(node); writtenSearchQuery=query
    }
    private var searchTapAttempted = false
    private var resultTapAttempted = false
    private var inputTapAttempted = false
    private var inputClickAttempted = false
    private var inputFocusAttempted = false
    private var localResearchAwaitingDegiro = false
    private var localResearchWaitTicket = ""
    private var localResearchOwnerLoginWaiting = false
    private var localResearchLoginTicket = ""
    private var localResearchPendingTicket = ""
    private var opticalFocusAttempts = 0
    private var opticalFocusSent = false
    private var researchBrokerWindow = -1
    private var researchWindowTicket = ""
    private var localResearchGoldRebuilding = false
    // Passive grace after the already authorized research handoff; never
    // enables a search action, new session or broker UI interaction.
    private var localResearchHandoffAt = 0L
    private var localResearchHandoffTicket = ""
    private var localResearchScreenLease: PowerManager.WakeLock? = null
    private fun clearLocalResearchWait() {
        localResearchPendingTicket = ""
        localResearchAwaitingDegiro = false
        localResearchWaitTicket = ""
        localResearchOwnerLoginWaiting = false
        localResearchLoginTicket = ""
        localResearchGoldRebuilding = false
        localResearchScreenLease?.let { if(it.isHeld) it.release() }
        localResearchScreenLease = null
    }
    /** The server receipt previously released its nine-minute wake lease
     * BEFORE the owner could return to DEGIRO and finish the local ISIN read.
     * Keep the already-unlocked display dim through this one original,
     * owner-started research handoff. Never wake, unlock, open or log in.
     * The lease ends on success, STOP, lock, expiry or service interruption.
     */
    @Suppress("DEPRECATION")
    private fun keepLocalResearchScreen(ticket:String) {
        if(!PhoneRemote.active() || PhoneRemote.sessionId()!=ticket ||
            localResearchScreenLease?.isHeld==true) return
        val power=getSystemService(POWER_SERVICE) as PowerManager
        val keyguard=getSystemService(KEYGUARD_SERVICE) as KeyguardManager
        if(!power.isInteractive || keyguard.isKeyguardLocked || keyguard.isDeviceLocked)return
        runCatching {
            power.newWakeLock(PowerManager.SCREEN_DIM_WAKE_LOCK,"Bob:OwnerGoldResearch").also {
                localResearchScreenLease=it
                it.setReferenceCounted(false)
                it.acquire(LocalResearchForegroundPolicy.MAX_WAIT_MS)
            }
        }.onSuccess {
            ProductReadDiagnostics.record(
                ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_SCREEN_HELD)
        }.onFailure {
            localResearchScreenLease=null
            ProductReadDiagnostics.record(
                ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_SCREEN_HOLD_FAILED)
        }
    }
    /** Only an authentic DEGIRO login prompt permits the OWNER to tap PIN/
     * password controls while the automatic research is paused. This method
     * never reads or stores the input value and never performs an action.
     */
    private fun ownerLoginTouchAllowed(root:AccessibilityNodeInfo):Boolean {
        if(!localResearchOwnerLoginWaiting ||
            localResearchLoginTicket!=PhoneRemote.sessionId() ||
            root.packageName?.toString()!=ProductScreenEvidence.PACKAGE)return false
        val live=mutableListOf<AccessibilityNodeInfo>()
        val descriptions=mutableListOf<MorningReadPolicy.Node>()
        return try {
            navigationTree(root,live,descriptions)
            LocalResearchOwnerLoginPolicy.visible(descriptions)
        } catch(_:Exception) { false }
        finally { live.forEach { it.recycle() } }
    }
    /** One gesture then bounded semantic fallback, only after local list capture. */
    private var postListGestureAttempted = false
    private var nativeBackSteps = 0
    private var categorySteps = 0
    /** Scope-only extension for the explicitly started full Gold list. All
     * ordinary single-product reads retain the 60-second request budget. */
    private fun startBoundedGoldOrProductRead() {
        val now=SystemClock.elapsedRealtime()
        if(GoldSearchRun.running && GoldSearchRun.searchOnlyQuery==null &&
            !GoldSearchRun.openingProduct) ProductReadRequest.startGoldList(now)
        else ProductReadRequest.start(now)
    }
    private var searchCategoryTappedAt = 0L
    private var listGeneration = 0
    private var listBusy = false
    private var listScrolled = false
    private var listScrollTries = 0
    private var listScrollRecoveryUsed = false
    private var listScrollStartedAt = 0L
    private var listScrollFrame: Rect? = null
    private var listScrollOriginalAnchors: List<MorningListRegions.Anchor>? = null
    private fun resetStationaryScrollRecovery() {
        listScrollRecoveryUsed=false;listScrollStartedAt=0L;listScrollFrame=null;listScrollOriginalAnchors=null
    }
    // Once per owner-started Gold list: make the fourth photo cover a new
    // observed viewport instead of repeating the identical verified footer.
    private var listGapReframeSent = false
    private var listGapReframeAttempted = false
    private var listFirstIds = emptyList<String>()
    private val listSeenIds = mutableSetOf<String>()
    private val listCoveredIds = mutableSetOf<String>()
    private var listCropTop: Int? = null
    private var listWindowId: Int? = null
    private val listImages = org.json.JSONArray()
    private var listBatch = ""
    private var listResumeChecked = false
    private var listTopSeekSteps = 0
    private var listAllResultsTappedAt = 0L
    private var listGenericTurboFallback = false
    private var listGoldPreviewConfirmed = false
    private var listVerifiedPreviewFallback = false
    private var listGenericTurboBackAt = 0L
    private fun resetListCapture() {
        listGeneration++; listResumeChecked=false; listTopSeekSteps=0; listAllResultsTappedAt=0L
        listGenericTurboFallback=false;listGoldPreviewConfirmed=false
        listVerifiedPreviewFallback=false;listGenericTurboBackAt=0L
        listBusy=false; listScrolled=false; listScrollTries=0; listGapReframeSent=false; listGapReframeAttempted=false
        resetStationaryScrollRecovery()
        listFirstIds=emptyList(); listSeenIds.clear(); listCoveredIds.clear(); listCropTop=null; listWindowId=null; while(listImages.length()>0) listImages.remove(0)
        listBatch=java.util.UUID.randomUUID().toString().replace("-","")
    }
    private var batchTransition = false
    private var lastNavigation = 0L
    private var lastNavigationIssue = ""
    private val pageReader = ProductPageReader()
    private var batchReadWindow: Int? = null
    private var batchResultOpened = false
    private var resultWindow = -1
    private var resultIsin = ""
    private fun openedResearchResult(window:Int) = MorningReadRun.researchOnlyActive() &&
        batchResultOpened && resultWindow==window && resultIsin==MorningReadRun.target
    private fun canSeekSymbol(window:Int) = MorningReadRun.importedListRun() || openedResearchResult(window)
    private val productReturnTransition = ProductReturnTransition()
    private val remoteSearchProgress = SearchClickProgress()
    private val remoteGestureBudget = RemoteGestureBudget()
    private val automaticSearchProgress = SearchClickProgress()
    private val handler = Handler(Looper.getMainLooper())
    private val pinProbeTick = object : Runnable {
        override fun run() {
            if (!PinReadinessProbe.active()) return
            val scanStart=SystemClock.elapsedRealtime()
            if (!(getSystemService(POWER_SERVICE) as PowerManager).isInteractive ||
                (getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked) {
                PinReadinessProbe.stop("Bildschirm gesperrt. PIN-Test beendet.", PinKeypadExerciseTrace.Reason.SCREEN_LOCKED); return
            }
            if (!getSharedPreferences("product_reader", MODE_PRIVATE).getBoolean("enabled", false)) {
                PinReadinessProbe.stop("Lesefreigabe beendet. PIN-Test beendet.", PinKeypadExerciseTrace.Reason.ACCESS_DISABLED); return
            }
            runCatching {
                if (!PinReadinessProbe.inspectLoginDialogs(this@ProductReadService)) {
                    if (android.os.Build.VERSION.SDK_INT >= 33 && PinReadinessProbe.renewObservation()) {
                        // Discard the old tree. Verify dialogs and keypad again on the next tick.
                        clearCache()
                        return@runCatching
                    }
                    val root = productRoot(record = false)
                    try { PinReadinessProbe.inspect(root) } finally { root?.recycle() }
                }
            }.onFailure { PinReadinessProbe.stop("Ansicht nicht zugänglich. PIN-Test beendet.", PinKeypadExerciseTrace.Reason.EXCEPTION) }
            if (PinReadinessProbe.running) handler.postDelayed(this, LoginObservationClock.delay(
                SystemClock.elapsedRealtime()-scanStart,PinReadinessProbe.waitingForKeypad))
        }
    }
    /** Restart only the *locally* selected idle entry-read readiness, in its
     * original 15-minute lease. Never dismiss a secure keyguard, re-enter the
     * Samsung PIN, launch an order UI, or extend expired owner consent.
     * Android may reject activity starts from the background; fail closed.
     */
    private fun resumeEntryAfterOwnerUnlock(attempt:Int=0) {
        if(!PhoneRemote.waitingForOwnerUnlock())return
        val power=getSystemService(POWER_SERVICE) as PowerManager
        val keyguard=getSystemService(KEYGUARD_SERVICE) as KeyguardManager
        if(!power.isInteractive || keyguard.isKeyguardLocked || keyguard.isDeviceLocked)return
        val root=rootInActiveWindow
        val brokerForeground=try { root?.packageName?.toString()==ProductScreenEvidence.PACKAGE }
            finally { root?.recycle() }
        if(brokerForeground) {
            PhoneRemote.resumeAfterOwnerUnlock(this, true)
            return
        }
        if(attempt==0) {
            val launch=packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE) ?: return
            if(runCatching { startActivity(launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }.isFailure)return
        }
        if(attempt<4) handler.postDelayed({resumeEntryAfterOwnerUnlock(attempt+1)},500)
    }
    private var screenReceiverRegistered = false
    private val screenOff = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            val action=intent?.action
            if(action==Intent.ACTION_USER_PRESENT ||
                action==Intent.ACTION_SCREEN_ON) {
                if(action==Intent.ACTION_USER_PRESENT) {
                    PhoneRemote.noteOwnerPresentForUnlockTest()
                    handler.postDelayed({ runCatching { MorningReadTransfer.automaticResults(this@ProductReadService) } },1000)
                }
                // SCREEN_ON can precede the keyguard: the explicit checks above
                // will not resume a locked Android device.
                if(PhoneRemote.waitingForOwnerUnlock())
                    handler.postDelayed({ resumeEntryAfterOwnerUnlock() },350)
                return
            }
            if(intent?.action!=Intent.ACTION_SCREEN_OFF) return
            DegiroReadOnlySession.finish("BILDSCHIRM_GESPERRT")
            // Owner pressing the Samsung power button immediately ends the
            // voluntary trade-screen wake lease, with no automatic unlock.
            BobTradeDimMode.stop("Samsung wurde gesperrt.")
            // Snapshot active work BEFORE stopping the PIN probe. Otherwise its
            // onStop callback can change the flags, and a product test might be
            // mistaken for an idle, resumable entry-read session.
            val reading=ProductReadRequest.active(SystemClock.elapsedRealtime()) ||
                MorningReadRun.running || GoldSearchRun.running
            val pinRunning=PinReadinessProbe.running
            val handoffPending=LoginToReadHandoff.pending(SystemClock.elapsedRealtime())
            val inProgress=reading || pinRunning || handoffPending
            if(PhoneRemote.pauseForScreenLock(inProgress)) return
            // Lock aborts a running test. Invalidate the verified-PIN handoff
            // before callbacks can schedule any further DEGIRO navigation.
            LoginToReadHandoff.clear()
            if(pinRunning) PinReadinessProbe.stop(
                "Bildschirm ausgeschaltet. PIN-Test beendet.",
                PinKeypadExerciseTrace.Reason.SCREEN_LOCKED)
            PhoneRemote.stop(this@ProductReadService,"SCREEN_LOCKED")
            if(reading) {
                MorningReadRun.stop(this@ProductReadService,"SCREEN_LOCKED")
                GoldSearchRun.stop("SCREEN_LOCKED",Instant.now().toString())
                ProductReadRequest.cancel()
                ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.LOCKED)
                ProductReadSession.put(ProductScreenEvidence.Result(
                    message="Bildschirm ausgeschaltet. Aktive Lesung beendet; neuer Test nach Entsperrung möglich."),
                    SystemClock.elapsedRealtime())
            }
        }
    }
    private var screenLease: PowerManager.WakeLock? = null
    private val requestDeadline = Runnable { ProductReadRequest.cancel(ProductReadRequest.End.TIMEOUT) }
    private fun releaseScreen() {
        handler.removeCallbacks(requestDeadline)
        screenLease?.let { if (it.isHeld) it.release() }
        screenLease = null
    }
    @Suppress("DEPRECATION")
    private fun keepScreenForRequest() {
        releaseScreen()
        val remaining = ProductReadRequest.remainingMillis(SystemClock.elapsedRealtime())
        if (remaining <= 0) return
        handler.postDelayed(requestDeadline, remaining)
        val power = getSystemService(POWER_SERVICE) as PowerManager
        if (!power.isInteractive || (getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked) {
            GoldSearchRun.stop("SCREEN_LOCKED",Instant.now().toString())
            MorningReadRun.stop(this@ProductReadService,"SCREEN_LOCKED")
            ProductReadRequest.cancel()
            ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.LOCKED)
            return
        }
        // The activity window is no longer foreground while DEGIRO is read.
        // No wake-up flag: never turn on or unlock a deliberately locked phone.
        runCatching {
            power.newWakeLock(PowerManager.SCREEN_DIM_WAKE_LOCK, "Bob:ProductRead").also {
                screenLease = it
                it.setReferenceCounted(false)
                it.acquire(remaining)
            }
        }.onSuccess { ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.SCREEN_HELD) }
            .onFailure {
                releaseScreen()
                handler.postDelayed(requestDeadline, remaining)
                ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.SCREEN_HOLD_FAILED)
                Toast.makeText(this, "Bildschirm konnte nicht wachgehalten werden. Während der Prüfung eingeschaltet lassen.", Toast.LENGTH_LONG).show()
            }
    }
    private var readQueued = false
    private val pendingRead = object : Runnable {
        override fun run() {
            readQueued = false
            if (ProductReadRequest.attempt(SystemClock.elapsedRealtime())) readOnce(automatic = true)
            if (ProductReadRequest.active(SystemClock.elapsedRealtime())) queueRead(2000)
        }
    }
    private fun queueRead(delay: Long) {
        if (!readQueued && ProductReadRequest.active(SystemClock.elapsedRealtime())) {
            readQueued = true
            handler.postDelayed(pendingRead, delay)
        }
    }
    private val callback = object : AccessibilityButtonController.AccessibilityButtonCallback() {
        override fun onClicked(controller: AccessibilityButtonController) { if(!PinReadinessProbe.running) readOnce() }
    }
    private fun localLoginEventScope(active: Boolean) {
        // System event metadata is needed only for cancellation/user-interruption in the explicit local run.
        val packages = if (active) arrayOf(ProductScreenEvidence.PACKAGE,
            "com.android.systemui", "com.samsung.android.biometrics.app.setting")
            else arrayOf(ProductScreenEvidence.PACKAGE)
        val current = serviceInfo
        if (current?.packageNames?.contentEquals(packages) == true) return
        // A freshly rebound service can lack its per-connection info. Use only
        // this exact installed and enabled component to supply its settings.
        val info = current ?: getSystemService(android.view.accessibility.AccessibilityManager::class.java)
            ?.getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK)
            ?.singleOrNull { android.content.ComponentName.unflattenFromString(it.id) ==
                android.content.ComponentName(this, ProductReadService::class.java) }
            ?: error("Produktlesedienst noch nicht bereit.")
        info.packageNames = packages
        serviceInfo = info
    }
    /** Continue only the one locally authorized, verified PIN handoff.
     * Android may temporarily return no accessibility root while the verified
     * Markets WebView settles. Retry that one state only, never another app,
     * a locked device, a login/order view, or a new unrequested session.
     */
    private fun beginReadAfterVerifiedPin(attempt: Int, searchQuery: String? = null,
            ticket: Int = LoginToReadHandoff.generation, sessionOnly: Boolean = false,
            freshGold: Boolean = false,
            detailRefresh: LoginToReadHandoff.DetailRefresh? = null,
            entryReadOnly: Boolean = false, resumeAfterOwnerUnlock: Boolean = false) {
        if (ticket != LoginToReadHandoff.generation) return
        fun fail(code: String) {
            PhoneRemote.stop(this,code)
            // No GoldSearchRun exists yet; stop() alone does not record failure.
            GoldSearchRun.event(code,Instant.now().toString())
            ProductReadRequest.cancel()
            ProductReadSession.put(ProductScreenEvidence.Result(message=MorningReadUiPolicy.reason(code)),
                SystemClock.elapsedRealtime())
            PhoneDiagnostics.queue(this)
        }
        if(PinReadinessProbe.running || PhoneRemote.active() ||
            GoldSearchRun.running || MorningReadRun.running ||
            ProductReadRequest.active(SystemClock.elapsedRealtime())) {
            // Preserve any concurrently running, user-started reader.
            PhoneDiagnostics.queue(this)
            return
        }
        if(!getSharedPreferences("product_reader",MODE_PRIVATE).getBoolean("enabled",false)) {
            fail("LOGIN_HANDOFF_DISABLED");return
        }
        if(!(getSystemService(POWER_SERVICE) as PowerManager).isInteractive ||
            (getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked) {
            fail("SCREEN_LOCKED");return
        }
        val root=rootInActiveWindow
        if(root==null) {
            if(PostLoginRootRetryPolicy.canRetry(attempt)) {
                handler.postDelayed({beginReadAfterVerifiedPin(attempt+1,searchQuery,ticket,
                    sessionOnly,freshGold,detailRefresh,entryReadOnly,
                    resumeAfterOwnerUnlock)},350)
            } else fail("LOGIN_HANDOFF_NO_ROOT")
            return
        }
        val brokerVisible=try { root.packageName?.toString()==ProductScreenEvidence.PACKAGE }
                          finally { root.recycle() }
        if(!brokerVisible) { fail("LOGIN_HANDOFF_OTHER_APP");return }
        runCatching {
            check(!entryReadOnly || sessionOnly) {
                "Einstiegskurs-Anmeldung benötigt die getrennte Bereitschaft."
            }
            PhoneRemote.start(this,entryReadOnly=entryReadOnly,
                resumeAfterOwnerUnlock=resumeAfterOwnerUnlock)
            check(PhoneRemote.active()) { "Handy-Sitzung konnte nicht gestartet werden." }
            if (!sessionOnly) {
                if(detailRefresh!=null) MorningReadRun.beginDiscovered(this,detailRefresh.entries.map { it.isin },
                    detailRefresh.batch,detailRefresh.entries.associate { it.isin to it.missingFields },detailRefresh.listAt)
                else if(searchQuery != null) GoldSearchRun.startSearch(searchQuery)
                else if(freshGold || !MorningReadRun.resumeRecent(this)) GoldSearchRun.start()
                detailRefresh?.formDraft?.let { StopLossPrefillSession.bindRead(it) }
                startBoundedGoldOrProductRead()
            }
            PhoneDiagnostics.queue(this)
        }.onFailure { fail("LOGIN_HANDOFF_START_FAILED") }
    }

    override fun onServiceConnected() {
        PinReadinessProbe.onLoginTouch = { node, bounds, window, completed -> dispatchLocalPinTouch(node, bounds, window, completed) }
        PinReadinessProbe.onDigitTouch = { node, bounds, window, completed -> dispatchPinTestZero(node, bounds, window, completed) }
        PinReadinessProbe.onDeleteTouch = { node, bounds, window, completed -> dispatchPinTestDelete(node, bounds, window, completed) }
        PinReadinessProbe.onStop = {
            // Consume the one-start intent on EVERY termination, including
            // failure and user STOP. Only verified Markets can continue.
            val workflowPending = WorkflowLoginHandoff.pending(SystemClock.elapsedRealtime())
            val workflowFailure = WorkflowLoginHandoff.failureHandler(SystemClock.elapsedRealtime())
            val workflowNext = WorkflowLoginHandoff.complete(PinReadinessProbe.resultCode, SystemClock.elapsedRealtime())
            val workflowTicket = WorkflowLoginHandoff.generation
            if (workflowNext != null) handler.post {
                if (workflowTicket == WorkflowLoginHandoff.generation) workflowNext()
            } else if (workflowPending) {
                WorkflowService.message = if (PinReadinessProbe.resultCode == "LOCAL_PIN_TIMEOUT" &&
                    PinReadinessProbe.loginMarketStatus == "UNKNOWN_EDITOR")
                    "Auftrag nicht gestartet: Bob konnte ein Eingabefeld auf der DEGIRO-Seite nicht zuordnen."
                else "DEGIRO-Anmeldung nicht bestätigt; Auftrag nicht gestartet: " + PinReadinessProbe.resultCode
                workflowFailure?.invoke(WorkflowService.message)
            }
            val detailRefresh = LoginToReadHandoff.detailRefresh
            val freshGold = LoginToReadHandoff.freshGold
            val sessionOnly = LoginToReadHandoff.sessionOnly
            val entryReadOnly = LoginToReadHandoff.entryReadOnly
            val resumeAfterOwnerUnlock = LoginToReadHandoff.resumeAfterOwnerUnlock
            val searchQuery = LoginToReadHandoff.searchQuery
            val proceed = LoginToReadHandoff.consume(PinReadinessProbe.resultCode, SystemClock.elapsedRealtime())
            runCatching { localLoginEventScope(false) }
            handler.removeCallbacks(pinProbeTick)
            PhoneDiagnostics.recordPinProbe(this)
            val ticket = LoginToReadHandoff.generation
            if (proceed) handler.post {
                beginReadAfterVerifiedPin(0,searchQuery,ticket,sessionOnly,freshGold,
                    detailRefresh,entryReadOnly,resumeAfterOwnerUnlock)
            }
        }
        PinReadinessProbe.onTimeout = {
            // Return only from the app explicitly opened for this test, never another foreground app.
            val unlocked = (getSystemService(POWER_SERVICE) as PowerManager).isInteractive &&
                !(getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked
            if (unlocked) runCatching {
                val foreground = rootInActiveWindow
                val inDegiro = try { foreground?.packageName?.toString() == ProductScreenEvidence.PACKAGE }
                    finally { foreground?.recycle() }
                if (inDegiro) startActivity(Intent(this, ProductReadActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP))
            }
        }
        PinReadinessProbe.onStart = {
            handler.removeCallbacks(pinProbeTick)
            if (runCatching { localLoginEventScope(PinReadinessProbe.localLoginActive) }.isSuccess)
                handler.postDelayed(pinProbeTick, 700)
            else {
                val reason = "Android hat die Dialogfreigabe des Lesedienstes nicht bestätigt."
                PinReadinessProbe.stop(reason)
                throw IllegalStateException(reason)
            }
        }
        LoginToReadHandoff.observeOwnerLogin = { ticket ->
            val observer = LocalLoginDialogs()
            val poll = object: Runnable {
                override fun run() {
                    if(ticket != LoginToReadHandoff.generation) return
                    val now = SystemClock.elapsedRealtime()
                    val lock = getSystemService(KEYGUARD_SERVICE) as KeyguardManager
                    if(!LoginToReadHandoff.ownerPending(ticket,now) || lock.isKeyguardLocked ||
                        lock.isDeviceLocked || !(getSystemService(POWER_SERVICE) as PowerManager).isInteractive ||
                        !getSharedPreferences("product_reader", MODE_PRIVATE).getBoolean("enabled",false) ||
                        PinReadinessProbe.running || PhoneRemote.active() || MorningReadRun.running ||
                        GoldSearchRun.running || ProductReadRequest.active(now)) {
                        LoginToReadHandoff.finishOwner(ticket,now,false)
                        return
                    }
                    val verified = runCatching { observer.ownerMarkets(this@ProductReadService) }
                    if(verified.getOrNull() == false) {
                        handler.postDelayed(this,1000L)
                        return
                    }
                    if(LoginToReadHandoff.finishOwner(ticket,SystemClock.elapsedRealtime(),
                            verified.getOrDefault(false))) {
                        beginReadAfterVerifiedPin(0, freshGold=true)
                    }
                }
            }
            check(handler.postDelayed(poll,700L))
        }
        PhoneRemote.reader={command -> remoteRead(command)}
        MorningListDelivery.onConfirmed={ plan, batch ->
            if(plan.isNotEmpty() && PhoneRemote.active()) {
                MorningReadRun.beginDiscovered(this,plan.map { it.isin },batch,
                    plan.associate { it.isin to it.missingFields })
                ProductReadRequest.start(SystemClock.elapsedRealtime())
            } else PhoneRemote.stop(this,"COMPLETED")
        }
        MorningListDelivery.onProvisionalResearch={ local ->
            // The server rejected precisely one of ten list rows. Begin the
            // quarantined existing per-ISIN reader only in the original,
            // owner-started unlocked session. Samsung can take a few frames
            // after scrolling the Gold list before exposing the EditText.
            check(local.size in 1..10 && local.distinct()==local &&
                local.all(SeriesEvidence::validIsin))
            val ticket=PhoneRemote.sessionId()
            check(PhoneRemote.active())
            // The OCR receipt released its own dim-screen lease; carry it
            // into the read-only research phase before Android sleeps.
            opticalFocusAttempts = 0
            opticalFocusSent = false
            researchBrokerWindow = -1
            researchWindowTicket = ticket
            localResearchPendingTicket = ticket
            keepLocalResearchScreen(ticket)
            continueLocalGoldResearch(local.toList(),ticket,0,
                SystemClock.elapsedRealtime())
        }
        MorningListDelivery.onFreshCaptureRequired={
            // A previously rejected saved batch must NOT consume a whole
            // explicit one-tap start. The server has already returned a
            // terminal enhanced verification failure. Resume() archives it.
            // Continue only if the original, unlocked DEGIRO read session
            // is still active and in the foreground; no wake/unlock/login.
            val power=getSystemService(POWER_SERVICE) as PowerManager
            val keyguard=getSystemService(KEYGUARD_SERVICE) as KeyguardManager
            val root=productRoot(false)
            val inDegiro=try { root?.packageName?.toString()==ProductScreenEvidence.PACKAGE }
                finally { root?.recycle() }
            check(PhoneRemote.active() && inDegiro && power.isInteractive &&
                !keyguard.isKeyguardLocked && !keyguard.isDeviceLocked &&
                !GoldSearchRun.running && !MorningReadRun.running &&
                !PinReadinessProbe.running &&
                !ProductReadRequest.active(SystemClock.elapsedRealtime())) {
                "Neue Goldliste nur in der ursprünglich entsperrten DEGIRO-Lesesitzung"
            }
            GoldSearchRun.start()
            startBoundedGoldOrProductRead()
        }
        StopLossPrefillSession.onReport={PhoneDiagnostics.recordFormTest(this,it)}
        StopLossPrefillSession.onArmed={handler.post { queueStopLossPrefill(550) }}
        DegiroReadOnlySession.onStart={handler.post {queueDegiroReadOnly(450)}}
        PhoneRemote.onStop={ code ->
            clearLocalResearchWait()
            localResearchHandoffAt=0L
            localResearchHandoffTicket=""
            // User STOP, screen-lock abort and session expiry must never leave
            // an old login handoff armed. Verified-login callbacks carry a
            // generation ticket, so clearing here also invalidates late posts.
            if(code in setOf("USER_STOP","SCREEN_LOCKED","SESSION_EXPIRED",
                    "SERVICE_INTERRUPTED","SERVICE_STOPPED","START_FAILED","REMOTE_STOP")) {
                LoginToReadHandoff.clear()
            }
            if(PinReadinessProbe.running) PinReadinessProbe.stop("PIN-Test gestoppt.")
            MorningListDelivery.cancel()
            remoteSearchProgress.clear(); remoteGestureBudget.clear(); automaticSearchProgress.clear(); clearWrittenSearch()
            GoldSearchRun.stop(code,Instant.now().toString())
            MorningReadRun.stop(this,code)
            ProductReadRequest.cancel()
        }
        ProductReadDiagnostics.connected = true
        ProductReadDiagnostics.canRead = (serviceInfo.capabilities and AccessibilityServiceInfo.CAPABILITY_CAN_RETRIEVE_WINDOW_CONTENT) != 0
        ProductReadDiagnostics.windowAccess = (serviceInfo.flags and AccessibilityServiceInfo.FLAG_RETRIEVE_INTERACTIVE_WINDOWS) != 0
        accessibilityButtonController.registerAccessibilityButtonCallback(callback)
        if (!screenReceiverRegistered) {
            val filter = IntentFilter(Intent.ACTION_SCREEN_OFF).apply {
                addAction(Intent.ACTION_SCREEN_ON)
                addAction(Intent.ACTION_USER_PRESENT)
            }
            if (android.os.Build.VERSION.SDK_INT >= 33) registerReceiver(screenOff, filter, Context.RECEIVER_NOT_EXPORTED)
            else registerReceiver(screenOff, filter)
            screenReceiverRegistered = true
        }
        MorningReadRun.onStopped = {
            handler.post {
                if(!MorningReadRun.running) {
                    ProductReadRequest.cancel()
                    runCatching { MorningReadTransfer.automaticResults(this) }
                }
            }
        }
        ProductReadRequest.onCancelled = {
            DegiroRamTelemetry.finish(this, ProductReadRequest.endReason.name)
            resetListCapture()
            val outcome = when (ProductReadRequest.endReason) {
                ProductReadRequest.End.TIMEOUT -> ProductReadDiagnostics.Outcome.REQUEST_EXPIRED
                ProductReadRequest.End.ATTEMPT_LIMIT -> ProductReadDiagnostics.Outcome.REQUEST_ATTEMPT_LIMIT
                ProductReadRequest.End.CLOCK_CHANGED -> ProductReadDiagnostics.Outcome.REQUEST_CLOCK_CHANGED
                else -> null
            }
            if (outcome != null) {
                ProductReadDiagnostics.record(outcome)
                ProductReadSession.put(ProductScreenEvidence.Result(message = "Leseprüfung am Zeit- oder Versuchslimit beendet. Kein fertig geprüfter Entwurf; bitte Diagnose prüfen."), SystemClock.elapsedRealtime())
            }
            if(GoldSearchRun.running) {
                val missing = if (outcome != null && GoldSearchRun.searchOnlyQuery == null) goldWindow.failure else ""
                GoldSearchRun.stop(missing.ifEmpty { lastNavigationIssue.ifEmpty { if(outcome!=null) "READ_TIMEOUT" else "STOPPED" } },Instant.now().toString())
                ProductReadSession.put(ProductScreenEvidence.Result(message=GoldSearchRun.query+"-Suche beendet: "+MorningReadUiPolicy.reason(GoldSearchRun.lastCode.orEmpty())),SystemClock.elapsedRealtime())
                PhoneDiagnostics.queue(this)
            }
            goldWindow.reset()
            pageReader.reset()
            releaseScreen()
            handler.removeCallbacks(pendingRead)
            readQueued = false
            if (MorningReadRun.running && !batchTransition) {
                if (outcome != null && !MorningReadRun.expired()) {
                    val code=lastNavigationIssue.ifEmpty { "READ_TIMEOUT" }
                    handler.post { finishBatchProduct(code) }
                }
                else MorningReadRun.stop(this, lastNavigationIssue.ifEmpty { "STOPPED" })
            }
            PhoneDiagnostics.queue(this)
        }
        ProductReadRequest.onStarted = {
            goldWindow.reset()
            navigationStability.clear()
            DegiroRamTelemetry.start(this)
            batchReadWindow = null
            batchResultOpened = false
            if(PinReadinessProbe.running) PinReadinessProbe.stop("Produktprüfung gestartet. PIN-Test beendet.")
            resetListCapture()
            clearWrittenSearch()
            searchTapAttempted = false
            inputTapAttempted = false
            inputClickAttempted = false
            inputFocusAttempted = false
            resultTapAttempted = false
            nativeBackSteps = 0
            categorySteps = 0
            searchCategoryTappedAt = 0L
            automaticSearchProgress.clear()
            lastNavigationIssue=""
            pageReader.reset()
            handler.removeCallbacks(pendingRead)
            readQueued = false
            keepScreenForRequest()
            if(GoldSearchRun.running && GoldSearchRun.searchOnlyQuery == null && MorningListDelivery.resume(this)) {
                // Resuming already uploaded evidence must be visible to the
                // user and in the redacted diagnostic. No fresh list has
                // been verified and no search may run before its receipt.
                ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.LIST_PENDING_UPLOAD_RESUMED)
                Toast.makeText(this,"Bob prüft die gespeicherte Goldliste. Nach bestätigtem Tageslisten-Abgleich werden die fehlenden Produktdetails gelesen.",Toast.LENGTH_LONG).show()
                GoldSearchRun.stop("LIST_IMAGES_DELIVERED",Instant.now().toString())
                ProductReadRequest.cancel()
            } else {
                queueRead(600)
            }
        }
        keepScreenForRequest()
        queueRead(600)
        PhoneDiagnostics.queue(this)
    }
    // Explicit, passive, foreground-only DEGIRO form detection.
    // No action calls or text input. The regular product reader stays intact.
    private var degiroReadOnlyQueued=false
    private val degiroReadOnlyTick=object:Runnable {
        override fun run() {
            degiroReadOnlyQueued=false
            val now=SystemClock.elapsedRealtime()
            if(!DegiroReadOnlySession.active(now))return
            val power=getSystemService(POWER_SERVICE) as PowerManager
            val keyguard=getSystemService(KEYGUARD_SERVICE) as KeyguardManager
            if(!power.isInteractive || keyguard.isKeyguardLocked || keyguard.isDeviceLocked) {
                DegiroReadOnlySession.finish("BILDSCHIRM_GESPERRT");return
            }
            if(PhoneRemote.active() || PinReadinessProbe.running ||
                MorningReadRun.running || GoldSearchRun.running ||
                ProductReadRequest.active(now) || BobTradeDimMode.running) {
                DegiroReadOnlySession.finish("PARALLELER_AUFTRAG");return
            }
            val root=rootInActiveWindow ?: run {
                DegiroReadOnlySession.note(DegiroStopLossReadOnly.Result(
                    DegiroStopLossReadOnly.Code.NOT_DEGIRO));return
            }
            try {
                if(root.packageName?.toString()!=ProductScreenEvidence.PACKAGE) {
                    DegiroReadOnlySession.note(DegiroStopLossReadOnly.Result(
                        DegiroStopLossReadOnly.Code.NOT_DEGIRO))
                    return
                }
                val tree=WorkflowTree.read(root,{it.childCount},{node,index->node.getChild(index)})
                if(!tree.complete) {
                    DegiroReadOnlySession.note(DegiroStopLossReadOnly.Result(
                        DegiroStopLossReadOnly.Code.INCOMPLETE))
                    return
                }
                val nodes=tree.nodes.filter {
                    it.isVisibleToUser &&
                        it.packageName?.toString()==ProductScreenEvidence.PACKAGE
                }
                if(nodes.any {
                    it.isPassword ||
                    (android.os.Build.VERSION.SDK_INT>=34 && it.isAccessibilityDataSensitive)
                }) {
                    DegiroReadOnlySession.note(DegiroStopLossReadOnly.Result(
                        DegiroStopLossReadOnly.Code.PROTECTED))
                    return
                }
                // Never read text stored in editable fields, and never return
                // captured strings to the Activity or telemetry server.
                val snapshot=DegiroStopLossReadOnly.Frame(ProductScreenEvidence.PACKAGE,
                    nodes.map { node ->
                        val caption=if(node.isEditable) "" else
                            (node.text?.toString()?.takeIf{it.isNotBlank()}
                                ?:node.contentDescription?.toString().orEmpty()).take(160)
                        val selected=node.isSelected || node.isChecked ||
                            (node.parent?.let{it.isSelected || it.isChecked}==true)
                        DegiroStopLossReadOnly.Node(caption,selected,node.isPassword,node.isEditable)
                    })
                DegiroReadOnlySession.note(DegiroStopLossReadOnly.inspect(snapshot))
            } catch (_:Exception) {
                DegiroReadOnlySession.note(DegiroStopLossReadOnly.Result(
                    DegiroStopLossReadOnly.Code.INCOMPLETE))
            } finally {root.recycle()}
        }
    }
    private fun queueDegiroReadOnly(delay:Long) {
        if(!degiroReadOnlyQueued && DegiroReadOnlySession.active(SystemClock.elapsedRealtime())) {
            degiroReadOnlyQueued=true
            handler.postDelayed(degiroReadOnlyTick,delay)
        }
    }
    // Dedicated local-only Stop Loss form preparer and separate, owner-
    // approved, single-use order action. Ordinary product reader is read-only.
    private var stopLossPrefillQueued = false
    // After a single preview request observe the resulting screen without issuing any further action.
    private var previewAttempt: StopLossPrefillDraft? = null
    private var previewDeadline = 0L
    private var previewFocusChecked: StopLossPrefillDraft? = null
    private var prefillWindowDraft: StopLossPrefillDraft? = null
    private var prefillBrokerWindow = -1
    private var prefillKeyboardHideUntil = 0L

    // Samsung IME may own the active root. Only recover the same broker
    // window of this local draft, without traversing the keyboard itself.
    private fun prefillFormRoot(draft:StopLossPrefillDraft):AccessibilityNodeInfo? {
        val direct=rootInActiveWindow ?: return null
        if(direct.packageName?.toString()==ProductScreenEvidence.PACKAGE) return direct
        if(prefillWindowDraft!==draft || StopLossPrefillSession.stage!=StopLossPrefillPolicy.Stage.VERIFY_QUANTITY ||
            (!draft.preview && draft.budgetCents==null) || previewAttempt===draft) return direct
        val visible=windows
        try {
            val ime=visible.singleOrNull { it.id==direct.windowId && it.type==AccessibilityWindowInfo.TYPE_INPUT_METHOD }
            val app=visible.singleOrNull { it.id==prefillBrokerWindow && it.type==AccessibilityWindowInfo.TYPE_APPLICATION && (it.isActive || it.isFocused) }
            if(ime!=null && app!=null && ime.layer>app.layer &&
                visible.none { it.type==AccessibilityWindowInfo.TYPE_APPLICATION && it.layer>app.layer }) {
                val broker=app.root
                if(broker!=null && broker.packageName?.toString()==ProductScreenEvidence.PACKAGE) {
                    direct.recycle()
                    StopLossPrefillSession.checkpoint("KEYBOARD_BROKER_WINDOW_RECOVERED")
                    return broker
                }
                broker?.recycle()
            }
        } finally { visible.forEach { it.recycle() } }
        return direct
    }

    private fun verifiedPrefillKeyboard(windowId:Int):Boolean {
        val visible=windows
        try {
            val app=visible.singleOrNull { it.id==windowId && it.type==AccessibilityWindowInfo.TYPE_APPLICATION && (it.isActive || it.isFocused) } ?: return false
            val ime=visible.singleOrNull { it.type==AccessibilityWindowInfo.TYPE_INPUT_METHOD && it.layer>app.layer } ?: return false
            if(visible.any { it.type==AccessibilityWindowInfo.TYPE_APPLICATION && it.layer>app.layer }) return false
            val foreground=rootInActiveWindow ?: return false
            return try { (foreground.windowId==app.id && foreground.packageName?.toString()==ProductScreenEvidence.PACKAGE) || foreground.windowId==ime.id }
            finally { foreground.recycle() }
        } finally { visible.forEach { it.recycle() } }
    }
    private var summaryWindowId: Int? = null
    private var summaryScrolls = 0
    private val stopLossPrefillTick = object : Runnable {
        override fun run() {
            stopLossPrefillQueued=false
            val now=SystemClock.elapsedRealtime()
            val draft=StopLossPrefillSession.current(now) ?: return
            if(prefillWindowDraft!==draft) {
                prefillWindowDraft=draft; prefillBrokerWindow=-1; prefillKeyboardHideUntil=0L
            }
            // The owner needs to switch to Bob Handy and review the prepared
            // DEGIRO form. Never inspect or click while waiting for consent.
            if(StopLossPrefillSession.stage==StopLossPrefillPolicy.Stage.WAIT_OWNER) return
            if((getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked ||
                (getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isDeviceLocked ||
                !(getSystemService(POWER_SERVICE) as PowerManager).isInteractive) {
                StopLossPrefillSession.finish("SCREEN_LOCKED"); return
            }
            if(DegiroReadOnlySession.active(now) || BobTradeDimMode.running || PhoneRemote.active() || PinReadinessProbe.running || MorningReadRun.running ||
                GoldSearchRun.running || ProductReadRequest.active(now)) {
                StopLossPrefillSession.finish("PARALLELER_AUFTRAG"); return
            }
            val root=prefillFormRoot(draft) ?: run {
                if(now<prefillKeyboardHideUntil) queueStopLossPrefill(300)
                else if(StopLossPrefillSession.waitingForBrokerLaunch(now) || StopLossPrefillSession.waitingForForm(now)) queueStopLossPrefill(450)
                else StopLossPrefillSession.finish("FENSTER_FEHLT")
                return
            }
            try {
                if(root.packageName?.toString()!=ProductScreenEvidence.PACKAGE) {
                    if(StopLossPrefillSession.waitingForBrokerLaunch(now)) queueStopLossPrefill(450)
                    else StopLossPrefillSession.finish("APP_WECHSEL")
                    return
                }
                prefillBrokerWindow=root.windowId
                val tree=WorkflowTree.read(root,{ it.childCount },{ node,index -> node.getChild(index) })
                if(!tree.complete) {
                    StopLossPrefillSession.checkpoint("TREE_"+tree.error)
                    if(StopLossPrefillSession.waitingForForm(now)) queueStopLossPrefill(350)
                    else StopLossPrefillSession.finish("ANSICHT_UNVOLLSTAENDIG")
                    return
                }
                val refs=tree.nodes.filter {
                    it.isVisibleToUser && it.packageName?.toString()==ProductScreenEvidence.PACKAGE
                }
                if(refs.size<4 && StopLossPrefillSession.waitingForForm(now)) {
                    StopLossPrefillSession.checkpoint("TREE_LOADING")
                    queueStopLossPrefill(350)
                    return
                }
                if(refs.size !in 4..1200 || refs.any {
                    it.isPassword || (android.os.Build.VERSION.SDK_INT>=34 && it.isAccessibilityDataSensitive)
                }) { StopLossPrefillSession.finish("ANSICHT_GESCHUETZT"); return }
                if(previewAttempt===draft) {
                    val captions=refs.flatMap { listOf(it.text,it.contentDescription) }
                    val confirmation=refs.none { it.isEditable } && OrderSummaryEvidence.visible(captions)
                    if(draft.budgetCents!=null && confirmation && OrderSummaryEvidence.budgetSummary(captions) && summaryWindowId==null) {
                        summaryWindowId=root.windowId
                        StopLossPrefillSession.checkpoint("SUMMARY_RECOGNIZED")
                    }
                    val sameSummary=draft.budgetCents!=null && summaryWindowId==root.windowId &&
                        refs.none { it.isEditable } && OrderSummaryEvidence.safeSummaryViewport(captions)
                    val footer=sameSummary && OrderSummaryEvidence.footerVisible(captions)
                    val complete=if(draft.budgetCents!=null) footer else confirmation
                    if(sameSummary && !footer && now<previewDeadline && summaryScrolls<4) {
                        // Scroll only a uniquely identified scroll container on the known read-only summary.
                        // Never dispatch a gesture or invoke CLICK here, including on Bestätigen.
                        val scroller=refs.filter { node -> node.isScrollable && node.isEnabled &&
                            !node.isEditable && node.actionList.any { it.id==AccessibilityNodeInfo.ACTION_SCROLL_FORWARD } }.singleOrNull()
                        if(scroller!=null && scroller.refresh() && scroller.isVisibleToUser && scroller.windowId==root.windowId &&
                            scroller.packageName?.toString()==ProductScreenEvidence.PACKAGE) {
                            summaryScrolls++
                            val accepted=scroller.performAction(AccessibilityNodeInfo.ACTION_SCROLL_FORWARD)
                            StopLossPrefillSession.checkpoint(if(accepted) "SUMMARY_SCROLL_"+summaryScrolls else "SUMMARY_SCROLL_REJECTED")
                            queueStopLossPrefill(550)
                            return
                        }
                    }
                    if(complete || now>=previewDeadline) {
                        if(!complete) {
                            if(summaryWindowId!=null) StopLossPrefillSession.checkpoint("SUMMARY_FOOTER_NOT_VISIBLE")
                            val originalButton=refs.any { node ->
                                !node.isEditable && listOf(node.text,node.contentDescription).any {
                                    it?.toString()?.trim()?.equals("Order platzieren",ignoreCase=true)==true
                                }
                            }
                            StopLossPrefillSession.checkpoint(when {
                                originalButton && refs.any { it.isEditable && it.isFocused } ->
                                    "PREVIEW_FORM_STILL_FOCUSED"
                                originalButton -> "PREVIEW_BUTTON_STILL_VISIBLE"
                                else -> "PREVIEW_SCREEN_UNCLASSIFIED"
                            })
                        }
                        if(footer) StopLossPrefillSession.checkpoint("SUMMARY_CONFIRM_BUTTON_VISIBLE")
                        StopLossPrefillSession.finish(if(complete) "VORSCHAU_SICHTBAR" else "VORSCHAU_NICHT_ERREICHT")
                        previewAttempt=null
                        Toast.makeText(this@ProductReadService,StopLossPrefillSession.status,Toast.LENGTH_LONG).show()
                    } else queueStopLossPrefill(300)
                    return
                }
                val frame=StopLossPrefillPolicy.Frame(ProductScreenEvidence.PACKAGE,refs.map { node ->
                    val rect=android.graphics.Rect();node.getBoundsInScreen(rect)
                    val label=node.text?.toString()?.takeIf { it.isNotBlank() }
                        ?:node.contentDescription?.toString()?.takeIf { it.isNotBlank() }
                        ?:node.hintText?.toString().orEmpty()
                    // Broker tabs sometimes mark their clickable parent selected.
                    val selected=node.isSelected || node.isChecked ||
                        (node.parent?.let { it.isSelected || it.isChecked } == true)
                    StopLossPrefillPolicy.Node(
                        label=label.take(200),clickable=node.isEnabled && (node.isClickable ||
                            (StopLossPrefillSession.stage==StopLossPrefillPolicy.Stage.OPEN_FORM &&
                                (label.equals("KAUF",true) || label.equals("VERKAUF",true)) &&
                                StopLossPrefillExecutor.hasSideParent(node))),
                        editable=node.isEditable && node.isEnabled,selected=selected,
                        password=node.isPassword,input=if(node.isEditable && !node.isShowingHintText)
                            node.text?.toString().orEmpty() else "",
                        left=rect.left,top=rect.top,right=rect.right,bottom=rect.bottom
                    )
                })
                val stage=StopLossPrefillSession.stage
                val submitting=stage==StopLossPrefillPolicy.Stage.SUBMIT_ORDER
                val preliminary=if(submitting) StopLossOrderSubmitPolicy.decide(frame,draft)
                    else StopLossPrefillPolicy.decide(stage,frame,draft)
                val proof=buyColourProof
                buyColourProof=null
                val checkingBuyForm=draft.buyLimit && (stage==StopLossPrefillPolicy.Stage.VERIFY_FORM ||
                    preliminary.code=="KAUF_NICHT_BESTAETIGT")
                val tabs=if(checkingBuyForm) buyFormTabs(frame) else null
                val proven=proof!=null && proof.draft===draft && proof.stage==stage &&
                    proof.window==root.windowId && proof.tabs==tabs && now-proof.at in 0..750
                if(proof!=null && !proven) StopLossPrefillSession.checkpoint("PROOF_STALE_OR_CHANGED")
                if(tabs!=null && android.os.Build.VERSION.SDK_INT<34) StopLossPrefillSession.checkpoint("IMAGE_API_UNAVAILABLE")
                val decision=if(proven) StopLossPrefillPolicy.decide(stage,frame.copy(visualBuy=true),draft)
                    else preliminary
                if(decision.code=="KAUF_NICHT_BESTAETIGT" && tabs!=null &&
                    android.os.Build.VERSION.SDK_INT>=34 && !proven) {
                    if(!buyColourPending) readBuyFormColour(root,tabs,draft,stage)
                    return
                }
                when(decision.kind) {
                    StopLossPrefillPolicy.Kind.BLOCK -> {
                        if(StopLossPrefillSession.waitingForForm(now) &&
                            decision.code in setOf("KAUF_NICHT_BESTAETIGT","VERKAUF_NICHT_BESTAETIGT",
                                "ORDERMASKE_NICHT_ERKANNT","VERKAUFSFORM_NICHT_ERKANNT"))
                            queueStopLossPrefill(350)
                        else StopLossPrefillSession.finish(decision.code)
                    }
                    StopLossPrefillPolicy.Kind.DONE -> {
                        // Close the numeric keyboard also in the old budget form-only
                        // mode. It does not grant any additional form or order action.
                        if(stage==StopLossPrefillPolicy.Stage.VERIFY_QUANTITY &&
                            (draft.preview || draft.budgetCents!=null)) {
                            if(keyboardVisible()) {
                                if(StopLossPrefillSession.previewKeyboardDismissed) {
                                    if(now<prefillKeyboardHideUntil) queueStopLossPrefill(300)
                                    else StopLossPrefillSession.finish("KEYBOARD_STILL_VISIBLE")
                                    return
                                }
                                if(!verifiedPrefillKeyboard(root.windowId)) {
                                    StopLossPrefillSession.finish("KEYBOARD_CONTEXT_UNVERIFIED")
                                    return
                                }
                                StopLossPrefillSession.markPreviewKeyboardDismissed()
                                prefillKeyboardHideUntil=now+3500L
                                StopLossPrefillSession.checkpoint("KEYBOARD_HIDE_REQUESTED")
                                if(performGlobalAction(GLOBAL_ACTION_BACK)) queueStopLossPrefill(450)
                                else StopLossPrefillSession.finish("KEYBOARD_HIDE_REJECTED")
                                return
                            }
                            if(StopLossPrefillSession.previewKeyboardDismissed)
                                StopLossPrefillSession.checkpoint("KEYBOARD_HIDDEN")
                            else StopLossPrefillSession.checkpoint("KEYBOARD_ALREADY_HIDDEN")
                        }
                        if(draft.preview && stage==StopLossPrefillPolicy.Stage.VERIFY_QUANTITY) {
                            // Leave the verified numeric editor before activating the WebView button.
                            // Re-read price, side and quantity on the next tick after the blur event.
                            if(previewFocusChecked!==draft) {
                                previewFocusChecked=draft
                                val editor=refs.singleOrNull { it.isEditable && it.isFocused && it.isEnabled }
                                if(editor!=null && editor.performAction(AccessibilityNodeInfo.ACTION_CLEAR_FOCUS)) {
                                    queueStopLossPrefill(400)
                                    return
                                }
                            }
                            val button=refs.singleOrNull { node ->
                                node.isVisibleToUser && node.isEnabled && node.isClickable &&
                                    node.text?.toString()?.trim()=="Order platzieren"
                            }
                            val foreground=rootInActiveWindow
                            val same=foreground?.packageName?.toString()==ProductScreenEvidence.PACKAGE &&
                                foreground.windowId==root.windowId
                            foreground?.recycle()
                            previewAttempt=draft
                            summaryWindowId=null
                            summaryScrolls=0
                            previewDeadline=now+if(draft.budgetCents!=null) 12000L else 6000L
                            if(same && button!=null && tapVerifiedFormControl(root,button,frame,draft,preview=true)) {
                                StopLossPrefillSession.checkpoint("VORSCHAU_KLICK")
                                queueStopLossPrefill(300)
                                return
                            }
                            previewAttempt=null
                            StopLossPrefillSession.finish("VORSCHAU_NICHT_ERREICHT")
                        } else if(!StopLossPrefillSession.readyForOwner(now)) StopLossPrefillSession.finish("VORBEREITET")
                        Toast.makeText(this@ProductReadService,StopLossPrefillSession.status,Toast.LENGTH_LONG).show()
                    }
                    StopLossPrefillPolicy.Kind.ADVANCE -> {
                        StopLossPrefillSession.move(decision.next);queueStopLossPrefill(450)
                    }
                    StopLossPrefillPolicy.Kind.CLICK,StopLossPrefillPolicy.Kind.WRITE -> {
                        val target=refs.getOrNull(decision.index)
                        val currentRoot=rootInActiveWindow
                        val sameWindow=currentRoot?.packageName?.toString()==ProductScreenEvidence.PACKAGE &&
                            currentRoot.windowId==root.windowId
                        currentRoot?.recycle()
                        if(target==null || !sameWindow) {
                            StopLossPrefillSession.finish("ANSICHT_GEWECHSELT");return
                        }
                        // All UI actions are audited in a separate, exact allowlist.
                        // This reader retains its original, read-only action budget.
                        if(submitting) {
                            // Permission is consumed before the first click, even
                            // if Android reports failure. Never click a second time.
                            if(decision.kind!=StopLossPrefillPolicy.Kind.CLICK ||
                                !StopLossPrefillSession.takeSubmissionAttempt(now)) {
                                StopLossPrefillSession.finish("ORDER_FREIGABE_UNGUELTIG")
                            } else {
                                if(BuildConfig.DEBUG) {
                                    // Disposable lab: verify exact real broker
                                    // button detection but NEVER click it.
                                    StopLossPrefillSession.finish("LAB_ORDER_READY_NOT_SENT")
                                } else {
                                    val clicked=StopLossOrderSubmitExecutor.executeOnce(
                                        target,frame.nodes[decision.index].label)
                                    StopLossPrefillSession.finish(if(clicked)
                                        "ORDER_SENDUNG_UNBESTAETIGT" else "ORDER_BUTTON_ABGELEHNT")
                                }
                            }
                            return
                        }
                        val sideClick=StopLossPrefillSession.stage==StopLossPrefillPolicy.Stage.OPEN_FORM
                        if(sideClick) StopLossPrefillSession.sideClick("ATTEMPTED")
                        val buyDetail=sideClick && draft.buyLimit && frame.nodes.any { it.label.trim()=="Übersicht" } &&
                            frame.nodes.none { it.editable || it.label.trim().equals("Ordertyp",true) }
                        val success=if(buyDetail) tapVerifiedFormControl(root,target,frame,draft,preview=false)
                        else StopLossPrefillExecutor.execute(
                            target,frame.nodes[decision.index].label,decision,
                            StopLossPrefillSession.stage
                        )
                        if(sideClick) StopLossPrefillSession.sideClick(if(success) "ACCEPTED" else "REJECTED")
                        if(!success) StopLossPrefillSession.finish("FELDAKTION_ABGELEHNT")
                        else { StopLossPrefillSession.move(decision.next);queueStopLossPrefill(600) }
                    }
                }
            } catch (_: Exception) {
                StopLossPrefillSession.finish("ANSICHT_NICHT_LESBAR")
            } finally { root.recycle() }
        }
    }
    private data class BuyColourProof(val draft:StopLossPrefillDraft,val stage:StopLossPrefillPolicy.Stage,
        val window:Int,val tabs:Pair<Rect,Rect>,val at:Long)
    private var buyColourProof:BuyColourProof?=null
    private var buyColourPending=false
    private fun buyFormTabs(frame:StopLossPrefillPolicy.Frame):Pair<Rect,Rect>? {
        val nodes=frame.nodes
        fun stop(code:String):Pair<Rect,Rect>? {
            StopLossPrefillSession.checkpoint(code)
            return null
        }
        val missing=listOf("Ordertyp" to "TYPE_LABEL_MISSING","Order platzieren" to "PLACE_LABEL_MISSING",
            "Anzahl" to "QUANTITY_LABEL_MISSING").filter { (label,_)->nodes.none { it.label.trim().equals(label,true) } }
        if(missing.isNotEmpty()) {
            missing.forEach { StopLossPrefillSession.checkpoint(it.second) }
            return stop("FORM_LABELS_MISSING")
        }
        fun boxes(label:String)=nodes.filter { it.label.trim().equals(label,true) }
            .map { Rect(it.left,it.top,it.right,it.bottom) }.distinct()
        // Restrict both tab labels to the same row ABOVE the order type.
        // A second purchase launcher below the form cannot identify its side.
        val captionTop=boxes("Ordertyp").filterNot { it.isEmpty }.minOfOrNull { it.top }
            ?: return stop("TYPE_LABEL_MISSING")
        fun candidates(label:String)=boxes(label).filter { !it.isEmpty && it.bottom<=captionTop }
        fun paired(buy:Rect,sell:Rect)=buy.right<=sell.left &&
            buy.centerY() in sell.top until sell.bottom && sell.centerY() in buy.top until buy.bottom
        val buys=candidates("Kauf")
        val sells=candidates("Verkauf")
        if(buys.isEmpty())return stop("BUY_TAB_MISSING")
        if(sells.isEmpty())return stop("SELL_TAB_MISSING")
        val pairedBuys=buys.filter { buy->sells.any { paired(buy,it) } }
        val pairedSells=sells.filter { sell->buys.any { paired(it,sell) } }
        if(pairedBuys.isEmpty())return stop("TAB_GEOMETRY_INVALID")
        // Parent, caption and slightly offset accessibility boxes must share
        // one visible region. Separate competing tabs remain ambiguous.
        fun shared(boxes:List<Rect>):Rect? {
            val common=Rect(boxes.first())
            for(box in boxes.drop(1)) if(!common.intersect(box)) return null
            val smallest=boxes.minOf { it.width().toLong()*it.height() }
            return common.takeIf { it.width().toLong()*it.height()*2>=smallest }
        }
        val buy=shared(pairedBuys) ?: return stop("BUY_TAB_AMBIGUOUS")
        val sell=shared(pairedSells) ?: return stop("SELL_TAB_AMBIGUOUS")
        if(!paired(buy,sell))return stop("TAB_GEOMETRY_INVALID")
        if(nodes.any { it.selected && it.label.trim().equals("Verkauf",true) })return stop("SELL_SELECTED")
        StopLossPrefillSession.checkpoint("TABS_FOUND")
        return buy to sell
    }

    @android.annotation.TargetApi(34)
    private fun readBuyFormColour(root:AccessibilityNodeInfo,tabs:Pair<Rect,Rect>,draft:StopLossPrefillDraft,
                                  stage:StopLossPrefillPolicy.Stage) {
        val window=root.windowId
        val bounds=Rect().also { root.getBoundsInScreen(it) }
        buyColourPending=true
        fun finish(reason:String) {
            buyColourPending=false
            val now=SystemClock.elapsedRealtime()
            if(StopLossPrefillSession.current(now)!==draft || StopLossPrefillSession.stage!=stage)return
            StopLossPrefillSession.checkpoint(reason)
            if(reason=="BUY_GREEN_CONFIRMED") {
                buyColourProof=BuyColourProof(draft,stage,window,tabs,now)
                queueStopLossPrefill(20)
            } else if(StopLossPrefillSession.waitingForForm(now)) queueStopLossPrefill(550)
            else StopLossPrefillSession.finish("KAUF_NICHT_BESTAETIGT")
        }
        try { takeScreenshotOfWindow(window,mainExecutor,object:TakeScreenshotCallback {
            override fun onFailure(errorCode:Int) {
                if(errorCode==ERROR_TAKE_SCREENSHOT_INTERVAL_TIME_SHORT) {
                    buyColourPending=false
                    if(StopLossPrefillSession.current(SystemClock.elapsedRealtime())===draft) {
                        StopLossPrefillSession.checkpoint("IMAGE_RATE_LIMIT")
                        queueStopLossPrefill(650)
                    }
                } else finish(when(errorCode) {
                    ERROR_TAKE_SCREENSHOT_SECURE_WINDOW -> "IMAGE_SECURE_WINDOW"
                    ERROR_TAKE_SCREENSHOT_INVALID_WINDOW -> "IMAGE_INVALID_WINDOW"
                    else -> "IMAGE_REQUEST_FAILED"
                })
            }
            override fun onSuccess(result:ScreenshotResult) {
                val buffer=result.hardwareBuffer
                val matched=try {
                    val hardware=android.graphics.Bitmap.wrapHardwareBuffer(buffer,result.colorSpace)
                    if(hardware==null) "IMAGE_BUFFER_FAILED" else {
                        val bitmap=try { hardware.copy(android.graphics.Bitmap.Config.ARGB_8888,false) }
                            finally { hardware.recycle() }
                        try {
                            fun pixels(rect:Rect,green:Boolean):Int {
                                var count=0
                                for(y in rect.top until rect.bottom step 2) for(x in rect.left until rect.right step 2) {
                                    val pixel=bitmap.getPixel(x-bounds.left,y-bounds.top)
                                    val r=android.graphics.Color.red(pixel)
                                    val g=android.graphics.Color.green(pixel)
                                    val b=android.graphics.Color.blue(pixel)
                                    if(if(green) g>r+35 && g>b+35 && r<150 else r>g+45 && r>b+45)count++
                                }
                                return count
                            }
                            when {
                                bitmap.width!=bounds.width() || bitmap.height!=bounds.height() -> "IMAGE_SIZE_MISMATCH"
                                !bounds.contains(tabs.first) || !bounds.contains(tabs.second) -> "TABS_OUTSIDE_IMAGE"
                                pixels(tabs.second,false)>=3 -> "SELL_RED_VISIBLE"
                                pixels(tabs.first,true)<8 -> "BUY_GREEN_MISSING"
                                else -> "BUY_GREEN_CONFIRMED"
                            }
                        } finally { bitmap.recycle() }
                    }
                } catch(_:Exception) { "IMAGE_READ_FAILED" } finally { buffer.close() }
                finish(matched)
            }
        }) } catch(_:Exception) { finish("IMAGE_REQUEST_FAILED") }
    }

    private fun tapVerifiedFormControl(root:AccessibilityNodeInfo,target:AccessibilityNodeInfo,
                                     frame:StopLossPrefillPolicy.Frame,draft:StopLossPrefillDraft,preview:Boolean):Boolean {
        val rect=Rect()
        val screen=Rect()
        root.getBoundsInScreen(screen)
        target.getBoundsInScreen(rect)
        val x=rect.centerX()
        val y=rect.centerY()
        if(rect.isEmpty || !screen.contains(rect) || magnificationController.scale!=1f) return false
        if(preview) {
            if(frame.nodes.any { it.label.trim().equals("Order bestätigen",true) || it.label.trim().equals("Bestätigen",true) } ||
                !StopLossPrefillExecutor.validPreviewButton(target,draft,StopLossPrefillSession.stage)) return false
        } else if(x>=screen.centerX() || y<screen.top+screen.height()*2/3) return false
        val manager=getSystemService(ACCESSIBILITY_SERVICE) as android.view.accessibility.AccessibilityManager
        if(manager.isTouchExplorationEnabled || frame.nodes.any {
            (it.label.trim().lowercase() in setOf("verkauf","order bestätigen") ||
                (!preview && it.label.trim().equals("Order platzieren",true)) || (preview && it.editable)) &&
                Rect(it.left,it.top,it.right,it.bottom).contains(x,y)
        }) return false
        val layers=windows
        try {
            val app=layers.singleOrNull { it.id==root.windowId && it.isActive && it.isFocused &&
                it.type==AccessibilityWindowInfo.TYPE_APPLICATION } ?: return false
            if(android.os.Build.VERSION.SDK_INT>=30 && app.displayId!=android.view.Display.DEFAULT_DISPLAY) return false
            if(layers.any { it.id!=app.id && it.layer>=app.layer &&
                    Rect().also { box->it.getBoundsInScreen(box) }.contains(x,y) }) return false
        } finally { layers.forEach { it.recycle() } }
        if(!target.refresh() || !target.isEnabled || !target.isVisibleToUser || target.isPassword ||
            target.packageName?.toString()!=ProductScreenEvidence.PACKAGE ||
            (if(preview) !StopLossPrefillExecutor.validPreviewButton(target,draft,StopLossPrefillSession.stage)
             else !(target.text ?: target.contentDescription).toString().trim().equals("KAUF",true)) ||
            Rect().also { target.getBoundsInScreen(it) }!=rect ||
            StopLossPrefillSession.current(SystemClock.elapsedRealtime())!==draft) return false
        val foreground=rootInActiveWindow ?: return false
        try { if(foreground.windowId!=root.windowId || foreground.packageName!=root.packageName) return false }
        finally { foreground.recycle() }
        val path=android.graphics.Path().apply { moveTo(x.toFloat(),y.toFloat()) }
        val gesture=android.accessibilityservice.GestureDescription.Builder().addStroke(
            android.accessibilityservice.GestureDescription.StrokeDescription(path,0,60)).build()
        return sendVerifiedTap(gesture,object:GestureResultCallback() {
            override fun onCompleted(gestureDescription:android.accessibilityservice.GestureDescription?) {
                if(StopLossPrefillSession.current(SystemClock.elapsedRealtime())===draft)
                    StopLossPrefillSession.checkpoint(if(preview) "PREVIEW_TOUCH_COMPLETED" else "BUY_TOUCH_COMPLETED")
            }
            override fun onCancelled(gestureDescription:android.accessibilityservice.GestureDescription?) {
                if(StopLossPrefillSession.current(SystemClock.elapsedRealtime())===draft)
                    StopLossPrefillSession.checkpoint(if(preview) "PREVIEW_TOUCH_CANCELLED" else "BUY_TOUCH_CANCELLED")
            }
        })
    }

    private fun sendVerifiedTap(gesture:android.accessibilityservice.GestureDescription,callback:GestureResultCallback?):Boolean =
        dispatchGesture(gesture,callback,handler)

    private fun queueStopLossPrefill(delay: Long) {
        if(!stopLossPrefillQueued && StopLossPrefillSession.active(SystemClock.elapsedRealtime())) {
            stopLossPrefillQueued=true
            handler.postDelayed(stopLossPrefillTick,delay)
        }
    }
    // Only package/type metadata is used. Never read or retain event text.
    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        if(StopLossPrefillSession.active(SystemClock.elapsedRealtime())) {
            if(StopLossPrefillSession.stage==StopLossPrefillPolicy.Stage.WAIT_OWNER)
                return // Only local Bob Activity can approve the exact order.
            if(event?.eventType==AccessibilityEvent.TYPE_TOUCH_INTERACTION_START) {
                // Explicit approval is entered in our own non-exported Activity.
                // That touch must NOT cancel the prepared broker session.
                // A touch in DEGIRO (or any other app) still aborts an active
                // automation; WAIT_OWNER was returned above for manual review.
                if(StopLossOwnerTouchPolicy.mustAbort(
                        StopLossPrefillSession.stage,
                        event.packageName?.toString(),applicationContext.packageName))
                    StopLossPrefillSession.finish("USER_STOP")
                return
            }
            if(event?.eventType==AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED ||
                event?.eventType==AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED)
                queueStopLossPrefill(300)
            return
        }

        if(DegiroReadOnlySession.active(SystemClock.elapsedRealtime())) {
            if(event?.eventType==AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED ||
                event?.eventType==AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED)
                queueDegiroReadOnly(280)
            return // No other automated workflow runs during this read-only lease.
        }
        if (PinReadinessProbe.running) {
            if (PinReadinessProbe.loginArmed && event?.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) {
                PinReadinessProbe.loginWindowChanged(); return
            }
            if (PinReadinessProbe.exerciseArmed && event?.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) {
                PinReadinessProbe.stop("Fensterwechsel erkannt. Bedienungstest beendet; Eingabe selbst prüfen.", PinKeypadExerciseTrace.Reason.WINDOW_EVENT)
                return
            }
            if ((PinReadinessProbe.exerciseArmed || PinReadinessProbe.localLoginActive) && event?.eventType == AccessibilityEvent.TYPE_TOUCH_INTERACTION_START) {
                PinReadinessProbe.stop("Berührung erkannt. Bedienungstest beendet; eventuell verbliebene Testziffer selbst löschen.", PinKeypadExerciseTrace.Reason.USER_TOUCH)
                return
            }
            if (event?.eventType == AccessibilityEvent.TYPE_VIEW_TEXT_CHANGED &&
                event.packageName?.toString() == ProductScreenEvidence.PACKAGE) {
                if (!PinReadinessProbe.exerciseArmed && !PinReadinessProbe.loginArmed)
                    PinReadinessProbe.stop("Eingabeänderung erkannt. PIN-Test beendet; kein Eingabetext gelesen.")
            }
            return
        }
        if(PhoneRemote.active() && event?.eventType==AccessibilityEvent.TYPE_TOUCH_INTERACTION_START) {
            val foreground=productRoot(false)
            val touchesProduct=foreground?.packageName?.toString()==ProductScreenEvidence.PACKAGE
            // During a verified owner-visible DEGIRO login prompt, do not
            // cancel the READ-ONLY return on the owner's legitimate login tap.
            // Never intercept, enter, replay or store a credential.
            val ownerSigningIn=touchesProduct && foreground!=null &&
                ownerLoginTouchAllowed(foreground)
            if(touchesProduct && !ownerSigningIn)
                PhoneRemote.stop(this,"USER_INTERRUPTED")
            foreground?.recycle()
        }
        if (!ProductReadRequest.active(SystemClock.elapsedRealtime())) return
        if((MorningReadRun.running || GoldSearchRun.running) && event?.eventType==AccessibilityEvent.TYPE_TOUCH_INTERACTION_START) {
            GoldSearchRun.stop("USER_INTERRUPTED",Instant.now().toString())
            MorningReadRun.stop(this,"USER_INTERRUPTED");ProductReadRequest.cancel();return
        }
        if (event?.packageName?.toString() != ProductScreenEvidence.PACKAGE) return
        val userAction = !(MorningReadRun.running && SystemClock.elapsedRealtime()-lastNavigation in 0..1200) && event.eventType in setOf(AccessibilityEvent.TYPE_VIEW_CLICKED, AccessibilityEvent.TYPE_VIEW_LONG_CLICKED)
        val windowEvent = event.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED
        if (pageReader.anchored && (userAction || (windowEvent && !pageReader.sameWindow(event.windowId)))) {
            ProductReadDiagnostics.record(if (userAction) ProductReadDiagnostics.Outcome.USER_INTERRUPTED else ProductReadDiagnostics.Outcome.WINDOW_INTERRUPTED)
            ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.PAGE_ABORT)
            ProductReadSession.put(ProductScreenEvidence.Result(message = "Bedienung oder Ansichtswechsel erkannt. Seitenprüfung abgebrochen."), SystemClock.elapsedRealtime())
            ProductReadRequest.cancel()
            return
        }
        // A state event can describe a rebuilt subtree inside the same window.
        // Re-traverse it: inspect() still rejects changed ISINs and protected views.
        if (pageReader.anchored && windowEvent) ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.WINDOW_RECHECK)
        if (event.eventType != AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED &&
            event.eventType != AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED) return
        queueRead(400)
    }
    override fun onInterrupt() {
        StopLossPrefillSession.onArmed=null; StopLossPrefillSession.finish("DIENST_GESTOPPT"); StopLossPrefillSession.onReport=null; handler.removeCallbacks(stopLossPrefillTick); stopLossPrefillQueued=false
        DegiroReadOnlySession.finish("DIENST_GESTOPPT");DegiroReadOnlySession.onStart=null;handler.removeCallbacks(degiroReadOnlyTick)
        BobTradeDimMode.stop("Android-Lesedienst unterbrochen."); LoginToReadHandoff.clear(); if(PinReadinessProbe.running) PinReadinessProbe.stop("Lesedienst unterbrochen. PIN-Test beendet.", PinKeypadExerciseTrace.Reason.SERVICE_STOPPED); PhoneRemote.stop(this,"SERVICE_INTERRUPTED"); GoldSearchRun.stop("SERVICE_INTERRUPTED",Instant.now().toString()); MorningReadRun.stop(this,"SERVICE_INTERRUPTED"); ProductReadRequest.cancel(); handler.removeCallbacks(pendingRead); readQueued = false; ProductReadSession.clear() }
    override fun onDestroy() {
        LoginToReadHandoff.observeOwnerLogin=null
        StopLossPrefillSession.onArmed=null; StopLossPrefillSession.finish("DIENST_GESTOPPT"); StopLossPrefillSession.onReport=null; handler.removeCallbacks(stopLossPrefillTick); stopLossPrefillQueued=false
        DegiroReadOnlySession.finish("DIENST_GESTOPPT");DegiroReadOnlySession.onStart=null;handler.removeCallbacks(degiroReadOnlyTick)
        BobTradeDimMode.stop("Android-Lesedienst beendet."); LoginToReadHandoff.clear(); if(PinReadinessProbe.running) PinReadinessProbe.stop("Lesedienst beendet. PIN-Test beendet.", PinKeypadExerciseTrace.Reason.SERVICE_STOPPED);PinReadinessProbe.onStart=null;PinReadinessProbe.onLoginTouch=null;PinReadinessProbe.onDigitTouch=null;PinReadinessProbe.onDeleteTouch=null;PinReadinessProbe.onStop=null;PinReadinessProbe.onTimeout=null;handler.removeCallbacks(pinProbeTick); MorningListDelivery.onConfirmed=null;MorningListDelivery.onProvisionalResearch=null;MorningListDelivery.onFreshCaptureRequired=null;PhoneRemote.stop(this,"SERVICE_STOPPED");PhoneRemote.reader=null;PhoneRemote.onStop=null;
        GoldSearchRun.stop("SERVICE_INTERRUPTED",Instant.now().toString())
        MorningReadRun.onStopped=null
        MorningReadRun.stop(this,"SERVICE_INTERRUPTED")
        ProductReadDiagnostics.connected = false
        ProductReadDiagnostics.canRead = false
        ProductReadDiagnostics.windowAccess = false
        PhoneDiagnostics.queue(this)
        releaseScreen()
        if (screenReceiverRegistered) { unregisterReceiver(screenOff); screenReceiverRegistered = false }
        ProductReadRequest.onStarted = null
        ProductReadRequest.onCancelled = null
        pageReader.reset()
        ProductReadRequest.cancel()
        handler.removeCallbacks(pendingRead)
        accessibilityButtonController.unregisterAccessibilityButtonCallback(callback)
        ProductReadSession.clear()
        super.onDestroy()
    }
    /** Never inspect a background window or traverse another app's content. */
    private fun productRoot(record: Boolean, allowGoldIme: Boolean = false): AccessibilityNodeInfo? {
        fun note(outcome: ProductReadDiagnostics.Outcome) { if (record) ProductReadDiagnostics.record(outcome) }
        // WebView scrolls can leave cached offscreen nodes marked visible. Re-read the
        // tree before detail navigation; never use a failed refresh to authorize a tap.
        if(record && MorningReadRun.importedListRun() && !MorningReadRun.reading && android.os.Build.VERSION.SDK_INT>=33) {
            val refreshed=runCatching { clearCache() }.getOrDefault(false)
            ProductReadDiagnostics.record(if(refreshed) ProductReadDiagnostics.Outcome.NAVIGATION_CACHE_CLEARED
                else ProductReadDiagnostics.Outcome.NAVIGATION_CACHE_FAILED)
            if(!refreshed)return null
        }
        if (record && allowGoldIme && fullGoldRead() && !listBusy && android.os.Build.VERSION.SDK_INT >= 33) {
            if (!runCatching { clearCache() }.getOrDefault(false)) {
                note(ProductReadDiagnostics.Outcome.NAVIGATION_CACHE_FAILED)
                return null
            }
        }
        val direct = rootInActiveWindow
        if (direct != null) {
            if (allowGoldIme && fullGoldRead() && direct.packageName?.toString()!=ProductScreenEvidence.PACKAGE) {
                val session = PhoneRemote.sessionId()
                val id = goldWindow.candidate(session)
                if (id != null) {
                    val visible = windows
                    try {
                        val ime = visible.singleOrNull { it.id == direct.windowId &&
                            it.type == AccessibilityWindowInfo.TYPE_INPUT_METHOD }
                        val app = visible.singleOrNull { it.id == id &&
                            it.type == AccessibilityWindowInfo.TYPE_APPLICATION }
                        if (ime != null && app != null && goldWindow.accepts(session, app.id,
                            app.isFocused || app.isActive, ime.layer > app.layer,
                            visible.any { it.layer > app.layer && it.id != ime.id }) &&
                            fullGoldRead() && session == PhoneRemote.sessionId()) {
                            val broker = app.root
                            if (broker != null && broker.windowId == id &&
                                broker.packageName?.toString() == ProductScreenEvidence.PACKAGE) {
                                direct.recycle()
                                note(ProductReadDiagnostics.Outcome.WINDOW_ROOT)
                                return broker
                            }
                            broker?.recycle()
                        }
                    } finally { visible.forEach { it.recycle() } }
                }
            }
            // A Samsung IME can own the active root after the Gold field opens.
            // Resolve only the same broker window from this research session.
            if(direct.packageName?.toString()!=ProductScreenEvidence.PACKAGE &&
                PhoneRemote.active() && researchWindowTicket==PhoneRemote.sessionId() &&
                (localResearchPendingTicket==researchWindowTicket || MorningReadRun.researchOnlyActive())) {
                val visible=windows
                try {
                    val ime=visible.singleOrNull { it.id==direct.windowId &&
                        it.type==AccessibilityWindowInfo.TYPE_INPUT_METHOD }
                    val app=visible.singleOrNull { it.id==researchBrokerWindow &&
                        it.type==AccessibilityWindowInfo.TYPE_APPLICATION && (it.isFocused || it.isActive) }
                    if(ime!=null && app!=null && ime.layer>app.layer &&
                        visible.none { it.type==AccessibilityWindowInfo.TYPE_APPLICATION && it.layer>app.layer }) {
                        val broker=app.root
                        if(broker!=null && broker.packageName?.toString()==ProductScreenEvidence.PACKAGE) {
                            direct.recycle()
                            note(ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_IME_BROKER_WINDOW)
                            return broker
                        }
                        broker?.recycle()
                    }
                } finally { visible.forEach { it.recycle() } }
            }
            note(if (direct.packageName?.toString() == ProductScreenEvidence.PACKAGE)
                ProductReadDiagnostics.Outcome.DIRECT_ROOT else ProductReadDiagnostics.Outcome.OTHER_APP)
            return direct
        }
        note(ProductReadDiagnostics.Outcome.NO_ROOT)
        val visible = windows
        try {
            val index = ProductWindowPolicy.select(visible.map {
                ProductWindowPolicy.Window(it.isActive, it.isFocused, it.type == AccessibilityWindowInfo.TYPE_APPLICATION)
            })
            if (index == null) { note(ProductReadDiagnostics.Outcome.NO_FOCUSED_WINDOW); return null }
            val root = visible[index].root
            if (root == null) { note(ProductReadDiagnostics.Outcome.WINDOW_ROOT_MISSING); return null }
            if (root.packageName?.toString() != ProductScreenEvidence.PACKAGE) {
                note(ProductReadDiagnostics.Outcome.OTHER_APP)
                return root
            }
            note(ProductReadDiagnostics.Outcome.WINDOW_ROOT)
            return root
        } finally { visible.forEach { it.recycle() } }
    }
    private fun stopForConnectionError() {
        lastNavigationIssue="CONNECTION_ERROR"
        GoldSearchRun.event("CONNECTION_ERROR",Instant.now().toString())
        ProductReadRequest.cancel()
        GoldSearchRun.stop("CONNECTION_ERROR",Instant.now().toString())
        MorningReadRun.stop(this,"CONNECTION_ERROR")
        PhoneRemote.stop(this,"CONNECTION_ERROR")
        ProductReadSession.put(ProductScreenEvidence.Result(message=MorningReadUiPolicy.reason("CONNECTION_ERROR")),SystemClock.elapsedRealtime())
        PhoneDiagnostics.queue(this)
    }
    private fun connectionErrorVisible(root: AccessibilityNodeInfo): Boolean {
        var visited = 0
        val labels = mutableListOf<String>()
        fun visit(node: AccessibilityNodeInfo, depth: Int) {
            if (++visited > 500 || depth > 30 || !node.isVisibleToUser || node.isPassword || node.isEditable ||
                node.packageName?.toString() != ProductScreenEvidence.PACKAGE ||
                (android.os.Build.VERSION.SDK_INT >= 34 && node.isAccessibilityDataSensitive)) return
            node.text?.toString()?.let(labels::add)
            node.contentDescription?.toString()?.let(labels::add)
            for (i in 0 until node.childCount.coerceAtMost(100)) {
                if (visited >= 500) break
                val child = node.getChild(i) ?: continue
                try { visit(child, depth + 1) } finally { child.recycle() }
            }
        }
        visit(root, 0)
        return ConnectionErrorPolicy.errorPage(labels)
    }
    private fun readOnce(automatic: Boolean = false) {
        if (!automatic) { ProductReadRequest.cancel(); ProductReadDiagnostics.reset(SystemClock.elapsedRealtime()) }
        if (!getSharedPreferences("product_reader", MODE_PRIVATE).getBoolean("enabled", false)) { ProductReadRequest.cancel(); return }
        if (!(getSystemService(POWER_SERVICE) as PowerManager).isInteractive || (getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked) { ProductReadRequest.cancel(); ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.LOCKED); return }
        val result = runCatching {
            val root = productRoot(record = true, allowGoldIme = automatic)
            if (root == null) {
                missingGoldWindow(false)
                return@runCatching ProductScreenEvidence.Result(message = "Android liefert gerade keinen Fensterinhalt. Ursache noch ungeklärt; dies beweist keine DEGIRO-Sperre.")
            }
            val scrollNodes = mutableListOf<AccessibilityNodeInfo>()
            val capabilities = mutableListOf<ProductScrollPolicy.Capability>()
            val symbolContainers = mutableListOf<Pair<String, List<Int>>>()
            try {
                if (fullGoldRead()) {
                    if (root.packageName?.toString() == ProductScreenEvidence.PACKAGE)
                        goldWindow.usable(root.windowId)
                    else missingGoldWindow(true)
                }
                // Returning to Bob must not erase the last DEGIRO rejection or draft.
                if (root.packageName?.toString() != ProductScreenEvidence.PACKAGE) {
                    if (pageReader.anchored) {
                        ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.APP_LEFT)
                        ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.PAGE_ABORT)
                        ProductReadSession.put(ProductScreenEvidence.Result(message = "Produkt-App verlassen. Leseprüfung beendet; kein Entwurf übernommen."), SystemClock.elapsedRealtime())
                        ProductReadRequest.cancel()
                    }
                    return
                }
                // Check the real visible tree before search, scrolling or product reading.
                if(connectionErrorVisible(root)) {
                    stopForConnectionError()
                    return
                }
                if (GoldSearchRun.running) { navigateMorning(root, gold=true);return }
                if (MorningReadRun.running) {
                    if (MorningReadRun.expired()) { MorningReadRun.stop(this,"RUN_TIMEOUT");ProductReadRequest.cancel();return }
                    if (!MorningReadRun.reading && navigateMorning(root)) return
                }
                val lines = mutableListOf<QuoteLayout.Line>()
                var sensitive = false
                var detailProtectionReason: String? = null
                var count = 0
                fun collect(node: AccessibilityNodeInfo, depth: Int, ancestors: List<Int>) {
                    check(++count <= 1000 && depth <= 40) { "View too large" }
                    if (!node.isVisibleToUser) return
                    if (node.packageName?.toString() != ProductScreenEvidence.PACKAGE) return
                    if (node.isPassword || node.isEditable) {
                        sensitive = true
                        val reason = if (node.isPassword) "PROTECTED_PASSWORD" else "PROTECTED_SENSITIVE_INPUT"
                        if (detailProtectionReason == null || node.isPassword) detailProtectionReason = reason
                        return
                    }
                    if (android.os.Build.VERSION.SDK_INT >= 34 && node.isAccessibilityDataSensitive) {
                        sensitive = true
                        if (detailProtectionReason == null) detailProtectionReason = "PROTECTED_SENSITIVE_CONTENT"
                        return
                    }
                    var containers = ancestors
                    if (node.actionList.any { it.id == AccessibilityNodeInfo.ACTION_SCROLL_FORWARD || it.id == AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD }) {
                        containers = ancestors + scrollNodes.size
                        scrollNodes += AccessibilityNodeInfo.obtain(node)
                        capabilities += ProductScrollPolicy.Capability(
                            node.actionList.any { it.id == AccessibilityNodeInfo.ACTION_SCROLL_FORWARD },
                            node.actionList.any { it.id == AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD }, ancestors)
                    }
                    val bounds = Rect(); node.getBoundsInScreen(bounds)
                    val value = (node.text ?: node.contentDescription)?.toString()?.trim()
                    if (!value.isNullOrEmpty() && !bounds.isEmpty) {
                        check(value.length <= 2000)
                        lines += QuoteLayout.Line(value, bounds.left, bounds.top, bounds.right, bounds.bottom)
                        ProductSymbolMemory.probeHeaderSymbol(value)?.let { symbolContainers += it to containers }
                        val evidence = ProductScrollPolicy.evidence(value)
                        for (index in containers) capabilities[index] = capabilities[index].copy(evidence = capabilities[index].evidence or evidence)
                    }
                    for (i in 0 until node.childCount) {
                        val child = node.getChild(i) ?: continue
                        try { collect(child, depth + 1, containers) } finally { child.recycle() }
                    }
                }
                collect(root, 0, emptyList())
                val detailNodes=mutableListOf<AccessibilityNodeInfo>()
                val detailView=mutableListOf<MorningReadPolicy.Node>()
                try {
                    navigationTree(root,detailNodes,detailView)
                    val target=if(MorningReadRun.running) MorningReadRun.target else
                        Regex("\\b[A-Z]{2}[A-Z0-9]{9}[0-9]\\b").findAll(lines.joinToString("\n") { it.text.uppercase() })
                            .map { it.value }.toSet().singleOrNull().orEmpty()
                    val readable=MorningReadPolicy.detailReadLines(detailView,lines,target,
                        MorningReadRun.running && MorningReadRun.reading && pageReader.sameWindow(root.windowId),
                        symbolProbe=canSeekSymbol(root.windowId))
                    if(readable !== lines) { lines.clear();lines.addAll(readable) }
                } finally { detailNodes.forEach { it.recycle() } }
                // Reject navigation during traversal; never combine two screens.
                val current = productRoot(record = false)
                val unchanged = current != null && current.windowId == root.windowId &&
                    current.packageName?.toString() == ProductScreenEvidence.PACKAGE
                current?.recycle()
                if (!unchanged) { ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.CHANGED); ProductScreenEvidence.Result(message = "Ansicht wechselte; bitte erneut lesen.") }
                else (if (automatic) {
                    val pairing = ProductSymbolMemory.observe(lines.distinct(), sensitive)
                    if (pairing != null) {
                        val previous = symbolMemory.getString(pairing.symbol, null)
                        if (previous != null || symbolMemory.all.size < 1000) {
                            val merged = ProductSymbolMemory.merge(previous, pairing.isin)
                            symbolMemory.edit().putString(pairing.symbol, merged).apply()
                        }
                    }
                    val identityHint = if (sensitive) null else ProductSymbolMemory.resolve(lines) {
                        symbolMemory.getString(it, null)
                    }
                    // Mark only the exact header's ancestors, never unrelated chart containers.
                    if (identityHint != null || (canSeekSymbol(root.windowId) && !sensitive &&
                        ProductSymbolMemory.detailSymbol(lines.map { it.text })!=null)) for ((_, containers) in symbolContainers)
                        for (index in containers) capabilities[index] = capabilities[index].copy(evidence = capabilities[index].evidence or 1)

                    // Resolve the product-bearing subtree before considering direction.
                    val surface = ProductScrollPolicy.surface(capabilities)
                    val forwardIndex = ProductScrollPolicy.select(capabilities, true)
                    val backwardIndex = ProductScrollPolicy.select(capabilities, false)
                    if (!sensitive) {
                        ProductReadDiagnostics.record(when {
                            capabilities.isEmpty() -> ProductReadDiagnostics.Outcome.SCROLL_NO_ACTION
                            surface == null -> ProductReadDiagnostics.Outcome.SCROLL_AMBIGUOUS
                            capabilities.size > 1 -> ProductReadDiagnostics.Outcome.SCROLL_PRODUCT_SCOPED
                            else -> ProductReadDiagnostics.Outcome.SCROLL_AVAILABLE
                        })
                    }
                    if (!sensitive && capabilities.size > 1 && surface == null) {
                        ProductReadDiagnostics.record(if (capabilities.all { it.evidence == 0 })
                            ProductReadDiagnostics.Outcome.SCROLL_MARKERS_MISSING
                        else ProductReadDiagnostics.Outcome.SCROLL_MARKERS_CONFLICT)
                    }
                    // An ambiguous surface is not proof of the page end. Never publish a
                    // partial candidate as a completed round trip on that basis.
                    if (VerificationChallenge.detected(lines.joinToString("\n") { it.text })) {
                        if (MorningReadRun.running) MorningReadRun.stop(this,"PROTECTED_VERIFICATION")
                        ProductReadRequest.cancel()
                        pageReader.reset()
                        return
                    }
                    if (MorningReadRun.running && (sensitive || lines.any { LocalWorkflow.biometricWord.containsMatchIn(it.text) })) {
                        // Same stop condition; report the observed category, not a presumed login.
                        MorningReadRun.stop(this, detailProtectionReason ?: "PROTECTED_LOGIN")
                        ProductReadRequest.cancel();return
                    }
                    if(MorningReadRun.running) {
                        val ids=Regex("\\b[A-Z]{2}[A-Z0-9]{9}[0-9]\\b").findAll(lines.joinToString("\n"){it.text.uppercase()}).map{it.value}.toSet()
                        if(ids.isNotEmpty() && ids!=setOf(MorningReadRun.target)) { finishBatchProduct("IDENTITY_CHANGED");return }
                        // Hand the verified detail directly to the form test while its ISIN
                        // and side buttons are visible, before the reader scrolls to quotes.
                        if(MorningReadRun.reading && PhoneRemote.active() && ids==setOf(MorningReadRun.target) &&
                            listOf("Übersicht","KAUF","VERKAUF").all { label ->
                                lines.any { it.text.trim().equals(label,ignoreCase=true) }
                            }) {
                            val batch=MorningReadRun.currentSnapshot()?.let { org.json.JSONObject(it).optString("batchId") }
                            val pending=StopLossPrefillSession.takeRead(batch,MorningReadRun.target.orEmpty())
                            if(pending!=null) {
                                MorningReadRun.stop(this,"FORM_TEST_DETAIL_READY")
                                ProductReadRequest.cancel()
                                PhoneRemote.stop(this,"COMPLETED")
                                productReturnTransition.clear()
                                StopLossPrefillSession.arm(pending,SystemClock.elapsedRealtime())
                                return
                            }
                        }
                    }
                    // Diagnostic counters are coarse shape flags; no raw text, prices,
                    // ISINs or account content are retained or transferred.
                    if (MorningReadRun.running && MorningReadRun.reading && !sensitive)
                        ProductReadDiagnostics.detailFieldShape(lines.distinct(), MorningReadRun.target)
                    val previousReadWindow = pageReader.sameWindow(root.windowId)
                    val step = pageReader.inspect(root.windowId, lines.distinct(), Instant.now().toString(), sensitive,
                        forwardIndex != null, backwardIndex != null,
                        scrollAmbiguous = capabilities.size > 1 && surface == null,
                        requireParameters = MorningReadRun.running, identityHint = identityHint,
                        allowSymbolProbe = canSeekSymbol(root.windowId),
                        requestedTermsOnly = MorningReadRun.requestedTermsOnly(),
                        seekLeverage = MorningReadRun.requestedLeverage(),
                        expectedIsin = if (MorningReadRun.running) MorningReadRun.target else null)
                    // Move.FINISHED resets ProductPageReader's anchor. Retain
                    // this verified product window before the next request,
                    // otherwise the guarded BACK cannot leave the completed
                    // detail and the new target sees a stale order launcher.
                    val validFinishedRead = step.move == ProductPageReader.Move.FINISHED
                    batchReadWindow = if (ProductBatchReadWindow.keep(
                            previousReadWindow,pageReader.sameWindow(root.windowId),
                            validFinishedRead,step.result.draft,MorningReadRun.target,
                            sensitive,step.cause in setOf(
                                ProductPageReader.Cause.UNSAFE_VIEW,
                                ProductPageReader.Cause.IDENTITY_CHANGED))) root.windowId else null
                    ProductReadDiagnostics.page(step.cause)
                    ProductReadDiagnostics.rejected(step.result.reason)
                    when (step.move) {
                        ProductPageReader.Move.FORWARD, ProductPageReader.Move.BACKWARD -> {
                            ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.PAGE_SCROLL)
                            val selectedIndex = if (step.move == ProductPageReader.Move.FORWARD) forwardIndex else backwardIndex
                            val scrollNode = selectedIndex?.let { scrollNodes[it] }
                            val action = if (step.move == ProductPageReader.Move.FORWARD) AccessibilityNodeInfo.ACTION_SCROLL_FORWARD else AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD
                            val fresh = productRoot(record = false)
                            val safe = fresh != null && fresh.windowId == root.windowId && fresh.packageName?.toString() == ProductScreenEvidence.PACKAGE
                            fresh?.recycle()
                            if (!safe || scrollNode == null) { ProductReadRequest.cancel(); ProductScreenEvidence.Result(message = "Scrollansicht nicht eindeutig. Prüfung abgebrochen.") }
                            else {
                                if (!scrollNode.performAction(action)) {
                                    ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.SCROLL_REJECTED)
                                    pageReader.scrollFailed(step.move)
                                } else pageReader.scrollSucceeded(step.move)
                                step.result
                            }
                        }
                        ProductPageReader.Move.ABORT -> {
                            ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.PAGE_ABORT)
                            if (MorningReadRun.running) { finishBatchProduct(step.cause.name); return }
                            ProductReadRequest.cancel(); step.result
                        }
                        ProductPageReader.Move.FINISHED -> { ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.PAGE_COMPLETE); step.result }
                        else -> step.result
                    }
                } else ProductScreenEvidence.read(ProductScreenEvidence.PACKAGE, lines.distinct(), Instant.now().toString(), sensitive)).also {
                    ProductReadDiagnostics.rejected(it.reason)
                    ProductReadDiagnostics.record(when {
                        sensitive -> ProductReadDiagnostics.Outcome.PROTECTED_VIEW
                        it.draft.isNotBlank() -> ProductReadDiagnostics.Outcome.DRAFT
                        else -> ProductReadDiagnostics.Outcome.NO_FIELDS
                    })
                }
            } finally { scrollNodes.forEach { it.recycle() }; root.recycle() }
        }.getOrElse { ProductReadRequest.cancel(); ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.ERROR); ProductScreenEvidence.Result(message = "Ansicht nicht sicher lesbar. Nichts übernommen; Screenshot manuell teilen.") }
        ProductReadSession.put(result, SystemClock.elapsedRealtime())
        if (result.draft.isNotBlank()) {
            if (MorningReadRun.running) { finishBatchProduct("READ",result.draft);return }
            ProductReadRequest.cancel()
            if (automatic && !PhoneRemote.active() && getSharedPreferences("product_reader", MODE_PRIVATE).getBoolean("auto_return", true)) {
                runCatching {
                    startActivity(android.content.Intent(android.content.Intent.ACTION_VIEW,
                        android.net.Uri.parse("https://bob-private-scanner.onrender.com/#bob-ocr=" + android.net.Uri.encode(result.draft)))
                        .addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK))
                }.onFailure { Toast.makeText(this, "Automatische Rückgabe nicht möglich. Entwurf bleibt in Bob Handy.", Toast.LENGTH_LONG).show() }
            }
        }
        if (!automatic || result.draft.isNotBlank()) Toast.makeText(this, result.message, Toast.LENGTH_LONG).show()
    }

    /** Do not leave a user-opened remote session alive after a fail-closed
     * product transition. The original result archive is stored first, and
     * automatic transfer remains in the onStopped callback. Opening ONLY our
     * local status activity is optional and requires a safe DEGIRO surface. */
    private fun stopAbortedBatchToStatus(
        code: String, foregroundPackage: String?, safeSurface: Boolean
    ) {
        val power=getSystemService(POWER_SERVICE) as PowerManager
        val keyguard=getSystemService(KEYGUARD_SERVICE) as KeyguardManager
        val showLocalStatus=FinalReadReturnPolicy.allowedAbort(code,
            foregroundPackage,power.isInteractive,keyguard.isKeyguardLocked,
            PhoneRemote.active(),safeSurface)
        // Persist the actual abort and transfer prior completed observations;
        // never invent an extra COMPLETE result or erase the local outbox.
        MorningReadRun.stop(this,code)
        PhoneRemote.stop(this,code)
        ProductReadRequest.cancel()
        if(showLocalStatus) runCatching {
            startActivity(Intent(this,ProductReadActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or
                    Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP))
        }.onFailure {
            Toast.makeText(this,
                "Berichte gesichert; Bob-Handy-Status konnte nicht geöffnet werden.",
                Toast.LENGTH_LONG).show()
        }
    }

    private fun recordReturnFailure() {
        val outcome=when(productReturnTransition.failure) {
            ProductReturnTransition.Failure.TIMEOUT -> ProductReadDiagnostics.Outcome.RETURN_TIMEOUT
            ProductReturnTransition.Failure.PROTECTED -> ProductReadDiagnostics.Outcome.RETURN_PROTECTED
            ProductReturnTransition.Failure.WINDOW -> ProductReadDiagnostics.Outcome.RETURN_WINDOW
            ProductReturnTransition.Failure.INPUT -> ProductReadDiagnostics.Outcome.RETURN_INPUT
            ProductReturnTransition.Failure.IDENTITY -> ProductReadDiagnostics.Outcome.RETURN_IDENTITY
            ProductReturnTransition.Failure.NONE -> return
        }
        ProductReadDiagnostics.record(outcome)
    }

    private fun finishBatchProduct(code: String, draft: String = "") {
        if (!MorningReadRun.running) return
        runCatching {
            val priorTarget=MorningReadRun.target
            val formDraft=StopLossPrefillSession.takeRead(MorningReadRun.currentSnapshot()?.let { org.json.JSONObject(it).optString("batchId") },priorTarget.orEmpty())
            val priorWindow=batchReadWindow
            val more=MorningReadRun.outcome(this,code,draft)
            var returnAcknowledged=false
            var failedReturnSafe=false
            var failedReturnPackage:String?=null
            if (more) {
                val root=productRoot(record=false)
                if (root!=null) {
                    val refs=mutableListOf<AccessibilityNodeInfo>()
                    val view=mutableListOf<MorningReadPolicy.Node>()
                    try {
                        navigationTree(root,refs,view)
                        failedReturnPackage=root.packageName?.toString()
                        failedReturnSafe=MorningReadPolicy.safeStatusReturn(view,priorTarget)
                        if (productReturnTransition.confirmSearch(view,priorTarget,
                                root.windowId,SystemClock.elapsedRealtime())) {
                            returnAcknowledged=true
                        } else if (MorningReadPolicy.returnAfterRead(view,priorTarget,root.windowId,priorWindow,code) &&
                            performGlobalAction(GLOBAL_ACTION_BACK))
                            {
                                productReturnTransition.begin(priorTarget,root.windowId,SystemClock.elapsedRealtime())
                                returnAcknowledged=true
                            }
                    } finally { refs.forEach { it.recycle() };root.recycle() }
                }
            }
            batchTransition=true
            try { ProductReadRequest.cancel() } finally { batchTransition=false }
            if(more) {
                // A failed/unsafe BACK must never open the following ISIN from
                // the previous product's detail or an unverified order surface.
                if(!returnAcknowledged) {
                    ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.RETURN_BEGIN_REJECTED)
                    stopAbortedBatchToStatus("RETURN_NOT_CONFIRMED",
                        failedReturnPackage,failedReturnSafe)
                    return
                }
                Toast.makeText(this,MorningReadRun.summary(),Toast.LENGTH_SHORT).show()
                ProductReadRequest.start(SystemClock.elapsedRealtime())
            } else {
                if(formDraft!=null && code=="READ" && draft.isNotBlank() && PhoneRemote.active()) {
                    productReturnTransition.clear()
                    PhoneRemote.stop(this,"COMPLETED")
                    MorningReadTransfer.automaticResults(this)
                    StopLossPrefillSession.arm(formDraft,SystemClock.elapsedRealtime())
                    PhoneDiagnostics.queue(this)
                    return
                }
                // Final item: the original result is already durable. Previous
                // versions merely requested a background launch of Bob Handy;
                // Android can decline that request and strand the user on the
                // last DEGIRO detail. Try exactly ONE native system BACK, only
                // from the verified read-only product window. This is never a
                // click on KAUF/VERKAUF, a new product read or an order action.
                val authorized=PhoneRemote.active()
                val foreground=productRoot(record=false)
                val finalReturn=try {
                    val power=getSystemService(POWER_SERVICE) as PowerManager
                    val keyguard=getSystemService(KEYGUARD_SERVICE) as KeyguardManager
                    val window=foreground?.windowId
                    val pkg=foreground?.packageName?.toString()
                    val statusAllowed=FinalReadReturnPolicy.allowed(
                        code,draft,priorTarget,priorWindow,window,pkg,
                        power.isInteractive,keyguard.isKeyguardLocked,authorized)
                    val reason=if(!statusAllowed || foreground==null)
                        FinalReadReturnPolicy.lastBackBlock(
                            code,draft,priorTarget,priorWindow,window,pkg,
                            power.isInteractive,keyguard.isKeyguardLocked,
                            authorized,emptyList())
                    else runCatching {
                        val refs=mutableListOf<AccessibilityNodeInfo>()
                        val view=mutableListOf<MorningReadPolicy.Node>()
                        try {
                            navigationTree(foreground,refs,view)
                            FinalReadReturnPolicy.lastBackBlock(
                                code,draft,priorTarget,priorWindow,window,pkg,
                                power.isInteractive,keyguard.isKeyguardLocked,
                                authorized,view)
                        } finally { refs.forEach { it.recycle() } }
                    }.getOrDefault(FinalReadReturnPolicy.LastBackBlock.SURFACE)
                    // A bounded identity search may end without a draft. Show the saved
                    // run in Bob on a recognized information page, without sending BACK.
                    val showIncomplete = code=="SEEK_LIMIT" && authorized && foreground!=null &&
                        pkg==ProductScreenEvidence.PACKAGE && priorWindow!=null && window==priorWindow &&
                        power.isInteractive && !keyguard.isKeyguardLocked && runCatching {
                            val refs=mutableListOf<AccessibilityNodeInfo>()
                            val view=mutableListOf<MorningReadPolicy.Node>()
                            try {
                                navigationTree(foreground,refs,view)
                                MorningReadPolicy.safeStatusReturn(view,priorTarget) ||
                                    MorningReadPolicy.detailLauncherIndex(view,priorTarget,symbolProbe=true)!=null
                            } finally { refs.forEach { it.recycle() } }
                        }.getOrDefault(false)
                    (statusAllowed || showIncomplete) to reason
                } finally { foreground?.recycle() }
                val returnToBob=finalReturn.first
                val backReason=finalReturn.second
                val backAllowed=backReason==FinalReadReturnPolicy.LastBackBlock.NONE
                val backSent=backAllowed && performGlobalAction(GLOBAL_ACTION_BACK)
                ProductReadDiagnostics.record(when {
                    !backAllowed -> ProductReadDiagnostics.Outcome.FINAL_BACK_BLOCKED
                    backSent -> ProductReadDiagnostics.Outcome.FINAL_BACK_SENT
                    else -> ProductReadDiagnostics.Outcome.FINAL_BACK_REJECTED
                })
                if(!backAllowed) ProductReadDiagnostics.record(when(backReason) {
                    FinalReadReturnPolicy.LastBackBlock.READ -> ProductReadDiagnostics.Outcome.FINAL_BACK_BLOCK_READ
                    FinalReadReturnPolicy.LastBackBlock.SESSION -> ProductReadDiagnostics.Outcome.FINAL_BACK_BLOCK_SESSION
                    FinalReadReturnPolicy.LastBackBlock.DEVICE -> ProductReadDiagnostics.Outcome.FINAL_BACK_BLOCK_DEVICE
                    FinalReadReturnPolicy.LastBackBlock.FOREGROUND -> ProductReadDiagnostics.Outcome.FINAL_BACK_BLOCK_FOREGROUND
                    FinalReadReturnPolicy.LastBackBlock.WINDOW -> ProductReadDiagnostics.Outcome.FINAL_BACK_BLOCK_WINDOW
                    FinalReadReturnPolicy.LastBackBlock.IDENTITY -> ProductReadDiagnostics.Outcome.FINAL_BACK_BLOCK_IDENTITY
                    FinalReadReturnPolicy.LastBackBlock.SURFACE, FinalReadReturnPolicy.LastBackBlock.NONE ->
                        ProductReadDiagnostics.Outcome.FINAL_BACK_BLOCK_SURFACE
                })
                productReturnTransition.clear()
                PhoneRemote.stop(this,"COMPLETED")
                // Background delivery starts before any UI handoff. A rejected
                // activity start cannot alter a stored COMPLETE or discard a
                // report; the guarded BACK is the broker-side fallback.
                MorningReadTransfer.automaticResults(this)
                if(returnToBob) {
                    ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.FINAL_STATUS_REQUESTED)
                    runCatching {
                        startActivity(Intent(this,ProductReadActivity::class.java)
                            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or
                                Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP))
                    }.onFailure {
                        ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.FINAL_STATUS_FAILED)
                        Toast.makeText(this,
                            "Lesung gespeichert. Android konnte Bob Handy nicht öffnen; Bob Handy manuell wählen.",
                            Toast.LENGTH_LONG).show()
                    }
                } else if(!backSent) {
                    Toast.makeText(this,
                        "Lesung gespeichert; Rückkehr nicht sicher möglich. Bob Handy manuell öffnen.",
                        Toast.LENGTH_LONG).show()
                }
                if(backSent) handler.postDelayed({
                    val active=rootInActiveWindow
                    val screen=try {
                        when(active?.packageName?.toString()) {
                            packageName -> ProductReadDiagnostics.Outcome.FINAL_SCREEN_BOB
                            ProductScreenEvidence.PACKAGE -> {
                                val refs=mutableListOf<AccessibilityNodeInfo>()
                                val view=mutableListOf<MorningReadPolicy.Node>()
                                try {
                                    navigationTree(requireNotNull(active),refs,view)
                                    if(MorningReadPolicy.fullGoldResultsView(view))
                                        ProductReadDiagnostics.Outcome.FINAL_SCREEN_GOLD_LIST
                                    else ProductReadDiagnostics.Outcome.FINAL_SCREEN_DEGIRO_OTHER
                                } finally { refs.forEach { it.recycle() } }
                            }
                            else -> ProductReadDiagnostics.Outcome.FINAL_SCREEN_UNKNOWN
                        }
                    } catch (_:RuntimeException) {
                        ProductReadDiagnostics.Outcome.FINAL_SCREEN_UNKNOWN
                    } finally { active?.recycle() }
                    ProductReadDiagnostics.record(screen)
                    PhoneDiagnostics.queue(this)
                },700)
                PhoneDiagnostics.queue(this)
            }
        }.onFailure {
            MorningReadRun.stop(this,"STORAGE_ERROR");ProductReadRequest.cancel()
            Toast.makeText(this,"Leselauf gestoppt. Gespeicherte Ergebnisse bleiben in Bob Handy.",Toast.LENGTH_LONG).show()
        }
    }

    private fun navigationTree(root:AccessibilityNodeInfo,nodes:MutableList<AccessibilityNodeInfo>,descriptions:MutableList<MorningReadPolicy.Node>) {
            fun walk(n: AccessibilityNodeInfo, depth: Int, parent: Int = -1, insideInput: Boolean = false): String {
                check(depth<=30 && nodes.size<500)
                if(!n.isVisibleToUser || n.packageName?.toString()!=ProductScreenEvidence.PACKAGE) return ""
                val sensitiveNode=n.isPassword || (android.os.Build.VERSION.SDK_INT>=34 && n.isAccessibilityDataSensitive)
                if(!sensitiveNode) {
                    if(n.isEditable) {
                        ProductReadDiagnostics.searchShape(ProductReadDiagnostics.SearchSource.INPUT_TEXT,n.text?.toString().orEmpty())
                        ProductReadDiagnostics.searchShape(ProductReadDiagnostics.SearchSource.INPUT_HINT,n.hintText?.toString().orEmpty())
                        ProductReadDiagnostics.searchShape(ProductReadDiagnostics.SearchSource.INPUT_DESCRIPTION,n.contentDescription?.toString().orEmpty())
                        ProductReadDiagnostics.searchShape(ProductReadDiagnostics.SearchSource.INPUT_ID,n.viewIdResourceName.orEmpty())
                    } else ProductReadDiagnostics.searchShape(ProductReadDiagnostics.SearchSource.PAGE_LABEL,
                        listOf(n.text,n.hintText,n.contentDescription).joinToString(" "))
                }
                val writtenQueryExpected=n.isEditable && writtenSearchQuery.isNotEmpty()
                val writtenQueryPresent=writtenQueryExpected && n.text?.toString()==writtenSearchQuery
                val writtenNodeIdentity=writtenQueryPresent && n==writtenSearchNode &&
                    n.windowId==writtenSearchNode?.windowId
                val hint=if(sensitiveNode) "" else MorningReadPolicy.inputHint(
                    n.hintText?.toString().orEmpty(),
                    n.text?.toString().orEmpty(),
                    n.isShowingHintText).ifBlank {
                    // Retain only the exact input Bob just wrote, and only while
                    // it still contains that exact query. All page guards run again.
                    if(writtenNodeIdentity) "Mit Namen, ISIN oder Symbol suchen" else ""
                }
                val id=if(writtenNodeIdentity) "bob:search_input" else n.viewIdResourceName.orEmpty()
                val description=if(sensitiveNode) "" else n.contentDescription?.toString().orEmpty().take(2000)
                val searchInput=n.isEditable && MorningReadPolicy.isSearchInput(id,description,hint)
                val explicitPrompt=SearchInputCluster.explicitPrompt(n.text?.toString().orEmpty())
                val text=if(sensitiveNode || (insideInput && !explicitPrompt) || (n.isEditable && !searchInput && !explicitPrompt)) "" else n.text?.toString().orEmpty().ifBlank { description }.take(2000)
                val index=nodes.size;nodes+=AccessibilityNodeInfo.obtain(n)
                descriptions+=MorningReadPolicy.Node(text,id,n.isClickable,n.isEditable,sensitiveNode,description=description,hint=hint,password=n.isPassword,
                    clickAction=n.actionList.any { it.id==AccessibilityNodeInfo.ACTION_CLICK },enabled=n.isEnabled,parent=parent,focused=n.isFocused,
                    focusAction=n.actionList.any { it.id==AccessibilityNodeInfo.ACTION_FOCUS },
                    imeEnter=android.os.Build.VERSION.SDK_INT>=30 && n.isFocused && n.actionList.any { it.id==AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id },
                    writtenQueryExpected=writtenQueryExpected,writtenQueryPresent=writtenQueryPresent,
                    writtenNodeIdentity=writtenNodeIdentity,selected=n.isSelected || n.isChecked,
                    scrollRight=n.actionList.any { it.id==AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_RIGHT.id } ||
                        (n.className?.toString()=="android.widget.HorizontalScrollView" && n.actionList.any { it.id==AccessibilityNodeInfo.ACTION_SCROLL_FORWARD }))
                val children=mutableListOf<String>()
                // Some input wrappers expose their placeholder in a child.
                // Retain only the fixed product prompt from text below an input.
                if(!sensitiveNode) for(i in 0 until n.childCount) {
                    val child=n.getChild(i) ?: continue
                    try { children+=walk(child,depth+1,index,insideInput || n.isEditable) } finally { child.recycle() }
                }
                val row=(listOf(text)+children).filter { it.isNotEmpty() }.joinToString("\n").take(4000)
                descriptions[index]=descriptions[index].copy(row=row, containsInput=n.isEditable || descriptions.subList(index+1,descriptions.size).any { it.editable })
                return row
            }
            walk(root,0)
            fun box(n:AccessibilityNodeInfo):SearchInputCluster.Box {
                val r=android.graphics.Rect();n.getBoundsInScreen(r)
                return SearchInputCluster.Box(r.left,r.top,r.right,r.bottom)
            }
            // Count only identities whose complete label fits between the sticky
            // category strip and the bottom navigation, not clipped last rows.
            val rootBounds=Rect();root.getBoundsInScreen(rootBounds)
            fun bounds(i:Int)=Rect().also { nodes[i].getBoundsInScreen(it) }
            val top=descriptions.indices.filter { descriptions[it].text.trim().equals("Hebelprodukte",true) }
                .maxOfOrNull { bounds(it).bottom } ?: rootBounds.top
            val bottom=descriptions.indices.filter { descriptions[it].text.trim() in setOf("Märkte","Favoriten","Portfolio","Inbox") }
                .map { bounds(it).top }.filter { it>rootBounds.centerY() }.minOrNull() ?: rootBounds.bottom
            descriptions.indices.forEach { i ->
                val r=bounds(i)
                descriptions[i]=descriptions[i].copy(bounds=SearchInputCluster.Box(r.left,r.top,r.right,r.bottom),
                    captureComplete=r.height()>0 && r.top>=top && r.bottom<=bottom)
            }
            for(index in SearchInputCluster.spatial(descriptions,nodes.map(::box),box(root))) {
                ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.SEARCH_INPUT_SPATIAL)
                // Preserve original labels so login/order guards still inspect them.
                descriptions[index]=descriptions[index].copy(id="bob:search_input",
                    text=nodes[index].text?.toString().orEmpty().take(2000))
            }
            for(index in SearchInputCluster.identify(descriptions)) {
                ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.SEARCH_INPUT_CLUSTER)
                val n=nodes[index]
                descriptions[index]=descriptions[index].copy(hint="Mit Namen, ISIN oder Symbol suchen",
                    text=n.text?.toString().orEmpty().take(2000))
            }
    }
    /**
     * A dedicated, passive DEGIRO settings classifier. The screen must be
     * explicitly opened by the owner. No taps, editable nodes, account numbers,
     * raw label transfer, or permission changes occur here.
     */
    private fun accountSettingsScan(root:AccessibilityNodeInfo,
                                    ownerConfirmedProfile:String?=null):AccountSettingsEvidence.Result? {
        val labels=mutableListOf<String>()
        val selectedProfiles=mutableSetOf<String>()
        var visited=0
        var sensitive=false
        fun visit(node:AccessibilityNodeInfo,depth:Int) {
            if(sensitive || ++visited>500 || depth>30) { sensitive=true;return }
            if(!node.isVisibleToUser || node.packageName?.toString()!=ProductScreenEvidence.PACKAGE)return
            // Never read an editable value. A harmless search or disabled
            // settings control must not turn the whole screen into a login.
            // Password and Android-sensitive elements still block everything.
            if(node.isPassword ||
                    (android.os.Build.VERSION.SDK_INT>=34 && node.isAccessibilityDataSensitive)) {
                sensitive=true;return
            }
            if(node.isEditable)return
            val label=(node.text ?: node.contentDescription)?.toString()?.trim().orEmpty()
            if(label.isNotEmpty()) {
                if(AccountSettingsEvidence.hasProtectedLabel(label)) { sensitive=true;return }
                if(AccountSettingsEvidence.isRelevantLabel(label)) {
                    labels+=label
                    if(node.isSelected || node.isChecked)
                        AccountSettingsEvidence.exactCardProfile(label)?.let { selectedProfiles+=it }
                }
            }
            for(i in 0 until node.childCount.coerceAtMost(100)) {
                val child=node.getChild(i) ?: continue
                try { visit(child,depth+1) } finally { child.recycle() }
                if(sensitive)break
            }
        }
        visit(root,0)
        // Never interpret an unrelated product, portfolio or order screen as
        // account settings; keep the normal product protections in charge.
        if(!AccountSettingsEvidence.recognizesSettings(labels))return null
        val parsed=AccountSettingsEvidence.read(ProductScreenEvidence.PACKAGE,labels,
            sensitive,selectedProfiles.toList())
        if(ownerConfirmedProfile==null)return parsed
        // A manual declaration cannot override a contradictory result
        // from real selected-state or complete-card evidence.
        if(parsed.feeProfile!=null && parsed.feeProfile!=ownerConfirmedProfile)
            return AccountSettingsEvidence.Result("SETTINGS_CONFLICT")
        return AccountSettingsEvidence.ownerConfirmedProfile(
            ProductScreenEvidence.PACKAGE,labels,ownerConfirmedProfile,sensitive)
    }

    private fun accountSettingsReceipt(e:AccountSettingsEvidence.Result):org.json.JSONObject {
        val receipt=PhoneRemote.empty(e.code)
        if(e.code in setOf("ACCOUNT_SETTINGS_COMPLETE","ACCOUNT_SETTINGS_PARTIAL")) {
            val status=if(e.code=="ACCOUNT_SETTINGS_COMPLETE") "COMPLETE" else "PARTIAL"
            receipt.put("accountSettings",org.json.JSONObject()
                .put("source",e.source)
                .put("capturedAt",System.currentTimeMillis()/1000)
                .put("status",status)
                .put("feeProfile",e.feeProfile ?: org.json.JSONObject.NULL)
                .put("autoFx",e.autoFx ?: org.json.JSONObject.NULL))
        }
        return receipt
    }

    /** Product-only remote observation plus explicitly requested redacted settings. */
    private fun remoteRead(command:org.json.JSONObject?):org.json.JSONObject {
        fun observation(code:String)=PhoneRemote.empty(code)
        if(!PhoneRemote.active())return observation("SESSION_EXPIRED")
        if(!getSharedPreferences("product_reader",MODE_PRIVATE).getBoolean("enabled",false))return observation("SERVICE_MISSING")
        if(!(getSystemService(POWER_SERVICE) as PowerManager).isInteractive || (getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked)return observation("SCREEN_LOCKED")
        if(localResearchOwnerLoginWaiting &&
            localResearchLoginTicket==PhoneRemote.sessionId())
            return observation("LOCAL_RESEARCH_OWNER_LOGIN_REQUIRED")
        if(localResearchGoldRebuilding && PhoneRemote.active())
            return observation("LOCAL_RESEARCH_GOLD_SEARCH_REBUILDING")
        // During the handoff the local reader owns screen classification.
        if(command == null && localResearchPendingTicket.isNotEmpty() &&
            localResearchPendingTicket == PhoneRemote.sessionId())
            return observation(if(localResearchAwaitingDegiro) "LOCAL_RESEARCH_AWAITING_DEGIRO" else "LOCAL_RESEARCH_ACTIVE")
        // One remotely requested, hard-coded, non-secret Termux help probe.
        // The user must have started this time-limited handset session and
        // granted Android permission. Never run an arbitrary shell command or
        // remotely start an escrow prompt (local physical confirmation only).
        if(command?.optString("action")=="termux_check") {
            return observation(TermuxBridge.launch(this,TermuxBridge.Action.CHECK))
        }
        val root=productRoot(true) ?: return observation(
            if(localResearchAwaitingDegiro && localResearchWaitTicket==PhoneRemote.sessionId())
                "LOCAL_RESEARCH_AWAITING_DEGIRO" else "NO_ROOT")
        val nodes=mutableListOf<AccessibilityNodeInfo>()
        val descriptions=mutableListOf<MorningReadPolicy.Node>()
        try {
            if(root.packageName?.toString()!=ProductScreenEvidence.PACKAGE)return observation(
                if(localResearchAwaitingDegiro && localResearchWaitTicket==PhoneRemote.sessionId())
                    "LOCAL_RESEARCH_AWAITING_DEGIRO" else "OTHER_APP")
            if(connectionErrorVisible(root)) {
                stopForConnectionError()
                return observation("CONNECTION_ERROR")
            }
            val actionName=command?.optString("action") ?: "inspect"
            // A visible account settings screen is never a search or product
            // navigation target, regardless of the previously queued command.
            val ownerClaim=command?.optString("ownerConfirmedProfile")
                ?.takeIf { PhoneRemote.ownerConfirmationAllowed(it) }
            val settings=accountSettingsScan(root,ownerClaim)
            if(actionName=="read_account_settings")
                return accountSettingsReceipt(settings ?: AccountSettingsEvidence.Result("SETTINGS_NOT_VISIBLE"))
            if(settings!=null)
                return observation(if(settings.code=="PROTECTED_VIEW") "PROTECTED_VIEW"
                    else if(actionName=="inspect") "SETTINGS_READY" else "SETTINGS_ONLY")
            navigationTree(root,nodes,descriptions)
            // Inspect the previous product context while Android finishes BACK.
            // Return no draft or identifiers from this transitional screen.
            if(MorningReadRun.running) {
                when(productReturnTransition.poll(descriptions,root.windowId,SystemClock.elapsedRealtime())) {
                    ProductReturnTransition.State.WAITING -> {
                        // Android WebView sometimes acknowledges BACK but stays
                        // on the same safe detail. One further BACK is allowed
                        // only after the old exact ISIN and the product's
                        // protected-form checks pass again, in the same window.
                        if(productReturnTransition.safeBackRetry(descriptions,root.windowId,
                                SystemClock.elapsedRealtime())) {
                            val current=productRoot(false)
                            val safe=current?.windowId==root.windowId &&
                                current?.packageName?.toString()==ProductScreenEvidence.PACKAGE
                            current?.recycle()
                            if(safe) performGlobalAction(GLOBAL_ACTION_BACK)
                        }
                        return observation("BUSY")
                    }
                    ProductReturnTransition.State.FAILED -> {
                        recordReturnFailure()
                        // Reached a non-search state after an accepted BACK.
                        // Stop the session, preserve partial results, and return
                        // to Bob only if this is a recognized safe broker view.
                        val safeSurface=MorningReadPolicy.safeStatusReturn(
                            descriptions,MorningReadRun.target)
                        stopAbortedBatchToStatus("RETURN_NOT_CONFIRMED",
                            root.packageName?.toString(),safeSurface)
                        return observation("RETURN_NOT_CONFIRMED")
                    }
                    else -> Unit
                }
            }
            val target=command?.optString("isin").orEmpty()
            val observedTarget=if(MorningReadRun.running) MorningReadRun.target else
                Regex("\\b[A-Z]{2}[A-Z0-9]{9}[0-9]\\b").findAll(descriptions.joinToString("\n") { it.text.uppercase() })
                    .map { it.value }.toSet().singleOrNull().orEmpty()
            val anchoredDetail=MorningReadRun.running && MorningReadRun.reading && pageReader.sameWindow(root.windowId)
            val detailLauncher=MorningReadPolicy.detailLauncherIndex(descriptions,observedTarget,anchoredDetail,
                symbolProbe=canSeekSymbol(root.windowId))
            ProductReadDiagnostics.detailProduct(descriptions,detailLauncher!=null)
            val restoring=MorningReadPolicy.detailSearchRestore(descriptions,MorningReadRun.importedListRun())
            val proposed=if(actionName=="inspect" && detailLauncher!=null) MorningReadPolicy.Action(MorningReadPolicy.Kind.READ)
                else if(actionName=="inspect" && restoring!=null) restoring
                else if(actionName=="inspect" && MorningReadRun.running) MorningReadPolicy.detailDecision(descriptions,MorningReadRun.target,MorningReadRun.importedListRun(),keyboardVisible(),resultOpened=batchResultOpened) { symbolMemory.getString(it,null) }
                else if(actionName=="inspect" && GoldSearchRun.openingProduct) MorningReadPolicy.ownerProductDecision(descriptions,GoldSearchRun.query,keyboardVisible())
                else if(actionName=="search_isin") MorningReadPolicy.ownerProductDecision(descriptions,target,keyboardVisible())
                else if(((GoldSearchRun.running && listImages.length()>0 && root.windowId==listWindowId) || MorningListDelivery.waiting) && actionName=="inspect")
                    MorningReadPolicy.captureGoldList(descriptions,true)
                else MorningReadPolicy.discoverGold(descriptions)
            val decision=remoteSearchProgress.select(descriptions,proposed,root.windowId,SystemClock.elapsedRealtime())
            if(decision.kind==MorningReadPolicy.Kind.BLOCK) {
                if(decision.code=="PROTECTED_ORDER_CONFIRM") MorningReadPolicy.detailLauncherIndex(
                    descriptions,observedTarget,anchoredDetail,MorningReadRun.importedListRun(),ProductReadDiagnostics::detailGuard)
                if(decision.code=="PROTECTED_ORDER_CONFIRM") ProductReadDiagnostics.launcher(MorningReadPolicy.launcherSearchIssue(descriptions),descriptions)
                return observation(decision.code.ifBlank { "PROTECTED_VIEW" })
            }
            if(actionName=="entry_read") {
                if(!PhoneRemote.entryReadSession())return observation("INVALID_ACTION")
                if(MorningReadRun.running || GoldSearchRun.running || PinReadinessProbe.running ||
                    ProductReadRequest.active(SystemClock.elapsedRealtime()))return observation("BUSY")
                val request=EntryReadRequest.parse(command ?: return observation("INVALID_ACTION"),
                    System.currentTimeMillis()) ?: return observation("INVALID_ACTION")
                MorningReadRun.beginDiscovered(this,listOf(request.isin),request.listBatchId,
                    mapOf(request.isin to listOf("Geld","Brief","Anzeigezeit","Hebel")),
                    request.listUploadedAt,request.requestId)
                ProductReadRequest.start(SystemClock.elapsedRealtime())
                return observation("ENTRY_READ_STARTED")
            }
            val ids=Regex("\\b[A-Z]{2}[A-Z0-9]{9}[0-9]\\b").findAll(descriptions.filterNot { it.editable }.joinToString("\n") { it.text.uppercase() })
                .map { it.value }.filter { SeriesEvidence.validIsin(it) }.distinct().take(12).toList()
            val result=observation(decision.code.ifBlank { decision.kind.name }).put("nodeCount",nodes.size).put("isins",org.json.JSONArray(ids))
            if(descriptions.none { it.editable || it.sensitive }) {
                val lines=nodes.mapNotNull { node ->
                    val bounds=Rect();node.getBoundsInScreen(bounds)
                    val value=(node.text ?: node.contentDescription)?.toString()?.trim().orEmpty()
                    if(value.isBlank() || bounds.isEmpty)null else QuoteLayout.Line(value.take(2000),bounds.left,bounds.top,bounds.right,bounds.bottom)
                }
                val readable=MorningReadPolicy.detailReadLines(descriptions,lines,observedTarget,anchoredDetail,
                    symbolProbe=canSeekSymbol(root.windowId))
                val data=ProductScreenEvidence.read(ProductScreenEvidence.PACKAGE,readable,Instant.now().toString(),false)
                result.put("draft",data.draft.take(8000))
            }
            val collected=ProductReadSession.get(SystemClock.elapsedRealtime()).draft
            if(ids.size==1 && collected.contains(ids.single()))result.put("draft",collected.take(8000))
            if(command==null || actionName=="inspect")return result
            if(MorningListDelivery.waiting || ProductReadRequest.active(SystemClock.elapsedRealtime()) || MorningReadRun.running || GoldSearchRun.running)return result.put("code","BUSY")
            val current=productRoot(false)
            val safe=current?.windowId==root.windowId && current?.packageName?.toString()==ProductScreenEvidence.PACKAGE
            current?.recycle()
            if(!safe)return result.put("code","VIEW_CHANGED")
            if(actionName=="read_page") {
                if(ids.size!=1 || descriptions.any { it.editable } || MorningReadPolicy.decide(descriptions,ids.single()).kind!=MorningReadPolicy.Kind.READ)return result.put("code","PRODUCT_IDENTITY_REQUIRED")
                ProductReadSession.clear();ProductReadRequest.start(SystemClock.elapsedRealtime())
                return result.put("code","READ_STARTED")
            }
            if(actionName !in setOf("search_gold","search_isin"))return result.put("code","INVALID_ACTION")
            val query = if(actionName=="search_gold") "Gold" else target
            val commandSession = PhoneRemote.sessionId()
            fun tap(input: Boolean = false, category: Boolean = false, product: Boolean = false): Boolean {
                val kind = if(product) "RESULT" else if(category) "CATEGORY" else if(input) "FOCUS" else "SEARCH"
                if(!remoteGestureBudget.take(commandSession,root.windowId,kind,query)) return false
                return tapRecognizedSearch(root.windowId,input,category,product,query,commandSession)
            }
            // Reuse the morning reader's keyboard dismissal before selecting a tab/result.
            if(decision.kind in setOf(MorningReadPolicy.Kind.CATEGORY,MorningReadPolicy.Kind.RESULT) && keyboardVisible()) {
                return result.put("code",if(performGlobalAction(GLOBAL_ACTION_BACK)) "KEYBOARD_HIDE_SENT" else "KEYBOARD_HIDE_FAILED")
            }
            val success=when(decision.kind) {
                MorningReadPolicy.Kind.SEARCH -> nodes[decision.index].performAction(AccessibilityNodeInfo.ACTION_CLICK)
                MorningReadPolicy.Kind.RESULT -> tap(product=true)
                MorningReadPolicy.Kind.CATEGORY -> tap(category=true)
                MorningReadPolicy.Kind.CATEGORY_SCROLL -> scrollCategories(nodes[decision.index])
                MorningReadPolicy.Kind.QUERY -> nodes[decision.index].performAction(AccessibilityNodeInfo.ACTION_SET_TEXT,android.os.Bundle().apply {
                    putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE,query)
                })
                MorningReadPolicy.Kind.FOCUS -> tap(input=true)
                MorningReadPolicy.Kind.SUBMIT -> submitSearch(nodes[decision.index])
                MorningReadPolicy.Kind.WAIT -> {
                    if(decision.code!="SEARCH_NO_PROGRESS") return result
                    tap()
                }
                MorningReadPolicy.Kind.BACK -> performGlobalAction(GLOBAL_ACTION_BACK)
                else -> return result
            }
            if(success && decision.kind==MorningReadPolicy.Kind.QUERY)
                rememberWrittenSearch(nodes[decision.index],if(actionName=="search_gold") "Gold" else target)
            lastNavigation=SystemClock.elapsedRealtime()
            if(decision.kind in setOf(MorningReadPolicy.Kind.SEARCH,MorningReadPolicy.Kind.SUBMIT))remoteSearchProgress.record(decision.index,lastNavigation)
            return result.put("code",if(success) "ACTION_ACCEPTED" else "ACTION_REJECTED")
        } finally { nodes.forEach { it.recycle() };root.recycle() }
    }

    /** Local-only fallback. No caller-supplied coordinates and no result/order taps. */
    private fun tapRecognizedSearch(expectedWindow: Int, input: Boolean = false, category: Boolean = false, productResult: Boolean = false, remoteQuery: String? = null, remoteSession: String? = null, allResults: Boolean = false, postListCaptured: Set<String>? = null): Boolean {
        fun authorized(): Boolean = PhoneRemote.active() && if(postListCaptured != null) {
            // No text entry while OCR is pending; just re-open the exact Gold
            // input that Samsung hides during the list scroll. No order/card.
            input && !category && !productResult && !allResults && remoteQuery==null &&
                MorningListDelivery.waiting && !keyboardVisible() &&
                !ProductReadRequest.active(SystemClock.elapsedRealtime()) &&
                !MorningReadRun.running && !GoldSearchRun.running &&
                postListCaptured.size in 1..10 && listImages.length() in 3..4 &&
                postListCaptured.all(SeriesEvidence::validIsin)
        } else if(remoteQuery == null) {
            ProductReadRequest.active(SystemClock.elapsedRealtime())
        } else {
            remoteSession == PhoneRemote.sessionId() &&
                (remoteQuery == "Gold" || SeriesEvidence.validIsin(remoteQuery)) &&
                !ProductReadRequest.active(SystemClock.elapsedRealtime()) &&
                !MorningReadRun.running && !GoldSearchRun.running
        }
        if(!authorized()) return false
        if(!(getSystemService(POWER_SERVICE) as PowerManager).isInteractive ||
            (getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked) return false
        // Refuse magnification and touch exploration rather than guessing transformed coordinates.
        if(magnificationController.scale != 1f ||
            (getSystemService(ACCESSIBILITY_SERVICE) as android.view.accessibility.AccessibilityManager).isTouchExplorationEnabled) return false
        val root=rootInActiveWindow ?: return false
        val live=mutableListOf<AccessibilityNodeInfo>()
        val descriptions=mutableListOf<MorningReadPolicy.Node>()
        try {
            if(root.windowId!=expectedWindow || root.packageName?.toString()!=ProductScreenEvidence.PACKAGE) return false
            navigationTree(root,live,descriptions)
            val action=if(postListCaptured != null) {
                val index=MorningReadPolicy.postCaptureGoldSearchFocusIndex(
                    descriptions,postListCaptured) ?: return false
                MorningReadPolicy.Action(MorningReadPolicy.Kind.FOCUS,index)
            } else if(remoteQuery != null) {
                if(remoteQuery == "Gold") MorningReadPolicy.discoverGold(descriptions)
                else MorningReadPolicy.ownerProductDecision(descriptions,remoteQuery,keyboardVisible())
            } else if(MorningReadRun.researchOnlyActive()) MorningReadPolicy.localResearchDecision(
                descriptions,MorningReadRun.target,keyboardVisible(),resultOpened=batchResultOpened)
                else if(MorningReadRun.running) MorningReadPolicy.detailDecision(descriptions,MorningReadRun.target,MorningReadRun.importedListRun(),keyboardVisible())
                else if(GoldSearchRun.openingProduct) MorningReadPolicy.ownerProductDecision(descriptions,GoldSearchRun.query,keyboardVisible())
                else if(GoldSearchRun.running && GoldSearchRun.searchOnlyQuery != null) MorningReadPolicy.searchLeveraged(descriptions,GoldSearchRun.query)
                else MorningReadPolicy.discoverGold(descriptions)
            val required=if(category) MorningReadPolicy.Kind.CATEGORY else if(input) MorningReadPolicy.Kind.FOCUS else MorningReadPolicy.Kind.SEARCH
            val targetIndex=if(allResults) {
                // Never permit a remote or product search to re-purpose the link.
                if(input || category || productResult || remoteQuery != null ||
                    !GoldSearchRun.running || GoldSearchRun.searchOnlyQuery != null ||
                    listImages.length()!=0) return false
                MorningReadPolicy.fullGoldResultsLink(descriptions) ?: return false
            } else if(productResult) {
                if(input || category || (remoteQuery == null && !MorningReadRun.running && !GoldSearchRun.openingProduct)) return false
                MorningReadPolicy.resultTapIndex(descriptions,remoteQuery ?: if(GoldSearchRun.openingProduct) GoldSearchRun.query else MorningReadRun.target, explicitOwnerTarget=remoteQuery != null || GoldSearchRun.openingProduct) ?: return false
            } else {
                if(action.kind!=required || (input && category)) return false
                action.index
            }
            val target=live[targetIndex]
            if(!target.isVisibleToUser || !target.isEnabled || target.isEditable!=input || target.isPassword) return false
            val verifyGoldLabel=action.code=="GOLD_GLOBAL_LAUNCHER_SEARCH" &&
                descriptions[targetIndex].text.trim().equals("Gold",true)
            val resultLabel=if(productResult || verifyGoldLabel) (target.text ?: target.contentDescription)?.toString() else null
            val bounds=Rect();target.getBoundsInScreen(bounds)
            val screen=Rect();root.getBoundsInScreen(screen)
            val point=SearchTapPolicy.center(
                SearchTapPolicy.Box(bounds.left,bounds.top,bounds.right,bounds.bottom),
                SearchTapPolicy.Box(screen.left,screen.top,screen.right,screen.bottom)) ?: return false
            if((productResult || allResults || action.code=="GOLD_GLOBAL_LAUNCHER_SEARCH") && live.indices.any { i ->
                val label=descriptions[i].text.trim().lowercase()
                label in setOf("k","v","kauf","verkauf","kaufen","verkaufen","buy","sell") &&
                    Rect().also { live[i].getBoundsInScreen(it) }.contains(point.first,point.second)
            }) return false
            val currentWindows=windows
            try {
                val app=currentWindows.singleOrNull { it.id==expectedWindow && it.isActive && it.isFocused &&
                    it.type==AccessibilityWindowInfo.TYPE_APPLICATION } ?: return false
                if(android.os.Build.VERSION.SDK_INT>=30 && app.displayId!=android.view.Display.DEFAULT_DISPLAY) return false
                if(currentWindows.any { window ->
                    val rect=Rect();window.getBoundsInScreen(rect)
                    window.id!=app.id && window.layer>=app.layer && rect.contains(point.first,point.second)
                }) return false
            } finally { currentWindows.forEach { it.recycle() } }
            if(!target.refresh()) return false
            if((productResult || verifyGoldLabel) && (target.text ?: target.contentDescription)?.toString()!=resultLabel) return false
            val refreshed=Rect();target.getBoundsInScreen(refreshed)
            if(refreshed!=bounds || !authorized()) return false
            val foreground=rootInActiveWindow
            val same=foreground?.windowId==expectedWindow && foreground?.packageName?.toString()==ProductScreenEvidence.PACKAGE
            foreground?.recycle()
            if(!same) return false
            val path=android.graphics.Path().apply { moveTo(point.first.toFloat(),point.second.toFloat()) }
            val gesture=android.accessibilityservice.GestureDescription.Builder().addStroke(
                android.accessibilityservice.GestureDescription.StrokeDescription(path,0,60)).build()
            lastNavigation=SystemClock.elapsedRealtime()
            val accepted=sendVerifiedTap(gesture,object: GestureResultCallback() {
                override fun onCompleted(gestureDescription: android.accessibilityservice.GestureDescription?) {
                    ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.SEARCH_TAP_COMPLETED)
                    if(ProductReadRequest.active(SystemClock.elapsedRealtime())) queueRead(400)
                }
                override fun onCancelled(gestureDescription: android.accessibilityservice.GestureDescription?) {
                    ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.SEARCH_TAP_CANCELLED)
                }
            })
            if(accepted) ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.SEARCH_TAP_SENT)
            return accepted
        } finally { live.forEach { it.recycle() };root.recycle() }
    }


    private fun keyboardVisible():Boolean {
        val list=windows
        return try { list.any { it.type==AccessibilityWindowInfo.TYPE_INPUT_METHOD } }
        finally { list.forEach { it.recycle() } }
    }

    /** Local capture-completeness hint only, not server-verified evidence.
     * Never infer any product identity: take only exact, already captured
     * product-only app text or two valid on-device optical row passes. */
    private fun capturedRowCoverage(image:org.json.JSONObject,visible:List<String>):Set<String> {
        if(visible.isEmpty() || visible.size>10 || visible.distinct()!=visible ||
            visible.any { !SeriesEvidence.validIsin(it) })return emptySet()
        val app=image.optJSONObject("appText")
        if(app!=null) {
            val before=app.optJSONArray("before");val after=app.optJSONArray("after")
            if(before!=null && after!=null) {
                val rows=(0 until before.length()).map { before.optString(it) }
                val other=(0 until after.length()).map { after.optString(it) }
                MorningListEndPolicy.completeAppRowCoverage(rows,other,visible)
                    .takeIf { it.isNotEmpty() }?.let { return it }
            }
        }
        // ML Kit can confirm an identity twice while misreading its contract
        // fields. Only paired complete app text may skip the last capture.
        // The OCR attachment itself is still uploaded for field reconciliation.
        return emptySet()
    }

    private fun acceptCapturedMorningImage(image:org.json.JSONObject,ids:List<String>,
                                           generation:Int,windowId:Int,cropTop:Int,at:String) {
        if(generation!=listGeneration)return
        if(!PhoneRemote.active() || !GoldSearchRun.running ||
           !ProductReadRequest.active(SystemClock.elapsedRealtime()) || keyboardVisible()) return
        // On-device OCR may finish after a WebView transition. Never attach
        // its stale rows to a newly displayed page or a different application.
        val current=productRoot(false)
        val safe=try {
            current?.windowId==windowId &&
                current.packageName?.toString()==ProductScreenEvidence.PACKAGE
        } finally { current?.recycle() }
        if(!safe) {
            lastNavigationIssue="LIST_CAPTURE_WINDOW_CHANGED"
            ProductReadRequest.cancel()
            return
        }
        // A pixel-identical reframe cannot independently prove a missing
        // tenth product. Retain the originals and submit them honestly
        // instead of wasting server OCR on a replayed footer.
        val fourthReframe=listGapReframeSent && listImages.length()==3
        val thirdReframe=listGapReframeSent && listImages.length()==2
        if((fourthReframe || thirdReframe) &&
            (0 until listImages.length()).any { i ->
                listImages.getJSONObject(i).optString("png")==image.optString("png")
            }) {
            GoldSearchRun.event("LIST_GAP_REFRAME_DUPLICATE",at)
            deliverMorningList(generation)
            return
        }
        ProductReadDiagnostics.record(when {
            image.has("appText") -> ProductReadDiagnostics.Outcome.LIST_APP_TEXT_ATTACHED
            image.has("localOcr") -> ProductReadDiagnostics.Outcome.LIST_LOCAL_OCR_ATTACHED
            else -> ProductReadDiagnostics.Outcome.LIST_SERVER_OCR_REQUIRED
        })
        listImages.put(image)
        listCropTop=cropTop
        listWindowId=windowId
        ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.LIST_IMAGE_CAPTURED)
        listFirstIds=ids;listSeenIds.addAll(ids)
        listCoveredIds.addAll(capturedRowCoverage(image,ids))
        listScrolled=false;listScrollTries=0
        resetStationaryScrollRecovery()
        saveListCheckpoint()
        if(listSeenIds.size==10 && listCoveredIds.size==10) deliverMorningList(generation)
        else if(listImages.length()>=4) {
            // The fourth safely cropped image may contain identities that
            // Samsung's incomplete WebView tree did not expose. Ask Bob to
            // verify the originals; never invent or locally confirm ten rows.
            if(listSeenIds.size==10 ||
                MorningListEndPolicy.maySubmitAtCaptureLimit(listImages.length(),listSeenIds)) {
                deliverMorningList(generation)
            } else {
                lastNavigationIssue="LIST_TOP_RESULTS_INCOMPLETE"
                ProductReadRequest.cancel()
            }
        } else GoldSearchRun.event("LIST_FIRST_CAPTURED",at)
    }

    private fun morningListAnchors(nodes:List<AccessibilityNodeInfo>,view:List<MorningReadPolicy.Node>,
                                   ids:List<String>,windowId:Int,rect:Rect,cropTop:Int):List<MorningListRegions.Anchor>? {
        if(nodes.size!=view.size)return null
        val candidates=nodes.indices.map { index ->
            val node=nodes[index];val description=view[index]
            val box=Rect();node.getBoundsInScreen(box)
            MorningListRegions.Candidate(description.text,box.top-rect.top-cropTop,box.bottom-rect.top-cropTop,
                node.windowId==windowId && node.isVisibleToUser && node.isEnabled &&
                    !description.editable && !description.containsInput && !description.sensitive && !description.password &&
                    box.left>=rect.left && box.right<=rect.right && box.width()>0)
        }
        return MorningListRegions.anchors(candidates,ids,rect.height()-cropTop)
    }

    private fun morningPositionedText(nodes:List<AccessibilityNodeInfo>,view:List<MorningReadPolicy.Node>,
                                      ids:List<String>,windowId:Int,rect:Rect,cropTop:Int):List<String>? {
        if(nodes.size!=view.size)return null
        val parts=nodes.indices.mapNotNull { index ->
            val node=nodes[index];val d=view[index];val box=Rect();node.getBoundsInScreen(box)
            if(node.windowId!=windowId || !node.isVisibleToUser || !node.isEnabled || node.childCount!=0 ||
                d.editable || d.containsInput || d.password || d.sensitive || d.text.isBlank() ||
                d.text.length>800 || box.width()<=0 || box.height()<=0 || box.left<rect.left || box.right>rect.right ||
                box.top<rect.top+cropTop || box.bottom>rect.bottom)return@mapNotNull null
            MorningListText.Positioned(index,MorningOcrLayout.Line(d.text,box.left-rect.left,
                box.top-rect.top-cropTop,box.right-rect.left,box.bottom-rect.top-cropTop))
        }
        return MorningListText.capturePositioned(view,parts,ids,fullPage=listAllResultsTappedAt>0L)
    }

    // Capture only the validated product-list window (Android 14+), after the
    // keyboard has disappeared. Never capture the full display or secure windows.
    private fun captureMorningList(root:AccessibilityNodeInfo,nodes:List<AccessibilityNodeInfo>,
                                  descriptions:List<MorningReadPolicy.Node>,action:MorningReadPolicy.Action) {
        if(listBusy || (listSeenIds.size==10 &&
            !MorningListEndPolicy.needsEdgeCapture(listImages.length(),listSeenIds,listCoveredIds))) return
        fun fail(code:String) { lastNavigationIssue=code;ProductReadRequest.cancel() }
        if(android.os.Build.VERSION.SDK_INT<34) { fail("LIST_CAPTURE_ANDROID_VERSION");return }
        if(!PhoneRemote.active() || !GoldSearchRun.running || keyboardVisible()) return
        // A semantic scroll can be accepted without moving the list. Retry
        // at most once per captured page, only when the same product anchors
        // are still at the same physical positions in the original window.
        // Never infer progress from the accepted action or bypass capture gates.
        if(listScrolled && !listScrollRecoveryUsed && !listGapReframeSent &&
            listImages.length()>0 && root.windowId==listWindowId &&
            root.packageName?.toString()==ProductScreenEvidence.PACKAGE && action.isins==listFirstIds &&
            !MorningListEndPolicy.maySubmitAtEnd(descriptions,listImages.length(),listSeenIds,action.isins,action)) {
            val frame=Rect();root.getBoundsInScreen(frame)
            val crop=listCropTop
            if(crop!=null && frame==listScrollFrame && listScrollStartedAt>0L &&
                MorningListRegions.mayRetryStationaryScroll(listScrollOriginalAnchors,
                    morningListAnchors(nodes,descriptions,action.isins,root.windowId,frame,crop),
                    action.isins,frame.height()-crop,SystemClock.elapsedRealtime()-listScrollStartedAt,
                    listScrollRecoveryUsed)) {
                listScrollRecoveryUsed=true
                listScrolled=false;listScrollTries=0
                // Fall through to the existing verified target selection;
                // no alternate gesture, no synthetic row or extra upload.
            }
        }
        // A verified footer after just two originals can hide a skipped
        // boundary row. Even if the prior scroll reported success, prefer
        // the existing one-shot short reframe over premature partial upload.
        val earlyGapReframe=root.windowId==listWindowId &&
            root.packageName?.toString()==ProductScreenEvidence.PACKAGE &&
            MorningListEndPolicy.needsEarlyGapReframe(descriptions,listImages.length(),
                listSeenIds,action.isins,action,listGapReframeAttempted)
        // One specific observed gap: two originals, first four semantic
        // rows and second five disjoint identities. The WebView may reject
        // its next advertised forward scroll before publishing a footer.
        // Only reuse the existing guarded reframe from the captured page;
        // this does not grant permission to submit at an unverified end.
        val disjointGapReframe=root.windowId==listWindowId &&
            root.packageName?.toString()==ProductScreenEvidence.PACKAGE &&
            listImages.length()==2 && action.isins==listFirstIds &&
            listImages.getJSONObject(0).has("appText") &&
            listImages.getJSONObject(1).has("localOcr") &&
            MorningListEndPolicy.needsDisjointPageReframe(descriptions,listImages.length(),
                listSeenIds,listCoveredIds,action.isins,action,listGapReframeAttempted)
        if(earlyGapReframe || disjointGapReframe) listScrolled=false
        var footerRecapture=false
        if(listImages.length()>0 && !listScrolled &&
            action.isins.all { it in listSeenIds }) {
            // After asynchronous OCR, a WebView can expose new original rows
            // without a reported scroll event. Capture those new identities
            // first instead of scrolling past them or misreporting the footer.
            // The DEGIRO WebView can leave ACTION_SCROLL_FORWARD advertised
            // even at its real footer. After three original photos, prefer one
            // bounded verified-footer recapture over scrolling the same rows.
            // This is never a click or an authorization of a product/order.
            val footerFirst=root.windowId==listWindowId &&
                (earlyGapReframe ||
                 MorningListEndPolicy.needsFooterRecapture(descriptions,listImages.length(),
                    listSeenIds,action.isins,action) ||
                 MorningListEndPolicy.needsUncoveredFooterCapture(descriptions,listImages.length(),
                    listSeenIds,listCoveredIds,action.isins,action))
            if(listImages.length()==3 && listSeenIds.size in 5..10) {
                // Report the precise refusal, without saving screen text,
                // account values or a screenshot. A fourth picture remains
                // limited to the same existing owner-started Gold list window.
                if(!footerFirst && MorningListEndPolicy.needsEdgeCapture(
                        listImages.length(),listSeenIds,listCoveredIds)) {
                    if(root.windowId!=listWindowId)
                        ProductReadDiagnostics.record(
                            ProductReadDiagnostics.Outcome.LIST_FOOTER_RECAPTURE_WINDOW_CHANGED)
                    else ProductReadDiagnostics.fourthPhotoGuard(
                        MorningListEndPolicy.uncoveredFooterGate(
                            descriptions,listImages.length(),listSeenIds,listCoveredIds,
                            action.isins,action))
                }
                ProductReadDiagnostics.record(when {
                    footerFirst -> ProductReadDiagnostics.Outcome.LIST_FOOTER_RECAPTURE_APPROVED
                    MorningListEndPolicy.hasVerifiedFooter(descriptions) ->
                        ProductReadDiagnostics.Outcome.LIST_FOOTER_RECAPTURE_GUARD_BLOCKED
                    else -> ProductReadDiagnostics.Outcome.LIST_FOOTER_RECAPTURE_NO_FOOTER
                })
            }
            // Samsung 11051: the broad ACTION_SCROLL_BACKWARD moved an entire
            // viewport. Its fourth image repeated seven already verified rows
            // while the tenth remained absent. Before the last image, move only
            // a short distance inside the SAME independently verified Gold
            // result list to expose a clipped boundary row. One attempt only.
            // Never send a gesture on an unverified window, form or launcher.
            val fourthGapReframe=footerFirst && listImages.length()==3 && !listGapReframeAttempted
            if(fourthGapReframe || (footerFirst && earlyGapReframe && !listGapReframeAttempted) ||
                (disjointGapReframe && !listGapReframeAttempted)) {
                listGapReframeAttempted=true
                val backward=nodes.indices.filter { i ->
                    val n=nodes[i];val d=descriptions[i]
                    n.isVisibleToUser && n.isEnabled && !n.isEditable && !n.isPassword &&
                        !d.containsInput && !d.sensitive &&
                        n.className?.toString()!="android.widget.HorizontalScrollView" &&
                        n.actionList.any { it.id==AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD } &&
                        action.isins.any { d.row.contains(it) }
                }
                val target=backward.filter { ancestor -> backward.none { child ->
                    var cursor=descriptions[child].parent;var steps=0;var found=false
                    while(cursor in descriptions.indices && steps++<descriptions.size) {
                        if(cursor==ancestor) { found=true;break }
                        cursor=descriptions[cursor].parent
                    }
                    child!=ancestor && found
                } }.singleOrNull()
                if(target==null) {
                    ProductReadDiagnostics.record(
                        ProductReadDiagnostics.Outcome.LIST_GAP_REFRAME_TARGET_MISSING)
                } else {
                    val frame=Rect();root.getBoundsInScreen(frame)
                    val scroller=Rect();nodes[target].getBoundsInScreen(scroller)
                    // Keep the entire drag below the search/category headers,
                    // above the bottom Markets/Portfolio nav and on the LEFT,
                    // away from DEGIRO's right-side Kaufen/Verkaufen actions.
                    val top=maxOf(scroller.top,frame.top+
                        maxOf((listCropTop ?: 0)+220,frame.height()/3))
                    val bottom=minOf(scroller.bottom,frame.bottom-220)
                    val x=frame.left+frame.width()/4
                    val distance=minOf(210,(bottom-top)/3)
                    val safe=frame.width()>400 && bottom-top>=480 &&
                        distance>=140 && x>=scroller.left+32 && x<=scroller.right-32 &&
                        root.windowId==listWindowId &&
                        root.packageName?.toString()==ProductScreenEvidence.PACKAGE
                    if(!safe) {
                        ProductReadDiagnostics.record(
                            ProductReadDiagnostics.Outcome.LIST_GAP_REFRAME_BOUNDS_REJECTED)
                    } else {
                        val center=top+(bottom-top)/2
                        val path=android.graphics.Path().apply {
                            moveTo(x.toFloat(),(center-distance/2).toFloat())
                            lineTo(x.toFloat(),(center+distance/2).toFloat())
                        }
                        val gesture=android.accessibilityservice.GestureDescription.Builder()
                            .addStroke(android.accessibilityservice.GestureDescription.StrokeDescription(
                                path,0,420)).build()
                        val generation=listGeneration
                        listBusy=true
                        val sent=dispatchGesture(gesture,object:GestureResultCallback() {
                            override fun onCompleted(gestureDescription:
                                android.accessibilityservice.GestureDescription?) {
                                if(generation!=listGeneration)return
                                listBusy=false
                                listScrolled=true
                                ProductReadDiagnostics.record(
                                    ProductReadDiagnostics.Outcome.LIST_GAP_REFRAME_COMPLETED)
                                queueRead(500)
                            }
                            override fun onCancelled(gestureDescription:
                                android.accessibilityservice.GestureDescription?) {
                                if(generation!=listGeneration)return
                                listBusy=false
                                listScrolled=false
                                ProductReadDiagnostics.record(
                                    ProductReadDiagnostics.Outcome.LIST_GAP_REFRAME_CANCELLED)
                                queueRead(500)
                            }
                        },handler)
                        if(sent) {
                            listGapReframeSent=true
                            ProductReadDiagnostics.record(
                                ProductReadDiagnostics.Outcome.LIST_GAP_REFRAME_GESTURE_SENT)
                            return
                        }
                        listBusy=false
                        ProductReadDiagnostics.record(
                            ProductReadDiagnostics.Outcome.LIST_GAP_REFRAME_REJECTED)
                    }
                }
                // If an early reframe cannot safely move, submit the existing
                // originals honestly instead of capturing the same footer.
                // The original fourth-photo path remains unchanged.
                if(earlyGapReframe) {
                    deliverMorningList(listGeneration)
                    return
                }
            }
            val candidates=if(footerFirst) emptyList() else nodes.indices.filter { i ->
                val n=nodes[i]; val d=descriptions[i]
                n.isVisibleToUser && n.isEnabled && !n.isEditable && !n.isPassword &&
                    n.className?.toString()!="android.widget.HorizontalScrollView" &&
                    n.actionList.any { it.id==AccessibilityNodeInfo.ACTION_SCROLL_FORWARD } &&
                    action.isins.any { d.row.contains(it) }
            }
            val chosen=candidates.filter { ancestor -> candidates.none { child ->
                var cursor=descriptions[child].parent;var steps=0;var found=false
                while(cursor in descriptions.indices && steps++<descriptions.size) {
                    if(cursor==ancestor) { found=true;break };cursor=descriptions[cursor].parent
                };child!=ancestor && found
            } }.singleOrNull()
            if(chosen==null) {
                if(candidates.isEmpty() && footerFirst) {
                    // Exactly one additional screenshot of the same safe, cropped
                    // list footer; never a new tap, a claimed tenth row or an order.
                    footerRecapture=true
                } else {
                    if(candidates.isEmpty() && root.windowId==listWindowId &&
                        MorningListEndPolicy.maySubmitAtEnd(descriptions,listImages.length(),
                            listSeenIds,action.isins,action)) {
                        // Only an actual, independently verified end of the
                        // list can submit fewer than ten locally seen identities.
                        deliverMorningList(listGeneration)
                    } else if(candidates.isEmpty() &&
                        MorningListEndPolicy.needsEdgeCapture(listImages.length(),
                            listSeenIds,listCoveredIds)) {
                        // Ten labels are NOT ten complete rows. Previously
                        // this branch silently delivered just three pictures
                        // despite the fourth-photo guard having failed.
                        // Never turn an unsafe capture into an upload success.
                        ProductReadDiagnostics.record(
                            ProductReadDiagnostics.Outcome.LIST_FOOTER_RECAPTURE_UNSAFE_STOP)
                        fail("LIST_FOOTER_RECAPTURE_UNSAFE")
                    } else fail(if(candidates.isEmpty()) "LIST_SCROLL_UNAVAILABLE" else "LIST_SCROLL_AMBIGUOUS")
                    return
                }
            } else {
                if(++listScrollTries>2) { fail("LIST_SCROLL_NO_PROGRESS");return }
                lastNavigation=SystemClock.elapsedRealtime()
                listScrollStartedAt=lastNavigation
                val frame=Rect();root.getBoundsInScreen(frame)
                listScrollFrame=frame
                listScrollOriginalAnchors=listCropTop?.let { crop ->
                    if(root.windowId==listWindowId) morningListAnchors(nodes,descriptions,action.isins,root.windowId,frame,crop)
                    else null
                }
                listScrolled=nodes[chosen].performAction(AccessibilityNodeInfo.ACTION_SCROLL_FORWARD)
                if(listScrolled) ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.LIST_SCROLL_SENT)
                if(!listScrolled) fail("LIST_SCROLL_REJECTED")
                return
            }
        }
        if(listImages.length()>0 && action.isins==listFirstIds && !footerRecapture &&
            !(listScrolled && (listGapReframeSent ||
                MorningListEndPolicy.needsEdgeCapture(
                    listImages.length(),listSeenIds,listCoveredIds)))) {
            if(root.windowId==listWindowId &&
                MorningListEndPolicy.maySubmitAtEnd(descriptions,listImages.length(),
                    listSeenIds,action.isins,action)) {
                // Some WebViews keep ACTION_SCROLL_FORWARD enabled even
                // after reaching the footer; inspect identities rather than
                // repeating a gesture against a motionless screen.
                deliverMorningList(listGeneration)
            } else if(++listScrollTries>4) fail("LIST_SCROLL_NO_PROGRESS")
            return
        }
        if(listImages.length()==0 && !descriptions.any { n ->
            listOf(n.text,n.description,n.row).any { value -> value.lines().any { it.trim().equals("Top Ergebnisse",true) } }
        } && !(listAllResultsTappedAt>0L && MorningReadPolicy.fullGoldResultsView(descriptions))) {
            fail("LIST_TOP_RESULTS_MISSING");return
        }
        if((listSeenIds+action.isins).size>10) { fail("LIST_TOP_RESULTS_OVERFLOW");return }
        if(listImages.length()>=4) { fail("LIST_TOP_RESULTS_INCOMPLETE");return }
        val windowId=root.windowId;val generation=listGeneration
        val rect=Rect();root.getBoundsInScreen(rect)
        val input=descriptions.indexOfFirst { it.editable }
        val cropTop=if(input>=0) {
            val search=Rect();nodes[input].getBoundsInScreen(search)
            search.top-rect.top
        } else if(listAllResultsTappedAt>0L && MorningReadPolicy.fullGoldResultsView(descriptions)) {
            // The full catalog may no longer expose an editable search bar.
            // Start at its independently verified Hebelprodukte header, never
            // at screen top where the private account balance is displayed.
            val header=descriptions.indexOfFirst {
                it.text.trim().equals("Hebelprodukte",true) ||
                    it.text.trim().equals("Alle Ergebnisse in Hebelprodukte",true)
            }
            if(header<0) { fail("LIST_CAPTURE_SEARCH_MISSING");return }
            val bounds=Rect();nodes[header].getBoundsInScreen(bounds)
            bounds.top-rect.top
        } else listCropTop ?: run { fail("LIST_CAPTURE_SEARCH_MISSING");return }
        if(rect.width()<=0 || cropTop<0 || cropTop>=rect.height()/2) { fail("LIST_CAPTURE_BOUNDS");return }
        val current=windows
        val safe=try {
            val app=current.singleOrNull { it.id==windowId && it.isActive && it.isFocused && it.type==AccessibilityWindowInfo.TYPE_APPLICATION }
            app!=null && app.displayId==android.view.Display.DEFAULT_DISPLAY && current.none {
                it.id!=windowId && it.layer>app.layer && it.type!=AccessibilityWindowInfo.TYPE_SYSTEM
            }
        } finally { current.forEach { it.recycle() } }
        if(!safe) { fail("LIST_CAPTURE_WINDOW_CHANGED");return }
        listBusy=true
        val ids=action.isins.toList();val capturedAt=Instant.now().toString()
        val textBefore=MorningListText.capture(descriptions,ids,fullPage=listAllResultsTappedAt>0L)
            ?: morningPositionedText(nodes,descriptions,ids,windowId,rect,cropTop)
        val anchorsBefore=morningListAnchors(nodes,descriptions,ids,windowId,rect,cropTop)
        takeScreenshotOfWindow(windowId,mainExecutor,object:TakeScreenshotCallback {
            override fun onFailure(errorCode:Int) {
                if(generation!=listGeneration)return
                listBusy=false;fail("LIST_CAPTURE_FAILED")
            }
            override fun onSuccess(result:ScreenshotResult) {
                val buffer=result.hardwareBuffer
                var delegatedToLocalOcr=false
                try {
                    if(generation!=listGeneration || !PhoneRemote.active() || !GoldSearchRun.running ||
                        !ProductReadRequest.active(SystemClock.elapsedRealtime()) || keyboardVisible())return
                    val live=rootInActiveWindow ?: return
                    val refs=mutableListOf<AccessibilityNodeInfo>();val view=mutableListOf<MorningReadPolicy.Node>()
                    var textAfter:List<String>?=null
                    var anchorsAfter:List<MorningListRegions.Anchor>?=null
                    val unchanged=try {
                        navigationTree(live,refs,view)
                        val currentRect=Rect();live.getBoundsInScreen(currentRect)
                        textAfter=MorningListText.capture(view,ids,fullPage=listAllResultsTappedAt>0L)
                            ?: if(currentRect==rect) morningPositionedText(refs,view,ids,windowId,rect,cropTop) else null
                        if(currentRect==rect) anchorsAfter=morningListAnchors(refs,view,ids,windowId,rect,cropTop)
                        val decision=MorningReadPolicy.captureGoldList(view,listImages.length()>0 || listAllResultsTappedAt>0L,
                            fullPage=listAllResultsTappedAt>0L)
                        live.windowId==windowId && live.packageName?.toString()==ProductScreenEvidence.PACKAGE &&
                            decision.kind==MorningReadPolicy.Kind.COLLECT && decision.isins==ids
                    } finally { refs.forEach { it.recycle() };live.recycle() }
                    if(!unchanged) { fail("LIST_CAPTURE_WINDOW_CHANGED");return }
                    val hardware=android.graphics.Bitmap.wrapHardwareBuffer(buffer,result.colorSpace) ?: error("bitmap")
                    val bitmap=try { hardware.copy(android.graphics.Bitmap.Config.ARGB_8888,false) } finally { hardware.recycle() }
                    try {
                        check(bitmap.width==rect.width() && bitmap.height==rect.height())
                        val cropped=android.graphics.Bitmap.createBitmap(bitmap,0,cropTop,bitmap.width,bitmap.height-cropTop)
                        val semantic=textBefore!=null && textAfter==textBefore
                        // Keep only a small crop copy on-device for ML Kit.
                        // The raw PNG continues through the original secured
                        // list upload for backup and possible forensic review.
                        val localBitmap=if(semantic) null else
                            runCatching { cropped.copy(android.graphics.Bitmap.Config.ARGB_8888,false) }.getOrNull()
                        val bytes=try { java.io.ByteArrayOutputStream().use { out ->
                            check(cropped.compress(android.graphics.Bitmap.CompressFormat.PNG,100,out));out.toByteArray()
                        } } finally { if(cropped!==bitmap)cropped.recycle() }
                        check(bytes.size<=1500000)
                        val image=org.json.JSONObject().put("at",capturedAt).put("png",
                            android.util.Base64.encodeToString(bytes,android.util.Base64.NO_WRAP))
                        if(semantic) image.put("appText",org.json.JSONObject()
                            .put("before",org.json.JSONArray(textBefore!!)).put("after",org.json.JSONArray(textAfter!!)))
                        if(localBitmap!=null) {
                            delegatedToLocalOcr=true
                            val stableAnchors=MorningListRegions.stable(anchorsBefore,anchorsAfter,ids,localBitmap.height)
                            MorningLocalOcr.read(localBitmap,ids,stableAnchors) { paired ->
                                try {
                                    if(paired!=null) image.put("localOcr",paired)
                                    acceptCapturedMorningImage(image,ids,generation,windowId,cropTop,capturedAt)
                                } catch(_:Exception) {
                                    if(generation==listGeneration)fail("LIST_CAPTURE_FAILED")
                                } finally {
                                    if(generation==listGeneration)listBusy=false
                                }
                            }
                        } else {
                            acceptCapturedMorningImage(image,ids,generation,windowId,cropTop,capturedAt)
                        }
                    } finally { bitmap.recycle() }
                } catch(_:Exception) { if(generation==listGeneration)fail("LIST_CAPTURE_FAILED") }
                finally {
                    buffer.close()
                    if(generation==listGeneration && !delegatedToLocalOcr)listBusy=false
                }
            }
        })
    }
    private fun checkpoint()=android.util.AtomicFile(java.io.File(filesDir,"morning-list-checkpoint.json"))
    private fun saveListCheckpoint() {
        val value=org.json.JSONObject().put("at",System.currentTimeMillis()).put("batch",listBatch)
            .put("window",listWindowId).put("crop",listCropTop).put("images",org.json.JSONArray(listImages.toString()))
            .put("seen",org.json.JSONArray(listSeenIds.toList()))
            .put("covered",org.json.JSONArray(listCoveredIds.toList()))
            .put("last",org.json.JSONArray(listFirstIds))
            .put("all",listAllResultsTappedAt>0L)
        val f=checkpoint();val stream=f.startWrite()
        try { stream.write(value.toString().toByteArray());f.finishWrite(stream) }
        catch(e:Exception) { f.failWrite(stream);throw e }
    }
    private fun restoreListCheckpoint() {
        if(!GoldSearchRun.running)return
        runCatching {
            val value=org.json.JSONObject(String(checkpoint().readFully()))
            check(System.currentTimeMillis()-value.getLong("at") in 0..120000)
            val root=productRoot(true) ?: return
            val refs=mutableListOf<AccessibilityNodeInfo>();val view=mutableListOf<MorningReadPolicy.Node>()
            try {
                check(root.packageName?.toString()==ProductScreenEvidence.PACKAGE && root.windowId==value.getInt("window"))
                navigationTree(root,refs,view)
                val decision=MorningReadPolicy.captureGoldList(view,true,fullPage=value.optBoolean("all",false))
                val last=value.getJSONArray("last");val ids=(0 until last.length()).map { last.getString(it) }
                check(decision.kind==MorningReadPolicy.Kind.COLLECT && decision.isins==ids)
                val images=value.getJSONArray("images");check(images.length() in 1..4)
                val batch=value.getString("batch");check(batch.matches(Regex("[a-f0-9]{32}")))
                val seen=value.getJSONArray("seen");val seenIds=(0 until seen.length()).map { seen.getString(it) }
                check(seenIds.size in 1..10 && seenIds.distinct()==seenIds && seenIds.all { SeriesEvidence.validIsin(it) } && seenIds.containsAll(ids))
                val crop=value.getInt("crop");check(crop>=0)
                val savedImages=(0 until images.length()).map { images.getJSONObject(it) }
                listBatch=batch;listWindowId=root.windowId;listCropTop=crop
                if(value.optBoolean("all",false) && MorningReadPolicy.fullGoldResultsView(view))
                    listAllResultsTappedAt=SystemClock.elapsedRealtime()
                savedImages.forEach { listImages.put(it) };listSeenIds.addAll(seenIds)
                // Old checkpoints counted optical identities as complete.
                // Rebuild skip eligibility from the retained app-text pairs.
                for(image in savedImages) {
                    val before=image.optJSONObject("appText")?.optJSONArray("before") ?: continue
                    val identities=(0 until before.length()).mapNotNull { index ->
                        Regex("\\b[A-Z]{2}[A-Z0-9]{9}[0-9]\\b").findAll(before.optString(index))
                            .singleOrNull()?.value
                    }
                    if(identities.size==before.length() && identities.all { it in listSeenIds })
                        listCoveredIds.addAll(capturedRowCoverage(image,identities))
                }
                listFirstIds=ids;listScrolled=false
                if(listSeenIds.size==10 &&
                    (listCoveredIds.size==10 || listImages.length()==4))
                    deliverMorningList(listGeneration)
            } finally { refs.forEach { it.recycle() };root.recycle() }
        }
    }
    /** A validated list has been captured locally. Return to the search header
     * while remote OCR is pending; DO NOT type any ISIN until ten rows are
     * confirmed by the existing server gate. Bound the scroll and window. */
    /** The UI can lag the authenticated 9/10 research receipt. Retry only
     * classification of the current DEGIRO search within the same owner-opened,
     * unlocked session. No input, gesture, order, PIN or stale-session reuse
     * occurs in this retry. A validated SEARCH/FOCUS/QUERY starts the EXISTING
     * exact-ISIN reader, whose protections are rechecked before each action. */
    private fun continueLocalGoldResearch(local:List<String>,ticket:String,
                                          attempt:Int,startedAt:Long) {
        if(!PhoneRemote.active() || PhoneRemote.sessionId()!=ticket) {
            clearLocalResearchWait()
            return
        }
        val power=getSystemService(POWER_SERVICE) as PowerManager
        val keyguard=getSystemService(KEYGUARD_SERVICE) as KeyguardManager
        if(!power.isInteractive || keyguard.isKeyguardLocked || keyguard.isDeviceLocked) {
            clearLocalResearchWait()
            PhoneRemote.stop(this,"SCREEN_LOCKED")
            return
        }
        if(GoldSearchRun.running || MorningReadRun.running || PinReadinessProbe.running ||
            ProductReadRequest.active(SystemClock.elapsedRealtime())) {
            clearLocalResearchWait()
            ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_SESSION_BLOCKED)
            PhoneRemote.stop(this,"LOCAL_RESEARCH_START_BLOCKED")
            return
        }
        val root=productRoot(false)
        // A long-running server verification can complete after the owner has
        // switched to ChatGPT. That is NOT a failed DEGIRO search. Do not use
        // any other app's accessibility tree, input or screen coordinates.
        if(root?.packageName?.toString()!=ProductScreenEvidence.PACKAGE) {
            root?.recycle()
            val elapsed=SystemClock.elapsedRealtime()-startedAt
            if(LocalResearchForegroundPolicy.mayWait(elapsed,
                    PhoneRemote.active() && PhoneRemote.sessionId()==ticket,
                    power.isInteractive && !keyguard.isKeyguardLocked &&
                        !keyguard.isDeviceLocked,brokerVisible=false)) {
                keepLocalResearchScreen(ticket)
                if(!localResearchAwaitingDegiro || localResearchWaitTicket!=ticket) {
                    localResearchAwaitingDegiro=true
                    localResearchWaitTicket=ticket
                    ProductReadDiagnostics.record(
                        ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_AWAITING_DEGIRO)
                    PhoneDiagnostics.queue(this)
                }
                handler.postDelayed({
                    continueLocalGoldResearch(local,ticket,attempt,startedAt)
                },LocalResearchForegroundPolicy.POLL_MS)
            } else {
                clearLocalResearchWait()
                ProductReadDiagnostics.record(
                    ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_DEGIRO_WAIT_EXPIRED)
                PhoneDiagnostics.queue(this)
                PhoneRemote.stop(this,"LOCAL_RESEARCH_DEGIRO_NOT_VISIBLE")
            }
            return
        }
        if(localResearchAwaitingDegiro && localResearchWaitTicket==ticket) {
            // Merely seeing DEGIRO again does not mean its Markets UI is
            // ready: it may show login or be rebuilding after resume.
            // Preserve the bounded screen lease until the exact ISIN reader
            // actually starts or the original session is stopped.
            localResearchAwaitingDegiro=false
            localResearchWaitTicket=""
            ProductReadDiagnostics.record(
                ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_DEGIRO_RETURNED)
            PhoneDiagnostics.queue(this)
        }
        val live=mutableListOf<AccessibilityNodeInfo>()
        val descriptions=mutableListOf<MorningReadPolicy.Node>()
        var returnedTowardSearch=false
        var ownerLoginVisible=false
        var goldSearchRebuilding=false
        var passiveSearchWait=false
        val window=root.windowId
        researchBrokerWindow=window
        val frame=Rect().also { root.getBoundsInScreen(it) }
        val safe=try {
            navigationTree(root,live,descriptions)
            ownerLoginVisible=LocalResearchOwnerLoginPolicy.visible(descriptions)
            if(ownerLoginVisible) false else {
            val decision=MorningReadPolicy.localResearchDecision(
                descriptions,local.first(),keyboardVisible(),resultOpened=false)
            goldSearchRebuilding=decision.kind==MorningReadPolicy.Kind.WAIT &&
                decision.code=="GOLD_SEARCH_REBUILDING"
            // A temporarily missing/ambiguous SEARCH is not a command to
            // click a guessed location. The known Gold context may resettle
            // within the original unlocked owner session, without actions.
            passiveSearchWait=decision.kind==MorningReadPolicy.Kind.WAIT &&
                decision.code in setOf("SEARCH_MISSING","SEARCH_TREE_EMPTY",
                    "SEARCH_NOT_ACTIONABLE","SEARCH_AMBIGUOUS",
                    "GOLD_SEARCH_REBUILDING","CATEGORY_RESULTS_PENDING",
                    "RESULT_MISSING")
            val ready=decision.kind in setOf(MorningReadPolicy.Kind.SEARCH,
                MorningReadPolicy.Kind.FOCUS,MorningReadPolicy.Kind.QUERY) &&
                !MorningReadPolicy.genericTurboDirectory(descriptions)
            if(!ready && attempt==8) {
                ProductReadDiagnostics.launcher(MorningReadPolicy.launcherSearchIssue(descriptions),descriptions)
            }
            if(!ready && attempt<3 && !keyboardVisible()) {
                // Version 10930 already scrolled within an exact ISIN list
                // toward the Markets search. Reuse that one read-only gesture
                // for partial local identities, without accepting them as
                // a confirmed ten-row server import or touching K/V.
                val backwards=live.indices.filter { i ->
                    val n=live[i]
                    n.isVisibleToUser && n.isEnabled && !n.isEditable &&
                        !n.isPassword &&
                        n.className?.toString()!="android.widget.HorizontalScrollView" &&
                        n.actionList.any {
                            it.id==AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD
                        }
                }.toSet()
                val index=MorningReadPolicy.quarantinedGoldReturnScrollTarget(
                    descriptions,backwards,local.toSet())
                if(index!=null) {
                    val current=productRoot(false)
                    val same=current?.windowId==root.windowId &&
                        current?.packageName?.toString()==ProductScreenEvidence.PACKAGE
                    current?.recycle()
                    if(same && PhoneRemote.active() &&
                        PhoneRemote.sessionId()==ticket &&
                        live[index].refresh() && live[index].isVisibleToUser) {
                        returnedTowardSearch=live[index].performAction(
                            AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD)
                        ProductReadDiagnostics.record(if(returnedTowardSearch)
                            ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_HEADER_SCROLL_SENT
                            else ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_HEADER_SCROLL_REJECTED)
                    }
                }
            }
            ready
            }
        } catch(_:Exception) { false }
          finally { live.forEach { it.recycle() };root.recycle() }
        if(ownerLoginVisible) {
            val elapsed=SystemClock.elapsedRealtime()-startedAt
            if(LocalResearchForegroundPolicy.mayWait(elapsed,
                    PhoneRemote.active() && PhoneRemote.sessionId()==ticket,
                    power.isInteractive && !keyguard.isKeyguardLocked &&
                        !keyguard.isDeviceLocked,brokerVisible=false)) {
                keepLocalResearchScreen(ticket)
                if(!localResearchOwnerLoginWaiting || localResearchLoginTicket!=ticket) {
                    localResearchOwnerLoginWaiting=true
                    localResearchLoginTicket=ticket
                    ProductReadDiagnostics.record(
                        ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_OWNER_LOGIN_REQUIRED)
                    PhoneDiagnostics.queue(this)
                }
                handler.postDelayed({
                    continueLocalGoldResearch(local,ticket,attempt,startedAt)
                },LocalResearchForegroundPolicy.POLL_MS)
            } else {
                clearLocalResearchWait()
                ProductReadDiagnostics.record(
                    ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_OWNER_LOGIN_EXPIRED)
                PhoneDiagnostics.queue(this)
                PhoneRemote.stop(this,"LOCAL_RESEARCH_OWNER_LOGIN_EXPIRED")
            }
            return
        }
        if(localResearchOwnerLoginWaiting && localResearchLoginTicket==ticket) {
            localResearchOwnerLoginWaiting=false
            localResearchLoginTicket=""
            ProductReadDiagnostics.record(
                ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_OWNER_LOGIN_RETURNED)
            PhoneDiagnostics.queue(this)
        }
        if(returnedTowardSearch) {
            handler.postDelayed({
                continueLocalGoldResearch(local,ticket,attempt+1,startedAt)
            },650)
            return
        }
        if(!safe && (attempt>=2 || goldSearchRebuilding) && !opticalFocusSent && opticalFocusAttempts<2 &&
            android.os.Build.VERSION.SDK_INT>=34 && !keyboardVisible()) {
            opticalFocusAttempts++
            fun current():Boolean {
                if(!PhoneRemote.active() || PhoneRemote.sessionId()!=ticket ||
                    localResearchPendingTicket!=ticket || !power.isInteractive || keyguard.isDeviceLocked ||
                    magnificationController.scale!=1f ||
                    (getSystemService(ACCESSIBILITY_SERVICE) as android.view.accessibility.AccessibilityManager).isTouchExplorationEnabled)
                    return false
                val open=windows
                val clear=try {
                    val app=open.singleOrNull { it.id==window && it.isActive && it.isFocused &&
                        it.type==AccessibilityWindowInfo.TYPE_APPLICATION && it.displayId==android.view.Display.DEFAULT_DISPLAY }
                    app!=null && open.none { it.id!=window && it.layer>=app.layer &&
                        Rect.intersects(Rect(frame.left,frame.top+frame.height()/10,frame.right,
                            frame.top+frame.height()/10+frame.height()/2),Rect().also(it::getBoundsInScreen)) }
                } finally { open.forEach { it.recycle() } }
                if(!clear)return false
                val page=rootInActiveWindow ?: return false
                val refs=mutableListOf<AccessibilityNodeInfo>()
                val view=mutableListOf<MorningReadPolicy.Node>()
                return try {
                    page.packageName?.toString()==ProductScreenEvidence.PACKAGE && page.windowId==window &&
                        Rect().also(page::getBoundsInScreen)==frame && !keyboardVisible() &&
                        run { navigationTree(page,refs,view); MorningReadPolicy.opticalFocusAllowed(view) }
                } catch(_:RuntimeException) { false }
                finally { refs.forEach { it.recycle() };page.recycle() }
            }
            GoldPreviewFocus.start(this,handler,window,frame,::current) { sent ->
                if(localResearchPendingTicket==ticket && PhoneRemote.active() && PhoneRemote.sessionId()==ticket) {
                    opticalFocusSent=sent
                    ProductReadDiagnostics.record(if(sent) ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_OPTICAL_TAP_SENT
                        else ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_OPTICAL_TAP_UNAVAILABLE)
                    handler.postDelayed({ continueLocalGoldResearch(local,ticket,attempt+1,startedAt) },650)
                }
            }
            return
        }
        if(goldSearchRebuilding) {
            // A virtualized Gold search with an isolated, global
            // "Order platzieren" launcher is not an order confirmation.
            // The EditText has not yet been independently proven, so do
            // nothing to DEGIRO while Android rebuilds it. In particular,
            // NEVER consume eight rapid search retries or type an ISIN here.
            val elapsed=SystemClock.elapsedRealtime()-startedAt
            if(LocalResearchForegroundPolicy.mayWait(elapsed,
                    PhoneRemote.active() && PhoneRemote.sessionId()==ticket,
                    power.isInteractive && !keyguard.isKeyguardLocked &&
                        !keyguard.isDeviceLocked,brokerVisible=false)) {
                keepLocalResearchScreen(ticket)
                if(!localResearchGoldRebuilding) {
                    localResearchGoldRebuilding=true
                    ProductReadDiagnostics.record(
                        ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_GOLD_SEARCH_REBUILDING)
                    PhoneDiagnostics.queue(this)
                }
                handler.postDelayed({
                    continueLocalGoldResearch(local,ticket,attempt,startedAt)
                },LocalResearchForegroundPolicy.POLL_MS)
            } else {
                clearLocalResearchWait()
                ProductReadDiagnostics.record(
                    ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_GOLD_SEARCH_WAIT_EXPIRED)
                PhoneDiagnostics.queue(this)
                PhoneRemote.stop(this,"LOCAL_RESEARCH_GOLD_SEARCH_WAIT_EXPIRED")
            }
            return
        }
        if(safe) {
            if(!PhoneRemote.active() || PhoneRemote.sessionId()!=ticket)return
            clearLocalResearchWait()
            ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_SEARCH_READY)
            MorningReadRun.beginDiscovered(this,local,researchOnly=true)
            localResearchHandoffAt=SystemClock.elapsedRealtime()
            localResearchHandoffTicket=ticket
            ProductReadRequest.start(SystemClock.elapsedRealtime())
            queueRead(120)
            PhoneDiagnostics.queue(this)
        } else if(attempt<8) {
            // These attempts count only genuine DEGIRO foreground views,
            // not time the owner spends in another app during server OCR.
            ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_SEARCH_RETRY)
            handler.postDelayed({
                continueLocalGoldResearch(local,ticket,attempt+1,startedAt)
            },500)
        } else if(LocalResearchForegroundPolicy.mayWaitForVisibleSearch(
                SystemClock.elapsedRealtime()-startedAt,
                PhoneRemote.active() && PhoneRemote.sessionId()==ticket,
                power.isInteractive && !keyguard.isKeyguardLocked &&
                    !keyguard.isDeviceLocked,brokerVisible=true,
                readOnlySearchWait=passiveSearchWait)) {
            // Eight fast snapshots are insufficient on Samsung WebView.
            // These extra polls carry no click, text, scroll, screenshot or
            // changed identity; a real protected page still fails immediately.
            ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_SEARCH_RETRY)
            handler.postDelayed({
                continueLocalGoldResearch(local,ticket,attempt+1,startedAt)
            },LocalResearchForegroundPolicy.POLL_MS)
        } else {
            ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_SEARCH_UNAVAILABLE)
            PhoneDiagnostics.queue(this)
            PhoneRemote.stop(this,"LOCAL_RESEARCH_START_BLOCKED")
        }
    }

    private fun returnToSearchWhileImporting(expectedWindow:Int, captured:Set<String>, attempt:Int) {
        if(attempt>=6 || !MorningListDelivery.waiting || !PhoneRemote.active() ||
            MorningReadRun.running || GoldSearchRun.running) return
        if(!(getSystemService(POWER_SERVICE) as PowerManager).isInteractive ||
            (getSystemService(KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked) return
        val root=productRoot(false) ?: return
        val live=mutableListOf<AccessibilityNodeInfo>()
        val descriptions=mutableListOf<MorningReadPolicy.Node>()
        try {
            if(root.windowId!=expectedWindow || root.packageName?.toString()!=ProductScreenEvidence.PACKAGE) return
            navigationTree(root,live,descriptions)
            val focusIndex=MorningReadPolicy.postCaptureGoldSearchFocusIndex(
                descriptions,captured)
            if(focusIndex!=null) {
                // The list is already captured. Samsung dismissed the input
                // during list scrolling, so re-activate it by the SAME verified
                // gesture used before capture. Do not write any ISIN until an
                // independently authenticated server decision begins reading.
                if(keyboardVisible())return
                if(!postListGestureAttempted) {
                    postListGestureAttempted=true
                    val sent=tapRecognizedSearch(expectedWindow,input=true,
                        postListCaptured=captured)
                    ProductReadDiagnostics.record(if(sent)
                        ProductReadDiagnostics.Outcome.POST_LIST_SEARCH_TAP_SENT
                        else ProductReadDiagnostics.Outcome.POST_LIST_SEARCH_TAP_REJECTED)
                    handler.postDelayed({
                        returnToSearchWhileImporting(expectedWindow,captured,attempt+1)
                    },650)
                } else if(attempt<5) {
                    // A WebView may acknowledge the gesture without opening
                    // Samsung IME. Only a bounded ACTION_CLICK / ACTION_FOCUS
                    // fallback on that same visible, classified EditText.
                    val accepted=focusSearch(live[focusIndex])
                    ProductReadDiagnostics.record(if(accepted)
                        ProductReadDiagnostics.Outcome.POST_LIST_SEARCH_FOCUS_SENT
                        else ProductReadDiagnostics.Outcome.POST_LIST_SEARCH_FOCUS_REJECTED)
                    if(accepted)handler.postDelayed({
                        returnToSearchWhileImporting(expectedWindow,captured,attempt+1)
                    },650)
                }
                return
            }
            // Do not scroll an already visible but unverified input into an
            // arbitrary launcher; the field/context must pass the policy.
            if(descriptions.any { it.editable &&
                MorningReadPolicy.isSearchInput(it.id,it.description,it.hint) }) {
                // A valid input is already visible, but Samsung has not yet
                // exposed the associated leverage context after list scroll.
                // Re-classify a few frames later rather than silently stop.
                ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.POST_LIST_SEARCH_CONTEXT_PENDING)
                if(attempt<5) handler.postDelayed({
                    returnToSearchWhileImporting(expectedWindow,captured,attempt+1)
                },650)
                return
            }
            val backward=live.indices.filter { i ->
                val n=live[i]
                n.isVisibleToUser && n.isEnabled && !n.isEditable && !n.isPassword &&
                    n.className?.toString()!="android.widget.HorizontalScrollView" &&
                    n.actionList.any { it.id==AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD }
            }.toSet()
            val index=MorningReadPolicy.listReturnScrollTarget(descriptions,backward,captured) ?: return
            val target=live[index]
            if(!target.refresh() || !target.isVisibleToUser || !target.isEnabled) return
            val current=rootInActiveWindow
            val same=current?.windowId==expectedWindow &&
                current?.packageName?.toString()==ProductScreenEvidence.PACKAGE
            current?.recycle()
            if(!same) return
            lastNavigation=SystemClock.elapsedRealtime()
            if(target.performAction(AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD)) {
                ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.LIST_RETURN_SCROLL_SENT)
                handler.postDelayed({ returnToSearchWhileImporting(expectedWindow,captured,attempt+1) },650)
            }
        } finally { live.forEach { it.recycle() };root.recycle() }
    }

    private fun deliverMorningList(generation:Int) {
        if(generation!=listGeneration)return
        // Decision-path evidence for unexpected three-image 9/10 failures.
        // Only aggregate local counts leave the phone, never ISINs or quotes.
        if(listImages.length()==3) ProductReadDiagnostics.record(when {
            listSeenIds.size==10 && listCoveredIds.size==10 ->
                ProductReadDiagnostics.Outcome.LIST_THREE_IMAGE_LOCAL_COMPLETE
            listSeenIds.size==10 ->
                ProductReadDiagnostics.Outcome.LIST_THREE_IMAGE_MISSING_ROW_COVERAGE
            listSeenIds.size in 5..9 ->
                ProductReadDiagnostics.Outcome.LIST_THREE_IMAGE_MISSING_IDENTITIES
            else -> ProductReadDiagnostics.Outcome.LIST_THREE_IMAGE_OTHER
        })
        val body=org.json.JSONObject().put("batchId",listBatch).put("sessionId",PhoneRemote.sessionId())
            .put("images",org.json.JSONArray(listImages.toString()))
            // Original observed Gold ISIN hints are retained ONLY in the
            // app-private outbox for a research-only continuation. They are
            // stripped before upload and never become a verified 10-row list.
            .put("localCandidates",org.json.JSONArray(listSeenIds.toList()))
        val captured=listSeenIds.toSet()
        val capturedWindow=listWindowId
        postListGestureAttempted=false
        inputClickAttempted=false
        inputFocusAttempted=false
        MorningListDelivery.start(this,body)
        checkpoint().delete()
        GoldSearchRun.stop(if(listSeenIds.size==10) "LIST_IMAGES_DELIVERED"
            else "LIST_IMAGES_AWAITING_SERVER_VERIFICATION",Instant.now().toString())
        ProductReadRequest.cancel();PhoneDiagnostics.queue(this)
        // Do not wait for native OCR just to scroll back up. Still require
        // the server's ten-row receipt before touching any ISIN search.
        if(capturedWindow!=null) handler.postDelayed({ returnToSearchWhileImporting(capturedWindow,captured,0) },650)
    }

    /** A focused Samsung WebView EditText does NOT necessarily bring up the
     * keyboard. The initial, window-verified search-input gesture remains the
     * first attempt. If the IME is still absent, make ONE semantic ACTION_CLICK
     * on that SAME uniquely classified product-search input, then at most ONE
     * ACTION_FOCUS fallback. Never click a wrapper, another field or a K/V
     * control. The policy must re-verify keyboard visibility before QUERY. */
    private fun focusSearch(node: AccessibilityNodeInfo): Boolean {
        if(!node.isEditable || !node.isVisibleToUser || !node.isEnabled ||
            node.isPassword || !MorningReadPolicy.isSearchInput(
                node.viewIdResourceName.orEmpty(),
                node.contentDescription?.toString().orEmpty(),
                node.hintText?.toString().orEmpty())) return false
        if(!inputClickAttempted &&
            node.actionList.any { it.id==AccessibilityNodeInfo.ACTION_CLICK }) {
            inputClickAttempted=true
            val ok=node.performAction(AccessibilityNodeInfo.ACTION_CLICK)
            ProductReadDiagnostics.record(if(ok)
                ProductReadDiagnostics.Outcome.SEARCH_INPUT_CLICK_SENT
                else ProductReadDiagnostics.Outcome.SEARCH_INPUT_CLICK_REJECTED)
            return ok
        }
        if(!inputFocusAttempted &&
            node.actionList.any { it.id==AccessibilityNodeInfo.ACTION_FOCUS }) {
            inputFocusAttempted=true
            val accepted=node.performAction(AccessibilityNodeInfo.ACTION_FOCUS)
            ProductReadDiagnostics.record(if(accepted)
                ProductReadDiagnostics.Outcome.SEARCH_FOCUS_ACCEPTED
                else ProductReadDiagnostics.Outcome.SEARCH_FOCUS_REJECTED)
            return accepted
        }
        return false
    }

    private fun submitSearch(node: AccessibilityNodeInfo): Boolean =
        android.os.Build.VERSION.SDK_INT>=30 && node.isEditable && node.isFocused &&
            node.actionList.any { it.id==AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id } &&
            node.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id)

    private fun scrollCategories(node:AccessibilityNodeInfo):Boolean {
        val right=AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_RIGHT.id
        val action=if(node.actionList.any { it.id==right }) right else AccessibilityNodeInfo.ACTION_SCROLL_FORWARD
        if(!node.isVisibleToUser || !node.isEnabled || node.isEditable || node.isPassword ||
            (action!=right && node.className?.toString()!="android.widget.HorizontalScrollView") ||
            node.actionList.none { it.id==action }) return false
        return node.performAction(action)
    }

    private fun finishNativeNavigation(code: String, message: String) {
        GoldSearchRun.stop(code,Instant.now().toString())
        ProductReadRequest.cancel()
        PhoneRemote.stop(this,"COMPLETED")
        ProductReadSession.put(ProductScreenEvidence.Result(message=message),SystemClock.elapsedRealtime())
        Toast.makeText(this,message,Toast.LENGTH_LONG).show()
        PhoneDiagnostics.queue(this)
    }

    /** Search actions use semantic nodes only, never coordinates or order buttons. */
    private fun navigateMorning(root: AccessibilityNodeInfo, gold: Boolean = false): Boolean {
        val searchOnly = gold && GoldSearchRun.searchOnlyQuery != null
        val openingProduct = gold && GoldSearchRun.openingProduct
        val productLookup = !gold || openingProduct
        val productTarget = if(openingProduct) GoldSearchRun.query else MorningReadRun.target
        if(gold && !searchOnly && !listResumeChecked) {
            listResumeChecked=true
            restoreListCheckpoint()
            if(!GoldSearchRun.running)return true
        }
        val nodes=mutableListOf<AccessibilityNodeInfo>()
        val descriptions=mutableListOf<MorningReadPolicy.Node>()
        try {
            navigationTree(root,nodes,descriptions)
            if(!gold) {
                when(productReturnTransition.poll(descriptions,root.windowId,SystemClock.elapsedRealtime())) {
                    ProductReturnTransition.State.WAITING -> return true
                    ProductReturnTransition.State.FAILED -> {
                        recordReturnFailure()
                        MorningReadRun.stop(this,"RETURN_NOT_CONFIRMED")
                        ProductReadRequest.cancel()
                        return true
                    }
                    else -> Unit
                }
            }
            if(gold && listImages.length()>0 && root.windowId!=listWindowId) {
                lastNavigationIssue="LIST_CAPTURE_WINDOW_CHANGED";ProductReadRequest.cancel();return true
            }
            if(gold && listImages.length()>0 && descriptions.none { it.editable }) {
                ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.LIST_HEADER_SCROLLED_AWAY)
                if(descriptions.none { it.selected && it.text.trim().equals("Hebelprodukte",true) })
                    ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.LIST_TAB_SELECTION_UNREPORTED)
            }
            // The Samsung Gold-search page contains only a Top Ergebnisse
            // sample. Prefer its uniquely labelled full-list link before any
            // screenshot capture. Never click the surrounding product cards or
            // the adjacent K/V actions. No server acknowledgement is invented.
            if(gold && !searchOnly && listImages.length()==0) {
                // Remember only the exact, independently verified Gold search
                // preview from THIS active owner-started read. No previous
                // session or generic GOLD text can authorize a BACK.
                if(MorningReadPolicy.fullGoldResultsLink(descriptions)!=null)
                    listGoldPreviewConfirmed=true
                // Inspect a wrong generic Turbo directory BEFORE ordinary
                // search retry logic. The old 10-second guard lost the
                // recognizer on slower Samsung WebView transitions, leaving
                // SEARCH_NO_PROGRESS while 278,459 unfiltered Turbos were shown.
                when(MorningReadPolicy.genericTurboRecovery(descriptions,
                        listGoldPreviewConfirmed || listAllResultsTappedAt>0L,
                        listGenericTurboFallback)) {
                    MorningReadPolicy.GenericTurboRecovery.RETURN_STUCK -> {
                        if(SystemClock.elapsedRealtime()-listGenericTurboBackAt<2500L)return true
                        lastNavigationIssue="LIST_GENERIC_TURBO_RETURN_STUCK"
                        GoldSearchRun.stop(lastNavigationIssue,Instant.now().toString())
                        ProductReadRequest.cancel();PhoneRemote.stop(this,lastNavigationIssue)
                        PhoneDiagnostics.queue(this)
                        return true
                    }
                    MorningReadPolicy.GenericTurboRecovery.RETURN_ONCE,
                    MorningReadPolicy.GenericTurboRecovery.RETURN_FROM_START -> {
                        // Only ONE verified Android BACK from this same live,
                        // unlocked and owner-authorized broker window.
                        val current=productRoot(false)
                        val same=current?.windowId==root.windowId &&
                            current?.packageName?.toString()==ProductScreenEvidence.PACKAGE
                        current?.recycle()
                        if(!same || !PhoneRemote.active() || !GoldSearchRun.running ||
                            !ProductReadRequest.active(SystemClock.elapsedRealtime()) ||
                            !performGlobalAction(GLOBAL_ACTION_BACK)) {
                            lastNavigationIssue="LIST_GENERIC_TURBO_RETURN_FAILED"
                            GoldSearchRun.stop(lastNavigationIssue,Instant.now().toString())
                            ProductReadRequest.cancel();PhoneRemote.stop(this,lastNavigationIssue)
                            PhoneDiagnostics.queue(this)
                            return true
                        }
                        listGenericTurboFallback=true
                        listGenericTurboBackAt=SystemClock.elapsedRealtime()
                        listAllResultsTappedAt=0L
                        automaticSearchProgress.clear()
                        navigationStability.clear()
                        clearWrittenSearch()
                        searchTapAttempted=false
                        inputTapAttempted=false
                        inputClickAttempted=false
                        inputFocusAttempted=false
                        categorySteps=0
                        lastNavigationIssue=""
                        lastNavigation=listGenericTurboBackAt
                        val code=if(listGoldPreviewConfirmed) "LIST_GENERIC_TURBO_RETURN_SENT"
                            else "LIST_GENERIC_TURBO_START_BACK_SENT"
                        GoldSearchRun.event(code,Instant.now().toString())
                        PhoneDiagnostics.queue(this)
                        return true
                    }
                    MorningReadPolicy.GenericTurboRecovery.NOT_GENERIC -> Unit
                }
                if(listGenericTurboFallback) {
                    // DEGIRO may return from its unfiltered Turbo directory to
                    // the Markets search home (not the old Gold preview).
                    // Reuse the established semantic Gold search/category route
                    // exactly ONCE, within a fixed budget and the active lease.
                    val restored=MorningReadPolicy.fullGoldResultsLink(descriptions)!=null
                    if(restored) {
                        if(keyboardVisible()) {
                            lastNavigation=SystemClock.elapsedRealtime()
                            if(!performGlobalAction(GLOBAL_ACTION_BACK)) {
                                lastNavigationIssue="KEYBOARD_HIDE_FAILED"
                                GoldSearchRun.stop(lastNavigationIssue,Instant.now().toString())
                                ProductReadRequest.cancel();PhoneRemote.stop(this,lastNavigationIssue)
                                PhoneDiagnostics.queue(this)
                            }
                            return true
                        }
                        listGenericTurboFallback=false
                        // The full-results CTA demonstrably led to the wrong
                        // global Turbo catalogue. Reuse the OLD verified Gold
                        // Top Ergebnisse scroll/capture path instead of
                        // tapping that known-bad CTA a second time.
                        // Server still requires ten full original product rows.
                        listVerifiedPreviewFallback=true
                        GoldSearchRun.event("LIST_GOLD_PREVIEW_CAPTURE_FALLBACK",Instant.now().toString())
                        PhoneDiagnostics.queue(this)
                        handler.postDelayed({ queueRead(400) },200)
                        return true
                    }
                    val age=SystemClock.elapsedRealtime()-listGenericTurboBackAt
                    if(age !in 0..16000L ||
                        !MorningReadPolicy.safeGoldSearchRecovery(descriptions)) {
                        // Allow a brief transition after BACK, but do not
                        // invent a successful list when the view is unknown.
                        if(age in 0..2500L)return true
                        lastNavigationIssue="LIST_GOLD_SEARCH_NOT_RESTORED"
                        GoldSearchRun.stop(lastNavigationIssue,Instant.now().toString())
                        ProductReadRequest.cancel(); PhoneRemote.stop(this,lastNavigationIssue)
                        PhoneDiagnostics.queue(this)
                        return true
                    }
                    // Continue into captureGoldList/discoverGold below. It can
                    // only reopen a proven search and the Hebelprodukte tab.
                } else if(listAllResultsTappedAt>0L) {
                    val age=SystemClock.elapsedRealtime()-listAllResultsTappedAt
                    if(!MorningReadPolicy.fullGoldResultsView(descriptions)) {
                        if(SystemClock.elapsedRealtime()-listAllResultsTappedAt<4000L) return true
                        lastNavigationIssue="LIST_ALL_RESULTS_NO_PROGRESS"
                        GoldSearchRun.stop(lastNavigationIssue,Instant.now().toString())
                        ProductReadRequest.cancel(); PhoneRemote.stop(this,lastNavigationIssue)
                        PhoneDiagnostics.queue(this)
                        return true
                    }
                } else if(!listVerifiedPreviewFallback) {
                    // The user-confirmed "Alle Ergebnisse in Hebelprodukte"
                    // link redirects to the generic (279k) Turbos catalogue.
                    // Do NOT touch it from Bob starten. Reuse the established
                    // Gold Top Ergebnisse read/capture/scroll path in place.
                    // It may contain fewer than ten complete rows: preserve
                    // strict server validation and report incompleteness.
                    if(!listGenericTurboFallback &&
                        MorningReadPolicy.preferGoldPreviewRead(descriptions)) {
                        listVerifiedPreviewFallback=true
                        lastNavigationIssue=""
                        GoldSearchRun.event("LIST_GOLD_PREVIEW_DIRECT",Instant.now().toString())
                        PhoneDiagnostics.queue(this)
                        handler.postDelayed({ queueRead(400) },200)
                        return true
                    } else if(!listGenericTurboFallback &&
                        MorningReadPolicy.fullGoldResultsLinkVisible(descriptions)) {
                        // The link is visible but Android did not prove a safe
                        // isolated tap target. Do NOT scrape Top Ergebnisse as
                        // though it were the full ten-product catalog.
                        lastNavigationIssue="LIST_ALL_RESULTS_LINK_UNSAFE"
                        GoldSearchRun.stop(lastNavigationIssue,Instant.now().toString())
                        ProductReadRequest.cancel()
                        PhoneRemote.stop(this,lastNavigationIssue)
                        PhoneDiagnostics.queue(this)
                        return true
                    }
                }
            }
            // A fresh run can begin on yesterday's scrolled list. Only scroll
            // backwards here; no capture is accepted before Top Ergebnisse is visible.
            if(!gold) ProductReadDiagnostics.detailHeader(descriptions)
            val detailRestore=MorningReadPolicy.detailSearchRestore(descriptions,MorningReadRun.importedListRun())
            if(!searchOnly && (detailRestore!=null || (gold && listImages.length()==0 &&
                !MorningReadPolicy.fullGoldResultsView(descriptions) &&
                descriptions.none { it.text.trim().equals("Top Ergebnisse",true) }))) {
                val seek=detailRestore ?: MorningReadPolicy.captureGoldList(descriptions,true)
                if(seek.kind==MorningReadPolicy.Kind.COLLECT) {
                    val targets=nodes.indices.filter { i ->
                        val n=nodes[i]
                        n.isVisibleToUser && n.isEnabled && !n.isEditable && !n.isPassword &&
                            n.className?.toString()!="android.widget.HorizontalScrollView" &&
                            n.actionList.any { it.id==AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD } &&
                            seek.isins.any { descriptions[i].row.contains(it) }
                    }
                    val inner=targets.filter { parent -> targets.none { child ->
                        var at=descriptions[child].parent;var steps=0;var found=false
                        while(at in descriptions.indices && steps++<descriptions.size) {
                            if(at==parent) { found=true;break };at=descriptions[at].parent
                        };child!=parent && found
                    } }.singleOrNull()
                    val failure=when {
                        inner==null -> "LIST_RESTORE_NO_TARGET"
                        ++listTopSeekSteps>4 -> "LIST_RESTORE_LIMIT"
                        !nodes[inner].performAction(AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD) -> "LIST_RESTORE_REJECTED"
                        else -> null
                    }
                    if(failure!=null) {
                        lastNavigationIssue=failure
                        if(!gold) MorningReadRun.event(this,failure)
                        ProductReadRequest.cancel()
                    } else if(!gold) ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.DETAIL_HEADER_SCROLL_SENT)
                    lastNavigation=SystemClock.elapsedRealtime()
                    return true
                }
            }
            val proposed=if(openingProduct) MorningReadPolicy.ownerProductDecision(descriptions,productTarget,keyboardVisible()) else if(searchOnly) MorningReadPolicy.searchLeveraged(descriptions,GoldSearchRun.query,searchCategoryTappedAt > 0L) else if(gold) MorningReadPolicy.captureGoldList(descriptions,listImages.length()>0 || listAllResultsTappedAt>0L,fullPage=listAllResultsTappedAt>0L)
            else if(MorningReadRun.researchOnlyActive()) MorningReadPolicy.localResearchDecision(
                descriptions,MorningReadRun.target,keyboardVisible(),resultOpened=batchResultOpened,
                seekOpenedSymbol=openedResearchResult(root.windowId))
            else MorningReadPolicy.detailDecision(descriptions,MorningReadRun.target,MorningReadRun.importedListRun(),keyboardVisible(),resultOpened=batchResultOpened) {
                symbolMemory.getString(it, null)
            }
            if(!gold && MorningReadRun.researchOnlyActive() && descriptions.any {
                it.editable && it.writtenQueryPresent && it.text==productTarget
            }) ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_ISIN_VISIBLE)
            val action=automaticSearchProgress.select(descriptions,proposed,root.windowId,SystemClock.elapsedRealtime())
            fun record(code:String) {
                if(gold) { GoldSearchRun.event(code,Instant.now().toString());PhoneDiagnostics.queue(this) }
                else MorningReadRun.event(this,code)
            }
            // Observe the same semantic target twice before navigation/read.
            // Protection blocks remain immediate; quote text is not a click key.
            if(action.kind!=MorningReadPolicy.Kind.BLOCK &&
                (action.kind!=MorningReadPolicy.Kind.WAIT || action.code=="SEARCH_NO_PROGRESS")) {
                val n=descriptions.getOrNull(action.index)
                val key=listOf(root.windowId,productTarget,action.kind,action.index,
                    n?.id,n?.text,n?.enabled,n?.selected).joinToString("|")
                if(!navigationStability.ready(key,SystemClock.elapsedRealtime())) return true
            }
            // On Samsung the category strip is ABOVE the keyboard. An
            // accessibility SCROLL_RIGHT may acknowledge without advancing the
            // WebView while the IME owns focus. Hide it first, using the same
            // guarded Android BACK as CATEGORY and COLLECT, before ANY scroll.
            if(gold && MorningReadPolicy.goldNeedsKeyboardDismissal(
                    action.kind,openingProduct) && keyboardVisible()) {
                lastNavigation=SystemClock.elapsedRealtime()
                if(!performGlobalAction(GLOBAL_ACTION_BACK)) { lastNavigationIssue="KEYBOARD_HIDE_FAILED";ProductReadRequest.cancel() }
                return true
            }
            val resultTarget=if(productLookup) MorningReadPolicy.resultTapIndex(descriptions,productTarget,explicitOwnerTarget=openingProduct) else null
            if(productLookup && action.code=="RESULT_MISSING" && resultTarget==null) {
                ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.RESULT_TARGET_MISSING)
                if(descriptions.any { !it.editable && it.row.contains(productTarget) })
                    ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.RESULT_IDENTITY_PRESENT)
                if(descriptions.any { !it.editable && Regex("(?iu)\\b(gold|xau)\\b").containsMatchIn(it.text) })
                    ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.RESULT_NAME_PRESENT)
            }
            val editingIsin=!gold && MorningReadRun.researchOnlyActive() &&
                action.kind in setOf(MorningReadPolicy.Kind.QUERY,MorningReadPolicy.Kind.FOCUS)
            if(productLookup && !editingIsin && !resultTapAttempted && resultTarget!=null) {
                resultTapAttempted=true
                val tapped=tapRecognizedSearch(root.windowId,productResult=true)
                val code=if(tapped) "RESULT_TAP_SENT" else "RESULT_TAP_REJECTED"
                record(code);lastNavigationIssue=code
                if(tapped) {
                    resultWindow=root.windowId
                    resultIsin=productTarget
                    batchResultOpened=true
                    return true
                }
            }
            when(action.kind) {
                MorningReadPolicy.Kind.BLOCK -> {
                    // Samsung can temporarily virtualize away the Gold search
                    // input just after LOCAL_RESEARCH_SEARCH_READY. Wait ONLY
                    // on a strict read-only global-launcher shape, within this
                    // original owner ticket and a fixed five-second deadline.
                    // No tap, focus, query, scroll, order or invented product
                    // identity is attempted. Other protected views BLOCK now.
                    val elapsed=SystemClock.elapsedRealtime()-localResearchHandoffAt
                    if(!gold && MorningReadRun.researchOnlyActive() &&
                        MorningReadRun.index==0 && !MorningReadRun.reading &&
                        !batchResultOpened && PhoneRemote.active() &&
                        localResearchHandoffAt>0L &&
                        localResearchHandoffTicket==PhoneRemote.sessionId() &&
                        elapsed in 0L until 5000L &&
                        action.code=="PROTECTED_ORDER_CONFIRM" &&
                        MorningReadPolicy.passiveGoldSearchRebuild(descriptions)) {
                        if(lastNavigationIssue!="LOCAL_RESEARCH_PASSIVE_SEARCH_REBUILD")
                            record("LOCAL_RESEARCH_PASSIVE_SEARCH_REBUILD")
                        lastNavigationIssue="LOCAL_RESEARCH_PASSIVE_SEARCH_REBUILD"
                        queueRead(500)
                        return true
                    }
                    if(!gold && action.code=="PROTECTED_ORDER_CONFIRM") MorningReadPolicy.detailLauncherIndex(
                        descriptions,MorningReadRun.target,symbolProbe=canSeekSymbol(root.windowId),rejected=ProductReadDiagnostics::detailGuard)
                    if(action.code=="PROTECTED_ORDER_CONFIRM") ProductReadDiagnostics.launcher(MorningReadPolicy.launcherSearchIssue(descriptions),descriptions)
                    if(gold) { lastNavigationIssue=action.code;record(action.code);GoldSearchRun.stop(action.code,Instant.now().toString()) }
                    else MorningReadRun.stop(this,action.code)
                    ProductReadRequest.cancel()
                    PhoneRemote.stop(this,action.code)
                }
                MorningReadPolicy.Kind.COLLECT -> {
                    check(gold && GoldSearchRun.running)
                    if(searchOnly) {
                        val message = if(action.code == "LEVERAGE_SEARCH_READY") "${GoldSearchRun.query} im Suchfeld bestätigt · Hebelprodukte ausgewählt."
                            else "${GoldSearchRun.query} im Suchfeld bestätigt · Hebelprodukte angetippt. DEGIRO meldet die Reiterauswahl nicht zurück."
                        if(searchCategoryTappedAt > 0L && SystemClock.elapsedRealtime()-searchCategoryTappedAt < 1000L) return true
                        finishNativeNavigation(action.code,message)
                    } else captureMorningList(root,nodes,descriptions,action)
                }
                MorningReadPolicy.Kind.READ -> {
                    if(openingProduct) {
                        finishNativeNavigation("PRODUCT_OPENED", "Produkt $productTarget geöffnet und ISIN bestätigt.")
                        return true
                    }
                    lastNavigationIssue="";MorningReadRun.reading=true; return false
                }
                MorningReadPolicy.Kind.WAIT -> {
                    if(action.code=="SEARCH_NO_PROGRESS" && !searchTapAttempted) {
                        searchTapAttempted=true
                        if(!tapRecognizedSearch(root.windowId)) ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.SEARCH_TAP_REJECTED)
                    }
                    if(lastNavigationIssue!=action.code) record(action.code)
                    lastNavigationIssue=action.code
                }
                MorningReadPolicy.Kind.BACK -> {
                    if(openingProduct) {
                        if(++nativeBackSteps>4 || !performGlobalAction(GLOBAL_ACTION_BACK)) {
                            lastNavigationIssue="SEARCH_MISSING";ProductReadRequest.cancel()
                        }
                    } else if(gold) { lastNavigationIssue="SEARCH_MISSING";ProductReadRequest.cancel() }
                    else if(++MorningReadRun.backSteps>4) finishBatchProduct("SEARCH_MISSING")
                    else performGlobalAction(GLOBAL_ACTION_BACK)
                }
                else -> {
                    // A result card can enclose K/V order controls. The only
                    // permitted product-result gesture is the independently
                    // validated isolated title from resultTapIndex above.
                    // Never fall through to ACTION_CLICK on the aggregate card,
                    // even after a gesture was already attempted this window.
                    if(productLookup && action.kind==MorningReadPolicy.Kind.RESULT) {
                        if(resultTarget==null && lastNavigationIssue!="RESULT_TARGET_UNSAFE") {
                            lastNavigationIssue="RESULT_TARGET_UNSAFE"
                            record(lastNavigationIssue)
                            ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.RESULT_TARGET_MISSING)
                        }
                        return true
                    }
                    // Hebelprodukte can lie past five preceding tabs. Allow
                    // a few more bounded, semantic right-scrolls without a
                    // guessed coordinate. Never retry indefinitely.
                    if(action.kind in setOf(MorningReadPolicy.Kind.CATEGORY,MorningReadPolicy.Kind.CATEGORY_SCROLL) && ++categorySteps>7) {
                        lastNavigationIssue="CATEGORY_NO_PROGRESS";record(lastNavigationIssue)
                        ProductReadRequest.cancel();return true
                    }
                    val current=productRoot(false, allowGoldIme = gold && !searchOnly)
                    val safe=current?.windowId==root.windowId && current?.packageName?.toString()==ProductScreenEvidence.PACKAGE
                    current?.recycle()
                    if(!safe) return true
                    val node=nodes[action.index]
                    lastNavigation=SystemClock.elapsedRealtime()
                    val success=if(action.kind==MorningReadPolicy.Kind.QUERY) {
                        val args=android.os.Bundle().apply { putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE,if(gold) GoldSearchRun.query else MorningReadRun.target) }
                        val sent=node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT,args)
                        if(!gold && MorningReadRun.researchOnlyActive()) {
                            ProductReadDiagnostics.record(if(sent) ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_ISIN_WRITE_SENT
                                else ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_ISIN_WRITE_REJECTED)
                            if(sent)queueRead(250)
                        }
                        sent
                    } else if(action.kind==MorningReadPolicy.Kind.FOCUS) {
                        if(!inputTapAttempted) {
                            inputTapAttempted=true
                            val tapped=tapRecognizedSearch(root.windowId,input=true)
                            ProductReadDiagnostics.record(if(tapped) ProductReadDiagnostics.Outcome.SEARCH_INPUT_TAP_SENT else ProductReadDiagnostics.Outcome.SEARCH_INPUT_TAP_REJECTED)
                            tapped
                        } else focusSearch(node)
                    }
                    else if(action.kind==MorningReadPolicy.Kind.SEARCH &&
                        action.code=="GOLD_GLOBAL_LAUNCHER_SEARCH" &&
                        MorningReadRun.researchOnlyActive()) {
                        // The uniquely labelled Gold search beside a global
                        // order launcher must pass the existing stricter
                        // active-window, overlays, focus and touch-exploration
                        // checks. Never use an unverified ACTION_CLICK here.
                        val tapped=tapRecognizedSearch(root.windowId)
                        ProductReadDiagnostics.record(if(tapped)
                            ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_GLOBAL_SEARCH_TAP_SENT
                            else ProductReadDiagnostics.Outcome.LOCAL_RESEARCH_GLOBAL_SEARCH_TAP_REJECTED)
                        tapped
                    }
                    else if(action.kind==MorningReadPolicy.Kind.SUBMIT) submitSearch(node)
                    else if(action.kind==MorningReadPolicy.Kind.CATEGORY_SCROLL) scrollCategories(node)
                    else if(action.kind==MorningReadPolicy.Kind.CATEGORY) tapRecognizedSearch(root.windowId,category=true)
                    else node.performAction(AccessibilityNodeInfo.ACTION_CLICK)
                    if (success && gold && !searchOnly && fullGoldRead() &&
                        action.kind in setOf(MorningReadPolicy.Kind.SEARCH, MorningReadPolicy.Kind.FOCUS,
                            MorningReadPolicy.Kind.QUERY)) goldWindow.anchor(PhoneRemote.sessionId(), root.windowId)
                    if(success) navigationStability.clear()
                    if(success && action.kind==MorningReadPolicy.Kind.RESULT) batchResultOpened=true
                    if(success && searchOnly && action.kind==MorningReadPolicy.Kind.CATEGORY) searchCategoryTappedAt=SystemClock.elapsedRealtime()
                    if(success && action.kind==MorningReadPolicy.Kind.CATEGORY) ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.CATEGORY_CLICK_SENT)
                    if(success && action.kind==MorningReadPolicy.Kind.CATEGORY_SCROLL) ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.CATEGORY_SCROLL_SENT)
                    if(success && action.kind==MorningReadPolicy.Kind.QUERY)
                        rememberWrittenSearch(node,if(gold) GoldSearchRun.query else MorningReadRun.target)
                    if(action.kind in setOf(MorningReadPolicy.Kind.SEARCH,MorningReadPolicy.Kind.SUBMIT))automaticSearchProgress.record(action.index,lastNavigation)
                    if(!success) {
                        lastNavigationIssue="NAVIGATION_REJECTED"
                        record(lastNavigationIssue)
                    }
                }
            }
            return true
        } finally { nodes.forEach { it.recycle() } }
    }
}
