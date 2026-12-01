package ch.bob.degirocompanion

import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

/** Display the recorded end/status time in the current device timezone.
 * Never substitute the current time for an absent or invalid historical value.
 */
internal object WorkflowErrorTime {
    private val format = DateTimeFormatter.ofPattern("dd.MM.yyyy · HH:mm:ss", Locale.GERMAN)
    private const val UNKNOWN = "Zeit unbekannt"
    fun stamp(at: Long, zone: ZoneId = ZoneId.systemDefault()): String =
        if (at <= 0) UNKNOWN else runCatching { format.withZone(zone).format(Instant.ofEpochMilli(at)) }.getOrDefault(UNKNOWN)

    fun stampIso(at: String, zone: ZoneId = ZoneId.systemDefault()): String =
        runCatching { stamp(Instant.parse(at).toEpochMilli(), zone) }.getOrDefault(UNKNOWN)

    fun entry(at: Long, app: String, reason: String, version: Int, zone: ZoneId = ZoneId.systemDefault()): String =
        stamp(at, zone) + "\n" + app + " · " + reason + if (version > 0) " · V$version" else ""
}
