package ch.bob.degirocompanion

/** Fixed, local-only diagnostic result. No action specification, arbitrary text or external target. */
internal object LocalWorkshopPolicy {
    const val INTERVAL_MS = 60_000L
    const val FORMAT = "BOB-LOKALTEST/1"
    enum class Check(val label: String) {
        BUILD("Build und Erstprüfung"),
        STATUS("Drei Werkzeugstatus gelesen"),
        SURFACE("Eigene Oberfläche vollständig"),
        CONTROLS("Feste Bedienelemente beschriftet"),
        FIXTURE_TEXT("Synthetisches Eingabefeld"),
        FIXTURE_CLICK("Synthetischer Listener"),
        FIXTURE_SEQUENCE("Synthetische Reihenfolge und Rücksetzung"),
        JOURNAL("Lokales Ereignisprotokoll lesbar"),
        REPORT_CODEC("Fester Ergebnisbericht (Roundtrip)"),
        POLICY("Intervall- und Wiederholungsregeln (synthetisch)")
    }
    enum class Reason { FIRST_VIEW, NEW_BUILD, PERIODIC, MANUAL }
    data class Result(val build: Long, val at: Long, val reason: Reason, val firstMask: Int,
                      val lastMask: Int, val attempts: Int) {
        val passedCount get() = Integer.bitCount(lastMask)
        val status get() = when {
            lastMask != ALL_MASK -> "FAIL"
            attempts == 2 -> "RECOVERED"
            else -> "PASS"
        }
        fun passed(check: Check) = lastMask and (1 shl check.ordinal) != 0
    }

    private val checks = Check.values()
    val ALL_MASK = (1 shl checks.size) - 1
    private fun validMask(mask: Int) = mask in 0..ALL_MASK
    fun mask(passed: Set<Check>) = passed.fold(0) { bits, check -> bits or (1 shl check.ordinal) }

    fun due(lastElapsed: Long?, nowElapsed: Long): Boolean =
        nowElapsed >= 0 && (lastElapsed == null ||
            (lastElapsed >= 0 && nowElapsed >= lastElapsed && nowElapsed - lastElapsed >= INTERVAL_MS))

    /** At most two captures. A recovered first failure remains visible. Exceptions fail closed. */
    fun run(build: Long, at: Long, reason: Reason, capture: () -> Set<Check>): Result {
        require(build > 0 && at > 0)
        fun sample(): Int = try { mask(capture()) } catch (_: Exception) { 0 }
        val first = sample()
        val last = if (first == ALL_MASK) first else sample()
        return Result(build, at, reason, first, last, if (first == ALL_MASK) 1 else 2)
    }

    fun encode(result: Result): String = listOf("1", result.build, result.at, result.reason.name,
        result.firstMask, result.lastMask, result.attempts).joinToString("|")

    fun decode(raw: String?): Result? {
        if (raw == null || raw.length !in 1..128) return null
        val parts = raw.split('|')
        if (parts.size != 7 || parts[0] != "1") return null
        val build = parts[1].toLongOrNull()?.takeIf { it > 0 } ?: return null
        val at = parts[2].toLongOrNull()?.takeIf { it > 0 } ?: return null
        val reason = Reason.values().firstOrNull { it.name == parts[3] } ?: return null
        val first = parts[4].toIntOrNull()?.takeIf(::validMask) ?: return null
        val last = parts[5].toIntOrNull()?.takeIf(::validMask) ?: return null
        val attempts = parts[6].toIntOrNull() ?: return null
        if ((attempts == 1 && (first != ALL_MASK || last != first)) ||
            (attempts == 2 && first == ALL_MASK) || attempts !in 1..2) return null
        val result = Result(build, at, reason, first, last, attempts)
        return result.takeIf { encode(it) == raw }
    }

    fun forBuild(result: Result?, currentBuild: Long?) =
        result?.takeIf { currentBuild != null && currentBuild > 0 && it.build == currentBuild }

    fun report(result: Result?, persisted: Boolean): String = buildString {
        appendLine(FORMAT + " · nur Bob-eigene Diagnose und synthetische Widgets")
        if (result == null) {
            appendLine("Status: NICHT NACHGEWIESEN")
            return@buildString
        }
        appendLine("Build: " + result.build)
        appendLine("Zeit (Unix-ms): " + result.at + " · Anlass: " + result.reason.name)
        appendLine("Ergebnis: " + result.status + " · " + result.passedCount + "/" + checks.size +
            " · Versuche: " + result.attempts + " · gespeichert: " + if (persisted) "ja" else "NEIN")
        for (check in checks) {
            val firstPassed = result.firstMask and (1 shl check.ordinal) != 0
            appendLine(check.label + ": " + (if (result.passed(check)) "PASS" else "FAIL") +
                if (!firstPassed && result.passed(check)) " (erholt nach Fehler)" else "")
        }
        appendLine("Kein Nachweis externer Eingabequellen oder fremder Apps.")
    }
}
