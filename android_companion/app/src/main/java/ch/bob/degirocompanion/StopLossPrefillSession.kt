package ch.bob.degirocompanion

/** RAM-only broker form session. Order authorization is a separate, local, single-use step. */
internal object StopLossPrefillSession {
    private var draft: StopLossPrefillDraft? = null
    private var expiresAt = 0L
    private var armedAt = 0L
    private var submitAttempted = false
    private var noPositionLab = false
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
        submitAttempted = false
        noPositionLab = false
        stage = StopLossPrefillPolicy.Stage.OPEN_FORM
        status = "Entwurf aktiv: DEGIRO-Verkaufsmaske vorbereiten; Order erst nach erneuter Freigabe."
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
    fun move(to: StopLossPrefillPolicy.Stage) { stage = to }

    /** Form fields were re-read. No order permission yet; owner can inspect DEGIRO. */
    fun readyForOwner(nowElapsed: Long): Boolean {
        if (!active(nowElapsed) || stage != StopLossPrefillPolicy.Stage.VERIFY_QUANTITY) return false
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
            !noPositionLab && !submitAttempted && draft == value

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
        if (!active(nowElapsed) || noPositionLab || submitAttempted ||
            stage != StopLossPrefillPolicy.Stage.SUBMIT_ORDER) return false
        submitAttempted = true
        stage = StopLossPrefillPolicy.Stage.DONE
        return true
    }
    fun finish(code: String) {
        draft = null
        expiresAt = 0L
        armedAt = 0L
        submitAttempted = false
        noPositionLab = false
        stage = StopLossPrefillPolicy.Stage.DONE
        status = when(code) {
            "LAB_FELDER_GEPRUEFT" -> "LABOR erfolgreich: Stop-Loss und Stückzahl in DEGIRO eingetragen und zurückgelesen. KEINE Order gesendet. Testmaske ohne Orderplatzierung verlassen."
            "VORBEREITET" -> "Stop-Loss und Anzahl geprüft; noch kein Orderauftrag."
            "LAB_ORDER_READY_NOT_SENT" -> "LABOR-TEST bestanden: der richtige DEGIRO-Orderknopf wurde erkannt. Er wurde NICHT gedrückt; keine Order aus diesem Test."
            "ORDER_SENDUNG_UNBESTAETIGT" -> "Einmal auf Order platzieren geklickt. Ob DEGIRO die Order angenommen oder erst eine Bestätigung geöffnet hat, bitte direkt in DEGIRO prüfen."
            "ORDER_BUTTON_ABGELEHNT" -> "Orderknopf nicht ausgelöst. DEGIRO selbst prüfen; keine automatische Wiederholung."
            "USER_STOP" -> "Stop-Loss-Vorbereitung durch Bedienung beendet; bisherige Felder manuell prüfen."
            else -> "Vorgang gestoppt: $code. Keine automatische Wiederholung; DEGIRO auf einen möglicherweise offenen Auftrag prüfen."
        }
    }
}
