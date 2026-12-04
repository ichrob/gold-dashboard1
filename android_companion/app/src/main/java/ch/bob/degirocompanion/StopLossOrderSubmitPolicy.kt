package ch.bob.degirocompanion

import java.util.Locale

/**
 * One-shot, owner-approved broker action. This policy cannot give approval:
 * only the non-exported Android Activity can authorize the matching RAM draft.
 * Never accept an arbitrary remote command, coordinate tap, or confirmation page.
 */
internal object StopLossOrderSubmitPolicy {
    private fun norm(value: String) =
        value.trim().lowercase(Locale.GERMAN).replace(Regex("\\s+"), " ")

    fun decide(
        frame: StopLossPrefillPolicy.Frame,
        draft: StopLossPrefillDraft
    ): StopLossPrefillPolicy.Decision {
        fun block(code: String) = StopLossPrefillPolicy.Decision(StopLossPrefillPolicy.Kind.BLOCK, code = code)

        if(draft.buyLimit || draft.preview || draft.unitPreview || !SeriesEvidence.validIsin(draft.isin))
            return block("KEIN_GEPRUEFTER_VERKAUFSENTWURF")
        // Both fields must still match after the owner switched from Bob to
        // DEGIRO. The prefill policy also verifies SELL, ISIN, stop type,
        // field geometry, protected surfaces, and the broker package.
        val verifiedStop = StopLossPrefillPolicy.decide(StopLossPrefillPolicy.Stage.VERIFY_STOP, frame, draft)
        if (verifiedStop.kind != StopLossPrefillPolicy.Kind.ADVANCE ||
            verifiedStop.next != StopLossPrefillPolicy.Stage.WRITE_QUANTITY)
            return block("ORDER_STOP_NICHT_VERIFIZIERT")
        val verifiedQuantity = StopLossPrefillPolicy.decide(StopLossPrefillPolicy.Stage.VERIFY_QUANTITY, frame, draft)
        if (verifiedQuantity.kind != StopLossPrefillPolicy.Kind.DONE)
            return block("ORDER_STUECKZAHL_NICHT_VERIFIZIERT")

        // Never act on a summary / second confirmation screen; those
        // require the owner to review any new broker-specific information.
        val buttons = frame.nodes.indices.filter {
            norm(frame.nodes[it].label) == "order platzieren" &&
                frame.nodes[it].clickable && !frame.nodes[it].password
        }
        if (frame.nodes.any { norm(it.label) in setOf(
                "order bestätigen", "confirm order", "orderübersicht",
                "orderzusammenfassung", "orderdetails") })
            return block("ORDER_BESTAETIGUNG_MANUELL")
        val unique = buttons.singleOrNull() ?: return block("ORDER_BUTTON_UNEINDEUTIG")
        if (frame.nodes.count { norm(it.label) == "order platzieren" } != 1)
            return block("ORDER_BUTTON_MEHRFACH")
        return StopLossPrefillPolicy.Decision(StopLossPrefillPolicy.Kind.CLICK, unique, next = StopLossPrefillPolicy.Stage.DONE)
    }
}
