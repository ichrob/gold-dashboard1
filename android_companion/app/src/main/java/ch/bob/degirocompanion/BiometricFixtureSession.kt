package ch.bob.degirocompanion

import android.app.KeyguardManager
import android.content.Context
import android.content.pm.PackageManager
import android.os.Handler
import android.os.SystemClock
import android.view.accessibility.AccessibilityNodeInfo

/** No arbitrary app/target/gesture: one owned, same-signature test screen. */
internal class BiometricFixtureSession(
    private val service: WorkflowService,
    private val handler: Handler,
    private val permit: BiometricFixturePermit,
    private val completed: (String) -> Unit
) : Runnable {
    private var ended = false
    private var seenWindow: Int? = null
    private var clicks = 0
    private var accepted = false

    fun start() {
        if (!record("RUNNING")) { finish("REPORT_WRITE_FAILED"); return }
        handler.postDelayed(this, 200)
    }
    fun abort() = finish("STOPPED")
    private fun record(outcome: String): Boolean =
        service.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString("runId", permit.id).putString("state", outcome)
            .putInt("clicks", clicks).putBoolean("biometricVerified", true)
            .putBoolean("destinationVerified", outcome == "PASSED")
            .putLong("at", System.currentTimeMillis()).commit()
    private fun finish(outcome: String) {
        if (ended) return
        ended = true
        handler.removeCallbacks(this)
        val stored = record(outcome)
        completed(if (stored) outcome else "REPORT_WRITE_FAILED")
    }
    private fun nodes(root: AccessibilityNodeInfo, label: String) =
        root.findAccessibilityNodeInfosByText(label).filter {
            it.packageName?.toString() == BiometricFixturePermit.PACKAGE &&
                it.isVisibleToUser && it.text?.toString() == label
        }
    private fun trusted() = isTrustedFixture(service)
    private fun unlocked() = !(service.getSystemService(Context.KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked
    override fun run() {
        if (ended) return
        if (!permit.fresh(SystemClock.elapsedRealtime()) || !trusted() || !unlocked() ||
            BobSecurityV25Store.practiceLocked(service) ||
            !WorkflowSecuritySettings.permitsExecution(WorkflowSecuritySettings.load(service))) {
            finish("AUTH_OR_SCOPE_EXPIRED"); return
        }
        try {
            val root = service.rootInActiveWindow
            if (root == null || root.packageName?.toString() != BiometricFixturePermit.PACKAGE) {
                if (seenWindow != null) { finish("WINDOW_CHANGED"); return }
                handler.postDelayed(this, 200); return
            }
            val window = root.windowId
            if (seenWindow != null && seenWindow != window) { finish("WINDOW_CHANGED"); return }
            val marker = nodes(root, permit.marker)
            if (marker.size != 1) {
                if (seenWindow != null) { finish("FIXTURE_CHANGED"); return }
                handler.postDelayed(this, 200); return
            }
            seenWindow = window
            val destination = nodes(root, permit.destination)
            val candidates = nodes(root, BiometricFixturePermit.BUTTON)
            if (clicks != 0) {
                if (accepted && destination.size == 1 && candidates.size == 1 && !candidates.single().isEnabled)
                    finish("PASSED")
                else handler.postDelayed(this, 200)
                return
            }
            if (destination.isNotEmpty() || candidates.size != 1) { finish("AMBIGUOUS_OR_STALE"); return }
            // Re-read immediately before the only permitted click; never use coordinates or fallback gestures.
            val fresh = service.rootInActiveWindow
            if (fresh == null || fresh.packageName?.toString() != BiometricFixturePermit.PACKAGE ||
                fresh.windowId != window || nodes(fresh, permit.marker).size != 1 ||
                nodes(fresh, permit.destination).isNotEmpty()) { finish("WINDOW_CHANGED"); return }
            val button = nodes(fresh, BiometricFixturePermit.BUTTON).singleOrNull()
            if (button == null || !button.refresh() || button.windowId != window ||
                button.packageName?.toString() != BiometricFixturePermit.PACKAGE ||
                button.text?.toString() != BiometricFixturePermit.BUTTON || !button.isVisibleToUser ||
                !button.isEnabled || !button.isClickable || button.isEditable || button.isPassword ||
                button.className?.toString() != "android.widget.Button" ||
                !unlocked() || !permit.claimClick(SystemClock.elapsedRealtime(), BiometricFixturePermit.PACKAGE, trusted(), true)) {
                finish("TARGET_NOT_AUTHORIZED"); return
            }
            clicks = 1 // reserve before dispatch; no retry even if Android rejects it
            accepted = button.performAction(AccessibilityNodeInfo.ACTION_CLICK)
            if (!accepted) { finish("CLICK_REJECTED"); return }
            handler.postDelayed(this, 200)
        } catch (_: RuntimeException) { finish("FIXTURE_ERROR") }
    }

    companion object {
        const val PREFS = "biometric_cross_app_fixture_v1"
        fun isTrustedFixture(context: Context): Boolean = runCatching {
            context.packageManager.checkSignatures(context.packageName, BiometricFixturePermit.PACKAGE) ==
                PackageManager.SIGNATURE_MATCH
        }.getOrDefault(false)
    }
}
