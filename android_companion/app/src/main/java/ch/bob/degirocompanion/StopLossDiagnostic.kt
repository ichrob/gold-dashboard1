package ch.bob.degirocompanion

/** Fixed diagnostic categories, no raw screen text or financial data. */
internal object StopLossDiagnostic {
    fun blockCode(frame: WorkflowFrame): String = when {
        frame.app != WorkflowAppRoute.DEGIRO -> "OTHER_APP"
        frame.nodes.any { it.password } -> "PASSWORD_FIELD"
        frame.nodes.any { VerificationChallenge.detected(it.label) } -> "VERIFICATION_CHALLENGE"
        LoginDialogPolicy.modalEvidence(frame.nodes.map { it.label }.toSet()) -> "LOGIN_DIALOG_EVIDENCE"
        LocalWorkflow.protected(frame) -> "PROTECTED_LABEL_EVIDENCE"
        WorkflowExistingSession.block(frame)?.startsWith("Anmeldung") == true -> "LOGIN_LABEL_EVIDENCE"
        WorkflowExistingSession.block(frame) != null -> "ORDER_FORM_LABEL_EVIDENCE"
        else -> "NONE"
    }
    fun describe(frame: WorkflowFrame): String {
        val tabs = frame.nodes.filter { LocalWorkflow.normalize(it.label) == "portfolio" }
        return "Elemente=${frame.nodes.size}; Portfolio=${tabs.size}; bedienbar=${tabs.count { it.clickable && !it.editable }}; ausgewählt=${tabs.count { it.selected }}; Schutz=${blockCode(frame)}"
    }
    fun endCode(reason: String, code: String): String = when {
        code == "SUCCESS" -> "PRODUCT_CONFIRMED"
        reason == "Sitzung beendet" -> "TIMEOUT"
        reason == "Gestoppt: Bildschirm gesperrt" -> "SCREEN_LOCKED"
        reason == "Dienst unterbrochen" -> "SERVICE_INTERRUPTED"
        reason == "Dienst beendet" -> "SERVICE_DESTROYED"
        reason == "Neue Sitzung" -> "REPLACED"
        reason == "Zu Bob zurückgekehrt" -> "OWNER_RETURNED"
        reason == "Gestoppt" -> "USER_STOP"
        reason.startsWith("Bildschirm nicht vollständig lesbar") -> "TREE_INCOMPLETE"
        else -> code
    }
}
