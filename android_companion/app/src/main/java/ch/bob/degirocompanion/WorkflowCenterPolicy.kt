package ch.bob.degirocompanion

/** Local work-center rules. New inputs are never interpreted as commands. */
internal object WorkflowCenterPolicy {
    fun replaceValue(steps: List<WorkflowStep>, index: Int, value: String, limit: Int): List<WorkflowStep>? {
        if (index !in steps.indices || steps[index].action != WorkflowAction.WRITE ||
            !WorkflowAiPolicy.safe(value, 160)) return null
        val changed = steps.mapIndexed { i, s -> if (i == index) s.copy(value = value) else s }
        return changed.takeIf { LocalWorkflow.parse(WorkflowAiPolicy.commands(it), limit) == it }
    }
    // Routine stages are immutable references, not free-text instructions.
    fun fingerprint(app: String, commands: String): String =
        java.security.MessageDigest.getInstance("SHA-256")
            .digest((app + "\u0000" + commands).toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it.toInt() and 255) }

    fun suggestion(code: String): String = when (code) {
        "SCREEN_LOCKED" -> "Handy entsperren und Ablauf neu starten."
        "APP_CHANGED", "USER_INTERRUPTED" -> "Zur vorgesehenen App zurückkehren und den Ablauf neu starten."
        "AMBIGUOUS_TARGET" -> "Schritt bearbeiten: eindeutige Feld-ID oder Beschriftung wählen."
        "TIMEOUT", "SCREEN_UNSTABLE" -> "Erwartetes Ergebnis und Bildschirm prüfen; bei Bedarf Wartezeit anpassen."
        "ACTION_REJECTED", "PROTECTED_VIEW" -> "Ansicht und Ziel prüfen. Keine automatische Wiederholung."
        "NO_LOCAL_PLAN", "AI_UNCONFIRMED" -> "Den fehlenden Weg einmal vormachen und prüfen."
        "CONNECTION_ERROR" -> "Verbindung prüfen; danach bewusst erneut starten."
        "SERVICE_INTERRUPTED" -> "Bedienungshilfe unter Einstellungen prüfen."
        "USER_STOP" -> "Vom Besitzer beendet. Kein Reparaturversuch."
        else -> "Letzten bestätigten Schritt prüfen und bei Bedarf neu vormachen."
    }
    /** Explain the evidence without equating an accepted dispatch to success. */
    fun reportDiagnosis(reason: String, attempts: Int?, accepted: Int?, confirmed: Int, total: Int): String {
        if (total > 0 && confirmed == total) return "Alle vorgesehenen Schritte wurden am Bildschirm bestätigt."
        val code = WorkflowFailure.code(reason)
        val observation = when {
            attempts == null -> "Für diesen Lauf liegt keine vollständige Klickmessung vor."
            attempts == 0 -> "Keine Klickaktion an Android übergeben. Ziel, Ansicht oder Startvoraussetzungen prüfen."
            accepted == 0 -> "Klickaktionen angefordert, keine von Android angenommen."
            accepted != null && accepted > 0 -> "Android hat Klickaktionen angenommen; der Zielnachweis fehlt ganz oder teilweise."
            else -> "Klickversuche erfasst; Annahme nicht eindeutig dokumentiert."
        }
        return "Fehlercode: $code\n$observation\nNächster Schritt: " + suggestion(code)
    }
    // Fixed, local-only capability for the non-exported offline self-test.
    // No caller-selected app, target, result or financial action.
    const val LOCAL_CONFIRM_LABEL = "Bestätigen"
    const val LOCAL_CONFIRM_RESULT = "Übungsdialog bestätigt"
    const val LOCAL_TEST_INPUT = "Gold"
    fun localTestInputMatches(actual: String): Boolean = actual == LOCAL_TEST_INPUT
    fun localConfirmationStep() = WorkflowStep(WorkflowAction.CLICK, LOCAL_CONFIRM_LABEL,
        expected = LOCAL_CONFIRM_RESULT)

    /** Automatic app transitions are limited to observation-only, non-broker stages. */
    fun automaticStage(app: String, steps: List<WorkflowStep>): Boolean =
        app != WorkflowAppRoute.DEGIRO && LocalWorkflow.allowedApp(app) &&
            steps.isNotEmpty() && steps.all { it.action == WorkflowAction.WAIT && LocalWorkflow.safeText(it.target) }

    /** Invalidate only evidence for the exact failed route, not another recipe for the same goal. */
    fun failedRouteMatches(version: Int, verifiedAt: Long, savedApp: String, savedGoal: String,
                           savedCommands: String, failedApp: String, failedGoal: String,
                           failedSteps: List<WorkflowStep>): Boolean =
        version == 1 && verifiedAt > 0 && savedApp == failedApp && failedGoal.isNotBlank() &&
            WorkflowAiPolicy.sameGoal(savedGoal, failedGoal) && failedSteps.isNotEmpty() &&
            LocalWorkflow.parse(savedCommands, WorkflowOwnerLimits.MAX_STEPS) == failedSteps

    /** A failed observation never grants authority for a new click or write. */
    fun invalidateVerification(verifiedAt: Long, stillValid: Boolean) =
        if (stillValid) verifiedAt else 0L

    fun complete(expected: String, actual: String, stageFingerprint: String, currentFingerprint: String,
                 success: Boolean, confirmed: Int, total: Int) =
        expected.isNotBlank() && expected == actual && stageFingerprint == currentFingerprint &&
            success && total > 0 && confirmed == total
}
