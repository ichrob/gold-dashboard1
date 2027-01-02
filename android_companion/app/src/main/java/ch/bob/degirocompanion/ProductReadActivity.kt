package ch.bob.degirocompanion

import android.accessibilityservice.AccessibilityServiceInfo
import android.view.accessibility.AccessibilityManager
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.os.Bundle
import android.os.SystemClock
import android.provider.Settings
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/** User-started local reading with optional automatic return of structured fields to Bob. */
class ProductReadActivity : Activity() {
    companion object {
        // Only our non-exported activity may receive this from a local UI tap.
        internal const val EXTRA_REVIEW_RETURN = "ch.bob.degirocompanion.REVIEW_RETURN"
        internal const val EXTRA_REVIEW_BATCH = "ch.bob.degirocompanion.REVIEW_BATCH"
        internal const val EXTRA_REVIEW_REVISION = "ch.bob.degirocompanion.REVIEW_REVISION"
        internal const val EXTRA_GOAL_QUERY = "ch.bob.degirocompanion.GOAL_QUERY"
        internal const val EXTRA_CAPABILITY = "ch.bob.degirocompanion.LOCAL_CAPABILITY"
        internal const val EXTRA_START_GOLD_READ = "ch.bob.degirocompanion.START_GOLD_READ"
        internal const val EXTRA_START_COMPLETE_FLOW = "ch.bob.degirocompanion.START_COMPLETE_FLOW"
        // Non-exported, explicitly owner-started, one-shot sign-in + passive Favorites test.
        internal const val EXTRA_FAVORITES_TEST_LOGIN = "ch.bob.degirocompanion.FAVORITES_TEST_LOGIN"
        private var reviewOwner: java.lang.ref.WeakReference<ProductReadActivity>? = null
        internal fun pendingReviewReturn(): Boolean {
            val owner = reviewOwner?.get() ?: return false
            val ticket = owner.reviewAutoReturn ?: return false
            val age = SystemClock.elapsedRealtime() - ticket.started
            return !owner.isDestroyed && !owner.isFinishing && age in 0..20 * 60 * 1000L
        }
    }
    private var startCompleteFlowOnFirstResume = false
    private var favoritesTestOnFirstResume = false
    private var favoritesLoginTicket: Int? = null
    private val refreshTickets=ReadPreparationTickets()
    private var refreshPreparing=false
    private var startGoldReadOnFirstResume = false
    private var pendingCapability: String? = null
    private var pendingGoalQuery: String? = null
    private val capabilityActions = mutableMapOf<String, () -> Unit>()
    private var displayedRequestActive = false
    private var displayedListDelivery = ""
    private var reviewAutoReturn: WorkflowReviewGoals.AutoReturn? = null
    // Tracks only our own request to open Samsung settings. The Android back
    // stack itself belongs to Samsung and cannot be closed by Bob.
    private var readerSettingsOpened = false
    private val statusHandler = Handler(Looper.getMainLooper())
    private val statusTick = object : Runnable {
        override fun run() {
            MorningListDelivery.requestLocalCompaction(this@ProductReadActivity)
            if (PhoneRemote.active() || MorningReadRun.running || GoldSearchRun.running ||
                displayedRequestActive != ProductReadRequest.active(SystemClock.elapsedRealtime()) ||
                displayedListDelivery != MorningListDelivery.status(this@ProductReadActivity)) refresh()
            if (!checkReviewAutoReturn()) statusHandler.postDelayed(this, 1000)
        }
    }
    private lateinit var result: TextView
    private lateinit var rereadMarks: TextView
    /** Never overwritten by the once-per-second read-status refresh. */
    private lateinit var readerSetup: Button
    private lateinit var startFeedback: TextView
    private lateinit var diagnostics: TextView
    private lateinit var primary: Button
    private lateinit var readerScroll: ScrollView
    private val preferences by lazy { getSharedPreferences("product_reader", MODE_PRIVATE) }
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null && intent.getBooleanExtra(EXTRA_REVIEW_RETURN, false)) {
            reviewAutoReturn = WorkflowReviewGoals.AutoReturn(SystemClock.elapsedRealtime(),
                WorkflowReviewGoals.version(MorningReadRun.workflowEvidence(this)))
            reviewOwner = java.lang.ref.WeakReference(this)
        }
        // Consume the one-shot local request before launching the broker.
        // A recreation, notification, or return from DEGIRO must not login again.
        startCompleteFlowOnFirstResume = savedInstanceState == null &&
            intent.getBooleanExtra(EXTRA_START_COMPLETE_FLOW, false)
        intent.removeExtra(EXTRA_START_COMPLETE_FLOW)
        favoritesTestOnFirstResume = savedInstanceState == null && intent.getBooleanExtra(EXTRA_FAVORITES_TEST_LOGIN, false)
        intent.removeExtra(EXTRA_FAVORITES_TEST_LOGIN)
        startGoldReadOnFirstResume = savedInstanceState == null && intent.getBooleanExtra(EXTRA_START_GOLD_READ,false)
        intent.removeExtra(EXTRA_START_GOLD_READ)
        pendingCapability = if (savedInstanceState == null) intent.getStringExtra(EXTRA_CAPABILITY)
            ?.takeIf { title -> WorkflowAppRoute.capabilities.any { it.title == title } } else null
        intent.removeExtra(EXTRA_CAPABILITY)
        pendingGoalQuery = if(savedInstanceState == null) intent.getStringExtra(EXTRA_GOAL_QUERY)?.takeIf(DegiroGoal::acceptsQuery) else null
        intent.removeExtra(EXTRA_GOAL_QUERY)
        val stack = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(24, 24, 24, 24) }
        var container=stack
        fun button(title: String, action: () -> Unit) {
            capabilityActions[title] = action
            container.addView(Button(this).apply { text = title; isAllCaps = false; setOnClickListener { action() } })
        }
        container.addView(TextView(this).apply { text = "DEGIRO lesen · Produkt und Morgenliste"; textSize = 21f })
        if (intent.getBooleanExtra(EXTRA_REVIEW_RETURN, false)) {
            container.addView(Button(this).apply {
                text = "Zum Prüfauftrag zurück"; isAllCaps = false
                setOnClickListener {
                    reviewAutoReturn = null
                    setResult(if (intent.getBooleanExtra(EXTRA_REVIEW_RETURN, false)) RESULT_OK else RESULT_CANCELED)
                    finish()
                }
            })
        }
        primary=Button(this).apply { text="Bob starten";isAllCaps=false;setOnClickListener { startAutomaticTest() } }
        container.addView(primary)
        container.addView(Button(this).apply {
            text="Selbst anmelden und Goldliste lesen"
            isAllCaps=false
            setOnClickListener { startOwnerGold() }
        })
        // A rejected one-tap start must remain visible even when onResume() or
        // the frequent read-status tick rebuilds the main result view.
        startFeedback=TextView(this).apply {
            text="Startstatus: Bereit · Bob starten drücken."
            textSize=18f
            setTextIsSelectable(true)
            setPadding(0,12,0,12)
        }
        container.addView(startFeedback)
        readerSetup = Button(this).apply {
            val serviceName = getString(R.string.product_reader_label)
            text = "Eingabehilfe öffnen für „$serviceName“"
            isAllCaps = false
            visibility = android.view.View.GONE
            setOnClickListener {
                if (serviceEnabled()) {
                    visibility = android.view.View.GONE
                    startFeedback.text = "Produktlesedienst eingeschaltet. Tippe auf „Bob starten“."
                } else {
                    startFeedback.text = "Wähle „Installierte Apps“ und dann „$serviceName“. Schalte den Dienst ein und kehre zu Bob zurück."
                    readerSettingsOpened = true
                    runCatching { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
                        .onFailure {
                            readerSettingsOpened = false
                            startFeedback.text = "Öffne Einstellungen → Eingabehilfe → Installierte Apps → $serviceName."
                        }
                }
            }
        }
        container.addView(readerSetup)
        capabilityActions["Bob starten"] = { startAutomaticTest() }
        capabilityActions["Silber-Hebelprodukte suchen"] = { startPreparedGoal("Silber") }
        capabilityActions["Gold-Hebelprodukte suchen"] = { startPreparedGoal("Gold") }
        button("Prüfung stoppen") { requestStopConfirmation() }
        container.addView(Button(this).apply {
            text = "Listenbestätigung prüfen · ohne DEGIRO"
            isAllCaps = false
            setOnClickListener {
                val started=runCatching { MorningListDelivery.reviewOnly(this@ProductReadActivity) }.getOrDefault(false)
                startFeedback.text=if(started) "Bestätigung wird geprüft. Ergebnis steht unter den Schaltflächen."
                    else "Keine offene einmalige Listenprüfung verfügbar. Status und Alter der Aufnahme prüfen."
                refresh()
            }
        })
        container.addView(Button(this).apply {
            val screen=this@ProductReadActivity
            isAllCaps=false
            fun label() {
                text="Alte Berichte automatisch löschen · "+if(MorningReadRun.automaticCleanup(screen)) "Ein" else "Aus"
            }
            label()
            setOnClickListener {
                val enable=!MorningReadRun.automaticCleanup(screen)
                AlertDialog.Builder(screen).setTitle(if(enable) "Alte Berichte automatisch löschen?" else "Automatik ausschalten?")
                    .setMessage(if(enable) "Erst nach Bestätigung der Zehnerliste und aller angeforderten Details (auch bei weniger als zehn Detailaufträgen) löscht Bob jeweils eindeutig ältere lokale Berichte endgültig, auch ohne Serverkopie. Der letzte vollständige Bericht und die Bildarchive bleiben erhalten."
                        else "Ältere Berichte bleiben künftig gespeichert.")
                    .setNegativeButton("Abbrechen",null)
                    .setPositiveButton(if(enable) "Einschalten" else "Ausschalten") { _,_ ->
                        if(MorningReadRun.setAutomaticCleanup(screen,enable)) label()
                        else startFeedback.text="Speichern nicht bestätigt."
                    }.show()
            }
        })
        result=TextView(this).apply { textSize=18f;setTextIsSelectable(true) }
        container.addView(result)
        rereadMarks = TextView(this).apply { textSize=16f; setTextIsSelectable(true) }
        container.addView(rereadMarks)
        container.addView(TextView(this).apply { tag = "pin_probe_status"; text = PinReadinessProbe.message; textSize = 18f })
        container.addView(TextView(this).apply { text="Morgenliste: Gold suchen, Hebelprodukte öffnen, Tastatur schließen, bis zu vier Listenbilder der zehn Top Ergebnisse mit Scrollen aufnehmen und an Bob übertragen. Android 14 oder neuer erforderlich." })
        container.addView(TextView(this).apply { text="Ein Start: DEGIRO öffnen, bekannte Fingerabdruck-Hinweise falls möglich schließen und eine sicher eingerichtete PIN einmal nur lokal eingeben. Erst wenn die Marktseite bestätigt ist, Gold und Hebelprodukte suchen, zehn Listenplätze übergeben und anhand des von Bob bestätigten Feldplans ausschließlich noch fehlende Produktangaben nachlesen. Ohne lokal eingerichtete PIN muss DEGIRO bereits angemeldet sein. Kein wiederholter PIN-Versuch. Bei unbekannter Login-Seite, Sperrbildschirm oder Orderansicht wird gestoppt. Die Kontokopfzeile wird bei Bildern ausgeschnitten. Bereits gespeicherte Originalbelege bleiben erhalten; ein fehlerhafter Lauf überschreibt keine gültige Liste. Handy entsperrt lassen, während des Laufs nicht bedienen. STOPP beendet den Ablauf. Keine Orders und keine automatische Handelsfreigabe." })
        val advanced=LinearLayout(this).apply { orientation=LinearLayout.VERTICAL;visibility=android.view.View.GONE }
        button("Einrichtung und weitere Möglichkeiten") {
            advanced.visibility=if(advanced.visibility==android.view.View.GONE) android.view.View.VISIBLE else android.view.View.GONE
        }
        container.addView(advanced)
        container=advanced
        button("DEGIRO-PIN nur auf diesem Handy einrichten") {
            when {
                PinReadinessProbe.running || PhoneRemote.active() || MorningReadRun.running || GoldSearchRun.running || ProductReadRequest.active(SystemClock.elapsedRealtime()) -> result.text = "Laufende Prüfung zuerst stoppen."
                !PhoneDiagnostics.keypadTestVerified(this) -> result.text = "Zuerst den Ein-Ziffer-Test erfolgreich abschließen."
                !LocalPinVault.available(this) -> result.text = "Für die lokale PIN werden Android 15 oder neuer und ein entsperrtes Handy mit Gerätesperre benötigt."
                else -> startActivity(Intent(this, LocalPinActivity::class.java))
            }
        }
        button("Gespeicherte PIN einmal eingeben") {
            AlertDialog.Builder(this).setTitle("Einmalige lokale PIN-Eingabe")
                .setMessage("Nur starten, wenn die gespeicherte PIN korrekt ist und alle fünf DEGIRO-Felder leer sind. Bob versucht höchstens diese eine PIN. Bob schließt eindeutig erkannte Fingerabdruck-, Hinweis- und TouchID/FaceID-Einrichtungsdialoge. Handy nicht bedienen. Bei unzugänglichen oder unbekannten Dialogen stoppt Bob. Keine Wiederholung bei Fehlern. Bei einer Unterbrechung verbliebene Eingaben selbst löschen. Die Marktseite muss anschließend tatsächlich erscheinen; Produktlesen startet separat.")
                .setNegativeButton("Abbrechen", null)
                .setPositiveButton("Fünf Felder leer · einmal starten") { _, _ ->
                    startLocalLogin()
                }.show()
        }
        button("Gespeicherte DEGIRO-PIN löschen") {
            AlertDialog.Builder(this).setTitle("Lokale PIN entfernen?")
                .setMessage("Entfernt die gespeicherte PIN und ihren Schlüssel von diesem Handy.")
                .setNegativeButton("Abbrechen", null).setPositiveButton("Löschen") { _, _ ->
                    if (PinReadinessProbe.running) PinReadinessProbe.stop("Lokale PIN-Einrichtung gelöscht.")
                    result.text = if (runCatching { LocalPinVault.delete(this) }.isSuccess) "Lokale PIN gelöscht." else "Löschen nicht vollständig bestätigt."
                }.show()
        }
        button("PIN-Anmeldeseite technisch prüfen · ohne PIN") {
            runCatching {
                check(preferences.getBoolean("enabled",false) && serviceEnabled() && ProductReadDiagnostics.connected) { "Lesedienst zuerst einschalten." }
                check(!PhoneRemote.active() && !MorningReadRun.running && !GoldSearchRun.running && !ProductReadRequest.active(SystemClock.elapsedRealtime())) { "Laufende Produktprüfung zuerst stoppen." }
                val launch = packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE) ?: error("DEGIRO-App fehlt.")
                PinReadinessProbe.start()
                startActivity(launch)
            }.onFailure {
                if(PinReadinessProbe.running) PinReadinessProbe.stop("PIN-Test konnte nicht gestartet werden.")
                result.text = it.message
            }
        }
        container.addView(TextView(this).apply {
            text = "PIN-Test: Bob öffnet DEGIRO. Fingerabdruckdialog abbrechen und den Hinweis schließen; keine PIN eingeben. Nach 30 Sekunden versucht Bob automatisch hierher zurückzukehren. Das Ergebnis steht oben. Bei aktivierter automatischer Diagnose wird nur der technische Ergebniscode mit Testkennung und Abschlusszeit an deinen privaten Bob übertragen; bei Verbindungsproblemen wird automatisch erneut versucht. Ziffernbeschriftungen, der feste Anmeldehinweis und die Löschtasten-Beschriftung werden nur lokal erkannt; keine Tasten gedrückt. Keine PINs, Bildschirmtexte oder Bilder werden gespeichert oder übertragen. Handy entsperrt lassen. Falls Android die Rückkehr verhindert, Bob selbst öffnen. Ein erkennbares Feld beweist noch keine funktionierende Anmeldung."
        })
        button("Eine Testziffer eingeben und löschen") {
            AlertDialog.Builder(this).setTitle("Einmaliger Tastaturtest · keine Anmeldung")
                .setMessage("Nur starten, wenn du zuvor in DEGIRO alle fünf PIN-Felder geleert und die Löschtaste rechts neben der Null geprüft hast. Bob berührt höchstens einmal die eindeutig erkannte Nulltaste und versucht diese Testziffer einmal zu löschen. Kein zweiter Zifferndruck. Keine echte PIN eingeben. Nach dem Abbrechen des Fingerabdruckdialogs und Schließen des Hinweises nicht weiter berühren. Bei einem Abbruch kann die Testziffer stehen bleiben: anschließend selbst prüfen und löschen. Es wird kein Eingabetext gelesen. Der Test bestätigt noch keine sichere automatische Anmeldung.")
                .setNegativeButton("Abbrechen", null)
                .setPositiveButton("Fünf Felder leer · Test starten") { _, _ ->
                    runCatching {
                        check(preferences.getBoolean("enabled",false) && serviceEnabled() && ProductReadDiagnostics.connected) { "Lesedienst zuerst einschalten." }
                        check(!PinReadinessProbe.running && !PhoneRemote.active() && !MorningReadRun.running && !GoldSearchRun.running && !ProductReadRequest.active(SystemClock.elapsedRealtime())) { "Laufende Prüfung zuerst stoppen." }
                        val launch = packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE) ?: error("DEGIRO-App fehlt.")
                        PinReadinessProbe.start(confirmedEmptyExercise = true)
                        startActivity(launch)
                    }.onFailure {
                        if (PinReadinessProbe.running) PinReadinessProbe.stop("Bedienungstest nicht gestartet; Eingabe selbst prüfen.")
                        result.text = it.message
                    }
                }.show()
        }
        button("Automatische Diagnose verbinden / Freigabe öffnen") {
            AlertDialog.Builder(this).setTitle("Automatische Diagnose freigeben")
                .setMessage("Bob Handy darf App-Version, Dienststatus und feste Fehlercodes direkt an deinen privaten Bob senden. Keine Bildschirmtexte, Kontowerte oder Zugangsdaten. Keine Fernsteuerung. Freigabe anschließend im angemeldeten Browser bestätigen. Android-Hintergrundmeldungen können verzögert eintreffen. Jederzeit hier abschaltbar.")
                .setNegativeButton("Abbrechen",null).setPositiveButton("Verbinden") { _,_ ->
                    runCatching { PhoneDiagnostics.connect(this) }.onFailure { result.text="Verbindung konnte nicht vorbereitet werden." }
                }.show()
        }
        button("Automatische Diagnose ausschalten") { PhoneDiagnostics.disable(this);refresh() }
        button("Gold-Produkte suchen und auslesen") { startGoldRead() }
        button("Einzelne Produktkurse aktualisieren · höchstens 3") { chooseQuoteRefresh() }
        button("Einstiegskurs automatisch nachlesen · 15 Minuten") {
            val resumeChoice=booleanArrayOf(false)
            AlertDialog.Builder(this).setTitle("Einmalige Kursnachlesung bei Einstiegssignal")
                .setMessage("Ist die DEGIRO-PIN bereits sicher auf dem Handy hinterlegt, verwendet Bob den vorhandenen einmaligen lokalen Login nach bestätigtem Tastaturtest. Andernfalls muss DEGIRO bereits angemeldet sein. Danach wartet Bob höchstens 15 Minuten auf ein passendes Signal und liest dann genau ein Produkt der aktuellen Goldliste erneut. Bei aktivierter Sperr-Fortsetzung hält Bob den bereits entsperrten Bildschirm während der Bereitschaft gedimmt an. Wenn du das Samsung selbst sperrst, wartet Bob ohne DEGIRO-Klicks auf deine echte Entsperrung und versucht anschließend, DEGIRO wieder zu öffnen. Android kann die automatische App-Rückkehr verhindern. PIN, Fingerabdruck und Gerätesperre bleiben wirksam. Kein unbegrenzter Hintergrundlauf, keine Orders.")
                .setMultiChoiceItems(arrayOf("Entsperr-Fortsetzung erlauben (nur diese 15 Minuten)"),
                    resumeChoice) { _, _, checked -> resumeChoice[0]=checked }
                .setNegativeButton("Abbrechen",null).setPositiveButton("Bereitschaft starten") { _,_ ->
                    var secret:ByteArray?=null
                    var loginStarted=false
                    var sessionStarted=false
                    var failureCode=EntryReadStartPolicy.Code.ENTRY_START_BUSY
                    runCatching {
                        check(EntryReadStartPolicy.mayReplaceIdleSession(
                            LoginToReadHandoff.pending(SystemClock.elapsedRealtime()),
                            PinReadinessProbe.running, MorningReadRun.running,
                            GoldSearchRun.running,
                            ProductReadRequest.active(SystemClock.elapsedRealtime()))) {
                            "Lauf zuerst abschließen."
                        }
                        failureCode=EntryReadStartPolicy.Code.ENTRY_START_SERVICE_UNAVAILABLE
                        check(preferences.getBoolean("enabled",false) && serviceEnabled() &&
                            ProductReadDiagnostics.connected) { "Lesedienst einschalten." }
                        failureCode=EntryReadStartPolicy.Code.ENTRY_START_DIAGNOSTICS_UNPAIRED
                        check(PhoneDiagnostics.paired(this)) {
                            "Automatische Diagnose zunächst verbinden und freigeben."
                        }
                        failureCode=EntryReadStartPolicy.Code.ENTRY_START_APP_UNAVAILABLE
                        val launch=packageManager.getLaunchIntentForPackage(
                            ProductScreenEvidence.PACKAGE) ?: error("DEGIRO-App fehlt.")
                        failureCode=EntryReadStartPolicy.Code.ENTRY_START_PIN_UNAVAILABLE
                        if(LocalPinVault.exists(this)) {
                            // Reuse the same single-attempt, local-only verified
                            // Markets handoff as the complete Gold list reader.
                            // A remote entry session is created ONLY after
                            // LOCAL_PIN_HOME_VISIBLE, never on a login screen.
                            failureCode=EntryReadStartPolicy.Code.ENTRY_START_KEYPAD_UNVERIFIED
                            check(PhoneDiagnostics.keypadTestVerified(this)) {
                                "Lokale PIN eingerichtet, aber Tastaturtest nicht bestätigt."
                            }
                            failureCode=EntryReadStartPolicy.Code.ENTRY_START_DEVICE_LOCKED
                            check(LocalPinVault.available(this)) {
                                "Samsung zuerst entsperren, damit die lokale PIN verfügbar ist."
                            }
                            failureCode=EntryReadStartPolicy.Code.ENTRY_START_PIN_UNAVAILABLE
                            secret=LocalPinVault.load(this)
                            // Match the complete reader: replace only an idle
                            // session, before arming the local PIN handoff.
                            if(PhoneRemote.active()) PhoneRemote.stop(this,"STOPPED")
                            ProductReadRequest.cancel();ProductReadSession.clear()
                            LoginToReadHandoff.clear()
                            failureCode=EntryReadStartPolicy.Code.ENTRY_START_LOGIN_FAILED
                            LoginToReadHandoff.arm(SystemClock.elapsedRealtime(),
                                sessionOnly=true,entryReadOnly=true,
                                resumeAfterOwnerUnlock=resumeChoice[0])
                            loginStarted=true
                            PinReadinessProbe.startLocalLogin(secret!!)
                            failureCode=EntryReadStartPolicy.Code.ENTRY_START_LAUNCH_FAILED
                            startActivity(launch)
                            result.text="DEGIRO-Anmeldung wird mit vorhandener lokaler PIN einmal geprüft. " +
                                "Erst nach bestätigter Marktseite beginnt die 15-Minuten-Bereitschaft."
                        } else {
                            // Without a local PIN, DEGIRO must already be
                            // logged in. Never infer approval from a login page.
                            if(PhoneRemote.active()) PhoneRemote.stop(this,"STOPPED")
                            ProductReadRequest.cancel();ProductReadSession.clear()
                            failureCode=EntryReadStartPolicy.Code.ENTRY_START_SESSION_FAILED
                            PhoneRemote.start(this,entryReadOnly=true,
                                resumeAfterOwnerUnlock=resumeChoice[0])
                            sessionStarted=true
                            failureCode=EntryReadStartPolicy.Code.ENTRY_START_LAUNCH_FAILED
                            startActivity(launch)
                            result.text=if(resumeChoice[0])
                                "Sperr-Fortsetzung aktiv · max. 15 Minuten · keine Orders."
                                else "Bereitschaft aktiv · höchstens ein Produkt · 15 Minuten · keine Orders."
                        }
                    }.onFailure {
                        if(loginStarted) LoginToReadHandoff.clear()
                        if(loginStarted && PinReadinessProbe.localLoginActive)
                            PinReadinessProbe.stop("Einstiegsnachlesung: PIN-Anmeldung nicht gestartet.")
                        if(sessionStarted)PhoneRemote.stop(this,"START_FAILED")
                        PhoneDiagnostics.recordEntryStartFailure(this,failureCode)
                        result.text=if(secret!=null)
                            "Lokale Anmeldung konnte nicht vorbereitet werden; bitte Lesedienst prüfen."
                            else it.message ?: "Bereitschaft nicht gestartet."
                    }.also { secret?.fill(0) }
                }.show()
        }
        // Immediate, owner-triggered read-only navigation rehearsal. This uses
        // the existing one-ISIN verified refresh path and does not manufacture
        // or persist a market-entry signal, create a trade, or grant a remote
        // broker-control session beyond the ordinary product-reading gates.
        button("Stop-Loss & Stückzahl üben · nur Offline-Simulation") {
            // Reuse PR #1790's successful non-broker mock. This launches
            // ONLY our non-exported simulation screen and cannot arm the
            // ProductReadService or access an actual DEGIRO order.
            startActivity(Intent(this,StopLossSimulationActivity::class.java))
        }
        button("Fiktiver Eingabetest in DEGIRO") { startActivity(Intent(this,StopLossPrefillActivity::class.java)) }
        button("Stop-Loss vorbereiten und nach separater Freigabe Order senden") {
            // Separate local confirmations for form preparation and one real order.
            // No remote submission commands or blanket authorizations.
            startActivity(Intent(this,HeldStopLossReviewActivity::class.java))
        }
        button("Einstiegskurs-Navigation sofort testen · ohne Signal") {
            chooseEntryNavigationTest()
        }
        button("Samsung-Sperr-Fortsetzung sofort testen · ohne Signal") {
            AlertDialog.Builder(this).setTitle("Sperr-Fortsetzung · 3-Minuten-Test")
                .setMessage("Dieser Test prüft nur, ob Bob eine freiwillig gesperrte Samsung-Sitzung nach deiner echten Entsperrung wiedererkennt. DEGIRO wird geöffnet, aber kein Produkt gelesen, kein Signal erzeugt und kein Auftrag ausgeführt.\n\nNach dem Start: Samsung über die Seitentaste sperren, anschließend selbst per Fingerabdruck oder Geräte-PIN entsperren. Die sichere Gerätesperre bleibt aktiv. Bob versucht danach ausschließlich, die DEGIRO-App wiederzuerkennen. Falls Android die Rückkehr verhindert, DEGIRO selbst öffnen. Der Test endet nach erfolgreicher Erkennung oder spätestens nach drei Minuten. Anschließend den vorhandenen ISIN-Soforttest getrennt starten. Kein Echtgeldhandel.")
                .setNegativeButton("Abbrechen",null)
                .setPositiveButton("Sperrtest starten") { _,_ -> startOwnerUnlockRehearsal() }
                .show()
        }
        button("ChatGPT-Handy-Sitzung starten · 15 Minuten") {
            AlertDialog.Builder(this).setTitle("Vorhandenen Produkteinleser starten")
                .setMessage("Bob startet den vorhandenen vollständigen Gold-Produkteinleser: DEGIRO öffnen, bei Bedarf lokal anmelden, suchen, Produktseiten lesen und zurückkehren. Ergebnisse und Fehler werden über die verbundene Diagnose an Bob gemeldet. Einzelne ChatGPT-Klickaufträge sind dafür nicht erforderlich. Bob verwendet eine eingerichtete PIN einmal lokal und beginnt nach bestätigter Marktseite. Ohne gespeicherte PIN muss DEGIRO bereits angemeldet sein. Für 15 Minuten darf ChatGPT Produktdaten, sichtbare ISINs und technische Diagnose lesen sowie Gold-/ISIN-Suchschritte und Produktlesen auslösen. Keine Kontoansicht wird übertragen; keine Orders, Passwörter oder freie Bildschirmbedienung. Die automatische Diagnose muss verbunden sein. Handy entsperrt lassen; STOPP, Sperrtaste oder eigene Bedienung beendet die Sitzung.")
                .setNegativeButton("Abbrechen",null).setPositiveButton("Sitzung starten") { _,_ ->
                    startChatGptSession()
                }.show()
        }
        button("DEGIRO-Kontoeinstellungen lesen · 15 Minuten") {
            AlertDialog.Builder(this).setTitle("Kontoeinstellungen nur lesen")
                .setMessage("Bitte ZUERST in DEGIRO selbst Währungseinstellungen oder Handelsprofil öffnen und dann zu Bob Handy zurückkehren. Dieser Knopf startet ausschließlich eine 15-Minuten-Lesesitzung und bringt die bereits angemeldete DEGIRO-App wieder nach vorn. Keine Goldsuche, kein automatischer Login und keine Bedienung von Konto- oder Orderfeldern. Danach nicht auf dem Bildschirm navigieren: Eigene Berührungen oder Sperren beenden die Sitzung. Mit deinem bestätigten Start liest Bob die zuvor geöffnete sichere DEGIRO-Einstellungsseite genau einmal lokal. Nur die eindeutigen Profil- und AutoFX-Statuswerte werden als minimierter Beleg übertragen, keine Kontonummer, PIN, Bildschirmtexte, Broker-Order oder Gebührenfreigabe.")
                .setNegativeButton("Abbrechen",null)
                .setPositiveButton("Nur-Lesen-Sitzung starten") { _,_ -> startAccountSettingsSession() }
                .show()
        }
        button("Basic-Profil bestätigen · keine DEGIRO-Änderung") {
            AlertDialog.Builder(this).setTitle("Aktuelles Basic-Profil nur dokumentieren")
                .setMessage("Nur bestätigen, wenn du zuvor in DEGIRO unter Anlageprofil → Ihre Handelseinstellungen das grün umrandete Basic-Benutzerkonto gesehen hast. Bob öffnet die bereits angemeldete Seite und prüft, ob genau diese Profilkarte sichtbar ist. Er klickt NICHT auf 'Benutzerkonto auswählen' und verändert keine Broker-Einstellung. Ohne bestätigte Seite wird nichts gespeichert. Dies ist deine eigene Bestätigung, kein automatisch ermittelter DEGIRO-Kontotarif und keine Handelsfreigabe.")
                .setNegativeButton("Abbrechen",null)
                .setPositiveButton("Basic ist mein aktuelles Profil") { _,_ ->
                    startAccountSettingsSession("BASIC")
                }.show()
        }
        button("Benachrichtigungen prüfen · Bob Handy und Chrome") {
            ProductRereadNotice.repair(this@ProductReadActivity)
        }
        button("Bisherige Morgenliste prüfen / übertragen") { primaryAction() }
        fun reviewOldReports() {
            val (count,generation)=MorningReadRun.archiveCleanupPreview(this)
            if(count==0) {
                result.text="Keine eindeutig älteren Berichte zur Löschung freigegeben. Erforderlich sind die bestätigte Zehnerliste, ein vollständig gelesener Detailplan und die passende Quittung."
            } else {
                AlertDialog.Builder(this).setTitle("$count ältere Protokolle löschen?")
                    .setMessage("Die ausgewählten älteren Berichte werden endgültig gelöscht, auch ohne Serverkopie. Der aktuelle Lauf, sein Fortsetzungspunkt, ungeklärte Zeitangaben, die Goldliste und die Bildarchive bleiben erhalten.")
                    .setNegativeButton("Abbrechen",null)
                    .setPositiveButton("Ältere Protokolle löschen") { _,_ ->
                        runCatching { MorningReadRun.discardOldProtocols(this,generation) }
                            .onSuccess { deleted -> refresh(); result.text="$deleted ältere Protokolle gelöscht. Aktuelle Goldliste bleibt erhalten." }
                            .onFailure { result.text=it.message ?: "Löschen nicht bestätigt." }
                    }.show()
            }
        }
        container.addView(Button(this).apply {
            text="Ältere Übertragungsprotokolle löschen"
            isAllCaps=false
            setOnClickListener { reviewOldReports() }
        })
        button("Leseprüfung einschalten / Android-Einstellungen") {
            AlertDialog.Builder(this).setTitle("Sichtbare Produktfelder lesen")
                .setMessage("Bob erhält über die Android-Bedienungshilfe Zugriff auf sichtbare DEGIRO-Texte. Nach „Prüfung starten“ prüft er höchstens eine Minute die geöffnete Produktseite und scrollt dafür automatisch nach unten und zur ISIN zurück; alternativ liest er nach deinem Tastendruck. Während der gestarteten Prüfung hält Bob den Bildschirm bis zu 60 Sekunden eingeschaltet; Abschluss oder Abbruch beendet dies. Die Sperrtaste bleibt wirksam. Er übernimmt nur strukturierte Produktfelder. Bei aktivierter automatischer Rückgabe öffnet er danach Bob und ordnet den Entwurf lokal anhand der ISIN deiner Produktliste zu. Beim Morgenlisten-Lauf wird die ISIN in die Produktsuche eingetragen; beim getrennten Goldsuchlauf zunächst nur das Wort Gold. Login- und Orderansichten stoppen den Lauf. DEGIRO beschränkt automatisierte Werkzeuge; dieser Gerätetest ist keine Zustimmung von DEGIRO. Ohne Freigabe bleibt manuelles Screenshot-Teilen die Alternative.")
                .setNegativeButton("Abbrechen", null)
                .setPositiveButton("Leseprüfung aktivieren") { _, _ ->
                    // The actual reader (ProductReadService), not the
                    // separately configurable accessibility shortcut, is the
                    // prerequisite. Do NOT open multi-page Samsung settings
                    // again when the service is already active.
                    if(serviceEnabled()) {
                        preferences.edit().putBoolean("enabled", true).apply()
                        startFeedback.text = "✅ DEGIRO-Lesedienst ist bereits in Samsung aktiviert. " +
                            "Bob-Leseprüfung jetzt freigegeben. Hier bleiben und oben „Bob starten“ drücken."
                        refresh()
                        // This settings button is deep in the advanced reader
                        // page. Return the owner directly to Bob's START button,
                        // not to the Samsung shortcut or another nested menu.
                        readerScroll.post { readerScroll.scrollTo(0, 0) }
                    } else {
                        preferences.edit().putBoolean("enabled", true).apply()
                        readerSettingsOpened = true
                        startFeedback.text = "Samsung-Einstellungen geöffnet. Dort „Bob – Handy: Produkte lesen“ " +
                            "als Dienst einschalten, nicht nur den Shortcut. Danach mit Home " +
                            "Bob Handy wieder öffnen. Kein automatischer DEGIRO-Start."
                        runCatching { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
                            .onFailure {
                                readerSettingsOpened = false
                                startFeedback.text = "Samsung-Einstellungen konnten nicht geöffnet werden. " +
                                    "Unter Eingabehilfe → Installierte Apps den Bob-Lesedienst manuell einschalten."
                            }
                    }
                }.show()
        }
        container.addView(android.widget.CheckBox(this).apply {
            text = "Ergebnisse und Fehler automatisch an Bob übertragen"
            isChecked = preferences.getBoolean("auto_return", true)
            setOnCheckedChangeListener { _, checked -> preferences.edit().putBoolean("auto_return", checked).apply() }
        })
        button("Zehn Goldprodukte prüfen") {
            runCatching {
                check(preferences.getBoolean("enabled",false) && serviceEnabled() && ProductReadDiagnostics.connected) {
                    "Leseprüfung und Android-Dienst zuerst einschalten."
                }
                if (MorningReadRun.running) {
                    result.text = MorningReadRun.summary()
                } else {
                    val launch = packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE) ?: error("DEGIRO fehlt")
                    if (MorningReadRun.resumeRecent(this, requestedCount = 10)) {
                        try {
                            ProductReadRequest.start(SystemClock.elapsedRealtime())
                            startActivity(launch)
                        } catch (e: RuntimeException) {
                            MorningReadRun.stop(this, "START_FAILED")
                            ProductReadRequest.cancel()
                            throw e
                        }
                    } else {
                        result.text = "Morgenliste holen · bis zu zehn unterschiedliche ISINs prüfen · fehlende Werte je Produkt erfassen"
                        MorningReadTransfer.requestList(this, 10)
                    }
                }
            }.onFailure { result.text = it.message }
        }
        button("Morgenliste automatisch von Bob holen und lesen") {
            if (!preferences.getBoolean("enabled",false) || !serviceEnabled()) {
                result.text="Bitte zuerst die Leseprüfung und den Android-Dienst einschalten."
            } else runCatching { MorningReadTransfer.requestList(this) }.onFailure { result.text=it.message }
        }
        button("Unterbrochenen Listenlauf fortsetzen") {
            runCatching {
                check(preferences.getBoolean("enabled",false) && serviceEnabled() && ProductReadDiagnostics.connected) { "Leseprüfung und Android-Dienst zuerst einschalten." }
                val launch=packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE) ?: error("DEGIRO fehlt")
                MorningReadRun.resume(this)
                ProductReadRequest.start(SystemClock.elapsedRealtime())
                startActivity(launch)
            }.onFailure { MorningReadRun.stop(this,"TRANSFER_ERROR"); ProductReadRequest.cancel(); result.text=it.message }
        }
        button("Gespeicherten Listenlauf an Bob übertragen / erneut versuchen") {
            runCatching {
                check(!MorningReadRun.running) { "Leseprüfung läuft noch; gespeicherten Abschluss abwarten." }
                val raw=MorningReadRun.pending(this)
                val listBatch=raw?.let { org.json.JSONObject(it).optString("listBatchId") }.orEmpty()
                if(listBatch.matches(Regex("[a-f0-9]{32}"))) {
                    // Imported Android-list observations use authenticated
                    // device upload, not the older browser deep-link.
                    check(PhoneDiagnostics.paired(this)) { "Automatische Diagnose erneut verbinden; lokale Details bleiben gespeichert." }
                    ProductDetailDelivery.start(this) { refresh() }
                    refresh()
                } else MorningReadTransfer.showResults(this)
            }.onFailure { result.text=it.message ?: "Übertragung nicht gestartet. Gespeicherte Daten bleiben erhalten." }
        }
        container.addView(TextView(this).apply {
            text="Morgenliste: Bob lädt die zuletzt gespeicherte Liste (höchstens 24 Stunden alt), sucht jede ISIN und liest bis zu zwölf Produkte. DEGIRO muss angemeldet und das Handy entsperrt sein. Höchstens zwei Versuche je Produkt und 15 Minuten insgesamt. Nicht bedienen; STOPP oder Sperrtaste beendet den Lauf. Ergebnisse bleiben bis zur bestätigten Übertragung gespeichert. Login- und Orderansichten halten den Lauf an."
        })
        button("Seite prüfen · DEGIRO öffnen, automatisch scrollen und lesen") {
            if (!preferences.getBoolean("enabled", false) || !serviceEnabled()) {
                result.text = "Bitte zuerst die Leseprüfung und den Android-Dienst einschalten."
                return@button
            }
            MorningReadRun.stop(this,"USER_STOP")
            ProductReadSession.clear()
            ProductReadDiagnostics.reset(SystemClock.elapsedRealtime())
            ProductReadRequest.start(SystemClock.elapsedRealtime())
            val launch = packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE)
            if (launch == null) { ProductReadRequest.cancel(); result.text = "DEGIRO-App nicht gefunden." }
            else runCatching { startActivity(launch) }.onFailure { ProductReadRequest.cancel(); result.text = "DEGIRO konnte nicht geöffnet werden." }
        }
        button("Gelesene Werte in Bob prüfen") {
            val draft = ProductReadSession.get(SystemClock.elapsedRealtime()).draft
            if (draft.isBlank()) { refresh(); return@button }
            runCatching {
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://bob-private-scanner.onrender.com/#bob-ocr=" + Uri.encode(draft))))
            }.onFailure { result.text = "Browser konnte nicht geöffnet werden. Entwurf bleibt lokal." }
        }
        diagnostics = TextView(this).apply { textSize = 16f; setTextIsSelectable(true) }
        container.addView(diagnostics)
        button("Technische Diagnose kopieren") {
            val clipboard = getSystemService(CLIPBOARD_SERVICE) as android.content.ClipboardManager
            clipboard.setPrimaryClip(android.content.ClipData.newPlainText("Bob-Lesediagnose", ProductReadDiagnostics.report(SystemClock.elapsedRealtime())))
            android.widget.Toast.makeText(this, "Diagnose ohne Kontodaten kopiert.", android.widget.Toast.LENGTH_SHORT).show()
        }
        container.addView(TextView(this).apply {
            text = "Einmalig: Leseprüfung und Android-Dienst aktivieren. Die Männchen-Taste ist optional.\n\n1. Prüfung starten.\n2. In DEGIRO das Produkt mit sichtbarer ISIN öffnen. Bob scrollt und liest automatisch, höchstens 60 Sekunden. Bob hält den Bildschirm während dieser Prüfung automatisch wach. Währenddessen bitte nicht bedienen; die Sperrtaste bricht ab.\n3. Bob öffnet sich nach erfolgreichem Lesen automatisch und speichert die Beobachtung beim passenden Listeneintrag. Falls die Rückgabe scheitert, bleibt der Entwurf hier über ‚Gelesene Werte in Bob prüfen‘ erreichbar.\n\nEinzelseitenprüfung: nur Scrollen der geöffneten Seite. Die Morgenlisten-Funktion oben übernimmt zusätzlich die ISIN-Suche. Keine Orderbedienung. Anmeldung selbst durchführen. Bei Zeitablauf erneut starten. Ohne zugängliche Bildschirmtexte: Screenshot teilen. Entwurf verfällt nach fünf Minuten."
            textSize = 16f
        })
        val scroll = ScrollView(this).apply {
            addView(stack)
            // Keep the first/last controls outside system bars and cutouts on edge-to-edge Android.
            // Replace padding on every dispatch; never accumulate it when bars or rotation change.
            setOnApplyWindowInsetsListener { view, insets ->
                if (android.os.Build.VERSION.SDK_INT >= 30) {
                    val bars = insets.getInsets(android.view.WindowInsets.Type.systemBars() or
                        android.view.WindowInsets.Type.displayCutout())
                    view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
                } else {
                    view.setPadding(insets.systemWindowInsetLeft, insets.systemWindowInsetTop,
                        insets.systemWindowInsetRight, insets.systemWindowInsetBottom)
                }
                insets
            }
        }
        capabilityActions["Gold-Produkte suchen und auslesen"] = { startAutomaticTest() }
        capabilityActions["Gespeicherte PIN einmal eingeben"] = { startLocalLogin() }
        readerScroll = scroll
        setContentView(scroll)
        scroll.requestApplyInsets()
        val raw=intent.getStringExtra("localFormTest")
        intent.removeExtra("localFormTest")
        if(savedInstanceState==null && raw!=null) scroll.post {
            runCatching {
                val draft=StopLossDraftCodec.parse(raw,System.currentTimeMillis(),allowBuyTest=true,allowPreview=true)
                    ?: error("Entwurf abgelaufen.")
                val saved=org.json.JSONObject(MorningReadRun.refreshSourceSnapshot(this) ?: error("Bestätigte Goldliste fehlt."))
                val ids=saved.getJSONArray("isins")
                check((0 until ids.length()).any { ids.getString(it)==draft.isin }) { "ISIN fehlt in der Handy-Liste." }
                requestQuoteRefresh(saved,listOf(draft.isin),testOnly=true,formDraft=draft)
            }.onFailure { result.text=it.message }
        }
    }
    override fun onResume() {
        super.onResume()
        if (favoritesTestOnFirstResume) {
            favoritesTestOnFirstResume = false
            // Never run the ordinary reader lifecycle cleanup over an existing session.
            if (developerTestBusy()) {
                startFeedback.text = "Favoritentest wartet: Ein anderer Auftrag läuft bereits."
                return
            }
            startLocalLogin(favoritesTest = true)
            return
        }
        if(PinReadinessProbe.running) PinReadinessProbe.stop("Prüfung beendet. " + PinReadinessProbe.message)
        PhoneDiagnostics.queue(this)
        refresh()
        if(readerSettingsOpened) {
            readerSettingsOpened = false
            if (serviceEnabled()) readerSetup.visibility = android.view.View.GONE
            readerScroll.post { readerScroll.scrollTo(0, 0) }
            startFeedback.text = if(serviceEnabled())
                "✅ Bob – Handy: Produkte lesen ist aktiviert. " +
                    "Du bist wieder bei Bob. Oben „Bob starten“ drücken; keinen Shortcut einstellen."
            else
                "DEGIRO-Lesedienst ist noch nicht aktiviert. " +
                    "Samsung → Eingabehilfe → Installierte Apps → Bob – Handy: Produkte lesen. " +
                    "Den eigentlichen Dienst einschalten; der Shortcut allein genügt nicht."
        }
        statusHandler.post(statusTick)
        pendingGoalQuery?.let { query ->
            pendingGoalQuery = null
            startPreparedGoal(query)
            return
        }
        pendingCapability?.let { title ->
            pendingCapability = null
            capabilityActions[title]?.invoke()
            return
        }
        if (startGoldReadOnFirstResume) {
            startGoldReadOnFirstResume = false
            startGoldRead()
        }
        if(startCompleteFlowOnFirstResume) {
            // Starting in onCreate would run before this existing onResume
            // PIN-probe cleanup and could cancel the very login we started.
            startCompleteFlowOnFirstResume = false
            startAutomaticTest()
        }
    }
    /** Runs only on the existing foreground status tick; never starts a read or wakes the device. */
    private fun checkReviewAutoReturn(): Boolean {
        val ticket = reviewAutoReturn ?: return false
        val now = SystemClock.elapsedRealtime()
        val power = getSystemService(POWER_SERVICE) as android.os.PowerManager
        val keyguard = getSystemService(KEYGUARD_SERVICE) as android.app.KeyguardManager
        val unlocked = hasWindowFocus() && power.isInteractive && !keyguard.isKeyguardLocked &&
            !isFinishing && !isDestroyed
        val active = PhoneRemote.active() || MorningReadRun.running || GoldSearchRun.running ||
            ProductReadRequest.active(now) || PinReadinessProbe.running ||
            LoginToReadHandoff.pending(now) || MorningListDelivery.waiting || refreshPreparing
        val report = if (unlocked && !active) MorningReadRun.workflowEvidence(this) else null
        return when (WorkflowReviewGoals.automaticReturn(ticket, now, report, active, unlocked)) {
            WorkflowReviewGoals.AutoAction.RETURN -> {
                reviewAutoReturn = null
                intent.removeExtra(EXTRA_REVIEW_RETURN)
                val version = WorkflowReviewGoals.version(report) ?: return false
                setResult(RESULT_OK, Intent().putExtra(EXTRA_REVIEW_BATCH, version.batch)
                    .putExtra(EXTRA_REVIEW_REVISION, version.revision))
                finish()
                true
            }
            WorkflowReviewGoals.AutoAction.EXPIRED -> {
                reviewAutoReturn = null
                intent.removeExtra(EXTRA_REVIEW_RETURN)
                startFeedback.text = "Automatische Fortsetzung abgelaufen · Prüfauftrag bei Bedarf neu starten."
                false
            }
            WorkflowReviewGoals.AutoAction.WAIT -> false
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.hasExtra(EXTRA_GOAL_QUERY) || intent.hasExtra(EXTRA_CAPABILITY) ||
            intent.getBooleanExtra(EXTRA_START_GOLD_READ, false) ||
            intent.getBooleanExtra(EXTRA_START_COMPLETE_FLOW, false)) {
            reviewAutoReturn = null
            this.intent.removeExtra(EXTRA_REVIEW_RETURN)
        }
    }

    override fun onDestroy() {
        if (reviewOwner?.get() === this) reviewOwner = null
        reviewAutoReturn = null
        if (favoritesLoginTicket == WorkflowLoginHandoff.generation && favoritesLoginTicket != null) {
            WorkflowLoginHandoff.clear()
            if (PinReadinessProbe.localLoginActive) PinReadinessProbe.stop("Favoritentest beendet.")
        }
        super.onDestroy()
    }

    override fun onPause() { refreshTickets.cancel();refreshPreparing=false;statusHandler.removeCallbacks(statusTick); super.onPause() }
    /** Explicit local button: reuse the verified login, then wait for remote read commands. */
    /** Use the established complete reader, including its local login and
     * automatic search/list/detail/return flow. No remote step loop. */
    /** Owner opens the settings screen before starting this passive session.
     * No search, screenshot, local login, PIN or product read starts here.
     */
    private fun startAccountSettingsSession(ownerConfirmedProfile:String?=null) {
        var sessionStarted=false
        runCatching {
            check(preferences.getBoolean("enabled",false) && serviceEnabled() &&
                ProductReadDiagnostics.connected) { "Lesedienst und Diagnose zuerst verbinden." }
            check(PhoneDiagnostics.paired(this)) {
                "Automatische Diagnose in Bob Handy erst verbinden und freigeben."
            }
            check(!PhoneRemote.active() && !PinReadinessProbe.running &&
                !LoginToReadHandoff.pending(SystemClock.elapsedRealtime()) &&
                !MorningReadRun.running && !GoldSearchRun.running &&
                !ProductReadRequest.active(SystemClock.elapsedRealtime())) {
                "Laufende Lesung oder Anmeldung zuerst beenden."
            }
            val launch=packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE)
                ?: error("DEGIRO-App fehlt.")
            PhoneRemote.start(this,accountSettingsOnly=true,
                ownerConfirmedProfile=ownerConfirmedProfile)
            sessionStarted=true
            check(PhoneRemote.active()) { "Handy-Sitzung konnte nicht gestartet werden." }
            result.text="Nur-Lesen-Sitzung aktiv. Bereits geöffnete DEGIRO-Einstellungsseite prüfen, nichts antippen. Kein Login, keine Goldsuche, keine Order."
            startActivity(launch)
        }.onFailure {
            if(sessionStarted) PhoneRemote.stop(this,"START_FAILED")
            result.text=it.message ?: "Nur-Lesen-Sitzung konnte nicht gestartet werden."
        }
    }

    private fun startChatGptSession() {
        val readerBusy = PinReadinessProbe.running || MorningReadRun.running ||
            GoldSearchRun.running || ProductReadRequest.active(SystemClock.elapsedRealtime()) ||
            LoginToReadHandoff.pending(SystemClock.elapsedRealtime())
        if (readerBusy) {
            runCatching {
                val launch = packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE)
                    ?: error("DEGIRO-App fehlt.")
                startActivity(launch)
                result.text = "Der bestehende Leselauf wird fortgesetzt. DEGIRO geöffnet lassen."
            }.onFailure { result.text = "DEGIRO konnte nicht geöffnet werden. Der bestehende Leselauf bleibt erhalten." }
            return
        }
        // End only an idle step-by-step session. The complete reader owns
        // its next session and existing automatic diagnostic transmission.
        if (PhoneRemote.active()) PhoneRemote.stop(this, "STOPPED")
        startAutomaticTest()
    }
    /** Shared prerequisites for lookup and product opening: local login if enrolled, then the requested target. */
    private fun startPreparedGoal(query: String) {
        var secret: ByteArray? = null
        var started = false
        runCatching {
            require(DegiroGoal.acceptsQuery(query))
            check(preferences.getBoolean("enabled",false) && serviceEnabled() && ProductReadDiagnostics.connected) { "Lesedienst zuerst einschalten." }
            check(!PinReadinessProbe.running && !PhoneRemote.active() && !MorningReadRun.running && !GoldSearchRun.running && !ProductReadRequest.active(SystemClock.elapsedRealtime())) { "Laufenden Auftrag zuerst beenden." }
            check(PhoneDiagnostics.paired(this)) { "Automatische Diagnose unter Einrichtung verbinden, damit die vorhandene Suchbedienung verfügbar ist." }
            val launch = packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE) ?: error("DEGIRO-App fehlt.")
            LoginToReadHandoff.clear()
            if (LocalPinVault.exists(this)) {
                check(PhoneDiagnostics.keypadTestVerified(this) && LocalPinVault.available(this)) { "Lokale PIN-Einrichtung prüfen und Handy entsperren." }
                secret = LocalPinVault.load(this)
                LoginToReadHandoff.arm(SystemClock.elapsedRealtime(),query)
                started = true
                PinReadinessProbe.startLocalLogin(secret!!)
            } else {
                started = true
                PhoneRemote.start(this)
                check(PhoneRemote.active()) { "Handy-Sitzung konnte nicht gestartet werden." }
                GoldSearchRun.startSearch(query)
                ProductReadRequest.start(SystemClock.elapsedRealtime())
            }
            result.text = if(SeriesEvidence.validIsin(query)) "Produkt $query: DEGIRO öffnen, Anmeldung bei Bedarf lokal abschließen, ISIN suchen und das eindeutig passende Produkt öffnen."
                else "$query-Hebelprodukte: DEGIRO öffnen, bei Bedarf gespeicherte PIN einmal lokal verwenden, Suchfeld öffnen, $query eintragen und Hebelprodukte anzeigen. Ohne gespeicherte PIN muss DEGIRO bereits angemeldet sein."
            startActivity(launch)
        }.onFailure {
            LoginToReadHandoff.clear()
            if (started) {
                if (PinReadinessProbe.running) PinReadinessProbe.stop("Suchauftrag konnte nicht gestartet werden.")
                GoldSearchRun.stop("START_FAILED",java.time.Instant.now().toString())
                ProductReadRequest.cancel(); PhoneRemote.stop(this,"START_FAILED")
            }
            result.text = if (secret == null) it.message ?: "Suchauftrag konnte nicht gestartet werden." else "Suchauftrag konnte nicht gestartet werden; lokale PIN-Einrichtung prüfen."
        }
        secret?.fill(0)
    }
    /** Shared by the explicit PIN button and a local owner-authored chat request.
     * Consume once; never arm the product-reading handoff or send secrets away. */
    private fun startLocalLogin(favoritesTest: Boolean = false) {
        var secret: ByteArray? = null
        var started = false
        try {
            if (favoritesTest) {
                check(!developerTestBusy()) { "Laufenden Auftrag zuerst beenden." }
                check(WorkflowService.instance != null) { "Auftrags-Bedienungshilfe zuerst verbinden." }
            }
            check(preferences.getBoolean("enabled", false) && serviceEnabled() && ProductReadDiagnostics.connected) {
                "Lokale DEGIRO-Anmeldung: Lesedienst zuerst einschalten."
            }
            check(!PinReadinessProbe.running && !PhoneRemote.active() && !MorningReadRun.running && !GoldSearchRun.running && !ProductReadRequest.active(SystemClock.elapsedRealtime())) {
                "Lokale DEGIRO-Anmeldung: laufenden Auftrag zuerst beenden."
            }
            check(LocalPinVault.exists(this)) { "Keine DEGIRO-PIN lokal gespeichert. Unter Einrichtung die PIN nur auf diesem Handy einrichten; nicht ins Auftragsfeld schreiben." }
            check(PhoneDiagnostics.keypadTestVerified(this)) { "Lokale DEGIRO-Anmeldung: zuerst den Tastaturtest unter Einrichtung abschließen." }
            check(LocalPinVault.available(this)) { "Handy entsperren, damit die lokal gespeicherte PIN verwendet werden kann." }
            val launch = packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE) ?: error("DEGIRO-App fehlt.")
            secret = LocalPinVault.load(this)
            LoginToReadHandoff.clear()
            if (favoritesTest) {
                // Continue only on the existing verified-Market-screen signal.
                // No generic protected-view permission, no product-reader handoff.
                WorkflowLoginHandoff.arm(SystemClock.elapsedRealtime(), onFailure = { reason ->
                    favoritesLoginTicket = null
                    if (!isDestroyed) startFeedback.text = reason
                }) {
                    favoritesLoginTicket = null
                    val service = WorkflowService.instance
                    if (isDestroyed || isFinishing || developerTestBusy() || service == null) {
                        if (!isDestroyed) startFeedback.text = "Favoritentest nicht fortgesetzt: anderer Auftrag oder Dienst nicht verfügbar."
                    } else {
                        val plan = listOf(WorkflowStep(WorkflowAction.CLICK, "Favoriten", selectsTab = true))
                        if (service.beginReplay(WorkflowAppRoute.DEGIRO, plan, "Entwicklertest: Favoriten", "Favoriten")) {
                            service.useExistingDegiroSession()
                            startFeedback.text = "Marktseite bestätigt · separater Favoritentest gestartet. Keine Produktlesung."
                        } else startFeedback.text = "Marktseite bestätigt · Favoritentest konnte nicht starten."
                    }
                }
                favoritesLoginTicket = WorkflowLoginHandoff.generation
            }
            started = true
            PinReadinessProbe.startLocalLogin(secret)
            result.text = "DEGIRO wird geöffnet. Bob verwendet die gespeicherte PIN einmal lokal. Keine KI-Anfrage und kein anschließendes Produktlesen."
            if (favoritesTest) startFeedback.text = "Favoritentest: einmalige lokale Anmeldung läuft. Nur bei bestätigter Marktseite weiter."
            startActivity(launch)
        } catch (e: Exception) {
            if (favoritesTest && favoritesLoginTicket == WorkflowLoginHandoff.generation) {
                WorkflowLoginHandoff.clear()
                favoritesLoginTicket = null
            }
            if (started) PinReadinessProbe.stop("Lokale PIN-Eingabe gestoppt. Bitte DEGIRO prüfen.")
            result.text = if (secret == null && e is IllegalStateException) e.message
                else "Lokale PIN-Eingabe konnte nicht gestartet werden. Einrichtung, Gerätesperre und Lesedienst prüfen."
            if (favoritesTest) startFeedback.text = "Favoritentest nicht gestartet: " + result.text
        } finally { secret?.fill(0) }
    }
    /** A start failure must be visible even when the advanced controls are
     * scrolled far below the status TextView. No automatic broker navigation
     * starts merely because an old list was detected.
     */
    private fun showEntryNavigationStartProblem(reason: String, freshListNeeded: Boolean = false) {
        val message = reason.ifBlank { "Navigationstest konnte nicht gestartet werden." }
        result.text = message
        val dialog = AlertDialog.Builder(this)
            .setTitle("Navigationstest nicht gestartet")
            .setMessage(message)
            .setNegativeButton("Schließen", null)
        if (freshListNeeded) {
            dialog.setPositiveButton("Goldliste jetzt einlesen") { _, _ -> startGoldRead() }
        }
        dialog.show()
    }
    /** Run the same already audited single-product navigation/scroll/return
     * engine as a signal-triggered entry read, without waiting for a signal.
     * The owner chooses one ISIN from the actual saved imported list; server
     * independently checks the list belongs to this handset and is current.
     * Original DEGIRO observations remain research-only, never paper trades.
     */
    private fun chooseEntryNavigationTest() {
        var freshListNeeded = false
        runCatching {
            check(!refreshPreparing && !MorningReadRun.running &&
                !GoldSearchRun.running && !PinReadinessProbe.running &&
                !ProductReadRequest.active(SystemClock.elapsedRealtime()) &&
                !LoginToReadHandoff.pending(SystemClock.elapsedRealtime())) {
                "Laufende Lesung oder Anmeldung zuerst beenden."
            }
            val raw = MorningReadRun.refreshSourceSnapshot(this)
            if (raw == null) {
                freshListNeeded = true
                error("Keine bestätigte Goldliste auf dem Handy. Bitte zuerst Gold neu einlesen.")
            }
            val saved = org.json.JSONObject(raw)
            if (!saved.optString("listBatchId").matches(Regex("[a-f0-9]{32}"))) {
                freshListNeeded = true
                error("Aktuelle bestätigte Goldliste fehlt. Bitte Gold neu einlesen.")
            }
            val arr = saved.optJSONArray("isins")
            if (arr == null) {
                freshListNeeded = true
                error("Goldliste enthält keine gültigen ISINs. Bitte Gold neu einlesen.")
            }
            val names=(0 until arr.length()).map { arr.getString(it) }
                .filter { SeriesEvidence.validIsin(it) }.distinct()
            if (names.size !in 1..12) {
                freshListNeeded = true
                error("Goldliste enthält keine eindeutig lesbaren ISINs. Bitte Gold neu einlesen.")
            }
            // Android's standard AlertDialog message view takes precedence over
            // its list view. setMessage + setItems therefore hides the ISINs
            // and leaves only the Cancel button visible on the handset.
            // Make the verified ISIN list the dialog's actual content.
            AlertDialog.Builder(this).setTitle("ISIN wählen · nur Lesetest")
                .setItems(names.toTypedArray()) { _, which ->
                    requestQuoteRefresh(saved,listOf(names[which]),testOnly=true)
                }
                .setNegativeButton("Abbrechen",null).show()
        }.onFailure {
            showEntryNavigationStartProblem(
                it.message ?: "Navigationstest nicht verfügbar.", freshListNeeded)
        }
    }

    private fun chooseQuoteRefresh() {
        runCatching {
            check(!refreshPreparing && !MorningReadRun.running && !GoldSearchRun.running && !PinReadinessProbe.running) { "Lauf zuerst abschließen oder stoppen." }
            val saved=org.json.JSONObject(MorningReadRun.refreshSourceSnapshot(this) ?: error("Zuerst eine Goldliste einlesen."))
            val ids=saved.getJSONArray("isins")
            val names=(0 until ids.length()).map { ids.getString(it) }.toTypedArray()
            val batch=saved.getString("listBatchId")
            val suggested=ProductRereadMarks.suggested(this,batch,names.toList())
            val checked=BooleanArray(names.size) { names[it] in suggested }
            val labels=names.map { ProductRereadMarks.label(this,batch,it) }.toTypedArray()
            AlertDialog.Builder(this).setTitle("Produktkurse gezielt auffrischen")
                .setMultiChoiceItems(labels,checked) { dialog,which,value ->
                    if(value && checked.count { it }>3) {
                        checked[which]=false
                        (dialog as AlertDialog).listView.setItemChecked(which,false)
                        android.widget.Toast.makeText(this,"Höchstens drei Produkte pro Lauf.",android.widget.Toast.LENGTH_SHORT).show()
                    }
                }.setNegativeButton("Abbrechen",null)
                .setNeutralButton("Angemeldet · nur lesen") { _,_ ->
                    requestQuoteRefresh(saved,names.filterIndexed { i,_ -> checked[i] },alreadyLoggedInReadOnly=true)
                }.setPositiveButton("Ausgewählte Kurse lesen") { _,_ ->
                    requestQuoteRefresh(saved,names.filterIndexed { i,_ -> checked[i] })
                }.show()
        }.onFailure { result.text=it.message ?: "Kursauffrischung nicht verfügbar." }
    }
    private fun requestQuoteRefresh(saved:org.json.JSONObject, selected:List<String>,
                                    testOnly:Boolean=false, formDraft:StopLossPrefillDraft?=null,
                                    alreadyLoggedInReadOnly:Boolean=false) {
        runCatching {
            check(!alreadyLoggedInReadOnly || (!testOnly && formDraft==null)) { "Nur für die gewöhnliche Produktkurslesung." }
            check(if(testOnly) selected.size==1 else selected.size in 1..3) {
                if(testOnly) "Navigationstest: genau eine ISIN erforderlich."
                else "Ein bis drei Produkte auswählen."
            }
            check(PhoneDiagnostics.paired(this) && preferences.getBoolean("enabled",false) && serviceEnabled() && ProductReadDiagnostics.connected) { "Diagnose verbinden und Lesedienst einschalten." }
            check(!refreshPreparing) { "Kursauffrischung wird bereits vorbereitet." }
            refreshPreparing=true
            val refreshTicket=refreshTickets.issue()
            result.text="Bob prüft die ausgewählten Produkte gegen den ursprünglichen Listennachweis."
            val app=applicationContext
            Thread {
                val answer=runCatching { PhoneDiagnostics.listStatus(app,org.json.JSONObject()
                    .put("batchId",saved.getString("listBatchId")).put("refreshIsins",org.json.JSONArray(selected))) }
                runOnUiThread {
                    if(!refreshTickets.accepts(refreshTicket) || !refreshPreparing || isFinishing || isDestroyed) return@runOnUiThread
                    refreshPreparing=false
                    var secret:ByteArray?=null
                    var started=false
                    runCatching {
                        val reply=answer.getOrThrow()
                        check(reply.optString("batchId")==saved.getString("listBatchId") &&
                            reply.optJSONObject("import")?.optString("stage")=="synced")
                        val ids=reply.optJSONArray("refreshIsins") ?: error("Kursplan fehlt.")
                        val ordered=(0 until ids.length()).map { ids.getString(it) }
                        check(ordered.isNotEmpty()) { "Ausgewählte Produkte sind als beendet bestätigt; kein erneuter Kursabruf." }
                        check(ordered.size<=3 && ordered.all { it in selected })
                        val plan=SelectiveDetailPlan.parse(reply.optJSONArray("refreshPlan"),ordered) ?: error("Kursplan nicht eindeutig.")
                        check(!MorningReadRun.running && !GoldSearchRun.running && !PinReadinessProbe.running &&
                            !ProductReadRequest.active(SystemClock.elapsedRealtime()) && !LoginToReadHandoff.pending(SystemClock.elapsedRealtime())) { "Anderer Lauf aktiv; keine zweite Bedienung gestartet." }
                        val launch=packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE) ?: error("DEGIRO-App fehlt.")
                        MorningReadRun.rememberRefreshSource(this,saved.toString())
                        ProductRereadMarks.confirmRefresh(this, saved.getString("listBatchId"), reply, plan)
                        val intent=LoginToReadHandoff.DetailRefresh(saved.getString("listBatchId"),saved.getString("listUploadedAt"),plan,formDraft)
                        // A previous idle entry-read or settings session must
                        // not be re-used as an unrelated product-read session.
                        // Owner explicitly chose this refresh/test now; any
                        // already running detail, login or search was blocked.
                        if(PhoneRemote.active()) PhoneRemote.stop(this,"STOPPED")
                        // The explicit already-logged-in option never loads the PIN or starts
                        // an authentication probe. It reuses the existing no-PIN product
                        // reader; protected/login views still stop that reader.
                        if(!alreadyLoggedInReadOnly && LocalPinVault.exists(this)) {
                            check(PhoneDiagnostics.keypadTestVerified(this) && LocalPinVault.available(this)) { "Lokale PIN-Einrichtung prüfen und Handy entsperren." }
                            secret=LocalPinVault.load(this)
                            LoginToReadHandoff.arm(SystemClock.elapsedRealtime(),detailRefresh=intent)
                            started=true;PinReadinessProbe.startLocalLogin(secret!!)
                        } else {
                            if(!PhoneRemote.active()) PhoneRemote.start(this)
                            started=true;check(PhoneRemote.active())
                            MorningReadRun.beginDiscovered(this,ordered,intent.batch,plan.associate { it.isin to it.missingFields },intent.listAt)
                            if(formDraft!=null) StopLossPrefillSession.bindRead(formDraft)
                            ProductReadRequest.start(SystemClock.elapsedRealtime())
                        }
                        result.text=(if(testOnly) "NAVIGATIONSTEST · " else "") +
                            "${plan.size} ausgewählte Produkte werden gelesen; ${selected.size-plan.size} bestätigte beendete Produkte ausgelassen. " +
                            if(alreadyLoggedInReadOnly) "Nur bereits angemeldete DEGIRO-Ansicht; keine PIN-Prüfung. Bei Anmeldung stoppt der Leser."
                            else "Ohne gespeicherte PIN muss DEGIRO angemeldet sein."
                        startActivity(launch)
                    }.onFailure {
                        if(started) {
                            LoginToReadHandoff.clear()
                            if(PinReadinessProbe.localLoginActive) PinReadinessProbe.stop("Kursauffrischung gestoppt.")
                            MorningReadRun.stop(this,"TRANSFER_ERROR");ProductReadRequest.cancel();PhoneRemote.stop(this,"START_FAILED")
                        }
                        val reason=it.message ?: "Kursauffrischung nicht gestartet."
                        if(testOnly) showEntryNavigationStartProblem(reason)
                        else result.text=reason
                    }.also { secret?.fill(0) }
                }
            }.start()
        }.onFailure {
            refreshPreparing=false
            val reason=it.message ?: "Kursauffrischung nicht gestartet."
            if(testOnly) showEntryNavigationStartProblem(reason)
            else result.text=reason
        }
    }
    private fun startGoldRead() {
            var startedHere=false
            var startedPhoneHere=false
            var localPin: ByteArray? = null
            var loginStartedHere=false
            runCatching {
                check(preferences.getBoolean("enabled",false) && serviceEnabled() && ProductReadDiagnostics.connected) { "Lesedienst zuerst einschalten." }
                check(!MorningReadRun.running && !GoldSearchRun.running && !PinReadinessProbe.running && !LoginToReadHandoff.pending(SystemClock.elapsedRealtime()) && !ProductReadRequest.active(SystemClock.elapsedRealtime())) { "Lauf zuerst beenden." }
                // This button starts a locally approved complete list read.
                // The guarded search-tap fallback and image upload require an
                // active PhoneRemote session. Never silently start a run that
                // cannot click the search or deliver its evidence.
                val session=GoldReadStartPolicy.decide(PhoneDiagnostics.paired(this),PhoneRemote.active())
                check(session!=GoldReadStartPolicy.Decision.BLOCK) {
                    "Zuerst die automatische Diagnose verbinden und in Bob freigeben."
                }
                val launch=packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE) ?: error("DEGIRO-App fehlt")
                val pinStored=LocalPinVault.exists(this)
                // An enrolled but unverified PIN does not veto owner-approved
                // product reads. Only the verified keypad path may type PINs.
                if(LocalPinReadStartPolicy.useVerifiedPin(pinStored,
                        PhoneDiagnostics.keypadTestVerified(this),LocalPinVault.available(this))) {
                    localPin=LocalPinVault.load(this)
                    // An idle remote session must not suppress the verified-login handoff.
                    if(PhoneRemote.active()) PhoneRemote.stop(this,"STOPPED")
                    ProductReadRequest.cancel();ProductReadSession.clear()
                    LoginToReadHandoff.arm(SystemClock.elapsedRealtime(),freshGold=true)
                    loginStartedHere=true
                    PinReadinessProbe.startLocalLogin(localPin!!)
                    result.text="DEGIRO wird geöffnet. Bob verwendet die gespeicherte PIN einmal lokal. Erst nach bestätigter Marktseite beginnt ein neuer vollständiger Gold-Leselauf."
                    startActivity(launch)
                    return@runCatching
                }
                ProductReadRequest.cancel();ProductReadSession.clear()
                if(session==GoldReadStartPolicy.Decision.START_SESSION) {
                    PhoneRemote.start(this)
                    startedPhoneHere=true
                }
                check(PhoneRemote.active()) { "Handy-Sitzung konnte nicht gestartet werden." }
                GoldSearchRun.start()
                startedHere=true
                ProductReadRequest.startGoldList(SystemClock.elapsedRealtime())
                if(pinStored) result.text="PIN-Automatik nicht freigegeben. Bitte DEGIRO nötigenfalls selbst entsperren; Bob liest nur die Goldprodukte."
                startActivity(launch)
            }.onFailure {
                if(loginStartedHere) {
                    LoginToReadHandoff.clear()
                    if(PinReadinessProbe.localLoginActive) PinReadinessProbe.stop("Einmalige Anmeldung konnte nicht gestartet werden.")
                }
                if(startedHere) { GoldSearchRun.stop("STOPPED",java.time.Instant.now().toString());ProductReadRequest.cancel() }
                if(startedPhoneHere) PhoneRemote.stop(this,"START_FAILED")
                result.text=it.message ?: "Goldsuche konnte nicht gestartet werden."
            }.also { localPin?.fill(0) }
    }
    /** One explicit start: local, once-only PIN if enrolled; Gold only after
     * the actual DEGIRO Markets screen has been recognized. No PIN transport. */
    /** Owner abort is a complete reset of volatile read/login/test state.
     * Clear the PIN handoff FIRST so its asynchronous verified-login callback
     * cannot start a reader after the user pressed STOP. Never delete the
     * persistent MorningReadRun outbox or confirmed product observations.
     */
    /** A single accidental tap must not cancel an explicitly started Gold
     * reader and erase the reason it got stuck. Explicit STOP remains available
     * after confirmation; the dialog never controls DEGIRO or an order. */
    private fun requestStopConfirmation() {
        val active=MorningReadUiPolicy.stopConfirmationRequired(
            PhoneRemote.active(),GoldSearchRun.running,MorningReadRun.running,
            ProductReadRequest.active(SystemClock.elapsedRealtime()),
            PinReadinessProbe.running,
            LoginToReadHandoff.pending(SystemClock.elapsedRealtime()),
            MorningListDelivery.waiting)
        if(!active) {
            val pendingReview = reviewAutoReturn != null || intent.getBooleanExtra(EXTRA_REVIEW_RETURN, false)
            reviewAutoReturn = null
            intent.removeExtra(EXTRA_REVIEW_RETURN)
            result.text=if (pendingReview) "Prüfauftrag gestoppt. Gespeicherte Produktbelege bleiben erhalten."
                else "Kein aktiver Bob-Leselauf zum Stoppen. Gespeicherte Diagnosen und Produktbelege bleiben erhalten."
            return
        }
        AlertDialog.Builder(this)
            .setTitle("Bob-Leselauf wirklich stoppen?")
            .setMessage("Der Gold-Leser wird dadurch beendet. Bei einem hängenden Bildschirm bleiben bisherige Originalbelege erhalten; Bob kann den aktuellen Leseschritt danach nicht fortsetzen. Weiterlaufen führt ohne zusätzlichen Lesestart nur zurück zu DEGIRO.")
            .setNegativeButton("Weiterlaufen") { _, _ ->
                if(PhoneRemote.active() || GoldSearchRun.running || MorningReadRun.running) {
                    runCatching {
                        val launch=packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE)
                        if(launch!=null) startActivity(launch)
                    }
                }
            }
            .setPositiveButton("Lauf stoppen") { _, _ -> stopAndResetCurrentTest() }
            .show()
    }

    private fun stopAndResetCurrentTest() {
        reviewAutoReturn = null
        intent.removeExtra(EXTRA_REVIEW_RETURN)
        refreshTickets.cancel()
        refreshPreparing=false
        LoginToReadHandoff.clear()
        if(PinReadinessProbe.running) PinReadinessProbe.stop("PIN-Test gestoppt.")
        PhoneRemote.stop(this,"USER_STOP")
        MorningListDelivery.cancel()
        GoldSearchRun.stop("USER_STOP",java.time.Instant.now().toString())
        MorningReadRun.stop(this,"USER_STOP")
        ProductReadRequest.cancel()
        ProductReadSession.clear()
        // Preserve shape-only diagnostic counters and confirmed image outboxes
        // across an owner-confirmed STOP so the concrete navigation issue
        // remains visible. A new local read resets the counters on start.
        PhoneDiagnostics.queue(this)
        refresh()
        result.text="Leselauf auf ausdrückliche Bestätigung gestoppt. Der letzte Diagnosebericht bleibt erhalten.\n\n"+result.text
    }
    /** Explicit, time-bounded owner lock/unlock rehearsal. Distinct from
     * any market signal and from the separate live product-reading session.
     * Samsung's keyguard and credentials are never touched.
     */
    private fun startOwnerUnlockRehearsal() {
        var started=false
        runCatching {
            check(!PhoneRemote.active() && !PinReadinessProbe.running &&
                !LoginToReadHandoff.pending(SystemClock.elapsedRealtime()) &&
                !MorningReadRun.running && !GoldSearchRun.running &&
                !ProductReadRequest.active(SystemClock.elapsedRealtime())) {
                "Erst den bisherigen Lese- oder Anmeldevorgang beenden."
            }
            check(preferences.getBoolean("enabled",false) && serviceEnabled() &&
                ProductReadDiagnostics.connected) { "Zuerst den Android-Lesedienst einschalten." }
            check(PhoneDiagnostics.paired(this)) {
                "Zuerst die automatische Diagnose verbinden."
            }
            val power=getSystemService(POWER_SERVICE) as android.os.PowerManager
            val keyguard=getSystemService(KEYGUARD_SERVICE) as android.app.KeyguardManager
            check(power.isInteractive && !keyguard.isKeyguardLocked &&
                !keyguard.isDeviceLocked) {
                "Samsung zuerst selbst entsperren und anschließend den Sperrtest starten."
            }
            val launch=packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE)
                ?: error("DEGIRO-App fehlt.")
            ProductReadDiagnostics.reset(SystemClock.elapsedRealtime())
            PhoneRemote.start(this,entryReadOnly=true,resumeAfterOwnerUnlock=true,
                unlockRehearsalOnly=true)
            started=true
            result.text="Sperrtest aktiv: Samsung mit der Seitentaste sperren, danach selbst entsperren. Kein Signal und keine Produktlesung."
            startActivity(launch)
        }.onFailure {
            if(started) PhoneRemote.stop(this,"UNLOCK_TEST_START_FAILED")
            result.text=it.message ?: "Sperrtest nicht gestartet."
            val dialog=AlertDialog.Builder(this).setTitle("Sperrtest nicht gestartet")
                .setMessage(result.text).setPositiveButton("Schließen",null)
            if(it.message=="Erst den bisherigen Lese- oder Anmeldevorgang beenden.") {
                dialog.setNeutralButton("Vorherigen Test abbrechen") { _,_ ->
                    stopAndResetCurrentTest()
                }
            }
            dialog.show()
        }
    }

    /**
     * One owner press: give an immediate durable visual acknowledgement and
     * record a closed, privacy-safe reason if this specific start cannot run.
     * The separate feedback TextView is intentionally not mutated by refresh().
     * Never bypass a PIN/keyguard check or start an unapproved remote session.
     */
    private var ownerStart = false
    private fun startOwnerGold() {
        var ticket:Int? = null
        runCatching {
            val now=SystemClock.elapsedRealtime()
            check(preferences.getBoolean("enabled",false) && serviceEnabled() &&
                ProductReadDiagnostics.connected && PhoneDiagnostics.paired(this)) { "Lesedienst und Diagnose prüfen." }
            check(!PinReadinessProbe.running && !LoginToReadHandoff.pending(now) &&
                !PhoneRemote.active() && !MorningReadRun.running && !GoldSearchRun.running &&
                !MorningListDelivery.waiting && !ProductReadRequest.active(now)) { "Lauf zuerst beenden." }
            val observe=LoginToReadHandoff.observeOwnerLogin ?: error("Lesedienst nicht bereit.")
            val intent=packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE)
                ?: error("DEGIRO-App fehlt.")
            val id=LoginToReadHandoff.armOwner(now)
            ticket=id
            ownerStart=true
            startFeedback.text="Manuelle Anmeldung gewählt. Bob gibt keine PIN ein."
            android.widget.Toast.makeText(this,LoginToReadHandoff.ownerStatus,android.widget.Toast.LENGTH_LONG).show()
            observe(id)
            startActivity(intent)
        }.onFailure {
            if(ticket==LoginToReadHandoff.generation) LoginToReadHandoff.clear()
            ownerStart=false
            startFeedback.text=it.message ?: "Lesestart fehlgeschlagen."
        }
    }
    private fun startAutomaticTest() {
        ownerStart=false
        readerSetup.visibility = android.view.View.GONE
        startFeedback.text = "Startknopf erkannt · DEGIRO-Lesestart wird geprüft."
        if (PhoneRemote.active() || GoldSearchRun.running || MorningReadRun.running || PinReadinessProbe.running) {
            startFeedback.text = "Bereits ein Bob-Leselauf aktiv · DEGIRO wird erneut geöffnet. Nicht mehrfach starten."
            runCatching {
                val launch = packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE)
                    ?: error("DEGIRO-App fehlt.")
                startActivity(launch)
            }.onFailure {
                startFeedback.text = "DEGIRO konnte nicht geöffnet werden: " +
                    (it.message ?: "Android hat den Start abgelehnt.") +
                    " · Der bisherige Lauf bleibt erhalten."
                result.text = startFeedback.text
                GoldSearchRun.event("START_LAUNCH_FAILED",java.time.Instant.now().toString())
                PhoneDiagnostics.queue(this)
            }
            return
        }
        // Android may have enabled the REAL accessibility reader while Bob's
        // separate local opt-in is still off. Do not send the owner back into
        // the nested Samsung shortcut settings. Ask for a fresh local consent
        // from the actual Start button, then continue the same read-only flow.
        if(serviceEnabled() && !preferences.getBoolean("enabled", false)) {
            AlertDialog.Builder(this).setTitle("Bob-Leseprüfung einmalig freigeben?")
                .setMessage("Der Samsung-Dienst „Bob – Handy: Produkte lesen“ ist bereits eingeschaltet. " +
                    "Bob darf nach deiner Bestätigung DEGIRO-Produkte nur lesen, " +
                    "die Goldliste suchen und die Ergebnisse an deinen Bob übertragen. " +
                    "Keine Orders und keine Umgehung der Samsung-Sperre.")
                .setNegativeButton("Abbrechen", null)
                .setPositiveButton("Freigeben und Bob starten") { _, _ ->
                    if(preferences.edit().putBoolean("enabled", true).commit()) {
                        startAutomaticTest()
                    } else {
                        startFeedback.text = "Bob-Lesefreigabe konnte nicht gespeichert werden. Kein DEGIRO-Start."
                    }
                }.show()
            return
        }
        var startedHere=false
        var localPin: ByteArray?=null
        var failureCode = "START_OTHER"
        fun reject(code:String, message:String):Nothing {
            failureCode = code
            error(message)
        }
        runCatching {
            if(PinReadinessProbe.running || LoginToReadHandoff.pending(SystemClock.elapsedRealtime()) ||
                PhoneRemote.active() || GoldSearchRun.running || MorningReadRun.running ||
                ProductReadRequest.active(SystemClock.elapsedRealtime()))
                reject("START_BUSY","Ein anderer Lese- oder Anmeldevorgang ist aktiv. Erst diesen Lauf beenden.")
            if(!preferences.getBoolean("enabled",false) || !serviceEnabled() ||
                !ProductReadDiagnostics.connected)
                reject("START_SERVICE_NOT_READY","Lesedienst nicht vollständig bereit. Unter „Einrichtung und weitere Möglichkeiten“ die Leseprüfung einschalten.")
            if(!PhoneDiagnostics.paired(this))
                reject("START_DIAGNOSTICS_UNPAIRED","Automatische Diagnose nicht verbunden. Unter „Einrichtung und weitere Möglichkeiten“ verbinden und freigeben.")
            val launch=packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE)
                ?: reject("START_DEGIRO_MISSING","DEGIRO-App fehlt oder ist für Bob nicht erreichbar.")
            val pinStored=LocalPinVault.exists(this)
            // A saved PIN with no verified keypad is not permission to type
            // digits. It must not block an independently owner-started,
            // read-only attempt on an already logged-in DEGIRO market page.
            if(LocalPinReadStartPolicy.useVerifiedPin(pinStored,
                    PhoneDiagnostics.keypadTestVerified(this),LocalPinVault.available(this))) {
                localPin=LocalPinVault.load(this)
                LoginToReadHandoff.arm(SystemClock.elapsedRealtime())
                PinReadinessProbe.startLocalLogin(localPin!!)
                startedHere=true
                startFeedback.text="Goldsuche mit Anmeldeprüfung angefordert. Den Status findest du unter den Schaltflächen."
                result.text=startFeedback.text
                startActivity(launch)
            } else {
                // No locally enrolled PIN: read only the already logged-in broker.
                PhoneRemote.start(this)
                startedHere=true
                if(!PhoneRemote.active()) reject("START_SESSION_FAILED","Bob-Handysitzung konnte nicht aktiviert werden: "+PhoneRemote.message)
                val existingDetails=MorningReadRun.resumeRecent(this)
                if(!existingDetails) GoldSearchRun.start()
                // The primary owner button must use the SAME full Gold-list
                // lease as the verified-PIN handoff and the original Gold
                // list reader. A resumed one-product read remains 60s.
                if(existingDetails) ProductReadRequest.start(SystemClock.elapsedRealtime())
                else ProductReadRequest.startGoldList(SystemClock.elapsedRealtime())
                startFeedback.text=if(pinStored)
                    "DEGIRO wird geöffnet · gespeicherte PIN wird ohne sicheren Tastaturnachweis NICHT verwendet. Falls nötig bitte selbst in DEGIRO anmelden; Bob liest nur die Produkte."
                    else "DEGIRO wird geöffnet · ohne gespeicherte PIN muss DEGIRO bereits angemeldet sein."
                result.text=startFeedback.text
                startActivity(launch)
            }
        }.onFailure {
            LoginToReadHandoff.clear()
            if(PinReadinessProbe.localLoginActive) PinReadinessProbe.stop("Einmalige Anmeldung konnte nicht gestartet werden.")
            if(startedHere) {
                MorningReadRun.stop(this,"START_FAILED")
                PhoneRemote.stop(this,"START_FAILED")
                GoldSearchRun.stop("STOPPED",java.time.Instant.now().toString())
                ProductReadRequest.cancel()
            }
            // An Android launch failure after successful preflight is not an
            // incorrect PIN, broker rejection, or proof of a successful action.
            if(failureCode=="START_OTHER") failureCode=if(startedHere) "START_LAUNCH_FAILED" else "START_OTHER"
            val message=it.message ?: "Start nicht möglich; technische Diagnose prüfen."
            startFeedback.text="Bob konnte nicht starten: $message"
            result.text=startFeedback.text
            GoldSearchRun.event(failureCode,java.time.Instant.now().toString())
            PhoneDiagnostics.queue(this)
            if (failureCode == "START_SERVICE_NOT_READY" && !serviceEnabled()) {
                readerSetup.visibility = android.view.View.VISIBLE
            }
        }.also { localPin?.fill(0) }
    }
    private fun primaryAction() {
        runCatching {
            check(!GoldSearchRun.running) { "Goldsuche läuft bereits. Zuerst stoppen oder Abschluss abwarten." }
            when(MorningReadUiPolicy.action(MorningReadRun.running,false,
                preferences.getBoolean("enabled",false),serviceEnabled() && ProductReadDiagnostics.connected)) {
                MorningReadUiPolicy.Action.OPEN -> {
                    val launch=packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE) ?: error("DEGIRO-App nicht gefunden.")
                    startActivity(launch)
                }
                MorningReadUiPolicy.Action.SEND -> MorningReadTransfer.showResults(this)
                MorningReadUiPolicy.Action.SETUP -> {
                    preferences.edit().putBoolean("enabled",true).apply()
                    if(serviceEnabled()) {
                        startFeedback.text = "✅ Samsung-Lesedienst bereits aktiv. " +
                            "Bob-Leseprüfung freigegeben. Oben „Bob starten“ drücken."
                        readerScroll.post { readerScroll.scrollTo(0, 0) }
                    } else {
                        readerSettingsOpened = true
                        startFeedback.text = "Samsung-Lesedienst muss erst vom Gerätebesitzer aktiviert werden. " +
                            "Danach über Home zu Bob Handy zurückkehren."
                        runCatching { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
                            .onFailure { readerSettingsOpened = false
                                startFeedback.text = "Samsung-Einstellungen nicht erreichbar. " +
                                    "Bitte Eingabehilfe → Installierte Apps öffnen." }
                    }
                }
                MorningReadUiPolicy.Action.START -> MorningReadTransfer.requestList(this)
            }
        }.onFailure { result.text=it.message ?: "Start fehlgeschlagen; gespeichertes Protokoll bleibt erhalten." }
    }
    private fun serviceEnabled(): Boolean {
        val manager = getSystemService(ACCESSIBILITY_SERVICE) as AccessibilityManager
        return manager.getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK)
            .any { it.resolveInfo.serviceInfo.packageName == packageName &&
                it.resolveInfo.serviceInfo.name == ProductReadService::class.java.name }
    }
    private fun refresh() {
        rereadMarks.text=ProductRereadMarks.summary(this)
        window.decorView.findViewWithTag<TextView>("pin_probe_status")?.text = PinReadinessProbe.message
        displayedRequestActive = ProductReadRequest.active(SystemClock.elapsedRealtime())
        val value = ProductReadSession.get(SystemClock.elapsedRealtime())
        primary.text=if(PhoneRemote.active() || GoldSearchRun.running || MorningReadRun.running) "Läuft · DEGIRO öffnen" else "Bob starten"
        val delivery=MorningListDelivery.status(this)
        displayedListDelivery=delivery
        val current=when {
            GoldSearchRun.running -> "Goldsuche läuft · vollständige Gold-Hebelproduktliste mit zehn Einträgen prüfen"
            MorningReadRun.running -> delivery+"\n\nFehlende Produktangaben lesen: "+MorningReadRun.summary()
            delivery.isNotBlank() -> delivery + "\n\n" + MorningReadRun.savedStatus(this)
            GoldSearchRun.lastCode!=null -> "Goldsuche beendet: "+MorningReadUiPolicy.reason(GoldSearchRun.lastCode.orEmpty())
            else -> MorningReadRun.summary()
        }
        val detailDelivery=ProductDetailDelivery.status(this)
        val report = MorningReadRun.goalReport(this)
        val ownerInfo=if(ownerStart && LoginToReadHandoff.ownerStatus.isNotEmpty()) LoginToReadHandoff.ownerStatus+"\n\n" else ""
        val timeoutInfo=if(!ownerStart && !PinReadinessProbe.running && !PhoneRemote.active() &&
            PinReadinessProbe.resultCode=="LOCAL_PIN_TIMEOUT") "Letzte automatische Anmeldung: "+PinReadinessProbe.message+"\n\n" else ""
        result.text=ownerInfo+timeoutInfo+current+(if(report.isBlank()) "" else "\n\n"+report)+(if(detailDelivery.isNotBlank()) "\n\n"+detailDelivery else "")+
            "\n\n"+PhoneDiagnostics.status(this)+"\n\n"+PhoneRemote.message+
            "\n\n"+BobWorkMode.status(this)+"\n\n"+BobTradeDimMode.status

        diagnostics.text = (if (preferences.getBoolean("enabled", false)) (if (serviceEnabled()) (if (ProductReadDiagnostics.connected) "Android-Lesedienst verbunden.\n" else "Dienst aktiviert, aber noch nicht mit Bob verbunden.\n") else "Android-Lesedienst noch ausgeschaltet.\n") else "Leseprüfung ausgeschaltet.\n") + (if (ProductReadRequest.active(SystemClock.elapsedRealtime())) "Prüfung wartet auf eine lesbare Produktseite (maximal 60 Sekunden).\n" else "Keine automatische Prüfung aktiv.\n") + MorningReadRun.savedStatus(this) + "\n\n" + DegiroRamTelemetry.display(this) + "\n\n" + value.message +
            (if (value.draft.isNotBlank()) "\n\n${value.draft}" else "") + "\n\n" + ProductReadDiagnostics.report(SystemClock.elapsedRealtime())
    }
}
