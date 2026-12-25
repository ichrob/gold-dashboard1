package ch.bob.degirocompanion

import android.app.KeyguardManager
import android.content.Context
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.os.Build

/**
 * Actual Android local-state adapter for the still-disabled handset archive
 * controller. It is deliberately not a scheduler/enrollment or an owner
 * grant. A main-thread snapshot of concrete app state can hand a short-lived
 * cancellation permit to an off-main worker; no session callback or
 * PackageManager query occurs while the archive filesystem lock is held.
 *
 * Conservative first production policy: only a non-interactive, locked
 * device, no local foreground/reader/session/wait/trade activity. Foreground
 * starts invalidate the permit before their existing operation. A new
 * attempt requires a new main-thread observation, never reuse after STOP.
 */
internal class HandsetArchiveAndroidLocalState private constructor(
    private val version: Long,
    private val permit: HandsetArchiveActivityFence.Permit,
    private val power: PowerManager,
    private val keyguard: KeyguardManager
) : HandsetArchiveTransaction.LocalState {
    override fun now() = System.currentTimeMillis()
    override fun elapsed() = SystemClock.elapsedRealtime()
    // Read the actual package version via PackageManager at issuance, not a
    // configured version or a server report. A package update restarts process.
    override fun installedVersion() = version
    override fun idle(): Boolean {
        if(Looper.myLooper()==Looper.getMainLooper() ||
            !permit.valid(elapsed()) || !screenQuiet(power,keyguard)){
            permit.cancel()
            return false
        }
        return permit.valid(elapsed())
    }

    companion object {
        private fun screenQuiet(power: PowerManager,keyguard: KeyguardManager) =
            runCatching { !power.isInteractive && keyguard.isKeyguardLocked && keyguard.isDeviceLocked }
                .getOrDefault(false)

        /** Main-thread-only conservative observation shared with ordinary
         * local compaction. Never mutate/expire another subsystem's state. */
        internal fun foregroundBusy(): Boolean {
            if(Looper.myLooper()!=Looper.getMainLooper())return true
            return MorningListDelivery.waiting || PhoneRemote.archiveBlocked() ||
                MorningReadRun.running || GoldSearchRun.running || PinReadinessProbe.running ||
                ProductReadRequest.requestedBudget()!=null || BobTradeDimMode.archiveBlocked() ||
                StopLossPrefillSession.archiveBlocked() || DegiroReadOnlySession.archiveBlocked() ||
                WorkflowService.instance?.hasActiveSession()==true
        }

        /** Never call from the worker or under the list lifecycle monitor.
         * Do not call active() helpers which expire sessions or invoke callbacks. */
        @Suppress("DEPRECATION")
        fun captureIfIdle(context: Context): HandsetArchiveAndroidLocalState? {
            if(Looper.myLooper()!=Looper.getMainLooper() ||
                Thread.holdsLock(MorningListDelivery.archiveLifecycleLock)) return null
            val token=HandsetArchiveActivityFence.observe()
            val c=context.applicationContext
            // Offline debug/lab APKs cannot ever obtain an actual runtime permit.
            if(c.packageName!="ch.bob.degirocompanion.stable") return null
            if(MorningListDelivery.archiveBlocked() || foregroundBusy()) return null
            val power=c.getSystemService(PowerManager::class.java) ?: return null
            val keyguard=c.getSystemService(KeyguardManager::class.java) ?: return null
            if(!screenQuiet(power,keyguard))return null
            val version=runCatching {
                val info=c.packageManager.getPackageInfo(c.packageName,0)
                if(Build.VERSION.SDK_INT>=28)info.longVersionCode else info.versionCode.toLong()
            }.getOrDefault(0L)
            if(version<=0L || !screenQuiet(power,keyguard))return null
            val attempt=HandsetArchiveActivityFence.beginIfCurrent(token) ?: return null
            val permit=HandsetArchiveActivityFence.permit(attempt,SystemClock.elapsedRealtime()) ?: return null
            return HandsetArchiveAndroidLocalState(version,permit,power,keyguard)
        }
    }
}
