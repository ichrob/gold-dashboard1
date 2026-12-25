package ch.bob.degirocompanion

import android.accessibilityservice.AccessibilityServiceInfo
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.view.accessibility.AccessibilityManager
import java.time.Instant

/**
 * Device-local package and AccessibilityManager observations for exactly three
 * known optional tools. Never binds to, controls or enables another service.
 * Stores only fixed diagnostic codes and build/timestamps in private prefs.
 */
internal object LocalToolsDiagnostics {
    data class Tool(val label: String, val pkg: String, val key: String, val purpose: String)
    data class Snapshot(
        val at: Long, val build: Long?,
        val states: Map<String, LocalToolsDiagnosticsPolicy.ToolState>
    ) {
        val complete get() = states.values.all { it.complete }
        val fingerprint get() = states.values.joinToString("|") { it.name }
    }
    data class BuildCheck(val build: Long, val at: Long, val complete: Boolean)

    val tools = listOf(
        Tool("Automate", "com.llamalab.automate", "automate",
            "Regelbasierte Abläufe in eigenen Apps. Bob übergibt keine ausführbaren Abläufe."),
        Tool("AutoInput", "com.joaomgcd.autoinput", "autoinput",
            "Externe Oberflächenbedienung. Bob sendet keine Klick- oder Eingabeaufträge."),
        Tool("Voice Access", "com.google.android.apps.accessibility.voiceaccess", "voiceaccess",
            "Persönliche Sprachbedienung durch den Nutzer. Bob erzeugt keine Sprachbefehle.")
    )

    private fun prefs(context: Context) =
        context.getSharedPreferences("bob_local_tools_diagnostics_v1", Context.MODE_PRIVATE)

    @Suppress("DEPRECATION")
    fun build(context: Context): Long? = runCatching {
        val info = context.packageManager.getPackageInfo(context.packageName, 0)
        if (Build.VERSION.SDK_INT >= 28) info.longVersionCode else info.versionCode.toLong()
    }.getOrNull()?.takeIf { it > 0 }

    fun installed(context: Context, pkg: String): Boolean? = try {
        context.packageManager.getPackageInfo(pkg, 0)
        true
    } catch (_: PackageManager.NameNotFoundException) {
        false
    } catch (_: Exception) {
        null
    }

    fun snapshot(context: Context): Snapshot {
        val enabled = runCatching {
            val manager = context.getSystemService(AccessibilityManager::class.java)
                ?: error("AccessibilityManager unavailable")
            manager.getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK)
                .mapNotNull { it.resolveInfo?.serviceInfo?.packageName }.toSet()
        }.getOrNull()
        val states = tools.associate { tool ->
            tool.key to LocalToolsDiagnosticsPolicy.toolState(
                installed(context, tool.pkg), enabled?.contains(tool.pkg))
        }
        return Snapshot(System.currentTimeMillis(), build(context), states)
    }

    /** Reuse the foreground status observation. An uncertain first check may recover;
     * never journal repeated unchanged uncertain observations or start a background task. */
    @Synchronized
    fun checkAfterUpdate(context: Context, read: Snapshot? = null) {
        runCatching {
            val store = prefs(context)
            val current = if (read != null) read.build else build(context)
            val previous = store.getLong("checked_build", 0)
                .takeIf { store.getLong("checked_at", 0) > 0 } ?: 0L
            val complete = store.getBoolean("checked_complete", false)
            if (!LocalToolsDiagnosticsPolicy.needsBuildCheck(current, previous, complete)) return
            val observed = read ?: snapshot(context)
            val verifiedBuild = observed.build ?: return
            if (verifiedBuild != current) return
            if (previous == verifiedBuild && !observed.complete) return
            store.edit().putLong("checked_build", verifiedBuild)
                .putLong("checked_at", observed.at)
                .putBoolean("checked_complete", observed.complete).apply()
            val code = when {
                !observed.complete -> LocalToolsDiagnosticsPolicy.Event.BUILD_CHECK_UNCERTAIN
                previous == verifiedBuild -> LocalToolsDiagnosticsPolicy.Event.BUILD_CHECK_RECOVERED
                previous == 0L -> LocalToolsDiagnosticsPolicy.Event.BUILD_FIRST_CHECK
                else -> LocalToolsDiagnosticsPolicy.Event.BUILD_UPDATED_CHECK
            }
            record(context, code, observed)
        }
    }

    fun lastBuildCheck(context: Context): BuildCheck? = runCatching {
        val store = prefs(context)
        val checked = store.getLong("checked_build", 0)
        val at = store.getLong("checked_at", 0)
        if (checked <= 0 || at <= 0) null
        else BuildCheck(checked, at, store.getBoolean("checked_complete", false))
    }.getOrNull()

    /** Only meaningful state changes are journalled, never each interval. */
    @Synchronized
    fun rememberState(context: Context, snapshot: Snapshot): Boolean = runCatching {
        val store = prefs(context)
        val value = snapshot.fingerprint
        if (store.getString("last_states", null) != value) {
            if (!record(context, LocalToolsDiagnosticsPolicy.Event.STATUS_CHANGED, snapshot)) return false
            store.edit().putString("last_states", value).apply()
        }
        true
    }.getOrDefault(false)

    @Synchronized
    fun record(context: Context, event: LocalToolsDiagnosticsPolicy.Event, snapshot: Snapshot? = null): Boolean =
        runCatching {
            val v = snapshot?.build ?: build(context) ?: return false
            val at = snapshot?.at ?: System.currentTimeMillis()
            val store = prefs(context)
            val next = LocalToolsDiagnosticsPolicy.appendJournal(store.getString("events", "").orEmpty(),
                LocalToolsDiagnosticsPolicy.Receipt(at, v, event))
            store.edit().putString("events", next).apply()
            true
        }.getOrDefault(false)

    fun journal(context: Context): List<LocalToolsDiagnosticsPolicy.Receipt>? = runCatching {
        LocalToolsDiagnosticsPolicy.decodeJournal(prefs(context).getString("events", "").orEmpty())
    }.getOrNull()

    fun utc(at: Long): String = if (at > 0) Instant.ofEpochMilli(at).toString() else "unbekannt"
}
