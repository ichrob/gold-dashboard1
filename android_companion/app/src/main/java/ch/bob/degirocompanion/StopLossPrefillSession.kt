package ch.bob.degirocompanion

/** RAM-only broker form session. Order authorization is a separate, local, single-use step. */
internal object StopLossPrefillSession {
    private var draft: StopLossPrefillDraft? = null
    private var navigationDraft:Pair<String,StopLossPrefillDraft>?=null
    var onReport: ((org.json.JSONObject)->Unit)? = null
    private var id=""
    private var buy=false
    private var click="NONE"
    private val trace=mutableListOf<String>()
    private fun append(phase:String,code:String) {
        val entry="$phase/$code"
        if(trace.lastOrNull()==entry)return
        if(trace.size==40)trace.removeAt(1)
        trace.add(entry)
    }
    fun checkpoint(code:String) {
        if(id.isNotEmpty())append(stage.name,code)
    }
    var previewKeyboardDismissed=false
        private set
    fun markPreviewKeyboardDismissed() { previewKeyboardDismissed=true }
    private var verifyUntil=0L
    private fun begin(value:StopLossPrefillDraft) {
        trace.clear()
        previewKeyboardDismissed=false
        id=java.util.UUID.randomUUID().toString()
        buy=value.buyLimit
        click="NONE"
        verifyUntil=0L
    }
    fun report(phase:String,code:String) {
        if(id.isEmpty()) return
        append(phase,code)
        onReport?.invoke(org.json.JSONObject().put("id",id).put("at",java.time.Instant.now().toString())
            .put("side",if(buy) "BUY" else "SELL").put("stage",phase).put("code",code).put("click",click)
            .put("trace",org.json.JSONArray(trace)))
    }
    fun sideClick(result:String) { click=result;report(stage.name,result) }
    fun waitingForForm(now:Long)=stage==StopLossPrefillPolicy.Stage.VERIFY_FORM && now<verifyUntil
    fun bindRead(value:StopLossPrefillDraft) {
        val run=org.json.JSONObject(requireNotNull(MorningReadRun.currentSnapshot()))
        navigationDraft=run.getString("batchId") to value
        begin(value)
        if(value.budgetCents!=null) append("NAVIGATION",if(value.preview) "BUDGET_PREVIEW_MODE" else "BUDGET_FORM_MODE")
        report("NAVIGATION","STARTED")
    }
    fun takeRead(batch:String?,isin:String):StopLossPrefillDraft? {
        val pending=navigationDraft ?: return null
        navigationDraft=null
        return pending.second.takeIf { pending.first==batch && it.isin==isin &&
            System.currentTimeMillis()-it.preparedAtMs in 0L..300000L }
    }
    private var expiresAt = 0L
    private var armedAt = 0L
    private var heldSale = false
    private var submitAttempted = false
    private var noPositionLab = false
    // Optional in-process callback, never persisted or reachable by remote intents.
    var onArmed: (() -> Unit)? = null
    var stage = StopLossPrefillPolicy.Stage.OPEN_FORM
        private set
    var status = "Kein Stop-Loss-Entwurf aktiv."
        private set

    fun arm(value: StopLossPrefillDraft, nowElapsed: Long) = start(value, nowElapsed, false)
    fun armHeldSale(value: StopLossPrefillDraft, nowElapsed: Long) {
        require(!value.buyLimit && !value.preview && !value.unitPreview && SeriesEvidence.validIsin(value.isin))
        start(value, nowElapsed, true)
    }
    private fun start(value: StopLossPrefillDraft, nowElapsed: Long, supervised: Boolean) {
        heldSale = supervised
        if(id.isEmpty()) begin(value)
        draft = value
        expiresAt = nowElapsed + 120_000L
        armedAt = nowElapsed
        submitAttempted = false
        noPositionLab = false
        stage = StopLossPrefillPolicy.Stage.OPEN_FORM
        status = "Entwurf aktiv: DEGIRO-Ordermaske prüfen; niemals Order platzieren."
        report(stage.name,"STARTED")
        onArmed?.invoke()
    }
    /** Debug APK only. A fictitious position never authorizes any order action. */
    fun armNoPositionLab(value: StopLossPrefillDraft, nowElapsed: Long): Boolean {
        if (!BuildConfig.DEBUG) return false
        arm(value, nowElapsed)
        noPositionLab = true
        status = "LABOR ohne Position: nur DEGIRO-Felder testen, niemals Order senden."
        return true
    }
    fun active(nowElapsed: Long): Boolean {
        if (draft == null) return false
        // Defence in depth: a synthetic test may never reach the submit stage.
        if (noPositionLab && stage == StopLossPrefillPolicy.Stage.SUBMIT_ORDER) {
            finish("LABOR_ORDER_GESPERRT"); return false
        }
        if (noPositionLab && !BuildConfig.DEBUG) {
            finish("LABOR_IN_RELEASE_GESPERRT"); return false
        }
        if (nowElapsed >= expiresAt) { finish("ZEITLIMIT"); return false }
        return true
    }
    fun current(nowElapsed: Long) = if (active(nowElapsed)) draft else null
    fun waitingForBrokerLaunch(nowElapsed: Long): Boolean =
        active(nowElapsed) && stage in setOf(StopLossPrefillPolicy.Stage.OPEN_FORM,
            StopLossPrefillPolicy.Stage.SUBMIT_ORDER) &&
        nowElapsed >= armedAt && nowElapsed - armedAt < 4_000L
    fun move(to: StopLossPrefillPolicy.Stage) {
        stage = to
        if(to==StopLossPrefillPolicy.Stage.VERIFY_FORM) verifyUntil=android.os.SystemClock.elapsedRealtime()+8000L
        report(stage.name,"ENTERED")
    }

    /** Form fields were re-read. No order permission yet; owner can inspect DEGIRO. */
    fun readyForOwner(nowElapsed: Long): Boolean {
        if (!active(nowElapsed) || stage != StopLossPrefillPolicy.Stage.VERIFY_QUANTITY) return false
        if (!heldSale && !noPositionLab) return false
        if (noPositionLab) {
            finish("LAB_FELDER_GEPRUEFT")
            return true
        }
        stage = StopLossPrefillPolicy.Stage.WAIT_OWNER
        status = "Stop-Loss und Anzahl geprüft. In Bob Handy diese EINE Verkaufsorder separat freigeben."
        return true
    }

    /** Approval must come from the non-exported local Activity, never from network. */
    fun canAuthorize(value: StopLossPrefillDraft, nowElapsed: Long): Boolean =
        active(nowElapsed) && stage == StopLossPrefillPolicy.Stage.WAIT_OWNER &&
            heldSale && !noPositionLab && !submitAttempted && draft == value

    fun authorizeSubmission(value: StopLossPrefillDraft, nowElapsed: Long): Boolean {
        if (!canAuthorize(value, nowElapsed)) return false
        stage = StopLossPrefillPolicy.Stage.SUBMIT_ORDER
        armedAt = nowElapsed
        status = "Einmaliger Orderauftrag freigegeben. DEGIRO-Felder werden erneut geprüft."
        onArmed?.invoke()
        return true
    }

    /** Consumed BEFORE the irreversible click. A delayed callback cannot replay it. */
    fun takeSubmissionAttempt(nowElapsed: Long): Boolean {
        if (!active(nowElapsed) || !heldSale || noPositionLab || submitAttempted ||
            stage != StopLossPrefillPolicy.Stage.SUBMIT_ORDER) return false
        submitAttempted = true
        stage = StopLossPrefillPolicy.Stage.DONE
        return true
    }
    fun finish(code: String) {
        report(if(draft==null) "NAVIGATION" else stage.name,code)
        id=""
        navigationDraft=null
        heldSale=false
        val completed=draft
        draft = null
        expiresAt = 0L
        armedAt = 0L
        submitAttempted = false
        noPositionLab = false
        stage = StopLossPrefillPolicy.Stage.DONE
        status = when(code) {
            "VORSCHAU_SICHTBAR" -> "Ordervorschau sichtbar. Bob hat keine Order bestätigt. Bitte alle Angaben in DEGIRO prüfen."
            "VORSCHAU_NICHT_ERREICHT" -> "DEGIRO-Ordervorschau nicht nachgewiesen. Bitte den Bildschirm prüfen."
            "KEYBOARD_STILL_VISIBLE", "KEYBOARD_CONTEXT_UNVERIFIED", "KEYBOARD_HIDE_REJECTED" -> "Formular geprüft; Tastatur konnte nicht sicher ausgeblendet werden. Keine Order ausgelöst."
            "VORBEREITET" -> "Geprüft: ${completed?.isin} · ${completed?.quantity} Stück · ${completed?.stopText} EUR. Preis und Stückzahl stimmen mit dem Entwurf überein."
            "LAB_FELDER_GEPRUEFT" -> "LABOR erfolgreich: Stop-Loss und Stückzahl in DEGIRO eingetragen und zurückgelesen. KEINE Order gesendet. Testmaske ohne Orderplatzierung verlassen."
            "LAB_ORDER_READY_NOT_SENT" -> "LABOR-TEST bestanden: der richtige DEGIRO-Orderknopf wurde erkannt. Er wurde NICHT gedrückt; keine Order aus diesem Test."
            "ORDER_SENDUNG_UNBESTAETIGT" -> "Einmal auf Order platzieren geklickt. Ob DEGIRO die Order angenommen oder erst eine Bestätigung geöffnet hat, bitte direkt in DEGIRO prüfen."
            "ORDER_BUTTON_ABGELEHNT" -> "Orderknopf nicht ausgelöst. DEGIRO selbst prüfen; keine automatische Wiederholung."
            "USER_STOP" -> "Stop-Loss-Vorbereitung durch Bedienung beendet; bisherige Felder manuell prüfen."
            else -> "Vorgang gestoppt: $code. Keine automatische Wiederholung; DEGIRO auf einen möglicherweise offenen Auftrag prüfen."
        }
    }
}
