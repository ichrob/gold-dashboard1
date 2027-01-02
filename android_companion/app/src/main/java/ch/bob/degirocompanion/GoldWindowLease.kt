package ch.bob.degirocompanion

/** Memory only. A keyboard may own the active root after a local search.
 * Never substitute a background app, another session or a guessed window. */
internal class GoldWindowLease {
    private var ticket = ""
    private var window = -1
    private var missingSince = -1L
    private var notified = false
    var failure = ""
        private set

    fun reset() {
        ticket = ""
        window = -1
        missingSince = -1L
        notified = false
        failure = ""
    }

    fun anchor(session: String, id: Int) {
        if (session.isBlank() || id < 0) return reset()
        ticket = session
        window = id
    }

    fun candidate(session: String): Int? =
        window.takeIf { it >= 0 && ticket.isNotBlank() && session == ticket }

    fun usable(id: Int) {
        if (window != id) { ticket = ""; window = -1 }
        missingSince = -1L
        failure = ""
    }

    fun unavailable(now: Long, otherApp: Boolean): Boolean {
        if (otherApp) { ticket = ""; window = -1 }
        failure = if (otherApp) "LIST_CAPTURE_WINDOW_CHANGED" else "SEARCH_TREE_EMPTY"
        if (missingSince < 0 || now < missingSince) missingSince = now
        if (notified || now - missingSince < 6000L) return false
        notified = true
        return true
    }

    fun accepts(session: String, id: Int, focused: Boolean, keyboardAbove: Boolean,
                obstruction: Boolean): Boolean =
        candidate(session) == id && focused && keyboardAbove && !obstruction
}
