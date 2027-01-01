package ch.bob.degirocompanion

import android.content.Context
import android.app.KeyguardManager
import android.os.PowerManager
import android.os.Handler
import android.os.Looper
import android.util.AtomicFile
import org.json.JSONObject
import java.io.File
import java.time.Instant
import java.util.concurrent.Executors

/** Durable image outbox. Retrying transport never authorizes a phone action. */
internal object MorningListDelivery {
    // Revision 12 captures missing edge rows after ten visible ISIN labels.
    // An older outbox must not prevent an explicit start from using that capture policy.
    private const val CAPTURE_REVISION = 12
    private val handler=Handler(Looper.getMainLooper())
    private val network=Executors.newSingleThreadExecutor()
    private val archiveExecutor=Executors.newSingleThreadExecutor { work ->
        Thread(work,"Bob-List-Compaction").apply { priority=Thread.MIN_PRIORITY }
    }
    private val archiveBusy=java.util.concurrent.atomic.AtomicBoolean(false)
    private val archiveAbort=java.util.concurrent.atomic.AtomicBoolean(false)
    @Volatile private var nextArchiveAttempt=0L
    private var generation=0
    private var screenLease:PowerManager.WakeLock?=null
    var waiting=false
        private set(value) {
            field=value
            if(!value) {
                screenLease?.let { if(it.isHeld) it.release() }
                screenLease=null
            }
        }
    @Suppress("DEPRECATION")
    private fun keepScreenWhileWaiting(c:Context) {
        val power=c.getSystemService(Context.POWER_SERVICE) as PowerManager
        val keyguard=c.getSystemService(Context.KEYGUARD_SERVICE) as KeyguardManager
        val duration=ListWaitScreenPolicy.duration(PhoneRemote.active(),power.isInteractive,keyguard.isKeyguardLocked)
        if(duration==0L)return
        // No wake-up/unlock flags. Separate from the cancelled capture request;
        // every completed/cancelled wait releases this lease via waiting=false.
        runCatching {
            power.newWakeLock(PowerManager.SCREEN_DIM_WAKE_LOCK,"Bob:ListReceipt").also {
                screenLease=it;it.setReferenceCounted(false);it.acquire(duration)
            }
        }.onFailure {
            screenLease?.let { if(it.isHeld) it.release() };screenLease=null
            ProductReadDiagnostics.record(ProductReadDiagnostics.Outcome.SCREEN_HOLD_FAILED)
        }
    }
    /** Anonymized server recognition counts: never an accepted product list. */
    internal fun rejectedListHint(receipt:JSONObject?):String {
        val counts=receipt?.optJSONObject("verificationCounts") ?: return ""
        if(counts.optInt("version",-1)!=1 || counts.optInt("expectedRows",-1)!=10) return ""
        val recognized=counts.optInt("uniqueRows",-1)
        val images=counts.optInt("imagesTotal",-1)
        if(recognized !in 0..10 || images !in 1..4) return ""
        val conflict=counts.optInt("conflictingRows",0)>0
        return " · Diagnose: $recognized von 10 Produktzeilen vorläufig erkannt" +
            (if(conflict) ", widersprüchliche Zeilen vorhanden" else "") +
            ". Keine Produktfreigabe."
    }
    var onConfirmed:((List<SelectiveDetailPlan.Entry>,String)->Unit)?=null
    /** Local-only, owner-started diagnostic reads when exactly 9 of 10
     * complete original Gold list rows fail server validation. NEVER a list
     * confirmation, server detail plan, or trading permission. */
    var onProvisionalResearch:((List<String>)->Unit)?=null
    /** Same user-opened session only. Original rejected images are archived
     * by resume() before the fresh capture; no silent new session is started. */
    var onFreshCaptureRequired:(()->Unit)?=null
    private fun file(c:Context)=AtomicFile(File(c.filesDir,"morning-list-pending.json"))
    /**
     * Gold screenshots are encoded only into filesDir, never shared Gallery
     * storage. Keep a no-media marker as a defensive extra measure.
     * A server receipt does not prove independent recovery of the original.
     */
    private fun keepEvidencePrivate(c:Context) {
        runCatching { File(c.filesDir,".nomedia").createNewFile() }
    }
    private fun reviewReceivedHistory(c:Context) {
        runCatching {
            val review=MorningListArchiveCompactor.review(c.filesDir,System.currentTimeMillis())
            prefs(c).edit().putInt("archiveReviewCount",review.externalReview)
                .putInt("archiveCompactedCount",review.compacted)
                .putInt("archiveCompactEligible",review.eligible)
                .putInt("archiveLegacyUnknown",review.legacyUnknown)
                .putLong("archiveGzipBytes",review.gzipBytes).apply()
        }
    }

    /** Only local, lossless compaction. No remote access or permanent archive deletion. */
    fun requestLocalCompaction(c:Context) {
        if(waiting || PhoneRemote.active() || MorningReadRun.running || GoldSearchRun.running || PinReadinessProbe.running) {
            archiveAbort.set(true)
            return
        }
        val now=android.os.SystemClock.elapsedRealtime()
        if(now<nextArchiveAttempt || !archiveBusy.compareAndSet(false,true)) return
        archiveAbort.set(false)
        nextArchiveAttempt=now+30_000L
        val context=c.applicationContext
        archiveExecutor.execute {
            var saved=0L
            try {
                val deadline=android.os.SystemClock.elapsedRealtime()+12_000L
                saved=MorningListArchiveCompactor.compact(context.filesDir,System.currentTimeMillis(),12) {
                    archiveAbort.get() || android.os.SystemClock.elapsedRealtime()>=deadline
                }
                if(saved>0) {
                    val p=prefs(context)
                    p.edit().putLong("archiveLastLocalSavings",saved).apply()
                }
            } catch (_:Exception) {
                // An uncertain result never authorizes removal of an original.
            } finally {
                reviewReceivedHistory(context)
                nextArchiveAttempt=android.os.SystemClock.elapsedRealtime()+(if(saved>0) 30_000L else 300_000L)
                archiveBusy.set(false)
            }
        }
    }
    private fun archivePending(c:Context,body:JSONObject,batch:String,prefix:String) {
        require(batch.matches(Regex("[a-f0-9]{32}")))
        val safePrefix=MorningListArchiveRetention.prefix(prefix,body.optBoolean("serverReceived",false))
        val outbox=file(c)
        outbox.openRead().use { } // Recover an interrupted AtomicFile write first.
        val target=File(c.filesDir,"morning-list-"+safePrefix+"-"+batch+".json")
        // Preserve a previous version even if another payload reuses the batch.
        MorningListArchiveRetention.archiveOriginal(outbox.baseFile,target)
        cancel()
        reviewReceivedHistory(c)
    }
    private fun finishArchive(c:Context,body:JSONObject,batch:String,prefix:String):Boolean {
        return runCatching { archivePending(c,body,batch,prefix) }.isSuccess.also { saved ->
            if(!saved) {
                waiting=false
                status(c,"Originalbilder konnten nicht privat archiviert werden. Aufnahme bleibt zur Wiederholung gespeichert.")
                PhoneRemote.stop(c,"STORAGE_ERROR")
            }
        }
    }
    private fun prefs(c:Context)=c.getSharedPreferences("morning_list_delivery",Context.MODE_PRIVATE)
    fun status(c:Context):String {
        val values=prefs(c)
        val count=values.getInt("archiveReviewCount",0)
        val delivery=values.getString("status","").orEmpty()
        val compacted=values.getInt("archiveCompactedCount",0)
        val eligible=values.getInt("archiveCompactEligible",0)
        val saved=values.getLong("archiveLastLocalSavings",0L)
        val legacy=values.getInt("archiveLegacyUnknown",0)
        val parts=mutableListOf(delivery)
        if(compacted>0) parts.add("$compacted kompakte lokale Archive (${values.getLong("archiveGzipBytes",0L)/1024} KiB; Originalinhalt erhalten).")
        if(eligible>0) parts.add("$eligible ältere unkomprimierte Kopien warten auf lokale Prüfung.")
        if(saved>0) parts.add("Letzter lokaler Speichergewinn: ${saved/1024} KiB.")
        if(count>0) parts.add("$count bestätigte ältere Archive warten auf einen unabhängigen externen Wiederherstellungsnachweis.")
        if(legacy>0) parts.add("$legacy frühere Archive bleiben lokal geschützt, bis ihre ursprüngliche Listenbestätigung eindeutig geprüft ist.")
        return parts.filter { it.isNotBlank() }.joinToString(" · ")
    }
    private fun status(c:Context,text:String) { prefs(c).edit().putString("status",text).apply() }
    fun cancel() { generation++;waiting=false }
    fun save(c:Context,body:JSONObject) {
        archiveAbort.set(true)
        keepEvidencePrivate(c)
        val f=file(c);val stream=f.startWrite()
        try { stream.write(JSONObject(body.toString()).put("localRecognitionRevision",CAPTURE_REVISION).toString().toByteArray(Charsets.UTF_8));f.finishWrite(stream) }
        catch(e:Exception) { f.failWrite(stream);throw e }
    }
    // Consume the same single late-receipt slot as resume(), without opening a broker session.
    fun reviewOnly(c:Context):Boolean {
        if(waiting || PhoneRemote.active() || MorningReadRun.running || GoldSearchRun.running ||
            !PhoneDiagnostics.paired(c) || !ProductDetailDelivery.cleanupIdle()) return false
        val body=runCatching { JSONObject(String(file(c).readFully(),Charsets.UTF_8)) }.getOrNull() ?: return false
        val captured=runCatching { Instant.parse(body.getJSONArray("images")
            .getJSONObject(0).getString("at")).toEpochMilli() }.getOrNull() ?: return false
        if(body.optInt("localRecognitionRevision")<CAPTURE_REVISION ||
            !body.optString("batchId").matches(Regex("[a-f0-9]{32}")) ||
            !MorningListResumePolicy.mayReconcile(System.currentTimeMillis()-captured,
                body.opt("serverReceived")==true,body.opt("verificationFailed")==true,
                body.has("lateReceiptChecked"))) return false
        body.put("lateReceiptChecked",true)
        start(c.applicationContext,body,receiptOnly=true,resumeSavedCapture=true,reviewOnly=true)
        return true
    }
    fun resume(c:Context):Boolean {
        val body=runCatching { JSONObject(String(file(c).readFully(),Charsets.UTF_8)) }.getOrNull() ?: return false
        val images=body.optJSONArray("images") ?: return false
        if(body.optInt("localRecognitionRevision")<CAPTURE_REVISION) {
            // Only reached on a new user-started run. Keep the exact legacy
            // capture locally; do not let old recognition output monopolize
            // an updated reader's explicit fresh start.
            val batch=body.optString("batchId")
            if(!batch.matches(Regex("[a-f0-9]{32}"))) return false
            if(!finishArchive(c,body,batch,"legacy")) return true
            status(c,"Frühere Aufnahme gesichert; aktualisierte lokale Erkennung startet neu.")
            return false
        }
        val age=runCatching { System.currentTimeMillis()-Instant.parse(images.getJSONObject(0).getString("at")).toEpochMilli() }.getOrDefault(Long.MAX_VALUE)
        val mode=MorningListResumePolicy.mode(age,body.optInt("resumeCount"),
            body.optBoolean("verificationFailed",false),
            body.optBoolean("receiptUnconfirmed",false))
        if (mode == MorningListResumePolicy.Mode.NEW_LIST &&
            MorningListResumePolicy.mayReconcile(age,body.opt("serverReceived")==true,
                body.opt("verificationFailed")==true,body.has("lateReceiptChecked")) &&
            body.optString("batchId").matches(Regex("[a-f0-9]{32}")) &&
            PhoneRemote.active() && PhoneDiagnostics.paired(c)) {
            // Persist the single-use guard before asynchronous work. No image
            // upload, polling loop, broker navigation or old detail promotion.
            body.put("lateReceiptChecked",true)
            start(c,body,receiptOnly=true,resumeSavedCapture=true)
            return true
        }
        if(mode==MorningListResumePolicy.Mode.NEW_LIST) {
            val batch=body.optString("batchId")
            if(!batch.matches(Regex("[a-f0-9]{32}"))) return false
            // Preserve each original separately; a later failed run must not
            // overwrite a previous capture. Delete only after atomic archival.
            if(!finishArchive(c,body,batch,"previous")) return true
            status(c,"Frühere Aufnahme gesichert; neuer Listenlauf startet.")
            return false
        }
        // A new explicit, unlocked start is mandatory. Prior session IDs
        // never authorize a phone action or quote read.
        val resumes=body.optInt("resumeCount")+1
        body.put("sessionId",PhoneRemote.sessionId()).put("resumeCount",resumes)
        start(c,body,receiptOnly=mode==MorningListResumePolicy.Mode.CHECK_RECEIPT_ONLY,
            resumeSavedCapture=true)
        return true
    }
    fun start(c:Context,body:JSONObject,receiptOnly:Boolean=false,
              resumeSavedCapture:Boolean=false,reviewOnly:Boolean=false) {
        require(!reviewOnly || (receiptOnly && resumeSavedCapture && body.opt("lateReceiptChecked")==true))
        save(c,body);cancel();waiting=true
        if(!reviewOnly) keepScreenWhileWaiting(c)
        val id=++generation;val session=PhoneRemote.sessionId();val batch=body.getString("batchId")
        status(c,if(receiptOnly) "Gespeicherte Goldliste · nur Serverbestätigung prüfen."
            else "Listenbilder gespeichert · Übertragung und Serverprüfung laufen.")
        val late = receiptOnly && resumeSavedCapture && body.opt("lateReceiptChecked")==true
        val owner = if(late) PhoneDiagnostics.reserveDetailSession(c) else null
        fun poll(attempt:Int,uploaded:Boolean) {
            if(id!=generation)return
            network.execute {
                val result=runCatching {
                    if(!uploaded) { check(PhoneRemote.active() && PhoneRemote.sessionId()==session);PhoneDiagnostics.uploadList(c,JSONObject(body.toString()).apply {
                        remove("resumeCount");remove("localRecognitionRevision");remove("verificationFailed")
                        remove("receiptUnconfirmed");remove("serverReceived")
                        // Captured candidate identity hints stay on this
                        // handset, never enter the authenticated 10-row API.
                        remove("localCandidates")
                    }) }
                    if(late) {
                        check(owner!=null && (if(reviewOnly) !PhoneRemote.active() else PhoneRemote.active() && PhoneRemote.sessionId()==session))
                        PhoneDiagnostics.listStatus(c,JSONObject().put("batchId",batch),owner)
                    } else PhoneDiagnostics.listStatus(c,JSONObject().put("batchId",batch))
                }
                handler.post {
                    if(id!=generation)return@post
                    val refused=result.exceptionOrNull() as? PhoneDiagnostics.ListUploadRejected
                    if(refused!=null) {
                        // A terminal 400 is NOT a network timeout; endlessly
                        // re-uploading the same four images cannot fix it.
                        // Preserve the untouched atomic on-device originals
                        // for the next explicitly owner-started retry.
                        waiting=false
                        status(c,"Goldliste vom Server abgelehnt ("+refused.reasonCode+
                            "). Alle Originalbilder bleiben gespeichert; keine " +
                            "Produktfreigabe. Neuer Start kann sie erneut prüfen.")
                        PhoneDiagnostics.queue(c)
                        PhoneRemote.stop(c,"LIST_UPLOAD_FAILED")
                        return@post
                    }
                    val response=result.getOrNull();val receipt=response?.optJSONObject("import")
                    if(late) {
                        waiting=false
                        if(if(reviewOnly) PhoneRemote.active() || MorningReadRun.running || GoldSearchRun.running
                            else !PhoneRemote.active() || PhoneRemote.sessionId()!=session) return@post
                        val matches = MorningListResumePolicy.confirmed(batch,response?.optString("batchId"),
                            receipt?.optString("batchId"),response?.opt("ok")==true,
                            receipt?.optString("stage"),receipt?.opt("count"))
                        val captured=runCatching { Instant.parse(body.getJSONArray("images")
                            .getJSONObject(0).getString("at")).toEpochMilli() }.getOrNull()
                        if(!matches || owner==null || captured==null ||
                            (System.currentTimeMillis()-captured) !in 0L..86400000L ||
                            !PhoneDiagnostics.detailSessionCurrent(c,owner)) {
                            status(c,"Keine passende nachträgliche Listenbestätigung. Original bleibt erhalten. Nächster Start liest neu ein.")
                            if(!reviewOnly) PhoneRemote.stop(c,"LIST_UPLOAD_FAILED")
                            return@post
                        }
                        val ids=response?.optJSONArray("detailIsins")
                        val plan=ids?.let { list -> SelectiveDetailPlan.parse(response?.optJSONArray("detailPlan"),
                            (0 until list.length()).map { list.optString(it) }) }
                        // A newer capture must never be moved by an older callback.
                        if(!runCatching { JSONObject(String(file(c).readFully(),Charsets.UTF_8))
                            .toString()==body.toString() }.getOrDefault(false)) {
                            status(c,"Aufnahme verändert. Prüfung abgebrochen.")
                            return@post
                        }
                        if(!finishArchive(c,body,batch,"confirmed")) return@post
                        ProductRereadMarks.rememberPlan(c,batch,body,plan)
                        val matched=MorningReadRun.matchesPreview(c,captured,body)
                        status(c,"Frühere Goldliste mit 10 Produkten nachträglich bestätigt. "+
                            (if(matched) "Lokale Recherche zugeordnet. " else "Lokale Recherche bleibt getrennt. ")+
                            "Kein Detailnachweis. Keine Löschung. Für neue Kurse erneut starten.")
                        val fresh=onFreshCaptureRequired
                        if(fresh!=null && MorningListResumePolicy.needsTodayCapture(captured,System.currentTimeMillis(),
                                reviewOnly,!reviewOnly && PhoneRemote.active() && PhoneRemote.sessionId()==session)) {
                            status(c,"Frühere Goldliste bestätigt und gesichert. Bob liest die heutige Liste neu ein.")
                            runCatching { fresh() }.onFailure {
                                status(c,"Frühere Liste gesichert. Für die heutige Goldliste bitte Bob erneut starten.")
                                PhoneRemote.stop(c,"LIST_UPLOAD_FAILED")
                            }
                            return@post
                        }
                        if(!reviewOnly) PhoneRemote.stop(c,"COMPLETE")
                        return@post
                    }
                    if(response?.optString("batchId")==batch && receipt?.optString("stage")=="synced" && receipt.optInt("count")==10) {
                        if(!finishArchive(c,body,batch,"confirmed")) return@post
                        val ids=response.optJSONArray("detailIsins")
                        val values=if(ids==null) null else (0 until ids.length()).map { ids.optString(it) }
                        val plan=values?.let { SelectiveDetailPlan.parse(response.optJSONArray("detailPlan"),it) }
                        ProductRereadMarks.rememberPlan(c,batch,body,plan)
                        if(PhoneRemote.active() && PhoneRemote.sessionId()==session && plan!=null && plan.isNotEmpty()) {
                            status(c,"✅ Goldliste: 10 Produkte bei Bob bestätigt. Zur Detailprüfung vorgesehen: " +
                                plan.size + " Produkte.")
                            runCatching {
                                // Later stream uploads may shrink the server's missing-field plan.
                                // Preserve just this authenticated starting plan, never the images.
                                MorningReadRun.rememberInitialPlan(c,batch,response)
                                onConfirmed?.invoke(plan,batch)
                            }.onFailure {
                                status(c,"✅ Liste in Bob gespeichert. Detailprüfung konnte nicht gestartet werden; vorhandene Belege bleiben erhalten.")
                                PhoneRemote.stop(c,"STORAGE_ERROR")
                            }
                        } else {
                            status(c,when {
                                plan==null -> "✅ Goldliste mit 10 Produkten bestätigt. Detailplan nicht verifizierbar; Nachlesen gestoppt."
                                plan.isEmpty() -> "✅ Goldliste mit 10 Produkten bestätigt. Keine fehlenden Felder für einen neuen Detail-Leselauf."
                                else -> "✅ Goldliste mit 10 Produkten bestätigt. Die Lesesitzung ist abgelaufen; Detailprüfung nicht gestartet."
                            })
                            PhoneRemote.stop(c,"COMPLETE")
                        }
                    } else if(response?.optString("batchId")==batch &&
                        MorningListResumePolicy.terminalVerificationFailed(
                            receipt?.optString("stage"),receipt?.optString("error"),
                            receipt?.optBoolean("enhancedVerification",false)==true, receipt?.optString("reason"))) {
                        // The server has definitively
                        // rejected this list. Re-polling it is not a new read.
                        // Archive this rejected batch before requesting any
                        // new screenshot; never relabel its old data as current.
                        val archivedReady=runCatching {
                            save(c,JSONObject(body.toString())
                                .put("verificationFailed",true)
                                .put("serverReceived",true))
                        }.isSuccess
                        waiting=false
                        // Never accept this incomplete batch as a valid list.
                        // A separate, *local-only* read may still inspect the
                        // exact product ISINs observed on this phone. Broker
                        // searches, ranking and purchase eligibility remain
                        // independently gated throughout the whole flow.
                        val raw=body.optJSONArray("localCandidates")
                        val local=if(raw==null) emptyList() else
                            (0 until raw.length()).map { raw.optString(it) }
                        val counts=receipt?.optJSONObject("verificationCounts")
                        val provisional=if(counts==null || resumeSavedCapture) null else
                            ProvisionalIsinReadPolicy.candidates(
                                local,
                                serverBatchMatches=response?.optString("batchId")==batch,
                                stage=receipt?.optString("stage").orEmpty(),
                                error=receipt?.optString("error").orEmpty(),
                                enhanced=receipt?.optBoolean("enhancedVerification",false)==true,
                                recognized=counts.optInt("uniqueRows",-1),
                                expected=counts.optInt("expectedRows",-1),
                                images=counts.optInt("imagesTotal",-1),
                                conflicts=counts.optInt("conflictingRows",-1),
                                phoneRecapture=receipt?.optString("reason")=="PHONE_LIST_RECAPTURE_REQUIRED" &&
                                    counts.optString("reason")=="incomplete")
                        if(archivedReady && provisional!=null && PhoneRemote.active() &&
                            PhoneRemote.sessionId()==session && onProvisionalResearch!=null) {
                            status(c,"Goldliste nicht vollständig bestätigt" +
                                rejectedListHint(receipt) +
                                " Nur lokal erfasste ISINs werden für eine " +
                                "getrennte, nicht handelsfähige Recherche gelesen.")
                            runCatching { onProvisionalResearch?.invoke(provisional) }.onFailure {
                                status(c,"Lokale ISIN-Recherche konnte die sichere Suchansicht " +
                                    "nicht bestätigen. Originalbilder bleiben lokal gespeichert.")
                                PhoneRemote.stop(c,"LOCAL_RESEARCH_START_BLOCKED")
                            }
                        } else if(archivedReady && PhoneRemote.active() &&
                            (resumeSavedCapture || receipt?.optString("reason")!="PHONE_LIST_RECAPTURE_REQUIRED") &&
                            PhoneRemote.sessionId()==session && onFreshCaptureRequired!=null) {
                            status(c,"Gespeicherte Liste endgültig abgelehnt" +
                                rejectedListHint(receipt) +
                                " Bob startet einen frischen Gold-Einleselauf in derselben bestätigten Sitzung.")
                            runCatching { onFreshCaptureRequired?.invoke() }.onFailure {
                                status(c,"Frischer Gold-Lesestart fehlgeschlagen. Alte Belege bleiben gespeichert.")
                                PhoneRemote.stop(c,"LIST_UPLOAD_FAILED")
                            }
                        } else {
                            status(c,"Gespeicherte Liste nicht bestätigt" +
                                rejectedListHint(receipt) +
                                " Ein neuer Gold-Lesestart ist erforderlich; alte Bilder bleiben erhalten.")
                            PhoneRemote.stop(c,"LIST_UPLOAD_FAILED")
                        }
                    } else if(MorningListResumePolicy.receiptUnavailableForFreshCapture(
                            attempt,receiptOnly,response?.optString("batchId")==batch,
                            receipt?.optString("stage"))) {
                        // A saved batch may have no usable authenticated status
                        // after an offline session or an unknown server receipt.
                        // Three bounded read-only probes are sufficient: do NOT
                        // keep the owner waiting through 100 probes for an old
                        // batch. Never pretend the previous nine rows were ten.
                        val archivedReady=runCatching {
                            save(c,JSONObject(body.toString()).put("receiptUnconfirmed",true))
                        }.isSuccess
                        waiting=false
                        if(archivedReady && PhoneRemote.active() &&
                            PhoneRemote.sessionId()==session &&
                            onFreshCaptureRequired!=null) {
                            status(c,"Alte Goldlisten-Quittung nicht abrufbar. " +
                                "Originalbilder gesichert; frische Goldliste in derselben " +
                                "entsperrten DEGIRO-Sitzung wird gestartet.")
                            runCatching { onFreshCaptureRequired?.invoke() }.onFailure {
                                status(c,"Alte Belege gesichert. Frischer Lesestart " +
                                    "nur nach erneuter DEGIRO-Freigabe möglich.")
                                PhoneRemote.stop(c,"LIST_UPLOAD_FAILED")
                            }
                        } else {
                            status(c,"Alte Quittung nicht erreichbar · Originalbilder " +
                                "gesichert. Bob starten kann einen neuen Listenlauf auslösen.")
                            PhoneRemote.stop(c,"LIST_UPLOAD_FAILED")
                        }
                    } else if(MorningListFallbackPolicy.memoryDeferred(
                            receipt?.optString("stage"),receipt?.optString("error")) &&
                        response?.optString("batchId")==batch &&
                        (attempt>=6 || resumeSavedCapture) &&
                        PhoneRemote.active() && PhoneRemote.sessionId()==session) {
                        val earlier=response?.optString("existingListBatchId").orEmpty()
                        val ids=response?.optJSONArray("existingDetailIsins")
                        val values=if(ids==null) null else (0 until ids.length()).map { ids.optString(it) }
                        val plan=values?.let { SelectiveDetailPlan.parse(response?.optJSONArray("existingDetailPlan"),it) }
                        val verifiedEarlier=MorningListFallbackPolicy.allowed(18,batch,earlier,plan)
                        val raw=body.optJSONArray("localCandidates")
                        val observed=if(raw==null) emptyList() else
                            (0 until raw.length()).map { raw.optString(it) }
                        val local=if(MorningListFallbackPolicy.localResearchReady(
                                attempt,receipt?.optString("stage"),receipt?.optString("error"),
                                hasVerifiedEarlier=verifiedEarlier)) {
                            ProvisionalIsinReadPolicy.memoryCandidates(
                                observed,batch,response?.optString("batchId").orEmpty(),
                                receipt?.optString("stage").orEmpty(),
                                receipt?.optString("error").orEmpty(),
                                body.optJSONArray("images")?.length() ?: 0,
                                resumedSavedCapture=resumeSavedCapture)
                        } else null
                        if(MorningListFallbackPolicy.allowed(attempt,batch,earlier,plan,
                                resumedSavedCapture=resumeSavedCapture)) {
                            // The currently captured images remain durable and
                            // unconfirmed. ONLY the previous verified daily
                            // list supplies the ISINs, attached to its real
                            // batch identifier and original evidence time.
                            waiting=false
                            status(c,"⚠️ Neue Goldliste wegen Serverspeicher nicht bestätigt. Bob liest fehlende Felder aus der bereits bestätigten heutigen Zehnerliste nach; neue Bilder bleiben gespeichert.")
                            runCatching { onConfirmed?.invoke(plan!!,earlier) }.onFailure {
                                status(c,"Bestätigte Tagesliste erhalten; Detailprüfung konnte nicht gestartet werden.")
                                PhoneRemote.stop(c,"STORAGE_ERROR")
                            }
                        } else if(local!=null && onProvisionalResearch!=null) {
                            // Server MemoryError is NOT list validation. Keep
                            // the original batch in the durable quarantine,
                            // then use only the SAME owner-started unlocked
                            // session and on-device observed identities for
                            // read-only ISIN research. Never update ranking.
                            val archivedReady=runCatching {
                                save(c,JSONObject(body.toString()).put("verificationFailed",true))
                            }.isSuccess
                            waiting=false
                            if(!archivedReady) {
                                status(c,"Originalbilder konnten nicht sicher gespeichert werden. Keine lokale ISIN-Recherche.")
                                PhoneRemote.stop(c,"STORAGE_ERROR")
                            } else {
                                status(c,"Goldliste wegen Serverspeicher nicht bestätigt. Bob prüft lokal beobachtete Nicht-Faktor-ISINs ausschließlich lesend; keine Handels- oder Rankingfreigabe.")
                                runCatching { onProvisionalResearch?.invoke(local) }.onFailure {
                                    status(c,"Lokale ISIN-Recherche konnte die sichere Suchansicht nicht bestätigen. Originalbilder bleiben gespeichert.")
                                    PhoneRemote.stop(c,"LOCAL_RESEARCH_START_BLOCKED")
                                }
                            }
                        } else {
                            if(MorningListFallbackPolicy.pollingFinished(attempt,
                                    receipt?.optString("stage"),receipt?.optString("reason"))) {
                                waiting=false
                                status(c,"Bilder gespeichert · Speicherwartezeit beendet. Neue Liste nicht bestätigt; kein passender Tageslisten-Ausweichweg verfügbar.")
                                PhoneRemote.stop(c,"LIST_UPLOAD_FAILED")
                            } else {
                                status(c,"Texterfassung unvollständig · Bilderkennung wartet auf freien Serverspeicher.")
                                handler.postDelayed({poll(attempt+1,uploaded||response!=null)},5000)
                            }
                        }
                    } else if(response?.optString("batchId")==batch && receipt?.optString("stage")=="superseded") {
                        if(!finishArchive(c,body,batch,"superseded")) return@post
                        status(c,"Neuere Liste bereits in Bob gespeichert; alte Aufnahme bleibt historisch.")
                        PhoneRemote.stop(c,"COMPLETE")
                    } else if(MorningListFallbackPolicy.pollingFinished(attempt,
                            receipt?.optString("stage"),receipt?.optString("reason")) ||
                            !PhoneRemote.active() || PhoneRemote.sessionId()!=session) {
                        // Only after the bounded handset wait/session ends,
                        // remember the last authenticated rejection. During
                        // polling the server's enhanced retry may still succeed.
                        val rejected=response?.optString("batchId")==batch &&
                            MorningListResumePolicy.verificationFailed(
                                receipt?.optString("stage"),receipt?.optString("error"))
                        val restartReady=rejected && runCatching {
                            save(c,JSONObject(body.toString()).put("verificationFailed",true))
                        }.isSuccess
                        waiting=false;status(c,if(restartReady)
                            "Listenbilder angekommen, aber Goldliste noch nicht bestätigt" +
                                rejectedListHint(receipt) +
                                " Aufnahme bleibt gespeichert. Bob starten nimmt eine neue Liste auf."
                            else if(receipt?.optString("reason")=="OCR_MEMORY_WAIT_EXHAUSTED")
                            "Bilder gespeichert · Speicherwartezeit beendet. Neue Liste nicht bestätigt; frische lokale Erkennung erforderlich."
                            else "Aufnahme gespeichert. Serverbestätigung noch offen; Start setzt die Übertragung fort.")
                        PhoneRemote.stop(c,"LIST_UPLOAD_FAILED")
                    } else {
                        status(c,if(response==null) "Verbindung unterbrochen · gespeicherte Bilder werden erneut übertragen." else if(MorningListFallbackPolicy.memoryDeferred(
                            receipt?.optString("stage"),receipt?.optString("error"))) "Texterfassung unvollständig · Bilderkennung wartet auf freien Serverspeicher." else if(MorningListResumePolicy.verificationFailed(
                            receipt?.optString("stage"),receipt?.optString("error")))
                            "Listenprüfung fehlgeschlagen · Bob wartet auf den begrenzten erneuten Erkennungsversuch. Noch keine vollständige Goldliste bestätigt."
                            else "Liste bei Bob · Prüfung läuft; noch keine Abschlussbestätigung.")
                        handler.postDelayed({poll(attempt+1,uploaded||response!=null)},5000)
                    }
                }
            }
        }
        // A late confirmed list is checked via the authenticated receipt only:
        // no second screenshot upload, no silent old-session reuse.
        poll(0,receiptOnly)
    }
}
