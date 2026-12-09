package ch.bob.degirocompanion

import org.json.JSONObject

/** Optional configuration facts from the existing authenticated diagnostic ACK.
 * No scheduler, ledger, market, execution or order evidence is represented here. */
internal object OwnerCloudflareConfig {
    const val ACK_KEY = "ownerCloudflareConfig"
    const val MAX_BYTES = 1024
    private const val MAX_STORED_BYTES = 2048
    private val id = Regex("[a-f0-9]{32}")
    private val reasons = setOf("not-observed", "source-unavailable", "invalid-evidence",
        "source-stale", "source-future", "clock-changed")
    private val topKeys = setOf("schemaVersion", "source", "scope", "readOnly", "realOrders", "limits", "observation")
    private val observationKeys = setOf("state", "reason", "observedAt", "classicDispatchEnabled", "classicWriterBound")
    data class Observation(val state: String, val reason: String?, val observedAt: String?,
        val classicDispatchEnabled: Boolean?, val classicWriterBound: Boolean?)
    data class Evidence(val reportMaxAgeMs: Long, val observation: Observation)
    /** Private source/receipt anchors survive repeated ACKs; they are never displayed as source times. */
    data class Anchor(val sourceAtMs: Long, val clock: OwnerProductEvidence.Clock)
    data class Retired(val throughMs: Long, val reason: String)
    data class State(val evidence: Evidence?, val anchor: Anchor?, val unavailable: String? = null,
        val receiptId: String? = null, val retired: Retired? = null,
        val lastClock: OwnerProductEvidence.Clock? = null)

    private fun keys(value: JSONObject, expected: Set<String>) = value.keys().asSequence().toSet() == expected
    private fun integer(value: Any?): Long? = when (value) { is Int -> value.toLong(); is Long -> value; else -> null }
    private fun time(value: String?) = OwnerProductEvidence.timestampMillis(value)

    fun decode(value: Any?): Evidence? { return try {
        val root = value as? JSONObject ?: return null
        if (!keys(root, topKeys) || integer(root.opt("schemaVersion")) != 1L ||
            root.opt("source") != "cloudflare-source-state" || root.opt("scope") != "dispatcher-configuration" ||
            root.opt("readOnly") != true || root.opt("realOrders") != false) return null
        val limits = root.opt("limits") as? JSONObject ?: return null
        if (!keys(limits, setOf("reportMaxAgeMs"))) return null
        val maxAge = integer(limits.opt("reportMaxAgeMs"))?.takeIf { it in 1L..86400000L } ?: return null
        val observation = root.opt("observation") as? JSONObject ?: return null
        if (!keys(observation, observationKeys)) return null
        val original = observation.opt("observedAt")
        if (original !== JSONObject.NULL && (original !is String || time(original) == null)) return null
        val at = original as? String
        val state = observation.opt("state") as? String ?: return null
        val parsed = when (state) {
            "observed" -> {
                if (observation.opt("reason") !== JSONObject.NULL || at == null) return null
                Observation(state, null, at, observation.opt("classicDispatchEnabled") as? Boolean ?: return null,
                    observation.opt("classicWriterBound") as? Boolean ?: return null)
            }
            "unavailable" -> {
                val reason = observation.opt("reason") as? String ?: return null
                if (reason !in reasons || observation.opt("classicDispatchEnabled") !== JSONObject.NULL ||
                    observation.opt("classicWriterBound") !== JSONObject.NULL) return null
                Observation(state, reason, at, null, null)
            }
            else -> return null
        }
        Evidence(maxAge, parsed).takeIf { encode(it).toString().toByteArray(Charsets.UTF_8).size <= MAX_BYTES }
    } catch (_: Exception) { null } }

    fun encode(evidence: Evidence): JSONObject = JSONObject().put("schemaVersion", 1)
        .put("source", "cloudflare-source-state").put("scope", "dispatcher-configuration")
        .put("readOnly", true).put("realOrders", false)
        .put("limits", JSONObject().put("reportMaxAgeMs", evidence.reportMaxAgeMs))
        .put("observation", JSONObject().put("state", evidence.observation.state)
            .put("reason", evidence.observation.reason ?: JSONObject.NULL)
            .put("observedAt", evidence.observation.observedAt ?: JSONObject.NULL)
            .put("classicDispatchEnabled", evidence.observation.classicDispatchEnabled ?: JSONObject.NULL)
            .put("classicWriterBound", evidence.observation.classicWriterBound ?: JSONObject.NULL))

    /** Wrong/out-of-order ACKs do nothing. A valid ACK with absent/invalid metadata clears
     * configuration facts and limits; only bounded private anti-replay anchors may remain. */
    fun acknowledge(samePairing: Boolean, sentId: String, currentId: String?, receivedId: Any?,
                    ok: Any?, saved: Any?, value: Any?, clock: OwnerProductEvidence.Clock,
                    previous: State? = null): State? {
        if (!samePairing || !id.matches(sentId) || sentId != currentId || receivedId != sentId || ok != true || saved != true) return null
        val prior = previous?.let { advance(it, clock) }
        val evidence = decode(value) ?: run {
            val reason = if (value == null || value === JSONObject.NULL) "not-observed" else "invalid-evidence"
            val discarded = prior?.let { retire(it, reason) }
            return State(null, discarded?.anchor, reason, sentId, discarded?.retired, discarded?.lastClock)
        }
        val original = time(evidence.observation.observedAt)
        val sameAnchor = prior?.anchor?.takeIf { it.sourceAtMs == original }
        val anchor = if (original == null) prior?.anchor
            else sameAnchor ?: Anchor(original, clock)
        val lastClock = if (original == null || sameAnchor != null) prior?.lastClock else clock
        return advance(State(evidence, anchor, receiptId = sentId, retired = prior?.retired, lastClock = lastClock), clock)
    }

    private fun retire(state: State, reason: String): State {
        val source = time(state.evidence?.observation?.observedAt) ?: state.anchor?.sourceAtMs
        val previous = state.retired
        val retired = if (source != null && (previous == null || source > previous.throughMs)) Retired(source, reason) else previous
        return state.copy(unavailable = reason, retired = retired)
    }

    /** Inclusive source lifetime; a retired source cannot be revived by another receipt,
     * a process restart or a backwards wall clock. A genuinely newer observation may recover. */
    fun advance(state: State, now: OwnerProductEvidence.Clock): State {
        val evidence = state.evidence ?: return state
        if (state.unavailable != null) return state
        if (evidence.observation.state != "observed") return retire(state, evidence.observation.reason!!)
        val source = time(evidence.observation.observedAt) ?: return retire(state, "invalid-evidence")
        state.retired?.let { if (source <= it.throughMs) return state.copy(unavailable = it.reason) }
        val anchor = state.anchor ?: return retire(state, "clock-changed")
        val received = anchor.clock
        val latest = state.lastClock ?: received
        if (anchor.sourceAtMs != source || now.boot == null || received.boot == null || now.boot != received.boot ||
            now.process != received.process || !id.matches(now.process) || received.wallMs < 0 || received.elapsedMs < 0 ||
            latest.boot != received.boot || latest.process != received.process ||
            latest.wallMs < received.wallMs || latest.elapsedMs < received.elapsedMs ||
            now.elapsedMs < latest.elapsedMs || now.wallMs < latest.wallMs) return retire(state, "clock-changed")
        if (source > now.wallMs || source > received.wallMs) return retire(state, "source-future")
        val age = runCatching {
            maxOf(Math.subtractExact(now.wallMs, source), Math.addExact(Math.subtractExact(received.wallMs, source),
                Math.subtractExact(now.elapsedMs, received.elapsedMs)))
        }.getOrNull() ?: return retire(state, "clock-changed")
        return if (age > evidence.reportMaxAgeMs) retire(state, "source-stale") else state.copy(lastClock = now)
    }

    fun store(state: State): String = JSONObject()
        .put("evidence", state.evidence?.let { encode(it) } ?: JSONObject.NULL)
        .put("anchor", state.anchor?.let { anchor ->
            JSONObject().put("sourceAtMs", anchor.sourceAtMs).put("wallMs", anchor.clock.wallMs)
                .put("elapsedMs", anchor.clock.elapsedMs).put("boot", anchor.clock.boot ?: JSONObject.NULL)
                .put("process", anchor.clock.process)
        } ?: JSONObject.NULL)
        .put("unavailable", state.unavailable ?: JSONObject.NULL).put("receiptId", state.receiptId ?: JSONObject.NULL)
        .put("retired", state.retired?.let { JSONObject().put("throughMs", it.throughMs).put("reason", it.reason) } ?: JSONObject.NULL)
        .put("lastClock", state.lastClock?.let {
            JSONObject().put("wallMs", it.wallMs).put("elapsedMs", it.elapsedMs)
                .put("boot", it.boot ?: JSONObject.NULL).put("process", it.process)
        } ?: JSONObject.NULL)
        .toString()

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
        if (!keys(root, setOf("evidence", "anchor", "unavailable", "receiptId", "retired", "lastClock"))) return null
        val reason = root.opt("unavailable").let { if (it === JSONObject.NULL) null else it as? String ?: return null }
        if (reason != null && reason !in reasons) return null
        val receipt = root.opt("receiptId").let { if (it === JSONObject.NULL) null
            else (it as? String)?.takeIf { text -> id.matches(text) } ?: return null }
        val evidence = root.opt("evidence").let { if (it === JSONObject.NULL) null else decode(it) ?: return null }
        if ((evidence != null && receipt == null) || (evidence == null && reason == null)) return null
        val anchor = root.opt("anchor").let { value ->
            if (value === JSONObject.NULL) null else {
                val item = value as? JSONObject ?: return null
                if (!keys(item, setOf("sourceAtMs", "wallMs", "elapsedMs", "boot", "process"))) return null
                val source = integer(item.opt("sourceAtMs")) ?: return null
                val wall = integer(item.opt("wallMs"))?.takeIf { it >= 0 } ?: return null
                val elapsed = integer(item.opt("elapsedMs"))?.takeIf { it >= 0 } ?: return null
                val boot = item.opt("boot").let { if (it === JSONObject.NULL) null
                    else integer(it)?.takeIf { number -> number in 0L..Int.MAX_VALUE.toLong() }?.toInt() ?: return null }
                val process = (item.opt("process") as? String)?.takeIf { id.matches(it) } ?: return null
                Anchor(source, OwnerProductEvidence.Clock(wall, elapsed, boot, process))
            }
        }
        val retired = root.opt("retired").let { value ->
            if (value === JSONObject.NULL) null else {
                val item = value as? JSONObject ?: return null
                if (!keys(item, setOf("throughMs", "reason"))) return null
                val through = integer(item.opt("throughMs")) ?: return null
                val why = (item.opt("reason") as? String)?.takeIf { it in reasons } ?: return null
                Retired(through, why)
            }
        }
        val lastClock = root.opt("lastClock").let { value ->
            if (value === JSONObject.NULL) null else {
                val item = value as? JSONObject ?: return null
                if (!keys(item, setOf("wallMs", "elapsedMs", "boot", "process"))) return null
                val wall = integer(item.opt("wallMs"))?.takeIf { it >= 0 } ?: return null
                val elapsed = integer(item.opt("elapsedMs"))?.takeIf { it >= 0 } ?: return null
                val boot = item.opt("boot").let { if (it === JSONObject.NULL) null
                    else integer(it)?.takeIf { number -> number in 0L..Int.MAX_VALUE.toLong() }?.toInt() ?: return null }
                val process = (item.opt("process") as? String)?.takeIf { id.matches(it) } ?: return null
                OwnerProductEvidence.Clock(wall, elapsed, boot, process)
            }
        }
        State(evidence, anchor, reason, receipt, retired, lastClock)
    } catch (_: Exception) { null } }
}
