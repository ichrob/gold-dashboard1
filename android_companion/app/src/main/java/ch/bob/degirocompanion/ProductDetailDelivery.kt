package ch.bob.degirocompanion

import android.content.Context
import android.os.Handler
import android.os.Looper
import org.json.JSONObject
import java.time.Instant
import java.util.concurrent.Executors

/** Transfers previously saved product observations only; never navigates DEGIRO. */
internal object ProductDetailDelivery {
    private val network=Executors.newSingleThreadExecutor()
    private val handler=Handler(Looper.getMainLooper())
    private const val MAX_PER_ATTEMPT=120
    private var busy=false

    private enum class State {
        SENDING, SAVED, NO_NEW, DEFERRED, LIMIT, BLOCKED, NOT_READY, NOT_CONFIRMED, ACK_MISMATCH
    }
    private fun pref(c:Context)=c.getSharedPreferences("detail_delivery_status",Context.MODE_PRIVATE)
    fun invalidateSummary(c:Context) {
        // Retain historical rejection guards. Report current counts on the
        // next ordinary paired snapshot without scheduling a new request.
        pref(c).edit().remove("state").remove("at").remove("deferred").remove("saved")
            .putString("status","Ältere Protokolle bereinigt. Der aktuelle Lesestand ist erhalten.").commit()
    }
    fun status(c:Context):String=pref(c).getString("status","").orEmpty()
    /** The user has already opted in to fixed, read-only device diagnostics.
     * Never include a batch ID, ISIN, quote, response body, token, or UI text. */
    fun diagnostic(c:Context):JSONObject? {
        val p=pref(c)
        val state=p.getString("state",null) ?: return null
        if(State.values().none { it.name==state }) return null
        val at=p.getString("at",null) ?: return null
        val age=runCatching { System.currentTimeMillis()-Instant.parse(at).toEpochMilli() }
            .getOrDefault(Long.MAX_VALUE)
        if(age !in 0..86400000) return null
        return JSONObject().put("state",state).put("saved",p.getInt("saved",0))
            .put("deferred",p.getInt("deferred",0)).put("at",at)
    }
    private fun record(c:Context, message:String, state:State, saved:Int=0, deferred:Int=0) {
        val p=pref(c);val previous=p.getString("state",null)
        val at=Instant.now().toString()
        // Do not turn raw app screens or HTTP error responses into telemetry.
        check(p.edit().putString("status",message).putString("state",state.name)
            .putInt("saved",saved.coerceIn(0,120))
            .putInt("deferred",deferred.coerceIn(0,120))
            .putString("at",at).commit())
        // One status at start and one at completion, not per archived batch.
        if(state!=State.SENDING || previous!=State.SENDING.name) PhoneDiagnostics.queue(c)
    }

    private enum class Outcome { SAVED, UNAVAILABLE, NOT_READY, NOT_CONFIRMED, HTTP_400 }
    private data class Progress(var saved:Int=0, var deferred:Int=0, var localResearch:Int=0,
                                var rejected:Int=0, var invalid:Int=0, val automatic:Boolean=false,
                                val session:PhoneDiagnostics.DetailSession)

    /** Real callback commit paths, kept separate from HTTP for deterministic local tests.
     * Main-thread serialization also excludes an interleaved reader mutation during the commit. */
    internal fun commitOriginalReceipt(c:Context,session:PhoneDiagnostics.DetailSession,
                                       original:Pair<String,String>,response:JSONObject,syncedBatch:String?=null,planProof:String?=null):Boolean {
        if(Looper.myLooper()!=Looper.getMainLooper())return false
        val run=runCatching { JSONObject(original.second) }.getOrNull() ?: return false
        val batch=run.opt("batchId") as? String ?: return false
        val revision=run.opt("revision") as? Int ?: return false
        if(!DetailUploadReceiptPolicy.confirms(response,batch,revision))return false
        return PhoneDiagnostics.commitDetailReceipt(c,session) {
            MorningReadRun.acknowledgeOriginal(c,original.first,original.second,syncedBatch,planProof)
        }
    }
    internal fun commitStreamReceipt(c:Context,session:PhoneDiagnostics.DetailSession,
                                     snapshot:MorningReadRun.StreamSnapshot,response:JSONObject):Boolean {
        if(Looper.myLooper()!=Looper.getMainLooper())return false
        val run=runCatching { JSONObject(snapshot.raw) }.getOrNull() ?: return false
        val batch=run.opt("batchId") as? String ?: return false
        val revision=run.opt("revision") as? Int ?: return false
        if(!DetailUploadReceiptPolicy.confirms(response,batch,revision))return false
        return PhoneDiagnostics.commitDetailReceipt(c,session) {
            if(!MorningReadRun.streamSnapshotCurrent(c,snapshot))false
            else pref(c).edit().putString("streamBatch",batch).putInt("streamRevision",revision).commit()
        }
    }

    private fun appVersion(c:Context)=c.packageManager.getPackageInfo(c.packageName,0).versionCode
    private fun payloadDigest(run:JSONObject)=RunOutbox.generation(mapOf("payload" to run.toString()))
    // These releases share the same upload format. Updating the UI must
    // not make an unchanged rejected payload eligible for automatic retry.
    private fun retryVersion(saved:Int,current:Int):Int =
        if((saved in 11841..11842 && current==11843) || (saved in 11841..11848 && current>11848)) current else saved
    private fun allowedHttp400(c:Context,digest:String):Boolean {
        val p=pref(c)
        return DetailAutoRetryPolicy.allowedHttp400(p.getStringSet("http400Digests",emptySet()).orEmpty(),
            retryVersion(p.getInt("http400Version",-1),appVersion(c)),digest,appVersion(c))
    }
    private fun rememberHttp400(c:Context,digest:String) {
        val p=pref(c);val version=appVersion(c)
        val previous=if(retryVersion(p.getInt("http400Version",-1),version)==version)
            p.getStringSet("http400Digests",emptySet()).orEmpty() else emptySet()
        check(p.edit().putStringSet("http400Digests",DetailAutoRetryPolicy.rememberHttp400(previous,digest))
            .putInt("http400Version",version).commit())
    }

    /** Automatic callers must not continuously retry old batches whose
     * authenticated original receipt is unavailable. New outbox content and
     * every explicit user button press remain immediately eligible. */
    fun autoStart(c:Context, completed:(()->Unit)? = null):Boolean {
        val p=pref(c)
        val version=appVersion(c)
        val sameOutbox=retryVersion(p.getInt("lastDeferredVersion",-1),version) in setOf(11841,11842,version) &&
            p.getString("lastDeferredGeneration",null)==MorningReadRun.outboxGeneration(c)
        if(!DetailAutoRetryPolicy.allowed(p.getString("state",null),
            p.getLong("lastDeferredAtMillis",0L),sameOutbox,System.currentTimeMillis())) {
            // A JobService completion callback must always be released, even
            // when an unchanged deferred archive is deliberately throttled.
            completed?.invoke()
            return false
        }
        startInternal(c,completed,true)
        return true
    }

    fun start(c:Context, completed:(()->Unit)? = null) = startInternal(c,completed,false)

    private fun startInternal(c:Context, completed:(()->Unit)?, automatic:Boolean) {
        if(busy) { completed?.invoke();return }
        val session=PhoneDiagnostics.reserveDetailSession(c)
        if(MorningReadRun.running || !PhoneDiagnostics.paired(c) || session==null) {
            record(c,"Detailübertragung nicht gestartet: Leselauf läuft oder Diagnosefreigabe fehlt. Alle lokalen Berichte bleiben erhalten.",State.BLOCKED)
            completed?.invoke();return
        }
        busy=true
        next(c.applicationContext,mutableSetOf(),Progress(automatic=automatic,session=session),completed)
    }

    private var streaming=false
    private var streamAgain=false
    fun cleanupIdle() = !busy && !streaming
    /** Immutable per-product snapshots; never acknowledge/delete an active run. */
    fun streamCurrent(c:Context) {
        if(!MorningReadRun.running || !PhoneDiagnostics.paired(c)) return
        if(streaming) { streamAgain=true;return }
        val session=PhoneDiagnostics.reserveDetailSession(c) ?: return
        val snapshot=MorningReadRun.streamSnapshot(c) ?: return
        val run=runCatching { JSONObject(snapshot.raw) }.getOrNull() ?: return
        val batch=run.optString("listBatchId")
        if(!batch.matches(Regex("[a-f0-9]{32}")) || run.optJSONArray("results")?.length()==0) return
        val digest=payloadDigest(run)
        if(!DetailRunPreflight.accepts(run) || !allowedHttp400(c,digest)) return
        streaming=true;streamAgain=false
        val app=c.applicationContext
        network.execute {
            var rejected=false
            val response=runCatching {
                val status=PhoneDiagnostics.listStatus(app,JSONObject().put("batchId",batch),session)
                check(DetailBatchReceiptPolicy.decide(batch,status.optString("batchId"),
                    status.optJSONObject("import")?.optString("stage"))==DetailBatchReceiptPolicy.Decision.UPLOAD)
                PhoneDiagnostics.uploadDetails(app,JSONObject().put("batchId",batch).put("run",run),session)
            }.getOrElse { rejected=it is PhoneDiagnostics.DetailUploadRejected;null }
            handler.post {
                streaming=false
                if(rejected && PhoneDiagnostics.detailSessionCurrent(app,session)) rememberHttp400(app,digest)
                if(response!=null && commitStreamReceipt(app,session,snapshot,response)) {
                    PhoneDiagnostics.queue(app)
                }
                // Coalesce newer results; do not loop/retry a failed revision.
                val again=streamAgain;streamAgain=false
                if(again && MorningReadRun.running && PhoneDiagnostics.detailSessionCurrent(app,session)) streamCurrent(app)
            }
        }
    }

    private fun finish(c:Context,p:Progress,completed:(()->Unit)?,limited:Boolean=false) {
        busy=false
        if(p.deferred>0 || p.rejected>0) {
            val prefs=pref(c)
            check(prefs.edit().putString("lastDeferredGeneration",MorningReadRun.outboxGeneration(c))
                .putInt("lastDeferredVersion",appVersion(c))
                .putLong("lastDeferredAtMillis",System.currentTimeMillis()).commit())
        }
        val localNote=if(p.localResearch>0) " ${p.localResearch} Recherchebericht(e) aus unbestätigten Listen sind auf dem Samsung gespeichert." else ""
        val rejectionNote=if(p.rejected>0) " Zurückgehalten nach lokaler Vorprüfung: ${p.invalid}. Durch Server abgelehnt: ${p.rejected-p.invalid}. Originale bleiben erhalten." else ""
        record(c,when {
            limited -> "Übertragungsprüfung begrenzt. ${p.saved} Bericht(e) bestätigt, ${p.deferred} ältere zurückgestellt. Alle übrigen Berichte bleiben lokal gespeichert."
            p.deferred>0 -> "${p.saved} Detailbericht(e) von Bob bestätigt; ${p.deferred} ältere ohne gültigen ursprünglichen Listen-Nachweis zurückgestellt. Originale bleiben lokal gespeichert."
            p.rejected>0 -> "${p.saved} Detailbericht(e) von Bob bestätigt; abgelehnte Originale bleiben lokal."
            p.saved>0 -> "${p.saved} Detailbericht(e) von Bob bestätigt. Kein weiterer offener nachgewiesener Listenbericht."
            else -> "Keine neuen Detailberichte übertragen. Bestehende Originalbeobachtungen bleiben erhalten."
        }+localNote+rejectionNote,when {
            limited -> State.LIMIT
            p.deferred>0 || p.rejected>0 -> State.DEFERRED
            p.saved>0 -> State.SAVED
            else -> State.NO_NEW
        },p.saved,p.deferred+p.rejected)
        completed?.invoke()
    }

    private fun next(c:Context,visited:MutableSet<String>,p:Progress,completed:(()->Unit)?) {
        if(!PhoneDiagnostics.detailSessionCurrent(c,p.session) || MorningReadRun.running) {
            busy=false
            record(c,"Weitere Detailübertragung angehalten; Diagnosefreigabe oder abgeschlossener Leselauf erforderlich. Originale bleiben lokal.",State.BLOCKED,p.saved,p.deferred)
            completed?.invoke();return
        }
        if(visited.size>=MAX_PER_ATTEMPT) { finish(c,p,completed,limited=true);return }
        val entry=MorningReadRun.pendingForDelivery(c,visited) ?: run {
            finish(c,p,completed);return
        }
        visited.add(entry.first)
        val run=runCatching { JSONObject(entry.second) }.getOrNull()
        val batch=run?.optString("listBatchId").orEmpty()
        if(run?.optBoolean("researchOnly")==true && batch.isEmpty()) {
            p.localResearch++
            next(c,visited,p,completed)
            return
        }
        if(run==null || !batch.matches(Regex("[a-f0-9]{32}"))) {
            // Legacy browser-saved reports are intentionally NOT reattached to
            // newer Android screenshots. They remain in the original outbox.
            p.deferred++
            next(c,visited,p,completed)
            return
        }
        val digest=payloadDigest(run)
        val valid = DetailRunPreflight.accepts(run)
        if(!valid || (p.automatic && !allowedHttp400(c,digest))) {
            if(!valid) p.invalid++
            p.rejected++
            next(c,visited,p,completed)
            return
        }
        record(c,"Vorhandene Detailberichte werden anhand ihres ursprünglichen Listen-Nachweises geprüft.",State.SENDING,p.saved,p.deferred+p.rejected)
        network.execute {
            var uploadReceipt:JSONObject?=null
            var syncedBatch:String?=null
            var planProof:String?=null
            val outcome=runCatching {
                val status=PhoneDiagnostics.listStatus(c,JSONObject().put("batchId",batch),p.session)
                val receipt=status.optJSONObject("import")
                when(DetailBatchReceiptPolicy.decide(batch,status.optString("batchId"),
                    receipt?.optString("stage"), archived=entry.first.startsWith(RunOutbox.PREFIX))) {
                    DetailBatchReceiptPolicy.Decision.DEFER_UNAVAILABLE -> Outcome.UNAVAILABLE
                    DetailBatchReceiptPolicy.Decision.RETRY_LATER -> Outcome.NOT_READY
                    DetailBatchReceiptPolicy.Decision.UPLOAD -> {
                        if(MorningListResumePolicy.confirmed(batch,status.opt("batchId") as? String,
                            receipt?.opt("batchId") as? String,status.opt("ok")==true,
                            receipt?.opt("stage") as? String,receipt?.opt("count"))) {
                            syncedBatch=batch
                            planProof=MorningReadRun.checkedPlan(run,status)
                        }
                        val response=PhoneDiagnostics.uploadDetails(c,JSONObject().put("batchId",batch).put("run",run),p.session)
                        uploadReceipt=response
                        if(DetailUploadReceiptPolicy.confirms(response,run.getString("batchId"),run.getInt("revision")))
                            Outcome.SAVED else Outcome.NOT_CONFIRMED
                    }
                }
            }.getOrElse { if(it is PhoneDiagnostics.DetailUploadRejected) Outcome.HTTP_400 else Outcome.NOT_CONFIRMED }
            val response=uploadReceipt
            handler.post {
                when(outcome) {
                    Outcome.SAVED -> {
                        // The original pairing and the exact sent key/raw must still match.
                        if(response!=null && commitOriginalReceipt(c,p.session,entry,response,syncedBatch,planProof)) {
                            p.saved++
                            next(c,visited,p,completed)
                        } else {
                            busy=false
                            record(c,"Serverbestätigung vorhanden, aber lokaler Versionsabgleich fehlgeschlagen. Original bleibt erhalten.",State.ACK_MISMATCH,p.saved,p.deferred)
                            completed?.invoke()
                        }
                    }
                    Outcome.UNAVAILABLE -> {
                        // Old batches may lack a receipt or still be importing.
                        // Preserve evidence and try other entries.
                        p.deferred++
                        next(c,visited,p,completed)
                    }
                    Outcome.HTTP_400 -> {
                        // Quarantine only the exact attempted report, not the
                        // whole outbox. Other valid reports are still eligible.
                        if(PhoneDiagnostics.detailSessionCurrent(c,p.session)) rememberHttp400(c,digest)
                        p.rejected++
                        next(c,visited,p,completed)
                    }
                    else -> {
                        busy=false
                        record(c,if(outcome==Outcome.NOT_READY)
                            "Ursprünglicher Listen-Nachweis noch nicht abgeschlossen. Detailbericht bleibt lokal für einen späteren Versuch."
                            else "Detailübertragung nicht bestätigt. Kopplung oder Listen-Nachweis prüfen; Originalbericht bleibt lokal.",
                            if(outcome==Outcome.NOT_READY) State.NOT_READY else State.NOT_CONFIRMED,p.saved,p.deferred)
                        completed?.invoke()
                    }
                }
            }
        }
    }
}
