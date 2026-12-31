package ch.bob.degirocompanion

import android.app.job.JobInfo
import android.app.job.JobScheduler
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.SystemClock
import android.provider.Settings
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import android.view.accessibility.AccessibilityManager
import android.accessibilityservice.AccessibilityServiceInfo
import org.json.JSONObject
import java.security.KeyStore
import java.security.MessageDigest
import java.security.SecureRandom
import java.time.Instant
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import javax.net.ssl.HttpsURLConnection
import java.net.URL

/** Paired-device transport. Diagnostic reports exclude screen text; workflowPlan sends only explicitly reviewed context. */
internal object PhoneDiagnostics {
    /** Only one of the fixed public-safe server refusal codes, never any
     * screenshot content, ISIN, credential, URL or original exception text. */
    class ListUploadRejected(val reasonCode:String):IllegalStateException("Gold list upload rejected")
    class DetailUploadRejected:IllegalStateException("Detail report HTTP 400")
    private val listRejectionCodes=setOf(
        "LIST_SCHEMA","CAPTURE_TIME","IMAGE_FORMAT","IMAGE_SIZE",
        "APP_TEXT_INVALID","LOCAL_OCR_INVALID","DUPLICATE_IMAGE",
        "BATCH_CONFLICT","RATE_LIMIT","LIST_REJECTED"
    )
    private const val BASE="https://bob-private-scanner.onrender.com"
    private const val ALIAS="bob_diagnostic_key_v1"
    private const val PERIODIC=8201
    private const val NOW=8202
    internal const val WORKFLOW_RESULT=8203
    private val lock=Any()
    private var workflowReportInFlight=false
    private const val WORKFLOW_QUEUE="workflowTechnicalQueueV1"
    private const val PIN_INTERRUPTION_CAPABILITY="pinInterruptionCapabilityV1"
    private const val OWNER_PRODUCT_EVIDENCE="ownerProductEvidenceV1"
    private const val OWNER_CLOUDFLARE_CONFIG="ownerCloudflareConfigV1"
    private val evidenceProcess=UUID.randomUUID().toString().replace("-", "")
    private var evidenceRaw:String?=null
    private var evidenceState:OwnerProductEvidence.State?=null
    private var cloudflareRaw:String?=null
    private var cloudflareState:OwnerCloudflareConfig.State?=null
    private fun prefs(c:Context)=c.getSharedPreferences("phone_diagnostics_v1",Context.MODE_PRIVATE)
    fun paired(c:Context)=enabled(c) && prefs(c).getBoolean("paired",false)
    fun enabled(c:Context)=prefs(c).getBoolean("enabled",false)
    private fun evidenceClock(c:Context)=OwnerProductEvidence.Clock(
        System.currentTimeMillis(), SystemClock.elapsedRealtime(),
        runCatching { Settings.Global.getInt(c.contentResolver, Settings.Global.BOOT_COUNT) }.getOrNull()?.takeIf { it >= 0 },
        evidenceProcess)
    /** Only reads the existing private cache. Retain local degradation in memory;
     * another process cannot revive the persisted observation with a different clock basis. */
    fun ownerProductEvidence(c:Context):OwnerProductEvidence.State = synchronized(lock) {
        if(!paired(c))return@synchronized OwnerProductEvidence.State(null,null,"not-received")
        val raw=prefs(c).getString(OWNER_PRODUCT_EVIDENCE,null)
        val prior=if(raw==evidenceRaw) evidenceState else null
        val current=prior ?: OwnerProductEvidence.restore(raw) ?: OwnerProductEvidence.State(null,null,
            if(raw==null) "not-received" else "invalid-evidence")
        OwnerProductEvidence.advance(current,evidenceClock(c)).also { evidenceRaw=raw;evidenceState=it }
    }
    /** Pure cache read under the existing lock; no queue, request or timestamp refresh. */
    fun ownerCloudflareConfig(c:Context):OwnerCloudflareConfig.State = synchronized(lock) {
        if(!paired(c))return@synchronized OwnerCloudflareConfig.State(null,null,"not-observed")
        val raw=prefs(c).getString(OWNER_CLOUDFLARE_CONFIG,null)
        val prior=if(raw==cloudflareRaw) cloudflareState else null
        val current=prior ?: OwnerCloudflareConfig.restore(raw) ?: OwnerCloudflareConfig.State(null,null,
            if(raw==null) "not-observed" else "invalid-evidence")
        OwnerCloudflareConfig.advance(current,evidenceClock(c)).also { cloudflareRaw=raw;cloudflareState=it }
    }
    private fun key():SecretKey {
        val ks=KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(ALIAS,null) as? SecretKey)?.let { return it }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,"AndroidKeyStore").apply {
            init(KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
        }.generateKey()
    }
    private fun token(c:Context):String {
        val p=prefs(c);val cipher=Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE,key(),GCMParameterSpec(128,Base64.decode(p.getString("iv","").orEmpty(),Base64.NO_WRAP)))
        return String(cipher.doFinal(Base64.decode(p.getString("secret","").orEmpty(),Base64.NO_WRAP)),Charsets.UTF_8)
    }
    private fun digest(value:String)=MessageDigest.getInstance("SHA-256").digest(value.toByteArray()).joinToString(""){"%02x".format(it.toInt() and 255)}
    fun connect(c:Context) = synchronized(lock) {
        val p=prefs(c)
        if(!enabled(c)) {
            val value=ByteArray(32).also { SecureRandom().nextBytes(it) }.joinToString(""){"%02x".format(it.toInt() and 255)}
            val cipher=Cipher.getInstance("AES/GCM/NoPadding");cipher.init(Cipher.ENCRYPT_MODE,key())
            val encrypted=cipher.doFinal(value.toByteArray())
            check(p.edit().clear().putString("secret",Base64.encodeToString(encrypted,Base64.NO_WRAP))
                .putString("iv",Base64.encodeToString(cipher.iv,Base64.NO_WRAP)).putBoolean("enabled",true)
                .putLong("pairingAt",System.currentTimeMillis()).commit())
        }
        if(!p.getBoolean("paired",false))p.edit().putLong("pairingAt",System.currentTimeMillis()).commit()
        val hash=digest(token(c));p.edit().putString("comparison",hash.take(12)).commit()
        queue(c)
        c.startActivity(Intent(Intent.ACTION_VIEW,Uri.parse(BASE+"/handy/diagnostics#"+hash)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }
    fun workflowPlan(c:Context, body:JSONObject):JSONObject = sendDevice(c,body,"/api/android-workflow/plan",false)
    fun termuxExchange(c:Context, body:JSONObject):JSONObject = sendDevice(c,body,"/api/android-termux/exchange",false)
    fun remoteExchange(c:Context, body:JSONObject):JSONObject = sendDevice(c,body,"/api/android-remote/exchange",false)
    /** Read-only minimized server receipt; never a DEGIRO order or unlock. */
    fun tradeMonitorStatus(c:Context):JSONObject =
        sendDevice(c,JSONObject(),"/api/android-trade/status",false)
    fun uploadList(c:Context,body:JSONObject):JSONObject = sendDevice(c,body,"/api/android-list/upload",true)
    /** Opaque local identity only; no credential is decrypted to reserve a detail attempt. */
    class DetailSession internal constructor(internal val marker:String) {
        override fun toString()="DetailSession"
    }
    fun reserveDetailSession(c:Context):DetailSession? = synchronized(lock) {
        if(!paired(c))return@synchronized null
        prefs(c).getString("secret",null)?.takeIf { it.isNotEmpty() }?.let(::DetailSession)
    }
    fun detailSessionCurrent(c:Context,session:DetailSession):Boolean = synchronized(lock) {
        paired(c) && prefs(c).getString("secret",null)==session.marker
    }
    /** Only a short local commit belongs here. Never perform network I/O under this lock. */
    fun commitDetailReceipt(c:Context,session:DetailSession,commit:()->Boolean):Boolean = synchronized(lock) {
        if(!paired(c) || prefs(c).getString("secret",null)!=session.marker)return@synchronized false
        commit()
    }
    fun listStatus(c:Context,body:JSONObject,session:DetailSession?=null):JSONObject =
        sendDevice(c,body,"/api/android-list/status",false,expectedSession=session?.marker)
    fun uploadDetails(c:Context,body:JSONObject,session:DetailSession):JSONObject =
        sendDevice(c,body,"/api/android-list/details",false,expectedSession=session.marker)
    private fun sendDevice(c:Context, body:JSONObject, path:String, list:Boolean, expectedSession:String? = null):JSONObject {
        check(paired(c))
        if (expectedSession != null) check(prefs(c).getString("secret",null)==expectedSession)
        val credential=token(c)
        if (expectedSession != null) check(prefs(c).getString("secret",null)==expectedSession)
        val conn=URL(BASE+path).openConnection() as HttpsURLConnection
        try {
            conn.instanceFollowRedirects=false;conn.connectTimeout=8000;conn.readTimeout=if(path=="/api/android-workflow/plan") 45000 else 8000
            conn.requestMethod="POST";conn.doOutput=true
            conn.setRequestProperty("Authorization","Bearer "+credential)
            conn.setRequestProperty("Content-Type","application/json")
            val bytes=body.toString().toByteArray(Charsets.UTF_8);check(bytes.size<=if(list) 8100000 else if(path=="/api/android-list/details" || path=="/api/android-termux/exchange") 66000 else 24576)
            conn.setFixedLengthStreamingMode(bytes.size)
            check(paired(c) && token(c)==credential && (expectedSession == null || prefs(c).getString("secret",null)==expectedSession))
            conn.outputStream.use { it.write(bytes) }
            if(list && conn.responseCode==400) {
                // The server reason is a fixed anonymous code. Never return
                // or store its raw response body or HTTP exception text.
                val code=runCatching {
                    val stream=conn.errorStream ?: error("No refusal code")
                    val out=java.io.ByteArrayOutputStream()
                    stream.use { input ->
                        val buffer=ByteArray(256)
                        while(out.size()<1024) {
                            val n=input.read(buffer,0,minOf(buffer.size,1024-out.size()))
                            if(n<0)break
                            out.write(buffer,0,n)
                        }
                    }
                    JSONObject(String(out.toByteArray(),Charsets.UTF_8))
                        .optString("errorCode")
                }.getOrNull().takeIf { it in listRejectionCodes } ?: "LIST_REJECTED"
                throw ListUploadRejected(code)
            }
            if(path=="/api/android-list/details" && conn.responseCode==400) throw DetailUploadRejected()
            check(conn.responseCode==200)
            val text=conn.inputStream.use { stream ->
                val out=java.io.ByteArrayOutputStream();val buffer=ByteArray(1024)
                while(true) { val n=stream.read(buffer);if(n<0)break;check(out.size()+n<=32768);out.write(buffer,0,n) }
                String(out.toByteArray(),Charsets.UTF_8)
            }
            return JSONObject(text).also {
                check(it.opt("ok")==true)
                if(expectedSession!=null)check(paired(c) && prefs(c).getString("secret",null)==expectedSession)
            }
        } finally { conn.disconnect() }
    }
    fun disable(c:Context) = synchronized(lock) {
        BobTradeDimMode.stop("Diagnose-Kopplung ausgeschaltet.")
        PhoneRemote.stop(c,"PAIRING_DISABLED")
        // Local opt-out takes effect before any further worker may send.
        prefs(c).edit().clear().putString("delivery","Ausgeschaltet").commit()
        val jobs=c.getSystemService(Context.JOB_SCHEDULER_SERVICE) as JobScheduler
        jobs.cancel(PERIODIC);jobs.cancel(NOW);jobs.cancel(WORKFLOW_RESULT)
    }
    /** Uses the already explicitly paired, write-only diagnostic channel.
     * Reserve each attempt durably before network I/O; never hold the lock across I/O. */
    fun enqueueWorkflowReport(c: Context, report: WorkflowReportReceipt.Envelope) {
        val queued = synchronized(lock) {
            if (!paired(c)) return
            val p = prefs(c)
            runCatching {
                val result = WorkflowReportOutbox.enqueue(WorkflowReportQueueCodec.decode(p.getString(WORKFLOW_QUEUE, null)), report)
                check(p.edit().putString(WORKFLOW_QUEUE, WorkflowReportQueueCodec.encode(result.state))
                    .putString("workflowTechnicalLastId", report.reportId)
                    .putString("workflowTechnicalAdmission", result.result.name).commit())
                result.result == WorkflowReportOutbox.Admission.ADDED || result.result == WorkflowReportOutbox.Admission.ALREADY_PENDING
            }.getOrElse {
                p.edit().putString("workflowTechnicalAdmission", "LOCAL_STORAGE_ERROR").commit()
                false
            }
        }
        if (queued) queue(c, workflowResult=true)
    }
    fun deliverWorkflowReport(c: Context) {
        val reservation = synchronized(lock) {
            if (!paired(c) || workflowReportInFlight) return
            val p = prefs(c)
            val session = p.getString("secret", null) ?: return
            val attempt = runCatching {
                val current = WorkflowReportQueueCodec.decode(p.getString(WORKFLOW_QUEUE, null))
                val next = WorkflowReportOutbox.begin(current, System.currentTimeMillis()) ?: return
                check(p.edit().putString(WORKFLOW_QUEUE, WorkflowReportQueueCodec.encode(next.state)).commit())
                next
            }.getOrNull() ?: return
            workflowReportInFlight = true
            session to attempt.report
        }
        try {
            val (session, report) = reservation
            // Use the same pairing and fixed diagnostics URL, not a new command channel.
            val response = sendDevice(c, JSONObject().put("workflowReport", WorkflowReportQueueCodec.envelope(report)),
                "/api/android-diagnostics/report", false, expectedSession=session)
            synchronized(lock) {
                val p = prefs(c)
                if (!paired(c) || p.getString("secret", null) != session) return
                val state = WorkflowReportQueueCodec.decode(p.getString(WORKFLOW_QUEUE, null))
                val updated = WorkflowReportOutbox.acknowledge(state, report.reportId,
                    response.opt("reportId") as? String, response.opt("saved")==true)
                if (updated != state) check(p.edit().putString(WORKFLOW_QUEUE, WorkflowReportQueueCodec.encode(updated)).commit())
            }
        } catch (_: Exception) {
            // Keep the reserved report; the existing periodic diagnostic job retries it.
        } finally {
            synchronized(lock) { workflowReportInFlight = false }
        }
    }
    private fun workflowReportStatus(c: Context): String = synchronized(lock) {
        val p = prefs(c)
        val admission = p.getString("workflowTechnicalAdmission", null) ?: return@synchronized ""
        if (admission !in setOf("ADDED","ALREADY_PENDING","ALREADY_RECEIVED"))
            return@synchronized "\nTechnischer Auftragsbericht: Aufnahme nicht bestätigt ($admission)"
        val id = p.getString("workflowTechnicalLastId", null) ?: return@synchronized ""
        val state = runCatching { WorkflowReportQueueCodec.decode(p.getString(WORKFLOW_QUEUE, null)) }.getOrNull()
            ?: return@synchronized "\nTechnischer Auftragsbericht: lokaler Status nicht lesbar"
        val status = when (WorkflowReportOutbox.status(state,id)) {
            WorkflowReportOutbox.Status.RECEIVED -> "exakter Serverempfang bestätigt"
            WorkflowReportOutbox.Status.RETRY_LIMIT -> "Wiederholungslimit erreicht · lokal vorgemerkt"
            WorkflowReportOutbox.Status.PENDING -> "Serverempfang ausstehend"
            WorkflowReportOutbox.Status.UNKNOWN -> "Empfang unbekannt"
        }
        "\nTechnischer Auftragsbericht: $status · offen: ${state.pending.size}"
    }
    fun status(c:Context):String {
        val p=prefs(c)
        if(!enabled(c))return "Automatische Diagnose ausgeschaltet."
        return "Automatische Diagnose: "+p.getString("delivery","Freigabe im Browser ausstehend")+
            "\nVergleichscode: "+p.getString("comparison","")+
            (p.getString("lastAck",null)?.let { "\nLetzte Serverbestätigung: $it" } ?: "") +
            (WorkflowHealth.diagnostic(c)?.takeIf { it.optString("state")!="STARTED" }?.let { event ->
                if(event.optString("at")==p.getString("lastAckWorkflowAt",null))
                    "\nLetztes Auftragsergebnis: Serverempfang bestätigt"
                else "\nLetztes Auftragsergebnis: Empfang noch nicht bestätigt"
            } ?: "") + workflowReportStatus(c)
    }
    /** Local capability evidence only; no PIN or remote trigger. Migrates the completed 10338 test. */
    fun keypadTestVerified(c: Context): Boolean {
        val p = prefs(c)
        if (p.getBoolean("localKeypadVerified", false)) return true
        val old = runCatching { JSONObject(p.getString("pinProbe", "{}") ?: "{}") }.getOrNull()
        val valid = old != null && old.optString("result") == "KEYPAD_TEST_STATE_CYCLE_OBSERVED" && old.optBoolean("completed") &&
            old.optJSONObject("exerciseTrace")?.optString("reason") == "STATE_CYCLE"
        if (valid) p.edit().putBoolean("localKeypadVerified", true).commit()
        return valid
    }
    /** Fixed technical summary only, under the existing opt-in diagnostic authorization. */
    fun recordPinProbe(c:Context) {
        if (PinReadinessProbe.finished && PinReadinessProbe.resultCode == "KEYPAD_TEST_STATE_CYCLE_OBSERVED")
            prefs(c).edit().putBoolean("localKeypadVerified", true).commit()
        if (!enabled(c) || PinReadinessProbe.reportId.isEmpty()) return
        val summary = JSONObject().put("runId", PinReadinessProbe.reportId)
            .put("endedAt", Instant.now().toString())
            .put("result", PinReadinessProbe.resultCode)
            .put("completed", PinReadinessProbe.finished)
        PinReadinessProbe.interruptionReason?.let { reason ->
            summary.put("interruptionReason", reason)
        }
        PinReadinessProbe.symbolFlags?.let { flags ->
            summary.put("symbolFlags", JSONObject().put("enabled", flags.enabled)
                .put("labelled", flags.labelled).put("clickableFlag", flags.clickableFlag)
                .put("clickAction", flags.clickAction).put("nearbyParentAction", flags.nearbyParentAction))
        }
        PinReadinessProbe.loginMarketStatus?.let { summary.put("marketStatus", it) }
        PinReadinessProbe.loginDialogCheck?.let { check ->
            summary.put("dialogCheck", JSONObject().put("phase", check.phase.name)
                .put("owner", check.owner.name).put("stage", check.stage.name)
                .put("systemVerified", check.systemVerified).put("degiroContext", check.degiroContext)
                .put("degiroLabel", check.degiroLabel).put("biometricLabel", check.biometricLabel)
                .put("cancelLabel", check.cancelLabel).put("cancelAmbiguous", check.cancelAmbiguous).also { detail ->
                    check.ownerContext?.let { context ->
                        detail.put("ownerContext", JSONObject().put("rootKind", context.rootKind.name)
                            .put("focusedKind", context.focusedKind.name).put("sameWindow", context.sameWindow)
                            .put("fingerprintProgress", context.fingerprintProgress.name)
                            .put("lastDegiroScan", context.lastDegiroScan.name).also { owner ->
                                context.packageEvidence?.let { evidence ->
                                    owner.put("packageEvidence", JSONObject().put("name", evidence.name)
                                        .put("resolution", evidence.resolution.name))
                                }
                            })
                    }
                })
        }
        PinReadinessProbe.exerciseTrace?.let { trace ->
            summary.put("exerciseTrace", JSONObject().put("stage", trace.stage.name).put("reason", trace.reason.name))
        }
        prefs(c).edit().putString("pinProbe", summary.toString()).commit()
        queue(c)
    }
    /** Persist before queueing, so a rejected start survives process/network loss.
     * Existing opt-in and pairing gates still govern all transmission.
     */
    fun recordEntryStartFailure(c:Context, code:EntryReadStartPolicy.Code) {
        if(!enabled(c))return
        prefs(c).edit().putString("lastCode",code.name)
            .putString("lastEventAt",Instant.now().toString()).commit()
        queue(c)
    }
    fun recordFormTest(c:Context,event:JSONObject) {
        if(!enabled(c))return
        prefs(c).edit().putString("formTest",event.toString()).apply()
        queue(c)
    }
    fun snapshot(c:Context):String {
        val p=prefs(c)
        val event=runCatching { JSONObject(MorningReadRun.pending(c) ?: "{}").optJSONArray("events")?.let { it.optJSONObject(it.length()-1) } }.getOrNull()
        // The list's LIST_IMAGES_DELIVERED is not the latest error when the
        // detail reader subsequently failed. Keep only the newest timestamped
        // fixed-code observation, including the persisted report on restart.
        fun seen(code:String?,at:String?) = if(code.isNullOrBlank() || at.isNullOrBlank()) null
            else PhoneDiagnosticRecency.Event(code,at)
        PhoneDiagnosticRecency.latest(
            seen(GoldSearchRun.lastCode,GoldSearchRun.lastEventAt),
            seen(event?.optString("code"),event?.optString("at")),
            seen(p.getString("lastCode",null),p.getString("lastEventAt",null))
        )?.let { newest ->
            p.edit().putString("lastCode",PhoneDiagnosticPolicy.code(newest.code))
                .putString("lastEventAt",newest.at).commit()
        }
        val manager=c.getSystemService(Context.ACCESSIBILITY_SERVICE) as AccessibilityManager
        val active=manager.getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK).any {
            it.resolveInfo.serviceInfo.packageName==c.packageName && it.resolveInfo.serviceInfo.name==ProductReadService::class.java.name
        }
        return JSONObject().put("reportId",UUID.randomUUID().toString().replace("-",""))
            .put("observedAt",Instant.now().toString()).put("appVersionCode",c.packageManager.getPackageInfo(c.packageName,0).versionCode)
            .put("serviceEnabled",active).put("serviceConnectedInProcess",ProductReadDiagnostics.connected)
            .put("textAccess",ProductReadDiagnostics.canRead).put("windowAccess",ProductReadDiagnostics.windowAccess)
            .put("running",MorningReadRun.running || GoldSearchRun.running)
            .put("lastCode",p.getString("lastCode","NONE"))
            .put("lastEventAt",p.getString("lastEventAt",null)?.takeIf { it.isNotBlank() } ?: JSONObject.NULL)
            .also { report ->
                // Strictly bounded aggregate only, sent under already opted-in
                // technical diagnostics. Never attach screen text or product IDs.
                p.getString("formTest",null)?.let { raw ->
                    runCatching { JSONObject(raw) }.getOrNull()?.let { event ->
                        if(System.currentTimeMillis()-Instant.parse(event.getString("at")).toEpochMilli() in 0..86400000)
                            report.put("formTest",event)
                    }
                }
                val delivery = MorningReadRun.deliveryDiagnostic(c)
                report.put("runDelivery",delivery)
                    .put("pendingRun",delivery.getBoolean("currentPending") ||
                        delivery.getInt("archivedPending") > 0)
                // Piggyback on existing paired snapshots; never schedule extra uploads.
                runCatching { NativeResearchSchedule.diagnostic(c) }.getOrNull()?.let {
                    report.put("nativeResearch", it)
                }
                WorkflowRepair.report(c)?.let { item ->
                    val summary = JSONObject()
                    for (key in listOf("id", "state", "firstVersion", "firstReason", "lastVersion", "lastReason"))
                        if (item.has(key)) summary.put(key, item.get(key))
                    report.put("workflowRepair", summary)
                }
                WorkflowHealth.diagnostic(c)?.let { event ->
                    FavoritesTestReport.selectionEvidence(c, event)
                    report.put("workflow", event)
                }
                ProductDetailDelivery.diagnostic(c)?.let { report.put("detailTransfer",it) }
                DegiroRamTelemetry.forDiagnostics(c)?.let { report.put("degiroRam", it) }
                p.getString("pinProbe", null)?.let { raw ->
                    runCatching { JSONObject(raw) }.getOrNull()?.let { probe ->
                        val recent = runCatching { System.currentTimeMillis() -
                            Instant.parse(probe.getString("endedAt")).toEpochMilli() in 0..86400000 }.getOrDefault(false)
                        if (recent) report.put("pinProbe", probe)
                    }
                }
            }.toString()
    }
    fun nextReport(c:Context):String = synchronized(lock) {
        val p=prefs(c);val old=p.getString("outbox",null)
        if(old!=null && runCatching { System.currentTimeMillis()-Instant.parse(JSONObject(old).getString("observedAt")).toEpochMilli() in 0..3600000 }.getOrDefault(false))return@synchronized old
        val current=snapshot(c);check(p.edit().putString("outbox",current).commit());current
    }
    fun hasPending(c:Context)=prefs(c).contains("outbox")
    fun queue(c:Context, workflowResult:Boolean = false) {
        if(!enabled(c))return
        runCatching {
            synchronized(lock) {
                if(!enabled(c))return
                check(prefs(c).edit().putString("outbox",snapshot(c)).commit())
            }
            val jobs=c.getSystemService(Context.JOB_SCHEDULER_SERVICE) as JobScheduler
            val component=ComponentName(c,PhoneDiagnosticJob::class.java)
            if(jobs.getPendingJob(PERIODIC)==null) jobs.schedule(JobInfo.Builder(PERIODIC,component)
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPeriodic(15*60*1000L).setPersisted(true).build())
            val id=if(workflowResult) WORKFLOW_RESULT else NOW
            if(jobs.getPendingJob(id)==null) {
                val builder=JobInfo.Builder(id,component)
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                    .setBackoffCriteria(30000,JobInfo.BACKOFF_POLICY_EXPONENTIAL)
                if(workflowResult) builder.setOverrideDeadline(5000) else builder.setMinimumLatency(1000)
                check(jobs.schedule(builder.build())==JobScheduler.RESULT_SUCCESS)
            }
        }.onFailure { prefs(c).edit().putString("delivery","Lokale Planung fehlgeschlagen; App erneut öffnen").commit() }
    }
    // Background thread only. No redirects or user supplied URLs; local opt-out never waits for network.
    fun deliver(c:Context, report:String):Boolean {
        if(!enabled(c))return false
        val p=prefs(c)
        if(!p.getBoolean("paired",false) && System.currentTimeMillis()-p.getLong("pairingAt",0)>10*60*1000) {
            disable(c);return false
        }
        val session=p.getString("secret",null) ?: return false
        var connection:HttpsURLConnection?=null
        return try {
            val sent=synchronized(lock) {
                if(!enabled(c) || p.getString("secret",null)!=session)return false
                val value=JSONObject(report)
                val probe=value.optJSONObject("pinProbe")
                val confirmed=p.getBoolean(PIN_INTERRUPTION_CAPABILITY,false)
                val prepared=DiagnosticCapabilityPolicy.prepare(
                    probe?.let { item -> item.keys().asSequence().associateWith { item.get(it) } }, confirmed)
                prepared.fields?.let { value.put("pinProbe",JSONObject(it)) }
                // Consume before network I/O. Offline/old-server failures keep
                // the local reason and outbox; the next existing retry is legacy.
                if(confirmed) check(p.edit().putBoolean(PIN_INTERRUPTION_CAPABILITY,
                    prepared.confirmedForNextAttempt).commit())
                value
            }
            val conn=URL(BASE+"/api/android-diagnostics/report").openConnection() as HttpsURLConnection;connection=conn
            conn.instanceFollowRedirects=false;conn.connectTimeout=8000;conn.readTimeout=8000
            conn.requestMethod="POST";conn.doOutput=true
            conn.setRequestProperty("Authorization","Bearer "+token(c));conn.setRequestProperty("Content-Type","application/json")
            val bytes=sent.toString().toByteArray(Charsets.UTF_8);check(bytes.size<=4096);conn.setFixedLengthStreamingMode(bytes.size)
            if(!enabled(c) || p.getString("secret",null)!=session)return false
            conn.outputStream.use { it.write(bytes) }
            val response=conn.responseCode
            if(!enabled(c) || p.getString("secret",null)!=session)return false
            if(response==401) {
                if(p.getBoolean("paired",false)) { disable(c);return false }
                p.edit().putString("delivery","Freigabe im Browser fehlt noch").commit();return false
            }
            if(response!=200) {
                p.edit().putString("delivery","Nicht bestätigt; nächster Versuch automatisch").commit()
                return response>=500 || response==429
            }
            val body=conn.inputStream.use { stream ->
                val out=java.io.ByteArrayOutputStream();val buffer=ByteArray(1024)
                while(true) { val n=stream.read(buffer);if(n<0)break;check(out.size()+n<=8192);out.write(buffer,0,n) }
                out.toByteArray()
            }
            val answer=JSONObject(String(body,Charsets.UTF_8))
            check(answer.opt("ok")==true && answer.opt("saved")==true && answer.opt("reportId")==sent.getString("reportId"))
            synchronized(lock) {
                val samePairing=enabled(c) && p.getString("secret",null)==session
                if(!samePairing)return false
                val currentId=runCatching { JSONObject(p.getString("outbox",null) ?: "{}").getString("reportId") }.getOrNull()
                val confirmed=DiagnosticCapabilityPolicy.afterAcknowledgement(
                    p.getBoolean(PIN_INTERRUPTION_CAPABILITY,false),samePairing,
                    sent.getString("reportId"),currentId,answer.opt("reportId"),
                    answer.opt("ok"),answer.opt("saved"),
                    answer.optJSONObject("diagnosticCapabilities")?.opt(DiagnosticCapabilityPolicy.INTERRUPTION_REASON))
                val edit=p.edit().putBoolean("paired",true).putString("delivery","Verbunden · Status bei Bob gespeichert")
                    .putString("lastAck",Instant.now().toString()).putString("lastAckId",sent.getString("reportId"))
                    .putBoolean(PIN_INTERRUPTION_CAPABILITY,confirmed)
                OwnerProductEvidence.acknowledge(samePairing,sent.getString("reportId"),currentId,
                    answer.opt("reportId"),answer.opt("ok"),answer.opt("saved"),
                    answer.opt(OwnerProductEvidence.ACK_KEY),evidenceClock(c))?.let { evidence ->
                    edit.putString(OWNER_PRODUCT_EVIDENCE,OwnerProductEvidence.store(evidence))
                }
                val previousCloudflare=ownerCloudflareConfig(c)
                OwnerCloudflareConfig.acknowledge(samePairing,sent.getString("reportId"),currentId,
                    answer.opt("reportId"),answer.opt("ok"),answer.opt("saved"),
                    answer.opt(OwnerCloudflareConfig.ACK_KEY),evidenceClock(c),previousCloudflare)?.let { config ->
                    edit.putString(OWNER_CLOUDFLARE_CONFIG,OwnerCloudflareConfig.store(config))
                }
                sent.optJSONObject("workflow")?.takeIf { it.optString("state")!="STARTED" }?.let { event ->
                    val at=event.optString("at")
                    if(at.isNotBlank() && (p.getString("lastAckWorkflowAt",null)?.let { previous ->
                        runCatching { !Instant.parse(at).isBefore(Instant.parse(previous)) }.getOrDefault(false)
                    } ?: true)) edit.putString("lastAckWorkflowAt",at)
                }
                if(p.getString("outbox",null)==report)edit.remove("outbox")
                edit.commit()
            }
            false
        } catch(_:Exception) {
            if(!enabled(c) || p.getString("secret",null)!=session)return false
            p.edit().putString("delivery","Verbindung nicht bestätigt; nächster Versuch automatisch").commit();true
        } finally { connection?.disconnect() }
    }
}
