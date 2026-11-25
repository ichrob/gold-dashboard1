package ch.bob.degirocompanion

/** Local counters only: no package names, screen text, ISINs or account values. */
internal object ProductReadDiagnostics {
    enum class Outcome { UNLOCK_TEST_ARMED, UNLOCK_TEST_WAITING, UNLOCK_TEST_CONFIRMED, UNLOCK_TEST_EXPIRED, FINAL_BACK_SENT, FINAL_SCREEN_BOB, FINAL_SCREEN_GOLD_LIST, FINAL_SCREEN_DEGIRO_OTHER, FINAL_SCREEN_UNKNOWN, FINAL_BACK_REJECTED, FINAL_BACK_BLOCKED, FINAL_BACK_BLOCK_READ, FINAL_BACK_BLOCK_SESSION, FINAL_BACK_BLOCK_DEVICE, FINAL_BACK_BLOCK_FOREGROUND, FINAL_BACK_BLOCK_WINDOW, FINAL_BACK_BLOCK_IDENTITY, FINAL_BACK_BLOCK_SURFACE, FINAL_STATUS_REQUESTED, FINAL_STATUS_FAILED, RETURN_BEGIN_REJECTED, RETURN_TIMEOUT, RETURN_PROTECTED, RETURN_WINDOW, RETURN_INPUT, RETURN_IDENTITY, DETAIL_SG_TITLE_VISIBLE, DETAIL_SG_LV_LABEL_VISIBLE, DETAIL_SG_LV_PARSED, DETAIL_SG_LV_UNPARSED, DETAIL_TARGET_ISIN_VISIBLE, DETAIL_NUMERIC_LABEL, DETAIL_NUMERIC_COMPOSITE, DETAIL_SYMBOL_PROBE_READY, DETAIL_LAUNCHER_READABLE, RESULT_IDENTITY_PRESENT, RESULT_NAME_PRESENT, RESULT_TARGET_MISSING, NAVIGATION_CACHE_CLEARED, NAVIGATION_CACHE_FAILED, DETAIL_HEADER_SCROLL_SENT, LIST_RETURN_SCROLL_SENT, POST_LIST_SEARCH_TAP_SENT, POST_LIST_SEARCH_TAP_REJECTED, POST_LIST_SEARCH_FOCUS_SENT, POST_LIST_SEARCH_FOCUS_REJECTED, POST_LIST_SEARCH_CONTEXT_PENDING, LOCAL_RESEARCH_SESSION_BLOCKED, LOCAL_RESEARCH_VIEW_LOST, LOCAL_RESEARCH_AWAITING_DEGIRO, LOCAL_RESEARCH_DEGIRO_RETURNED, LOCAL_RESEARCH_DEGIRO_WAIT_EXPIRED, LOCAL_RESEARCH_SCREEN_HELD, LOCAL_RESEARCH_SCREEN_HOLD_FAILED, LOCAL_RESEARCH_OWNER_LOGIN_REQUIRED, LOCAL_RESEARCH_OWNER_LOGIN_RETURNED, LOCAL_RESEARCH_OWNER_LOGIN_EXPIRED, LOCAL_RESEARCH_GOLD_SEARCH_REBUILDING, LOCAL_RESEARCH_GOLD_SEARCH_WAIT_EXPIRED, LOCAL_RESEARCH_ISIN_WRITE_SENT, LOCAL_RESEARCH_ISIN_WRITE_REJECTED, LOCAL_RESEARCH_ISIN_VISIBLE, LOCAL_RESEARCH_IME_BROKER_WINDOW, LOCAL_RESEARCH_OPTICAL_TAP_SENT, LOCAL_RESEARCH_OPTICAL_TAP_UNAVAILABLE, LOCAL_RESEARCH_SEARCH_RETRY, LOCAL_RESEARCH_SEARCH_READY, LOCAL_RESEARCH_SEARCH_UNAVAILABLE, LOCAL_RESEARCH_HEADER_SCROLL_SENT, LOCAL_RESEARCH_HEADER_SCROLL_REJECTED, LOCAL_RESEARCH_GLOBAL_SEARCH_TAP_SENT, LOCAL_RESEARCH_GLOBAL_SEARCH_TAP_REJECTED, DETAIL_HEADER_LABEL_PRESENT, DETAIL_HEADER_LABEL_MISSING, DETAIL_INPUT_PRESENT, DETAIL_INPUT_MISSING, LIST_IMAGE_CAPTURED, LIST_THREE_IMAGE_LOCAL_COMPLETE, LIST_THREE_IMAGE_MISSING_ROW_COVERAGE, LIST_THREE_IMAGE_MISSING_IDENTITIES, LIST_THREE_IMAGE_OTHER, LIST_FOOTER_RECAPTURE_APPROVED, LIST_GAP_REFRAME_TARGET_MISSING, LIST_GAP_REFRAME_BOUNDS_REJECTED, LIST_GAP_REFRAME_GESTURE_SENT, LIST_GAP_REFRAME_COMPLETED, LIST_GAP_REFRAME_CANCELLED, LIST_GAP_REFRAME_REJECTED, LIST_FOOTER_RECAPTURE_GUARD_BLOCKED, LIST_FOOTER_RECAPTURE_UNSAFE_STOP, LIST_FOOTER_RECAPTURE_NO_FOOTER, LIST_FOOTER_RECAPTURE_WINDOW_CHANGED, LIST_APP_TEXT_ATTACHED, LIST_LOCAL_OCR_ATTACHED, LIST_LOCAL_OCR_APP_ANCHORS, LIST_LOCAL_OCR_REGIONS_STARTED, LIST_LOCAL_OCR_REGIONS_ACCEPTED, LIST_LOCAL_OCR_FIRST_REJECTED, LIST_LOCAL_OCR_SECOND_REJECTED, LIST_LOCAL_OCR_THIRD_REJECTED, LIST_LOCAL_OCR_ENGINE_FAILED, LIST_SERVER_OCR_REQUIRED, LIST_PENDING_UPLOAD_RESUMED, LIST_SCROLL_SENT, LIST_HEADER_SCROLLED_AWAY, LIST_TAB_SELECTION_UNREPORTED, CATEGORY_CLICK_SENT, CATEGORY_SCROLL_SENT, SEARCH_INPUT_TAP_SENT, SEARCH_INPUT_TAP_REJECTED, SEARCH_INPUT_CLICK_SENT, SEARCH_INPUT_CLICK_REJECTED, SEARCH_INPUT_SPATIAL, SEARCH_INPUT_CLUSTER, SEARCH_FOCUS_ACCEPTED, SEARCH_FOCUS_REJECTED, SEARCH_TAP_SENT, SEARCH_TAP_COMPLETED, SEARCH_TAP_CANCELLED, SEARCH_TAP_REJECTED, NO_ROOT, NO_FOCUSED_WINDOW, WINDOW_ROOT_MISSING, OTHER_APP,
        DIRECT_ROOT, WINDOW_ROOT, PROTECTED_VIEW, NO_FIELDS, DRAFT, CHANGED, ERROR, LOCKED, SCREEN_HELD, SCREEN_HOLD_FAILED, WINDOW_RECHECK, USER_INTERRUPTED, APP_LEFT, WINDOW_INTERRUPTED, REQUEST_EXPIRED, REQUEST_ATTEMPT_LIMIT, REQUEST_CLOCK_CHANGED, PAGE_SCROLL, PAGE_ABORT, PAGE_COMPLETE, SCROLL_NO_ACTION, SCROLL_AMBIGUOUS, SCROLL_AVAILABLE, SCROLL_REJECTED, SCROLL_PRODUCT_SCOPED, SCROLL_MARKERS_MISSING, SCROLL_MARKERS_CONFLICT }
    var connected = false
    var canRead = false
    var windowAccess = false
    private val counts = mutableMapOf<Outcome, Int>()
    private val pageCauses = mutableMapOf<ProductPageReader.Cause, Int>()
    private val reasons = mutableMapOf<ProductScreenEvidence.Reason, Int>()
    private val detailIssues = mutableMapOf<MorningReadPolicy.DetailIssue, Int>()
    private val launcherIssues = mutableMapOf<MorningReadPolicy.LauncherIssue, Int>()
    enum class SearchInputEvidence { NO_EDITABLE, MULTIPLE_EDITABLE, DISABLED,
        TRACKED_QUERY_IDENTITY, TRACKED_QUERY_NODE_CHANGED, TRACKED_QUERY_MISSING,
        NO_METADATA, OTHER_METADATA }
    private val searchInputEvidence = mutableMapOf<SearchInputEvidence, Int>()
    private val fourthPhotoGuards = mutableMapOf<MorningListEndPolicy.FourthPhotoGate, Int>()
    enum class SearchSource { INPUT_TEXT, INPUT_HINT, INPUT_DESCRIPTION, INPUT_ID, PAGE_LABEL }
    enum class SearchFeature { PRESENT, EXACT_PROMPT, PROMPT_WORDS, SEARCH_WORD, ISIN_WORD, SYMBOL_WORD }
    private val searchShape = mutableMapOf<Pair<SearchSource, SearchFeature>, Int>()
    /** Convert field metadata to fixed flags immediately; never retain its value. */
    fun searchShape(source:SearchSource, value:String) {
        val normalized=value.take(2000).lowercase().replace(Regex("[\\s\\p{Zs}]+")," ").trim()
        if(normalized.isEmpty()) return
        fun flag(feature:SearchFeature) {
            val key=source to feature
            searchShape[key]=((searchShape[key] ?: 0)+1).coerceAtMost(999)
        }
        flag(SearchFeature.PRESENT)
        if(normalized=="mit namen, isin oder symbol suchen") flag(SearchFeature.EXACT_PROMPT)
        val isin=Regex("\\bisin\\b").containsMatchIn(normalized)
        val symbol=Regex("\\bsymbol\\b").containsMatchIn(normalized)
        val search=Regex("suche|search").containsMatchIn(normalized)
        if(isin) flag(SearchFeature.ISIN_WORD)
        if(symbol) flag(SearchFeature.SYMBOL_WORD)
        if(search) flag(SearchFeature.SEARCH_WORD)
        if(isin && symbol && search) flag(SearchFeature.PROMPT_WORDS)
    }
    private fun classifySearchInput(nodes: List<MorningReadPolicy.Node>): SearchInputEvidence {
        val inputs=nodes.filter { it.editable }
        if(inputs.isEmpty()) return SearchInputEvidence.NO_EDITABLE
        if(inputs.size!=1) return SearchInputEvidence.MULTIPLE_EDITABLE
        val input=inputs.single()
        if(!input.enabled) return SearchInputEvidence.DISABLED
        if(input.writtenNodeIdentity) return SearchInputEvidence.TRACKED_QUERY_IDENTITY
        if(input.writtenQueryPresent) return SearchInputEvidence.TRACKED_QUERY_NODE_CHANGED
        if(input.writtenQueryExpected) return SearchInputEvidence.TRACKED_QUERY_MISSING
        if(input.id.isBlank() && input.description.isBlank() && input.hint.isBlank())
            return SearchInputEvidence.NO_METADATA
        return SearchInputEvidence.OTHER_METADATA
    }
    fun launcher(issue: MorningReadPolicy.LauncherIssue, nodes: List<MorningReadPolicy.Node> = emptyList()) {
        if(issue != MorningReadPolicy.LauncherIssue.NONE)
            launcherIssues[issue] = ((launcherIssues[issue] ?: 0) + 1).coerceAtMost(999)
        // INPUT_COUNT used to report only an opaque cause; distinguish a
        // missing search field from two WebView editable representations in
        // the NEXT owner-started diagnostic without exposing any field value.
        if(issue == MorningReadPolicy.LauncherIssue.INPUT_LABEL ||
            issue == MorningReadPolicy.LauncherIssue.INPUT_COUNT) {
            val evidence=classifySearchInput(nodes)
            searchInputEvidence[evidence] = ((searchInputEvidence[evidence] ?: 0) + 1).coerceAtMost(999)
        }
    }
    private val localOcrReasons=mutableMapOf<MorningLocalOcr.Rejection,Int>()
    fun localOcr(reason:MorningLocalOcr.Rejection) {
        localOcrReasons[reason]=((localOcrReasons[reason] ?: 0)+1).coerceAtMost(999)
    }
    private var startedAt: Long? = null
    fun reset(now: Long) { counts.clear(); localOcrReasons.clear(); detailIssues.clear(); launcherIssues.clear(); searchInputEvidence.clear(); fourthPhotoGuards.clear(); searchShape.clear(); reasons.clear(); pageCauses.clear(); startedAt = now }
    fun clear() { counts.clear(); localOcrReasons.clear(); detailIssues.clear(); launcherIssues.clear(); searchInputEvidence.clear(); fourthPhotoGuards.clear(); searchShape.clear(); reasons.clear(); pageCauses.clear(); startedAt = null }
    /** Fixed presence flags for detail navigation; no raw field contents leave the phone. */
    fun detailHeader(nodes: List<MorningReadPolicy.Node>) {
        record(if(nodes.any { it.text.replace(Regex("[\\s\\p{Zs}]+")," ").trim().equals("Top Ergebnisse",true) })
            Outcome.DETAIL_HEADER_LABEL_PRESENT else Outcome.DETAIL_HEADER_LABEL_MISSING)
        record(if(nodes.any { it.editable }) Outcome.DETAIL_INPUT_PRESENT else Outcome.DETAIL_INPUT_MISSING)
    }
    /** Shape counters only; no identifier, price or other screen text is retained. */
    fun detailProduct(nodes: List<MorningReadPolicy.Node>, readable: Boolean) {
        val texts=nodes.filterNot { it.editable || it.sensitive || it.password }.map { it.text }
        if(texts.any { Regex("[0-9]{5,12}").matches(it.trim()) }) record(Outcome.DETAIL_NUMERIC_LABEL)
        if(texts.any { ProductSymbolMemory.headerSymbol(it)!=null }) record(Outcome.DETAIL_NUMERIC_COMPOSITE)
        if(ProductSymbolMemory.detailSymbol(texts)!=null) record(Outcome.DETAIL_SYMBOL_PROBE_READY)
        if(readable) record(Outcome.DETAIL_LAUNCHER_READABLE)
    }
    /**
     * Diagnostic shape flags only, not screen content or account values.
     * A parser miss is distinct from a header never exposed by Accessibility.
     * Counts are cumulative observations, not unique products.
     */
    fun detailFieldShape(lines: List<QuoteLayout.Line>, expectedIsin: String) {
        if (!SeriesEvidence.validIsin(expectedIsin)) return
        val raw = lines.map { it.text }
        val visibleIsins = Regex("\\b[A-Z]{2}[A-Z0-9]{9}[0-9]\\b")
            .findAll(raw.joinToString("\n").uppercase()).map { it.value }.distinct().toList()
        if (visibleIsins.singleOrNull() == expectedIsin) record(Outcome.DETAIL_TARGET_ISIN_VISIBLE)
        val sgTitle = raw.any { Regex("(?i)^\\s*SG\\s+Gold\\s+Turbo\\b").containsMatchIn(it) }
        val lvLabel = raw.any { Regex("(?i)\\bLV\\b").containsMatchIn(it) }
        if (sgTitle) record(Outcome.DETAIL_SG_TITLE_VISIBLE)
        if (lvLabel) record(Outcome.DETAIL_SG_LV_LABEL_VISIBLE)
        if (sgTitle && lvLabel) {
            record(if ("Hebel" in QuoteLayout.productParameters(lines))
                Outcome.DETAIL_SG_LV_PARSED else Outcome.DETAIL_SG_LV_UNPARSED)
        }
    }
    fun detailGuard(issue: MorningReadPolicy.DetailIssue) {
        detailIssues[issue]=((detailIssues[issue] ?: 0)+1).coerceAtMost(999)
    }
    fun fourthPhotoGuard(gate: MorningListEndPolicy.FourthPhotoGate) {
        if(gate!=MorningListEndPolicy.FourthPhotoGate.ALLOWED)
            fourthPhotoGuards[gate] = ((fourthPhotoGuards[gate] ?: 0) + 1).coerceAtMost(999)
    }
    fun record(outcome: Outcome) { counts[outcome] = ((counts[outcome] ?: 0) + 1).coerceAtMost(999) }
    fun page(cause: ProductPageReader.Cause) {
        if (cause != ProductPageReader.Cause.NONE) pageCauses[cause] = ((pageCauses[cause] ?: 0) + 1).coerceAtMost(999)
    }
    fun rejected(reason: ProductScreenEvidence.Reason) {
        if (reason != ProductScreenEvidence.Reason.NONE) reasons[reason] = ((reasons[reason] ?: 0) + 1).coerceAtMost(999)
    }
    fun report(now: Long): String {
        val start = startedAt
        if (start != null && (now < start || now - start > 300000)) clear()
        return buildString {
            appendLine("BOB-LESEDIAGNOSE/7")
            appendLine("Dienst verbunden: $connected · Textzugriff: $canRead · Fensterzugriff: $windowAccess")
            if (counts.isEmpty()) append("Noch keine Diagnosemessung.")
            else for (outcome in Outcome.values()) counts[outcome]?.let { appendLine("${outcome.name}: $it") }
            for (issue in MorningReadPolicy.DetailIssue.values()) detailIssues[issue]?.let { appendLine("DETAIL_GUARD_${issue.name}: $it") }
            for (gate in MorningListEndPolicy.FourthPhotoGate.values()) fourthPhotoGuards[gate]?.let { appendLine("LIST_FOURTH_PHOTO_GUARD_${gate.name}: $it") }
            for (issue in MorningReadPolicy.LauncherIssue.values()) launcherIssues[issue]?.let { appendLine("SEARCH_GUARD_${issue.name}: $it") }
            for (evidence in SearchInputEvidence.values()) searchInputEvidence[evidence]?.let { appendLine("SEARCH_INPUT_${evidence.name}: $it") }
            for (source in SearchSource.values()) for(feature in SearchFeature.values())
                searchShape[source to feature]?.let { appendLine("SEARCH_SHAPE_${source.name}_${feature.name}: $it") }
            for (reason in MorningLocalOcr.Rejection.values())
                localOcrReasons[reason]?.let { appendLine("LIST_OCR_${reason.name}: $it") }
            for (cause in ProductPageReader.Cause.values()) pageCauses[cause]?.let { appendLine("PAGE_${cause.name}: $it") }
            for (reason in ProductScreenEvidence.Reason.values()) reasons[reason]?.let { appendLine("FIELD_${reason.name}: $it") }
        }.trim()
    }
}

internal object ProductWindowPolicy {
    data class Window(val active: Boolean, val focused: Boolean, val application: Boolean)
    fun select(windows: List<Window>): Int? = windows.indices.filter {
        windows[it].active && windows[it].focused && windows[it].application
    }.singleOrNull()
}

/** Select the deepest common product container, never a chart merely offering an action. */
internal object ProductScrollPolicy {
    data class Capability(val forward: Boolean, val backward: Boolean,
                          val ancestors: List<Int> = emptyList(), val evidence: Int = 0)
    fun evidence(text: String): Int {
        val identity = Regex("\\b[A-Z]{2}[A-Z0-9]{9}[0-9]\\b").findAll(text.uppercase())
            .any { SeriesEvidence.validIsin(it.value) }
        // Accessibility can expose a label and its price as one node. Recognize
        // only complete labelled quote rows, never bare chart/account amounts.
        val heading = Regex("(?i)^(kursdaten|produktdetails|geld|brief|zuletzt)\\s*[:：]?$")
        val quotedRow = Regex("(?i)^(?:(?:Geld|Brief|Zuletzt)\\s*[:：]?\\s*(?:EUR|CHF|€)?\\s*[0-9]{1,5}[,.][0-9]{2,4}(?:\\s*(?:EUR|CHF|€))?\\s*)+(?:[0-9]{2}/[0-9]{2}/20[0-9]{2}\\s+[0-9]{2}:[0-9]{2})?$")
        val quotes = text.lineSequence().map { it.trim() }.any { heading.matches(it) || quotedRow.matches(it) }
        return (if (identity) 1 else 0) or (if (quotes) 2 else 0)
    }
    fun surface(nodes: List<Capability>): Int? {
        if (nodes.size == 1) return 0
        val required = nodes.fold(0) { bits, node -> bits or node.evidence }
        if (required == 0) return null
        val candidates = nodes.indices.filter { nodes[it].evidence and required == required }
        // A nested wrapper is less specific than its product-bearing descendant.
        return candidates.filter { i -> candidates.none { j -> i != j && i in nodes[j].ancestors } }.singleOrNull()
    }
    fun select(nodes: List<Capability>, forward: Boolean): Int? = surface(nodes)?.takeIf {
        if (forward) nodes[it].forward else nodes[it].backward
    }
}
