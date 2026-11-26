package ch.bob.degirocompanion

import android.content.Context
import org.json.JSONObject

/** Stores only locally verified success; old/manual recipes do not qualify as cache hits. */
internal object WorkflowLibrary {
    private fun prefs(c: Context) = c.getSharedPreferences("local_workflows_v1", Context.MODE_PRIVATE)
    // Keep the last proven plan in the same atomic preference write as its replacement.
    @Synchronized fun save(c: Context, key: String, next: JSONObject): Boolean {
        val store = prefs(c)
        val previous = store.getString(key, null)?.let { runCatching { JSONObject(it) }.getOrNull() }
        if (previous != null) {
            val changed = previous.optString("commands") != next.optString("commands") ||
                previous.optString("app") != next.optString("app")
            val backup = if (previous.optLong("verifiedAt") > 0 && (changed || next.optLong("verifiedAt") <= 0))
                JSONObject(previous.toString()).apply { remove("lastVerified") }
            else previous.optJSONObject("lastVerified")
            if (backup != null) next.put("lastVerified", backup)
        }
        return store.edit().putString(key, next.toString()).commit()
    }

    /** Save the confirmed source and the proposed destination in one local transaction. */
    @Synchronized fun integrateLatest(c: Context, key: String, expected: String,
                                      resultSnapshot: String, position: Int): Boolean {
        val p = prefs(c)
        if (p.getString(key, null) != expected ||
            WorkflowResultStore.latest(c)?.toString() != resultSnapshot) return false
        val target = runCatching { JSONObject(expected) }.getOrNull() ?: return false
        val result = runCatching { JSONObject(resultSnapshot) }.getOrNull() ?: return false
        if (target.optInt("version") != 1) return false
        val app = target.optString("app")
        val limits = WorkflowOwnerSettings.load(c)
        val addition = WorkflowNamedActions.verifiedPlan(app, result.optString("app"), result.optBoolean("success"),
            result.optInt("confirmed"), result.optInt("total"), result.optString("commands"), limits.maxSteps) ?: return false
        val original = LocalWorkflow.parse(target.optString("commands"), limits.maxSteps) ?: return false
        // Prevent repeated save requests from inserting the same complete source twice.
        if (original.windowed(addition.size).any { it == addition }) return false
        val combined = WorkflowNamedActions.insert(app, app, target.optString("commands"), addition,
            position, limits.maxSteps) ?: return false
        val canonical = WorkflowAiPolicy.commands(addition)
        val existing = p.all.keys.sorted().firstOrNull { other ->
            other != key && runCatching {
                val item = JSONObject(p.getString(other, null) ?: "")
                item.optInt("version") == 1 && item.optString("app") == app && item.optLong("verifiedAt") > 0 &&
                    LocalWorkflow.parse(item.optString("commands"), limits.maxSteps) == addition
            }.getOrDefault(false)
        }
        val edit = p.edit()
        if (existing == null) {
            if (p.all.size >= limits.maxSavedWorkflows || result.optLong("at") <= 0) return false
            val base = result.optString("request").trim().take(48).takeIf(WorkflowNamedActions::validName)
                ?: "Erlernter Baustein"
            val names = p.all.keys + WorkflowRoutines.keys(c)
            val sourceName = sequenceOf(base) + (1..WorkflowOwnerLimits.MAX_SAVED_WORKFLOWS).asSequence().map { "$base ($it)" }
            val newKey = sourceName.firstOrNull { WorkflowNamedActions.matches(names, it).isEmpty() } ?: return false
            val source = JSONObject().put("version", 1).put("app", app).put("goal", base)
                .put("commands", canonical).put("verifiedAt", result.optLong("at"))
            edit.putString(newKey, source.toString())
        }
        val next = JSONObject().put("version", 1).put("app", app).put("goal", target.optString("goal"))
            .put("commands", combined).put("verifiedAt", 0)
        val backup = if (target.optLong("verifiedAt") > 0) JSONObject(expected).apply { remove("lastVerified") }
            else target.optJSONObject("lastVerified")
        if (backup != null) next.put("lastVerified", backup)
        return edit.putString(key, next.toString()).commit()
    }

    /** Save or reuse a fully observed latest result without modifying another recipe. */
    @Synchronized fun saveLatestSource(c: Context, resultSnapshot: String): WorkflowRoutines.Stage? {
        val result = WorkflowResultStore.latest(c) ?: return null
        if (result.toString() != resultSnapshot || result.optLong("at") <= 0) return null
        val app = result.optString("app")
        val limits = WorkflowOwnerSettings.load(c)
        val steps = WorkflowNamedActions.verifiedPlan(app, app, result.optBoolean("success"),
            result.optInt("confirmed"), result.optInt("total"), result.optString("commands"), limits.maxSteps) ?: return null
        val p = prefs(c)
        for (key in p.all.keys.sorted()) {
            val d = runCatching { JSONObject(p.getString(key, null) ?: "") }.getOrNull() ?: continue
            if (d.optInt("version") == 1 && d.optString("app") == app && d.optLong("verifiedAt") > 0 &&
                LocalWorkflow.parse(d.optString("commands"), limits.maxSteps) == steps)
                return WorkflowRoutines.Stage(key, WorkflowCenterPolicy.fingerprint(app, d.getString("commands")))
        }
        if (p.all.size >= limits.maxSavedWorkflows) return null
        val base = result.optString("request").trim().take(48).takeIf(WorkflowNamedActions::validName) ?: "Erlernter Baustein"
        val names = p.all.keys + WorkflowRoutines.keys(c)
        val key = (sequenceOf(base) + (1..WorkflowOwnerLimits.MAX_SAVED_WORKFLOWS).asSequence().map { "$base ($it)" })
            .firstOrNull { WorkflowNamedActions.matches(names, it).isEmpty() } ?: return null
        val commands = WorkflowAiPolicy.commands(steps)
        val data = JSONObject().put("version", 1).put("app", app).put("goal", base)
            .put("commands", commands).put("verifiedAt", result.optLong("at"))
        return if (save(c, key, data)) WorkflowRoutines.Stage(key, WorkflowCenterPolicy.fingerprint(app, commands)) else null
    }

    @Synchronized fun restore(c: Context, key: String, expected: String): Boolean {
        if (prefs(c).getString(key, null) != expected) return false
        val old = JSONObject(expected).optJSONObject("lastVerified") ?: return false
        if (old.optInt("version") != 1 || old.optLong("verifiedAt") <= 0 ||
            !LocalWorkflow.allowedApp(old.optString("app")) ||
            LocalWorkflow.parse(old.optString("commands"), WorkflowOwnerSettings.load(c).maxSteps) == null) return false
        return prefs(c).edit().putString(key, old.toString()).commit()
    }

    /** Reconcile only obsolete success metadata, never delete or rewrite instructions. */
    @Synchronized fun audit(c: Context): Pair<Int, Int> {
        val p = prefs(c)
        val entries = p.all
        var reset = 0
        for ((key, raw) in entries) {
            val d = runCatching { JSONObject(raw as String) }.getOrNull() ?: continue
            val valid = d.optInt("version") == 1 && LocalWorkflow.allowedApp(d.optString("app")) &&
                LocalWorkflow.parse(d.optString("commands"), WorkflowOwnerLimits.MAX_STEPS) != null
            if (!valid && d.has("lastVerified") && restore(c, key, d.toString())) {
                reset++
                continue
            }
            if (!valid && d.optLong("verifiedAt") > 0 && p.getString(key,null) == raw) {
                d.put("verifiedAt",WorkflowCenterPolicy.invalidateVerification(d.optLong("verifiedAt"),false))
                if (p.edit().putString(key,d.toString()).commit()) reset++
            }
        }
        return entries.size to reset
    }
    fun match(c: Context, app: String, goal: String): Pair<String, String>? {
        if (goal.isBlank()) return null
        return prefs(c).all.entries.sortedBy { it.key }.firstNotNullOfOrNull { (key, raw) ->
            runCatching {
                val d = JSONObject(raw as String)
                if (d.optInt("version") == 1 && d.optLong("verifiedAt") > 0 && d.optString("app") == app &&
                    WorkflowAiPolicy.sameGoal(d.optString("goal"), goal) &&
                    LocalWorkflow.parse(d.getString("commands"), WorkflowOwnerSettings.load(c).maxSteps) != null)
                    key to d.getString("commands") else null
            }.getOrNull()
        }
    }
    fun verifiedRoutes(c: Context, app: String): List<List<WorkflowStep>> = prefs(c).all.values.mapNotNull { raw ->
        runCatching {
            val d = JSONObject(raw as String)
            if (d.optInt("version") == 1 && d.optLong("verifiedAt") > 0 && d.optString("app") == app)
                LocalWorkflow.parse(d.getString("commands"), WorkflowOwnerSettings.load(c).maxSteps) else null
        }.getOrNull()
    }
    @Synchronized fun failed(c: Context, run: WorkflowRun, goal: String) {
        if (goal.isBlank() || WorkflowAiPolicy.verified(run)) return
        val p = prefs(c)
        val edit = p.edit()
        var changed = false
        for ((key, raw) in p.all) {
            val d = runCatching { JSONObject(raw as String) }.getOrNull() ?: continue
            if (!WorkflowCenterPolicy.failedRouteMatches(d.optInt("version"), d.optLong("verifiedAt"),
                    d.optString("app"), d.optString("goal"), d.optString("commands"),
                    run.app, goal, run.steps)) continue
            // Retain instructions and prior backup; only withdraw the failed route's proof.
            if (p.getString(key, null) != raw) continue
            d.put("verifiedAt", 0)
            edit.putString(key, d.toString())
            changed = true
        }
        if (changed) edit.commit()
    }
    /** An explicitly tested named recipe may receive proof even with automatic learning disabled.
     * Never mark a modified, shortened or recovered route as the original recipe. */
    @Synchronized fun confirmNamed(c: Context, run: WorkflowRun, title: String): String {
        if (!WorkflowAiPolicy.verified(run) || !WorkflowNamedActions.validName(title)) return ""
        val p = prefs(c)
        val raw = p.getString(title, null) ?: return ""
        val d = runCatching { JSONObject(raw) }.getOrNull() ?: return ""
        if (d.optInt("version") != 1 || d.optString("app") != run.app ||
            LocalWorkflow.parse(d.optString("commands"), WorkflowOwnerLimits.MAX_STEPS) != run.steps) return ""
        d.put("verifiedAt", System.currentTimeMillis())
        return if (save(c, title, d)) " · Ablauf bestätigt: $title" else " · Speichern fehlgeschlagen"
    }

    @Synchronized fun record(c: Context, run: WorkflowRun, goal: String, title: String): String {
        if (!WorkflowAiPolicy.verified(run) || goal.isBlank()) return ""
        val p = prefs(c)
        val named = title.takeIf { WorkflowNamedActions.validName(it) }?.let { p.getString(it, null) }
            ?.let { runCatching { JSONObject(it) }.getOrNull() }
        if (named != null && named.optInt("version") == 1 && named.optString("app") == run.app &&
            LocalWorkflow.parse(named.optString("commands"), WorkflowOwnerLimits.MAX_STEPS) == run.steps) {
            named.put("verifiedAt", System.currentTimeMillis())
            if (named.optString("goal").isBlank()) named.put("goal", goal)
            return if (save(c, title, named)) " · Ablauf bestätigt: $title" else " · Speichern fehlgeschlagen"
        }
        val existing = match(c, run.app, goal)
        val base = title.trim().take(60).ifBlank { goal.take(60) }
        var key = existing?.first ?: base
        if (existing == null && p.contains(key)) key = (1..WorkflowOwnerLimits.MAX_SAVED_WORKFLOWS).map { base.take(55) + " ($it)" }.firstOrNull { !p.contains(it) }
            ?: return " · Speicher voll"
        val limit = WorkflowOwnerSettings.load(c).maxSavedWorkflows
        if (!p.contains(key) && p.all.size >= limit) return " · erfolgreich, aber $limit Speicherplätze belegt"
        val d = JSONObject().put("version", 1).put("app", run.app).put("goal", goal)
            .put("commands", WorkflowAiPolicy.commands(run.steps)).put("verifiedAt", System.currentTimeMillis())
        return if (save(c, key, d)) " · erfolgreich lokal gespeichert: $key" else " · lokales Speichern fehlgeschlagen"
    }
}
