package ch.bob.degirocompanion

/** RAM only, owner-triggered, 120-second broker form draft; never an order permission. */
internal object StopLossPrefillSession {
    private var draft: StopLossPrefillDraft? = null
    private var navigationDraft:Pair<String,StopLossPrefillDraft>?=null
    internal fun archiveBlocked()=draft!=null || navigationDraft!=null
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
        HandsetArchiveActivityFence.invalidate()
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
    // Optional in-process callback, never persisted or reachable by remote intents.
    var onArmed: (() -> Unit)? = null
    var stage = StopLossPrefillPolicy.Stage.OPEN_FORM
        private set
    var status = "Kein Stop-Loss-Entwurf aktiv."
        private set

    fun arm(value: StopLossPrefillDraft, nowElapsed: Long) {
        HandsetArchiveActivityFence.invalidate()
        if(id.isEmpty()) begin(value)
        draft = value
        expiresAt = nowElapsed + 120_000L
        armedAt = nowElapsed
        stage = StopLossPrefillPolicy.Stage.OPEN_FORM
        status = "Entwurf aktiv: DEGIRO-Ordermaske prüfen; niemals Order platzieren."
        report(stage.name,"STARTED")
        onArmed?.invoke()
    }
    fun active(nowElapsed: Long): Boolean {
        if (draft == null) return false
        if (nowElapsed >= expiresAt) { finish("ZEITLIMIT"); return false }
        return true
    }
    fun current(nowElapsed: Long) = if (active(nowElapsed)) draft else null
    fun waitingForBrokerLaunch(nowElapsed: Long): Boolean =
        active(nowElapsed) && stage==StopLossPrefillPolicy.Stage.OPEN_FORM &&
        nowElapsed >= armedAt && nowElapsed - armedAt < 4_000L
    fun move(to: StopLossPrefillPolicy.Stage) {
        stage = to
        if(to==StopLossPrefillPolicy.Stage.VERIFY_FORM) verifyUntil=android.os.SystemClock.elapsedRealtime()+8000L
        report(stage.name,"ENTERED")
    }
    fun finish(code: String) {
        report(if(draft==null) "NAVIGATION" else stage.name,code)
        id=""
        navigationDraft=null
        val completed=draft
        draft = null
        expiresAt = 0L
        armedAt = 0L
        stage = StopLossPrefillPolicy.Stage.DONE
        status = when(code) {
            "VORSCHAU_SICHTBAR" -> "Ordervorschau sichtbar. Bob hat keine Order bestätigt. Bitte alle Angaben in DEGIRO prüfen."
            "VORSCHAU_NICHT_ERREICHT" -> "DEGIRO-Ordervorschau nicht nachgewiesen. Bitte den Bildschirm prüfen."
            "KEYBOARD_STILL_VISIBLE", "KEYBOARD_CONTEXT_UNVERIFIED", "KEYBOARD_HIDE_REJECTED" -> "Formular geprüft; Tastatur konnte nicht sicher ausgeblendet werden. Keine Order ausgelöst."
            "VORBEREITET" -> "Geprüft: ${completed?.isin} · ${completed?.quantity} Stück · ${completed?.stopText} EUR. Preis und Stückzahl stimmen mit dem Entwurf überein."
            "USER_STOP" -> "Stop-Loss-Vorbereitung durch Bedienung beendet; bisherige Felder manuell prüfen."
            else -> "Vorbereitung gestoppt: $code. Keine Order ausgelöst; eventuell schon ausgefüllte Felder selbst prüfen."
        }
    }
}
