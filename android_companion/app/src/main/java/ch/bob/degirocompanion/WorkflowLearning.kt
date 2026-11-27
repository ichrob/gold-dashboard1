package ch.bob.degirocompanion

/** Compact version-local evidence. Classification is by requested action type, not click method. */
internal object WorkflowLearning {
    const val MAX_COUNT = 1000000
    enum class Kind(val label: String) {
        NAVIGATION("Navigation"), SYMBOL("Symbolauftrag"), INPUT("Eingabeauftrag"),
        OBSERVATION("Beobachtung"), COMBINED("Kombinierter Auftrag")
    }
    enum class Outcome { VERIFIED, FAILED, INTERRUPTED }
    data class Counts(val verified: Int = 0, val failed: Int = 0, val interrupted: Int = 0) {
        fun add(outcome: Outcome): Counts = when(outcome) {
            Outcome.VERIFIED -> copy(verified=(verified+1).coerceAtMost(MAX_COUNT))
            Outcome.FAILED -> copy(failed=(failed+1).coerceAtMost(MAX_COUNT))
            Outcome.INTERRUPTED -> copy(interrupted=(interrupted+1).coerceAtMost(MAX_COUNT))
        }
    }
    // Fixed vocabulary only: no task text, product identifiers or screen data.
    val failureCodes = setOf("PROTECTED_VIEW","CONNECTION_ERROR","TIMEOUT",
        "AMBIGUOUS_TARGET","ACTION_REJECTED","NO_LOCAL_PLAN","AI_UNCONFIRMED",
        "SCREEN_UNSTABLE","OTHER")
    fun failureCounts(previous: Map<String,Int>, outcome: Outcome, code: String): Map<String,Int> {
        val bounded = previous.filterKeys { it in failureCodes }
            .mapValues { it.value.coerceIn(0,MAX_COUNT) }
        if (outcome != Outcome.FAILED) return bounded
        val key = code.takeIf { it in failureCodes } ?: "OTHER"
        return bounded + (key to ((bounded[key] ?: 0) + 1).coerceAtMost(MAX_COUNT))
    }
    fun kind(steps: List<WorkflowStep>): Kind {
        if (steps.all { it.action == WorkflowAction.WAIT }) return Kind.OBSERVATION
        if (steps.size > 1) return Kind.COMBINED
        val step = steps.singleOrNull() ?: return Kind.COMBINED
        return when {
            step.action == WorkflowAction.WRITE -> Kind.INPUT
            step.target.startsWith("Symbol: ") -> Kind.SYMBOL
            else -> Kind.NAVIGATION
        }
    }
    fun outcome(verified: Boolean, confirmed: Int, total: Int, reason: String): Outcome =
        when {
            verified && total > 0 && confirmed == total -> Outcome.VERIFIED
            reason in setOf("USER_STOP","USER_INTERRUPTED","SCREEN_LOCKED","APP_CHANGED","SERVICE_INTERRUPTED") -> Outcome.INTERRUPTED
            else -> Outcome.FAILED
        }
}
