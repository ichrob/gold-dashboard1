package ch.bob.degirocompanion

/** One volatile owner task, continued only after the existing local login verifies Markets. No PIN is stored here. */
internal object WorkflowLoginHandoff {
    private var started = -1L
    private var action: (() -> Unit)? = null
    private var failure: ((String) -> Unit)? = null
    var generation = 0; private set
    fun pending(now: Long) = action != null && now >= started && now - started < 65_000L
    fun arm(now: Long, onFailure: ((String) -> Unit)? = null, next: () -> Unit) {
        check(action == null) { "Anmeldung läuft bereits." }
        generation++; started = now; action = next; failure = onFailure
    }
    fun complete(code: String, now: Long): (() -> Unit)? {
        val next = action.takeIf { pending(now) && code == "LOCAL_PIN_HOME_VISIBLE" }
        clear()
        return next
    }
    fun failureHandler(now: Long) = failure.takeIf { pending(now) }
    fun clear() { failure = null; generation++; started = -1L; action = null }
}
