package ch.bob.degirocompanion

import android.os.Build
import android.view.accessibility.AccessibilityNodeInfo

/**
 * Dedicated irreversible action: one exact broker button only, after a fresh
 * local owner approval and a fresh complete broker form re-read. No retries.
 */
internal object StopLossOrderSubmitExecutor {
    fun executeOnce(target: AccessibilityNodeInfo, observedLabel: String): Boolean {
        val expectedWindowId = target.windowId
        return !BuildConfig.DEBUG && // Side-by-side lab APK NEVER places real orders.
            exactButtonLabels(observedLabel, null) &&
            target.refresh() && target.windowId == expectedWindowId &&
            target.packageName?.toString() == "nl.degiro.trader" &&
            !target.isEditable &&
            exactButtonLabels(target.text, target.contentDescription) &&
            target.isVisibleToUser && target.isEnabled && target.isClickable &&
            !target.isPassword &&
            (Build.VERSION.SDK_INT < 34 || !target.isAccessibilityDataSensitive) &&
            target.performAction(AccessibilityNodeInfo.ACTION_CLICK)
    }

    internal fun exactButtonLabels(text: CharSequence?, description: CharSequence?): Boolean {
        val labels = listOfNotNull(text, description).map { it.toString().trim() }.filter { it.isNotEmpty() }
        return labels.isNotEmpty() && labels.all { it.equals("Order platzieren", ignoreCase = true) }
    }
}
