package ch.bob.degirocompanion

/** Strictly local RESEARCH-ONLY recovery for an owner-started Gold list whose
 * enhanced server validation rejected exactly one of ten complete rows.
 * Only actual locally observed valid ISINs may be researched: Samsung's
 * virtualized list can expose fewer than the nine server-recognized rows.
 * This does not validate a list, price, venue, KO threshold or trade; it never
 * uploads this unconfirmed list as a signed broker source. */
internal object ProvisionalIsinReadPolicy {
    // The Nov 21 DEGIRO screenshots show TWO non-KO Gold factors:
    // BNP Faktor 15 and BNP Constant Leverage short. Preserve both
    // among the TEN original source rows for server verification.
    // Exclude them only from owner-started, research-only ISIN follow-up.
    private val excludedFactorIsins = setOf("DE000PU0D101", "DE000PK778A1")

    private fun activeLocalResearch(local: List<String>): List<String>? =
        local.filterNot { it in excludedFactorIsins }.takeIf { it.isNotEmpty() }

    fun candidates(
        local: List<String>,
        serverBatchMatches: Boolean,
        stage: String,
        error: String,
        enhanced: Boolean,
        recognized: Int,
        expected: Int,
        images: Int,
        conflicts: Int,
        phoneRecapture: Boolean = false
    ): List<String>? {
        val freshPhoneList=phoneRecapture && images==4 && local.size==10 && recognized in 1..9
        if(!serverBatchMatches || stage!="read-failed" || error!="ListVerificationError" ||
            (!(enhanced && recognized==9) && !freshPhoneList) || expected!=10 || images !in 3..4 ||
            conflicts!=0 || local.size !in 1..10 || local.distinct()!=local ||
            local.any { !SeriesEvidence.validIsin(it) }) return null
        return activeLocalResearch(local)
    }

    /** Memory exhaustion is not a validated broker list. After bounded server
     * polling, the owner may still inspect exactly ten ISINs actually observed
     * on this device in the same fresh session. No list/price/trade approval. */
    fun memoryCandidates(
        local: List<String>,
        currentBatch: String,
        receiptBatch: String,
        stage: String,
        error: String,
        images: Int,
        resumedSavedCapture: Boolean
    ): List<String>? {
        if (resumedSavedCapture || !currentBatch.matches(Regex("[a-f0-9]{32}")) ||
            receiptBatch != currentBatch ||
            !((stage == "read-failed" && error == "MemoryError") ||
              (stage == "waiting-memory" && error.isEmpty())) ||
            images !in 3..4 ||
            local.size != 10 || local.distinct().size != local.size ||
            local.any { !SeriesEvidence.validIsin(it) }) return null
        return activeLocalResearch(local)
    }
}
