package ch.bob.degirocompanion

import android.content.Context
import org.json.JSONObject

/** Catalog and local request queue only. Entries grant no execution authority. */
internal object WorkflowIntegrationTargets {
    data class Target(val id: String, val title: String, val domain: String, val aliases: Set<String>)
    private val server = listOf(
        Target("server.market-analysis", "Marktanalyse", "Server", setOf("marktanalyse", "signalanalyse", "goldanalyse")),
        Target("server.product-evaluation", "Produktprüfung", "Server", setOf("produktprüfung", "produktauswertung", "produktranking")),
        Target("server.research", "Forschungszentrum", "Server", setOf("forschungszentrum", "forschungszentrale", "simulationen", "studien")),
        Target("server.errors", "Fehlerzentrale", "Server", setOf("fehlerzentrale", "reparaturwächter", "fehleranalyse")),
        Target("server.archive", "Archivierung", "Server", setOf("archivierung", "sicherung", "speicheroptimierung")),
        Target("server.push", "Benachrichtigungen", "Server", setOf("benachrichtigungen", "push", "push-service")),
        Target("server.schedule", "Zeitplanung", "Server", setOf("zeitplanung", "zeitsteuerung"))
    )
    private val native = listOf(
        Target("phone.morning-reader", "Morgendliche Einlesung", "Handy", setOf("morgendliche einlesung", "morgenliste holen und lesen", "morgenliste automatisch von bob holen und lesen")),
        Target("phone.gold-reader", "Gold-Produkte suchen und auslesen", "Handy", setOf("gold suchen", "goldprodukte lesen", "gold-produkte suchen und auslesen")),
        Target("phone.detail-reader", "Produktdetails einlesen", "Handy", setOf("produktdetails einlesen", "aktuelles degiro-produkt einlesen", "produktseite lesen")),
        Target("phone.list-resume", "Listenlauf fortsetzen", "Handy", setOf("listenlauf fortsetzen", "unterbrochenen listenlauf fortsetzen")),
        Target("phone.list-transfer", "Produktergebnisse übertragen", "Handy", setOf("gespeicherte produktergebnisse übertragen", "produktergebnisse übertragen")),
        Target("phone.ten-products", "Zehn Goldprodukte prüfen", "Handy", setOf("zehn goldprodukte prüfen", "prüfe meine zehn goldprodukte"))
    )
    val all = native + server
    fun byId(id: String): Target? = all.singleOrNull { it.id == id }
    fun resolve(raw: String): Target? {
        val name = LocalWorkflow.normalize(raw.trim().trimEnd('.', '!'))
        return all.singleOrNull { name == LocalWorkflow.normalize(it.title) || name in it.aliases }
    }
}

internal object WorkflowIntegrationDrafts {
    data class Draft(val id: String, val target: WorkflowIntegrationTargets.Target,
                     val source: WorkflowRoutines.Stage, val append: Boolean)
    private fun prefs(c: Context) = c.getSharedPreferences("workflow_integration_drafts_v1", Context.MODE_PRIVATE)
    private fun sourceValid(c: Context, stage: WorkflowRoutines.Stage): Boolean {
        val raw = c.getSharedPreferences("local_workflows_v1", Context.MODE_PRIVATE).getString(stage.key, null) ?: return false
        val d = runCatching { JSONObject(raw) }.getOrNull() ?: return false
        val app = d.optString("app")
        val commands = d.optString("commands")
        return d.optInt("version") == 1 && d.optLong("verifiedAt") > 0 && LocalWorkflow.allowedApp(app) &&
            LocalWorkflow.parse(commands, WorkflowOwnerSettings.load(c).maxSteps) != null &&
            WorkflowCenterPolicy.fingerprint(app, commands) == stage.fingerprint
    }
    @Synchronized fun save(c: Context, targetId: String, stage: WorkflowRoutines.Stage, append: Boolean): Boolean {
        if (WorkflowIntegrationTargets.byId(targetId) == null || !sourceValid(c, stage)) return false
        val p = prefs(c)
        val id = WorkflowCenterPolicy.fingerprint(targetId, stage.fingerprint + ":" + append)
        if (p.contains(id)) return true
        if (p.all.size >= 100) return false
        val data = JSONObject().put("version", 1).put("target", targetId).put("source", stage.key)
            .put("fingerprint", stage.fingerprint).put("append", append)
        return p.edit().putString(id, data.toString()).commit()
    }
    fun all(c: Context): List<Draft> = prefs(c).all.entries.sortedBy { it.key }.mapNotNull { (id, raw) ->
        runCatching {
            val d = JSONObject(raw as String)
            val target = WorkflowIntegrationTargets.byId(d.getString("target")) ?: return@runCatching null
            val stage = WorkflowRoutines.Stage(d.getString("source"), d.getString("fingerprint"))
            if (d.optInt("version") != 1 || !WorkflowNamedActions.validName(stage.key) ||
                !stage.fingerprint.matches(Regex("[a-f0-9]{64}")) ||
                id != WorkflowCenterPolicy.fingerprint(target.id, stage.fingerprint + ":" + d.optBoolean("append"))) null
            else Draft(id, target, stage, d.optBoolean("append"))
        }.getOrNull()
    }
    /** Resolve only a still verified source. A source's UI result is not product evidence. */
    fun sourceApp(c: Context, draft: Draft): String? {
        if (!sourceValid(c, draft.source)) return null
        val raw = c.getSharedPreferences("local_workflows_v1", Context.MODE_PRIVATE).getString(draft.source.key, null) ?: return null
        val d = runCatching { JSONObject(raw) }.getOrNull() ?: return null
        val app = d.optString("app")
        return app.takeIf {
            d.optInt("version") == 1 && d.optLong("verifiedAt") > 0 &&
                WorkflowCenterPolicy.fingerprint(app, d.optString("commands")) == draft.source.fingerprint
        }
    }
    fun sourceAvailable(c: Context, draft: Draft) = sourceValid(c, draft.source)
    @Synchronized fun remove(c: Context, id: String) = prefs(c).edit().remove(id).commit()
}
