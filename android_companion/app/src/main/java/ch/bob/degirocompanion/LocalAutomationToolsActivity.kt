package ch.bob.degirocompanion

import android.accessibilityservice.AccessibilityServiceInfo
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.provider.Settings
import android.view.accessibility.AccessibilityManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/**
 * Production-device companion-tool status and owner-initiated handoffs.
 * No service permissions, no unattended actions, no automation flows, no broker
 * commands, no screenshots, no data transfer to the companion applications.
 */
class LocalAutomationToolsActivity : Activity() {
    private data class Tool(val label: String, val pkg: String, val key: String, val purpose: String)

    private val tools = listOf(
        Tool("Automate", "com.llamalab.automate", "automate",
            "Regelbasierte Abläufe in eigenen Apps. Bob übergibt keine auszuführenden Abläufe."),
        Tool("AutoInput", "com.joaomgcd.autoinput", "autoinput",
            "Externe Oberflächenbedienung. Bob sendet keine Klick- oder Eingabeaufträge."),
        Tool("Voice Access", "com.google.android.apps.accessibility.voiceaccess", "voiceaccess",
            "Persönliche Sprachbedienung durch den Nutzer. Bob erzeugt keine Sprachbefehle.")
    )
    private val statusViews = mutableMapOf<String, TextView>()
    private lateinit var note: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
        val column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(16), dp(16), dp(16))
        }
        fun label(value: String, size: Float = 16f): TextView = TextView(this).apply {
            text = value
            textSize = size
            setPadding(0, dp(8), 0, dp(4))
            column.addView(this)
        }
        fun button(value: String, action: () -> Unit) = Button(this).apply {
            text = value
            isAllCaps = false
            minHeight = dp(48)
            setOnClickListener { action() }
            column.addView(this)
        }
        label("Android-Werkzeuge", 24f).id = R.id.bob_tools_title
        for (tool in tools) {
            statusViews[tool.key] = label(tool.label + ": Status wird gelesen…").apply {
                id = when (tool.key) {
                    "automate" -> R.id.bob_tools_automate
                    "autoinput" -> R.id.bob_tools_autoinput
                    else -> R.id.bob_tools_voiceaccess
                }
            }
        }
        label("Appium: externer Entwicklerrechner · nicht lokal verifiziert").id = R.id.bob_tools_appium
        label("Aktiviert bedeutet nicht, dass ein Dienst gerade arbeitet. " +
            "Bob startet keine Abläufe, erteilt keine Rechte und übergibt keine Orderdaten.")
        note = label("")
        for (tool in tools) {
            label(tool.label, 20f)
            label(tool.purpose)
            button(tool.label + " öffnen") { openTool(tool) }
            button(tool.label + " im Play Store ansehen") {
                launch(Intent(Intent.ACTION_VIEW,
                    Uri.parse("https://play.google.com/store/apps/details?id=" + tool.pkg)),
                    "Play Store konnte nicht geöffnet werden.")
            }
        }
        button("Android-Bedienungshilfen öffnen (persönliche Einstellung)") {
            launch(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS),
                "Android-Einstellungen konnten nicht geöffnet werden.")
        }
        label("Appium", 20f)
        label("Externe lokale Gerätediagnose. Bob installiert und startet keinen Server auf dem Handy. " +
            "Der Entwickler prüft diese offene Ansicht am angeschlossenen Gerät. Keine Prüfung anderer Apps.")
        button("Appium-Dokumentation öffnen") {
            launch(Intent(Intent.ACTION_VIEW, Uri.parse("https://appium.io/docs/en/latest/")),
                "Dokumentation konnte nicht geöffnet werden.")
        }
        button("Status aktualisieren") { refreshStatus() }
        button("Zurück zu Bob") { finish() }
        setContentView(ScrollView(this).apply { addView(column) })
        refreshStatus()
    }

    override fun onResume() {
        super.onResume()
        if (::note.isInitialized) refreshStatus()
    }

    private fun installed(pkg: String): Boolean? = try {
        packageManager.getPackageInfo(pkg, 0)
        true
    } catch (_: PackageManager.NameNotFoundException) {
        false
    } catch (_: Exception) {
        null
    }

    private fun refreshStatus() {
        val enabled = runCatching {
            val manager = getSystemService(AccessibilityManager::class.java)
                ?: error("AccessibilityManager unavailable")
            manager.getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK)
                .mapNotNull { it.resolveInfo?.serviceInfo?.packageName }.toSet()
        }.getOrNull()
        for (tool in tools) {
            statusViews[tool.key]?.text = tool.label + ": " + when (installed(tool.pkg)) {
                false -> "Nicht installiert"
                null -> "Installationsstatus unbekannt"
                true -> when {
                    enabled == null -> "Installiert · Bedienungshilfe unbekannt"
                    tool.pkg in enabled -> "Installiert · Bedienungshilfe aktiviert"
                    else -> "Installiert · keine aktivierte Bedienungshilfe erkannt"
                }
            }
        }
    }

    private fun openTool(tool: Tool) {
        if (installed(tool.pkg) != true) {
            note.text = "App nicht verfügbar. Bei Bedarf persönlich im Play Store installieren."
            return
        }
        // No arbitrary component/URI/input, extras or command data. Only the
        // explicitly selected application's normal launcher, if available.
        val target = runCatching { packageManager.getLaunchIntentForPackage(tool.pkg) }.getOrNull()
        if (target == null) {
            note.text = "Keine Startoberfläche gefunden. Android-Bedienungshilfen prüfen."
            return
        }
        launch(target, "App konnte nicht geöffnet werden.")
    }

    private fun launch(intent: Intent, message: String) {
        try {
            startActivity(intent)
            note.text = ""
        } catch (_: Exception) {
            note.text = message
        }
    }
}
