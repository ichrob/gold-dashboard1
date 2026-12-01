package ch.bob.degirocompanion

import android.content.Context
import org.json.JSONObject
import org.json.JSONArray

/** Last result and repeat context stay on the phone; no contents enter diagnostics. */
internal object WorkflowResultStore {
    private fun prefs(c: Context) = c.getSharedPreferences("workflow_result_v1", Context.MODE_PRIVATE)
    @Synchronized fun record(c: Context, run: WorkflowRun, reason: String, request: String = "", retryPlan: List<WorkflowStep>? = null, favoritesReport: String = "", reportId: String? = null, notifyOwner: Boolean = false) {
        val id = reportId?.takeIf(WorkflowReportNotice::validId) ?: WorkflowReportNotice.newId()
        val verified = WorkflowAiPolicy.verified(run)
        val json = JSONObject().put("reportId",id).put("app", run.app).put("confirmed",run.index).put("total",run.steps.size)
            .put("commands", WorkflowAiPolicy.commands(run.steps)).put("success",verified).put("reason",reason.take(500))
            .put("version", c.packageManager.getPackageInfo(c.packageName,0).versionCode)
            .put("at",System.currentTimeMillis()).put("request",request.ifBlank { WorkflowAiPolicy.commands(run.steps) }.take(5000))
        if (favoritesReport.isNotBlank()) json.put("favoritesReport", favoritesReport)
        if (run.countsFavorites) json.put("favoritesClickAttempts",run.favoritesClickAttempts)
        json.put("clickAttempts",run.clickAttempts).put("clicksAccepted",run.clicksAccepted).put("clicksRejected",run.clicksRejected)
        if (!verified && retryPlan != null) json.put("retryCommands", WorkflowAiPolicy.commands(retryPlan))
        val items = history(c, "").takeLast(19) + json
        val edit = prefs(c).edit().putString("last",json.toString()).putString("history",JSONArray(items).toString())
        if (verified) edit.putString("verified",json.toString())
        val version = json.optInt("version")
        // Keep only bounded counters for the installed build. No extra raw actions,
        // screen labels, account details or individual input values.
        if (version > 0 && run.finished && run.steps.isNotEmpty()) {
            val key = WorkflowLearning.kind(run.steps)
            val previous = learningCounters(c,version)
            val outcome = WorkflowLearning.outcome(verified,run.index,run.steps.size,WorkflowFailure.code(reason))
            val updated = previous + (key to (previous[key] ?: WorkflowLearning.Counts()).add(outcome))
            val counts = JSONObject()
            updated.forEach { (k,v) -> counts.put(k.name,JSONObject().put("verified",v.verified)
                .put("failed",v.failed).put("interrupted",v.interrupted)) }
            val failures = JSONObject()
            WorkflowLearning.failureCounts(failureCounters(c,version),outcome,WorkflowFailure.code(reason))
                .forEach { (code,n) -> failures.put(code,n) }
            edit.putString("learning",JSONObject().put("version",version).put("counts",counts)
                .put("failures",failures).toString())
        }
        if (edit.commit()) {
            if (notifyOwner) WorkflowReportNotice.publish(c,id)
            // Only the allowlisted counters, fixed failure category and random ID leave the phone.
            if (run.finished && version > 0) {
                val failure = if (verified) WorkflowReportReceipt.Failure.NONE
                    else WorkflowReportReceipt.failure(WorkflowFailure.code(reason))
                        .takeUnless { it == WorkflowReportReceipt.Failure.NONE } ?: WorkflowReportReceipt.Failure.OTHER
                PhoneDiagnostics.enqueueWorkflowReport(c, WorkflowReportReceipt.Envelope(
                    id, version, json.getLong("at"),
                    if (verified) WorkflowReportReceipt.Outcome.VERIFIED else WorkflowReportReceipt.Outcome.STOPPED,
                    failure, WorkflowReportReceipt.Measurement(run.clickAttempts, run.clicksAccepted,
                        run.clicksRejected, run.index, run.steps.size)))
            }
        }
    }
    private fun learningCounters(c: Context, version: Int): Map<WorkflowLearning.Kind, WorkflowLearning.Counts> {
        val saved = read(c,"learning") ?: return emptyMap()
        if (saved.optInt("version") != version) return emptyMap()
        val counts = saved.optJSONObject("counts") ?: return emptyMap()
        return WorkflowLearning.Kind.values().mapNotNull { kind ->
            val value = counts.optJSONObject(kind.name) ?: return@mapNotNull null
            kind to WorkflowLearning.Counts(
                value.optInt("verified").coerceIn(0,WorkflowLearning.MAX_COUNT),
                value.optInt("failed").coerceIn(0,WorkflowLearning.MAX_COUNT),
                value.optInt("interrupted").coerceIn(0,WorkflowLearning.MAX_COUNT))
        }.toMap()
    }
    private fun failureCounters(c: Context, version: Int): Map<String,Int> {
        val saved = read(c,"learning") ?: return emptyMap()
        if (saved.optInt("version") != version) return emptyMap()
        val failures = saved.optJSONObject("failures") ?: return emptyMap()
        return WorkflowLearning.failureCodes.filter { failures.has(it) }
            .associateWith { failures.optInt(it).coerceIn(0,WorkflowLearning.MAX_COUNT) }
    }
    fun learningSummary(c: Context): String {
        val version = c.packageManager.getPackageInfo(c.packageName,0).versionCode
        val counts = learningCounters(c,version)
        val failures = failureCounters(c,version).filterValues { it > 0 }
        val kinds = if (counts.isEmpty()) "Noch keine auswertbaren Aufträge seit Einführung der Zählung."
            else WorkflowLearning.Kind.values().mapNotNull { kind ->
                counts[kind]?.let { v ->
                    "${kind.label}: ${v.verified} bestätigt · ${v.failed} nicht bestätigt · ${v.interrupted} unterbrochen"
                }
            }.joinToString("\n")
        val recurrent = if (failures.isEmpty()) "Noch keine technischen Fehler gezählt." else
            failures.entries.sortedWith(compareByDescending<Map.Entry<String,Int>> { it.value }.thenBy { it.key })
                .joinToString("\n") { "${it.key}: ${it.value} · ${WorkflowCenterPolicy.suggestion(it.key)}" }
        return "Version $version · nur neue, lokal beendete Aufträge dieser Version.\n" +
            "Gruppierung nach Auftragsart, nicht nach tatsächlich verwendeter Klickmethode.\n\n" + kinds +
            "\n\nTechnisches Fehlergedächtnis (keine Besitzerunterbrechungen):\n" + recurrent +
            "\n\nKeine automatische Freigabe aus Erfolgszahlen. Vor jeder Wiederverwendung wird die Ansicht erneut geprüft."
    }
    private fun read(c: Context, key: String): JSONObject? { return runCatching { JSONObject(prefs(c).getString(key,null) ?: return null) }.getOrNull() }
    /** Do not silently fall back to an older success when the most recent run failed. */
    fun latest(c: Context): JSONObject? = read(c, "last")
    fun byReportId(c: Context, id: String): JSONObject? {
        if (!WorkflowReportNotice.validId(id)) return null
        return (listOfNotNull(latest(c)) + history(c, "")).firstOrNull {
            WorkflowReportNotice.matches(id,it.optString("reportId"))
        }
    }
    fun previous(c: Context, app: String): List<WorkflowStep>? {
        val result = read(c,"verified") ?: return null
        return if (result.optString("app") == app && result.optBoolean("success")) LocalWorkflow.parse(result.optString("commands"), WorkflowOwnerSettings.load(c).maxSteps) else null
    }
    fun history(c: Context, app: String): List<JSONObject> {
        val items = runCatching {
            val array = JSONArray(prefs(c).getString("history","[]"))
            (0 until array.length()).mapNotNull { array.optJSONObject(it) }
        }.getOrDefault(emptyList()).ifEmpty { listOfNotNull(read(c,"last")) }
        return items.filter { (app.isBlank() || it.optString("app") == app) && LocalWorkflow.parse(it.optString("commands"), WorkflowOwnerLimits.MAX_STEPS) != null }.takeLast(20)
    }
    fun summary(c: Context): String = read(c,"last")?.let { summary(it) } ?: "Noch kein Auftragsergebnis"
    fun summary(j: JSONObject): String {
        val reason = j.optString("reason")
        val plan = if (!j.optBoolean("success") && WorkflowFailure.code(reason) == "SCREEN_UNSTABLE" &&
            WorkflowRepair.applies(j.optString("app"), LocalWorkflow.parse(j.optString("commands"))))
            "\n\nBeim nächsten Korrekturtest sucht Bob den Favoriten-Reiter. Bleibt er eine Sekunde eindeutig erkennbar, tippt Bob einmal und prüft die Auswahl." else ""
        val at = j.optLong("at")
        val stamp = WorkflowErrorTime.stamp(at)
        val clicks = if (j.has("clickAttempts")) "\nKlickversuche: ${j.optInt("clickAttempts")} · Android angenommen: ${j.optInt("clicksAccepted")} · abgelehnt: ${j.optInt("clicksRejected")}"
            else if (j.has("favoritesClickAttempts")) "\nFavoriten-Klickversuche: ${j.getInt("favoritesClickAttempts")}"
            else "\nKlickzahl: in diesem älteren Bericht nicht erfasst"
        return if (j.optBoolean("success")) "Erledigt · ${j.optInt("confirmed")} Schritte am Bildschirm bestätigt · $stamp$clicks"
            else "Angehalten · ${j.optInt("confirmed")} von ${j.optInt("total")} Schritten bestätigt · $stamp$clicks\n$reason$plan"
    }
    fun detail(c: Context): String = read(c,"last")?.let { detail(it) } ?: summary(c)
    fun detail(j: JSONObject): String {
        val steps = LocalWorkflow.parse(j.optString("commands"), WorkflowOwnerLimits.MAX_STEPS) ?: return summary(j)
        val report = j.optString("favoritesReport").let { if (it.isBlank()) "" else "\n\n$it" }
        return summary(j) + report + "\n\n" + steps.mapIndexed { i, step ->
            (if (i < j.optInt("confirmed")) "✓ " else "Offen: ") + when(step.action) {
                WorkflowAction.CLICK -> "${step.target} antippen → ${step.expected}"
                WorkflowAction.WRITE -> "${step.value} in ${step.target} eintragen"
                WorkflowAction.WAIT -> "${step.target} abwarten"
            }
        }.joinToString("\n")
    }
}
