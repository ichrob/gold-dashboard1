package ch.bob.degirocompanion

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.DocumentsContract
import android.provider.Settings
import android.speech.RecognizerIntent
import android.widget.*
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.latin.TextRecognizerOptions
import org.json.JSONArray
import org.json.JSONObject
import java.util.Locale

/** Private editor: an external intent cannot populate or execute a plan. */
class WorkflowActivity : Activity() {
    companion object {
        internal const val SHOW_RULES = "ch.bob.degirocompanion.SHOW_OWNER_RULES"
    }
    private data class RoutineRun(val name: String, val stages: List<WorkflowRoutines.Stage>, var index: Int = 0, var pending: String = "", var error: String = "")
    private var routineRun: RoutineRun? = null
    private lateinit var name: EditText
    private lateinit var commands: EditText
    private lateinit var goal: EditText
    private var aiGeneration = 0
    private var aiBusy = false
    private lateinit var appLabel: TextView
    private lateinit var status: TextView
    private lateinit var output: TextView
    private lateinit var resultSummary: TextView
    private lateinit var history: LinearLayout
    private lateinit var detailsPanel: LinearLayout
    private lateinit var settingsPanel: LinearLayout
    private val refreshOwnerLimits = mutableListOf<() -> Unit>()
    private lateinit var attachmentRemove: Button
    private var revisionBase: List<WorkflowStep>? = null
    private var reviewTicket: WorkflowReviewGoals.Continuation? = null
    private var reviewReturned = false
    private var reviewAutoVersion: WorkflowReviewGoals.EvidenceVersion? = null
    private var panelDialog: AlertDialog? = null
    private var libraryDialog: AlertDialog? = null
    private var shownDemonstration: Pair<String,List<WorkflowStep>>? = null
    private var expectedPrompt: WorkflowExpectedResultDialog? = null
    private var attachmentBoxes = emptyMap<String, android.graphics.Rect>()
    private var selectedApp = ""
    private lateinit var cloud: CheckBox
    private var updatingCloud = false
    private val autoPrefs by lazy { getSharedPreferences("workflow_auto_v1", MODE_PRIVATE) }
    private var attachmentUri: Uri? = null
    private var attachmentBitmap: android.graphics.Bitmap? = null
    private var attachmentLabels = emptyList<String>()
    private val notes by lazy { WorkflowNotes(java.io.File(filesDir, "auftragsnotizen")) }
    private var savingNote = false
    private var attachmentBusy = false
    private var pendingScreenshotSend: Pair<Int, String>? = null
    private data class ScreenshotTicket(val reportId: String)
    private var screenshotTicket: ScreenshotTicket? = null
    private var attachmentGeneration = 0
    private lateinit var attachmentPreview: ImageView
    private lateinit var attachmentStatus: TextView
    private var imageGeneration = 0
    private var fileBusy = false
    private var fileCancellation: android.os.CancellationSignal? = null
    @Volatile private var fileStream: java.io.InputStream? = null
    private val saved by lazy { getSharedPreferences("local_workflows_v1", MODE_PRIVATE) }
    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        state?.getString("screenshotTicketId")?.takeIf(WorkflowReportNotice::validId)?.let {
            screenshotTicket = ScreenshotTicket(it)
        }
        runCatching { WorkflowReminders.ensureScheduled(this) }
        fun dp(value: Int) = (value * resources.displayMetrics.density).toInt()
        fun column() = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        fun label(parent: LinearLayout, text: String) = TextView(this).also {
            it.text = text; it.textSize = 16f; it.setPadding(0, dp(4), 0, dp(4)); parent.addView(it)
        }
        fun button(parent: LinearLayout, text: String, action: () -> Unit) = Button(this).also {
            it.text = text; it.isAllCaps = false; it.minHeight = dp(48); it.setOnClickListener { action() }; parent.addView(it)
        }
        fun weighted(parent: LinearLayout, view: android.view.View, weight: Float = 1f) {
            view.layoutParams = LinearLayout.LayoutParams(0, -2, weight)
        }
        val root = column().apply { setPadding(dp(12), dp(4), dp(12), dp(4)) }
        val header = LinearLayout(this); root.addView(header)
        weighted(header, label(header, "Bob · Arbeitszentrale").apply { textSize = 20f })
        button(header, "STOPP") { ownerOverride(); refresh() }.apply {
            contentDescription = "STOPP · Auftrag und Lesesitzung beenden"
            setTextColor(android.graphics.Color.WHITE)
            backgroundTintList = android.content.res.ColorStateList.valueOf(android.graphics.Color.rgb(179,38,30))
        }
        appLabel = button(root, "App auswählen") { chooseApp() }
        val menus = LinearLayout(this); root.addView(menus)
        weighted(menus, button(menus, "Bob etwas beibringen") { learningMenu() })
        weighted(menus, button(menus, "Einstellungen") { showPanel("Einstellungen", settingsPanel) })
        val center = LinearLayout(this); root.addView(center)
        weighted(center, button(center, "Arbeitsabläufe") { showLibrary() })
        weighted(center, button(center, "Routinen / Zeitplan") { showCenter() })
        weighted(center, button(center, "Übersicht") { showDirectory() })
        if (intent.getBooleanExtra("bobDeveloperFavoritesTest", false)) {
            label(root, "Entwicklertest · Favoriten. Wahlweise einmal mit der bereits eingerichteten lokalen Anmeldung oder nur Navigation aus der geöffneten Marktseite. Keine Produktlesung.")
            button(root, "Favoriten-Test · einmal mit lokaler Anmeldung") {
                if (developerTestBusy()) {
                    status.text = "Test wartet · laufenden Auftrag zuerst regulär beenden"
                } else if (WorkflowService.instance == null) {
                    status.text = "Test nicht gestartet · Auftrags-Bedienungshilfe nicht verbunden"
                } else {
                    startActivity(Intent(this, ProductReadActivity::class.java)
                        .putExtra(ProductReadActivity.EXTRA_FAVORITES_TEST_LOGIN, true))
                }
            }
            button(root, "Favoriten-Test starten · nur Navigation") {
                if (developerTestBusy()) {
                    status.text = "Test wartet · laufenden Auftrag zuerst regulär beenden"
                } else if (WorkflowService.instance == null) {
                    status.text = "Test nicht gestartet · Auftrags-Bedienungshilfe nicht verbunden"
                } else {
                    selectedApp = WorkflowAppRoute.DEGIRO
                    updateAppLabel(); updateCloud()
                    clearAttachment(); revisionBase = null
                    val plan = listOf(WorkflowStep(WorkflowAction.CLICK, "Favoriten", selectsTab = true))
                    val target = packageManager.getLaunchIntentForPackage(WorkflowAppRoute.DEGIRO)
                    val service = WorkflowService.instance
                    if (target == null || service == null) {
                        status.text = "Test nicht gestartet · DEGIRO oder Bedienungshilfe nicht verfügbar"
                    } else {
                        // Reuse the existing bounded replay and independent destination check.
                        // Do not invoke the generic launcher: it stops the product reader.
                        beginOnCurrentPage(target) {
                            service.beginReplay(WorkflowAppRoute.DEGIRO, plan, "Entwicklertest: Favoriten", "Favoriten")
                        }
                    }
                }
            }
        }
        button(root, "Favoriten-Testberichte") { FavoritesTestReport.show(this) }
        button(root, "Stop-Loss") { showStopLossPortfolioTest() }
        button(root, "Aufzeichnung beenden / ansehen") { showRecordedDemonstration(true) }
        button(root, "DEGIRO für manuelle Order öffnen") {
            ownerOverride()
            val intent = packageManager.getLaunchIntentForPackage(WorkflowAppRoute.DEGIRO)
            if (intent == null) {
                status.text = "DEGIRO ist nicht installiert · keine Order gestartet"
            } else {
                runCatching { startActivity(intent) }
                    .onFailure { status.text = "DEGIRO konnte nicht geöffnet werden · keine Order gestartet" }
            }
        }
        status = label(root, "Bereit").apply { maxLines = 2 }
        val scroll = ScrollView(this).apply { isFillViewport = true }
        history = column(); scroll.addView(history)
        root.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))
        resultSummary = TextView(this) // Detailed summary remains available in the result dialog.
        val composer = column(); root.addView(composer)
        attachmentPreview = ImageView(this).apply {
            adjustViewBounds = true; maxHeight = dp(96); contentDescription = "Screenshot zu deinem Auftrag"
            visibility = android.view.View.GONE; composer.addView(this)
        }
        val attachmentRow = LinearLayout(this); composer.addView(attachmentRow)
        attachmentStatus = label(attachmentRow, "").apply { textSize = 13f; maxLines = 2; visibility = android.view.View.GONE }
        weighted(attachmentRow, attachmentStatus)
        attachmentRemove = button(attachmentRow, "Entfernen") { clearAttachment() }.apply { visibility = android.view.View.GONE }
        goal = EditText(this).apply {
            hint = "Was soll Bob tun?"; contentDescription = "Auftrag eingeben"; minLines = 1; maxLines = 3; gravity = android.view.Gravity.TOP
            composer.addView(this)
        }
        val actions = LinearLayout(this); composer.addView(actions)
        weighted(actions, button(actions, "Bild +") { pickAttachment() }.apply {
            contentDescription = "Screenshot anhängen"
        })
        weighted(actions, button(actions, "Sprechen") { speakGoal() })
        weighted(actions, button(actions, "Senden") { sendMessage() })

        val notesRow = LinearLayout(this); composer.addView(notesRow)
        weighted(notesRow, button(notesRow, "Auftrag speichern") { saveNote() })
        weighted(notesRow, button(notesRow, "Gespeicherte Aufträge") { showNotes() })

        settingsPanel = column().apply { setPadding(dp(12), 0, dp(12), 0) }
        label(settingsPanel, "Regel Nummer eins: Du bestimmst. Ein neuer Start ersetzt den bisherigen Auftrag; Stopp beendet ihn.")
        label(settingsPanel, "Besitzersteuerung: Die Schutzpunkte 2, 3, 5, 6 und 7 bleiben dauerhaft. Weitere technische Voraussetzungen sind separat erklärt.")
        refreshOwnerLimits.clear()
        fun ownerNumberSetting(title: String, min: Int, max: Int, suffix: String,
            current: (WorkflowOwnerLimits) -> Int,
            changed: (WorkflowOwnerLimits, Int) -> WorkflowOwnerLimits
        ) {
            val control = Button(this).apply {
                isAllCaps = false
                text = "$title: ${current(WorkflowOwnerSettings.load(this@WorkflowActivity))} $suffix"
            }
            settingsPanel.addView(control)
            refreshOwnerLimits.add {
                control.text = "$title: ${current(WorkflowOwnerSettings.load(this@WorkflowActivity))} $suffix"
            }
            control.setOnClickListener {
                val picker = NumberPicker(this).apply {
                    minValue = min; maxValue = max
                    value = current(WorkflowOwnerSettings.load(this@WorkflowActivity))
                    wrapSelectorWheel = false
                }
                AlertDialog.Builder(this).setTitle(title).setView(picker)
                    .setPositiveButton("Speichern") { _, _ ->
                        val next = changed(WorkflowOwnerSettings.load(this), picker.value)
                        if (WorkflowOwnerSettings.save(this, next)) {
                            control.text = "$title: ${current(WorkflowOwnerSettings.load(this))} $suffix"
                            ownerOverride() // Existing task cannot silently continue under changed settings.
                            status.text = "Einstellung gespeichert · für die nächsten Aufträge aktiv"
                        } else status.text = "Einstellung konnte nicht gespeichert werden"
                    }.setNegativeButton("Abbrechen", null).show()
            }
        }
        ownerNumberSetting("Maximale Ablaufschritte", 1, WorkflowOwnerLimits.MAX_STEPS, "Schritte",
            { it.maxSteps }, { old, value -> old.copy(maxSteps = value) })
        ownerNumberSetting("Maximale Laufzeit", 1, WorkflowOwnerLimits.MAX_SESSION_MINUTES, "Minuten",
            { it.sessionMinutes }, { old, value -> old.copy(sessionMinutes = value) })
        ownerNumberSetting("Wartezeit je Schritt", 10, WorkflowOwnerLimits.MAX_STEP_TIMEOUT_SECONDS, "Sekunden",
            { it.stepTimeoutSeconds }, { old, value -> old.copy(stepTimeoutSeconds = value) })
        ownerNumberSetting("Maximal gespeicherte Abläufe", 1, WorkflowOwnerLimits.MAX_SAVED_WORKFLOWS, "Abläufe",
            { it.maxSavedWorkflows }, { old, value -> old.copy(maxSavedWorkflows = value) })
        button(settingsPanel, "Bedienungsgrenzen erweitern") {
            AlertDialog.Builder(this).setTitle("Bedienungsgrenzen erweitern")
                .setMessage("48 Schritte · 15 Minuten Laufzeit · 120 Sekunden pro Schritt · 200 gespeicherte Abläufe. Gilt erst für neue Aufträge. Schutzprüfungen und KI-Freigaben bleiben unverändert.")
                .setPositiveButton("Speichern") { _, _ ->
                    ownerOverride()
                    val next = OwnerRuleCatalog.expandedLimits(OwnerRuleCatalog.load(this))
                    if (OwnerRuleCatalog.saveLimits(this, next)) {
                        refreshOwnerLimits.forEach { it() }
                        status.text = "Erweiterte Bedienungsgrenzen gespeichert"
                    } else status.text = "Bedienungsgrenzen konnten nicht gespeichert werden"
                }.setNegativeButton("Abbrechen", null).show()
        }
        button(settingsPanel, "Standardgrenzen wiederherstellen") {
            AlertDialog.Builder(this).setTitle("Standardgrenzen wiederherstellen?")
                .setPositiveButton("Wiederherstellen") { _, _ ->
                    ownerOverride()
                    if (OwnerRuleCatalog.saveLimits(this, OwnerRuleCatalog.defaults())) {
                        refreshOwnerLimits.forEach { it() }
                        status.text = "Standardgrenzen gespeichert"
                    } else status.text = "Standardgrenzen konnten nicht gespeichert werden"
                }.setNegativeButton("Abbrechen", null).show()
        }
        button(settingsPanel, "Sperrenverwaltung · Regelübersicht") { showOwnerRuleCatalog() }
        button(settingsPanel, "Hochschutzregeln verwalten") { showSecurityRules() }
        button(settingsPanel, "Bedienungshilfe einrichten") { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
        cloud = CheckBox(this).apply { text = "Bei Bedarf KI automatisch nutzen · einmal je App freigeben"; settingsPanel.addView(this) }
        cloud.setOnCheckedChangeListener { _, checked ->
            if (!updatingCloud) {
                if (checked && !LocalWorkflow.allowedApp(selectedApp)) {
                    updatingCloud = true; cloud.isChecked = false; updatingCloud = false; status.text = "Zuerst eine App auswählen"
                } else if (checked && !autoPrefs.getBoolean("cloud:" + WorkflowAiPolicy.CONSENT + ":" + selectedApp, false)) allowAutomaticCloud()
                else if (!checked) { autoPrefs.edit().remove("cloud:" + WorkflowAiPolicy.CONSENT + ":" + selectedApp).apply(); WorkflowService.stop() }
            }
        }
        button(settingsPanel, "Kostenlosen KI-Zugang prüfen") { checkAi() }
        button(settingsPanel, "Selbsttest durchführen") { ownerOverride(); startActivity(Intent(this,WorkflowSelfTestActivity::class.java)) }
        button(settingsPanel, "Biometrischer App-übergreifender Test") { ownerOverride(); startActivity(Intent(this,BiometricFixtureActivity::class.java)) }
        button(settingsPanel, "Details / manuelle Schritte") { showPanel("Details / manuelle Schritte", detailsPanel) }
        label(settingsPanel, "Keine Echtgeldorders oder Zahlungen durch die allgemeine Bedienhilfe; die sichere lokale DEGIRO-Anmeldung bleibt separat verfügbar. Keine kostenpflichtige KI-Ausweichlösung.")

        detailsPanel = column().apply { setPadding(dp(12), 0, dp(12), 0) }
        label(detailsPanel, "Auftragsfolge · Schrittzahl unter Einstellungen festlegen")
        commands = EditText(this).apply { hint = "Schritte prüfen oder ergänzen"; minLines = 3; gravity = android.view.Gravity.TOP; detailsPanel.addView(this) }
        name = EditText(this).apply { hint = "Optionaler Name"; setSingleLine(); detailsPanel.addView(this) }
        button(detailsPanel, "Schritt hinzufügen") { composeStep("") }
        button(detailsPanel, "Schritt diktieren") { speak(103, "Schritt beschreiben; anschließend prüfen und ergänzen") }
        button(detailsPanel, "Auftragsfolge starten") { panelDialog?.dismiss(); launch(false, false) }
        button(detailsPanel, "Auftrag prüfen und speichern") { save() }
        button(detailsPanel, "Auftrag manuell vorbereiten") { propose() }
        label(detailsPanel, "Beispiel: Schreibe Gold in Suchfeld. Unbekannte Ergebnisse und Platzhalter vor dem Start ergänzen.")
        button(detailsPanel, "Bildschirm-Beschriftungen lesen") { panelDialog?.dismiss(); launch(true, false) }
        button(detailsPanel, "Screenshot der gewählten App lesen") { panelDialog?.dismiss(); launch(true, true) }
        button(detailsPanel, "Gelerntes Bildschirmziel übernehmen") { teach() }
        button(detailsPanel, "Screenshot auswählen und lesen") {
            startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).apply { type = "image/*"; addCategory(Intent.CATEGORY_OPENABLE) }, 101)
        }
        button(detailsPanel, "JSON-Datei im gewählten Ordner suchen") {
            if (!fileBusy) startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT_TREE).apply { addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION) }, 102)
        }
        button(detailsPanel, "Ergebnis / Beschriftungen aktualisieren") { refresh() }
        output = label(detailsPanel, "").apply { setTextIsSelectable(true) }
        root.setOnApplyWindowInsetsListener { view, insets ->
            if (android.os.Build.VERSION.SDK_INT >= 30) {
                val bars = insets.getInsets(android.view.WindowInsets.Type.systemBars() or android.view.WindowInsets.Type.ime())
                view.setPadding(bars.left + dp(12), bars.top + dp(4), bars.right + dp(12), bars.bottom + dp(4))
            } else view.setPadding(insets.systemWindowInsetLeft + dp(12), insets.systemWindowInsetTop, insets.systemWindowInsetRight + dp(12), insets.systemWindowInsetBottom)
            insets
        }
        setContentView(root)
        selectedApp = autoPrefs.getString("lastApp", "").orEmpty().takeIf { WorkflowAppRoute.selectable(it) }.orEmpty()
        updateAppLabel(); updateCloud()
        goal.setText(state?.getString("draftGoal").orEmpty())
        commands.setText(state?.getString("draftCommands").orEmpty())
        revisionBase = state?.getString("draftRevision")?.let { LocalWorkflow.parse(it, WorkflowOwnerSettings.load(this).maxSteps) }
        state?.getString("draftImage")?.let { readImage(Uri.parse(it), true) }
        // This Activity is not exported. The public share entry can only
        // prepare a draft with one content URI, never populate or send a goal.
        if (state == null && intent.action == Intent.ACTION_SEND && intent.type == "image/*") {
            val clip = intent.clipData
            val uri = if (clip?.itemCount == 1) clip.getItemAt(0).uri else null
            if (uri?.scheme == "content") {
                selectedApp = WorkflowAppRoute.DEGIRO
                updateAppLabel(); updateCloud()
                goal.setText("")
                goal.hint = "Was soll Bob mit diesem Screenshot tun?"
                readImage(uri, true)
            }
        }
        renderHistory()
        openRequestedPanel(intent)
        if (intent.getBooleanExtra("showWorkflowSchedules",false)) { intent.removeExtra("showWorkflowSchedules"); showSchedules() }
    }

    private fun showOwnerRuleCatalog() {
        panelDialog?.dismiss()
        fun dp(value: Int) = (value * resources.displayMetrics.density).toInt()
        fun button(parent: LinearLayout, title: String, action: () -> Unit) = Button(this).also {
            it.text = title; it.isAllCaps = false; it.minHeight = dp(48)
            it.setOnClickListener { action() }; parent.addView(it)
        }
        val snapshot = OwnerRuleCatalog.load(this)
        val rules = OwnerRuleCatalog.rules(snapshot) + OwnerRuleCatalog.researchRule(
            runCatching { NativeResearchSchedule.status(this) }.getOrNull()
        ) + OwnerReaderRuleCatalog.rules(OwnerReaderRuleCatalog.load(this)) +
            OwnerServerRuleCatalog.rules(PhoneDiagnostics.ownerProductEvidence(this)) +
            OwnerCloudflareRuleCatalog.rules(PhoneDiagnostics.ownerCloudflareConfig(this))
        val report = OwnerRuleCatalog.report(rules)
        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), dp(8), dp(12), dp(12))
        }
        fun entry(textValue: String) {
            layout.addView(TextView(this).apply {
                text = textValue
                textSize = 15f
                setPadding(0, dp(6), 0, dp(6))
            })
        }
        entry("Arbeitszentrale, Produktleser, gespeicherte Serverprüfung, Cloudflare-Konfiguration und lokaler Forschungsplaner")
        OwnerRuleCatalog.Kind.values().forEach { kind ->
            entry(when (kind) {
                OwnerRuleCatalog.Kind.SWITCH -> "Optionale Einschränkungen"
                OwnerRuleCatalog.Kind.LIMIT -> "Einstellbare Bedienungsgrenzen"
                OwnerRuleCatalog.Kind.PROTECTION -> "Verbindliche Schutzprüfungen"
                OwnerRuleCatalog.Kind.TECHNICAL -> "Technische Voraussetzungen"
            })
            rules.filter { it.kind == kind }.forEach { rule ->
                val value = when (kind) {
                    OwnerRuleCatalog.Kind.SWITCH -> if (rule.current == "true") "Ein" else "Aus"
                    else -> rule.current
                }
                val description = rule.title + ": " + value + (rule.unit?.let { " $it" } ?: "") +
                    (rule.defaultValue?.let { " · Standard: $it" } ?: "") + "\nQuelle: " + rule.source
                entry(description)
                if (rule.kind == OwnerRuleCatalog.Kind.LIMIT) {
                    button(layout, "${rule.title} bearbeiten") { editCatalogLimit(rule.id) }
                }
            }
        }
        button(layout, "Standardgrenzen wiederherstellen") { resetCatalogLimits() }
        button(layout, "Optionale Einschränkungen bearbeiten") { showSecurityRules(returnToCatalog = true) }
        button(layout, "Einlesebericht · Ursachen und Originalzeiten") { ReaderReportCopy.show(this) }
        panelDialog = AlertDialog.Builder(this).setTitle("Sperrenverwaltung")
            .setView(ScrollView(this).apply { addView(layout) })
            .setPositiveButton("Bericht kopieren") { _, _ ->
                val clipboard = getSystemService(CLIPBOARD_SERVICE) as android.content.ClipboardManager
                clipboard.setPrimaryClip(android.content.ClipData.newPlainText("Bob Regelübersicht", report))
                status.text = "Regelübersicht kopiert"
            }.setNegativeButton("Zurück", null)
            .setNeutralButton("STOPP") { _, _ -> ownerOverride(); refresh() }.create()
        panelDialog?.show()
    }

    private fun editCatalogLimit(id: String) {
        val rule = OwnerRuleCatalog.rules(OwnerRuleCatalog.load(this))
            .firstOrNull { it.id == id && it.kind == OwnerRuleCatalog.Kind.LIMIT } ?: return
        val minimum = rule.min ?: return
        val maximum = rule.max ?: return
        val current = rule.current.toIntOrNull()?.takeIf { it in minimum..maximum } ?: return
        panelDialog?.dismiss()
        val picker = NumberPicker(this).apply {
            minValue = minimum; maxValue = maximum; value = current; wrapSelectorWheel = false
        }
        val dialog = AlertDialog.Builder(this).setTitle(rule.title).setView(picker)
            .setMessage("Gilt für neue Aufträge. Ein laufender Auftrag wird vor dem Speichern gestoppt.")
            .setPositiveButton("Speichern", null).setNegativeButton("Abbrechen", null).create()
        panelDialog = dialog
        dialog.setOnShowListener {
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                picker.clearFocus()
                val next = OwnerRuleCatalog.withLimit(OwnerRuleCatalog.load(this), id, picker.value)
                if (next == null) {
                    android.widget.Toast.makeText(this, "Ungültiger Wert", android.widget.Toast.LENGTH_SHORT).show()
                    return@setOnClickListener
                }
                ownerOverride()
                if (OwnerRuleCatalog.saveLimits(this, next) && OwnerRuleCatalog.load(this).limits == next.limits) {
                    refreshOwnerLimits.forEach { it() }
                    status.text = "Einstellung gespeichert · für neue Aufträge aktiv"
                    dialog.dismiss()
                } else android.widget.Toast.makeText(this, "Speichern nicht bestätigt", android.widget.Toast.LENGTH_LONG).show()
            }
        }
        dialog.setOnDismissListener { if (!isFinishing && !isDestroyed && panelDialog === dialog) { panelDialog = null; showOwnerRuleCatalog() } }
        dialog.show()
    }

    private fun resetCatalogLimits() {
        panelDialog?.dismiss()
        val dialog = AlertDialog.Builder(this).setTitle("Standardgrenzen wiederherstellen?")
            .setMessage("Nur die vier Bedienungsgrenzen werden zurückgesetzt. Andere Einstellungen bleiben unverändert.")
            .setPositiveButton("Wiederherstellen") { _, _ ->
                ownerOverride()
                val next = OwnerRuleCatalog.defaults()
                if (OwnerRuleCatalog.saveLimits(this, next) && OwnerRuleCatalog.load(this).limits == next.limits) {
                    refreshOwnerLimits.forEach { it() }
                    status.text = "Standardgrenzen gespeichert"
                } else status.text = "Standardgrenzen konnten nicht bestätigt werden"
            }.setNegativeButton("Abbrechen", null).create()
        panelDialog = dialog
        dialog.setOnDismissListener { if (!isFinishing && !isDestroyed && panelDialog === dialog) { panelDialog = null; showOwnerRuleCatalog() } }
        dialog.show()
    }

    private fun showSecurityRules(returnToCatalog: Boolean = false) {
        panelDialog?.dismiss()
        val current = WorkflowSecuritySettings.loadBase(this)
        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(24, 12, 24, 12)
        }
        fun explain(message: String) {
            layout.addView(TextView(this).apply { text = message; textSize = 16f; setPadding(0, 8, 0, 12) })
        }
        explain("Deine fünf beibehaltenen Hochschutzpunkte:\n" + WorkflowProtectionSummary.retained.entries.joinToString("\n") { (number, description) -> "$number. $description" })
        explain("Weitere, derzeit gültige technische Voraussetzungen:\n" + WorkflowProtectionSummary.otherConditions.entries.joinToString("\n") { (number, description) -> "$number. $description" })
        explain("Zusätzliche Einschränkungen kannst du selbst bestimmen. Eine in Bob Owner V25 aktivierte lokale KI-Sperre wirkt unabhängig weiter.")
        val readOnly = CheckBox(this).apply {
            text = "Allgemeine App-Aufträge nur lesen · keine automatischen Klicks oder Eingaben"
            isChecked = current.readOnlyWorkflows; layout.addView(this)
        }
        val offline = CheckBox(this).apply {
            text = "Externe KI-Hilfe für die allgemeine App-Bedienung abschalten · ausschließlich lokal"
            isChecked = current.offlineAiOnly; layout.addView(this)
        }
        explain("Die Schalter sind keine Freigabe für echte Orders, die Umgehung von Gerätesperren oder das Senden privater Daten. STOPP bleibt jederzeit verfügbar.")
        val revoke = Button(this).apply {
            text = "Alle bisherigen KI-App-Freigaben widerrufen"
            isAllCaps = false; layout.addView(this)
        }
        val dialog = AlertDialog.Builder(this).setTitle("Hochschutz · Besitzerverwaltung")
            .setView(ScrollView(this).apply { addView(layout) })
            .setPositiveButton("Speichern", null)
            .setNegativeButton("Zurück", null).create()
        panelDialog = dialog
        dialog.setOnShowListener {
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val next = WorkflowSecurityPreferences(readOnly.isChecked, offline.isChecked)
                ownerOverride()
                if (WorkflowSecuritySettings.save(this, next) && WorkflowSecuritySettings.loadBase(this) == next) {
                    updateCloud()
                    status.text = "Hochschutz-Einstellungen gespeichert. Bestehende Aufträge gestoppt."
                    dialog.dismiss()
                } else status.text = "Hochschutz-Einstellungen konnten nicht gespeichert werden"
            }
            revoke.setOnClickListener {
                AlertDialog.Builder(this).setTitle("Alle KI-Freigaben widerrufen?")
                    .setMessage("Nur die ausdrücklichen Freigaben für externe KI bei der allgemeinen App-Bedienung werden entfernt. Gespeicherte Abläufe und Hochschutz bleiben erhalten.")
                    .setPositiveButton("Widerrufen") { _, _ ->
                        val editor = autoPrefs.edit()
                        autoPrefs.all.keys.filter { it.startsWith("cloud:" + WorkflowAiPolicy.CONSENT + ":") }
                            .forEach { editor.remove(it) }
                        if (editor.commit()) {
                            ownerOverride()
                            updateCloud()
                            status.text = "Alle KI-App-Freigaben widerrufen"
                            dialog.dismiss()
                        } else status.text = "Widerruf konnte nicht gespeichert werden"
                    }.setNegativeButton("Abbrechen", null).show()
            }
        }
        if (returnToCatalog) dialog.setOnDismissListener {
            if (!isFinishing && !isDestroyed && panelDialog === dialog) { panelDialog = null; showOwnerRuleCatalog() }
        }
        dialog.show()
    }
    private fun saveNote() {
        if (savingNote) return
        val text = goal.text.toString().trim()
        val uri = attachmentUri
        if (text.isEmpty()) { status.text = "Bitte zuerst einen Auftrag sprechen oder eingeben"; return }
        if (uri != null && attachmentBitmap == null) { status.text = "Screenshot bitte erneut auswählen"; return }
        pendingScreenshotSend = null
        val generation = attachmentGeneration
        savingNote = true
        status.text = "Auftrag wird gespeichert …"
        Thread {
            val result = runCatching {
                notes.save(text, uri?.let { selected -> WorkflowNotes.OpenImage { contentResolver.openInputStream(selected) ?: error("Screenshot nicht lesbar") } })
            }
            runOnUiThread {
                savingNote = false
                if (!isDestroyed) result.onSuccess {
                    if (generation == attachmentGeneration && text == goal.text.toString().trim()) {
                        clearAttachment()
                        goal.setText("")
                    }
                    status.text = if (uri == null) "Auftrag gespeichert" else "Auftrag mit Screenshot gespeichert"
                }.onFailure { status.text = "Speichern fehlgeschlagen · ${it.localizedMessage.orEmpty()}" }
            }
        }.start()
    }

    private fun showNotes() {
        val entries = notes.list()
        if (entries.isEmpty()) { status.text = "Noch keine gespeicherten Aufträge"; return }
        val titles = entries.map { entry ->
            java.io.File(entry, "auftrag.txt").bufferedReader().use { it.readLine().orEmpty().take(80) }
        }
        AlertDialog.Builder(this).setTitle("Gespeicherte Aufträge").setItems(titles.toTypedArray()) { _, index ->
            val entry = entries[index]
            val body = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            body.addView(TextView(this).apply { text = java.io.File(entry, "auftrag.txt").readText(); setTextIsSelectable(true) })
            val image = java.io.File(entry, "screenshot")
            if (image.exists()) {
                val options = android.graphics.BitmapFactory.Options().apply { inJustDecodeBounds = true }
                android.graphics.BitmapFactory.decodeFile(image.path, options)
                options.inJustDecodeBounds = false
                options.inSampleSize = 1
                while (maxOf(options.outWidth, options.outHeight) / options.inSampleSize > 1600) options.inSampleSize *= 2
                body.addView(ImageView(this).apply {
                    adjustViewBounds = true
                    contentDescription = "Screenshot zum gespeicherten Auftrag"
                    setImageBitmap(android.graphics.BitmapFactory.decodeFile(image.path, options))
                })
            }
            AlertDialog.Builder(this).setTitle("Gespeicherter Auftrag")
                .setView(ScrollView(this).apply { addView(body) }).setPositiveButton("Schließen", null).show()
        }.setNegativeButton("Zurück", null).show()
    }

    private fun pickAttachment() {
        startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).apply { type = "image/*"; addCategory(Intent.CATEGORY_OPENABLE) }, 106)
    }
    private fun speak(request: Int, prompt: String) {
        runCatching { startActivityForResult(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "de-DE"); putExtra(RecognizerIntent.EXTRA_PROMPT, prompt)
        }, request) }.onFailure { status.text = "Sprachdienst fehlt; Textfeld oder Tastaturmikrofon verwenden" }
    }
    private fun speakGoal() = speak(105, "Was soll Bob tun?")
    private fun showPanel(title: String, panel: LinearLayout) {
        panelDialog?.dismiss()
        (panel.parent as? android.view.ViewGroup)?.removeView(panel)
        panelDialog = AlertDialog.Builder(this).setTitle(title)
            .setView(ScrollView(this).apply { addView(panel) })
            .setNegativeButton("Zurück", null).setNeutralButton("STOPP") { _, _ -> ownerOverride(); refresh() }.create()
        panelDialog?.show()
    }
    private fun showDirectory() {
        val areas = arrayOf("Aufträge", "Arbeitsabläufe", "Arbeitsgedächtnis", "Lernen", "Screenshot-Anweisungen",
            "Routinen", "Zeitplanung", "Depot und Orders", "Produktdaten prüfen", "Gemeinsamer Prüfauftrag", "Werkzeugbibliothek", "Integrationsentwürfe", "Einstellungen", "Sperrenverwaltung", "Verlauf", "Fehlerzentrale")
        AlertDialog.Builder(this).setTitle("Arbeitszentrale").setItems(areas) { _, index ->
            when (areas[index]) {
                "Aufträge" -> { goal.requestFocus(); (getSystemService(INPUT_METHOD_SERVICE) as android.view.inputmethod.InputMethodManager)
                    .showSoftInput(goal, android.view.inputmethod.InputMethodManager.SHOW_IMPLICIT) }
                "Depot und Orders" -> openPortfolio()
                "Produktdaten prüfen" -> showProductEvidence()
                "Gemeinsamer Prüfauftrag" -> showProductEvidence(WorkflowReviewGoals.Goal.COMBINED_REVIEW)
                "Arbeitsabläufe" -> showLibrary()
                "Integrationsentwürfe" -> showIntegrationDrafts()
                "Arbeitsgedächtnis" -> {
                    val memory = getSharedPreferences("workflow_memory", MODE_PRIVATE)
                    AlertDialog.Builder(this).setTitle("Erfolgreiche Aufträge")
                        .setSingleChoiceItems(arrayOf("Automatisch als Ablauf speichern", "Nur im Verlauf behalten"),
                            if (memory.getBoolean("remember", true)) 0 else 1) { dialog, choice ->
                            memory.edit().putBoolean("remember", choice == 0).apply()
                            dialog.dismiss()
                        }.setPositiveButton("Bibliothek öffnen") { _, _ -> showLibrary() }.show()
                }
                "Lernen" -> learningMenu()
                "Screenshot-Anweisungen" -> pickAttachment()
                "Routinen", "Zeitplanung" -> showCenter()
                "Einstellungen" -> showPanel("Einstellungen", settingsPanel)
                "Sperrenverwaltung" -> showOwnerRuleCatalog()
                "Verlauf" -> {
                    val entries = WorkflowResultStore.history(this, "").asReversed()
                    val list = AlertDialog.Builder(this).setTitle("Auftragsverlauf")
                    if (entries.isEmpty()) list.setMessage("Noch keine Aufträge ausgeführt")
                    else list.setItems(entries.map { it.optString("request") }.toTypedArray()) { _, i ->
                        AlertDialog.Builder(this).setTitle("Auftragsergebnis")
                            .setMessage(WorkflowResultStore.detail(entries[i])).setPositiveButton("Schließen", null).show()
                    }
                    list.setNegativeButton("Zurück", null).show()
                }
                "Werkzeugbibliothek" -> showToolLibrary()
                "Fehlerzentrale" -> showWorkflowErrors()
            }
        }.setNegativeButton("Zurück", null).show()
    }

    private fun showToolLibrary() {
        val tools = WorkflowToolCatalog.tools
        val options = listOf("Lernbewertung · lokal bestätigte Ergebnisse", "Ressourcen · aktueller Gerätestand") +
            tools.map { "${it.number}. ${it.name} · ${it.status}" }
        AlertDialog.Builder(this).setTitle("Bob · Werkzeugbibliothek")
            .setItems(options.toTypedArray()) { _, i ->
                when (i) {
                    0 -> AlertDialog.Builder(this).setTitle("Lernbewertung")
                        .setMessage(WorkflowResultStore.learningSummary(this))
                        .setPositiveButton("Schließen",null).show()
                    1 -> AlertDialog.Builder(this).setTitle("Ressourcen · Momentaufnahme")
                        .setMessage(WorkflowToolResources.summary(this))
                        .setPositiveButton("Schließen",null).show()
                    else -> tools.getOrNull(i-2)?.let { tool ->
                        AlertDialog.Builder(this).setTitle(tool.name)
                            .setMessage(tool.status + "\n\n" + tool.detail)
                            .setPositiveButton("Schließen",null).show()
                    }
                }
            }.setNegativeButton("Zurück",null).show()
    }

    private fun learningMenu() {
        val options = arrayOf("Symbol erklären und lernen", "Ablauf vormachen und lernen", "Gelernte Symbole", "Gespeicherten Ablauf laden", "Gespeicherten Ablauf löschen", "Gespeicherten Ablauf per Sprache starten", "Schritte prüfen / ergänzen", "Bekannte DEGIRO-Funktionen", "DEGIRO-Anleitung und letzte Ansicht")
        AlertDialog.Builder(this).setTitle("Bob etwas beibringen").setItems(options) { _, which ->
            when(which) {
                0 -> if (attachmentBitmap == null) { status.text = "Zuerst über + einen Screenshot anhängen"; pickAttachment() } else teachSymbol()
                1 -> startDemonstration()
                2 -> manageSymbols()
                3 -> chooseSaved(false)
                4 -> chooseSaved(true)
                5 -> speak(104, "Name eines gespeicherten Auftrags. Ein erkannter Name startet ihn.")
                6 -> showPanel("Schritte prüfen / ergänzen", detailsPanel)
                7 -> showDegiroCapabilities()
                8 -> showDegiroGuide()
            }
        }.setNegativeButton("Zurück", null).setNeutralButton("STOPP") { _, _ -> ownerOverride(); refresh() }.show()
    }
    private fun showDegiroGuide() {
        val snapshot = DegiroGuide.observation(WorkflowService.observation,
            android.os.SystemClock.elapsedRealtime() - WorkflowService.observationAt)
        AlertDialog.Builder(this).setTitle("DEGIRO-Anleitung · " + DegiroGuide.reviewed)
            .setItems((listOf(snapshot) + DegiroGuide.topics.map { it.title }).toTypedArray()) { _, index ->
                if (index == 0) {
                    AlertDialog.Builder(this).setTitle("Letzte Beobachtung").setMessage(snapshot)
                        .setPositiveButton("OK", null).show()
                } else {
                    val topic = DegiroGuide.topics[index - 1]
                    AlertDialog.Builder(this).setTitle(topic.title)
                        .setMessage(topic.explanation + "\n\nQuelle: " + topic.source + "\nGeprüft: " + DegiroGuide.reviewed)
                        .setPositiveButton("OK", null).show()
                }
            }.setNegativeButton("Zurück", null).show()
    }
    private fun showDegiroCapabilities() {
        AlertDialog.Builder(this).setTitle("Das kann Bob bereits für DEGIRO")
            .setItems(WorkflowAppRoute.capabilities.map { it.command }.toTypedArray()) { _, index ->
                selectedApp = WorkflowAppRoute.DEGIRO; revisionBase = null; clearAttachment()
                autoPrefs.edit().putString("lastApp",selectedApp).apply()
                updateAppLabel(); updateCloud(); renderHistory()
                goal.setText(WorkflowAppRoute.capabilities[index].command)
                status.text = "Bekannter lokaler Ablauf · zum Start Senden drücken. Bob prüft die nötige Einrichtung."
            }.setNegativeButton("Zurück",null).show()
    }
    private fun appName(app: String): String = runCatching { packageManager.getApplicationLabel(packageManager.getApplicationInfo(app,0)).toString() }.getOrDefault(app)
    private fun updateAppLabel() { appLabel.text = if (selectedApp.isBlank()) "App auswählen ▾" else "App: ${appName(selectedApp)} ▾" }
    private fun renderHistory() {
        if (!::history.isInitialized) return
        history.removeAllViews()
        val entries = WorkflowResultStore.history(this, selectedApp)
        if (entries.isEmpty()) {
            history.addView(TextView(this).apply { text = "Dein Auftrag und Bobs Ergebnis erscheinen hier.\n\nText schreiben oder sprechen, bei Bedarf einen Screenshot mit + anhängen und senden."; textSize = 17f; setPadding(12,24,12,24) })
            return
        }
        entries.takeLast(10).forEach { entry ->
            val card = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(16,16,16,24) }
            card.addView(TextView(this).apply { text = "Du · ${entry.optString("request",entry.optString("commands"))}"; textSize = 17f; setTextIsSelectable(true) })
            val resultView = TextView(this).apply {
                text = (if (entry === entries.last()) "Letzter Versuch · " else "Bob · ") + WorkflowResultStore.summary(entry); textSize = 16f; setPadding(0,12,0,8)
                fun details() = showCopyableWorkflowReport("Auftragsergebnis", WorkflowResultStore.detail(entry))
                setOnClickListener { details() }
                setOnLongClickListener { details(); true }
            }
            card.addView(resultView)
            val row = LinearLayout(this); card.addView(row)
            fun action(title: String, block: () -> Unit) = Button(this).also { it.text = title; it.isAllCaps = false; it.setOnClickListener { block() }; row.addView(it,LinearLayout.LayoutParams(0,-2,1f)) }
            val retryCommands = entry.optString("retryCommands",entry.optString("commands"))
            val failedPlan = LocalWorkflow.parse(retryCommands, WorkflowOwnerSettings.load(this).maxSteps)
            val safeTest = failedPlan?.singleOrNull()?.let {
                it.action == WorkflowAction.WAIT || (it.selectsTab && WorkflowNavigation.isTab(it.target))
            } == true
            val repairable = !entry.optBoolean("success") && WorkflowRepair.applies(selectedApp, failedPlan)
            val retry = action(if (repairable) "Favoriten testen · 10 Min." else if (entry.optBoolean("success")) "Wiederholen" else "Test wiederholen") {
                if (entry.optString("app") == selectedApp) {
                    if (repairable && WorkflowRepair.report(this)?.optString("state") != "OPEN")
                        WorkflowRepair.failed(this, entry.optString("reason"), entry.optInt("version", 0))
                    val caseId = if (repairable) WorkflowRepair.report(this)?.optString("id") else null
                    commands.setText(retryCommands); clearAttachment(); revisionBase = null
                    launch(false,false,entry.optString("request",entry.optString("commands")),true, repairId = caseId)
                }
            }
            retry.isEnabled = entry.optBoolean("success") || safeTest
            if (repairable && retry.isEnabled) {
                resultView.append("\nUnter „Favoriten testen“ kann der Test erneut gestartet werden.")
                // Result text opens the report. The separate retry button starts a test.
            }
            action("Ändern") {
                if (entry.optString("app") == selectedApp) {
                    clearAttachment(); revisionBase = LocalWorkflow.parse(entry.optString("commands"), WorkflowOwnerSettings.load(this).maxSteps)
                    goal.setText(entry.optString("request",entry.optString("commands"))); goal.requestFocus(); goal.selectAll()
                    status.text = "Auftrag bearbeiten oder z. B. Nimm Silber statt Gold schreiben. Danach Senden."
                    (getSystemService(INPUT_METHOD_SERVICE) as android.view.inputmethod.InputMethodManager).showSoftInput(goal,android.view.inputmethod.InputMethodManager.SHOW_IMPLICIT)
                }
            }
            card.addView(Button(this).apply {
                text = "Als Ablauf speichern / ergänzen"; isAllCaps = false
                isEnabled = historyPlan(entry) != null
                setOnClickListener { offerHistorySave(entry) }
            })
            history.addView(card)
        }
    }
    override fun onResume() {
        super.onResume()
        if (::output.isInitialized) {
            if (::cloud.isInitialized) updateCloud()
            WorkflowService.endDemonstration(); refresh()
            updateRoutineResult()
            if (reviewReturned) resumeReview() else showRecordedDemonstration(false)
            showScreenshotResultIfReady()
            showStopLossReturnReport()
            for (delay in listOf(500L,1500L,3000L)) history.postDelayed({
                if (!isDestroyed && hasWindowFocus()) showScreenshotResultIfReady()
            },delay)
        }
    }
    private fun showRecordedDemonstration(force: Boolean) {
        WorkflowService.endDemonstration()
        WorkflowDraftStore.restore(this)
        val draft = WorkflowService.demonstrationDraft
        if (!force && (draft == null || draft === shownDemonstration)) return
        shownDemonstration = draft
        panelDialog?.dismiss()
        if (draft == null || draft.second.isEmpty()) {
            val reason = WorkflowService.demonstrationError.ifBlank { "Bob hat keine Klicks oder Texteingaben erkannt." }
            val text = if (draft == null) "Noch keine Aufzeichnung vorhanden. Über Bob etwas beibringen → Ablauf vormachen und lernen starten." else
                "$reason\n\nEs wurde kein ausführbarer Schritt aufgenommen. Prüfe Bobs Auftrags-Bedienungshilfe. DEGIRO vor dem Vormachen entsperren; bei geschützten Ansichten oder unbeschrifteten Symbolen kann die Aufzeichnung abbrechen."
            status.text = "Keine Schritte aufgezeichnet"
            panelDialog = AlertDialog.Builder(this).setTitle("Keine Schritte aufgezeichnet").setMessage(text)
                .setPositiveButton("Vormachen öffnen") { _, _ -> learningMenu() }.setNegativeButton("Schließen",null).create()
            panelDialog?.show(); return
        }
        val (app,steps) = draft
        if (selectedApp != app) {
            status.text = "Aufzeichnung für ${appName(app)} vorhanden"
            panelDialog = AlertDialog.Builder(this).setTitle("Aufzeichnung öffnen?")
                .setMessage("Der gespeicherte Entwurf gehört zu ${appName(app)}.")
                .setPositiveButton("Öffnen") { _, _ ->
                    selectedApp = app; autoPrefs.edit().putString("lastApp",app).apply()
                    updateAppLabel(); updateCloud(); showRecordedDemonstration(true)
                }.setNegativeButton("Abbrechen",null).create()
            panelDialog?.show(); return
        }
        commands.setText(WorkflowAiPolicy.commands(steps)); goal.setText("")
        if (WorkflowService.demonstrationError.isNotBlank()) {
            status.text = "Aufzeichnung unvollständig: " + WorkflowService.demonstrationError
            showPanel("Unvollständigen Ablauf prüfen", detailsPanel)
        } else {
            status.text = "Aufzeichnung bereit · Zusammenfassung öffnen"
            reviewDemonstration(steps, WorkflowService.demonstrationChoices)
        }
    }
    private fun refresh() {
        status.text = WorkflowService.message
        resultSummary.text = WorkflowResultStore.summary(this)
        renderHistory()
        val frame = WorkflowService.observation
        output.text = buildString {
            if (frame != null) {
                append("Letzte lokale Beobachtung · ${frame.app}\n")
                if (frame.app == WorkflowAppRoute.DEGIRO) append(DegiroGuide.observation(frame, android.os.SystemClock.elapsedRealtime() - WorkflowService.observationAt)).append('\n')
                frame.nodes.filter { it.label.isNotBlank() || it.id.isNotBlank() }.take(100).forEach {
                    append(it.label).append(if (it.editable) " [Eingabefeld]" else if (it.clickable) " [anklickbar]" else "")
                    if (it.id.isNotBlank()) append(" · ").append(it.id)
                    append('\n')
                }
            }
            if (WorkflowService.screenshotText.isNotBlank()) append("\nScreenshot-Text (OCR, ungeprüft):\n").append(WorkflowService.screenshotText)
        }
    }
    private fun chooseApp() {
        val entries = packageManager.queryIntentActivities(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0)
            .filter { WorkflowAppRoute.selectable(it.activityInfo.packageName) }.distinctBy { it.activityInfo.packageName }
            .sortedBy { it.loadLabel(packageManager).toString() }
        AlertDialog.Builder(this).setTitle("App für diesen Auftrag")
            .setItems(entries.map { "${it.loadLabel(packageManager)} · ${it.activityInfo.packageName}" }.toTypedArray()) { _, i ->
                ownerOverride(); clearAttachment(); selectedApp = entries[i].activityInfo.packageName; revisionBase = null; updateAppLabel(); renderHistory()
                autoPrefs.edit().putString("lastApp", selectedApp).apply(); updateCloud()
                if (selectedApp == WorkflowAppRoute.DEGIRO) {
                    if (goal.text.isBlank()) goal.setText("Gold suchen")
                    status.text = "DEGIRO: Goldsuche nutzt den bisherigen Leser. Andere Aufträge nutzen die allgemeine Bedienung. Bereits angemeldet starten."
                }
            }.setNegativeButton("Abbrechen", null).show()
    }
    private fun updateCloud() {
        updatingCloud = true
        cloud.isEnabled = LocalWorkflow.allowedApp(selectedApp) && WorkflowSecuritySettings.permitsCloud(WorkflowSecuritySettings.load(this))
        cloud.isChecked = cloud.isEnabled && autoPrefs.getBoolean("cloud:" + WorkflowAiPolicy.CONSENT + ":" + selectedApp, false)
        updatingCloud = false
    }
    private fun allowAutomaticCloud() {
        val app = selectedApp
        AlertDialog.Builder(this).setTitle("Automatische KI-Hilfe für diese App")
            .setMessage("Bei jedem von dir gestarteten Auftrag darf Bob bei Bedarf genau eine Google Gemini-Anfrage senden. Übertragen werden dein Auftrag sowie erkannte Such-/Filterelemente mit passenden Feld-IDs. Erlaubte Beschriftungen: " +
                WorkflowAuto.labels.joinToString(", ") +
                ". Keine Bilder, OCR-Dumps, Dateiinhalte oder Eingabefeldwerte. Der Auftrag selbst darf keine privaten Daten enthalten. Die Texte werden bei Google verarbeitet. Bob prüft Vorschläge und führt zulässige Schritte ohne weitere Rückfrage aus. Kein kostenpflichtiger Fallback. Freigabe jederzeit über diesen Schalter widerrufbar.")
            .setPositiveButton("Für diese App erlauben") { _, _ ->
                if (selectedApp == app) autoPrefs.edit().putBoolean("cloud:" + WorkflowAiPolicy.CONSENT + ":" + app, true).apply()
                updateCloud()
            }.setNegativeButton("Abbrechen") { _, _ -> updateCloud() }
            .setOnCancelListener { updateCloud() }.show()
    }
    private fun startAutomatic() {
        ownerOverride()
        if (PhoneTaskPlanParser.isStop(goal.text.toString())) { refresh(); return }
        if (selectedApp == WorkflowAppRoute.DEGIRO && WorkflowAppRoute.goldRead(goal.text.toString())) {
            val task = goal.text.toString().trim()
            WorkflowService.stop()
            autoPrefs.edit().putString("lastApp", selectedApp).putString("lastGoal", task).apply()
            startActivity(Intent(this, ProductReadActivity::class.java)
                .putExtra(ProductReadActivity.EXTRA_START_GOLD_READ, true))
            return
        }
        if (!LocalWorkflow.allowedApp(selectedApp)) { status.text = "Bitte zuerst eine App auswählen"; return }
        val task = goal.text.toString().trim()
        if (WorkflowLanguage.namedButton(task) == null && LocalWorkflow.parse(task, WorkflowOwnerSettings.load(this).maxSteps) == null && !WorkflowAiPolicy.safe(task, 500)) { status.text = "Bitte einen kurzen Auftrag ohne private Daten eingeben"; return }
        val service = WorkflowService.instance ?: run { status.text = "Einmalig die Auftrags-Bedienungshilfe über Einrichtung aktivieren"; return }
        val intent = packageManager.getLaunchIntentForPackage(selectedApp) ?: run { status.text = "App nicht mehr installiert oder nicht startbar"; return }
        stopProductReader()
        autoPrefs.edit().putString("lastApp", selectedApp).putString("lastGoal", task).apply()
        val app = selectedApp
        val cloud = autoPrefs.getBoolean("cloud:" + WorkflowAiPolicy.CONSENT + ":" + app, false)
        beginOnCurrentPage(intent) { service.beginAutomatic(app, task, cloud) }
    }
    private fun ownerOverride(preserveRoutine: Boolean = false) {
        reviewTicket = null; reviewReturned = false; reviewAutoVersion = null
        pendingScreenshotSend = null
        screenshotTicket = null
        if (!preserveRoutine) routineRun = null
        expectedPrompt?.dismiss(); expectedPrompt = null
        aiGeneration++; imageGeneration++; aiBusy = false
        cancelFiles()
        WorkflowService.stop()
        stopProductReader()
        output.text = ""
    }
    private fun stopProductReader() {
        LoginToReadHandoff.clear()
        WorkflowLoginHandoff.clear()
        if (PinReadinessProbe.running) PinReadinessProbe.stop("Durch neuen Auftrag oder STOPP beendet.")
        PhoneRemote.stop(this, "USER_STOP")
        GoldSearchRun.stop("USER_STOP", java.time.Instant.now().toString())
        MorningReadRun.stop(this, "USER_STOP")
        ProductReadRequest.cancel()
    }
    private fun valid(): List<WorkflowStep>? {
        if (!LocalWorkflow.allowedApp(selectedApp)) { status.text = "Zuerst eine unterstützte App auswählen."; return null }
        if (commands.text.contains("\"TEXT\"") || commands.text.contains("\"ERGEBNISTEXT\"")) {
            status.text = "Bitte zuerst die Platzhalter TEXT und ERGEBNISTEXT ersetzen"; return null
        }
        val plan = LocalWorkflow.parse(commands.text.toString(), WorkflowOwnerSettings.load(this).maxSteps)
        if (plan == null) status.text = "Auftrag noch nicht ausführbar. Bitte jede Zeile nach dem Beispiel formulieren; keine Teil-Ausführung."
        return plan
    }
    private fun historyPlan(entry: JSONObject): List<WorkflowStep>? =
        WorkflowNamedActions.verifiedPlan(selectedApp, entry.optString("app"), entry.optBoolean("success"),
            entry.optInt("confirmed"), entry.optInt("total"), entry.optString("commands"),
            WorkflowOwnerSettings.load(this).maxSteps)

    private fun offerHistorySave(entry: JSONObject) {
        val steps = historyPlan(entry) ?: run { status.text = "Nur vollständig bestätigte Aufträge übernehmen"; return }
        val app = selectedApp
        AlertDialog.Builder(this).setTitle("Erfolgreichen Auftrag übernehmen")
            .setItems(arrayOf("Als neuen Ablauf speichern", "An vorhandenen Ablauf anhängen")) { _, choice ->
                if (selectedApp != app) return@setItems
                if (choice == 0) {
                    ownerOverride(); clearAttachment(); revisionBase = null
                    commands.setText(WorkflowAiPolicy.commands(steps))
                    name.setText(""); goal.setText("")
                    showPanel("Neuen Ablauf benennen und speichern", detailsPanel)
                } else {
                    val keys = saved.all.keys.sorted().filter { key ->
                        runCatching {
                            val d = JSONObject(saved.getString(key, "")!!)
                            d.optInt("version") == 1 && d.optString("app") == app &&
                                WorkflowNamedActions.append(app, d.optString("app"), d.optString("commands"), steps,
                                    WorkflowOwnerSettings.load(this).maxSteps) != null
                        }.getOrDefault(false)
                    }
                    if (keys.isEmpty()) { status.text = "Kein passender Ablauf derselben App innerhalb der Schrittgrenze"; return@setItems }
                    AlertDialog.Builder(this).setTitle("Ablauf zum Ergänzen wählen")
                        .setItems(keys.toTypedArray()) { _, i ->
                            if (selectedApp != app) return@setItems
                            val combined = runCatching {
                                val d = JSONObject(saved.getString(keys[i], "")!!)
                                if (d.optInt("version") != 1) null else
                                    WorkflowNamedActions.append(app, d.optString("app"), d.optString("commands"), steps,
                                        WorkflowOwnerSettings.load(this).maxSteps)
                            }.getOrNull()
                            if (combined == null) status.text = "Ablauf inzwischen ungültig; nichts geändert"
                            else {
                                ownerOverride()
                                if (loadSaved(keys[i])) {
                                    commands.setText(combined)
                                    status.text = "Zusammengefügter Entwurf · prüfen und ausdrücklich speichern oder testen"
                                }
                            }
                        }.setNegativeButton("Abbrechen", null).show()
                }
            }.setNegativeButton("Abbrechen", null).show()
    }

    private fun reviewReaderActive(): Boolean {
        val now = android.os.SystemClock.elapsedRealtime()
        return MorningReadRun.running || GoldSearchRun.running || PhoneRemote.active() ||
            ProductReadRequest.active(now) || PinReadinessProbe.running ||
            LoginToReadHandoff.pending(now) || MorningListDelivery.waiting
    }

    private fun openReviewReport(report: WorkflowProductEvidence.Report): Boolean {
        val current = MorningReadRun.workflowEvidence(this)
        if (reviewReaderActive() || current == null || !current.readyForFurtherReview || current.source != report.source) {
            status.text = "Produktstand verändert · bitte erneut prüfen"
            return false
        }
        val at = current.source.listAt.toEpochMilli()
        val ids = current.source.ids.joinToString(",")
        return try {
            startActivity(Intent(Intent.ACTION_VIEW,
                Uri.parse("https://bob-private-scanner.onrender.com/#bob-product-depot=$at:$ids")))
            true
        } catch (_: android.content.ActivityNotFoundException) {
            status.text = "Kein Browser für den Depotabgleich verfügbar"
            false
        }
    }

    private fun resumeReview() {
        val ticket = reviewTicket
        val automaticVersion = reviewAutoVersion
        reviewTicket = null; reviewReturned = false; reviewAutoVersion = null
        val report = MorningReadRun.workflowEvidence(this)
        if (automaticVersion != null) {
            val power = getSystemService(POWER_SERVICE) as android.os.PowerManager
            val keyguard = getSystemService(KEYGUARD_SERVICE) as android.app.KeyguardManager
            if (!power.isInteractive || keyguard.isKeyguardLocked ||
                WorkflowReviewGoals.version(report) != automaticVersion) {
                status.text = "Automatischer Prüfauftrag nicht fortgesetzt · Stand oder Entsperrung geändert."
                return
            }
        }
        val action = WorkflowReviewGoals.returned(ticket, true, android.os.SystemClock.elapsedRealtime(),
            report, reviewReaderActive())
        when (action) {
            WorkflowReviewGoals.ReturnAction.CANCEL -> status.text = "Prüfauftrag abgelaufen · bei Bedarf neu starten"
            WorkflowReviewGoals.ReturnAction.OPEN_REPORT -> {
                if (report == null || !openReviewReport(report)) showProductEvidence(ticket!!.goal)
            }
            WorkflowReviewGoals.ReturnAction.SHOW_PROGRESS -> showProductEvidence(ticket!!.goal)
        }
    }

    private fun showProductEvidence(reviewGoal: WorkflowReviewGoals.Goal = WorkflowReviewGoals.Goal.PRODUCT_QUALITY) {
        reviewTicket = null; reviewReturned = false; reviewAutoVersion = null
        val report = MorningReadRun.workflowEvidence(this)
        val message = report?.let(WorkflowProductEvidence::text)
            ?: "Kein auswertbarer lokaler Leselauf vorhanden. Zuerst Produkte einlesen oder den vorhandenen Lauf prüfen."
        val combined = reviewGoal == WorkflowReviewGoals.Goal.COMBINED_REVIEW
        val assessment = WorkflowReviewGoals.assess(reviewGoal, report, reviewReaderActive())
        val plan = WorkflowReviewGoals.describe(assessment)
        val reportText = if (combined) {
            "Arbeitsfortschritt (noch kein Gesamtergebnis):\n$plan\n\nLokaler Produktstand:\n$message"
        } else message
        val dialog = AlertDialog.Builder(this).setTitle(if (combined) "Bob · Gemeinsamer Prüfauftrag" else "Produktleser → Datenprüfung → Ergebnis")
            .setMessage(reportText).setPositiveButton("Schließen", null)
        if (report?.readyForFurtherReview == true && assessment.next != WorkflowReviewGoals.Next.WAIT_FOR_READER) {
            dialog.setNeutralButton(if (combined) "Prüfbericht öffnen" else "Mit Depot abgleichen") { _, _ ->
                openReviewReport(report)
            }
        }
        if (assessment.next == WorkflowReviewGoals.Next.WAIT_FOR_READER) {
            dialog.setNeutralButton("Stand erneut prüfen") { _, _ -> showProductEvidence(reviewGoal) }
        } else if (combined && assessment.next == WorkflowReviewGoals.Next.CHECK_READER) {
            dialog.setNeutralButton("Leser öffnen und Prüfauftrag fortsetzen") { _, _ ->
                if (reviewReaderActive()) showProductEvidence(reviewGoal)
                else {
                    try {
                        reviewTicket = WorkflowReviewGoals.Continuation(reviewGoal, android.os.SystemClock.elapsedRealtime())
                        startActivityForResult(Intent(this, ProductReadActivity::class.java)
                            .putExtra(ProductReadActivity.EXTRA_REVIEW_RETURN, true), 108)
                    } catch (_: android.content.ActivityNotFoundException) {
                        reviewTicket = null
                        status.text = "Produktleser konnte nicht geöffnet werden."
                    }
                }
            }
        }
        dialog.show()
    }

    private fun showTestReportMenu() {
        AlertDialog.Builder(this).setTitle("Testberichte")
            .setItems(arrayOf("Favoriten", "Stop-Loss")) { _, i ->
                if (i == 0) FavoritesTestReport.show(this)
                else showCopyableWorkflowReport("Stop-Loss · Bericht", StopLossPortfolioReport.latest(this))
            }.setNegativeButton("Zurück", null).show()
    }
    private var stopLossReturnPending = false
    private fun showStopLossReturnReport() {
        if (!stopLossReturnPending) return
        stopLossReturnPending = false
        WorkflowService.instance?.finishStopLossOnReturn()
        showCopyableWorkflowReport("Stop-Loss · Bericht", StopLossPortfolioReport.latest(this))
    }
    private fun showStopLossPortfolioTest() {
        AlertDialog.Builder(this).setTitle(StopLossProductTest.TITLE)
            .setMessage("Bob prüft die vorhandene DEGIRO-Ansicht, sucht eine eindeutig belegte offene Position im Portfolio und versucht, die Produktdetails zu öffnen. Erfolg erst bei passender ISIN. Keine Order.")
            .setPositiveButton("Test starten") { _, _ -> startStopLossPortfolioTest() }
            .setNeutralButton("Bericht") { _, _ -> showCopyableWorkflowReport("Stop-Loss · Bericht", StopLossPortfolioReport.latest(this)) }
            .setNegativeButton("Zurück", null).show()
    }
    private fun startStopLossPortfolioTest() {
        ownerOverride()
        val started = System.currentTimeMillis()
        val intent = packageManager.getLaunchIntentForPackage(WorkflowAppRoute.DEGIRO)
        val service = WorkflowService.instance
        val error = when {
            intent == null -> "DEGIRO_NOT_INSTALLED"
            service == null -> "WORKFLOW_SERVICE_NOT_CONNECTED"
            !service.beginStopLossPortfolio() -> "WORKFLOW_START_REJECTED"
            else -> null
        }
        if (error != null) {
            StopLossPortfolioReport.save(this, started, error, 0, 0)
            showCopyableWorkflowReport("Stop-Loss · Bericht", StopLossPortfolioReport.latest(this))
            return
        }
        stopLossReturnPending = true
        runCatching { startActivity(intent!!) }.onFailure {
            stopLossReturnPending = false
            WorkflowService.stop()
            StopLossPortfolioReport.save(this, started, "APP_OPEN_FAILED", 0, 0)
            showCopyableWorkflowReport("Stop-Loss · Bericht", StopLossPortfolioReport.latest(this))
        }
    }

    private fun openPortfolio() {
        val uri = Uri.parse("https://bob-private-scanner.onrender.com/#bob-depot-orders")
        try {
            startActivity(Intent(Intent.ACTION_VIEW, uri))
        } catch (_: android.content.ActivityNotFoundException) {
            status.text = "Kein Browser für die private Bob-Depotansicht verfügbar"
        }
    }

    private fun planLocalRoutine(text: String): Boolean {
        val explicit = WorkflowNamedActions.planGoals(text)
        val goals = explicit ?: WorkflowNamedActions.sequenceGoals(text)
        if (explicit == null && goals.size < 2) return false
        val records = saved.all.keys.mapNotNull { key -> savedRecord(key)?.let { key to it } }
        val fingerprints = records.associate { (key, record) ->
            key to WorkflowCenterPolicy.fingerprint(record.getString("app"), record.getString("commands"))
        }
        val modules = records.map { (key, record) ->
            WorkflowNamedActions.Module(key, record.optString("goal"),
                listOf(WorkflowRoutines.Stage(key, fingerprints.getValue(key))))
        } + WorkflowRoutines.keys(this).map { key ->
            WorkflowNamedActions.Module(key, "", WorkflowRoutines.load(this, key).orEmpty())
        }
        // Implicit chains are routed here only if at least one local module is recognized.
        if (explicit == null && goals.none { part -> modules.any {
                WorkflowNamedActions.matchesGoal(it.name, it.goal, part) } }) return false
        val composition = WorkflowNamedActions.compose(goals, modules, fingerprints)
        if (composition.error.isNotBlank()) { status.text = composition.error; return true }
        val stages = composition.stages.toMutableList()
        val fused = fusedPlan(stages)
        val dialog = AlertDialog.Builder(this).setTitle("Zusammengesetzter Arbeitsplan")
            .setMessage(stages.mapIndexed { index, stage -> "${index + 1}. ${stage.key}" }.joinToString("\n") +
                if (fused != null) "\n\nGleiche App: zusammenhängender Test möglich. Der neue Weg gilt erst nach bestätigtem Ergebnis als geprüft."
                else "\n\nAbschnitte bleiben getrennt; bestehende Freigaben und Ergebnisprüfungen gelten.")
            .setPositiveButton(if (fused != null) "Gemeinsam testen" else "Plan starten") { _, _ ->
                if (fused == null) startRoutine("Arbeitsplan", stages)
                else {
                    val fresh = fusedPlan(stages)
                    if (fresh == null || fresh != fused) { status.text = "Ablauf geändert · Plan neu erstellen"; return@setPositiveButton }
                    ownerOverride()
                    selectedApp = fresh.first
                    clearAttachment(); revisionBase = null; updateAppLabel(); updateCloud()
                    commands.setText(fresh.second); name.setText(""); goal.setText(text)
                    launch(false, false, text, true)
                }
            }.setNegativeButton("Zurück", null)
        if (stages.size >= 2) dialog.setNeutralButton("Als Routine speichern") { _, _ -> buildRoutine(stages) }
        dialog.show()
        return true
    }

    private fun fusedPlan(stages: List<WorkflowRoutines.Stage>): Pair<String, String>? {
        val parts = stages.map { stage ->
            val record = savedRecord(stage.key) ?: return null
            val app = record.getString("app"); val raw = record.getString("commands")
            if (WorkflowCenterPolicy.fingerprint(app, raw) != stage.fingerprint) return null
            app to raw
        }
        val app = parts.firstOrNull()?.first ?: return null
        val commands = WorkflowNamedActions.fuse(app, parts, WorkflowOwnerSettings.load(this).maxSteps) ?: return null
        return app to commands
    }

    private fun reviewRoutineIntegration(text: String, key: String, append: Boolean) {
        val stages = WorkflowRoutines.load(this, key)
        val entry = WorkflowResultStore.latest(this)
        val app = entry?.optString("app").orEmpty()
        val limit = WorkflowOwnerSettings.load(this).maxSteps
        val addition = entry?.let { WorkflowNamedActions.verifiedPlan(app, app, it.optBoolean("success"),
            it.optInt("confirmed"), it.optInt("total"), it.optString("commands"), limit) }
        if (stages == null || stages.size >= 12 || entry == null || addition == null || entry.optLong("at") <= 0) {
            status.text = "Routine oder letzter bestätigter Auftrag nicht geeignet · maximal zwölf Abschnitte"
            return
        }
        fun currentFingerprints() = saved.all.keys.mapNotNull { name ->
            savedRecord(name)?.let { name to WorkflowCenterPolicy.fingerprint(it.getString("app"), it.getString("commands")) }
        }.toMap()
        if (stages.any { currentFingerprints()[it.key] != it.fingerprint }) {
            status.text = "Routine enthält geänderte oder fehlende Abschnitte · zuerst prüfen"; return
        }
        if (stages.any { stage ->
            val d = savedRecord(stage.key)
            d != null && d.optString("app") == app && LocalWorkflow.parse(d.optString("commands"), limit) == addition
        }) {
            status.text = "Fähigkeit bereits in der Routine enthalten"; return
        }
        val snapshot = entry.toString()
        val token = imageGeneration
        fun storeDraft(at: Int) {
            if (isDestroyed || token != imageGeneration || goal.text.toString().trim() != text ||
                WorkflowRoutines.load(this, key) != stages || WorkflowResultStore.latest(this)?.toString() != snapshot ||
                stages.any { currentFingerprints()[it.key] != it.fingerprint }) {
                status.text = "Quelle oder Routine geändert · nichts gespeichert"; return
            }
            val names = saved.all.keys + WorkflowRoutines.keys(this)
            val base = key.take(46) + " erweitert"
            val name = (sequenceOf(base) + (1..100).asSequence().map { "$base ($it)" })
                .firstOrNull { WorkflowNamedActions.matches(names, it).isEmpty() }
            if (name == null || WorkflowRoutines.keys(this).size >= 100) {
                status.text = "Routinenspeicher voll · nichts gespeichert"; return
            }
            val source = WorkflowLibrary.saveLatestSource(this, snapshot)
            if (source == null) {
                status.text = "Fähigkeit nicht gespeichert · Quelle oder Speichergrenze prüfen"; return
            }
            val combined = WorkflowNamedActions.extendRoutine(stages, source, currentFingerprints(), at)
            val existing = combined?.let { plan -> WorkflowRoutines.keys(this).firstOrNull { other ->
                other != key && WorkflowRoutines.load(this, other) == plan
            } }
            if (existing != null) {
                status.text = "Fähigkeit und erweiterte Routine bereits gespeichert: $existing · vor Nutzung prüfen"
                return
            }
            val ok = combined != null && WorkflowRoutines.load(this, key) == stages &&
                WorkflowRoutines.save(this, name, combined)
            status.text = if (ok) "Fähigkeit gespeichert · neue Routine: $name · vor Nutzung testen"
                else "Fähigkeit gespeichert · Routine nicht geändert · erneut prüfen"
        }
        val stagePlans = stages.map { stage ->
            val d = savedRecord(stage.key)
            if (d != null && d.optString("app") == app)
                LocalWorkflow.parse(d.optString("commands"), limit).orEmpty() else emptyList()
        }
        val suggested = if (append) stages.size else WorkflowNamedActions.suggestedRoutineInsertion(stagePlans, addition)
        if (suggested != null) storeDraft(suggested)
        else {
            val positions = (0..stages.size).map { at ->
                if (at == 0) "Am Anfang" else if (at == stages.size) "Am Ende anhängen" else "Nach " + stages[at - 1].key
            }
            AlertDialog.Builder(this).setTitle("Position in der Routine wählen").setItems(positions.toTypedArray()) { _, at ->
                storeDraft(at)
            }.setNegativeButton("Abbrechen", null).show()
        }
    }

    private fun reviewNativeIntegration(text: String, target: WorkflowIntegrationTargets.Target, append: Boolean) {
        val entry = WorkflowResultStore.latest(this)
        val app = entry?.optString("app").orEmpty()
        val verified = entry?.let { WorkflowNamedActions.verifiedPlan(app, app, it.optBoolean("success"),
            it.optInt("confirmed"), it.optInt("total"), it.optString("commands"), WorkflowOwnerSettings.load(this).maxSteps) }
        if (entry == null || verified == null || entry.optLong("at") <= 0) {
            status.text = "Zuerst den neuen Auftrag vollständig prüfen"; return
        }
        if (isDestroyed || goal.text.toString().trim() != text) return
        val source = WorkflowLibrary.saveLatestSource(this, entry.toString())
        val ok = source != null && WorkflowIntegrationDrafts.save(this, target.id, source, append)
        status.text = if (ok) "Baustein gespeichert · Integrationsentwurf für ${target.title} offen · noch nicht verbunden"
            else if (source != null) "Baustein gespeichert · Integrationsentwurf nicht gespeichert"
            else "Baustein nicht gespeichert · Quelle oder Speichergrenze prüfen"
    }

    private fun integrationReview(draft: WorkflowIntegrationDrafts.Draft) =
        WorkflowIntegrationReview.assess(draft.target.id, WorkflowIntegrationDrafts.sourceApp(this, draft),
            MorningReadRun.workflowEvidence(this), reviewReaderActive())

    private fun showIntegrationDrafts() {
        val drafts = WorkflowIntegrationDrafts.all(this)
        if (drafts.isEmpty()) { status.text = "Keine offenen Integrationsentwürfe"; return }
        val labels = drafts.map { draft ->
            draft.target.title + " · " + draft.source.key + "\n" +
                if (!WorkflowIntegrationDrafts.sourceAvailable(this, draft)) "Quelle geändert oder fehlt"
                else WorkflowIntegrationReview.label(integrationReview(draft).state)
        }
        AlertDialog.Builder(this).setTitle("Offene Integrationsentwürfe")
            .setItems(labels.toTypedArray()) { _, i ->
                val draft = drafts[i]
                val review = integrationReview(draft)
                val dialog = AlertDialog.Builder(this).setTitle(draft.target.title)
                    .setMessage("Baustein: ${draft.source.key}\nZiel: ${draft.target.domain}\n" +
                        (if (draft.append) "Gewünscht: anhängen" else "Gewünscht: passende Anschlussstelle ermitteln") +
                        "\n\n" + WorkflowIntegrationReview.label(review.state) +
                        "\nDer vorhandene Prüfbericht wird separat geprüft. Keine aktive Verknüpfung installiert.")
                    .setNeutralButton("Entwurf entfernen") { _, _ ->
                        status.text = if (WorkflowIntegrationDrafts.remove(this, draft.id)) "Entwurf entfernt · Baustein bleibt erhalten"
                            else "Entwurf nicht entfernt"
                    }.setNegativeButton("Schließen", null)
                if (review.goal != null) dialog.setPositiveButton("Prüfpfad öffnen") { _, _ ->
                    val current = integrationReview(draft)
                    if (WorkflowIntegrationDrafts.all(this).none { it == draft } || current.goal != review.goal) {
                        status.text = "Entwurf oder Quelle geändert · bitte erneut prüfen"
                    } else showProductEvidence(current.goal!!)
                }
                dialog.show()
            }.setNegativeButton("Zurück", null).show()
    }

    private fun handleIntegrationRequest(text: String): Boolean {
        val request = WorkflowNamedActions.integrationRequest(text) ?: return false
        val candidates = saved.all.keys.sorted().mapNotNull { key ->
            val record = savedRecord(key) ?: return@mapNotNull null
            if (WorkflowNamedActions.matchesGoal(key, record.optString("goal"), request.target)) key to record else null
        }
        val routineMatches = WorkflowNamedActions.matches(WorkflowRoutines.keys(this), request.target)
        val candidate = candidates.singleOrNull()
        val integrationTarget = WorkflowIntegrationTargets.resolve(request.target)
        val nativeTarget = WorkflowAppRoute.capability(request.target)
        val targetCount = candidates.size + routineMatches.size + if (integrationTarget != null || nativeTarget != null) 1 else 0
        if (targetCount > 1) {
            status.text = "Ziel mehrdeutig · eindeutigen Bibliotheksnamen verwenden"
            return true
        }
        if (routineMatches.size == 1) {
            reviewRoutineIntegration(text, routineMatches.single(), request.append)
            return true
        }
        if (candidate == null) {
            if (integrationTarget != null) { reviewNativeIntegration(text, integrationTarget, request.append); return true }
            status.text = if (nativeTarget != null) "Fest programmierte Funktion erkannt: ${nativeTarget.title} · Integrationsschnittstelle fehlt"
                else "Kein passender Arbeitsablauf gefunden · Namen in Arbeitszentrale prüfen"
            return true
        }
        val (key, destination) = candidate
        val app = destination.getString("app")
        val entry = WorkflowResultStore.latest(this)
        val limit = WorkflowOwnerSettings.load(this).maxSteps
        val addition = entry?.let { WorkflowNamedActions.verifiedPlan(app, it.optString("app"), it.optBoolean("success"),
            it.optInt("confirmed"), it.optInt("total"), it.optString("commands"), limit) }
        val original = LocalWorkflow.parse(destination.getString("commands"), limit)
        if (entry == null || addition == null || original == null) {
            status.text = "Der letzte Auftrag muss vollständig bestätigt sein und zur App des Zielablaufs gehören"
            return true
        }
        if (original.windowed(addition.size).any { it == addition }) {
            status.text = "Diese Fähigkeit ist bereits im Zielablauf enthalten"; return true
        }
        val expected = destination.toString()
        val resultSnapshot = entry.toString()
        val token = imageGeneration
        val suggested = if (request.append) original.size else WorkflowNamedActions.suggestedInsertion(original, addition)
        fun storeDraft(at: Int) {
            if (WorkflowNamedActions.insert(app, app, destination.getString("commands"), addition, at,
                    WorkflowOwnerSettings.load(this).maxSteps) == null) {
                status.text = "Integration überschreitet die Schrittgrenze oder ist ungültig"; return
            }
            if (isDestroyed || token != imageGeneration || goal.text.toString().trim() != text) {
                status.text = "Auftrag inzwischen geändert · nichts gespeichert"; return
            }
            val ok = WorkflowLibrary.integrateLatest(this, key, expected, resultSnapshot, at)
            status.text = if (ok) "Fähigkeit gespeichert · $key erweitert · Entwurf, vor Nutzung testen"
                else "Integration nicht gespeichert · Quelle, Ziel oder Speichergrenze prüfen"
        }
        if (suggested != null) storeDraft(suggested)
        else {
            val positions = (0..original.size).map { at ->
                when (at) {
                    0 -> "Am Anfang"
                    original.size -> "Am Ende anhängen"
                    else -> "Nach Schritt $at · ${original[at - 1].target}"
                }
            }
            AlertDialog.Builder(this).setTitle("Keine eindeutige Anschlussstelle · Position wählen")
                .setItems(positions.toTypedArray()) { _, i -> storeDraft(i) }.setNegativeButton("Abbrechen", null).show()
        }
        return true
    }

    private fun handleLibraryRequest(text: String): Boolean {
        WorkflowNamedActions.insertionName(text)?.let { target ->
            val key = WorkflowNamedActions.matches(saved.all.keys, target).singleOrNull()
            val entry = WorkflowResultStore.history(this, selectedApp).lastOrNull()
            val steps = entry?.let(::historyPlan)
            if (key == null || steps == null || steps.size != 1) {
                status.text = "Eindeutigen Ablaufnamen und einen zuletzt bestätigten Einzelschritt wählen"
            } else chooseScreenshotInsertion(selectedApp, steps, attachmentGeneration, text, key)
            return true
        }
        val request = WorkflowNamedActions.request(text) ?: run {
            val simple = Regex("(?iu)^starte (?:die |den |das )?(.+)$").matchEntire(text.trim()) ?: return false
            val candidate = simple.groupValues[1]
            if (WorkflowNamedActions.matches(saved.all.keys + WorkflowRoutines.keys(this), candidate).isEmpty()) return false
            WorkflowNamedActions.Request(false, candidate)
        }
        if (!WorkflowNamedActions.validName(request.name)) {
            status.text = "Bitte einen eindeutigen Ablaufnamen mit 1–60 Zeichen nennen"; return true
        }
        val matches = WorkflowNamedActions.matches(saved.all.keys, request.name)
        val routines = if (request.save) emptyList() else WorkflowNamedActions.matches(WorkflowRoutines.keys(this), request.name)
        if (matches.size + routines.size > 1) { status.text = "Ablaufname mehrdeutig · gespeicherte Abläufe öffnen"; return true }
        if (routines.size == 1) {
            val key = routines.single()
            val stages = WorkflowRoutines.load(this, key)
            if (stages != null) startRoutine(key, stages) else status.text = "Gespeicherte Routine ungültig"
            return true
        }
        if (request.save) {
            val entry = WorkflowResultStore.history(this, selectedApp).lastOrNull()
            val steps = entry?.let { historyPlan(it) }
            if (steps == null) { status.text = "Letzter Auftrag dieser App nicht vollständig bestätigt · nichts gespeichert"; return true }
            clearAttachment(); revisionBase = null
            commands.setText(WorkflowAiPolicy.commands(steps))
            name.setText(matches.singleOrNull() ?: request.name)
            save(entry)
        } else {
            val key = matches.singleOrNull()
            if (key == null) status.text = "Kein gespeicherter Ablauf mit diesem Namen"
            else if (loadSaved(key)) launch(false, false, "Starte Ablauf $key", true)
        }
        return true
    }

    private fun save(evidence: JSONObject? = null) {
        val plan = valid() ?: return
        val key = name.text.toString().trim()
        if (key.length !in 1..60 || key.any { it.isISOControl() }) { status.text = "Bitte einen kurzen Auftragsnamen angeben"; return }
        if (saved.all.size >= WorkflowOwnerSettings.load(this).maxSavedWorkflows && !saved.contains(key)) {
            status.text = "Eingestellte Speichergrenze erreicht; unter Einstellungen erhöhen oder einen alten Ablauf löschen"; return
        }
        fun write() {
            val data = JSONObject().put("version", 1).put("app", selectedApp).put("commands", commands.text.toString())
            if (evidence != null && historyPlan(evidence) == plan && LocalWorkflow.parse(commands.text.toString(), WorkflowOwnerSettings.load(this).maxSteps) == plan) {
                data.put("verifiedAt",evidence.optLong("at")).put("goal",evidence.optString("request"))
            }
            if (WorkflowLibrary.save(this, key, data)) status.text = "Auftrag lokal gespeichert: $key" else status.text = "Speichern fehlgeschlagen"
        }
        if (saved.contains(key)) AlertDialog.Builder(this).setTitle("Auftrag ersetzen?").setMessage(key)
            .setPositiveButton("Ersetzen") { _, _ -> write() }.setNegativeButton("Abbrechen", null).show() else write()
    }
    private fun savedRecord(key: String): JSONObject? = runCatching {
        val d = JSONObject(saved.getString(key, null) ?: return null)
        require(d.optInt("version") == 1 && LocalWorkflow.allowedApp(d.getString("app")))
        require(LocalWorkflow.parse(d.getString("commands"), WorkflowOwnerSettings.load(this).maxSteps) != null)
        d
    }.getOrNull()

    private fun showLibrary() {
        if (isFinishing || isDestroyed) return
        libraryDialog?.dismiss()
        val layout = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(20,8,20,8) }
        val query = EditText(this).apply { hint = "Name oder App suchen"; setSingleLine() }
        layout.addView(query)
        val count = TextView(this).apply { textSize = 16f }
        layout.addView(count)
        val list = ListView(this)
        layout.addView(list)
        val labels = mutableMapOf<String,String>()
        val rows = saved.all.keys.sorted().map { key ->
            val record = savedRecord(key)
            val app = record?.optString("app").orEmpty()
            val label = labels.getOrPut(app) { if (app.isEmpty()) "" else appName(app) }
            val state = when {
                record == null -> "Ungültig / über Schrittgrenze"
                record.optLong("verifiedAt") > 0 -> "Erfolgreich geprüft"
                else -> "Entwurf / erneut prüfen"
            }
            Triple(key, label, state)
        }
        var dialog: AlertDialog? = null
        fun render() {
            val filter = query.text.toString().trim()
            val visible = rows.filter { it.first.contains(filter, true) || it.second.contains(filter, true) }
            count.text = "${visible.size} von ${rows.size} Abläufen"
            list.adapter = ArrayAdapter(this, android.R.layout.simple_list_item_1,
                visible.map { (key, label, state) -> "$key\n$label · $state" })
            list.setOnItemClickListener { _, _, position, _ ->
                val key = visible[position].first
                if (savedRecord(key) != null) { dialog?.dismiss(); showLibraryItem(key) }
                else count.text = "Ablauf ungültig oder über der eingestellten Schrittgrenze"
            }
        }
        query.addTextChangedListener(object : android.text.TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
            override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) { render() }
            override fun afterTextChanged(s: android.text.Editable?) {}
        })
        render()
        dialog = AlertDialog.Builder(this).setTitle("Arbeitsabläufe").setView(layout)
            .setNegativeButton("Zurück",null).setNeutralButton("Verwalten / löschen") { _, _ -> chooseSaved(true) }.create()
        val opened = dialog ?: return
        libraryDialog = opened
        opened.setOnDismissListener { if (libraryDialog === opened) libraryDialog = null }
        opened.show()
    }

    private fun showLibraryItem(key: String) {
        if (isFinishing || isDestroyed) return
        val d = savedRecord(key) ?: return
        val plan = LocalWorkflow.parse(d.getString("commands"), WorkflowOwnerSettings.load(this).maxSteps) ?: return
        val options = mutableListOf(if (d.optLong("verifiedAt") > 0) "Starten" else "Entwurf testen", "Eingabewert ändern und starten", "Bearbeiten", "Erinnerung planen", "Erinnerung entfernen")
        if (d.has("lastVerified")) options.add("Geprüfte Version wiederherstellen")
        val extractIndex = options.size
        options.add("Einzelschritt als Fähigkeit speichern")
        val insertIndex = options.size
        options.add("Gespeicherte Fähigkeit einfügen / anhängen")
        AlertDialog.Builder(this).setTitle(key).setItems(options.toTypedArray()) { _, i ->
            when (i) {
                0 -> if (loadSaved(key)) launch(false,false,"Starte Ablauf $key",true)
                1 -> {
                    val fields = plan.indices.filter { plan[it].action == WorkflowAction.WRITE }
                    if (fields.isEmpty()) { status.text = "Dieser Ablauf hat keine variablen Eingabefelder"; return@setItems }
                    val fingerprint = WorkflowCenterPolicy.fingerprint(d.getString("app"),d.getString("commands"))
                    AlertDialog.Builder(this).setTitle("Eingabefeld auswählen")
                        .setItems(fields.map { plan[it].target }.toTypedArray()) { _, field ->
                            val index = fields[field]
                            val value = EditText(this).apply { setSingleLine(); setText(plan[index].value); selectAll() }
                            val edit = AlertDialog.Builder(this).setTitle("Neuer Eingabewert").setView(value)
                                .setPositiveButton("Starten",null).setNegativeButton("Abbrechen",null).create()
                            edit.setOnShowListener {
                                edit.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                                    val current = savedRecord(key)
                                    val changed = WorkflowCenterPolicy.replaceValue(plan,index,value.text.toString(),WorkflowOwnerSettings.load(this).maxSteps)
                                    if (changed == null || current == null ||
                                        WorkflowCenterPolicy.fingerprint(current.getString("app"),current.getString("commands")) != fingerprint) {
                                        value.error = "Wert oder gespeicherter Ablauf ungültig"; return@setOnClickListener
                                    }
                                    edit.dismiss()
                                    if (loadSaved(key)) {
                                        commands.setText(WorkflowAiPolicy.commands(changed))
                                        launch(false,false,"Ablauf $key mit neuem Eingabewert",true)
                                    }
                                }
                            }
                            edit.show()
                        }.setNegativeButton("Abbrechen",null).show()
                }
                2 -> { loadSaved(key) }
                3 -> remindWorkflow(key)
                4 -> status.text = if (WorkflowReminders.remove(this,key)) "Erinnerung entfernt" else "Entfernen fehlgeschlagen"
                extractIndex -> saveReusableStep(key, d, plan)
                insertIndex -> insertReusableDraft(key, d, plan)
                5 -> AlertDialog.Builder(this).setTitle("Geprüfte Version wiederherstellen?")
                    .setMessage(d.getJSONObject("lastVerified").getString("commands"))
                    .setPositiveButton("Wiederherstellen") { _, _ ->
                        status.text = if (WorkflowLibrary.restore(this, key, d.toString())) "Geprüfte Version wiederhergestellt"
                            else "Ablauf geändert oder inzwischen ungültig"
                    }.setNegativeButton("Zurück", null).show()
            }
        }.setNegativeButton("Zurück",null).show()
    }

    /** Library editing only. Extracted or combined commands never inherit verification. */
    private fun saveReusableStep(key: String, source: JSONObject, plan: List<WorkflowStep>) {
        if (source.optLong("verifiedAt") <= 0) {
            status.text = "Bitte zuerst den Quellablauf vollständig prüfen"; return
        }
        val labels = plan.mapIndexed { i, step -> "${i + 1}. ${step.action} · ${step.target}" }
        AlertDialog.Builder(this).setTitle("Einzelschritt auswählen").setItems(labels.toTypedArray()) { _, i ->
            val input = EditText(this).apply { setSingleLine(); hint = "Name der Fähigkeit" }
            val commandsText = WorkflowAiPolicy.commands(listOf(plan[i]))
            val dialog = AlertDialog.Builder(this).setTitle("Fähigkeit als neuen Entwurf speichern")
                .setMessage(commandsText + "\n\nEinzelschritt benötigt eine eigene Funktionsprüfung.")
                .setView(input).setPositiveButton("Speichern", null).setNegativeButton("Abbrechen", null).create()
            dialog.setOnShowListener {
                dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                    val newKey = input.text.toString().trim()
                    if (!WorkflowNamedActions.validName(newKey)) {
                        input.error = "Name mit 1–60 Zeichen eingeben"; return@setOnClickListener
                    }
                    val limits = WorkflowOwnerSettings.load(this)
                    val success = synchronized(WorkflowLibrary) {
                        if (saved.getString(key, null) != source.toString() ||
                            WorkflowNamedActions.matches(saved.all.keys + WorkflowRoutines.keys(this), newKey).isNotEmpty() ||
                            saved.all.size >= limits.maxSavedWorkflows ||
                            LocalWorkflow.parse(commandsText, limits.maxSteps) != listOf(plan[i])) false
                        else WorkflowLibrary.save(this, newKey, JSONObject().put("version", 1)
                            .put("app", source.getString("app")).put("goal", newKey)
                            .put("commands", commandsText).put("verifiedAt", 0))
                    }
                    if (!success) { input.error = "Name belegt, Bibliothek voll oder Quelle geändert"; return@setOnClickListener }
                    dialog.dismiss()
                    status.text = "Fähigkeit gespeichert: $newKey · Entwurf"
                    window.decorView.post { if (!isFinishing && !isDestroyed) showLibrary() }
                }
            }
            dialog.show()
        }.setNegativeButton("Abbrechen", null).show()
    }

    private fun insertReusableDraft(key: String, destination: JSONObject, original: List<WorkflowStep>) {
        val app = destination.getString("app")
        val limit = WorkflowOwnerSettings.load(this).maxSteps
        val sources = saved.all.keys.sorted().filter { it != key }.mapNotNull { sourceKey ->
            val record = savedRecord(sourceKey) ?: return@mapNotNull null
            if (record.optString("app") != app) return@mapNotNull null
            val steps = LocalWorkflow.parse(record.getString("commands"), limit) ?: return@mapNotNull null
            if (WorkflowNamedActions.insert(app, app, destination.getString("commands"), steps, original.size, limit) == null)
                return@mapNotNull null
            Triple(sourceKey, record, steps)
        }
        if (sources.isEmpty()) { status.text = "Keine passende gespeicherte Fähigkeit derselben App"; return }
        val labels = sources.map { (sourceKey, record, steps) ->
            "$sourceKey · ${steps.size} Schritte · " + if (record.optLong("verifiedAt") > 0) "geprüft" else "Entwurf"
        }
        AlertDialog.Builder(this).setTitle("Fähigkeit oder Ablauf auswählen").setItems(labels.toTypedArray()) { _, selected ->
            val (sourceKey, source, addition) = sources[selected]
            val suggested = WorkflowNamedActions.suggestedInsertion(original, addition)
            val positions = (0..original.size).map { at ->
                val label = when (at) {
                    0 -> "Ganz am Anfang"
                    original.size -> "Am Ende anhängen"
                    else -> "Nach Schritt $at · ${original[at - 1].target}"
                }
                if (at == suggested) "$label (Vorschlag)" else label
            }
            AlertDialog.Builder(this).setTitle("Einfügeposition wählen").setItems(positions.toTypedArray()) { _, at ->
                val combined = WorkflowNamedActions.insert(app, app, destination.getString("commands"), addition, at,
                    WorkflowOwnerSettings.load(this).maxSteps)
                if (combined == null) { status.text = "Schrittgrenze oder Prüfung fehlgeschlagen"; return@setItems }
                AlertDialog.Builder(this).setTitle("Zusammengefügten Ablauf prüfen")
                    .setMessage(combined + "\n\nDer ursprüngliche Baustein bleibt erhalten. Der erweiterte Ablauf wird als Entwurf gespeichert, nicht ausgeführt.")
                    .setPositiveButton("Entwurf speichern") { _, _ ->
                        val success = synchronized(WorkflowLibrary) {
                            if (saved.getString(key, null) != destination.toString() ||
                                saved.getString(sourceKey, null) != source.toString() ||
                                LocalWorkflow.parse(combined, WorkflowOwnerSettings.load(this).maxSteps) == null) false
                            else WorkflowLibrary.save(this, key, JSONObject().put("version", 1).put("app", app)
                                .put("goal", destination.optString("goal")).put("commands", combined).put("verifiedAt", 0))
                        }
                        status.text = if (success) "Ablauf erweitert · vor Nutzung erneut prüfen" else "Quelle oder Ziel geändert · nichts gespeichert"
                        if (success) window.decorView.post { if (!isFinishing && !isDestroyed) showLibrary() }
                    }.setNegativeButton("Abbrechen", null).show()
            }.setNegativeButton("Abbrechen", null).show()
        }.setNegativeButton("Abbrechen", null).show()
    }

    private fun remindWorkflow(key: String) {
        if (android.os.Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(android.Manifest.permission.POST_NOTIFICATIONS), 708)
            status.text = "Benachrichtigungen erlauben und Zeitplan erneut wählen"; return
        }
        if (getSystemService(android.app.NotificationManager::class.java)?.areNotificationsEnabled() != true) {
            status.text = "Benachrichtigungen in Android erlauben"; return
        }
        val old = WorkflowReminders.time(this,key)?.split(':')
        android.app.TimePickerDialog(this,{ _, h, m ->
            val days = java.time.DayOfWeek.values()
            val selected = BooleanArray(days.size) { WorkflowReminders.days(this, key).contains(days[it].value.toString()) }
            val dialog = AlertDialog.Builder(this).setTitle("An welchen Tagen erinnern?")
                .setMultiChoiceItems(days.map { it.getDisplayName(java.time.format.TextStyle.FULL, java.util.Locale.GERMAN) }
                    .toTypedArray(), selected) { _, index, checked -> selected[index] = checked }
                .setPositiveButton("Speichern", null).setNegativeButton("Zurück", null).create()
            dialog.setOnShowListener {
                dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                    val mask = days.filter { selected[it.ordinal] }.joinToString("") { it.value.toString() }
                    if (mask.isEmpty()) { dialog.setTitle("Mindestens einen Tag auswählen"); return@setOnClickListener }
                    status.text = if (savedRecord(key) != null && WorkflowReminders.save(this,key,h,m,mask))
                        "Erinnerung gespeichert · Android kann sie verzögern" else "Erinnerung nicht gespeichert"
                    dialog.dismiss()
                }
            }
            dialog.show()
        },old?.getOrNull(0)?.toIntOrNull() ?: 8,old?.getOrNull(1)?.toIntOrNull() ?: 0,true).show()
    }

    private fun showCenter() {
        updateRoutineResult()
        val active = routineRun
        val choices = mutableListOf("Neue Routine erstellen", "Gespeicherte Routinen", "Zeitplan anzeigen", "Zeitplan hinzufügen")
        if (active != null) choices.add(0,"Aktive Routine · ${active.name} · ${active.index}/${active.stages.size}")
        AlertDialog.Builder(this).setTitle("Routinen und Zeitplan").setItems(choices.toTypedArray()) { _, i ->
            when (choices[i]) {
                "Neue Routine erstellen" -> buildRoutine(mutableListOf())
                "Gespeicherte Routinen" -> chooseRoutine()
                "Zeitplan anzeigen" -> showSchedules()
                "Zeitplan hinzufügen" -> {
                    val keys = saved.all.keys.sorted().filter { savedRecord(it) != null }
                    if (keys.isEmpty()) status.text = "Zuerst einen Ablauf speichern"
                    else AlertDialog.Builder(this).setTitle("Ablauf für Erinnerung").setItems(keys.toTypedArray()) { _, k -> remindWorkflow(keys[k]) }.setNegativeButton("Zurück",null).show()
                }
                else -> showRoutineProgress()
            }
        }.setNegativeButton("Zurück",null).show()
    }

    private fun showSchedules() {
        val keys = WorkflowReminders.all(this)
        if (keys.isEmpty()) { status.text = "Keine Erinnerungen eingerichtet"; return }
        AlertDialog.Builder(this).setTitle("Geplante Erinnerungen")
            .setItems(keys.map { "${WorkflowReminders.time(this,it)} · ${WorkflowReminders.dayLabel(this,it)} · $it" }.toTypedArray()) { _, i ->
                AlertDialog.Builder(this).setTitle(keys[i]).setItems(arrayOf("Uhrzeit ändern","Entfernen","Ablauf öffnen")) { _, a ->
                    when(a) { 0 -> remindWorkflow(keys[i]); 1 -> { WorkflowReminders.remove(this,keys[i]); showSchedules() }; 2 -> showLibraryItem(keys[i]) }
                }.setNegativeButton("Zurück",null).show()
            }.setNegativeButton("Zurück",null).show()
    }

    private fun buildRoutine(stages: MutableList<WorkflowRoutines.Stage>) {
        val keys = saved.all.keys.sorted().filter { savedRecord(it) != null }
        if (keys.isEmpty()) { status.text = "Zuerst Abläufe speichern"; return }
        val options = if (stages.size < 12) keys else emptyList()
        val builder = AlertDialog.Builder(this).setTitle("Routine · ${stages.size} Abschnitte")
            .setItems(options.map { "$it · " + appName(savedRecord(it)?.optString("app").orEmpty()) }.toTypedArray()) { _, i ->
                val d = savedRecord(options[i]) ?: return@setItems
                stages.add(WorkflowRoutines.Stage(options[i],WorkflowCenterPolicy.fingerprint(d.getString("app"),d.getString("commands"))))
                buildRoutine(stages)
            }.setNegativeButton("Abbrechen",null)
        if (stages.isNotEmpty()) builder.setNeutralButton("Letzten entfernen") { _, _ -> stages.removeAt(stages.lastIndex); buildRoutine(stages) }
        if (stages.size >= 2) builder.setPositiveButton("Routine speichern") { _, _ ->
            val title = EditText(this).apply { hint = "Name der Routine"; setSingleLine() }
            AlertDialog.Builder(this).setTitle(stages.joinToString(" → ") { it.key }).setView(title)
                .setPositiveButton("Speichern") { _, _ ->
                    status.text = if (WorkflowRoutines.save(this,title.text.toString().trim(),stages)) "Routine lokal gespeichert" else "Routine nicht gespeichert · Name oder Speichergrenze prüfen"
                }.setNegativeButton("Abbrechen",null).show()
        }
        builder.show()
    }

    private fun chooseRoutine() {
        val keys = WorkflowRoutines.keys(this)
        if (keys.isEmpty()) { status.text = "Noch keine Routinen"; return }
        AlertDialog.Builder(this).setTitle("Gespeicherte Routinen").setItems(keys.toTypedArray()) { _, i ->
            val key = keys[i]; val stages = WorkflowRoutines.load(this,key) ?: return@setItems
            AlertDialog.Builder(this).setTitle(key).setMessage(stages.mapIndexed { n,s -> "${n+1}. ${s.key}" }.joinToString("\n"))
                .setPositiveButton("Routine starten") { _, _ -> startRoutine(key,stages) }
                .setNeutralButton("Löschen") { _, _ -> AlertDialog.Builder(this).setTitle("Routine löschen?").setPositiveButton("Löschen") { _, _ -> WorkflowRoutines.delete(this,key) }.setNegativeButton("Abbrechen",null).show() }
                .setNegativeButton("Zurück",null).show()
        }.setNegativeButton("Zurück",null).show()
    }

    private fun startRoutine(key: String, stages: List<WorkflowRoutines.Stage>) {
        val resolved = stages.mapNotNull { stage ->
            val d = savedRecord(stage.key) ?: return@mapNotNull null
            val app = d.getString("app"); val raw = d.getString("commands")
            if (WorkflowCenterPolicy.fingerprint(app,raw) != stage.fingerprint) return@mapNotNull null
            val plan = LocalWorkflow.parse(raw,WorkflowOwnerSettings.load(this).maxSteps) ?: return@mapNotNull null
            WorkflowService.ObservationStage(app,plan)
        }
        if (resolved.size != stages.size) { status.text = "Routine geändert · bitte neu zusammenstellen"; return }
        ownerOverride()
        if (resolved.size >= 2 && resolved.all { WorkflowCenterPolicy.automaticStage(it.app,it.steps) } &&
            resolved.sumOf { it.steps.size } <= WorkflowOwnerSettings.load(this).maxSteps) {
            val service = WorkflowService.instance
            status.text = if (service != null && service.beginObservationRoutine(resolved))
                "Automatische Beobachtungsroutine gestartet" else "Routine nicht gestartet · Bedienungshilfe und Entsperrung prüfen"
        } else {
            routineRun = RoutineRun(key,stages)
            showRoutineProgress()
        }
    }

    private fun updateRoutineResult() {
        val run = routineRun ?: return
        if (run.pending.isBlank()) return
        val result = WorkflowResultStore.history(this,"").lastOrNull { it.optString("request") == run.pending }
        if (result == null) {
            val loginPending = WorkflowLoginHandoff.pending(android.os.SystemClock.elapsedRealtime())
            if (!loginPending && WorkflowService.instance?.awaitingReplayResult(run.pending) != true) {
                run.pending = ""
                run.error = "Abschnitt ohne bestätigtes Ergebnis beendet. Routine angehalten."
                status.text = run.error
            }
            return
        }
        val stage = run.stages.getOrNull(run.index) ?: return
        val record = savedRecord(stage.key)
        val app = record?.optString("app")
        if (record != null && app == result.optString("app") &&
            WorkflowCenterPolicy.complete(run.pending, result.optString("request"), stage.fingerprint,
                WorkflowCenterPolicy.fingerprint(record.getString("app"), record.getString("commands")),
                result.optBoolean("success"), result.optInt("confirmed"), result.optInt("total"))) {
            run.index++; run.pending = ""
            status.text = if (run.index == run.stages.size) "Routine abgeschlossen" else "Abschnitt bestätigt · nächsten Abschnitt in Routinen starten"
        } else {
            run.pending = ""; run.error = "Abschnitt nicht bestätigt. Routine angehalten."
            status.text = run.error
        }
    }

    private fun showRoutineProgress() {
        updateRoutineResult()
        val run = routineRun ?: return
        val stage = run.stages.getOrNull(run.index)
        val text = run.stages.mapIndexed { i,s -> (if (i < run.index) "✓ " else if (i == run.index) "→ " else "○ ") + s.key }.joinToString("\n")
        val dialog = AlertDialog.Builder(this).setTitle(run.name)
            .setMessage(text + "\n\n" + when {
                run.error.isNotBlank() -> run.error
                stage == null -> "Routine abgeschlossen"
                run.pending.isNotBlank() -> "Abschnitt läuft oder Ergebnis fehlt. Kein automatischer Wiederholungsstart."
                else -> "Nächster Abschnitt: ${stage.key}. Jeder Abschnitt startet nur auf deinen Tipp."
            }).setNegativeButton("Zurück",null).setNeutralButton("STOPP") { _, _ -> ownerOverride(); refresh() }
        if (stage != null && run.pending.isBlank() && run.error.isBlank()) dialog.setPositiveButton("Abschnitt starten") { _, _ ->
            val d = savedRecord(stage.key)
            if (d == null || WorkflowCenterPolicy.fingerprint(d.getString("app"),d.getString("commands")) != stage.fingerprint) {
                run.error = "Ablauf geändert oder gelöscht. Routine neu zusammenstellen."; status.text = run.error; return@setPositiveButton
            }
            if (loadSaved(stage.key)) {
                run.pending = "Routine " + java.util.UUID.randomUUID().toString()
                launch(false,false,run.pending,true,true)
            }
        }
        dialog.show()
    }

    private fun showWorkflowErrors() {
        val audit = WorkflowLibrary.audit(this)
        val failures = WorkflowResultStore.history(this,"").filter { !it.optBoolean("success") }
            .asReversed().sortedByDescending { it.optLong("at") }
        val event = WorkflowHealth.diagnostic(this)
        val headline = event?.let { e ->
            val code = e.optString("reason")
            "Letzter technischer Status: " + WorkflowErrorTime.stampIso(e.optString("at")) +
                "\n" + e.optString("state") + " · $code\n" + WorkflowCenterPolicy.suggestion(code)
        } ?: "Noch keine technische Diagnose"
        val repair = WorkflowRepair.report(this)?.let {
            val first = it.optInt("firstVersion").takeIf { v -> v > 0 }?.toString() ?: "unbekannt"
            val result = if (it.optString("state") == "DEVICE_CONFIRMED") "Bobs Klick am Gerät bestätigt" else "Geräteprüfung offen"
            "\nFavoriten: ${it.optString("firstReason")} (Version $first) → $result · ${it.optString("lastReason")} (Version ${it.optInt("lastVersion")})"
        }.orEmpty()
        val evidence = event?.takeIf { it.has("favoritesClickAttempts") }?.let {
            val counts = it.optJSONObject("favoritesObservations")
            fun count(key: String) = counts?.optInt(key) ?: 0
            "\nFavoritenversuche: ${it.optInt("favoritesClickAttempts")} · angenommen: ${count("CLICK_ACCEPTED")}" +
                " · Schritte bestätigt: ${it.optInt("confirmed")}/${it.optInt("total")}" +
                " · Reiter unausgewählt: ${count("POST_CLICK_TARGET_UNSELECTED")}" +
                " · Zielinhalt fehlte: ${count("POST_CLICK_DESTINATION_MISSING")}" +
                " · überlappendes Bedienelement beobachtet: ${count("FOCUSED_VISUAL_COMPETING_CONTROL") > 0}"
        }.orEmpty()
        val overview = "$headline$evidence$repair\nBibliothek: ${audit.first} geprüft, ${audit.second} Einträge repariert."
        val shortReport = "BOB · TECHNISCHER KURZBERICHT\nApp-Version beim Abruf: ${runCatching { packageManager.getPackageInfo(packageName, 0).versionCode.toString() }.getOrDefault("unbekannt")}\n$overview"
        if (failures.isEmpty()) {
            AlertDialog.Builder(this).setTitle("Fehlerzentrale").setMessage(overview)
                .setNeutralButton("Weitere Berichte") { _, _ -> showTechnicalReportChoices() }
                .setPositiveButton("Kurzbericht kopieren") { _, _ -> copyWorkflowReport(shortReport) }
                .setNegativeButton("Zurück",null).show(); return
        }
        val dialog = AlertDialog.Builder(this).setTitle("Fehlerzentrale · ${failures.size} im Verlauf")
            .setItems((listOf(overview, "Technischen Kurzbericht · kopieren", "Aktueller Einlesebericht · kopieren", "Testberichte öffnen") + failures.map {
                WorkflowErrorTime.entry(it.optLong("at"), appName(it.optString("app")),
                    WorkflowFailure.code(it.optString("reason")), it.optInt("version"))
            }).toTypedArray()) { _, i ->
                if (i == 0 || i == 1) { copyWorkflowReport(shortReport); return@setItems }
                if (i == 2) { ReaderReportCopy.show(this); return@setItems }
                if (i == 3) { showTestReportMenu(); return@setItems }
                val e = failures[i-4]
                AlertDialog.Builder(this).setTitle("Verbesserungsvorschlag")
                    .setMessage(WorkflowErrorTime.entry(e.optLong("at"), appName(e.optString("app")),
                        WorkflowFailure.code(e.optString("reason")), e.optInt("version")) +
                        "\n\n" + WorkflowResultStore.detail(e) + "\n\n" +
                        WorkflowCenterPolicy.suggestion(WorkflowFailure.code(e.optString("reason"))))
                    .setPositiveButton("Korrektur vormachen") { _, _ ->
                        val app = e.optString("app")
                        if (WorkflowAppRoute.selectable(app)) {
                            ownerOverride()
                            clearAttachment()
                            selectedApp = app
                            revisionBase = null
                            updateAppLabel()
                            renderHistory()
                            updateCloud()
                            startDemonstration()
                        }
                    }.setNeutralButton("Bericht kopieren") { _, _ ->
                        copyWorkflowReport(WorkflowResultStore.detail(e) + "\n\n" +
                            WorkflowCenterPolicy.suggestion(WorkflowFailure.code(e.optString("reason"))))
                    }.setNegativeButton("Schließen",null).show()
            }.setNegativeButton("Zurück",null)
        if (WorkflowRepair.image(this).isFile) dialog.setNeutralButton("Letztes Favoriten-Lernbild") { _, _ ->
            val preview = android.widget.ImageView(this).apply {
                adjustViewBounds = true
                setImageBitmap(android.graphics.BitmapFactory.decodeFile(WorkflowRepair.image(context).path))
            }
            AlertDialog.Builder(this).setTitle("Letztes Favoriten-Lernbild").setView(preview)
                .setPositiveButton("Schließen",null).show()
        }
        dialog.show()
    }

    private fun showTechnicalReportChoices() {
        AlertDialog.Builder(this).setTitle("Weitere Berichte")
            .setItems(arrayOf("Einlesebericht", "Testberichte")) { _, i ->
                if (i == 0) ReaderReportCopy.show(this) else showTestReportMenu()
            }.setNegativeButton("Zurück", null).show()
    }

    private fun chooseSaved(delete: Boolean) {
        val keys = saved.all.keys.sorted()
        if (keys.isEmpty()) { status.text = "Noch keine gespeicherten Aufträge"; return }
        AlertDialog.Builder(this).setTitle(if (delete) "Auftrag löschen" else "Auftrag laden").setItems(keys.toTypedArray()) { _, i ->
            val key = keys[i]
            if (delete) AlertDialog.Builder(this).setTitle("Diesen Auftrag löschen?").setMessage(key)
                .setPositiveButton("Löschen") { _, _ -> saved.edit().remove(key).apply(); WorkflowReminders.remove(this,key); status.text = "Auftrag gelöscht" }.setNegativeButton("Abbrechen", null).show()
            else loadSaved(key)
        }.setNegativeButton("Abbrechen", null).show()
    }
    private fun loadSaved(key: String): Boolean = runCatching {
        val data = JSONObject(saved.getString(key, "")!!)
        require(data.getInt("version") == 1 && LocalWorkflow.allowedApp(data.getString("app")))
        require(LocalWorkflow.parse(data.getString("commands"), WorkflowOwnerSettings.load(this).maxSteps) != null)
        clearAttachment(); selectedApp = data.getString("app"); revisionBase = null; updateAppLabel(); updateCloud()
        autoPrefs.edit().putString("lastApp",selectedApp).apply(); renderHistory()
        commands.setText(data.getString("commands")); goal.setText(data.optString("goal")); name.setText(key); status.text = "Geladen · noch nicht gestartet"; showPanel("Gespeicherten Ablauf prüfen",detailsPanel)
        true
    }.getOrElse { status.text = "Gespeicherter Auftrag ungültig; keine Ausführung"; false }
    private fun launch(observe: Boolean, screenshot: Boolean, displayRequest: String = "", replay: Boolean = false, preserveRoutine: Boolean = false, repairId: String? = null, reportId: String? = null) {
        panelDialog?.dismiss()
        ownerOverride(preserveRoutine)
        if (!observe && PhoneTaskPlanParser.isStop(commands.text.toString())) { refresh(); return }
        val plan = if (observe) null else valid() ?: return
        if (!LocalWorkflow.allowedApp(selectedApp)) { status.text = "Bitte zuerst eine App wählen"; return }
        val app = selectedApp; val title = name.text.toString()
        fun startFailed(reason: String) {
            status.text = reason
            if (reportId != null && plan != null && WorkflowResultStore.byReportId(this,reportId) == null) {
                val stopped = WorkflowRun(app,plan,android.os.SystemClock.elapsedRealtime())
                stopped.stop(reason)
                WorkflowResultStore.record(this,stopped,reason,displayRequest,reportId=reportId)
                renderHistory()
            }
        }
        val service = WorkflowService.instance ?: run { startFailed("Bitte zuerst Bobs Auftrags-Bedienungshilfe aktivieren"); return }
        val intent = packageManager.getLaunchIntentForPackage(selectedApp) ?: run { startFailed("App nicht startbar"); return }
        stopProductReader()
        if (WorkflowRepair.applies(app, plan) && attachmentBitmap != null) {
            if (!WorkflowRepair.rememberImage(this, attachmentBitmap!!)) {
                startFailed("Lernbild konnte nicht lokal gespeichert werden.")
                return
            }
        }
        beginOnCurrentPage(intent, onFailure = { reason ->
            if (reportId != null) startFailed(reason)
            else if (plan != null) {
                val stopped = WorkflowRun(app, plan, android.os.SystemClock.elapsedRealtime())
                stopped.stop(reason)
                if (WorkflowRepair.applies(app, plan)) WorkflowRepair.failed(this, reason)
                WorkflowResultStore.record(this, stopped, reason, displayRequest)
                renderHistory()
            }
        }) {
            if (plan != null) service.beginReplay(app,plan,displayRequest,title,repairId).also {
                if (it && reportId != null) service.attachScreenshotReport(reportId)
            }
            else service.begin(app, plan, screenshot, plan?.let { WorkflowAiPolicy.commands(it) }.orEmpty(), title, displayRequest)
        }
    }
    /** Keep the broker's existing session and current view. Dedicated login/read
     * flows remain separate; generic navigation never loads the local PIN. */
    private fun beginOnCurrentPage(intent: Intent, onFailure: ((String) -> Unit)? = null, begin: () -> Boolean) {
        if (isDestroyed) return
        if (!begin()) { status.text = "Auftrag konnte nicht gestartet werden"; onFailure?.invoke(status.text.toString()); return }
        if (selectedApp == WorkflowAppRoute.DEGIRO) {
            WorkflowService.instance?.useExistingDegiroSession()
            WorkflowService.message = "Vorhandene DEGIRO-Ansicht verwenden · keine erneute Anmeldung"
            status.text = WorkflowService.message
        }
        runCatching {
            startActivity(intent)
            goal.setText(""); clearAttachment()
        }.onFailure {
            WorkflowService.stop()
            status.text = "App konnte nicht geöffnet werden"
            onFailure?.invoke("App konnte nicht geöffnet werden")
        }
    }
    private fun aiStatus(code: String): String = when (code) {
        "gemini-ready" -> "Kostenloser Google Gemini-Zugang konfiguriert · noch keine KI-Anfrage getestet"
        "setup-required" -> "KI-Zugang noch nicht eingerichtet oder deaktiviert. Lokale Aufträge funktionieren weiterhin."
        "daily-limit" -> "Tagesgrenze erreicht · keine weitere KI-Anfrage und keine kostenpflichtige Ausweichlösung"
        "wait-one-minute" -> "Bitte mindestens eine Minute zwischen KI-Anfragen warten"
        "already-requested" -> "Anfrage wurde bereits verarbeitet · keine erneute KI-Abfrage"
        else -> "Kein geprüfter Vorschlag verfügbar · nichts gestartet, kein Anbieterwechsel"
    }
    private fun checkAi() {
        if (!WorkflowSecuritySettings.permitsCloud(WorkflowSecuritySettings.load(this))) {
            status.text = "Besitzer-Hochschutz: Externe KI-Hilfe abgeschaltet"; return
        }
        if (aiBusy) return
        aiBusy = true
        val token = ++aiGeneration
        status.text = "Prüfe Einrichtung ohne Modellaufruf …"
        Thread {
            val result = runCatching { PhoneDiagnostics.workflowPlan(applicationContext, JSONObject().put("version", 1).put("mode", "status")) }
            runOnUiThread {
                aiBusy = false
                if (!isDestroyed && token == aiGeneration)
                    status.text = result.fold({ aiStatus(it.optString("status")) }, { "Zugang nicht erreichbar; Bob-Handy-Kopplung und Verbindung prüfen" })
            }
        }.start()
    }
    private fun propose() {
        if (!WorkflowSecuritySettings.permitsCloud(WorkflowSecuritySettings.load(this))) {
            status.text = "Besitzer-Hochschutz: Externe KI-Hilfe abgeschaltet"; return
        }
        if (aiBusy) { status.text = "Eine Anfrage läuft bereits"; return }
        val app = selectedApp
        val task = goal.text.toString().trim()
        if (!LocalWorkflow.allowedApp(app) || !WorkflowAiPolicy.safe(task, 500)) {
            status.text = "App und kurzen Auftrag angeben; keine privaten Daten, Zugangsdaten oder geschützten Aktionen"; return
        }
        WorkflowLibrary.match(this, app, task)?.let {
            name.setText(it.first); commands.setText(it.second)
            status.text = "Erfolgreichen lokalen Ablauf geladen · keine KI-Anfrage. Mit Auftrag starten ausführen."; return
        }
        val frame = WorkflowService.observation
        if (frame == null || frame.app != app || LocalWorkflow.protected(frame) ||
            android.os.SystemClock.elapsedRealtime() - WorkflowService.observationAt !in 0..60_000) {
            status.text = "Zuerst Bildschirm lernen starten, gewünschte Ansicht öffnen und innerhalb einer Minute zu Bob zurückkehren"; return
        }
        val candidates = WorkflowAiPolicy.context(frame.nodes)
        if (candidates.isEmpty()) { status.text = "Keine geeigneten Beschriftungen für eine KI-Anfrage"; return }
        val chosen = BooleanArray(candidates.size)
        AlertDialog.Builder(this).setTitle("Welche Texte darf Google Gemini sehen?")
            .setMultiChoiceItems(candidates.map { it.label + " · " + it.id }.toTypedArray(), chosen) { _, i, value -> chosen[i] = value }
            .setPositiveButton("Vorschau") { _, _ ->
                val nodes = candidates.filterIndexed { i, _ -> chosen[i] }
                if (nodes.size !in 1..24) { status.text = "Bitte 1 bis 24 notwendige Beschriftungen auswählen"; return@setPositiveButton }
                val array = JSONArray()
                nodes.forEach { array.put(JSONObject().put("label", it.label).put("id", it.id).put("editable", it.editable).put("clickable", it.clickable)) }
                val body = JSONObject().put("version", 1).put("requestId", java.util.UUID.randomUUID().toString().replace("-", ""))
                    .put("consent", WorkflowAiPolicy.CONSENT).put("app", app).put("goal", task).put("nodes", array)
                val preview = "Nur der folgende Auftrag und die ausgewählten Beschriftungen gehen über Bob an Google Gemini. Prüfe, dass keine persönlichen Daten enthalten sind. Keine Bilder oder Feldinhalte werden angehängt. Die Texte werden bei Google verarbeitet.\n\n" +
                    JSONObject().put("goal", task).put("nodes", array).toString(2)
                AlertDialog.Builder(this).setTitle("Eine KI-Anfrage freigeben").setMessage(preview)
                    .setPositiveButton("Einmal an Google Gemini senden") { _, _ ->
                        if (selectedApp == app && goal.text.toString().trim() == task) requestPlan(body, nodes, app, task)
                        else status.text = "Auftrag geändert · bitte neu vorbereiten"
                    }.setNegativeButton("Abbrechen", null).show()
            }.setNegativeButton("Abbrechen", null).show()
    }
    private fun requestPlan(body: JSONObject, nodes: List<WorkflowNode>, app: String, task: String) {
        if (aiBusy) return
        aiBusy = true
        val token = ++aiGeneration
        val epoch = WorkflowService.epoch
        status.text = "KI schlägt Schritte vor · Bob führt noch nichts aus …"
        Thread {
            val result = runCatching {
                val response = PhoneDiagnostics.workflowPlan(applicationContext, body)
                if (response.optString("status") != "proposal") return@runCatching Pair(response.optString("status"), "")
                require(response.getBoolean("ok") && !response.getBoolean("paidFallback") &&
                    response.getString("requestId") == body.getString("requestId"))
                val raw = response.getJSONArray("steps")
                require(raw.length() in 1..12)
                val steps = (0 until raw.length()).map {
                    val s = raw.getJSONObject(it)
                    require(s.keys().asSequence().toSet() == setOf("action", "target", "value", "expected"))
                    listOf("action", "target", "value", "expected").forEach { key -> require(s.get(key) is String) }
                    WorkflowStep(WorkflowAction.valueOf(s.getString("action")), s.getString("target"), s.getString("value"), s.getString("expected"))
                }
                require(WorkflowAiPolicy.valid(task, nodes, steps))
                Pair("proposal", WorkflowAiPolicy.commands(steps))
            }
            runOnUiThread {
                aiBusy = false
                if (!isDestroyed && token == aiGeneration && epoch == WorkflowService.epoch &&
                    app == selectedApp && task == goal.text.toString().trim()) {
                    val answer = result.getOrNull()
                    if (answer?.first == "proposal") {
                        commands.setText(answer.second)
                        if (name.text.isBlank()) name.setText(task.take(60))
                        status.text = "Vorschlag lokal geprüft. Schritte prüfen und Auftrag starten. Erst bestätigter Erfolg wird automatisch gespeichert."
                    } else status.text = aiStatus(answer?.first.orEmpty())
                }
            }
        }.start()
    }
    private fun composeStep(initialTarget: String) {
        val layout = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(24, 8, 24, 8) }
        val kind = Spinner(this).apply {
            adapter = ArrayAdapter(this@WorkflowActivity, android.R.layout.simple_spinner_dropdown_item,
                listOf("Schaltfläche antippen", "Text oder Zahl eintragen", "Auf Text warten"))
            layout.addView(this)
        }
        val target = EditText(this).apply { hint = "Beschriftung oder Feld-ID"; setText(initialTarget); layout.addView(this) }
        val value = EditText(this).apply { hint = "Einzutragender Text oder Zahl"; layout.addView(this) }
        val expected = EditText(this).apply { hint = "Welcher neue Text erscheint nach dem Tippen?"; layout.addView(this) }
        val help = TextView(this).apply { layout.addView(this) }
        kind.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onNothingSelected(parent: AdapterView<*>?) {}
            override fun onItemSelected(parent: AdapterView<*>?, view: android.view.View?, position: Int, id: Long) {
                value.visibility = if (position == 1) android.view.View.VISIBLE else android.view.View.GONE
                expected.visibility = if (position == 0) android.view.View.VISIBLE else android.view.View.GONE
                help.text = if (position == 1) "Bob ersetzt den Feldinhalt und prüft anschließend den exakten Wert."
                    else "Bob sucht das Ziel auf dem aktuellen Bildschirm. Bei Mehrdeutigkeit oder fehlender Bestätigung stoppt er."
            }
        }
        val dialog = AlertDialog.Builder(this).setTitle("Schritt zur Auftragsfolge hinzufügen").setView(layout)
            .setPositiveButton("Hinzufügen", null).setNegativeButton("Abbrechen", null).create()
        dialog.setOnShowListener {
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                val action = listOf(WorkflowAction.CLICK, WorkflowAction.WRITE, WorkflowAction.WAIT)[kind.selectedItemPosition]
                val line = WorkflowComposer.command(action, target.text.toString(), value.text.toString(), expected.text.toString())
                val combined = line?.let { commands.text.toString().trim().let { old -> if (old.isEmpty()) it else old + "\n" + it } }
                if (combined == null || LocalWorkflow.parse(combined, WorkflowOwnerSettings.load(this).maxSteps) == null) {
                    help.text = "Bitte Ziel und benötigten Wert bzw. Ergebnistext angeben. Höchstens zwölf Schritte; keine geschützten Aktionen."
                } else {
                    commands.setText(combined); status.text = "Schritt hinzugefügt · noch nicht ausgeführt"
                    dialog.dismiss()
                }
            }
        }
        dialog.show()
    }
    private fun teach() {
        val frame = WorkflowService.observation?.takeIf { it.app == selectedApp } ?: run { status.text = "Zuerst Bildschirm lernen starten und zur gewünschten Ansicht wechseln"; return }
        val nodes = frame.nodes.filter { (it.clickable || it.editable) && (it.id.isNotBlank() || LocalWorkflow.safeText(it.label)) }.take(80)
        AlertDialog.Builder(this).setTitle("Ziel auswählen").setItems(nodes.map { "${it.label} · ${it.id}" }.toTypedArray()) { _, i ->
            val n = nodes[i]; val target = n.id.ifBlank { n.label }
            val line = if (n.editable) "Schreibe \"TEXT\" in \"$target\"" else "Tippe auf \"$target\" -> \"ERGEBNISTEXT\""
            commands.append((if (commands.text.isBlank()) "" else "\n") + line)
            status.text = "Schritt vorbereitet: TEXT / ERGEBNISTEXT durch deinen gewünschten Inhalt ersetzen"
        }.setNegativeButton("Abbrechen", null).show()
    }
    override fun onActivityResult(request: Int, result: Int, data: Intent?) {
        super.onActivityResult(request, result, data)
        if (request == 108) {
            val batch = data?.getStringExtra(ProductReadActivity.EXTRA_REVIEW_BATCH)
            val revision = data?.getIntExtra(ProductReadActivity.EXTRA_REVIEW_REVISION, -1) ?: -1
            reviewAutoVersion = batch?.takeIf { it.matches(Regex("[a-f0-9]{32}")) && revision > 0 }
                ?.let { WorkflowReviewGoals.EvidenceVersion(it, revision, true) }
            reviewReturned = result == RESULT_OK && reviewTicket != null &&
                (data == null || reviewAutoVersion != null)
            if (!reviewReturned) { reviewTicket = null; reviewAutoVersion = null }
            return
        }
        if (result != RESULT_OK) return
        when (request) {
            105 -> data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull()?.let {
                if (PhoneTaskPlanParser.isStop(it)) { ownerOverride(); refresh() }
                else { goal.setText(it); status.text = "Diktat übernommen · Screenshot optional" }
            }
            101 -> data?.data?.let { readImage(it) }
            106 -> data?.data?.let { readImage(it, true) }
            107 -> data?.data?.let { uri ->
                val prompt = expectedPrompt
                if (prompt != null) prompt.readImage(uri) else status.text = "Ergebnisrückfrage wurde beendet. Den erhaltenen Auftrag erneut senden und Ergebnisbild auswählen."
            }
            102 -> data?.data?.let { tree ->
                val query = EditText(this).apply { hint = "Dateiname oder Teil davon; leer = alle JSON-Dateien" }
                AlertDialog.Builder(this).setTitle("JSON suchen").setView(query).setPositiveButton("Suchen") { _, _ -> searchJson(tree, query.text.toString()) }.setNegativeButton("Abbrechen", null).show()
            }
            104 -> {
                val spoken = data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull().orEmpty()
                val key = saved.all.keys.singleOrNull { LocalWorkflow.normalize(it) == LocalWorkflow.normalize(spoken) }
                if (PhoneTaskPlanParser.isStop(spoken)) { ownerOverride(); refresh() }
                else if (key != null && loadSaved(key)) launch(false, false)
                else status.text = "Kein eindeutiger gespeicherter Auftragsname erkannt; nichts gestartet"
            }
            103 -> data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull()?.let {
                if (PhoneTaskPlanParser.isStop(it)) { ownerOverride(); refresh(); return }
                if (it.length <= 500) commands.append((if (commands.text.isBlank()) "" else "\n") + it)
                status.text = "Diktat übernommen. Vor dem Start prüfen; Anführungszeichen und erwartetes Ergebnis gegebenenfalls ergänzen."
            }
        }
    }
    private fun readImage(uri: Uri, attachment: Boolean = false) {
        if (attachment) { clearAttachment(); attachmentUri = uri; attachmentBusy = true; attachmentStatus.visibility = android.view.View.VISIBLE; attachmentRemove.visibility = android.view.View.VISIBLE; attachmentStatus.text = "Screenshot wird lokal gelesen …" }
        val attachmentToken = attachmentGeneration
        val token = ++imageGeneration
        status.text = "Screenshot wird lokal gelesen …"
        val reader = TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS)
        val bitmap = runCatching {
            val options = android.graphics.BitmapFactory.Options().apply { inJustDecodeBounds = true }
            contentResolver.openInputStream(uri)?.use { android.graphics.BitmapFactory.decodeStream(it, null, options) }
            require(options.outWidth in 1..30000 && options.outHeight in 1..30000)
            var sample = 1
            while (options.outWidth / sample > 2048 || options.outHeight / sample > 2048) sample *= 2
            options.inJustDecodeBounds = false; options.inSampleSize = sample
            contentResolver.openInputStream(uri)?.use { android.graphics.BitmapFactory.decodeStream(it, null, options) } ?: error("image")
        }.getOrElse {
            reader.close(); status.text = "Bild konnte nicht geöffnet werden"
            if (attachment) { attachmentBusy = false; attachmentStatus.text = "Bild nicht lesbar · erneut anhängen oder entfernen" }
            return
        }
        if (attachment) {
            attachmentBitmap = bitmap; attachmentPreview.setImageBitmap(bitmap)
            attachmentPreview.visibility = android.view.View.VISIBLE
        }
        val image = InputImage.fromBitmap(bitmap, 0)
        reader.process(image).addOnSuccessListener {
            if ((if (attachment) attachmentToken == attachmentGeneration else token == imageGeneration) && !isDestroyed) {
                if (attachment) {
                    attachmentBoxes = it.textBlocks.flatMap { block -> block.lines }.groupBy { line -> line.text.trim() }
                        .mapNotNull { (text, lines) -> lines.singleOrNull()?.boundingBox?.let { box -> text to android.graphics.Rect(box) } }.toMap()
                    attachmentLabels = it.textBlocks.flatMap { block -> block.lines }.map { line -> line.text.trim() }
                        .filter { label -> WorkflowComposer.validText(label) }.distinct().take(80)
                    attachmentBusy = false
                    attachmentStatus.text = if (attachmentLabels.isEmpty()) "Keine Beschriftungen erkannt · anderes Bild anhängen oder entfernen"
                        else "Screenshot gelesen · Auftrag schreiben und Senden"
                    val queued = pendingScreenshotSend
                    pendingScreenshotSend = null
                    if (queued != null && queued.first == attachmentGeneration && queued.second == goal.text.toString().trim()) sendMessage()
                    return@addOnSuccessListener
                }
                output.text = "Screenshot-Text (OCR, ungeprüft):\n${it.text.take(20_000)}"
                val labels = it.textBlocks.flatMap { block -> block.lines }.map { line -> line.text.trim() }
                    .filter { label -> WorkflowComposer.validText(label) }.distinct().take(80)
                status.text = "Screenshot lokal gelesen · Ziel auswählen, noch keine Ausführung"
                if (labels.isEmpty()) status.text = "Keine lesbare Beschriftung gefunden. Ziel über Schritt hinzufügen beschreiben."
                else AlertDialog.Builder(this).setTitle("Welche Beschriftung aus dem Screenshot?")
                    .setItems(labels.toTypedArray()) { _, i -> composeStep(labels[i]) }
                    .setNegativeButton("Abbrechen", null).show()
            }
        }.addOnFailureListener {
            if (attachment && attachmentToken == attachmentGeneration) {
                attachmentBusy = false; pendingScreenshotSend = null; attachmentStatus.text = "Texterkennung fehlgeschlagen · erneut anhängen oder entfernen"
            } else if (!attachment && token == imageGeneration) status.text = "Texterkennung fehlgeschlagen"
        }.addOnCompleteListener {
            reader.close()
            if (!attachment || attachmentBitmap !== bitmap) bitmap.recycle()
        }
    }
    private fun reviewDemonstration(draft: List<WorkflowStep>, choices: Map<Int, List<String>>) {
        val plan = draft.toMutableList()
        val app = selectedApp; val token = imageGeneration
        fun label(step: WorkflowStep) = if (step.target.contains(":id/")) {
            if (step.action == WorkflowAction.WRITE) "gezeigtes Eingabefeld" else "gezeigte Schaltfläche"
        } else step.target
        fun current() = app == selectedApp && token == imageGeneration && !isDestroyed
        fun ready() {
            if (!current()) return
            commands.setText(WorkflowAiPolicy.commands(plan))
            val proposed = plan.lastOrNull { it.action == WorkflowAction.WRITE }?.let { "${it.value} eingeben" }
                ?: "Weg zu ${label(plan.last())}"
            var suggested = proposed.take(50); var suffix = 2
            while (saved.contains(suggested)) suggested = proposed.take(50) + " (${suffix++})"
            val title = EditText(this).apply { setSingleLine(); setText(suggested); hint = "Name des Ablaufs" }
            val summary = plan.joinToString("\n") { step -> when(step.action) {
                WorkflowAction.CLICK -> "• ${label(step)} antippen"
                WorkflowAction.WRITE -> "• ${step.value} in ${label(step)} eintragen"
                WorkflowAction.WAIT -> "• Auf ${step.target} warten"
            } }
            val layout = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(24, 8, 24, 8)
                addView(TextView(this@WorkflowActivity).apply { text = summary + "\n\nBob testet den Ablauf erst nach deinem Start. Ein gespeicherter Entwurf gilt noch nicht als erfolgreich gelernt." })
                addView(title)
            }
            val dialog = AlertDialog.Builder(this).setTitle("Weg aufgezeichnet · bereit zum Test")
                .setView(ScrollView(this).apply { addView(layout) })
                .setPositiveButton("Speichern und testen", null).setNeutralButton("Nur speichern", null)
                .setNegativeButton("Abbrechen", null).create()
            panelDialog = dialog
            dialog.setOnShowListener {
                fun store(start: Boolean) {
                    if (!current()) { dialog.dismiss(); return }
                    val key = title.text.toString().trim()
                    if (key.length !in 1..60 || key.any { it.isISOControl() }) { title.error = "Bitte einen kurzen Namen wählen"; return }
                    if (saved.contains(key)) { title.error = "Name bereits vergeben · bitte anderen Namen wählen"; return }
                    if (saved.all.size >= WorkflowOwnerSettings.load(this).maxSavedWorkflows) {
                        title.error = "Speichergrenze erreicht · unter Einstellungen erhöhen oder alten Ablauf löschen"; return
                    }
                    if (valid() == null) return
                    val data = JSONObject().put("version",1).put("app",app).put("commands",commands.text.toString())
                    if (!WorkflowLibrary.save(this, key, data)) { title.error = "Speichern fehlgeschlagen"; return }
                    name.setText(key); WorkflowDraftStore.clear(this); shownDemonstration = null; dialog.dismiss()
                    status.text = "Gespeichert: $key · noch nicht erfolgreich getestet"
                    if (start) launch(false,false,key,true)
                }
                dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener { store(true) }
                dialog.getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener { store(false) }
            }
            dialog.show()
        }
        fun resolve(index: Int) {
            if (!current()) return
            if (index >= plan.size) { ready(); return }
            val step = plan[index]
            if (step.action == WorkflowAction.WRITE && step.value == "TEXT") {
                val input = EditText(this).apply { hint = "Was soll in ${label(step)} stehen?" }
                val dialog = AlertDialog.Builder(this).setTitle("Eingabe ergänzen").setView(input)
                    .setPositiveButton("Weiter", null).setNegativeButton("Abbrechen", null).create()
                panelDialog = dialog
                dialog.setOnShowListener { dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                    val value = input.text.toString()
                    if (!current()) { dialog.dismiss(); return@setOnClickListener }
                    if (!WorkflowComposer.validText(value)) { input.error = "Bitte einen gültigen Eingabewert angeben"; return@setOnClickListener }
                    plan[index] = step.copy(value=value); dialog.dismiss(); resolve(index+1)
                } }; dialog.show(); return
            }
            if (step.expected != "ERGEBNISTEXT") { resolve(index+1); return }
            fun screenshot() {
                if (!current()) return
                expectedPrompt?.dismiss()
                expectedPrompt = WorkflowExpectedResultDialog(this,step.target,emptyList(),::current,
                    pickImage = { startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).apply { type="image/*"; addCategory(Intent.CATEGORY_OPENABLE) },107) },
                    submit = { command -> LocalWorkflow.parse(command, WorkflowOwnerSettings.load(this).maxSteps)?.singleOrNull()?.let { plan[index]=it; resolve(index+1) } })
                expectedPrompt!!.show()
            }
            val labels = choices[index].orEmpty().filter(WorkflowComposer::validText).distinct()
            if (labels.isEmpty()) { screenshot(); return }
            panelDialog = AlertDialog.Builder(this).setTitle("Nach ${label(step)}: Woran erkenne ich das Ziel?")
                .setItems(labels.toTypedArray()) { _, chosen -> if (current()) { plan[index]=step.copy(expected=labels[chosen]); resolve(index+1) } }
                .setNeutralButton("Screenshot / Text") { _, _ -> screenshot() }
                .setNegativeButton("Abbrechen", null).create()
            panelDialog?.show()
        }
        resolve(0)
    }
    private fun startDemonstration() {
        if (!LocalWorkflow.allowedApp(selectedApp)) { status.text = "Bitte zuerst eine App auswählen"; return }
        val app = selectedApp
        AlertDialog.Builder(this).setTitle("Ablauf einmal vormachen")
            .setMessage("Bob zeichnet deine Klicks und Texteingaben nur in dieser App lokal auf, höchstens zwölf Schritte und drei Minuten. Zurück zu Bob beendet die Aufzeichnung. Danach zeigt Bob dir eine kurze Zusammenfassung. Nur bei unklaren Ergebnissen wählst du einen erkannten Text oder einen Screenshot aus. Während des Vormachens führt Bob nichts selbst aus.")
            .setPositiveButton("Vormachen starten") { _, _ ->
                if (app != selectedApp) return@setPositiveButton
                ownerOverride()
                val service = WorkflowService.instance
                val intent = packageManager.getLaunchIntentForPackage(app)
                if (service == null || intent == null) { status.text = "Bedienungshilfe aktivieren und eine startbare App wählen"; return@setPositiveButton }
                if (service.beginDemonstration(app)) runCatching { startActivity(intent); goal.setText(""); clearAttachment() }.onFailure { WorkflowService.stop(); status.text = "App konnte nicht geöffnet werden" }
            }.setNegativeButton("Abbrechen", null).show()
    }
    private fun askScreenshotTarget(labels: List<String>, chosen: (String) -> Unit) {
        val layout = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(20, 8, 20, 8) }
        val selector = Spinner(this).apply {
            adapter = ArrayAdapter(this@WorkflowActivity, android.R.layout.simple_spinner_dropdown_item, labels)
            layout.addView(this)
        }
        val preview = ImageView(this).apply { adjustViewBounds = true; maxHeight = 360; contentDescription = "Bildstelle zum ausgewählten Ziel"; layout.addView(this) }
        var cropped: android.graphics.Bitmap? = null
        selector.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onNothingSelected(parent: AdapterView<*>?) {}
            override fun onItemSelected(parent: AdapterView<*>?, view: android.view.View?, position: Int, id: Long) {
                preview.setImageDrawable(null); if (cropped !== attachmentBitmap) cropped?.recycle(); cropped = null
                val bitmap = attachmentBitmap ?: return
                val box = attachmentBoxes[labels[position]]
                if (box == null) preview.setImageBitmap(bitmap)
                else {
                    val left = (box.left - 24).coerceAtLeast(0); val top = (box.top - 24).coerceAtLeast(0)
                    val right = (box.right + 24).coerceAtMost(bitmap.width); val bottom = (box.bottom + 24).coerceAtMost(bitmap.height)
                    if (right > left && bottom > top) {
                        cropped = android.graphics.Bitmap.createBitmap(bitmap, left, top, right - left, bottom - top)
                        preview.setImageBitmap(cropped)
                    }
                }
            }
        }
        val dialog = AlertDialog.Builder(this).setTitle("Meinst du diese Bildstelle?").setView(layout)
            .setPositiveButton("Dieses Ziel verwenden") { _, _ -> chosen(labels[selector.selectedItemPosition]) }
            .setNegativeButton("Abbrechen", null).create()
        dialog.setOnDismissListener { preview.setImageDrawable(null); if (cropped !== attachmentBitmap) cropped?.recycle() }
        dialog.show()
    }
    private fun teachSymbol() {
        if (!LocalWorkflow.allowedApp(selectedApp)) { status.text = "Bitte zuerst eine App auswählen"; return }
        val bitmap = attachmentBitmap ?: run { status.text = "Bitte zuerst einen Screenshot anhängen"; return }
        val app = selectedApp; val token = attachmentGeneration
        val layout = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(20, 8, 20, 8) }
        layout.addView(TextView(this).apply { text = "Ziehe einen engen Rahmen um das Symbol. Gespeichert wird nur sein lokales Bildmuster für diese App, nicht der ganze Screenshot." })
        val crop = WorkflowSymbolCrop(this, bitmap)
        layout.addView(crop, LinearLayout.LayoutParams(-1, (360 * resources.displayMetrics.density).toInt()))
        layout.addView(TextView(this).apply { text = "Zum Vergrößern + oder zwei Finger nutzen. Rahmen innen verschieben, an den Ecken seine Größe ändern." })
        layout.addView(LinearLayout(this).apply {
            listOf("−" to { crop.zoomBy(1f / 1.5f) }, "+" to { crop.zoomBy(1.5f) }, "Neu markieren" to { crop.resetSelection() }).forEach { (title, action) ->
                addView(Button(this@WorkflowActivity).apply { text = title; isAllCaps = false; setOnClickListener { action() } }, LinearLayout.LayoutParams(0, -2, 1f))
            }
        })
        val meaning = EditText(this).apply { hint = "Bedeutung / Name, z. B. Suche"; layout.addView(this) }
        val expected = EditText(this).apply { hint = "Was erscheint nach dem Tippen? Z. B. Suchfeld"; layout.addView(this) }
        val help = TextView(this).apply { layout.addView(this) }
        val dialog = AlertDialog.Builder(this).setTitle("Bob ein Symbol erklären")
            .setView(ScrollView(this).apply { addView(layout) }).setPositiveButton("Lernen", null).setNegativeButton("Abbrechen", null).create()
        dialog.setOnShowListener {
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                if (app != selectedApp || token != attachmentGeneration) { dialog.dismiss(); return@setOnClickListener }
                val box = crop.box()
                val pattern = box?.let { WorkflowSymbolMatch.pattern(WorkflowSymbols.gray(bitmap), bitmap.width, bitmap.height, it) }
                val name = meaning.text.toString().trim(); val result = expected.text.toString().trim()
                if (pattern == null || !WorkflowComposer.validText(name) || name.length > 60 || !WorkflowComposer.validText(result)) {
                    help.text = "Bitte ein deutliches Symbol eng einrahmen und Bedeutung sowie erwarteten Text angeben."
                } else {
                    val symbol = LearnedSymbol(name, result, pattern)
                    if (WorkflowSymbols.save(this, app, symbol)) {
                        goal.setText("Tippe auf $name")
                        status.text = "Symbol für diese App gelernt · mit Senden testen. Erst ein bestätigtes Ergebnis gilt als erfolgreich."
                        dialog.dismiss()
                    } else help.text = "Speichern fehlgeschlagen oder 20 Symbole gespeichert. Bitte ein altes Symbol vergessen."
                }
            }
        }
        dialog.show()
    }
    private fun manageSymbols() {
        val app = selectedApp
        val symbols = WorkflowSymbols.list(this, app)
        if (symbols.isEmpty()) { status.text = "Für diese App sind noch keine Symbole gelernt"; return }
        AlertDialog.Builder(this).setTitle("Symbole dieser App")
            .setItems(symbols.map { it.name + if (it.verifiedAt > 0) " · erfolgreich geprüft" else " · noch nicht geprüft" }.toTypedArray()) { _, i ->
                val symbol = symbols[i]
                AlertDialog.Builder(this).setTitle(symbol.name).setMessage("Nach dem Tippen erwartet Bob: ${symbol.expected}")
                    .setPositiveButton("Auftrag übernehmen") { _, _ -> if (app == selectedApp) goal.setText("Tippe auf ${symbol.name}") }
                    .setNeutralButton("Vergessen") { _, _ ->
                        ownerOverride(); WorkflowSymbols.forget(this, app, symbol.name); status.text = "Symbol vergessen"
                    }.setNegativeButton("Abbrechen", null).show()
            }.setNegativeButton("Schließen", null).show()
    }
    private fun clearAttachment() {
        pendingScreenshotSend = null
        attachmentGeneration++; attachmentBusy = false; attachmentUri = null; attachmentLabels = emptyList(); attachmentBoxes = emptyMap()
        attachmentPreview.setImageDrawable(null); attachmentPreview.visibility = android.view.View.GONE
        attachmentBitmap = null
        attachmentStatus.text = ""
        attachmentStatus.visibility = android.view.View.GONE; attachmentRemove.visibility = android.view.View.GONE
    }
    private fun sendMessage() {
        reviewTicket = null; reviewReturned = false; reviewAutoVersion = null
        val text = goal.text.toString().trim()
        // A report is observation only; do not cancel an active reader to show it.
        if (attachmentUri == null) {
            val reviewGoal = WorkflowReviewGoals.resolve(text)
            if (reviewGoal != null) {
                showProductEvidence(reviewGoal)
                return
            }
        }
        val editing = revisionBase; revisionBase = null
        panelDialog?.dismiss()
        ownerOverride()
        if (PhoneTaskPlanParser.isStop(text)) { refresh(); return }
        if (text.isBlank()) { status.text = "Was soll Bob mit dem Screenshot tun? Bitte einen Auftrag eingeben."; return }
        if (attachmentUri != null) { prepareScreenshotInstruction(text); return }
        if (WorkflowNamedActions.portfolioRequest(text) || LocalWorkflow.normalize(text).trimEnd('?', '.') in setOf("was hat sich seit meiner letzten prüfung geändert", "was hat sich in meinem depot geändert")) { openPortfolio(); return }
        if (handleIntegrationRequest(text) || planLocalRoutine(text) || handleLibraryRequest(text)) return
        val productCheck = WorkflowAppRoute.capability(text)
        if (productCheck != null && (productCheck.title == "Zehn Goldprodukte prüfen" ||
                (productCheck.title == "Bob starten" && selectedApp.isBlank()))) {
            startActivity(Intent(this, ProductReadActivity::class.java).putExtra(ProductReadActivity.EXTRA_CAPABILITY, productCheck.title))
            return
        }
        if (selectedApp == WorkflowAppRoute.DEGIRO) {
            DegiroGoal.productIsin(text)?.let { isin ->
                startActivity(Intent(this, ProductReadActivity::class.java)
                    .putExtra(ProductReadActivity.EXTRA_GOAL_QUERY, isin))
                goal.setText(""); goal.hint = "Was soll Bob tun?"; clearAttachment()
                return
            }
            if (DegiroGoal.needsProductIsin(text)) {
                goal.setText(""); goal.hint = "ISIN des Produkts eingeben"
                status.text = "Welche ISIN? Danach übernimmt Bob DEGIRO-Anmeldung, Suche und Produktöffnung."
                goal.requestFocus()
                return
            }
            if (DegiroGuide.requested(text)) { showDegiroGuide(); return }
            if (WorkflowAppRoute.asksCapabilities(text)) { showDegiroCapabilities(); return }
            WorkflowAppRoute.capability(text)?.let { capability ->
                // Local owner request only: reuse built-in handlers, never cloud planning.
                startActivity(Intent(this, ProductReadActivity::class.java)
                    .putExtra(ProductReadActivity.EXTRA_CAPABILITY, capability.title))
                goal.setText(""); clearAttachment()
                return
            }
        }
        if (WorkflowRevision.requested(text)) {
            val previous = editing ?: WorkflowResultStore.previous(this, selectedApp)
            val changed = previous?.let { WorkflowRevision.apply(text, it) }
            if (changed == null) {
                val choices = previous?.indices?.filter { WorkflowRevision.apply(text, previous, it) != null }.orEmpty()
                if (previous != null && choices.size > 1) {
                    val app = selectedApp; val token = imageGeneration
                    AlertDialog.Builder(this).setTitle("Welches Eingabefeld soll ich ändern?")
                        .setItems(choices.map { previous[it].target }.toTypedArray()) { _, i ->
                            if (app == selectedApp && token == imageGeneration && text == goal.text.toString().trim()) {
                                WorkflowRevision.apply(text, previous, choices[i])?.let { plan -> commands.setText(WorkflowAiPolicy.commands(plan)); launch(false, false, text, true) }
                            }
                        }.setNegativeButton("Abbrechen", null).show()
                    return
                }
                status.text = "Änderung nicht eindeutig: Es braucht einen erfolgreich geprüften Auftrag dieser App mit genau einem passenden Eingabewert. Bitte Feld und Wert ausdrücklich angeben."
                return
            }
            commands.setText(WorkflowAiPolicy.commands(changed)); launch(false, false, text, true); return
        }
        WorkflowSymbols.plan(this, selectedApp, text)?.let {
            commands.setText(WorkflowAiPolicy.commands(it)); launch(false, false, text); return
        }
        startAutomatic()
    }

    private fun prepareScreenshotInstruction(text: String) {
        if (attachmentBusy) {
            pendingScreenshotSend = attachmentGeneration to text
            status.text = "Screenshot wird gelesen · Auftrag wird danach automatisch vorbereitet"
            return
        }
        if (!LocalWorkflow.allowedApp(selectedApp)) { status.text = "Bitte zuerst eine App auswählen"; return }
        WorkflowSymbols.plan(this, selectedApp, text)?.let {
            offerScreenshotPlan(WorkflowAiPolicy.commands(it), selectedApp, text); return
        }
        if (attachmentLabels.isEmpty()) { status.text = "Keine lesbare Beschriftung. Symbol unter Bob etwas beibringen lernen oder anderes Bild wählen."; return }
        val labels = attachmentLabels.toList()
        val app = selectedApp
        val token = imageGeneration
        val attachmentToken = attachmentGeneration
        fun submit(target: String?) {
            if (token != imageGeneration || attachmentToken != attachmentGeneration || app != selectedApp || text != goal.text.toString().trim()) return
            val resolved = WorkflowMessage.resolve(text, labels, target)
            if (resolved == null) {
                val clickTarget = WorkflowMessage.clickTarget(text, labels, target)
                if (clickTarget != null) {
                    expectedPrompt?.dismiss()
                    expectedPrompt = WorkflowExpectedResultDialog(this, clickTarget, labels,
                        current = { token == imageGeneration && attachmentToken == attachmentGeneration && app == selectedApp && text == goal.text.toString().trim() && !isDestroyed },
                        pickImage = { startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).apply { type = "image/*"; addCategory(Intent.CATEGORY_OPENABLE) }, 107) },
                        submit = { command -> if (token == imageGeneration && attachmentToken == attachmentGeneration && app == selectedApp) offerScreenshotPlan(command, app, text) })
                    expectedPrompt!!.show(); return
                }
                status.text = "Bitte Ziel und Aktion beschreiben, z. B. Schreibe Silber in Suchfeld. Beim Tippen auch den erwarteten Ergebnistext angeben."
                return
            }
            offerScreenshotPlan(resolved, app, text)
        }
        val resolved = WorkflowMessage.resolve(text, labels)
        if (resolved != null) submit(null)
        else if (WorkflowMessage.needsTarget(text)) askScreenshotTarget(labels) { submit(it) }
        else submit(null)
    }
    /** Screenshot content supplies labels only; saving never starts an action. */
    private fun offerScreenshotPlan(raw: String, app: String, request: String) {
        val limit = WorkflowOwnerSettings.load(this).maxSteps
        val plan = LocalWorkflow.parse(raw,limit)
        if (app != selectedApp || plan == null) { status.text = "Schritt nicht eindeutig oder nicht zulässig"; return }
        val canonical = WorkflowAiPolicy.commands(plan)
        val token = attachmentGeneration
        if (ScreenshotQuickRun.direct(app, plan) && !WorkflowLanguage.goal(request).contains("speichern",true) &&
            !WorkflowLanguage.goal(request).contains("integrieren",true) && !WorkflowLanguage.goal(request).contains("einfügen",true)) {
            startScreenshotRun(canonical, app, request)
            return
        }
        fun current() = !isDestroyed && selectedApp == app && attachmentGeneration == token &&
            goal.text.toString().trim() == request
        val dialog = AlertDialog.Builder(this).setTitle("Aus Screenshot gelernt · noch nicht getestet")
            .setMessage(canonical)
            .setPositiveButton("Jetzt ausführen") { _, _ ->
                if (current()) startScreenshotRun(canonical, app, request)
            }.setNeutralButton("Neu speichern") { _, _ ->
                if (current()) {
                    commands.setText(canonical); name.setText(""); clearAttachment(); revisionBase = null
                    showPanel("Screenshot-Ablauf benennen und speichern",detailsPanel)
                }
            }.setNegativeButton("Einfügen") { _, _ ->
                if (current()) chooseScreenshotInsertion(app,plan,token,request)
            }.show()
        for (which in listOf(AlertDialog.BUTTON_POSITIVE, AlertDialog.BUTTON_NEUTRAL, AlertDialog.BUTTON_NEGATIVE)) {
            dialog.getButton(which).isAllCaps = false
        }
    }

    private fun startScreenshotRun(canonical: String, app: String, request: String) {
        commands.setText(canonical)
        val id = WorkflowReportNotice.newId()
        launch(false,false,request,true,reportId=id)
        screenshotTicket = ScreenshotTicket(id)
        showScreenshotResultIfReady()
    }
    private fun copyWorkflowReport(body: String) {
        val clipboard = getSystemService(CLIPBOARD_SERVICE) as android.content.ClipboardManager
        clipboard.setPrimaryClip(android.content.ClipData.newPlainText("Bob-Auftragsbericht",body))
        Toast.makeText(this,"Bericht kopiert",Toast.LENGTH_SHORT).show()
    }
    private fun showCopyableWorkflowReport(title: String, body: String) {
        AlertDialog.Builder(this).setTitle(title).setMessage(body)
            .setNeutralButton("Bericht kopieren") { _, _ -> copyWorkflowReport(body) }
            .setPositiveButton("Schließen",null).show()
    }
    private fun showScreenshotResultIfReady() {
        val ticket = screenshotTicket ?: return
        val result = WorkflowResultStore.byReportId(this,ticket.reportId) ?: return
        screenshotTicket = null
        showWorkflowResult(result)
    }
    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        openRequestedPanel(intent)
    }
    private fun openRequestedPanel(incoming: Intent) {
        if (incoming.action == SHOW_RULES) {
            incoming.action = null
            showOwnerRuleCatalog()
        } else {
            openNotifiedReport(incoming)
        }
    }
    private fun openNotifiedReport(incoming: Intent) {
        val id = incoming.getStringExtra(WorkflowReportNotice.EXTRA) ?: return
        incoming.removeExtra(WorkflowReportNotice.EXTRA)
        if (!WorkflowReportNotice.validId(id)) return
        if (screenshotTicket?.reportId == id) screenshotTicket = null
        val result = WorkflowResultStore.byReportId(this,id)
        if (result == null) {
            showCopyableWorkflowReport("Auftragsbericht","Dieser Bericht ist nicht mehr im lokalen Verlauf vorhanden.")
            return
        }
        showWorkflowResult(result)
    }
    private fun showWorkflowResult(result: JSONObject) {
        val body = WorkflowResultStore.detail(result) + "\n\n" +
            WorkflowCenterPolicy.reportDiagnosis(result.optString("reason"),
                result.optInt("clickAttempts").takeIf { result.has("clickAttempts") },
                result.optInt("clicksAccepted").takeIf { result.has("clicksAccepted") },
                result.optInt("confirmed"),result.optInt("total"))
        showCopyableWorkflowReport("Screenshot-Auftrag · Ergebnis",body)
    }
    private fun chooseScreenshotInsertion(app: String, addition: List<WorkflowStep>, token: Int, request: String, namedKey: String? = null) {
        fun current() = !isDestroyed && app == selectedApp && token == attachmentGeneration &&
            goal.text.toString().trim() == request
        val limit = WorkflowOwnerSettings.load(this).maxSteps
        val keys = saved.all.keys.sorted().filter { key ->
            val d = savedRecord(key)
            d != null && WorkflowNamedActions.insert(app,d.optString("app"),d.optString("commands"),addition,0,limit) != null
        }
        if (keys.isEmpty()) {
            status.text = "Kein passender Ablauf derselben App mit freien Schritten"; return
        }
        fun choosePosition(key: String) {
            if (!current()) return
            val snapshot = saved.getString(key,null) ?: return
            val d = savedRecord(key) ?: return
            val original = LocalWorkflow.parse(d.optString("commands"),limit) ?: return
            val positions = listOf("Ganz am Anfang") + original.mapIndexed { n, step ->
                "Nach Schritt " + (n + 1) + " · " + step.target
            }
            AlertDialog.Builder(this).setTitle("An welcher Stelle einfügen?").setItems(positions.toTypedArray()) { _, at ->
                if (!current() || saved.getString(key,null) != snapshot) {
                    status.text = "Ablauf oder Screenshot geändert · nichts gespeichert"; return@setItems
                }
                val combined = WorkflowNamedActions.insert(app,d.optString("app"),d.optString("commands"),addition,at,
                    WorkflowOwnerSettings.load(this).maxSteps)
                if (combined == null) { status.text = "Schrittgrenze oder Prüfung fehlgeschlagen"; return@setItems }
                val review = AlertDialog.Builder(this).setTitle("Erweiterten Ablauf prüfen")
                    .setMessage(combined + "\n\nSpeichern ersetzt die Vorlage als ungetesteten Entwurf. Es wird nichts ausgeführt.")
                    .setPositiveButton("Speichern") { _, _ ->
                        if (!current() || saved.getString(key,null) != snapshot ||
                            LocalWorkflow.parse(combined,WorkflowOwnerSettings.load(this).maxSteps) == null) {
                            status.text = "Ablauf inzwischen verändert · nichts gespeichert"; return@setPositiveButton
                        }
                        val data = JSONObject().put("version",1).put("app",app).put("commands",combined)
                        if (WorkflowLibrary.save(this, key, data)) {
                            clearAttachment(); revisionBase = null; goal.setText("")
                            commands.setText(combined); name.setText(key)
                            status.text = "Ablauf erweitert · als Entwurf gespeichert · vor Nutzung testen"
                        } else status.text = "Speichern fehlgeschlagen"
                    }.setNegativeButton("Abbrechen",null).create()
                review.show()
            }.setNegativeButton("Abbrechen",null).show()
        }
        if (namedKey != null) {
            if (namedKey in keys) choosePosition(namedKey) else status.text = "App oder Schrittgrenze passt nicht"
        } else AlertDialog.Builder(this).setTitle("Vorhandenen Ablauf auswählen").setItems(keys.toTypedArray()) { _, i ->
            choosePosition(keys[i])
        }.setNegativeButton("Abbrechen",null).show()
    }

    override fun onSaveInstanceState(out: Bundle) {
        screenshotTicket?.let { out.putString("screenshotTicketId",it.reportId) }
        out.putString("draftGoal", goal.text.toString())
        out.putString("draftCommands", commands.text.toString())
        revisionBase?.let { out.putString("draftRevision", WorkflowAiPolicy.commands(it)) }
        attachmentUri?.let { out.putString("draftImage", it.toString()) }
        super.onSaveInstanceState(out)
    }
    private fun searchJson(tree: Uri, query: String) {
        if (fileBusy) return
        fileBusy = true; val token = imageGeneration
        val cancellation = android.os.CancellationSignal(); fileCancellation = cancellation
        status.text = "Suche ausschließlich im gewählten Ordner …"
        Thread {
            val found = mutableListOf<Pair<String, Uri>>()
            var visited = 0; var truncated = false
            val deadline = android.os.SystemClock.elapsedRealtime() + 15_000
            val seen = mutableSetOf<String>()
            fun scan(id: String, depth: Int) {
                cancellation.throwIfCanceled()
                if (depth > 5 || visited >= 300 || found.size >= 50 || android.os.SystemClock.elapsedRealtime() > deadline) { truncated = true; return }
                if (!seen.add(id)) return
                val children = DocumentsContract.buildChildDocumentsUriUsingTree(tree, id)
                contentResolver.query(children, arrayOf(DocumentsContract.Document.COLUMN_DOCUMENT_ID, DocumentsContract.Document.COLUMN_DISPLAY_NAME, DocumentsContract.Document.COLUMN_MIME_TYPE), null, null, null, cancellation)?.use { c ->
                    while (c.moveToNext()) {
                        if (++visited > 300 || found.size >= 50 || android.os.SystemClock.elapsedRealtime() > deadline) { truncated = true; break }
                        val child = c.getString(0); val title = c.getString(1).orEmpty(); val mime = c.getString(2)
                        if (mime == DocumentsContract.Document.MIME_TYPE_DIR) scan(child, depth + 1)
                        else if (title.endsWith(".json", true) && title.contains(query, true)) found += title to DocumentsContract.buildDocumentUriUsingTree(tree, child)
                    }
                }
            }
            val outcome = runCatching { scan(DocumentsContract.getTreeDocumentId(tree), 0) }
            runOnUiThread {
                fileBusy = false
                if (!isDestroyed && token == imageGeneration) {
                    status.text = if (outcome.isFailure) "Ordner nicht vollständig lesbar" else "${found.size} JSON-Dateien gefunden${if (truncated) " · Suchgrenze erreicht, ggf. Unterordner wählen" else ""}"
                    if (found.isNotEmpty()) AlertDialog.Builder(this).setTitle("JSON-Datei lesen (max. 1 MiB)").setItems(found.map { it.first }.toTypedArray()) { _, i -> readJson(found[i].second) }.setNegativeButton("Abbrechen", null).show()
                }
            }
        }.start()
    }
    private fun readJson(uri: Uri) {
        if (fileBusy) return
        fileBusy = true; val token = imageGeneration
        Thread {
            val result = runCatching {
                val bytes = contentResolver.openInputStream(uri)?.use { input ->
                    fileStream = input
                    val out = java.io.ByteArrayOutputStream(); val buffer = ByteArray(8192)
                    while (true) { val n = input.read(buffer); if (n < 0) break; require(out.size() + n <= 1_048_576); out.write(buffer, 0, n) }
                    out.toByteArray()
                } ?: error("unreadable")
                val text = bytes.toString(Charsets.UTF_8)
                // Strict streaming validation bounds nesting before the DOM parser.
                android.util.JsonReader(java.io.StringReader(text)).use { reader ->
                    reader.isLenient = false
                    var depth = 0; var tokens = 0
                    while (reader.peek() != android.util.JsonToken.END_DOCUMENT) {
                        require(++tokens <= 100_000)
                        when (reader.peek()) {
                            android.util.JsonToken.BEGIN_OBJECT -> { require(++depth <= 64); reader.beginObject() }
                            android.util.JsonToken.BEGIN_ARRAY -> { require(++depth <= 64); reader.beginArray() }
                            android.util.JsonToken.END_OBJECT -> { reader.endObject(); depth-- }
                            android.util.JsonToken.END_ARRAY -> { reader.endArray(); depth-- }
                            android.util.JsonToken.NAME -> reader.nextName()
                            android.util.JsonToken.STRING, android.util.JsonToken.NUMBER -> reader.nextString()
                            android.util.JsonToken.BOOLEAN -> reader.nextBoolean()
                            android.util.JsonToken.NULL -> reader.nextNull()
                            else -> error("json")
                        }
                    }
                    require(depth == 0)
                }
                val parsed = org.json.JSONTokener(text)
                val value = parsed.nextValue()
                require(value is JSONObject || value is JSONArray)
                require(parsed.nextClean() == '\u0000')
                (if (value is JSONObject) value.toString(2) else (value as JSONArray).toString(2)).take(20_000)
            }
            runOnUiThread {
                fileBusy = false; fileStream = null
                if (!isDestroyed && token == imageGeneration) {
                    status.text = if (result.isSuccess) "JSON gelesen · Vorschau bis 20.000 Zeichen · keine Ausführung" else "JSON ungültig, nicht lesbar oder größer als 1 MiB"
                    output.text = result.getOrDefault("")
                }
            }
        }.start()
    }
    private fun cancelFiles() { fileCancellation?.cancel(); runCatching { fileStream?.close() }; fileStream = null }
    override fun onStop() { pendingScreenshotSend = null; aiGeneration++; super.onStop() }
    override fun onDestroy() { libraryDialog?.dismiss(); libraryDialog = null; expectedPrompt?.dismiss(); expectedPrompt = null; WorkflowLoginHandoff.clear(); aiGeneration++; imageGeneration++; attachmentGeneration++; cancelFiles(); attachmentPreview.setImageDrawable(null); attachmentBitmap = null; super.onDestroy() }
}
