package ch.bob.degirocompanion

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.graphics.Rect
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.provider.Settings
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import ch.bob.degirocompanion.LocalToolsDiagnosticsPolicy.Event
import ch.bob.degirocompanion.LocalToolsDiagnosticsPolicy.SurfaceState

/**
 * Local production-device diagnostics of this Activity's OWN view hierarchy.
 * No AccessibilityService, screenshot, cross-app window, simulated touch,
 * broker commands, permission changes, remote control or background work.
 */
class LocalAutomationToolsActivity : Activity() {
    companion object {
        // Fixed controls on this single Bob-owned screen. No external windows inspected.
        internal val actionIds = listOf(
            R.id.bob_tools_refresh, R.id.bob_tools_probe, R.id.bob_tools_report, R.id.bob_tools_share,
            R.id.bob_tools_workshop,
            R.id.bob_tools_automate_open, R.id.bob_tools_automate_store,
            R.id.bob_tools_autoinput_open, R.id.bob_tools_autoinput_store,
            R.id.bob_tools_voiceaccess_open, R.id.bob_tools_voiceaccess_store,
            R.id.bob_tools_accessibility, R.id.bob_tools_appium_docs, R.id.bob_tools_back
        )
    }
    private val tools = LocalToolsDiagnostics.tools
    private val statusViews = mutableMapOf<String, TextView>()
    private lateinit var column: LinearLayout
    private lateinit var note: TextView
    private lateinit var checkView: TextView
    private lateinit var probeView: TextView
    private lateinit var updateView: TextView
    private lateinit var observationView: TextView
    private lateinit var workshopView: TextView
    private var workshopResult: LocalWorkshopPolicy.Result? = null
    private var workshopPersisted = false
    private var workshopLastElapsed: Long? = null
    private var observation: LocalToolsDiagnostics.Snapshot? = null
    private var surface: Surface? = null
    private var lastLoggedSurface = SurfaceState.PENDING
    private var probeCount = 0
    private var lastProbeAt = 0L
    private var logHealthy = true
    private var resumed = false
    private val handler = Handler(Looper.getMainLooper())

    private data class Surface(
        val state: SurfaceState, val count: Int, val clickable: Int,
        val visibleClickable: Int, val unlabelledClickable: Int,
        val uniqueMarkers: Int, val totalMarkers: Int, val validActions: Int, val probeDeclared: Boolean,
        val at: Long
    )

    private val poll = object : Runnable {
        override fun run() {
            if (!resumed) return
            refreshStatus()
            maybeRunWorkshop()
            if (resumed) handler.postDelayed(this, LocalToolsDiagnosticsPolicy.POLL_MS)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
        column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(16), dp(16), dp(16), dp(16))
        }
        fun label(value: String, size: Float = 16f): TextView = TextView(this).apply {
            text = value
            textSize = size
            setPadding(0, dp(8), 0, dp(4))
            column.addView(this)
        }
        fun button(controlId: Int, value: String, action: () -> Unit) = Button(this).apply {
            id = controlId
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
        label("Appium: optionaler externer Entwicklerrechner · nicht lokal verifiziert").id = R.id.bob_tools_appium
        label("Lokale Diagnose", 20f)
        observationView = label("Gerätestatus: noch nicht gelesen")
        updateView = label("Build-Erstprüfung: ausstehend")
        checkView = label("Oberfläche: ausstehend").apply { id = R.id.bob_tools_selfcheck }
        probeView = label("Bedienprobe: noch kein Ereignis in dieser Ansicht").apply { id = R.id.bob_tools_probe_status }
        note = label("Nur Bobs eigene Diagnoseansicht. Status bedeutet nicht, dass fremde Dienste arbeiten. " +
            "Keine Fremd-App-Abläufe, Rechtevergabe oder Orderdaten.")
        button(R.id.bob_tools_refresh, "Status aktualisieren") { refreshStatus() }
        button(R.id.bob_tools_probe, "Bob-Bedienprobe auslösen") { receiveProbe() }
        button(R.id.bob_tools_report, "Diagnosebericht anzeigen") {
            refreshStatus()
            AlertDialog.Builder(this).setTitle("Lokaler Bericht für Bob Owner und Entwickler")
                .setMessage(report()).setPositiveButton("Schliessen", null).show()
        }
        button(R.id.bob_tools_share, "Diagnosebericht bewusst teilen") {
            refreshStatus()
            val handoff = Intent(Intent.ACTION_SEND).apply {
                type = "text/plain"
                putExtra(Intent.EXTRA_TEXT, report())
            }
            try {
                startActivity(Intent.createChooser(handoff, "Diagnoseziel persönlich auswählen"))
            } catch (_: Exception) {
                note.text = "Bericht konnte nicht geteilt werden."
                record(Event.REPORT_FAILED)
            }
        }
        workshopView = label("Lokale Testwerkstatt: ausstehend")
        button(R.id.bob_tools_workshop, "Bob-Testwerkstatt prüfen") {
            refreshStatus()
            maybeRunWorkshop(manual = true)
            AlertDialog.Builder(this).setTitle("Bob-Testwerkstatt")
                .setMessage(workshopReport()).setPositiveButton("Schliessen", null).show()
        }
        label("Installierte Werkzeuge", 20f)
        for (tool in tools) {
            label(tool.label, 20f)
            label(tool.purpose)
            val (openId, storeId) = when (tool.key) {
                "automate" -> R.id.bob_tools_automate_open to R.id.bob_tools_automate_store
                "autoinput" -> R.id.bob_tools_autoinput_open to R.id.bob_tools_autoinput_store
                else -> R.id.bob_tools_voiceaccess_open to R.id.bob_tools_voiceaccess_store
            }
            button(openId, tool.label + " öffnen") { openTool(tool) }
            button(storeId, tool.label + " im Play Store ansehen") {
                launch(Intent(Intent.ACTION_VIEW,
                    Uri.parse("https://play.google.com/store/apps/details?id=" + tool.pkg)),
                    "Play Store konnte nicht geöffnet werden.")
            }
        }
        button(R.id.bob_tools_accessibility, "Android-Bedienungshilfen öffnen (persönliche Einstellung)") {
            launch(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS),
                "Android-Einstellungen konnten nicht geöffnet werden.")
        }
        label("Appium", 20f)
        label("Externe Gerätediagnose bleibt optional. Die obige Lokaldiagnose benötigt für die " +
            "Bob-eigene Ansicht keinen Rechner. Appium- oder Fremd-App-Funktion wird damit nicht bescheinigt.")
        button(R.id.bob_tools_appium_docs, "Appium-Dokumentation öffnen") {
            launch(Intent(Intent.ACTION_VIEW, Uri.parse("https://appium.io/docs/en/latest/")),
                "Dokumentation konnte nicht geöffnet werden.")
        }
        button(R.id.bob_tools_back, "Zurück zu Bob") { finish() }
        setContentView(ScrollView(this).apply { addView(column) })
    }

    override fun onResume() {
        super.onResume()
        resumed = true
        refreshStatus()
        // The first actual hierarchy check must wait for attachment.
        column.post { if (resumed) { scanOwnContent(); maybeRunWorkshop() } }
        handler.removeCallbacks(poll)
        handler.postDelayed(poll, LocalToolsDiagnosticsPolicy.POLL_MS)
    }

    override fun onPause() {
        resumed = false
        handler.removeCallbacks(poll)
        super.onPause()
    }

    override fun onDestroy() {
        resumed = false
        handler.removeCallbacks(poll)
        super.onDestroy()
    }

    private fun refreshStatus() {
        if (!resumed) return
        val read = LocalToolsDiagnostics.snapshot(this)
        observation = read
        LocalToolsDiagnostics.checkAfterUpdate(this, read)
        for (tool in tools) {
            val state = read.states[tool.key] ?: LocalToolsDiagnosticsPolicy.ToolState.INSTALL_UNKNOWN
            statusViews[tool.key]?.text = tool.label + ": " + state.display
        }
        if (!LocalToolsDiagnostics.rememberState(this, read)) logHealthy = false
        observationView.text = "Status dieser Ansicht: " + LocalToolsDiagnostics.utc(read.at) +
            " · Build " + (read.build?.toString() ?: "unbekannt") +
            (if (read.complete) " · alle Statusfelder gelesen" else " · mindestens ein Status unbekannt")
        val check = LocalToolsDiagnostics.lastBuildCheck(this)
        updateView.text = when {
            read.build == null || check == null || check.build != read.build ->
                "Build-Erstprüfung: ausstehend / nicht nachgewiesen"
            else -> "Build-Erstprüfung: " + LocalToolsDiagnostics.utc(check.at) +
                " · " + (if (check.complete) "Status gelesen" else "Status unvollständig")
        }
        scanOwnContent()
    }

    /** Inspect only the private root created by this Activity, never another window. */
    private fun scanOwnContent() {
        if (!resumed || !column.isAttachedToWindow) return
        val ids = listOf(R.id.bob_tools_title, R.id.bob_tools_automate, R.id.bob_tools_autoinput,
            R.id.bob_tools_voiceaccess, R.id.bob_tools_appium, R.id.bob_tools_selfcheck,
            R.id.bob_tools_probe_status) + actionIds
        val markers = ids.associateWith { 0 }.toMutableMap()
        var count = 0
        var clickable = 0
        var visibleClickable = 0
        var unlabelledClickable = 0
        var validActions = 0
        var probeDeclared = false
        var truncated = false
        fun walk(view: View, depth: Int) {
            if (count >= LocalToolsDiagnosticsPolicy.MAX_VIEWS || depth > LocalToolsDiagnosticsPolicy.MAX_DEPTH) {
                truncated = true
                return
            }
            count++
            if (view.id in markers) markers[view.id] = markers.getValue(view.id) + 1
            val enabledClickable = view.isEnabled && view.isClickable && view.isShown
            val labelled = !view.contentDescription.isNullOrBlank() ||
                (view is TextView && !view.text.isNullOrBlank())
            if (enabledClickable) {
                clickable++
                if (view.getGlobalVisibleRect(Rect())) visibleClickable++
                if (!labelled) unlabelledClickable++
            }
            val validAction = view is Button && enabledClickable && labelled && view.hasOnClickListeners()
            if (view.id in actionIds && validAction) validActions++
            if (view.id == R.id.bob_tools_probe) probeDeclared = validAction
            if (view is ViewGroup) {
                for (i in 0 until view.childCount) {
                    if (count >= LocalToolsDiagnosticsPolicy.MAX_VIEWS) {
                        truncated = true
                        break
                    }
                    walk(view.getChildAt(i), depth + 1)
                }
            }
        }
        walk(column, 0)
        val state = LocalToolsDiagnosticsPolicy.surfaceState(true, truncated, markers.values.toList(),
            probeDeclared, actionIds.size, validActions, clickable, unlabelledClickable)
        val result = Surface(state, count, clickable, visibleClickable, unlabelledClickable,
            markers.values.count { it == 1 }, ids.size, validActions, probeDeclared, System.currentTimeMillis())
        surface = result
        checkView.text = surfaceText(result)
        if (state != lastLoggedSurface) {
            if (record(if (state == SurfaceState.OK) Event.SURFACE_OK else Event.SURFACE_INCOMPLETE))
                lastLoggedSurface = state
        }
    }

    private fun surfaceText(result: Surface?): String {
        if (result == null || result.state == SurfaceState.PENDING) return "Oberfläche: ausstehend"
        val label = if (result.state == SurfaceState.OK) "Struktur OK" else "Struktur unvollständig"
        return "Oberfläche: " + label + " · feste Markierungen " + result.uniqueMarkers + "/" + result.totalMarkers +
            " · Elemente " + result.count + " · anklickbar im Layout " + result.clickable +
            " · im sichtbaren Ausschnitt " + result.visibleClickable + " · ohne Beschriftung " +
            result.unlabelledClickable + " · lokale Bedienelemente " + result.validActions + "/" + actionIds.size +
            " (Struktur/Listener, keine Fremdaktion) · Prüftaste " + (if (result.probeDeclared) "vorhanden" else "nicht nachgewiesen")
    }

    private fun receiveProbe() {
        if (!resumed) return
        probeCount = (probeCount + 1).coerceAtMost(999)
        lastProbeAt = System.currentTimeMillis()
        probeView.text = "Bedienprobe: Ereignis empfangen (" + probeCount + ") · Quelle nicht feststellbar"
        record(Event.PROBE_RECEIVED)
        scanOwnContent()
    }

    private fun record(event: Event): Boolean {
        val stored = LocalToolsDiagnostics.record(this, event)
        if (!stored) logHealthy = false
        return stored
    }

    /** Fixed fixture tests while the own view is resumed and attached.
     * The fixture is detached: no production probe event and no external input. */
    private fun maybeRunWorkshop(manual: Boolean = false) {
        if (!resumed || !column.isAttachedToWindow) return
        val read = observation ?: return
        val build = read.build ?: return
        if (surface == null) return
        val nowElapsed = SystemClock.elapsedRealtime()
        if (!manual && !LocalWorkshopPolicy.due(workshopLastElapsed, nowElapsed)) return
        val saved = LocalWorkshopStore.read(this)
        val reason = when {
            manual -> LocalWorkshopPolicy.Reason.MANUAL
            saved != null && saved.build != build -> LocalWorkshopPolicy.Reason.NEW_BUILD
            saved == null || workshopLastElapsed == null -> LocalWorkshopPolicy.Reason.FIRST_VIEW
            else -> LocalWorkshopPolicy.Reason.PERIODIC
        }
        workshopLastElapsed = nowElapsed
        val result = LocalWorkshopPolicy.run(build, System.currentTimeMillis(), reason) {
            // Fresh independent capture on the bounded retry. No external service invocation.
            scanOwnContent()
            val fresh = LocalToolsDiagnostics.snapshot(this)
            LocalToolsDiagnostics.checkAfterUpdate(this, fresh)
            val checked = LocalToolsDiagnostics.lastBuildCheck(this)
            val state = surface
            val fixture = LocalWorkshopFixture.exercise(this)
            val journal = LocalToolsDiagnostics.journal(this)
            val testRecord = LocalWorkshopPolicy.Result(build, 1L, reason,
                LocalWorkshopPolicy.ALL_MASK, LocalWorkshopPolicy.ALL_MASK, 1)
            val encoded = LocalWorkshopPolicy.encode(testRecord)
            val policyOk = !LocalWorkshopPolicy.due(0L, LocalWorkshopPolicy.INTERVAL_MS - 1) &&
                LocalWorkshopPolicy.due(0L, LocalWorkshopPolicy.INTERVAL_MS) &&
                LocalWorkshopPolicy.forBuild(testRecord, build + 1) == null &&
                LocalWorkshopPolicy.decode("invalid") == null
            buildSet {
                if (fresh.build == build && checked != null && checked.build == build && checked.complete)
                    add(LocalWorkshopPolicy.Check.BUILD)
                if (fresh.states.keys == tools.map { it.key }.toSet() && fresh.complete)
                    add(LocalWorkshopPolicy.Check.STATUS)
                if (state?.state == SurfaceState.OK) add(LocalWorkshopPolicy.Check.SURFACE)
                if (state != null && state.validActions == actionIds.size &&
                    state.clickable == actionIds.size && state.unlabelledClickable == 0)
                    add(LocalWorkshopPolicy.Check.CONTROLS)
                if (fixture.text) add(LocalWorkshopPolicy.Check.FIXTURE_TEXT)
                if (fixture.click) add(LocalWorkshopPolicy.Check.FIXTURE_CLICK)
                if (fixture.sequence) add(LocalWorkshopPolicy.Check.FIXTURE_SEQUENCE)
                if (logHealthy && journal != null && journal.isNotEmpty() &&
                    journal.size <= LocalToolsDiagnosticsPolicy.MAX_EVENTS)
                    add(LocalWorkshopPolicy.Check.JOURNAL)
                if (LocalWorkshopPolicy.decode(encoded) == testRecord)
                    add(LocalWorkshopPolicy.Check.REPORT_CODEC)
                if (policyOk) add(LocalWorkshopPolicy.Check.POLICY)
            }
        }
        workshopResult = result
        workshopPersisted = LocalWorkshopStore.save(this, result)
        workshopView.text = "Lokale Testwerkstatt: " +
            (if (workshopPersisted) result.status else "SPEICHERFEHLER") + " · " +
            result.passedCount + "/" + LocalWorkshopPolicy.Check.values().size +
            " · Versuche " + result.attempts + " · " + LocalToolsDiagnostics.utc(result.at) +
            (if (workshopPersisted) " · lokal gespeichert" else " · Speicherung nicht nachgewiesen") +
            "\nAutomatisch alle 60 s nur in geöffneter Ansicht."
    }

    private fun workshopReport(): String {
        val current = LocalWorkshopPolicy.forBuild(workshopResult, observation?.build)
        return LocalWorkshopPolicy.report(current, workshopPersisted && current != null)
    }

    private fun report(): String = buildString {
        val read = observation
        val checked = LocalToolsDiagnostics.lastBuildCheck(this@LocalAutomationToolsActivity)
        val events = LocalToolsDiagnostics.journal(this@LocalAutomationToolsActivity)
        appendLine("BOB-LOKALDIAGNOSE/2 · Bob Owner / Bob Entwickler")
        appendLine("Geltungsbereich: eigene Bob-Werkzeugansicht, keine Fremd-App-Funktionsprüfung")
        appendLine("Build: " + (read?.build?.toString() ?: "unbekannt"))
        appendLine("Statuszeit (UTC): " + LocalToolsDiagnostics.utc(read?.at ?: 0L))
        for (tool in tools) {
            appendLine(tool.label + ": " + (read?.states?.get(tool.key)?.display ?: "unbekannt"))
        }
        appendLine("Appium: nicht lokal verifiziert; externe Diagnose optional")
        appendLine("Build-Erstprüfung: " + if (checked != null && checked.build == read?.build)
            (LocalToolsDiagnostics.utc(checked.at) + " · " + (if (checked.complete) "Status gelesen" else "unvollständig"))
            else "nicht nachgewiesen")
        appendLine(surfaceText(surface))
        appendLine("Strukturzeit (UTC): " + LocalToolsDiagnostics.utc(surface?.at ?: 0L))
        appendLine("Bedienprobe dieser Ansicht: " + if (probeCount > 0)
            (probeCount.toString() + " · letztes Ereignis " + LocalToolsDiagnostics.utc(lastProbeAt) + " · Quelle unbekannt")
            else "kein Ereignis")
        appendLine("Protokoll: " + if (logHealthy && events != null) "lokal, höchstens 24 feste Ereignisse" else "nicht vollständig nachgewiesen")
        events?.forEach { e ->
            appendLine(LocalToolsDiagnostics.utc(e.at) + " · Build " + e.build + " · " + e.event.name)
        }
        appendLine(workshopReport())
        appendLine("Keine Brokersteuerung, Kontodaten, Screenshots oder automatische Fremdaufträge.")
    }

    private fun openTool(tool: LocalToolsDiagnostics.Tool) {
        if (LocalToolsDiagnostics.installed(this, tool.pkg) != true) {
            note.text = "App nicht verfügbar. Bei Bedarf persönlich im Play Store installieren."
            record(Event.TOOL_OPEN_FAILED)
            return
        }
        val target = runCatching { packageManager.getLaunchIntentForPackage(tool.pkg) }.getOrNull()
        if (target == null) {
            note.text = "Keine Startoberfläche gefunden. Android-Bedienungshilfen prüfen."
            record(Event.TOOL_OPEN_FAILED)
            return
        }
        // Explicit normal launcher, no appended data, commands or automation.
        launch(target, "App konnte nicht geöffnet werden.")
    }

    private fun launch(intent: Intent, message: String) {
        try {
            startActivity(intent)
            note.text = ""
        } catch (_: Exception) {
            note.text = message
            record(Event.HANDOFF_FAILED)
        }
    }
}
