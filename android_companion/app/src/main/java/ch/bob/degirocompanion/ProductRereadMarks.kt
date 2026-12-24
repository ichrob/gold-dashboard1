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
        val details = obj.getJSONArray("observations")
        if (details.length() > 10) return null
        val clocks = linkedMapOf<String, ProductRereadPolicy.Observation>()
        for (i in 0 until details.length()) {
            val item = details.getJSONObject(i)
            val id = item.getString("isin")
            if (id in clocks) return null
            clocks[id] = ProductRereadPolicy.Observation(item.getLong("captured"),
                if (item.isNull("displayed")) null else item.getLong("displayed"), item.getBoolean("unavailable"))
        }
        val verified = obj.optJSONArray("verifiedRefresh") ?: JSONArray()
        if (verified.length() > 10) return null
        val members = (0 until verified.length()).map { verified.getString(it) }.toSet()
        if (members.size != verified.length()) return null
        ProductRereadPolicy.State(obj.getString("batch"), obj.getLong("capturedAt"), rows, clocks, members)
            .takeIf(ProductRereadPolicy::valid)
    }.getOrNull()

    private fun save(c: Context, before: ProductRereadPolicy.State?, after: ProductRereadPolicy.State?) {
        if (after == null || after == before) return
        val rows = after.entries?.let { list ->
            JSONArray().apply {
                list.forEach { put(JSONObject().put("isin", it.isin).put("missingFields", JSONArray(it.missingFields))) }
            }
        }
        val details = JSONArray()
        after.observations.forEach { (id, o) ->
            details.put(JSONObject().put("isin", id).put("captured", o.captured)
                .put("displayed", o.displayed ?: JSONObject.NULL).put("unavailable", o.unavailable))
        }
        prefs(c).edit().putString(KEY, JSONObject().put("batch", after.batch).put("observations", details)
            .put("verifiedRefresh", JSONArray(after.verifiedRefresh.toList()))
            .put("capturedAt", after.capturedAt).put("entries", rows ?: JSONObject.NULL).toString()).apply()
    }

    /** Called only after the existing authenticated 10-product synced receipt.
     * The timestamp belongs to the original list image, not the polling time.
     * A malformed plan is unknown, never an empty successful plan.
     */
    @Synchronized
    fun rememberPlan(c: Context, batch: String, body: JSONObject, plan: List<SelectiveDetailPlan.Entry>?) {
        runCatching {
            val at = Instant.parse(body.getJSONArray("images").getJSONObject(0).getString("at")).toEpochMilli()
            val before = load(c)
            save(c, before, ProductRereadPolicy.accept(before, ProductRereadPolicy.State(batch, at, plan)))
        }
    }

    /** Use only the authenticated refresh reply for the matching full list.
     * Requested IDs alone and locally detected OCR candidates are insufficient.
     */
    @Synchronized
    fun confirmRefresh(c: Context, batch: String, reply: JSONObject, plan: List<SelectiveDetailPlan.Entry>) {
        runCatching {
            val state = load(c) ?: return
            val receipt = reply.optJSONObject("import") ?: return
            if (reply.optString("batchId") != batch || receipt.optString("stage") != "synced" ||
                receipt.optInt("count") != 10) return
            val ids = plan.map { it.isin }
            if (SelectiveDetailPlan.validate(plan, ids) == null) return
            save(c, state, ProductRereadPolicy.confirmRefresh(state, batch, ids, System.currentTimeMillis()))
        }
    }

    /** Called only after the existing local detail result has been durably saved. */
    @Synchronized
    fun readResult(c: Context, batch: String, isin: String, attempted: List<String>, row: JSONObject) {
        runCatching {
            val before = load(c) ?: return
            if (row.optString("isin") != isin) return
            val arr = row.getJSONArray("missingFields")
            val missing = (0 until arr.length()).map { arr.getString(it) }.toSet()
            val draft = row.optString("draft")
            save(c, before, ProductRereadPolicy.recorded(before, batch, isin, attempted.toSet(),
                missing, draft, System.currentTimeMillis()))
        }
    }

    fun summary(c: Context, now: Long = System.currentTimeMillis()): String {
        val report=ProductRereadNotice.latest(c)
        val marks=planSummary(c,now)
        return if(report.isBlank()) marks else "$marks\n\n$report"
    }

    private fun planSummary(c: Context, now: Long): String {
        val state = load(c) ?: return "Neu einlesen · noch kein bestätigter Feldplan gespeichert."
        val at = runCatching { Instant.ofEpochMilli(state.capturedAt).atZone(java.time.ZoneId.of("Europe/Zurich"))
            .format(java.time.format.DateTimeFormatter.ofPattern("dd.MM. HH:mm")) }.getOrDefault("unbekannt")
        if (!ProductRereadPolicy.current(state, now))
            return "Neu einlesen · Feldplan veraltet oder Zeit ungültig ($at Zürich). Neue bestätigte Liste erforderlich."
        val rows = ProductRereadPolicy.visible(state, now) ?: return "Neu einlesen · Feldplan nicht verifizierbar ($at Zürich)."
        val n = rows.count { ProductRereadPolicy.pending(state, it).isNotEmpty() }
        val noQuote = rows.count { state.observations[it.isin]?.unavailable == true }
        val title = if (rows.isEmpty()) "Keine offenen Nachlesefelder im gespeicherten Feldplan."
            else if (n == 0) "⚪ Ohne Kursanzeige: $noQuote"
            else "🟡 Neu einlesen: $n · ohne Kursanzeige insgesamt: $noQuote"
        return title + "\nListe: $at Zürich" +
            rows.joinToString("") { "\n" + describe(state, it, now) } +
            "\nLokaler Lesestand; keine Aussage zur aktuellen Kursfrische, Emittentenprüfung oder Handelsfreigabe."
    }

    private fun describe(state: ProductRereadPolicy.State, row: SelectiveDetailPlan.Entry, now: Long): String {
        val obs = state.observations[row.isin]
        val reason = ProductRereadPolicy.clockReason(obs, now)
        val fields = ProductRereadPolicy.pending(state, row)
        val mark = if (fields.isEmpty()) "⚪" else "🟡"
        return listOfNotNull("$mark ${row.isin}", reason,
            fields.takeIf { it.isNotEmpty() }?.joinToString(", ")).joinToString(" · ")
    }

    fun suggested(c: Context, batch: String, available: List<String>): List<String> =
        ProductRereadPolicy.suggestions(load(c), batch, available, System.currentTimeMillis())

    fun label(c: Context, batch: String, isin: String): String {
        val state = load(c) ?: return isin
        val now = System.currentTimeMillis()
        if (state.batch != batch || !ProductRereadPolicy.current(state, now)) return isin
        val row = ProductRereadPolicy.visible(state, now)?.firstOrNull { it.isin == isin } ?: return isin
        return describe(state, row, now)
    }
}
