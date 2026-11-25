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
