package ch.bob.degirocompanion

/**
 * Volatile, explicit one-start bridge between a locally authorized DEGIRO PIN
 * attempt and the existing bounded Gold product reader. Never stores a PIN,
 * account values, screen text, or authorization across process restarts.
 */
internal object LoginToReadHandoff {
    private const val MAX_MILLIS = 65_000L
    private var armedAt = -1L
    var searchQuery: String? = null; private set
    var sessionOnly = false; private set
    // The owner can explicitly choose the entry-only readiness after one
    // verified on-device DEGIRO PIN handoff; no general reader escalation.
    var entryReadOnly = false; private set
    var resumeAfterOwnerUnlock = false; private set
    data class DetailRefresh(val batch: String, val listAt: String, val entries: List<SelectiveDetailPlan.Entry>, val formDraft:StopLossPrefillDraft?=null)
    var detailRefresh: DetailRefresh? = null; private set
    var freshGold = false; private set
    var generation = 0; private set
    fun arm(now: Long, query: String? = null, sessionOnly: Boolean = false,
            freshGold: Boolean = false, detailRefresh: DetailRefresh? = null,
            entryReadOnly: Boolean = false, resumeAfterOwnerUnlock: Boolean = false) {
        require(!resumeAfterOwnerUnlock || entryReadOnly)
        require(!entryReadOnly || (sessionOnly && query == null &&
                !freshGold && detailRefresh == null))
        require(detailRefresh==null || (!freshGold && !sessionOnly && query==null))
        if(detailRefresh!=null) require(detailRefresh.entries.size in 1..3 && detailRefresh.batch.matches(Regex("[a-f0-9]{32}")) &&
            SelectiveDetailPlan.validate(detailRefresh.entries,detailRefresh.entries.map { it.isin })!=null)
        require(!freshGold || (!sessionOnly && query == null))
        require(!sessionOnly || query == null)
        require(query == null || DegiroGoal.acceptsQuery(query))
        check(armedAt < 0L) { "Anmeldung läuft bereits." }
        this.detailRefresh = detailRefresh
        this.freshGold = freshGold
        generation++; searchQuery = query; this.sessionOnly = sessionOnly
        this.entryReadOnly = entryReadOnly
        this.resumeAfterOwnerUnlock = resumeAfterOwnerUnlock
        armedAt = now
    }
    fun pending(now: Long): Boolean = armedAt >= 0L && now >= armedAt && now - armedAt < MAX_MILLIS
    /** Success means a trusted, stable DEGIRO Markets screen was observed. */
    fun consume(code: String, now: Long): Boolean {
        val allowed = pending(now) && code == "LOCAL_PIN_HOME_VISIBLE" && ownerTicket == null
        clear()
        return allowed
    }
    var observeOwnerLogin: ((Int) -> Unit)? = null
    var ownerStatus = ""
    private var ownerTicket: Int? = null
    fun armOwner(now: Long): Int {
        if(ownerTicket != null && !pending(now)) clear()
        arm(now, freshGold = true)
        ownerTicket = generation
        ownerStatus = "Bitte innerhalb von 60 Sekunden selbst anmelden und Märkte öffnen."
        return generation
    }
    fun ownerPending(ticket:Int, now:Long) = ownerTicket == ticket && ticket == generation &&
        pending(now) && now - armedAt < 60_000L && freshGold
    fun finishOwner(ticket:Int, now:Long, verified:Boolean):Boolean {
        if (ownerTicket != ticket || generation != ticket) return false
        val accepted = verified && ownerPending(ticket, now)
        clear()
        ownerStatus = if(accepted) "Marktseite erkannt. Goldsuche angefordert."
            else "Marktseite nicht bestätigt. Goldsuche nicht gestartet."
        return accepted
    }
    fun clear() {
        ownerTicket=null
        ownerStatus=""
        detailRefresh=null;generation++;searchQuery=null;sessionOnly=false
        entryReadOnly=false;resumeAfterOwnerUnlock=false
        freshGold=false;armedAt=-1L
    }
}
