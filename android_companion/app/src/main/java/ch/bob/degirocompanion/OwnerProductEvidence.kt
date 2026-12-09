package ch.bob.degirocompanion

import org.json.JSONArray
import org.json.JSONObject
import java.time.LocalDateTime
import java.time.ZoneOffset

/** Bounded, anonymous evidence from an already authenticated diagnostic receipt.
 * Neither the wire data nor the local clock anchors authorize a product or action. */
internal object OwnerProductEvidence {
    const val ACK_KEY = "ownerProductEvidence"
    const val MAX_BYTES = 3072
    private const val MAX_STORED_BYTES = 4096
    private val id = Regex("[a-f0-9]{32}")
    private val topKeys = setOf("schemaVersion", "source", "readOnly", "tradeApproved", "limits", "observation")
    private val limitKeys = setOf("quoteMaxAgeMs", "barrierMaxAgeMs", "reportMaxAgeMs")
    private val observationKeys = setOf("state", "reason", "auditAt", "listAt", "total", "blocked", "codes")
    val codes = setOf("identity", "list-identity", "direction", "underlying", "currency", "factor",
        "future", "venue", "terminated", "source-status-conflict", "quote", "quote-time", "leverage",
        "leverage-time", "ko", "ko-time", "strike", "ratio", "maturity", "market-closed", "market-status")
    private val serverReasons = setOf("not-observed", "audit-unavailable", "generation-mismatch",
        "generation-changed", "invalid-evidence", "source-stale", "source-future")
    private val localReasons = setOf("not-received", "invalid-evidence", "source-stale", "source-future", "local-time-unavailable")
    private val timestamp = Regex("([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\\.([0-9]{1,9}))?(Z|[+-][0-9]{2}:[0-9]{2})")

    data class Limits(val quoteMaxAgeMs: Long, val barrierMaxAgeMs: Long, val reportMaxAgeMs: Long)
    data class Count(val code: String, val count: Int)
    data class Observation(val state: String, val reason: String?, val auditAt: String?, val listAt: String?,
                           val total: Int?, val blocked: Int?, val codes: List<Count>)
    data class Evidence(val limits: Limits, val observation: Observation)
    /** Private aging support only. These values must never be displayed as source timestamps. */
    data class Clock(val wallMs: Long, val elapsedMs: Long, val boot: Int?, val process: String)
    data class State(val evidence: Evidence?, val received: Clock?, val unavailable: String? = null, val receiptId: String? = null)

    private fun keys(value: JSONObject, expected: Set<String>) = value.keys().asSequence().toSet() == expected
    private fun integer(value: Any?): Long? = when (value) { is Int -> value.toLong(); is Long -> value; else -> null }

    /** RFC-3339 with seconds and a zone, bounded before parsing; retain the original wire string.
     * Millisecond comparisons need no rounding of the stored original fractional seconds. */
    fun timestampMillis(value: String?): Long? {
        if (value == null || value.length > 40 || value.any { it.code > 127 }) return null
        val match = timestamp.matchEntire(value) ?: return null
        return runCatching {
            val g = match.groupValues
            val year = g[1].toInt(); require(year in 1..9999)
            val fraction = g[7].take(9).padEnd(9, '0').toInt()
            val local = LocalDateTime.of(year, g[2].toInt(), g[3].toInt(), g[4].toInt(), g[5].toInt(), g[6].toInt(), fraction)
            val zone = g[8]
            val offset = if (zone.equals("z", true)) 0 else {
                val hour = zone.substring(1, 3).toInt(); val minute = zone.substring(4, 6).toInt()
                require(hour in 0..23 && minute in 0..59)
                (hour * 60 + minute) * if (zone[0] == '-') -1 else 1
            }
            local.toInstant(ZoneOffset.UTC).toEpochMilli() - offset * 60000L
        }.getOrNull()
    }

    fun decode(value: Any?): Evidence? { return try {
        val root = value as? JSONObject ?: return null
        if (!keys(root, topKeys) || integer(root.opt("schemaVersion")) != 1L ||
            root.opt("source") != "degiro-product-audit" || root.opt("readOnly") != true ||
            root.opt("tradeApproved") != false) return null
        val limits = root.opt("limits") as? JSONObject ?: return null
        if (!keys(limits, limitKeys)) return null
        fun limit(key: String) = integer(limits.opt(key))?.takeIf { it in 1..86400000L }
        val bounds = Limits(limit("quoteMaxAgeMs") ?: return null, limit("barrierMaxAgeMs") ?: return null,
            limit("reportMaxAgeMs") ?: return null)
        val observation = root.opt("observation") as? JSONObject ?: return null
        if (!keys(observation, observationKeys)) return null
        for (key in listOf("auditAt", "listAt")) {
            val at = observation.opt(key)
            if (at !== JSONObject.NULL && (at !is String || timestampMillis(at) == null)) return null
        }
        val audit = observation.opt("auditAt") as? String
        val list = observation.opt("listAt") as? String
        val counts = observation.opt("codes") as? JSONArray ?: return null
        if (counts.length() > codes.size) return null
        val state = observation.opt("state") as? String ?: return null
        val parsed: Observation
        if (state == "unavailable") {
            val reason = observation.opt("reason") as? String ?: return null
            if (reason !in serverReasons || observation.opt("total") !== JSONObject.NULL ||
                observation.opt("blocked") !== JSONObject.NULL || counts.length() != 0) return null
            parsed = Observation(state, reason, audit, list, null, null, emptyList())
        } else if (state == "observed") {
            if (observation.opt("reason") !== JSONObject.NULL || audit == null || list == null) return null
            val total = integer(observation.opt("total"))?.takeIf { it in 1L..12L }?.toInt() ?: return null
            val blocked = integer(observation.opt("blocked"))?.takeIf { it in 0L..total.toLong() }?.toInt() ?: return null
            val reasons = mutableListOf<Count>()
            val seen = mutableSetOf<String>()
            for (i in 0 until counts.length()) {
                val item = counts.opt(i) as? JSONObject ?: return null
                if (!keys(item, setOf("code", "count"))) return null
                val code = item.opt("code") as? String ?: return null
                val count = integer(item.opt("count"))?.takeIf { it in 1L..blocked.toLong() }?.toInt() ?: return null
                if (code !in codes || !seen.add(code)) return null
                reasons.add(Count(code, count))
            }
            if ((blocked == 0) != reasons.isEmpty() || (blocked > 0 && reasons.sumOf { it.count } < blocked)) return null
            parsed = Observation(state, null, audit, list, total, blocked, reasons.sortedBy { it.code })
        } else return null
        Evidence(bounds, parsed).takeIf { encode(it).toString().toByteArray(Charsets.UTF_8).size <= MAX_BYTES }
    } catch (_: Exception) { null } }

    fun encode(value: Evidence): JSONObject {
        val observation = value.observation
        return JSONObject().put("schemaVersion", 1).put("source", "degiro-product-audit")
            .put("readOnly", true).put("tradeApproved", false)
            .put("limits", JSONObject().put("quoteMaxAgeMs", value.limits.quoteMaxAgeMs)
                .put("barrierMaxAgeMs", value.limits.barrierMaxAgeMs).put("reportMaxAgeMs", value.limits.reportMaxAgeMs))
            .put("observation", JSONObject().put("state", observation.state)
                .put("reason", observation.reason ?: JSONObject.NULL).put("auditAt", observation.auditAt ?: JSONObject.NULL)
                .put("listAt", observation.listAt ?: JSONObject.NULL).put("total", observation.total ?: JSONObject.NULL)
                .put("blocked", observation.blocked ?: JSONObject.NULL)
                .put("codes", JSONArray().also { array -> observation.codes.forEach {
                    array.put(JSONObject().put("code", it.code).put("count", it.count))
                } }))
    }

    /** null means ignore the entire projection. A matching receipt with missing/invalid evidence
     * instead produces an explicit empty state, replacing any earlier projection and its limits. */
    fun acknowledge(samePairing: Boolean, sentId: String, currentId: String?, receivedId: Any?,
                    ok: Any?, saved: Any?, value: Any?, clock: Clock): State? {
        if (!samePairing || !id.matches(sentId) || sentId != currentId || receivedId != sentId || ok != true || saved != true) return null
        val evidence = decode(value) ?: return State(null, null,
            if (value == null || value === JSONObject.NULL) "not-received" else "invalid-evidence")
        return advance(State(evidence, clock, receiptId = sentId), clock)
    }

    /** Pure, irreversible aging transition. The caller retains this state in process memory;
     * restoring it in another process/boot is explicitly unavailable, while limits remain known. */
    fun advance(state: State, now: Clock): State {
        val evidence = state.evidence ?: return state
        if (state.unavailable != null || evidence.observation.state != "observed") return state
        val original = evidence.observation
        val received = state.received ?: return state.copy(unavailable = "local-time-unavailable")
        if (now.boot == null || received.boot == null || now.boot != received.boot || now.process != received.process ||
            !id.matches(now.process) || received.wallMs < 0 || received.elapsedMs < 0 ||
            now.elapsedMs < received.elapsedMs || now.wallMs < received.wallMs) return state.copy(unavailable = "local-time-unavailable")
        val audit = timestampMillis(original.auditAt) ?: return state.copy(unavailable = "invalid-evidence")
        val list = timestampMillis(original.listAt) ?: return state.copy(unavailable = "invalid-evidence")
        if (audit > now.wallMs || list > now.wallMs || audit > received.wallMs || list > received.wallMs)
            return state.copy(unavailable = "source-future")
        val age = runCatching {
            maxOf(Math.subtractExact(now.wallMs, audit), Math.addExact(Math.subtractExact(received.wallMs, audit),
                Math.subtractExact(now.elapsedMs, received.elapsedMs)))
        }.getOrNull() ?: return state.copy(unavailable = "local-time-unavailable")
        return if (age > evidence.limits.reportMaxAgeMs) state.copy(unavailable = "source-stale") else state
    }

    fun store(state: State): String = JSONObject().put("evidence", state.evidence?.let { encode(it) } ?: JSONObject.NULL)
        .put("received", state.received?.let {
            JSONObject().put("wallMs", it.wallMs).put("elapsedMs", it.elapsedMs).put("boot", it.boot ?: JSONObject.NULL).put("process", it.process)
        } ?: JSONObject.NULL).put("unavailable", state.unavailable ?: JSONObject.NULL)
        .put("receiptId", state.receiptId ?: JSONObject.NULL).toString()

    /** The canonical local shape has depth five. Reject corrupt deep JSON before Android's decoder. */
    private fun boundedNesting(raw: String): Boolean {
        var depth = 0; var quoted = false; var escaped = false
        for (char in raw) {
            if (quoted) {
                if (escaped) escaped = false else if (char == '\\') escaped = true else if (char == '"') quoted = false
            } else when (char) {
                '"' -> quoted = true
                '{', '[' -> { depth++; if (depth > 8) return false }
                '}', ']' -> { depth--; if (depth < 0) return false }
            }
        }
        return depth == 0 && !quoted
    }

    fun restore(raw: String?): State? { return try {
        if (raw == null || raw.toByteArray(Charsets.UTF_8).size > MAX_STORED_BYTES || !boundedNesting(raw)) return null
        val root = JSONObject(raw)
        if (!keys(root, setOf("evidence", "received", "unavailable", "receiptId"))) return null
        val reason = root.opt("unavailable").let { if (it === JSONObject.NULL) null else it as? String ?: return null }
        if (reason != null && reason !in localReasons) return null
        if (root.opt("evidence") === JSONObject.NULL) {
            if (root.opt("received") !== JSONObject.NULL || root.opt("receiptId") !== JSONObject.NULL || reason == null) return null
            State(null, null, reason)
        } else {
            val evidence = decode(root.opt("evidence")) ?: return null
            val received = root.opt("received") as? JSONObject ?: return null
            if (!keys(received, setOf("wallMs", "elapsedMs", "boot", "process"))) return null
            val wall = integer(received.opt("wallMs"))?.takeIf { it >= 0 } ?: return null
            val elapsed = integer(received.opt("elapsedMs"))?.takeIf { it >= 0 } ?: return null
            val boot = received.opt("boot").let { if (it === JSONObject.NULL) null
                else integer(it)?.takeIf { number -> number in 0L..Int.MAX_VALUE.toLong() }?.toInt() ?: return null }
            val process = (received.opt("process") as? String)?.takeIf { id.matches(it) } ?: return null
            val receiptId = (root.opt("receiptId") as? String)?.takeIf { id.matches(it) } ?: return null
            State(evidence, Clock(wall, elapsed, boot, process), reason, receiptId)
        }
    } catch (_: Exception) { null } }
}
