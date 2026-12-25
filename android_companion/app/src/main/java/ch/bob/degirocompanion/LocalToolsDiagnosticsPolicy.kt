package ch.bob.degirocompanion

/** Pure, bounded diagnostics for the fixed Bob tools screen. */
internal object LocalToolsDiagnosticsPolicy {
    const val MAX_VIEWS = 256
    const val MAX_DEPTH = 16
    const val MAX_EVENTS = 24
    const val POLL_MS = 15_000L

    enum class ToolState(val display: String, val complete: Boolean) {
        MISSING("Nicht installiert", true),
        ENABLED("Installiert · Bedienungshilfe aktiviert", true),
        DISABLED("Installiert · keine aktivierte Bedienungshilfe erkannt", true),
        INSTALL_UNKNOWN("Installationsstatus unbekannt", false),
        SERVICE_UNKNOWN("Installiert · Bedienungshilfe unbekannt", false)
    }

    enum class SurfaceState { PENDING, OK, INCOMPLETE }

    enum class Event {
        BUILD_FIRST_CHECK, BUILD_UPDATED_CHECK, BUILD_CHECK_UNCERTAIN, BUILD_CHECK_RECOVERED,
        STATUS_CHANGED, SURFACE_OK, SURFACE_INCOMPLETE, PROBE_RECEIVED,
        TOOL_OPEN_FAILED, HANDOFF_FAILED, REPORT_FAILED
    }

    data class Receipt(val at: Long, val build: Long, val event: Event)

    fun toolState(installed: Boolean?, enabled: Boolean?): ToolState = when (installed) {
        null -> ToolState.INSTALL_UNKNOWN
        false -> ToolState.MISSING
        true -> when (enabled) {
            true -> ToolState.ENABLED
            false -> ToolState.DISABLED
            null -> ToolState.SERVICE_UNKNOWN
        }
    }

    fun needsBuildCheck(current: Long?, checked: Long, complete: Boolean = true): Boolean =
        current != null && current > 0 && (checked != current || !complete)

    fun surfaceState(attached: Boolean, truncated: Boolean, markers: List<Int>, probeDeclared: Boolean,
                     expectedActions: Int, validActions: Int, clickable: Int, unlabelled: Int): SurfaceState {
        if (!attached) return SurfaceState.PENDING
        return if (!truncated && markers.isNotEmpty() &&
            markers.all { it == 1 } && probeDeclared && expectedActions > 0 &&
            validActions == expectedActions && clickable == expectedActions && unlabelled == 0) SurfaceState.OK
        else SurfaceState.INCOMPLETE
    }

    fun decodeJournal(raw: String): List<Receipt> =
        raw.takeLast(4096).lineSequence().mapNotNull { line ->
            val parts = line.split('|')
            if (parts.size != 3) return@mapNotNull null
            val time = parts[0].toLongOrNull()?.takeIf { it > 0 } ?: return@mapNotNull null
            val build = parts[1].toLongOrNull()?.takeIf { it > 0 } ?: return@mapNotNull null
            val event = Event.values().firstOrNull { it.name == parts[2] } ?: return@mapNotNull null
            Receipt(time, build, event)
        }.toList().takeLast(MAX_EVENTS)

    fun appendJournal(raw: String, receipt: Receipt): String =
        (decodeJournal(raw) + receipt).filter { it.at > 0 && it.build > 0 }
            .takeLast(MAX_EVENTS).joinToString("\n") { it.at.toString() + "|" + it.build + "|" + it.event.name }
}
