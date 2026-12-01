package ch.bob.degirocompanion

import android.app.ActivityManager
import android.content.Context
import android.os.BatteryManager
import android.os.StatFs

/** On-demand snapshot. No polling, new permissions, network request or server storage. */
internal object WorkflowToolResources {
    fun summary(c: Context): String {
        fun mib(bytes: Long) = "${bytes / (1024L*1024L)} MiB"
        val memory = runCatching {
            val am = c.getSystemService(ActivityManager::class.java) ?: error("no memory")
            ActivityManager.MemoryInfo().also { am.getMemoryInfo(it) }
        }.getOrNull()
        val heap = Runtime.getRuntime()
        val storage = runCatching { StatFs(c.filesDir.absolutePath).availableBytes }.getOrNull()
        val battery = runCatching {
            c.getSystemService(BatteryManager::class.java)?.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
        }.getOrNull()?.takeIf { it in 0..100 }
        val limits = WorkflowOwnerSettings.load(c)
        return listOf(
            "Geräte-RAM frei: " + (memory?.let { mib(it.availMem) + " / " + mib(it.totalMem) } ?: "nicht verfügbar"),
            "Android meldet Speicherdruck: " + (memory?.let { if (it.lowMemory) "ja" else "nein" } ?: "unbekannt"),
            "Java-Heap Bob: " + mib(heap.totalMemory()-heap.freeMemory()) + " / " + mib(heap.maxMemory()) + " (kein Gesamt-RAM)",
            "Freier Gerätespeicher: " + (storage?.let(::mib) ?: "nicht verfügbar"),
            "Akku: " + (battery?.let { "$it %" } ?: "nicht verfügbar"),
            "Grenzen: ${limits.maxSteps} Schritte · ${limits.sessionMinutes} min · ${limits.stepTimeoutSeconds} s je Schritt",
            "Nur Momentaufnahme. Keine Aussage über Render-RAM; keine automatische Änderung der Grenzwerte."
        ).joinToString("\n")
    }
}
