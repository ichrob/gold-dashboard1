package ch.bob.degirocompanion

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant

/** Small private local view of the existing validated read plan. No new service. */
internal object ProductRereadMarks {
    private const val KEY = "current_plan"
    private fun prefs(c: Context) = c.getSharedPreferences("product_reread_marks_v1", Context.MODE_PRIVATE)

    private fun load(c: Context): ProductRereadPolicy.State? = runCatching {
        val raw = prefs(c).getString(KEY, null) ?: return null
        val obj = JSONObject(raw)
        val rows = if (obj.isNull("entries")) null else {
            val plan = obj.getJSONArray("entries")
            val ids = (0 until plan.length()).map { plan.getJSONObject(it).getString("isin") }
            SelectiveDetailPlan.parse(plan, ids) ?: return null
        }
        ProductRereadPolicy.State(obj.getString("batch"), obj.getLong("capturedAt"), rows)
            .takeIf(ProductRereadPolicy::valid)
    }.getOrNull()

    private fun save(c: Context, before: ProductRereadPolicy.State?, after: ProductRereadPolicy.State?) {
        if (after == null || after == before) return
        val rows = after.entries?.let { list ->
            JSONArray().apply {
                list.forEach { put(JSONObject().put("isin", it.isin).put("missingFields", JSONArray(it.missingFields))) }
            }
        }
        prefs(c).edit().putString(KEY, JSONObject().put("batch", after.batch)
            .put("capturedAt", after.capturedAt).put("entries", rows ?: JSONObject.NULL).toString()).apply()
    }

    /** Called only after the existing authenticated 10-product synced receipt.
     * The timestamp belongs to the original list image, not the polling time.
     * A malformed plan is unknown, never an empty successful plan.
     */
    fun rememberPlan(c: Context, batch: String, body: JSONObject, plan: List<SelectiveDetailPlan.Entry>?) {
        runCatching {
            val at = Instant.parse(body.getJSONArray("images").getJSONObject(0).getString("at")).toEpochMilli()
            val before = load(c)
            save(c, before, ProductRereadPolicy.accept(before, ProductRereadPolicy.State(batch, at, plan)))
        }
    }

    /** Called only after the existing local detail result has been durably saved. */
    fun readResult(c: Context, batch: String, isin: String, attempted: List<String>, row: JSONObject) {
        runCatching {
            val before = load(c) ?: return
            if (row.optString("isin") != isin) return
            val arr = row.getJSONArray("missingFields")
            val missing = (0 until arr.length()).map { arr.getString(it) }.toSet()
            val draft = row.optString("draft")
            val observed = draft.isNotBlank() && draft.lineSequence().any { it == "ISIN: $isin" }
            save(c, before, ProductRereadPolicy.afterRead(before, batch, isin, attempted.toSet(), missing, observed))
        }
    }

    fun summary(c: Context, now: Long = System.currentTimeMillis()): String {
        val state = load(c) ?: return "Neu einlesen · noch kein bestätigter Feldplan gespeichert."
        val at = runCatching { Instant.ofEpochMilli(state.capturedAt).atZone(java.time.ZoneId.of("Europe/Zurich"))
            .format(java.time.format.DateTimeFormatter.ofPattern("dd.MM. HH:mm")) }.getOrDefault("unbekannt")
        if (!ProductRereadPolicy.current(state, now))
            return "Neu einlesen · Feldplan veraltet oder Zeit ungültig ($at Zürich). Neue bestätigte Liste erforderlich."
        val rows = state.entries ?: return "Neu einlesen · Feldplan nicht verifizierbar ($at Zürich)."
        val title = if (rows.isEmpty()) "Keine offenen Nachlesefelder im gespeicherten Feldplan."
            else "🟡 Neu einlesen: ${rows.size} Produkte"
        return title + "\nListe: $at Zürich" +
            rows.joinToString("") { "\n🟡 ${it.isin} · fehlt: ${it.missingFields.joinToString(", ")}" } +
            "\nLokaler Lesestand; keine Aussage zur aktuellen Kursfrische, Emittentenprüfung oder Handelsfreigabe."
    }

    fun suggested(c: Context, batch: String, available: List<String>): List<String> =
        ProductRereadPolicy.suggestions(load(c), batch, available, System.currentTimeMillis())

    fun label(c: Context, batch: String, isin: String): String {
        val state = load(c) ?: return isin
        if (state.batch != batch || !ProductRereadPolicy.current(state, System.currentTimeMillis())) return isin
        val row = state.entries?.firstOrNull { it.isin == isin } ?: return isin
        return "🟡 $isin · ${row.missingFields.joinToString(", ")}"
    }
}
