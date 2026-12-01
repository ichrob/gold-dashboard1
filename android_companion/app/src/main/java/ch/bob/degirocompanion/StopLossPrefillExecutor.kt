package ch.bob.degirocompanion

import android.os.Build
import android.os.Bundle
import android.view.accessibility.AccessibilityNodeInfo

/**
 * The ONLY broker form actions used by the owner-started Stop-Loss helper.
 * Kept separate from the read-only product reader's audited action budget.
 * All actions fail closed; there is deliberately no submit, buy or order API.
 */
internal object StopLossPrefillExecutor {
    private const val DEGIRO = "nl.degiro.trader"
    private val valuePattern = Regex("[0-9]{1,7}(?:,[0-9]{2})?")

    // Some broker buttons expose their caption and click action on adjacent
    // levels. Only accept a direct parent tightly enclosing that caption.
    fun hasSideParent(node: AccessibilityNodeInfo): Boolean {
        val parent=node.parent ?: return false
        return try { qualifies(parent,node) } finally { parent.recycle() }
    }

    private fun qualifies(parent: AccessibilityNodeInfo,node: AccessibilityNodeInfo): Boolean {
        val childRect=android.graphics.Rect().also { node.getBoundsInScreen(it) }
        val rect=android.graphics.Rect().also { parent.getBoundsInScreen(it) }
        return parent.packageName?.toString()==DEGIRO && parent.windowId==node.windowId &&
            parent.isVisibleToUser && parent.isEnabled && parent.isClickable && !parent.isPassword &&
            (Build.VERSION.SDK_INT<34 || !parent.isAccessibilityDataSensitive) &&
            parent.childCount==1 && !childRect.isEmpty && rect.contains(childRect) &&
            rect.height()<=childRect.height()*4 && rect.width()<=childRect.width()*6 &&
            listOf(parent.text,parent.contentDescription).all {
                it.isNullOrBlank() || it.toString().trim().equals(
                    (node.text ?: node.contentDescription)?.toString()?.trim(),ignoreCase=true)
            }
    }

    fun validPreviewButton(target: AccessibilityNodeInfo, draft: StopLossPrefillDraft, stage: StopLossPrefillPolicy.Stage): Boolean =
        draft.preview && draft.buyLimit && (draft.budgetCents?.let { cap ->
            draft.quantity in 1..1_000_000 && draft.stopCents in 1L..100_000_000L &&
                draft.stopCents * draft.quantity <= cap
        } ?: (draft.quantity==1 && (draft.unitPreview || draft.stopCents in 1L..100L))) &&
            stage==StopLossPrefillPolicy.Stage.VERIFY_QUANTITY && target.refresh() &&
            target.packageName?.toString()==DEGIRO && target.isEnabled && target.isVisibleToUser &&
            target.isClickable && !target.isPassword && !target.isEditable &&
            (Build.VERSION.SDK_INT<34 || !target.isAccessibilityDataSensitive) &&
            target.text?.toString()?.trim()=="Order platzieren" &&
            target.contentDescription.let { it.isNullOrBlank() || it.toString().trim()=="Order platzieren" }

    fun execute(
        target: AccessibilityNodeInfo,
        observedLabel: String,
        decision: StopLossPrefillPolicy.Decision,
        stage: StopLossPrefillPolicy.Stage
    ): Boolean {
        if (!target.isVisibleToUser || !target.isEnabled || target.isPassword ||
            target.packageName?.toString() != DEGIRO ||
            (Build.VERSION.SDK_INT >= 34 && target.isAccessibilityDataSensitive)) return false

        return when(decision.kind) {
            StopLossPrefillPolicy.Kind.CLICK -> {
                // Explicitly allow only: detail -> VERKAUF, order type dropdown,
                // and the Stop Loss option. Never the final order button.
                val allowed = when(stage) {
                    StopLossPrefillPolicy.Stage.OPEN_FORM ->
                        (observedLabel.equals("VERKAUF", ignoreCase=true) || observedLabel.equals("KAUF", ignoreCase=true))
                    StopLossPrefillPolicy.Stage.ORDER_TYPE -> observedLabel == "Limit"
                    StopLossPrefillPolicy.Stage.CHOOSE_STOP -> observedLabel == "Stop Loss"
                    else -> false
                }
                if(!allowed) false
                else if(target.isClickable) target.performAction(AccessibilityNodeInfo.ACTION_CLICK)
                else if(stage==StopLossPrefillPolicy.Stage.OPEN_FORM) {
                    val parent=target.parent ?: return false
                    try { qualifies(parent,target) && parent.performAction(AccessibilityNodeInfo.ACTION_CLICK) }
                    finally { parent.recycle() }
                } else false
            }
            StopLossPrefillPolicy.Kind.WRITE -> {
                val writable=stage in setOf(StopLossPrefillPolicy.Stage.WRITE_STOP,
                    StopLossPrefillPolicy.Stage.WRITE_QUANTITY) &&
                target.isEditable && valuePattern.matches(decision.text)
                if(!writable)return false
                if(!target.isFocused) target.performAction(AccessibilityNodeInfo.ACTION_FOCUS)
                if(!target.refresh() || !target.isEditable || !target.isVisibleToUser || !target.isEnabled ||
                    target.isPassword || target.packageName?.toString()!=DEGIRO ||
                    (Build.VERSION.SDK_INT>=34 && target.isAccessibilityDataSensitive))return false
                target.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, Bundle().apply {
                    putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE,
                        decision.text)
                })
            }
            else -> false
        }
    }
}
