package ch.bob.degirocompanion

import android.content.Context
import android.os.SystemClock
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.util.UUID

/** App-private durable outbox. No credentials, screenshots or account contents. */
internal object MorningReadRun {
    private fun prefs(c: Context) = c.getSharedPreferences("morning_reader_v1", Context.MODE_PRIVATE)
    private var data: JSONObject? = null
    var onStopped: (() -> Unit)? = null
    var running = false; private set
    var reading = false
    var index = 0; private set
    var attempt = 1; private set
    var backSteps = 0
    private var started = 0L
    // Only the existing authenticated Gold-list detail handoff opts in. Never a new broker session.
    private var automaticReread = false
    val target: String get() = data?.getJSONArray("isins")?.optString(index).orEmpty()
    val count: Int get() = data?.getJSONArray("isins")?.length() ?: 0
    fun currentSnapshot(): String? = data?.toString()
    /** The in-process run identity distinguishes a restarted run even if IDs are reused. */
    class StreamSnapshot internal constructor(internal val source: JSONObject, val raw: String)
    fun streamSnapshot(c: Context): StreamSnapshot? {
        val current=data ?: return null
        val raw=current.toString()
        if(!running || prefs(c).getString(RunOutbox.CURRENT,null)!=raw)return null
        return StreamSnapshot(current,raw)
    }
    fun streamSnapshotCurrent(c: Context, snapshot: StreamSnapshot): Boolean = running &&
        data===snapshot.source && data?.toString()==snapshot.raw &&
        prefs(c).getString(RunOutbox.CURRENT,null)==snapshot.raw
    /** Prefer the most recent authenticated list batch, not the first locally
     * pinned snapshot. An earlier refresh can survive an acknowledged newer
     * product run; it must not make the no-signal test appear expired.
     * Validation here is local preflight only. The server still rechecks
     * handset ownership, batch provenance, expiry and per-ISIN read plan.
     */
    fun refreshSourceSnapshot(c: Context): String? = RefreshSourceChoice.choose(
        prefs(c).getString("refreshSource",null), latestSnapshot(c)
    ) { raw ->
        runCatching {
            val data=JSONObject(raw)
            check(data.optString("listBatchId").matches(Regex("[a-f0-9]{32}")))
            val ids=data.optJSONArray("isins") ?: error("No ISIN list")
            check(ids.length() in 1..12)
            val values=(0 until ids.length()).map { ids.getString(it) }
            check(values.distinct().size==values.size && values.all { SeriesEvidence.validIsin(it) })
            Instant.parse(data.getString("listUploadedAt")).toEpochMilli().takeIf { it in 1..System.currentTimeMillis() }
        }.getOrNull()
    }
    fun rememberRefreshSource(c: Context, raw: String) { check(prefs(c).edit().putString("refreshSource",raw).commit()) }
    fun latestSnapshot(c: Context): String? = RunOutbox.resumable(entries(c))
    fun importedListRun() = running && data?.optString("listBatchId").orEmpty().matches(Regex("[a-f0-9]{32}"))
    fun researchOnlyActive() = running && data?.optBoolean("researchOnly",false)==true
    /** Only a server-planned, authenticated list follow-up may omit a quote pair. */
    fun requestedTermsOnly(): Set<String> {
        if(!importedListRun()) return emptySet()
        val values=data?.optJSONObject("requestedFields")?.optJSONArray(target) ?: return emptySet()
        val names=(0 until values.length()).map { values.optString(it) }.toSet()
        val terms=setOf("Hebel","KO-Schwelle","Basispreis","Bv","Währung")
        if(names.isEmpty() || !terms.containsAll(names)) return emptySet()
        return names
    }
    fun requestedLeverage(): Boolean {
        if(!importedListRun()) return false
        val arr=data?.optJSONObject("requestedFields")?.optJSONArray(target) ?: return false
        return (0 until arr.length()).any { arr.optString(it)=="Hebel" }
    }
    fun summary(): String = if (running)
        (if(data?.optBoolean("researchOnly")==true)
            "LOKALE RECHERCHE (nicht freigegeben) · " else "") +
            "Produkt ${index+1} von $count · $target · Versuch $attempt/2"
        else "Listenlauf nicht aktiv."
    fun goalReport(c: Context): String {
        val batch = data ?: latestSnapshot(c)?.let { runCatching { JSONObject(it) }.getOrNull() } ?: return ""
        if (batch.optInt("requestedCount") != 10) return ""
        val ids = batch.getJSONArray("isins")
        val results = batch.getJSONArray("results")
        val rows = (0 until results.length()).map { results.getJSONObject(it) }.associateBy { it.optString("isin") }
        return (0 until ids.length()).joinToString("\n", prefix="Produktprüfung · ${ids.length()} von bis zu zehn ISINs\n") { i ->
            val isin = ids.getString(i)
            val row = rows[isin]
            val fields = row?.optJSONArray("missingFields")
            val detail = when {
                row == null -> "noch offen"
                fields != null && fields.length() > 0 -> "fehlt: " + (0 until fields.length()).joinToString { fields.getString(it) }
                else -> row.optString("code")
            }
            "$isin · $detail"
        }
    }
    fun expired(now: Long = SystemClock.elapsedRealtime()) = now < started || now-started >= 15*60*1000
    private fun entries(c: Context): Map<String,String> = prefs(c).all.filterKeys {
        it == RunOutbox.CURRENT || it == RunOutbox.RESUME || it.startsWith(RunOutbox.PREFIX)
    }.mapValues { it.value as String }
    fun pending(c: Context): String? = entries(c).let { it[RunOutbox.pendingKey(it)] }
    /** Single immutable outbox snapshot for the work center, without copying or uploading drafts. */
    fun workflowEvidence(c: Context): WorkflowProductEvidence.Report? = runCatching {
        val saved = entries(c)
        val d = JSONObject(RunOutbox.resumable(saved) ?: return null)
        val ids = d.getJSONArray("isins").let { a -> (0 until a.length()).map { a.getString(it) } }
        val research = d.optBoolean("researchOnly", false)
        val results = d.getJSONArray("results")
        require(ids.size in 1..12 && results.length() <= ids.size)
        val rows = (0 until results.length()).map { i ->
            val row = results.getJSONObject(i)
            val isin = row.getString("isin")
            val draft = row.optString("draft")
            val missing = row.getJSONArray("missingFields").let { a -> (0 until a.length()).map { a.getString(it) }.toSet() }
            val fields = if (draft.lineSequence().none { it == "ISIN: $isin" }) emptySet()
                else WorkflowProductEvidence.required.filter { field ->
                    field !in missing && draft.lineSequence().any { line ->
                        line.startsWith("$field (Anzeige ungeprüft): ") &&
                            line.substringAfter(": ").isNotBlank()
                    }
                }.toSet()
            WorkflowProductEvidence.Row(isin, row.getString("code"), fields)
        }
        val source = WorkflowProductEvidence.Source(d.getString("batchId"), d.getInt("revision"),
            Instant.parse(d.getString("listUploadedAt")), d.optInt("requestedCount", if (research) 10 else ids.size),
            ids, rows, research, d.has("requestedFields"), running,
            RunOutbox.currentConfirmed(saved) && !research)
        WorkflowProductEvidence.audit(source, Instant.now())
    }.getOrNull()

    // Count only explicit local previews separately. Unknown records stay pending.
    private fun localPreview(raw: String?): Boolean {
        if (raw == null) return false
        return runCatching {
            val run = JSONObject(raw)
            run.opt("researchOnly") == true &&
                run.optString("listSource") == "unverified-local-gold-preview" &&
                !run.has("listBatchId")
        }.getOrDefault(false)
    }

    private fun localArchiveCount(saved: Map<String,String>): Int =
        saved.count { (key, raw) -> key.startsWith(RunOutbox.PREFIX) && localPreview(raw) }

    fun deliveryDiagnostic(c: Context): JSONObject = deliveryCounts(entries(c))

    internal fun deliveryCounts(saved: Map<String,String>): JSONObject {
        val currentLocal = localPreview(saved[RunOutbox.CURRENT])
        val resumeLocal = localPreview(saved[RunOutbox.RESUME])
        return JSONObject()
            .put("currentPending", RunOutbox.currentPending(saved) && !currentLocal)
            .put("currentConfirmed", RunOutbox.currentConfirmed(saved) && !resumeLocal)
            .put("archivedPending", RunOutbox.archivedPending(saved) - localArchiveCount(saved))
    }

    fun outboxGeneration(c: Context): String = RunOutbox.generation(entries(c))
    /** An upload attempt may skip an unavailable historical batch in memory
     * without deleting or rewriting any saved original observation. */
    fun pendingForDelivery(c: Context, excludedKeys: Set<String>): Pair<String,String>? {
        val saved=entries(c)
        val key=RunOutbox.candidateKeys(saved).firstOrNull { it !in excludedKeys } ?: return null
        return key to saved.getValue(key)
    }
    private fun saveEntries(c: Context, before: Map<String,String>, after: Map<String,String>): Boolean {
        val edit=prefs(c).edit()
        (before.keys-after.keys).forEach { edit.remove(it) }
        after.forEach { (key,value) -> if(before[key]!=value) edit.putString(key,value) }
        return edit.commit()
    }
    // Local matching only. A list receipt never proves detail delivery.
    internal fun completedPreview(records: Map<String,String>, captured: Long,
                                  candidates: List<String>): Boolean = runCatching {
        val raw = records[RunOutbox.CURRENT] ?: return false
        if(raw!=records[RunOutbox.RESUME] || !localPreview(raw)) return false
        val run = JSONObject(raw)
        val start = Instant.parse(run.getString("listUploadedAt")).toEpochMilli()
        val ids = run.getJSONArray("isins")
        val rows = run.getJSONArray("results")
        val list = (0 until ids.length()).map { ids.getString(it) }
        start >= captured && start-captured <= 900000L &&
            list.size==10 && list.distinct()==list && candidates.size==10 &&
            candidates.toSet()==list.toSet() && list.all { SeriesEvidence.validIsin(it) } &&
            DetailRunPreflight.accepts(run) && rows.length()==10 &&
            (0 until rows.length()).all { index ->
                val row=rows.getJSONObject(index)
                row.optString("code") in setOf("COMPLETE","PARTIAL") &&
                    row.optString("draft").lineSequence().any { it=="ISIN: "+row.optString("isin") }
            }
    }.getOrDefault(false)

    fun matchesPreview(c:Context,captured:Long,body:JSONObject):Boolean {
        val ids=body.optJSONArray("localCandidates") ?: return false
        return completedPreview(entries(c),captured,(0 until ids.length()).map { ids.optString(it) })
    }

    fun automaticCleanup(c:Context)=prefs(c).getBoolean("retainLatestComplete",false)
    fun setAutomaticCleanup(c:Context,enabled:Boolean)=
        prefs(c).edit().putBoolean("retainLatestComplete",enabled).commit()

    // The synced parent has ten products. The server may request fewer detail rows.
    // Use only the authenticated plan already returned before this exact upload.
    fun rememberInitialPlan(c:Context,batch:String,status:JSONObject) {
        val proof=runCatching {
            val receipt=status.getJSONObject("import")
            if(!MorningListResumePolicy.confirmed(batch,status.opt("batchId") as? String,
                receipt.opt("batchId") as? String,status.opt("ok")==true,
                receipt.opt("stage") as? String,receipt.opt("count"))) return@runCatching null
            val ids=status.getJSONArray("detailIsins")
            if(ids.length() !in 1..10) return@runCatching null
            val shape=JSONObject().put("listBatchId",batch).put("isins",ids)
            val fields=JSONObject()
            val entries=status.getJSONArray("detailPlan")
            for(i in 0 until ids.length()) {
                fields.put(ids.getString(i),entries.getJSONObject(i).getJSONArray("missingFields"))
            }
            checkedPlan(shape.put("requestedFields",fields),status)
        }.getOrNull()
        prefs(c).edit().putString("initialDetailPlan",proof).apply()
    }

    internal fun checkedPlan(run:JSONObject,status:JSONObject):String? = runCatching {
        val batch=run.getString("listBatchId")
        val receipt=status.getJSONObject("import")
        if(!MorningListResumePolicy.confirmed(batch,status.opt("batchId") as? String,
            receipt.opt("batchId") as? String,status.opt("ok")==true,
            receipt.opt("stage") as? String,receipt.opt("count"))) return null
        val ids=run.getJSONArray("isins")
        val requested=status.getJSONArray("detailIsins")
        if(ids.length() !in 1..10 || ids.length()!=requested.length()) return null
        val ordered=(0 until ids.length()).map { i ->
            val id=ids.opt(i) as? String ?: return null
            if(requested.opt(i)!=id) return null
            id
        }
        val entries=SelectiveDetailPlan.parse(status.optJSONArray("detailPlan"),ordered) ?: return null
        val plan=run.getJSONObject("requestedFields")
        for(entry in entries) {
            val names=plan.getJSONArray(entry.isin)
            if(names.length()!=entry.missingFields.size ||
                (0 until names.length()).map { names.getString(it) }.toSet()!=entry.missingFields.toSet()) return null
        }
        JSONObject().put("batchId",batch).put("ok",true)
            .put("import",JSONObject().put("batchId",batch).put("stage","synced").put("count",10))
            .put("detailIsins",requested).put("detailPlan",status.getJSONArray("detailPlan")).toString()
    }.getOrNull()

    internal fun completeCutoff(raw:String,syncedBatch:String?,now:Long,planProof:String?=null):Long? = runCatching {
        val run=JSONObject(raw)
        if(syncedBatch==null || !syncedBatch.matches(Regex("[a-f0-9]{32}")) ||
            run.opt("listBatchId")!=syncedBatch || run.has("researchOnly") ||
            run.opt("listSource")!="degiro-gold-search" || !DetailRunPreflight.accepts(run)) return null
        val start=Instant.parse(run.getString("listUploadedAt")).toEpochMilli()
        val rows=run.getJSONArray("results")
        val plan=run.getJSONObject("requestedFields")
        val events=run.getJSONArray("events")
        val n=run.getJSONArray("isins").length()
        if(start !in 1..now || events.length()==0 || n !in 1..10 || rows.length()!=n) return null
        if(n<10 && (planProof==null || checkedPlan(run,JSONObject(planProof))==null)) return null
        for(i in 0 until events.length()) {
            if(Instant.parse(events.getJSONObject(i).getString("at")).toEpochMilli() !in start..now) return null
        }
        for(i in 0 until rows.length()) {
            val row=rows.getJSONObject(i)
            val id=row.getString("isin")
            if(row.opt("code")!="COMPLETE" || row.getJSONArray("missingFields").length()!=0) return null
            val lines=row.getString("draft").lines()
            if(lines.filter { it.startsWith("ISIN:") }!=listOf("ISIN: $id")) return null
            val fields=plan.getJSONArray(id)
            for(j in 0 until fields.length()) {
                val prefix=fields.getString(j)+" (Anzeige ungeprüft): "
                val line=lines.singleOrNull { it.startsWith(prefix) } ?: return null
                if(line.removePrefix(prefix).isBlank()) return null
            }
        }
        start
    }.getOrNull()

    internal fun olderKeys(records: Map<String,String>, cutoff: Long): Set<String> {
        val active = RunOutbox.resumable(records) ?: return emptySet()
        val current = runCatching { JSONObject(active).getString("batchId") }.getOrNull() ?: return emptySet()
        if(!current.matches(Regex("[a-f0-9]{32}")) || cutoff<=0)return emptySet()
        return records.filter { (key,raw) ->
            key.startsWith(RunOutbox.PREFIX) && runCatching {
                val run=JSONObject(raw)
                val batch=run.getString("batchId")
                val start=Instant.parse(run.getString("listUploadedAt")).toEpochMilli()
                val events=run.getJSONArray("events")
                batch.matches(Regex("[a-f0-9]{32}")) && batch!=current && start in 1 until cutoff &&
                    events.length() in 1..48 && (0 until events.length()).all {
                        Instant.parse(events.getJSONObject(it).getString("at")).toEpochMilli() in start until cutoff
                    }
            }.getOrDefault(false)
        }.keys
    }

    private fun eligibleArchives(c:Context,saved:Map<String,String>):Set<String> {
        if(!RunOutbox.currentConfirmed(saved))return emptySet()
        val raw=saved.getValue(RunOutbox.RESUME)
        if(raw!=prefs(c).getString("verifiedCompleteReport",null))return emptySet()
        val cutoff=completeCutoff(raw,prefs(c).getString("verifiedListBatch",null),
            System.currentTimeMillis(),prefs(c).getString("verifiedPlanProof",null)) ?: return emptySet()
        return olderKeys(saved,cutoff)
    }

    fun archiveCleanupPreview(c: Context): Pair<Int,String> {
        val saved=entries(c)
        return eligibleArchives(c,saved).size to RunOutbox.generation(saved)
    }
    fun discardOldProtocols(c: Context, expectedGeneration: String): Int {
        check(!running && !GoldSearchRun.running && !PhoneRemote.active() && !MorningListDelivery.waiting && ProductDetailDelivery.cleanupIdle()) { "Lese- oder Übertragungslauf noch aktiv." }
        val before=entries(c)
        val selected=eligibleArchives(c,before)
        check(selected.isNotEmpty()) { "Kein bestätigter Prüfstand für ältere Berichte." }
        check(RunOutbox.generation(before)==expectedGeneration) { "Berichtsbestand verändert; bitte erneut prüfen." }
        val after=before-selected
        check(saveEntries(c,before,after) && entries(c)==after) { "Löschen nicht bestätigt." }
        ProductDetailDelivery.invalidateSummary(c)
        return selected.size
    }
    internal fun missingPairCount(rows:JSONArray):Int = (0 until rows.length()).count { i ->
        val row=rows.getJSONObject(i)
        val missing=row.optJSONArray("missingFields")
        row.optString("code") in setOf("NO_QUOTES","QUOTES_UNAVAILABLE") ||
            (missing!=null && (0 until missing.length()).any { missing.optString(it) in setOf("Geld","Brief") })
    }
    fun savedStatus(c: Context): String {
        val raw=latestSnapshot(c)
        if(raw==null) return if(prefs(c).getString("lastDelivered",null)!=null) "Letztes Protokoll von Bob bestätigt. Die Diagnose ist dort abrufbar." else "Noch kein Listenprotokoll übertragen."
        return runCatching {
            val d=JSONObject(raw);val rows=d.getJSONArray("results")
            val codes=(0 until rows.length()).map { rows.getJSONObject(it).optString("code") }
            val read=codes.count { it=="COMPLETE" }
            val partial=codes.count { it=="PARTIAL" }
            val noQuotes=missingPairCount(rows)
            val saved=entries(c)
            val confirmed=RunOutbox.currentConfirmed(saved)
            val receipt=if(d.optBoolean("researchOnly",false))
                "Nur lokal gespeichert; Übertragung und Produktfreigabe bewusst gesperrt. "
                else if(confirmed) "Übertragung dieses Laufs bestätigt. "
                else "Endgültige Übertragung dieses Laufs noch nicht bestätigt. "
            val events=d.getJSONArray("events");val last=events.optJSONObject(events.length()-1)
            (if(d.optBoolean("researchOnly",false))
                "⚠️ NUR LOKALE RECHERCHE aus unbestätigter Goldliste. Keine Handels- oder Rankingfreigabe.\n"
             else "") +
            "$read vollständig · $partial teilweise · ${rows.length()} von ${d.getJSONArray("isins").length()} geprüft.\nOhne vollständiges Kurspaar: $noQuotes.\n"+
                (if(last!=null) "Zuletzt: ${MorningReadUiPolicy.reason(last.optString("code"))}.\n" else "Noch kein Produkt gelesen.\n")+
                receipt+"${RunOutbox.archivedPending(saved) - localArchiveCount(saved)} ältere Übertragungen offen. "+
                "${localArchiveCount(saved)} ältere Rechercheberichte bleiben nur auf dem Handy."
        }.getOrDefault("Lokales Protokoll vorhanden; bitte an Bob übertragen.")
    }
    fun challenge(c: Context, limit: Int = 12): String {
        require(limit in 1..12)
        check(!running) { "Listenlauf läuft bereits." }
        val nonce = UUID.randomUUID().toString().replace("-", "")
        check(prefs(c).edit().putString("challenge", nonce).putInt("challengeLimit", limit).putLong("challengeAt", System.currentTimeMillis()).commit())
        return nonce
    }
    fun begin(c: Context, nonce: String, payload: String) {
        val p = prefs(c)
        check(nonce.matches(Regex("[a-f0-9]{32}")) && nonce == p.getString("challenge", null) &&
            System.currentTimeMillis()-p.getLong("challengeAt",0) in 0..600000) { "Listenübergabe abgelaufen. In Bob Handy neu starten." }
        check(!running && payload.length <= 12000)
        val source = JSONObject(payload)
        val at = source.getString("listUploadedAt")
        check(System.currentTimeMillis()-Instant.parse(at).toEpochMilli() in 0..86400000) { "Morgenliste ist älter als 24 Stunden. Bitte in Bob aktualisieren." }
        val ids = source.getJSONArray("isins")
        check(ids.length() in 1..12)
        val all = (0 until ids.length()).map { ids.getString(it) }
        val limit = p.getInt("challengeLimit", 12).coerceIn(1, 12)
        val values = all.take(limit)
        check(all.all { SeriesEvidence.validIsin(it) } && all.toSet().size == all.size)
        GoldSearchRun.clear()
        automaticReread=false
        data = JSONObject().put("batchId", nonce).put("listUploadedAt", at).put("requestedCount", limit)
            .put("appVersionCode",c.packageManager.getPackageInfo(c.packageName,0).versionCode)
            .put("revision",0).put("isins", JSONArray(values)).put("results", JSONArray()).put("events", JSONArray())
        index=0; attempt=1; reading=false; backSteps=0; started=SystemClock.elapsedRealtime()
        persist(c, newRun=true)
        p.edit().remove("challenge").remove("challengeAt").remove("challengeLimit").commit()
        running=true
        PhoneDiagnostics.queue(c)
    }
    fun beginDiscovered(c: Context, values: List<String>, listBatchId: String? = null,
                        requested: Map<String, List<String>>? = null, originalListAt: String? = null,
                        requestBatchId: String? = null,
                        researchOnly: Boolean = false) {
        check(!running) { "Listenlauf läuft bereits." }
        check(values.size in 1..12 && values.distinct()==values && values.all { SeriesEvidence.validIsin(it) })
        if(researchOnly) check(values.size in 1..10 && listBatchId==null &&
            requested==null && originalListAt==null && requestBatchId==null) {
            "Lokale Recherche nur aus strikt beobachteten ISINs ohne freigegebene Liste"
        }
        check(listBatchId==null || listBatchId.matches(Regex("[a-f0-9]{32}")))
        check(requestBatchId==null || (PhoneRemote.entryReadSession() &&
            requestBatchId.matches(Regex("[a-f0-9]{32}")) && values.size==1 && listBatchId!=null))
        if(requested!=null) check(requested.keys==values.toSet() &&
            requested.values.all { v -> v.isNotEmpty() && v.size<=SelectiveDetailPlan.fields.size &&
                v.distinct()==v && v.all { it in SelectiveDetailPlan.fields } })
        if(originalListAt!=null) check(Instant.parse(originalListAt).toEpochMilli() in 1..System.currentTimeMillis())
        data=JSONObject().put("batchId",requestBatchId ?: UUID.randomUUID().toString().replace("-",""))
            .put("listUploadedAt",originalListAt ?: Instant.now().toString())
            .put("listSource",if(researchOnly) "unverified-local-gold-preview" else "degiro-gold-search")
            .apply { if(researchOnly) put("researchOnly",true) }
            .put("appVersionCode",c.packageManager.getPackageInfo(c.packageName,0).versionCode)
            .put("revision",0).put("isins",JSONArray(values)).put("results",JSONArray()).put("events",JSONArray())
        if(listBatchId!=null)data!!.put("listBatchId",listBatchId)
        // Unconfirmed OCR identities can never become a saved, validated
        // list source for signal-triggered reads or the trade UI.
        if(originalListAt==null && !researchOnly)
            rememberRefreshSource(c,data!!.toString())
        if(requested!=null) data!!.put("requestedFields",JSONObject().apply {
            values.forEach { put(it,JSONArray(requested.getValue(it))) }
        })
        // Explicitly scoped to the confirmed daily Gold list, not signal-entry,
        // order-form rehearsals, unverified research or manual refresh sessions.
        automaticReread=listBatchId!=null && requested!=null && originalListAt==null &&
            requestBatchId==null && !researchOnly
        index=0;attempt=1;reading=false;backSteps=0;started=SystemClock.elapsedRealtime()
        persist(c, newRun=true)
        if(automaticReread) check(prefs(c).edit().putString("automaticRereadBatch",
            data!!.getString("batchId")).commit()) { "Nachlesestatus konnte nicht gespeichert werden." }
        running=true
        PhoneDiagnostics.queue(c)
    }
    private fun persist(c: Context, newRun: Boolean = false) {
        data?.put("revision", (data?.optInt("revision") ?: 0)+1)
        val before=entries(c)
        val after=if(newRun) RunOutbox.start(before,data.toString(),RunOutbox.PREFIX+UUID.randomUUID().toString())
            else before + (RunOutbox.CURRENT to data.toString())
        check(saveEntries(c,before,RunOutbox.checkpoint(after,data.toString()))) { "Lokale Speicherung fehlgeschlagen. Lesen gestoppt." }
    }
    fun event(c: Context, code: String) {
        val d=data ?: return
        val events=d.getJSONArray("events")
        events.put(JSONObject().put("isin",target).put("code",code).put("attempt",attempt).put("at",Instant.now().toString()))
        while(events.length()>48) events.remove(0)
        persist(c)
        PhoneDiagnostics.queue(c)
    }
    fun outcome(c: Context, code: String, draft: String = ""): Boolean {
        check(running)
        if (draft.isNotEmpty()) check(draft.lineSequence().any { it == "ISIN: $target" })
        val requested=data!!.optJSONObject("requestedFields")?.optJSONArray(target)
        val required=if(requested!=null)
            (0 until requested.length()).map { requested.getString(it) }
            else listOf("Geld","Brief","Anzeigezeit","Hebel","KO-Schwelle","Basispreis","Bv")
        val missing=required.filterNot { draft.contains("$it (Anzeige ungeprüft): ") }
        val explicitNoQuote=draft.lineSequence().any {
            it == "Kursstatus (Anzeige ungeprüft): Geld/Brief nicht angezeigt" ||
                (automaticReread && it == "Kursstatus (Anzeige ungeprüft): Ansicht zeigt 'No data available'; kein beschriftetes Geld/Brief-Paar sichtbar")
        }
        val finalCode=if(draft.isNotEmpty()) (if(missing.isEmpty()) "COMPLETE"
            else if(explicitNoQuote &&
                !draft.contains("Geld (Anzeige ungeprüft): ") && !draft.contains("Brief (Anzeige ungeprüft): ")) "QUOTES_UNAVAILABLE"
            else "PARTIAL") else code
        val results=data!!.getJSONArray("results")
        val entry=JSONObject().put("isin",target).put("code",finalCode).put("attempts",attempt)
            .put("draft",draft).put("missingFields",JSONArray(missing))
        val previous=(0 until results.length()).firstOrNull { results.getJSONObject(it).getString("isin")==target }
        // A failed retry never erases a partial observation already saved.
        if(previous == null) results.put(entry)
        else {
            val prior=results.getJSONObject(previous)
            // A retry must not replace observed fields with a different partial
            // set of equal size. Keep the prior observation unless the new one
            // contains *all* its fields; never join quotes from different reads.
            val priorMissing=prior.getJSONArray("missingFields")
            val priorNames=(0 until priorMissing.length()).map { priorMissing.getString(it) }
            if(prior.optString("draft").isEmpty() || (draft.isNotEmpty() &&
                    ProductDraftQuality.noRegression(priorNames, missing))) results.put(previous,entry)
            else prior.put("attempts",attempt)
        }
        event(c,finalCode)
        if(importedListRun()) savedResult()?.let { row ->
            ProductRereadMarks.readResult(c,data!!.getString("listBatchId"),target,required,row)
        }
        val retry=!researchOnlyActive() && MorningReadRetryPolicy.retry(finalCode,draft.isNotEmpty(),
            missing,attempt,automaticReread)
        // During the new bounded retry keep the first original in the durable
        // outbox; do not add an intermediate upload to the ordinary final stream.
        if(!automaticReread || !retry) ProductDetailDelivery.streamCurrent(c)
        if(retry) {
            attempt++; reading=false;backSteps=0;return true
        }
        index++;skipCompleted();attempt=(savedResult()?.optInt("attempts") ?: 0)+1;reading=false;backSteps=0
        if(index>=count) {
            running=false
            if(automaticReread) publishRereadReport(c, interrupted=false)
            return false
        }
        return true
    }
    private fun savedResult(): JSONObject? {
        val rows=data!!.getJSONArray("results")
        return (0 until rows.length()).map { rows.getJSONObject(it) }.firstOrNull { it.optString("isin")==target }
    }
    private fun skipCompleted() {
        while(index<count) {
            val row=savedResult() ?: break
            val missing=row.optJSONArray("missingFields") ?: JSONArray()
            if(data?.optBoolean("researchOnly")!=true && MorningReadRetryPolicy.retry(row.optString("code"),row.optString("draft").isNotEmpty(),
                    (0 until missing.length()).map { missing.optString(it) },row.optInt("attempts"),automaticReread)) break
            index++
        }
    }
    /** Called only from the locally requested Start, after the usual session/login gates. */
    fun resumeRecent(c: Context, requestedCount: Int? = null): Boolean {
        val raw=RunOutbox.resumable(entries(c)) ?: return false
        val saved=runCatching { JSONObject(raw) }.getOrNull() ?: return false
        // Never silently restart unverified local research on the next
        // Bob-start tap; it needs a newly owner-started verified session.
        if(saved.optBoolean("researchOnly",false))return false
        if(requestedCount != null && saved.optInt("requestedCount") != requestedCount) return false
        val age=runCatching { System.currentTimeMillis()-Instant.parse(saved.getString("listUploadedAt")).toEpochMilli() }.getOrNull() ?: return false
        val events=saved.optJSONArray("events") ?: return false
        if(!MorningResumePolicy.eligible(age,saved.optInt("resumeCount"),
                events.optJSONObject(events.length()-1)?.optString("code").orEmpty())) return false
        val ids=saved.optJSONArray("isins") ?: return false
        val results=saved.optJSONArray("results") ?: return false
        // Resume only when at least one product has never been visited. Exhausted
        // partial results go to the existing source recovery, not another loop.
        val visited=(0 until results.length()).map { results.getJSONObject(it).optString("isin") }.toSet()
        if((0 until ids.length()).all { ids.optString(it) in visited }) return false
        resume(c)
        return true
    }
    fun resume(c: Context) {
        check(!running) { "Listenlauf läuft bereits." }
        val before=entries(c)
        val raw=RunOutbox.resumable(before)
            ?: error("Kein fortsetzbarer aktueller Lauf. Bitte Gold-Produkte suchen und auslesen starten. Ältere Übertragungsberichte bleiben erhalten.")
        val saved=JSONObject(raw)
        check(System.currentTimeMillis()-Instant.parse(saved.getString("listUploadedAt")).toEpochMilli() in 0..86400000) { "Liste abgelaufen. Ergebnisse zuerst übertragen und neue Liste holen." }
        automaticReread=prefs(c).getString("automaticRereadBatch",null)==saved.optString("batchId") &&
            saved.has("requestedFields") && !saved.optBoolean("researchOnly",false)
        data=saved;index=0;skipCompleted()
        check(index<count) { "Keine weiteren Leseversuche offen. Gespeicherte Ergebnisse an Bob übertragen." }
        GoldSearchRun.clear()
        attempt=(savedResult()?.optInt("attempts") ?: 0)+1
        reading=false;backSteps=0;started=SystemClock.elapsedRealtime()
        data!!.put("resumeCount",data!!.optInt("resumeCount")+1)
        persist(c)
        running=true
        PhoneDiagnostics.queue(c)
    }
    fun stop(c: Context, code: String) {
        val wasRunning=running
        try { if(running) runCatching { event(c,code) } } finally { running=false;reading=false }
        PhoneDiagnostics.queue(c)
        if(wasRunning && automaticReread) publishRereadReport(c, interrupted=true)
        if(wasRunning && code!="USER_STOP") onStopped?.invoke()
    }
    /** Use only the durably stored run, not a partially updated in-memory draft.
     * A notification is a local reading report, never source or trading approval. */
    private fun publishRereadReport(c: Context, interrupted: Boolean) {
        runCatching {
            val current=data ?: return
            val saved=JSONObject(prefs(c).getString(RunOutbox.CURRENT,null) ?: return)
            val batch=current.getString("batchId")
            if(saved.optString("batchId")!=batch || prefs(c).getString("automaticRereadBatch",null)!=batch) return
            val ids=saved.getJSONArray("isins")
            val planned=(0 until ids.length()).map { ids.getString(it) }
            val rows=saved.getJSONArray("results")
            val results=(0 until rows.length()).map { i ->
                val row=rows.getJSONObject(i)
                val missing=row.getJSONArray("missingFields")
                ProductRereadReportPolicy.Row(row.getString("isin"),row.getString("code"),
                    row.getInt("attempts"),(0 until missing.length()).map { missing.getString(it) })
            }
            val report=ProductRereadReportPolicy.report(planned,results,interrupted) ?: return
            ProductRereadNotice.publish(c,batch,saved.optInt("resumeCount"),report)
        }
    }
    fun acknowledge(c: Context, batchId: String, revision: Int): Boolean {
        val before=entries(c)
        val match=before.filterKeys { it in RunOutbox.candidateKeys(before) }.entries.firstOrNull { (_,raw) -> runCatching {
            val saved=JSONObject(raw)
            saved.optString("batchId")==batchId && saved.optInt("revision")==revision
        }.getOrDefault(false) } ?: return false
        val after=RunOutbox.acknowledge(before,match.key,match.value,running) ?: return false
        if(!saveEntries(c,before,after))return false
        prefs(c).edit().putString("lastDelivered",Instant.now().toString())
            .putString("lastDeliveredBatch",batchId).putInt("lastDeliveredRevision",revision).commit()
        return true
    }
    /** Native upload ACK: compare the exact sent key and immutable original, not a fresh
     * search by reusable batch/revision. Browser transfer keeps its existing separate API.
     * Called on the main handler while the diagnostic pairing lock is held. */
    fun acknowledgeOriginal(c: Context, key: String, expected: String, syncedBatch:String?=null,planProof:String?=null): Boolean {
        val run=runCatching { JSONObject(expected) }.getOrNull() ?: return false
        val batch=run.opt("batchId") as? String ?: return false
        val revision=run.opt("revision") as? Int ?: return false
        if(!batch.matches(Regex("[a-f0-9]{32}")) || revision !in 1..10000)return false
        val before=entries(c)
        val acknowledged=RunOutbox.acknowledge(before,key,expected,running) ?: return false
        val settings=prefs(c)
        val edit=settings.edit()
        val proof=planProof ?: runCatching {
            settings.getString("initialDetailPlan",null)?.let { checkedPlan(run,JSONObject(it)) }
        }.getOrNull()
        val cutoff=if(key==RunOutbox.CURRENT && before[RunOutbox.RESUME]==expected &&
            settings.getString("automaticRereadBatch",null)==batch)
            completeCutoff(expected,syncedBatch,System.currentTimeMillis(),proof) else null
        val after=if(cutoff!=null && cutoff>settings.getLong("verifiedReportAt",0L)) {
            // Preserve the last fully verified report even when a later partial replaces RESUME.
            edit.putString("verifiedCompleteReport",expected).putString("verifiedListBatch",syncedBatch)
                .putLong("verifiedReportAt",cutoff).putString("verifiedPlanProof",proof)
            if(automaticCleanup(c)) acknowledged-olderKeys(acknowledged,cutoff) else acknowledged
        } else acknowledged
        (before.keys-after.keys).forEach { edit.remove(it) }
        after.forEach { (name,value) -> if(before[name]!=value) edit.putString(name,value) }
        return edit.putString("lastDelivered",Instant.now().toString())
            .putString("lastDeliveredBatch",batch).putInt("lastDeliveredRevision",revision).commit()
    }
}
