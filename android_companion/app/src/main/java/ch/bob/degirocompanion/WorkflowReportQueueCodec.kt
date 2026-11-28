package ch.bob.degirocompanion

import org.json.JSONArray
import org.json.JSONObject

/** Fixed technical state only. Never serialize the local task report itself. */
internal object WorkflowReportQueueCodec {
    fun envelope(value: WorkflowReportReceipt.Envelope) = JSONObject().apply {
        value.fields().forEach { (key, field) -> put(key, field ?: JSONObject.NULL) }
    }
    private fun decodeReport(value: JSONObject): WorkflowReportReceipt.Envelope {
        require(value.keys().asSequence().toSet() == setOf("schemaVersion","reportId","appVersionCode",
            "finishedAtMs","outcome","failureCode","clickAttempts","clicksAccepted","clicksRejected","confirmed","total"))
        require(value.get("schemaVersion") == 1)
        fun count(key: String): Int? = if (value.get(key) == JSONObject.NULL) null else
            (value.get(key) as? Int ?: error("Invalid technical count"))
        return WorkflowReportReceipt.Envelope(
            value.getString("reportId"), value.getInt("appVersionCode"), value.getLong("finishedAtMs"),
            WorkflowReportReceipt.Outcome.valueOf(value.getString("outcome")),
            WorkflowReportReceipt.Failure.valueOf(value.getString("failureCode")),
            WorkflowReportReceipt.Measurement(count("clickAttempts"), count("clicksAccepted"),
                count("clicksRejected"), count("confirmed"), count("total"))
        ).also { require(it.valid()) }
    }
    fun encode(state: WorkflowReportOutbox.State): String = JSONObject()
        .put("pending", JSONArray().apply {
            state.pending.forEach { item -> put(JSONObject().put("report", envelope(item.report))
                .put("attempts", item.attempts).put("nextAtMs", item.nextAtMs)) }
        }).put("received", JSONArray(state.received)).toString()
    fun decode(raw: String?): WorkflowReportOutbox.State {
        if (raw == null) return WorkflowReportOutbox.State()
        val value = JSONObject(raw)
        val pending = value.getJSONArray("pending")
        val received = value.getJSONArray("received")
        require(pending.length() <= WorkflowReportOutbox.CAPACITY && received.length() <= WorkflowReportOutbox.CAPACITY)
        val items = (0 until pending.length()).map { i ->
            val item = pending.getJSONObject(i)
            WorkflowReportOutbox.Pending(decodeReport(item.getJSONObject("report")),
                item.getInt("attempts"), item.getLong("nextAtMs")).also {
                    require(it.attempts in 0..WorkflowReportOutbox.MAX_ATTEMPTS && it.nextAtMs >= 0)
                }
        }
        val ids = (0 until received.length()).map { received.getString(it) }
        require(ids.all(WorkflowReportNotice::validId))
        val allIds = items.map { it.report.reportId } + ids
        require(allIds.size == allIds.distinct().size)
        return WorkflowReportOutbox.State(items, ids)
    }
}
