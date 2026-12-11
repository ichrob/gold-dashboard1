package ch.bob.degirocompanion

import java.time.Instant
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.ResolverStyle

/** Display-only projection of an already authenticated detail plan.
 * No market prices, broker credentials, new polling or order permissions.
 * A locally observed field is not an independently verified original.
 */
internal object ProductRereadPolicy {
    private const val WINDOW = 14L * 3600000 // android_list.detail_plan, local hint only
    private val quote = setOf("Geld", "Brief", "Anzeigezeit")
    private val zone = ZoneId.of("Europe/Zurich")
    private val format = DateTimeFormatter.ofPattern("dd/MM/uuuu HH:mm", java.util.Locale.ROOT)
        .withResolverStyle(ResolverStyle.STRICT)

    data class Observation(val captured: Long, val displayed: Long?, val unavailable: Boolean)
    data class State(val batch: String, val capturedAt: Long,
                     val entries: List<SelectiveDetailPlan.Entry>?,
                     val observations: Map<String, Observation> = emptyMap(),
                     val verifiedRefresh: Set<String> = emptySet())

    fun valid(state: State): Boolean =
        state.batch.matches(Regex("[a-f0-9]{32}")) && state.capturedAt > 0 &&
            (state.entries.orEmpty().map { it.isin } + state.observations.keys + state.verifiedRefresh).distinct().size <= 10 &&
            state.verifiedRefresh.all { SeriesEvidence.validIsin(it) } &&
            state.observations.all { (id, o) -> SeriesEvidence.validIsin(id) &&
                o.captured >= state.capturedAt && (o.displayed == null || o.displayed in 1L..o.captured) } &&
            (state.entries == null ||
                SelectiveDetailPlan.validate(state.entries, state.entries.map { it.isin }) != null)

    fun current(state: State, now: Long): Boolean =
        valid(state) && now >= state.capturedAt && now - state.capturedAt <= 86400000L

    fun accept(previous: State?, incoming: State, now: Long = System.currentTimeMillis()): State? {
        if (!current(incoming, now)) return previous
        if (previous != null && previous.capturedAt <= now) {
            if (previous.batch == incoming.batch) {
                if (previous.capturedAt != incoming.capturedAt || previous.entries != null) return previous
            } else if (previous.capturedAt >= incoming.capturedAt) return previous
        }
        return incoming
    }

    /** Only update the requested fields of the same authenticated list.
     * A failed or partial read must not clear another field or another ISIN.
     */
    fun afterRead(state: State, batch: String, isin: String, attempted: Set<String>,
                  missing: Set<String>, observed: Boolean): State {
        val rows = state.entries ?: return state
        if (!valid(state) || batch != state.batch || !SeriesEvidence.validIsin(isin) ||
            attempted.isEmpty() || !SelectiveDetailPlan.fields.containsAll(attempted) ||
            !attempted.containsAll(missing)) return state
        val old = rows.firstOrNull { it.isin == isin }
        val prior = old?.missingFields.orEmpty().toSet()
        val remaining = if (observed) (prior - attempted) + missing else prior + attempted
        val replacement = SelectiveDetailPlan.Entry(isin, remaining.sorted())
        val updated = if (old == null) {
            if (remaining.isEmpty()) rows else rows + replacement
        } else rows.mapNotNull {
            if (it.isin != isin) it else replacement.takeIf { remaining.isNotEmpty() }
        }
        val candidate = state.copy(entries = updated)
        return if (valid(candidate)) candidate else state
    }

    // Server checks selection against non-excluded members of the authenticated
    // ten-product list and omits confirmed terminal products in refresh_plan.
    fun confirmRefresh(state: State, batch: String, selected: List<String>, now: Long): State {
        if (!current(state, now) || state.batch != batch || state.entries == null ||
            selected.size !in 1..3 || selected.distinct() != selected) return state
        return state.copy(verifiedRefresh = state.verifiedRefresh + selected).takeIf(::valid) ?: state
    }

    // Compare the broker's displayed minute in local Swiss time as a plausibility
    // check only. Neither capture nor upload time can replace a missing clock.
    private fun displayTime(raw: String?, captured: Long): Long? = runCatching {
        val local = LocalDateTime.parse(raw?.trim()?.replace(Regex("\\s+"), " ") ?: return null, format)
        val offset = zone.rules.getValidOffsets(local).singleOrNull() ?: return null
        local.toInstant(offset).toEpochMilli().takeIf { it in 1L..captured }
    }.getOrNull()

    fun recorded(state: State, batch: String, isin: String, attempted: Set<String>,
                 missing: Set<String>, draft: String, now: Long): State {
        if (!current(state, now) || state.batch != batch || state.entries == null ||
            attempted.isEmpty() || !SelectiveDetailPlan.fields.containsAll(attempted) ||
            !attempted.containsAll(missing) || !SeriesEvidence.validIsin(isin)) return state
        val prior = state.observations[isin]
        if (state.entries.none { it.isin == isin } && prior == null && isin !in state.verifiedRefresh) return state
        val lines = draft.lines()
        fun value(prefix: String) = lines.filter { it.startsWith(prefix) }.singleOrNull()
            ?.removePrefix(prefix)?.trim()?.takeIf { it.isNotEmpty() }
        if (value("ISIN: ") != isin) return state
        val read = runCatching { Instant.parse(value("Erfasst: ") ?: return state).toEpochMilli() }
            .getOrNull() ?: return state
        if (read !in state.capturedAt..now || (prior != null && read <= prior.captured)) return state
        fun field(name: String) = value("$name (Anzeige ungeprüft): ")
        val absent = attempted.filterTo(mutableSetOf()) { it in missing || field(it) == null }
        if (attempted.none { it in quote }) return afterRead(state, batch, isin, attempted, absent, true)
        // Keep previously expired or unavailable sides open unless the new frame
        // contains them. Updating the clock alone must never renew an old pair.
        val previous = state.copy(entries = visible(state, read))
        val time = if ("Anzeigezeit" in missing) null else displayTime(field("Anzeigezeit"), read)
        val pair = listOf("Geld", "Brief").all { field(it) != null && it !in missing }
        if ("Anzeigezeit" in attempted && time == null) absent.add("Anzeigezeit")
        val changed = afterRead(previous, batch, isin, attempted, absent, true)
        val unavailable = field("Geld") == null && field("Brief") == null &&
            field("Kursstatus")?.let { it == "Geld/Brief nicht angezeigt" ||
                it.startsWith("Ansicht zeigt 'No data available'") } == true
        // A newer display alone or a single side never extends the previous pair.
        // Keep its expiry independent from the most recent capture/replay guard.
        val pairAt = if (pair) time else prior?.displayed
        val result = changed.copy(observations = state.observations +
            (isin to Observation(read, pairAt, unavailable || (!pair && prior?.unavailable == true))))
        return if (valid(result)) result else state
    }

    fun clockReason(o: Observation?, now: Long): String? = when {
        o == null -> null
        o.unavailable -> "kein Geld/Brief angezeigt"
        o.captured > now || o.displayed == null -> "Anzeigezeit fehlt oder ist unplausibel"
        now - o.displayed > WINDOW -> "Kursbeobachtung älter als 14 Stunden"
        else -> null
    }

    fun visible(state: State, now: Long): List<SelectiveDetailPlan.Entry>? {
        val rows = state.entries?.associateTo(linkedMapOf()) { it.isin to it.missingFields } ?: return null
        for ((isin, obs) in state.observations) {
            if (clockReason(obs, now) != null) {
                val fields = if (obs.unavailable || (obs.displayed != null && now - obs.displayed > WINDOW))
                    quote else setOf("Anzeigezeit")
                rows[isin] = (rows[isin].orEmpty() + fields).distinct()
            }
        }
        return rows.map { SelectiveDetailPlan.Entry(it.key, it.value) }
    }

    /** A missing display explains only the quote fields. Keep independent
     * terms visible until each is observed in the confirmed read plan. */
    fun pending(state: State, row: SelectiveDetailPlan.Entry): List<String> =
        if (state.observations[row.isin]?.unavailable == true) row.missingFields.filterNot { it in quote }
        else row.missingFields

    fun suggestions(state: State?, batch: String, available: List<String>, now: Long): List<String> {
        if (state == null || state.batch != batch || !current(state, now)) return emptyList()
        return visible(state, now).orEmpty()
            .filter { it.isin in available && pending(state, it).isNotEmpty() }
            .map { it.isin }.distinct().take(3)
    }
}
