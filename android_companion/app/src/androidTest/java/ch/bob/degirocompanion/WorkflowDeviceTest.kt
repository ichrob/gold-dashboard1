package ch.bob.degirocompanion

import android.app.UiAutomation
import android.content.Intent
import android.os.SystemClock
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/** Executes the real AccessibilityService against a separate offline Android app. */
@RunWith(AndroidJUnit4::class)
class WorkflowDeviceTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val automation get() = instrumentation.getUiAutomation(UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES)
    private val app = "org.bob.workflowfixture"
    private val goal = "Schreibe Gold in das Suchfeld"
    private fun shell(command: String) {
        android.os.ParcelFileDescriptor.AutoCloseInputStream(automation.executeShellCommand(command)).use { it.readBytes() }
    }
    private fun main(block: () -> Unit) = instrumentation.runOnMainSync(block)
    private fun await(message: String, predicate: () -> Boolean) {
        val until = SystemClock.elapsedRealtime() + 30_000
        while (SystemClock.elapsedRealtime() < until) {
            var result = false
            main { result = predicate() }
            if (result) return
            SystemClock.sleep(100)
        }
        val root = automation.rootInActiveWindow
        android.util.Log.e("BobDeviceTest", "Active root: ${root?.packageName}; windows: ${automation.windows.map { "${it.id}:${it.type}:${it.isActive}:${it.root?.packageName}" }}")
        for (command in listOf("dumpsys window windows", "dumpsys power")) {
            android.os.ParcelFileDescriptor.AutoCloseInputStream(automation.executeShellCommand(command)).use {
                it.bufferedReader().forEachLine { line -> android.util.Log.e("BobDeviceTest", line) }
            }
        }
        fail(message + ": " + context.getSharedPreferences("workflow_selftest",0).getString("detail", "") + " / " + WorkflowService.message + " [fixture OCR: " + WorkflowService.screenshotText + "]")
    }
    @Before fun setup() {
        // This is a disposable, credential-free emulator. Keep its display awake
        // throughout the suite; never apply these shell commands to a user's phone.
        shell("svc power stayon true")
        shell("input keyevent KEYCODE_WAKEUP")
        shell("wm dismiss-keyguard")
        context.getSharedPreferences("local_workflows_v1",0).edit().clear().commit()
        WorkflowDraftStore.clear(context)
        shell("settings put secure enabled_accessibility_services " + context.packageName + "/ch.bob.degirocompanion.WorkflowService")
        shell("settings put secure accessibility_enabled 1")
        await("Service did not connect") { WorkflowService.instance != null }
    }
    @After fun cleanup() {
        main { WorkflowService.stop() }
        shell("am force-stop " + app)
        shell("settings delete secure enabled_accessibility_services")
        await("Service did not disconnect") { WorkflowService.instance == null }
    }
    @Test fun favoritesReportKeepsFirstMaskedFrameAndItsDecision() {
        val dir = java.io.File(context.noBackupFilesDir, "favorites-tests")
        val report = FavoritesTestReport.start(context)
        val log = dir.listFiles()!!.filter { it.extension == "log" }.maxBy { it.name }
        val pixels = IntArray(24 * 24) { android.graphics.Color.WHITE }
        pixels[0] = android.graphics.Color.TRANSPARENT
        report.rememberCrop(pixels, 24, 24, FavoritesStar.EDGE_COMPONENT, false)
        report.rememberCrop(IntArray(12 * 12), 12, 12, 34, true)
        report.close("Abschluss")
        val image = FavoritesCropPreview.path(log)
        try {
            java.io.DataInputStream(image.inputStream()).use { data ->
                assertEquals(FavoritesStar.EDGE_COMPONENT, data.readInt())
                assertFalse(data.readBoolean())
                val decoded = android.graphics.BitmapFactory.decodeStream(data)!!
                assertEquals(24, decoded.width)
                assertEquals(android.graphics.Color.TRANSPARENT, decoded.getPixel(0, 0))
                assertEquals(android.graphics.Color.WHITE, decoded.getPixel(1, 0))
                decoded.recycle()
            }
        } finally {
            image.delete()
            log.delete()
        }
    }

    @Test fun selectingStoredReportOpensItsPictureBeforeTheTrace() {
        val report = FavoritesTestReport.start(context)
        report.rememberCrop(IntArray(24 * 24) { android.graphics.Color.WHITE }, 24, 24, -1, false)
        report.close("Abschluss")
        val log = java.io.File(context.noBackupFilesDir, "favorites-tests").listFiles()!!
            .filter { it.extension == "log" }.maxBy { it.name }
        try {
            androidx.test.core.app.ActivityScenario.launch(MainActivity::class.java).use { scenario ->
                scenario.onActivity { FavoritesTestReport.show(it) }
                val title = java.time.format.DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm:ss")
                    .withZone(java.time.ZoneId.systemDefault()).format(java.time.Instant.ofEpochMilli(log.nameWithoutExtension.toLong()))
                await("Report list did not show the saved run") {
                    automation.rootInActiveWindow?.findAccessibilityNodeInfosByText(title)?.firstOrNull()?.let { row ->
                        var target: android.view.accessibility.AccessibilityNodeInfo? = row
                        while (target != null && !target.isClickable) target = target.parent
                        target?.performAction(android.view.accessibility.AccessibilityNodeInfo.ACTION_CLICK) == true
                    } == true
                }
                await("Picture did not open directly") {
                    automation.rootInActiveWindow?.findAccessibilityNodeInfosByText("Diagnosebild · Erste Bildprüfung")?.isNotEmpty() == true
                }
            }
        } finally {
            FavoritesCropPreview.path(log).delete()
            log.delete()
        }
    }

    private fun launch(mode: String) {
        shell("am force-stop " + app)
        main { assertTrue(WorkflowService.instance!!.beginAutomatic(app,goal,false)) }
        context.startActivity(Intent().setClassName(app,app + ".MainActivity").putExtra("mode",mode)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
    }
    private fun verified() {
        await("Real screen result was not verified") { WorkflowService.run?.let { WorkflowAiPolicy.verified(it) } == true }
        assertNotNull(WorkflowLibrary.match(context,app,goal))
        val root = automation.rootInActiveWindow
        assertNotNull(root)
        val field = root.findAccessibilityNodeInfosByViewId(app + ":id/search_src_text").single()
        assertEquals("Gold",field.text.toString())
        assertEquals("SUCCEEDED",WorkflowHealth.diagnostic(context)!!.getString("state"))
    }
    @Test fun technicalReportQueuePersistsReservationAndExactReceipt() {
        // Offline synthetic fixture; never pair a real device or send a request.
        val prefs = context.getSharedPreferences("workflow_report_codec_fixture", 0)
        val first = WorkflowReportReceipt.Envelope("a".repeat(32), 11330, 1795791369000L,
            WorkflowReportReceipt.Outcome.STOPPED, WorkflowReportReceipt.Failure.TIMEOUT,
            WorkflowReportReceipt.Measurement(null,null,null,0,1))
        val second = first.copy(reportId="b".repeat(32),
            measurement=first.measurement.copy(attempts=0,accepted=0,rejected=0))
        fun persist(state: WorkflowReportOutbox.State) {
            assertTrue(prefs.edit().putString("queue",WorkflowReportQueueCodec.encode(state)).commit())
        }
        fun reopen() = WorkflowReportQueueCodec.decode(prefs.getString("queue",null))
        try {
            val initial = WorkflowReportOutbox.enqueue(WorkflowReportOutbox.State(),first).state
            persist(WorkflowReportOutbox.enqueue(initial,second).state)
            assertNull(reopen().pending[0].report.measurement.attempts)
            assertEquals(0,reopen().pending[1].report.measurement.attempts ?: -1)
            val attempt = WorkflowReportOutbox.begin(reopen(),1000L)!!
            persist(attempt.state)
            val reserved = reopen()
            assertEquals(1,reserved.pending[0].attempts)
            assertEquals(31000L,reserved.pending[0].nextAtMs)
            assertEquals(reserved,WorkflowReportOutbox.acknowledge(reserved,first.reportId,second.reportId,true))
            assertEquals(reserved,WorkflowReportOutbox.acknowledge(reserved,first.reportId,first.reportId,false))
            persist(WorkflowReportOutbox.acknowledge(reserved,first.reportId,first.reportId,true))
            assertEquals(listOf(second),reopen().pending.map { it.report })
            assertEquals(WorkflowReportOutbox.Status.RECEIVED,WorkflowReportOutbox.status(reopen(),first.reportId))
            val bad = org.json.JSONObject(WorkflowReportQueueCodec.encode(reopen()))
            bad.getJSONArray("pending").getJSONObject(0).getJSONObject("report").put("task","private")
            assertTrue(runCatching { WorkflowReportQueueCodec.decode(bad.toString()) }.isFailure)
        } finally {
            prefs.edit().clear().commit()
        }
    }

    @Test fun reviewReaderReturnsItselfOnlyAfterChangedAcknowledgedFixture() {
        // Disposable emulator: local synthetic observations, no broker, no network order.
        val prefs = context.getSharedPreferences("morning_reader_v1", 0)
        val previousCurrent = prefs.getString(RunOutbox.CURRENT, null)
        val previousResume = prefs.getString(RunOutbox.RESUME, null)
        val isin = "DE000FG14AV8"
        val at = java.time.Instant.now().toString()
        fun checkpoint(revision: Int, complete: Boolean): String {
            val fields = if (complete) WorkflowProductEvidence.required else emptySet()
            val draft = (listOf("ISIN: $isin") + fields.map { "$it (Anzeige ungeprüft): fixture" }).joinToString("\n")
            val row = org.json.JSONObject().put("isin", isin)
                .put("code", if (complete) "COMPLETE" else "PARTIAL").put("draft", draft)
                .put("missingFields", org.json.JSONArray((WorkflowProductEvidence.required - fields).toList()))
            return org.json.JSONObject().put("batchId", "a".repeat(32)).put("revision", revision)
                .put("listUploadedAt", at).put("requestedCount", 1)
                .put("isins", org.json.JSONArray(listOf(isin)))
                .put("results", org.json.JSONArray(listOf(row))).put("events", org.json.JSONArray()).toString()
        }
        var reader: ProductReadActivity? = null
        try {
            assertTrue(prefs.edit().remove(RunOutbox.CURRENT).putString(RunOutbox.RESUME, checkpoint(1, true)).commit())
            val opened = instrumentation.startActivitySync(Intent(context, ProductReadActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK).putExtra(ProductReadActivity.EXTRA_REVIEW_RETURN, true)) as ProductReadActivity
            reader = opened
            await("Review reader did not acquire foreground focus") { opened.hasWindowFocus() }
            SystemClock.sleep(1500)
            main { assertFalse("Old complete checkpoint must not trigger a return", opened.isFinishing) }
            assertTrue(prefs.edit().putString(RunOutbox.CURRENT, checkpoint(2, false)).commit())
            SystemClock.sleep(1500)
            main { assertFalse("Incomplete unacknowledged checkpoint must not return", opened.isFinishing) }
            assertTrue(prefs.edit().remove(RunOutbox.CURRENT).putString(RunOutbox.RESUME, checkpoint(3, true)).commit())
            await("Reader did not return automatically on new acknowledged evidence") { opened.isFinishing || opened.isDestroyed }
        } finally {
            main { reader?.let { if (!it.isFinishing) it.finish() } }
            prefs.edit().putString(RunOutbox.CURRENT, previousCurrent).putString(RunOutbox.RESUME, previousResume).commit()
        }
    }

    @Test fun simplifiedHomeKeepsCriticalActionsAndTechnicalGroupsHidden() {
        fun findButton(view: android.view.View, text: String): android.widget.Button? {
            if (view is android.widget.Button && view.text.toString() == text) return view
            if (view is android.view.ViewGroup) for (i in 0 until view.childCount) {
                findButton(view.getChildAt(i), text)?.let { return it }
            }
            return null
        }
        val prefs = context.getSharedPreferences("bob_handy_navigation_v1",0)
        val oldExpert = prefs.getBoolean("expert",false)
        prefs.edit().putBoolean("expert",false).commit()
        val activity = instrumentation.startActivitySync(Intent(context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK)) as MainActivity
        try {
            main {
                val root = activity.window.decorView
                fun control(text: String) = findButton(root,text)!!
                val stop = control("🛑 NOT-STOPP – alle Handy- und Fernaufträge sperren")
                val start = control("▶ Bob starten · DEGIRO, Gold und fehlende Werte")
                val test = control("🧪 Bob Entwickler testen")
                val technical = control("Lokalen Archivtest jetzt einplanen")
                assertTrue(stop.isShown)
                assertTrue(start.isShown)
                assertTrue(test.isShown)
                assertFalse(technical.isShown)
                control("Mehr").performClick()
                assertFalse(start.isShown)
                assertTrue(stop.isShown)
                assertFalse(technical.isShown)
                control("▸ Speicherwartung").performClick()
                assertTrue(technical.isShown)
                control("Einfacher Modus · Experten anzeigen").performClick()
                assertTrue(control("Termux-Wartungsstatus anzeigen").isShown)
                control("Expertenmodus aktiv · vereinfachen").performClick()
                assertFalse(technical.isShown)
                control("Start").performClick()
                assertTrue(start.isShown)
                assertTrue(test.isShown)
                assertFalse(technical.isShown)
                assertFalse(MorningReadRun.running)
                assertFalse(WorkflowService.instance!!.hasActiveSession())
            }
        } finally {
            main { activity.finish() }
            prefs.edit().putBoolean("expert",oldExpert).commit()
        }
    }

    @Test fun developerTestButtonIsSeparateAndOpeningItDoesNotStartAReader() {
        fun findButton(view: android.view.View, text: String): android.widget.Button? {
            if (view is android.widget.Button && view.text.toString() == text) return view
            if (view is android.view.ViewGroup) for (i in 0 until view.childCount) {
                findButton(view.getChildAt(i), text)?.let { return it }
            }
            return null
        }
        val activity = instrumentation.startActivitySync(Intent(context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) as MainActivity
        try {
            main {
                val root = activity.window.decorView
                assertNotNull(findButton(root, "▶ Bob starten · DEGIRO, Gold und fehlende Werte"))
                val test = findButton(root, "🧪 Bob Entwickler testen")
                assertNotNull(test)
                assertFalse(WorkflowService.instance!!.hasActiveSession())
                assertTrue(test!!.performClick())
                assertFalse(WorkflowService.instance!!.hasActiveSession())
                assertFalse(MorningReadRun.running)
            }
        } finally { main { activity.finish() } }
    }

    @Test fun developerTestDetectsActiveWorkflowWithoutStoppingIt() {
        main {
            val service = WorkflowService.instance!!
            assertTrue(service.beginAutomatic(app, goal, false))
            assertTrue(developerTestBusy())
            assertTrue(service.hasActiveSession())
            WorkflowService.stop()
            assertFalse(service.hasActiveSession())
        }
    }

    @Test fun favoritesLoginTestWithDisabledReaderDoesNotArmAnyRun() {
        // Disposable emulator: no broker session, no saved PIN or login attempt.
        val prefs = context.getSharedPreferences("product_reader",0)
        val previous = prefs.getBoolean("enabled",false)
        prefs.edit().putBoolean("enabled",false).commit()
        val activity = instrumentation.startActivitySync(Intent(context, ProductReadActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            .putExtra(ProductReadActivity.EXTRA_FAVORITES_TEST_LOGIN,true)) as ProductReadActivity
        try {
            await("Missing reader must block the explicit Favorites login test") {
                val status = ProductReadActivity::class.java.getDeclaredField("startFeedback")
                    .apply { isAccessible = true }.get(activity) as android.widget.TextView
                status.text.toString().contains("Favoritentest nicht gestartet") &&
                    status.text.toString().contains("Lesedienst zuerst einschalten")
            }
            main {
                assertFalse(activity.intent.hasExtra(ProductReadActivity.EXTRA_FAVORITES_TEST_LOGIN))
                assertFalse(PinReadinessProbe.running)
                assertFalse(WorkflowLoginHandoff.pending(SystemClock.elapsedRealtime()))
                assertFalse(LoginToReadHandoff.pending(SystemClock.elapsedRealtime()))
                assertFalse(GoldSearchRun.running)
                assertFalse(MorningReadRun.running)
                assertFalse(WorkflowService.instance!!.hasActiveSession())
            }
        } finally {
            main { activity.finish() }
            prefs.edit().putBoolean("enabled",previous).commit()
        }
    }

    @Test fun directFavoritesCommandInheritsOpenRepairLikeReplay() {
        val prefs = context.getSharedPreferences("workflow_repair_v1",0)
        val previous = prefs.getString("case", null)
        val id = "ab00f229-8dbc-47aa-a16f-d48e24ec32c2"
        val steps = listOf(WorkflowStep(WorkflowAction.CLICK, "Favoriten", selectsTab=true))
        val command = WorkflowAiPolicy.commands(steps)
        fun setCase(state:String) {
            assertTrue(prefs.edit().putString("case",org.json.JSONObject()
                .put("id",id).put("state",state).put("firstReason","OTHER")
                .put("lastReason","TIMEOUT").put("firstVersion",11212)
                .put("lastVersion",11529).toString()).commit())
        }
        try {
            setCase("OPEN")
            val windowFlag = android.accessibilityservice.AccessibilityServiceInfo.FLAG_RETRIEVE_INTERACTIVE_WINDOWS
            main {
                // Start and stop on the same main-loop turn. No DEGIRO launch,
                // gesture, broker account, or screenshot is needed for this regression.
                val service = WorkflowService.instance!!
                for (direct in listOf(command, "Drücke den Favoriten-Knopf", "Klicke auf Favoriten")) {
                    assertTrue("Direct command rejected: $direct",service.beginAutomatic(WorkflowAppRoute.DEGIRO,direct,false))
                    assertEquals(id,service.repairId)
                    if (android.os.Build.VERSION.SDK_INT >= 34)
                        assertTrue(service.serviceInfo.flags and windowFlag != 0)
                    WorkflowService.stop()
                    assertEquals(0,service.serviceInfo.flags and windowFlag)
                }
                assertTrue(service.beginReplay(WorkflowAppRoute.DEGIRO,steps,command))
                assertEquals(id,service.repairId)
                WorkflowService.stop()
                assertTrue(service.beginAutomatic(app,goal,false))
                assertNull(service.repairId)
                WorkflowService.stop()
            }
            setCase("DEVICE_CONFIRMED")
            main {
                val service = WorkflowService.instance!!
                assertTrue(service.beginAutomatic(WorkflowAppRoute.DEGIRO,command,false))
                assertNull(service.repairId)
                WorkflowService.stop()
            }
        } finally {
            main { WorkflowService.stop() }
            prefs.edit().putString("case",previous).commit()
        }
    }

    @Test fun repairKeepsFirstCauseAndRequiresMatchingDeviceClick() {
        context.getSharedPreferences("workflow_repair_v1",0).edit().clear().commit()
        WorkflowRepair.failed(context, "DEGIRO-Anmeldung: LOCAL_PIN_TIMEOUT", 0)
        val id = WorkflowRepair.report(context)!!.getString("id")
        WorkflowRepair.failed(context, "Eingabefeld nicht zuordnen")
        assertEquals("LOGIN_TIMEOUT", WorkflowRepair.report(context)!!.getString("firstReason"))
        assertEquals("UNKNOWN_EDITOR", WorkflowRepair.report(context)!!.getString("lastReason"))
        WorkflowRepair.confirmed(context, id, false)
        WorkflowRepair.confirmed(context, "other", true)
        assertEquals("OPEN", WorkflowRepair.report(context)!!.getString("state"))
        WorkflowRepair.confirmed(context, id, true, "FAVORITES_TAP_SEMANTIC")
        assertEquals("DEVICE_CONFIRMED", WorkflowRepair.report(context)!!.getString("state"))
        assertEquals(id, WorkflowRepair.report(context)!!.getString("id"))
        WorkflowRepair.failed(context, "Gestoppt: andere App im Vordergrund", firstWindow = "FAVORITES_WINDOW_BOB")
        val reopened = WorkflowRepair.report(context)!!
        assertEquals(id, reopened.getString("id"))
        assertEquals("OPEN", reopened.getString("state"))
        assertEquals(1, reopened.getInt("recurrences"))
        assertEquals("FAVORITES_WINDOW_BOB", reopened.getString("firstForeignWindow"))
        assertEquals("FAVORITES_TAP_SEMANTIC", reopened.getString("lastConfirmedMethod"))
    }
    @Test fun opensSearchWritesChecksAndAdaptsSavedWorkflowToAlreadyOpenField() {
        launch("closed")
        verified()
        assertEquals(2,WorkflowService.run!!.index)
        launch("open")
        verified()
        assertEquals(1,WorkflowService.run!!.index)
    }
    @Test fun ownerSequenceOpensFutureFieldAndWritesLettersAndDecimalNumber() {
        val sequence = listOf(
            WorkflowComposer.command(WorkflowAction.CLICK, "Suche", expected="Suchfeld")!!,
            WorkflowComposer.command(WorkflowAction.WRITE, "Suchfeld", "Silber 123,45")!!,
            WorkflowComposer.command(WorkflowAction.WAIT, "Silber 123,45")!!).joinToString("\n")
        main { assertTrue(WorkflowService.instance!!.beginAutomatic(app, sequence, false)) }
        context.startActivity(Intent().setClassName(app, app + ".MainActivity").putExtra("mode", "closed")
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
        await("Sequence did not verify every step") { WorkflowService.run?.let { WorkflowAiPolicy.verified(it) } == true }
        assertEquals(3, WorkflowService.run!!.index)
        val field = automation.rootInActiveWindow.findAccessibilityNodeInfosByViewId(app + ":id/search_src_text").single()
        assertEquals("Silber 123,45", field.text.toString())
    }
    @Test fun missingScreenshotTargetUsesVerifiedNavigationBeforeClicking() {
        val first = WorkflowStep(WorkflowAction.CLICK,"Menü",expected="Suche")
        val target = WorkflowStep(WorkflowAction.CLICK,"Suche",expected="Suchfeld")
        val stored = org.json.JSONObject().put("version",1).put("app",app).put("goal","Testweg")
            .put("verifiedAt",1).put("commands",WorkflowAiPolicy.commands(listOf(first,target)))
        context.getSharedPreferences("local_workflows_v1",0).edit().putString("fixture-route",stored.toString()).commit()
        main { assertTrue(WorkflowService.instance!!.beginReplay(app,listOf(target),"Drücke auf Suche")) }
        context.startActivity(Intent().setClassName(app,app + ".MainActivity").putExtra("mode","nested")
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
        await("Verified approach did not reach the target") { WorkflowService.run?.let { WorkflowAiPolicy.verified(it) } == true }
        assertEquals(2,WorkflowService.run!!.index)
        assertEquals(1,automation.rootInActiveWindow.findAccessibilityNodeInfosByViewId(app + ":id/search_src_text").size)
    }
    @Test fun explicitNamedTestVerifiesDraftEvenWithoutAutomaticLearning() {
        val memory = context.getSharedPreferences("workflow_memory", 0)
        val store = context.getSharedPreferences("local_workflows_v1", 0)
        val oldRemember = memory.getBoolean("remember", true)
        val key = "Geplanter Test"
        val plan = LocalWorkflow.parse("Tippe auf \"Suche\" -> \"Suchfeld\"\nSchreibe \"Silber\" in \"Suchfeld\"")!!
        val record = org.json.JSONObject().put("version", 1).put("app", app)
            .put("goal", key).put("commands", WorkflowAiPolicy.commands(plan)).put("verifiedAt", 0)
        try {
            assertTrue(memory.edit().putBoolean("remember", false).commit())
            assertTrue(WorkflowLibrary.save(context, key, record))
            main { assertTrue(WorkflowService.instance!!.beginReplay(app, plan, "Starte Ablauf $key", key)) }
            context.startActivity(Intent().setClassName(app, app + ".MainActivity").putExtra("mode", "closed")
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
            await("Explicit named draft proof was not stored") {
                org.json.JSONObject(store.getString(key, null)!!).optLong("verifiedAt") > 0
            }
            assertEquals(1, store.all.size)
            assertEquals(WorkflowAiPolicy.commands(plan), org.json.JSONObject(store.getString(key, null)!!).getString("commands"))
            assertFalse(memory.getBoolean("remember", true))
        } finally {
            memory.edit().putBoolean("remember", oldRemember).commit()
        }
    }

    @Test fun localWorkflowRevisionAndReminderUpgrade() {
        val store = context.getSharedPreferences("local_workflows_v1", 0)
        val key = "Testablauf"
        fun record(label: String) = org.json.JSONObject().put("version", 1).put("app", app)
            .put("commands", "Warte auf \"$label\"")
        val proven = record("Suche").put("verifiedAt", 1234L)
        assertTrue(WorkflowLibrary.save(context, key, proven))
        assertTrue(WorkflowLibrary.save(context, key, record("Filter")))
        val draft = store.getString(key, null)!!
        assertEquals(0L, org.json.JSONObject(draft).optLong("verifiedAt"))
        assertFalse(WorkflowLibrary.restore(context, key, proven.toString()))
        assertTrue(WorkflowLibrary.restore(context, key, draft))
        assertEquals(proven.toString(), store.getString(key, null))
        val broken = record("Filter").put("commands", "")
        assertTrue(WorkflowLibrary.save(context, key, broken))
        assertEquals(1, WorkflowLibrary.audit(context).second)
        assertEquals(proven.toString(), store.getString(key, null))

        val reminders = context.getSharedPreferences("workflow_reminders_v1", 0)
        try {
            reminders.edit().putString(key, "08:00|").commit()
            assertEquals("1234567", WorkflowReminders.days(context, key))
            assertTrue(WorkflowReminders.save(context, key, 9, 30, "135"))
            assertEquals("135", WorkflowReminders.days(context, key))
            assertFalse(WorkflowReminders.save(context, key, 9, 30, ""))
            assertEquals("09:30", WorkflowReminders.time(context, key))
        } finally {
            WorkflowReminders.remove(context, key)
        }
    }

    @Test fun explicitIntegrationCommandSavesWithoutAdditionalDialog() {
        val results = context.getSharedPreferences("workflow_result_v1", 0)
        val drafts = context.getSharedPreferences("workflow_integration_drafts_v1", 0)
        val store = context.getSharedPreferences("local_workflows_v1", 0)
        val target = org.json.JSONObject().put("version", 1).put("app", app)
            .put("commands", "Tippe auf \"Menü\" -> \"Suche\"").put("verifiedAt", 1234L)
        val result = org.json.JSONObject().put("app", app).put("success", true).put("confirmed", 1)
            .put("total", 1).put("commands", "Warte auf \"Suche\"").put("request", "Suche beobachten").put("at", 5678L)
        assertTrue(WorkflowLibrary.save(context, "Tagesroutine", target))
        assertTrue(results.edit().putString("last", result.toString()).commit())
        drafts.edit().clear().commit()
        val activity = instrumentation.startActivitySync(Intent(context, WorkflowActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) as WorkflowActivity
        fun send(text: String) {
            main {
                val goal = WorkflowActivity::class.java.getDeclaredField("goal").apply { isAccessible = true }
                    .get(activity) as android.widget.EditText
                goal.setText(text)
                WorkflowActivity::class.java.getDeclaredMethod("sendMessage").apply { isAccessible = true }.invoke(activity)
            }
        }
        try {
            send("Speichere das Gelernte und integriere es in die Tagesroutine.")
            val data = org.json.JSONObject(store.getString("Tagesroutine", null)!!)
            assertEquals(target.getString("commands") + "\n" + result.getString("commands"), data.getString("commands"))
            assertEquals(0L, data.optLong("verifiedAt"))
            assertEquals(target.toString(), data.getJSONObject("lastVerified").toString())
            send("Speichere das Gelernte und integriere es in das Forschungszentrum.")
            assertEquals("server.research", WorkflowIntegrationDrafts.all(context).single().target.id)
            assertNull("Integration must not launch a workflow", WorkflowService.run)
        } finally {
            main { activity.finish() }
            results.edit().clear().commit()
            drafts.edit().clear().commit()
        }
    }

    @Test fun nativeIntegrationDraftIsLocalIdempotentAndDetectsChangedSource() {
        val drafts = context.getSharedPreferences("workflow_integration_drafts_v1", 0)
        val commands = "Warte auf \"Suche\""
        val source = org.json.JSONObject().put("version", 1).put("app", app)
            .put("commands", commands).put("verifiedAt", 1234L)
        val stage = WorkflowRoutines.Stage("Quelle", WorkflowCenterPolicy.fingerprint(app, commands))
        try {
            drafts.edit().clear().commit()
            assertFalse(WorkflowIntegrationDrafts.save(context, "server.research", stage, false))
            assertTrue(WorkflowLibrary.save(context, "Quelle", source))
            assertFalse(WorkflowIntegrationDrafts.save(context, "unknown.target", stage, false))
            assertTrue(WorkflowIntegrationDrafts.save(context, "server.research", stage, false))
            assertTrue(WorkflowIntegrationDrafts.save(context, "server.research", stage, false))
            val draft = WorkflowIntegrationDrafts.all(context).single()
            assertEquals("server.research", draft.target.id)
            assertTrue(WorkflowIntegrationDrafts.sourceAvailable(context, draft))
            assertTrue(WorkflowLibrary.save(context, "Quelle", org.json.JSONObject(source.toString()).put("verifiedAt", 0)))
            assertFalse(WorkflowIntegrationDrafts.sourceAvailable(context, draft))
            assertTrue(WorkflowIntegrationDrafts.remove(context, draft.id))
            assertTrue(WorkflowIntegrationDrafts.all(context).isEmpty())
            assertTrue(context.getSharedPreferences("local_workflows_v1", 0).contains("Quelle"))
            assertNull(WorkflowService.run)
        } finally { drafts.edit().clear().commit() }
    }

    @Test fun combinedIntegrationPersistsBothRecordsAndRejectsStaleOrDuplicateSource() {
        val store = context.getSharedPreferences("local_workflows_v1", 0)
        val results = context.getSharedPreferences("workflow_result_v1", 0)
        val target = org.json.JSONObject().put("version", 1).put("app", app)
            .put("goal", "Morgendliche Einlesung").put("commands", "Warte auf \"Menü\"").put("verifiedAt", 1234L)
        val result = org.json.JSONObject().put("app", app).put("success", true).put("confirmed", 1)
            .put("total", 1).put("commands", "Warte auf \"Suche\"").put("request", "Suche beobachten").put("at", 5678L)
        try {
            assertTrue(WorkflowLibrary.save(context, "Morgendliche Einlesung", target))
            assertTrue(results.edit().putString("last", result.toString()).commit())
            val failed = org.json.JSONObject(result.toString()).put("success", false)
            assertTrue(results.edit().putString("last", failed.toString()).commit())
            assertFalse(WorkflowLibrary.integrateLatest(context, "Morgendliche Einlesung", target.toString(), result.toString(), 1))
            assertFalse(WorkflowLibrary.integrateLatest(context, "Morgendliche Einlesung", target.toString(), failed.toString(), 1))
            assertEquals(1, store.all.size)
            assertTrue(results.edit().putString("last", result.toString()).commit())
            assertTrue(WorkflowLibrary.integrateLatest(context, "Morgendliche Einlesung", target.toString(), result.toString(), 1))
            val saved = store.getString("Morgendliche Einlesung", null)!!
            val draft = org.json.JSONObject(saved)
            assertEquals(2, store.all.size)
            assertEquals(0L, draft.optLong("verifiedAt"))
            assertEquals(target.toString(), draft.getJSONObject("lastVerified").toString())
            assertEquals(target.getString("commands") + "\n" + result.getString("commands"), draft.getString("commands"))
            assertEquals(5678L, org.json.JSONObject(store.getString("Suche beobachten", null)!!).optLong("verifiedAt"))
            assertFalse(WorkflowLibrary.integrateLatest(context, "Morgendliche Einlesung", saved, result.toString(), 2))
            assertTrue(WorkflowLibrary.restore(context, "Morgendliche Einlesung", saved))
            assertTrue(WorkflowLibrary.integrateLatest(context, "Morgendliche Einlesung", target.toString(), result.toString(), 1))
            assertEquals(2, store.all.size) // existing verified source reused
        } finally { results.edit().clear().commit() }
    }

    @Test fun reusableLibraryEditorPreservesSourceAndVerifiedDestination() {
        val store = context.getSharedPreferences("local_workflows_v1", 0)
        fun record(label: String) = org.json.JSONObject().put("version", 1).put("app", app)
            .put("goal", label).put("commands", "Warte auf \"$label\"").put("verifiedAt", 1234L)
        val source = record("Suche")
        val destination = record("Menü")
        assertTrue(WorkflowLibrary.save(context, "Quelle", source))
        assertTrue(WorkflowLibrary.save(context, "Ziel", destination))
        val activity = instrumentation.startActivitySync(Intent(context, WorkflowActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) as WorkflowActivity
        fun item(text: String): android.view.accessibility.AccessibilityNodeInfo? =
            automation.rootInActiveWindow?.findAccessibilityNodeInfosByText(text)
                ?.firstOrNull { it.text?.toString() == text }
        fun click(text: String) {
            await("Library editor missing $text") { item(text) != null }
            val node = item(text) ?: error("Missing $text")
            val target = if (node.isClickable) node else node.parent
            assertTrue("Could not select $text",
                target?.performAction(android.view.accessibility.AccessibilityNodeInfo.ACTION_CLICK) == true)
        }
        fun open(key: String) {
            main {
                WorkflowActivity::class.java.getDeclaredMethod("showLibraryItem", String::class.java)
                    .apply { isAccessible = true }.invoke(activity, key)
            }
        }
        try {
            open("Quelle")
            click("Einzelschritt als Fähigkeit speichern")
            click("1. WAIT · Suche")
            fun editor() = automation.rootInActiveWindow?.let { root ->
                fun find(node: android.view.accessibility.AccessibilityNodeInfo): android.view.accessibility.AccessibilityNodeInfo? {
                    if (node.isEditable) return node
                    for (i in 0 until node.childCount) node.getChild(i)?.let { find(it) }?.let { return it }
                    return null
                }
                find(root)
            }
            await("Capability name editor missing") { editor() != null }
            val args = android.os.Bundle().apply {
                putCharSequence(android.view.accessibility.AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, "Baustein")
            }
            assertTrue(editor()!!.performAction(android.view.accessibility.AccessibilityNodeInfo.ACTION_SET_TEXT, args))
            fun clickSave(text: String) {
                await("Missing save button") {
                    automation.rootInActiveWindow?.findAccessibilityNodeInfosByViewId("android:id/button1")
                        ?.any { it.text?.toString().equals(text, ignoreCase = true) } == true
                }
                assertTrue(automation.rootInActiveWindow.findAccessibilityNodeInfosByViewId("android:id/button1")
                    .first { it.text?.toString().equals(text, ignoreCase = true) }
                    .performAction(android.view.accessibility.AccessibilityNodeInfo.ACTION_CLICK))
            }
            clickSave("Speichern")
            await("Reusable step not saved") { store.contains("Baustein") }
            val reusable = store.getString("Baustein", null)!!
            assertEquals(0L, org.json.JSONObject(reusable).optLong("verifiedAt"))
            assertEquals(source.getString("commands"), org.json.JSONObject(reusable).getString("commands"))
            assertEquals(source.toString(), store.getString("Quelle", null))
            // Wait for the actual reopened library, not just the preference commit.
            // A blind BACK during the dialog transition can finish the Activity.
            fun destinationRow() = automation.rootInActiveWindow
                ?.findAccessibilityNodeInfosByText("Ziel")
                ?.firstOrNull { it.text?.toString()?.startsWith("Ziel\n") == true }
            await("Reopened library missing destination") { destinationRow() != null }
            main { assertFalse("Library Activity finished during dialog transition", activity.isFinishing || activity.isDestroyed) }
            val row = destinationRow() ?: error("Destination row disappeared")
            val target = if (row.isClickable) row else row.parent
            assertTrue("Could not select destination in reopened library",
                target?.performAction(android.view.accessibility.AccessibilityNodeInfo.ACTION_CLICK) == true)
            click("Gespeicherte Fähigkeit einfügen / anhängen")
            click("Baustein · 1 Schritte · Entwurf")
            click("Am Ende anhängen")
            clickSave("Entwurf speichern")
            await("Combined draft not saved") {
                org.json.JSONObject(store.getString("Ziel", "")!!).optLong("verifiedAt") == 0L
            }
            val combined = store.getString("Ziel", null)!!
            val data = org.json.JSONObject(combined)
            assertEquals(destination.getString("commands") + "\n" + source.getString("commands"), data.getString("commands"))
            assertEquals(reusable, store.getString("Baustein", null))
            assertEquals(source.toString(), store.getString("Quelle", null))
            assertEquals(destination.toString(), data.getJSONObject("lastVerified").toString())
            assertNull("Saving a draft must never execute it", WorkflowService.run)
            assertTrue(WorkflowLibrary.restore(context, "Ziel", combined))
            assertEquals(destination.toString(), store.getString("Ziel", null))
        } finally { main { activity.finish() } }
    }

    @Test fun screenshotAndTextMessageRunsThroughComposer() = screenshotMessage(
        "Suche", "Tippe auf Suche und warte auf Suchfeld\nSchreibe Silber 123,45 in Suchfeld", false)
    @Test fun screenshotPressFavoritesSendsWithoutExpectedTextDialog() = screenshotMessage(
        "Favoriten", "drücke auf Schaltfläche Favoriten", true)
    @Test fun expectedResultScreenshotContinuesTheOriginalComposerRequest() = screenshotMessage(
        "Suche", "Drücke auf Suche", false, true)
    private fun screenshotMessage(label: String, request: String, selectTab: Boolean, resultImage: Boolean = false) {
        context.getSharedPreferences("workflow_auto_v1", 0).edit().putString("lastApp", app).commit()
        val image = android.graphics.Bitmap.createBitmap(900, 300, android.graphics.Bitmap.Config.ARGB_8888)
        val canvas = android.graphics.Canvas(image)
        canvas.drawColor(android.graphics.Color.WHITE)
        canvas.drawText(label, 40f, 160f, android.graphics.Paint().apply {
            color = android.graphics.Color.BLACK; textSize = 90f; isAntiAlias = true
        })
        val file = java.io.File(context.cacheDir, "composer-fixture.png")
        file.outputStream().use { image.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, it) }
        image.recycle()
        val activity = instrumentation.startActivitySync(Intent(context, WorkflowActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) as WorkflowActivity
        fun field(name: String): Any? = WorkflowActivity::class.java.getDeclaredField(name).apply { isAccessible = true }.get(activity)
        try {
            main {
                (field("goal") as android.widget.EditText).setText(request)
                WorkflowActivity::class.java.getDeclaredMethod("readImage", android.net.Uri::class.java, Boolean::class.javaPrimitiveType)
                    .apply { isAccessible = true }.invoke(activity, android.net.Uri.fromFile(file), true)
            }
            await("Attached screenshot was not read locally") { (field("attachmentLabels") as List<*>).contains(label) }
            main {
                fun send(view: android.view.View): android.widget.Button? {
                    if (view is android.widget.Button && view.text.toString() == "Senden") return view
                    if (view is android.view.ViewGroup) for (i in 0 until view.childCount) send(view.getChildAt(i))?.let { return it }
                    return null
                }
                assertTrue(send(activity.window.decorView)!!.performClick())
            }
            if (resultImage) {
                val prompt = field("expectedPrompt") as WorkflowExpectedResultDialog
                val resultBitmap = android.graphics.Bitmap.createBitmap(900, 300, android.graphics.Bitmap.Config.ARGB_8888)
                android.graphics.Canvas(resultBitmap).apply {
                    drawColor(android.graphics.Color.WHITE)
                    drawText("Suchfeld", 40f, 160f, android.graphics.Paint().apply { color = android.graphics.Color.BLACK; textSize = 90f; isAntiAlias = true })
                }
                val resultFile = java.io.File(context.cacheDir, "expected-result-fixture.png")
                resultFile.outputStream().use { resultBitmap.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, it) }
                resultBitmap.recycle()
                main { prompt.readImage(android.net.Uri.fromFile(resultFile)) }
                await("Expected screenshot did not supply the result marker") { prompt.resultText == "Suchfeld" }
                main {
                    val dialog = WorkflowExpectedResultDialog::class.java.getDeclaredField("dialog").apply { isAccessible = true }.get(prompt) as android.app.AlertDialog
                    dialog.getButton(android.app.AlertDialog.BUTTON_POSITIVE).performClick()
                }
            }
            fun executeButton() = automation.rootInActiveWindow
                ?.findAccessibilityNodeInfosByViewId("android:id/button1")
                ?.singleOrNull { it.isClickable && it.isEnabled &&
                    it.text?.toString().equals("Jetzt ausführen", ignoreCase = true) }
            await("Screenshot preview did not offer explicit execution") { executeButton() != null }
            assertTrue(executeButton()?.performAction(android.view.accessibility.AccessibilityNodeInfo.ACTION_CLICK) == true)
            await("Screenshot/text request did not complete") { WorkflowService.run?.let { WorkflowAiPolicy.verified(it) } == true }
            if (selectTab) {
                assertTrue(automation.rootInActiveWindow.findAccessibilityNodeInfosByText("Favoriten").single().isSelected)
                assertEquals(1,WorkflowService.run!!.index)
            } else {
                val fieldNode = automation.rootInActiveWindow.findAccessibilityNodeInfosByViewId(app + ":id/search_src_text").single()
                if (resultImage) assertTrue("Click must leave the search field empty", fieldNode.isShowingHintText)
                else assertEquals("Silber 123,45", fieldNode.text.toString())
            }
        } finally {
            main { activity.finish() }; file.delete()
        }
    }
    @Test fun learnsUnlabelledSymbolRecognizesMovedIconAndStopsOnDuplicates() {
        context.getSharedPreferences("workflow_symbols_v1",0).edit().clear().commit()
        context.startActivity(Intent().setClassName(app, app + ".MainActivity").putExtra("mode", "symbol")
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
        await("Unlabelled icon missing") { automation.rootInActiveWindow?.findAccessibilityNodeInfosByViewId(app + ":id/symbol_button")?.size == 1 }
        SystemClock.sleep(700)
        val node = automation.rootInActiveWindow.findAccessibilityNodeInfosByViewId(app + ":id/symbol_button").single()
        val bounds = android.graphics.Rect(); node.getBoundsInScreen(bounds)
        assertTrue(node.text.isNullOrBlank()); assertTrue(node.contentDescription.isNullOrBlank())
        val screenshot = automation.takeScreenshot()!!
        val pattern = WorkflowSymbolMatch.pattern(WorkflowSymbols.gray(screenshot), screenshot.width, screenshot.height,
            SymbolBox(bounds.left, bounds.top, bounds.right, bounds.bottom))!!
        screenshot.recycle()
        assertTrue(WorkflowSymbols.save(context, app, LearnedSymbol("Lupe", "Suchfeld", pattern)))
        assertNull(WorkflowSymbols.plan(context, "org.other.app", "Öffne Lupe"))
        assertEquals(0L, WorkflowSymbols.list(context,app).single().verifiedAt)
        fun start(mode: String) {
            shell("am force-stop " + app)
            main { assertTrue(WorkflowService.instance!!.beginAutomatic(app,"Öffne Lupe",false)) }
            context.startActivity(Intent().setClassName(app, app + ".MainActivity").putExtra("mode",mode)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
        }
        start("symbol-moved")
        await("Learned moved icon did not open search") { WorkflowService.run?.let { WorkflowAiPolicy.verified(it) } == true }
        assertTrue(WorkflowSymbols.list(context, app).single().verifiedAt > 0)
        assertEquals(1, automation.rootInActiveWindow.findAccessibilityNodeInfosByViewId(app + ":id/search_src_text").size)
        start("symbol-duplicate")
        await("Duplicate icons did not stop") { WorkflowService.run?.finished == true }
        assertEquals(0, WorkflowService.run!!.index)
        assertEquals(0, automation.rootInActiveWindow.findAccessibilityNodeInfosByViewId(app + ":id/search_src_text").size)
        assertTrue(WorkflowSymbols.forget(context, app, "Lupe"))
        assertNull(WorkflowSymbols.plan(context, app, "Öffne Lupe"))
    }
    @Test fun largeScreenRecordsOwnerClicksAndTextBeyondOldTreeLimits() {
        main { assertTrue(WorkflowService.instance!!.beginDemonstration(app)) }
        context.startActivity(Intent().setClassName(app,app+".MainActivity").putExtra("mode","large")
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
        await("Large screen was rejected before owner could demonstrate") {
            WorkflowService.observation?.nodes?.size?.let { it > 400 } == true
        }
        val button = automation.rootInActiveWindow.findAccessibilityNodeInfosByText("Suche").single()
        val bounds = android.graphics.Rect(); button.getBoundsInScreen(bounds)
        shell("input tap ${bounds.centerX()} ${bounds.centerY()}")
        await("Large-screen click did not open search") { WorkflowService.observation?.nodes?.any { it.editable } == true }
        val field = automation.rootInActiveWindow.findAccessibilityNodeInfosByViewId(app+":id/search_src_text").single()
        field.getBoundsInScreen(bounds)
        shell("input tap ${bounds.centerX()} ${bounds.centerY()}")
        shell("input text Silber")
        SystemClock.sleep(700)
        main { WorkflowService.endDemonstration() }
        assertEquals("Large-screen demonstration lost input: " + WorkflowService.message, "Silber", WorkflowService.demonstrationDraft!!.second.last().value)
        assertEquals(2,WorkflowService.demonstrationDraft!!.second.size)
        assertEquals("",WorkflowService.demonstrationError)
        assertNull(WorkflowService.run)
        main { WorkflowDraftStore.clear(context) }
    }
    @Test fun deepScreenAllowsVerifiedSearchWithoutSkippingContainers() {
        launch("deep")
        verified()
        assertEquals("Gold",automation.rootInActiveWindow.findAccessibilityNodeInfosByViewId(app+":id/search_src_text").single().text.toString())
    }
    @Test fun returningToBobRestoresDraftAndCanReopenDismissedSummary() {
        context.getSharedPreferences("workflow_auto_v1",0).edit().putString("lastApp",app).commit()
        val steps = listOf(WorkflowStep(WorkflowAction.CLICK,"Suche",opensSearch=true),
            WorkflowStep(WorkflowAction.WRITE,WorkflowSearch.FIELD,"Silber"))
        main {
            WorkflowService.demonstrationDraft = app to steps
            WorkflowDraftStore.save(context)
            // Simulate losing the process-local handoff before returning to Bob.
            WorkflowService.demonstrationDraft = null
        }
        val activity = instrumentation.startActivitySync(Intent(context,WorkflowActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) as WorkflowActivity
        fun dialog() = WorkflowActivity::class.java.getDeclaredField("panelDialog").apply { isAccessible=true }
            .get(activity) as android.app.AlertDialog
        try {
            main {
                assertEquals(steps,WorkflowService.demonstrationDraft!!.second)
                assertTrue(dialog().isShowing)
                assertEquals("Speichern und testen",dialog().getButton(android.app.AlertDialog.BUTTON_POSITIVE).text.toString())
                dialog().getButton(android.app.AlertDialog.BUTTON_NEGATIVE).performClick()
                assertNotNull(WorkflowService.demonstrationDraft)
                WorkflowActivity::class.java.getDeclaredMethod("showRecordedDemonstration",Boolean::class.javaPrimitiveType)
                    .apply { isAccessible=true }.invoke(activity,true)
                assertTrue(dialog().isShowing)
            }
            instrumentation.waitForIdleSync()
            main {
                dialog().getButton(android.app.AlertDialog.BUTTON_NEUTRAL).performClick()
                assertNull(WorkflowService.demonstrationDraft)
                assertFalse(WorkflowService.run?.finished == false)
            }
        } finally { main { activity.finish(); WorkflowDraftStore.clear(context) } }
    }
    @Test fun emptyRecordingExplainsWhyInsteadOfSilentlyDroppingIt() {
        context.getSharedPreferences("workflow_auto_v1",0).edit().putString("lastApp",app).commit()
        main {
            WorkflowService.demonstrationDraft = app to emptyList()
            WorkflowService.demonstrationError = "Geschützte Ansicht: Aufzeichnung beendet"
            WorkflowDraftStore.save(context)
        }
        val activity = instrumentation.startActivitySync(Intent(context,WorkflowActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) as WorkflowActivity
        try {
            main {
                val dialog = WorkflowActivity::class.java.getDeclaredField("panelDialog").apply { isAccessible=true }.get(activity) as android.app.AlertDialog
                assertTrue(dialog.isShowing)
                assertTrue(dialog.findViewById<android.widget.TextView>(android.R.id.message).text.contains("Geschützte Ansicht"))
                assertEquals("Vormachen öffnen",dialog.getButton(android.app.AlertDialog.BUTTON_POSITIVE).text.toString())
                assertNotNull(WorkflowService.demonstrationDraft)
                assertFalse(WorkflowService.run?.finished == false)
            }
        } finally { main { activity.finish(); WorkflowDraftStore.clear(context) } }
    }
    @Test fun demonstrationReviewSelectsResultAndSavesThenTestsWithoutCommandEditing() {
        context.getSharedPreferences("workflow_auto_v1",0).edit().putString("lastApp",app).commit()
        shell("am force-stop " + app)
        val activity = instrumentation.startActivitySync(Intent(context,WorkflowActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) as WorkflowActivity
        fun dialog() = WorkflowActivity::class.java.getDeclaredField("panelDialog").apply { isAccessible=true }
            .get(activity) as android.app.AlertDialog
        try {
            val draft = listOf(WorkflowStep(WorkflowAction.CLICK,"Suche",expected="ERGEBNISTEXT"),
                WorkflowStep(WorkflowAction.WRITE,app+":id/search_src_text","Silber"))
            main {
                WorkflowActivity::class.java.getDeclaredMethod("reviewDemonstration",List::class.java,Map::class.java)
                    .apply { isAccessible=true }.invoke(activity,draft,mapOf(0 to listOf("Suchfeld","Andere Ansicht")))
            }
            main {
                val list = dialog().listView
                list.performItemClick(list.getChildAt(0),0,list.adapter.getItemId(0))
            }
            main { assertTrue(dialog().getButton(android.app.AlertDialog.BUTTON_POSITIVE).performClick()) }
            await("One-tap saved demonstration did not complete") { WorkflowService.run?.let { WorkflowAiPolicy.verified(it) } == true }
            assertEquals("Silber",automation.rootInActiveWindow.findAccessibilityNodeInfosByViewId(app+":id/search_src_text").single().text.toString())
            assertTrue(context.getSharedPreferences("local_workflows_v1",0).contains("Silber eingeben"))
            assertEquals(2,WorkflowService.run!!.steps.size)
        } finally { main { activity.finish() } }
    }
    @Test fun demonstrationCreatesReviewableDraftWithoutExecutingAndCanBeReplayed() {
        context.getSharedPreferences("workflow_result_v1",0).edit().clear().commit()
        main { assertTrue(WorkflowService.instance!!.beginDemonstration(app)) }
        context.startActivity(Intent().setClassName(app,app + ".MainActivity").putExtra("mode","closed")
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
        await("Demonstration did not observe fixture") { WorkflowService.observation?.app == app }
        assertNull(WorkflowService.run)
        // The accessibility tree can precede the input-ready window. The API 35
        // log showed InputDispatcher dropping our DOWN on ActivityRecordInputSink.
        // Wait for launch/splash events to settle, then fetch fresh bounds.
        automation.waitForIdle(1000, 10000)
        val button = automation.rootInActiveWindow.findAccessibilityNodeInfosByText("Suche").single()
        val buttonSensitive = if (android.os.Build.VERSION.SDK_INT >= 34) button.isAccessibilityDataSensitive else false
        val buttonBounds = android.graphics.Rect(); button.getBoundsInScreen(buttonBounds)
        shell("input tap ${buttonBounds.centerX()} ${buttonBounds.centerY()}")
        await("Search field not observed") { WorkflowService.observation?.nodes?.any { it.editable } == true }
        val field = automation.rootInActiveWindow.findAccessibilityNodeInfosByViewId(app + ":id/search_src_text").single()
        val fieldSensitive = if (android.os.Build.VERSION.SDK_INT >= 34) field.isAccessibilityDataSensitive else false
        val fieldBounds = android.graphics.Rect(); field.getBoundsInScreen(fieldBounds)
        shell("input tap ${fieldBounds.centerX()} ${fieldBounds.centerY()}")
        shell("input text Gold")
        SystemClock.sleep(700)
        main { WorkflowService.endDemonstration() }
        assertNull(WorkflowService.run)
        val draft = WorkflowService.demonstrationDraft!!.second
        assertEquals("Events=${WorkflowService.demonstrationEvents}/${WorkflowService.demonstrationAllEvents}; sensitive=$buttonSensitive/$fieldSensitive; mask=${WorkflowService.instance!!.serviceInfo.eventTypes}; check=${WorkflowService.demonstrationCheck}; state=${WorkflowService.message}",2,draft.size); assertEquals("Gold",draft.last().value)
        assertNull(WorkflowResultStore.previous(context,app))
        // The owner reviews the click result before replaying the draft.
        val reviewed = draft.map { if (it.action == WorkflowAction.CLICK) it.copy(expected="Suchfeld") else it }
        shell("am force-stop " + app)
        main { assertTrue(WorkflowService.instance!!.begin(app,reviewed)) }
        context.startActivity(Intent().setClassName(app,app + ".MainActivity").putExtra("mode","closed")
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
        await("Reviewed demonstration did not replay") { WorkflowService.run?.let { WorkflowAiPolicy.verified(it) } == true }
        assertTrue(WorkflowResultStore.summary(context).startsWith("Erledigt"))
        val changed = WorkflowRevision.apply("Nimm Silber statt Gold",WorkflowResultStore.previous(context,app)!!)!!
        assertEquals("Silber",changed.last().value)
        assertNull(WorkflowResultStore.previous(context,"org.other.app"))
        WorkflowService.demonstrationDraft = null
    }
    @Test fun cropZoomPreservesImageSelectionAndAllowsCorrection() {
        val activity = instrumentation.startActivitySync(Intent(context,WorkflowActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) as WorkflowActivity
        val bitmap = android.graphics.Bitmap.createBitmap(400,400,android.graphics.Bitmap.Config.ARGB_8888)
        try {
            main {
                val crop = WorkflowSymbolCrop(activity,bitmap)
                val parent = android.widget.FrameLayout(activity); parent.addView(crop)
                crop.layout(0,0,400,400)
                fun touch(action: Int,x: Float,y: Float) {
                    val event = android.view.MotionEvent.obtain(0,1,action,x,y,0)
                    crop.onTouchEvent(event); event.recycle()
                }
                touch(android.view.MotionEvent.ACTION_DOWN,80f,80f); touch(android.view.MotionEvent.ACTION_UP,220f,220f)
                val before = crop.box()!!; crop.zoomBy(2f); assertEquals(before,crop.box())
                crop.zoomBy(.5f)
                touch(android.view.MotionEvent.ACTION_DOWN,80f,80f); touch(android.view.MotionEvent.ACTION_UP,60f,60f)
                assertEquals(60,crop.box()!!.left); assertEquals(220,crop.box()!!.right)
                crop.resetSelection(); assertNull(crop.box())
            }
        } finally { main { activity.finish() }; bitmap.recycle() }
    }
    @Test fun simplifiedHomeKeepsStopVisibleAndSupportsHistoryChanges() {
        context.getSharedPreferences("workflow_result_v1",0).edit().clear().commit()
        context.getSharedPreferences("workflow_auto_v1",0).edit().putString("lastApp",app).commit()
        launch("closed"); verified()
        val activity = instrumentation.startActivitySync(Intent(context,WorkflowActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) as WorkflowActivity
        fun find(view: android.view.View, text: String): android.widget.Button? {
            if (view is android.widget.Button && view.text.toString() == text) return view
            if (view is android.view.ViewGroup) for (i in 0 until view.childCount) find(view.getChildAt(i),text)?.let { return it }
            return null
        }
        fun field(name: String): Any? = WorkflowActivity::class.java.getDeclaredField(name).apply { isAccessible = true }.get(activity)
        try {
            main {
                val root = activity.window.decorView
                assertTrue((field("appLabel") as android.widget.TextView).text.contains("Workflow fixture"))
                assertNotNull(find(root,"Senden")); assertNotNull(find(root,"STOPP"))
                assertNull(find(root,"Kostenlosen KI-Zugang prüfen")); assertNull(find(root,"Auftragsfolge starten"))
                assertNotNull(find(root,"Wiederholen")); assertNotNull(find(root,"Ändern"))
                find(root,"Ändern")!!.performClick()
                val input = field("goal") as android.widget.EditText
                assertEquals(goal,input.text.toString())
                input.setText("Nimm Silber statt Gold")
            }
            SystemClock.sleep(500)
            main {
                val rect = android.graphics.Rect()
                assertTrue(find(activity.window.decorView,"STOPP")!!.getGlobalVisibleRect(rect))
                assertTrue(rect.height() > 0)
                find(activity.window.decorView,"Senden")!!.performClick()
            }
            await("History edit did not reuse the already open search") {
                WorkflowService.run?.let { WorkflowAiPolicy.verified(it) && it.steps.last().value == "Silber" } == true
            }
            val node = automation.rootInActiveWindow.findAccessibilityNodeInfosByViewId(app + ":id/search_src_text").single()
            assertEquals("Silber",node.text.toString())
            val entries = WorkflowResultStore.history(context,app)
            assertEquals(2,entries.size); assertEquals("Nimm Silber statt Gold",entries.last().optString("request"))
            assertEquals(0,WorkflowResultStore.history(context,"org.other.app").size)
        } finally { main { activity.finish() } }
    }
    @Test fun newestOwnerRequestReplacesPendingSequenceAndInvalidatesOldAnswers() {
        main {
            val service = WorkflowService.instance!!
            assertTrue(service.begin(app, listOf(WorkflowStep(WorkflowAction.WAIT, "Never appears"),
                WorkflowStep(WorkflowAction.WRITE, WorkflowSearch.FIELD, "Gold"))))
            val old = WorkflowService.run!!
            val oldEpoch = WorkflowService.epoch
            assertTrue(service.beginAutomatic(app, "Schreibe Silber in das Suchfeld", false))
            assertTrue(old.finished)
            assertTrue(WorkflowService.epoch > oldEpoch)
        }
        context.startActivity(Intent().setClassName(app, app + ".MainActivity").putExtra("mode", "open")
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
        await("Replacement was not verified") { WorkflowService.run?.let { WorkflowAiPolicy.verified(it) } == true }
        val field = automation.rootInActiveWindow.findAccessibilityNodeInfosByViewId(app + ":id/search_src_text").single()
        assertEquals("Silber", field.text.toString())
    }
    @Test fun stopAndRejectedReplacementCannotResumePreviousRun() {
        context.startActivity(Intent().setClassName(app, app + ".MainActivity").putExtra("mode", "open")
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
        await("Fixture missing") { automation.rootInActiveWindow?.packageName?.toString() == app }
        main {
            val service = WorkflowService.instance!!
            val steps = listOf(WorkflowStep(WorkflowAction.WRITE, WorkflowSearch.FIELD, "Must not appear"))
            assertTrue(service.begin(app, steps))
            val first = WorkflowService.run!!
            val beforeStop = WorkflowService.epoch
            WorkflowService.stop()
            assertTrue(first.finished); assertNull(WorkflowService.run)
            assertTrue(WorkflowService.epoch > beforeStop)
            assertTrue(service.begin(app, steps))
            val second = WorkflowService.run!!
            assertFalse(service.beginAutomatic(app, "", false))
            assertTrue(second.finished); assertNull(WorkflowService.run)
        }
        SystemClock.sleep(1500) // Let any stale scheduled polls run; none may write.
        val field = automation.rootInActiveWindow.findAccessibilityNodeInfosByViewId(app + ":id/search_src_text").single()
        assertTrue(field.isShowingHintText || field.text.isNullOrBlank())
        assertNull(WorkflowService.run)
    }
    @Test fun ambiguousOrProtectedFieldsNeverWriteOrCacheSuccess() {
        for (mode in listOf("ambiguous","protected")) {
            launch(mode)
            if (mode == "protected") {
                await("Password field did not pause the task") { WorkflowService.message.contains("warte auf die Rückkehr") }
                assertEquals("STARTED",WorkflowHealth.diagnostic(context)!!.getString("state"))
            } else await("Ambiguous screen did not stop") { WorkflowHealth.diagnostic(context)?.optString("state") == "STOPPED" }
            assertNull(WorkflowLibrary.match(context,app,goal))
            val root = automation.rootInActiveWindow
            val fields = root.findAccessibilityNodeInfosByViewId(app + ":id/search_src_text")
            assertEquals(1,fields.size)
            assertTrue(fields.all { it.isShowingHintText || it.text.isNullOrBlank() })
            assertEquals(0,WorkflowHealth.diagnostic(context)!!.getInt("confirmed"))
            if (mode == "protected") {
                context.startActivity(Intent().setClassName(app,app + ".MainActivity").putExtra("mode","open")
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
                verified()
            }
        }
    }
    @Test fun screenshotTextIsReadLocallyWithoutStartingActions() {
        main { assertTrue(WorkflowService.instance!!.begin(app,null,screenshot=true)) }
        context.startActivity(Intent().setClassName(app,app + ".MainActivity").putExtra("mode","ocr")
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
        await("Screenshot OCR did not read fixture") { WorkflowService.screenshotText.contains("314159") }
        assertNull(WorkflowService.run)
        assertNull(WorkflowLibrary.match(context,app,goal))
    }
    @Test fun degiroGoalHandsOffToReaderWithoutStartingGenericActions() {
        context.getSharedPreferences("workflow_auto_v1",0).edit()
            .putString("lastApp",WorkflowAppRoute.DEGIRO).putString("lastGoal","Gold").commit()
        context.startActivity(Intent(context,WorkflowActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
        await("Workflow screen did not open") {
            val root = automation.rootInActiveWindow
            val visible = root?.findAccessibilityNodeInfosByText("Senden")?.any { it.isVisibleToUser && it.isClickable && it.text?.toString() == "Senden" } == true
            fun scroll(node: android.view.accessibility.AccessibilityNodeInfo): Boolean {
                if (node.isScrollable && node.performAction(android.view.accessibility.AccessibilityNodeInfo.ACTION_SCROLL_FORWARD)) return true
                for (i in 0 until node.childCount) node.getChild(i)?.let { if (scroll(it)) return true }
                return false
            }
            if (!visible && root != null) scroll(root)
            visible
        }
        val input = automation.rootInActiveWindow.findAccessibilityNodeInfosByText("Auftrag eingeben").single { it.isEditable }
        assertTrue(input.performAction(android.view.accessibility.AccessibilityNodeInfo.ACTION_SET_TEXT, android.os.Bundle().apply {
            putCharSequence(android.view.accessibility.AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE,"Gold")
        }))
        val start = automation.rootInActiveWindow.findAccessibilityNodeInfosByText("Senden").single { it.isClickable && it.text?.toString() == "Senden" }
        val readerMonitor = instrumentation.addMonitor(ProductReadActivity::class.java.name,null,false)
        assertTrue(start.performAction(android.view.accessibility.AccessibilityNodeInfo.ACTION_CLICK))
        await("DEGIRO reader handoff missing") {
            automation.rootInActiveWindow?.findAccessibilityNodeInfosByText("DEGIRO lesen · Produkt und Morgenliste")?.isNotEmpty() == true
        }
        assertFalse(GoldSearchRun.running) // Fixture device has no enabled product reader.
        assertNull(WorkflowService.run)
        // This route sends a prepared Gold query to ProductReadActivity.
        // With the fixture's disabled native reader, startPreparedGoal()
        // reports its precise local preflight denial. Then test the ACTUAL
        // Bob starten button as well: it must show a persistent, specific
        // reason instead of silently replacing the old status on refresh.
        val reader = instrumentation.waitForMonitorWithTimeout(readerMonitor,5000) as? ProductReadActivity
        assertNotNull("Native DEGIRO reader did not open",reader)
        main {
            fun field(name:String) = ProductReadActivity::class.java.getDeclaredField(name)
                .apply { isAccessible=true }.get(reader!!)
            val resultView=field("result") as android.widget.TextView
            assertTrue("Native Bob reader must display the new specific start error",
                resultView.text.toString().startsWith(
                    "Bob konnte nicht starten: Lesedienst nicht vollständig bereit."))
            val button=field("primary") as android.widget.Button
            assertEquals("Bob starten",button.text.toString())
            assertTrue(button.performClick())
            val startFeedback=field("startFeedback") as android.widget.TextView
            val setup = field("readerSetup") as android.widget.Button
            assertTrue("Disabled reader must expose an inline settings action", setup.isShown)
            assertTrue(setup.text.contains(context.getString(R.string.product_reader_label)))
            assertTrue("Bob-start button did not retain its actual preflight failure",
                startFeedback.text.toString().startsWith(
                    "Bob konnte nicht starten: Lesedienst nicht vollständig bereit."))
            assertFalse(GoldSearchRun.running)
        }
        context.getSharedPreferences("workflow_auto_v1",0).edit().clear().commit()
    }
    @Test fun ownerLoginRequestUsesLocalPinRouteAndShowsMissingReaderInsteadOfAiRejection() {
        nativeRequestWithoutReader("öffne degiro und gebe selbstständig das Passwort ein zum Öffnen der App",
            "Lokale DEGIRO-Anmeldung: Lesedienst zuerst einschalten.")
    }
    @Test fun silverSearchRoutesToNativeSequenceWithoutStartingGoldImport() {
        nativeRequestWithoutReader("Suche Silber", "Lesedienst zuerst einschalten.")
    }
    @Test fun bareIsinUsesNativeLoginPrerequisitesWithoutAi() {
        nativeRequestWithoutReader("DE000PM96QY2", "Lesedienst zuerst einschalten.")
    }
    private fun nativeRequestWithoutReader(request: String, expected: String) {
        context.getSharedPreferences("workflow_auto_v1",0).edit()
            .putString("lastApp",WorkflowAppRoute.DEGIRO).commit()
        val previous = context.getSharedPreferences("product_reader",0).getBoolean("enabled",false)
        context.getSharedPreferences("product_reader",0).edit().putBoolean("enabled",false).commit()
        val monitor = instrumentation.addMonitor(ProductReadActivity::class.java.name,null,false)
        val activity = instrumentation.startActivitySync(Intent(context,WorkflowActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) as WorkflowActivity
        try {
            main {
                val input = WorkflowActivity::class.java.getDeclaredField("goal").apply { isAccessible = true }.get(activity) as android.widget.EditText
                input.setText(request)
                WorkflowActivity::class.java.getDeclaredMethod("sendMessage").apply { isAccessible = true }.invoke(activity)
            }
            val reader = instrumentation.waitForMonitorWithTimeout(monitor,5000) as? ProductReadActivity
            assertNotNull("Local PIN reader was not opened",reader)
            await("Missing reader should be explained locally") {
                automation.rootInActiveWindow?.findAccessibilityNodeInfosByText(expected)?.isNotEmpty() == true
            }
            main {
                assertFalse(reader!!.intent.hasExtra(ProductReadActivity.EXTRA_CAPABILITY))
                assertFalse(reader.intent.hasExtra(ProductReadActivity.EXTRA_GOAL_QUERY))
                val actions = ProductReadActivity::class.java.getDeclaredField("capabilityActions").apply { isAccessible = true }.get(reader) as Map<*,*>
                assertTrue(actions.keys.containsAll(WorkflowAppRoute.capabilities.map { it.title }))
                assertNull(WorkflowService.run)
                assertFalse(PinReadinessProbe.running)
                assertFalse(GoldSearchRun.running)
                assertFalse(LoginToReadHandoff.pending(SystemClock.elapsedRealtime()))
                reader.finish()
            }
        } finally {
            instrumentation.removeMonitor(monitor)
            main { activity.finish() }
            context.getSharedPreferences("product_reader",0).edit().putBoolean("enabled",previous).commit()
            context.getSharedPreferences("workflow_auto_v1",0).edit().clear().commit()
        }
    }
    @Test fun builtInSelfTestChecksClickWriteConfirmationAndScreenshot() {
        val prefs = context.getSharedPreferences("workflow_selftest",0)
        // A previous successful run must never satisfy this new device test.
        val staleId = "previous-fixture-run"
        assertTrue(prefs.edit().clear().putString("runId",staleId)
            .putString("state","SUCCEEDED").putBoolean("success",true)
            .putString("at","2020-01-01T00:00:00Z").commit())
        context.startActivity(Intent(context,WorkflowSelfTestActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
        await("Built-in self-test did not replace previous run identity") {
            val id = prefs.getString("runId",null)
            id != null && id != staleId
        }
        await("Fresh built-in self-test failed") {
            prefs.getString("state",null) == "SUCCEEDED" && prefs.getBoolean("success",false)
        }
        assertNotEquals(staleId,prefs.getString("runId",null))
        assertNotEquals("2020-01-01T00:00:00Z",prefs.getString("at",null))
        assertEquals(4,WorkflowHealth.diagnostic(context)!!.getInt("confirmed"))
        assertFalse(LocalWorkflow.allowedApp(context.packageName))
        main { assertFalse(WorkflowService.instance!!.begin(context.packageName,null)) }
    }
    @Test fun biometricFixtureOneOwnedCrossAppClickAfterSyntheticPermit() {
        // Device CI exercises the real accessibility service, NOT the real biometric sensor.
        val id = java.util.UUID.randomUUID().toString()
        val prefs = context.getSharedPreferences(BiometricFixtureSession.PREFS,0)
        assertTrue(prefs.edit().clear().commit())
        assertTrue(BiometricFixtureSession.isTrustedFixture(context))
        val grant = BiometricFixturePermit.fromBiometricResult(id,SystemClock.elapsedRealtime(),true)!!
        // An off-main call must fail without consuming the grant.
        assertFalse(WorkflowService.instance!!.startBiometricFixture(grant))
        main { assertTrue(WorkflowService.instance!!.startBiometricFixture(grant)) }
        context.startActivity(Intent().setClassName(app,app + ".MainActivity")
            .putExtra("mode",BiometricFixturePermit.MODE).putExtra(BiometricFixturePermit.EXTRA_ID,id)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
        await("Cross-app fixture single click missing") {
            prefs.getString("runId",null) == id && prefs.getString("state",null) == "PASSED"
        }
        assertEquals(1,prefs.getInt("clicks",0))
        assertTrue(prefs.getBoolean("destinationVerified",false))
        assertTrue(prefs.getBoolean("biometricVerified",false))
        main { assertFalse(WorkflowService.instance!!.startBiometricFixture(grant)) }
    }
    @Test fun stopBeforeAppLaunchInvalidatesPendingAutomation() {
        main {
            assertTrue(WorkflowService.instance!!.beginAutomatic(app,goal,false))
            WorkflowService.stop()
        }
        context.startActivity(Intent().setClassName(app,app + ".MainActivity").putExtra("mode","open").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        SystemClock.sleep(2000)
        assertNull(WorkflowService.run)
        assertNull(WorkflowLibrary.match(context,app,goal))
        assertEquals("STOPPED",WorkflowHealth.diagnostic(context)!!.getString("state"))
    }
}
