package ch.bob.degirocompanion

/** RAM only, owner-triggered, 120-second broker form draft; never an order permission. */
internal object StopLossPrefillSession {
    private var draft: StopLossPrefillDraft? = null
    private var navigationDraft:Pair<String,StopLossPrefillDraft>?=null
    fun bindRead(value:StopLossPrefillDraft) {
        val run=org.json.JSONObject(requireNotNull(MorningReadRun.currentSnapshot()))
        navigationDraft=run.getString("batchId") to value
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
        draft = value
        expiresAt = nowElapsed + 120_000L
        armedAt = nowElapsed
        stage = StopLossPrefillPolicy.Stage.OPEN_FORM
        status = "Entwurf aktiv: DEGIRO-Ordermaske prüfen; niemals Order platzieren."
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
    fun move(to: StopLossPrefillPolicy.Stage) { stage = to }
    fun finish(code: String) {
        navigationDraft=null
        val completed=draft
        draft = null
        expiresAt = 0L
        armedAt = 0L
        stage = StopLossPrefillPolicy.Stage.DONE
        status = when(code) {
            "VORBEREITET" -> "Geprüft: ${completed?.isin} · ${completed?.quantity} Stück · ${completed?.stopText} EUR. Preis und Stückzahl stimmen mit dem Entwurf überein."
            "USER_STOP" -> "Stop-Loss-Vorbereitung durch Bedienung beendet; bisherige Felder manuell prüfen."
            else -> "Vorbereitung gestoppt: $code. Keine Order ausgelöst; eventuell schon ausgefüllte Felder selbst prüfen."
        }
    }
}
