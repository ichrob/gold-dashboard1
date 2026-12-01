package ch.bob.degirocompanion

/** Fixed Gold discovery query or exact-ISIN reading; never order navigation. */
internal object MorningReadPolicy {
    data class Node(val text: String, val id: String = "", val clickable: Boolean = false,
                    val editable: Boolean = false, val sensitive: Boolean = false,
                    val row: String = text, val containsInput: Boolean = false,
                    val description: String = "", val hint: String = "",
                    val password: Boolean = false, val clickAction: Boolean = false,
                    val enabled: Boolean = true, val parent: Int = -1, val imeEnter: Boolean = false,
                    val writtenQueryExpected: Boolean = false, val writtenQueryPresent: Boolean = false,
                    val writtenNodeIdentity: Boolean = false, val focused: Boolean = true, val focusAction: Boolean = false,
                    val selected: Boolean = false, val scrollRight: Boolean = false, val captureComplete: Boolean = true,
                    val bounds: SearchInputCluster.Box? = null)
    enum class Kind { WAIT, SEARCH, FOCUS, QUERY, SUBMIT, CATEGORY, CATEGORY_SCROLL, RESULT, READ, BACK, BLOCK, COLLECT }
    data class Action(val kind: Kind, val index: Int = -1, val code: String = "", val isins: List<String> = emptyList())
    private val ids = Regex("\\b[A-Z]{2}[A-Z0-9]{9}[0-9]\\b")
    private val login = Regex("(?iu)passwort|password|anmelden|einloggen|login|bestätigungscode|verification code|captcha|two.factor|2fa|one.time password|fingerabdruck|biometric|sicherheitscode|authentifizierung")
    private val orderMarkers = listOf(
        "PROTECTED_ORDER_CONFIRM" to Regex("(?iu)order platzieren|order bestätigen|place order|confirm order"),
        "PROTECTED_ORDER_TYPE" to Regex("(?iu)orderart|ordertyp"),
        "PROTECTED_ORDER_PRICE" to Regex("(?iu)limitpreis"),
        "PROTECTED_ORDER_QUANTITY" to Regex("(?iu)stückzahl|anzahl kaufen"))
    private fun normalized(value: String) = value.replace(Regex("[\\s\\p{Zs}]+"), " ").trim()
    /** A read-only Gold page retains the ordinary DEGIRO bottom tab labelled
     * exactly Portfolio. navigationTree aggregates this leaf into ancestor
     * row strings with newlines. Skip ONLY the exact single navigation line;
     * other portfolio/account labels, order fields and secrets remain unsafe.
     * Used only after independently checking the original Gold list/search. */
    private fun hasActualOrderOrPrivateMarker(value:String, markers:Regex):Boolean =
        value.lines().any { line ->
            val label=normalized(line)
            label.isNotEmpty() && !label.equals("Portfolio",true) &&
                markers.containsMatchIn(label)
        }
    /** Single shared account/order-content contract for BOTH protected Gold
     * reader paths. Excludes only the harmless global order-launcher label,
     * not account summaries, order forms, quantity or credential fields. */
    private val goldResearchProtectedForm=Regex(
        "(?iu)order bestätigen|confirm order|orderart|ordertyp|" +
            "limitpreis|stückzahl|anzahl kaufen|orderdetails|orderübersicht|" +
            "orderzusammenfassung|passwort|password|login|anmelden|" +
            "kontostand|portfolio|depotwert"
    )
    private fun searchLabel(value: String) = Regex("(?iu)^(suche|suchen|search|produkt suchen|produkte suchen|search products|search instruments|instrument suchen|instrumente suchen|suchen nach|name, isin oder symbol|name, isin or symbol|mit namen, isin oder symbol suchen)(?:[.…: ]*)$").matches(normalized(value))
    private fun canClick(n: Node) = n.enabled && (n.clickable || n.clickAction)
    private fun rowSearch(n: Node) = searchLabel(n.row.lines().map { it.trim() }.filter(String::isNotBlank).distinct().joinToString(" "))
    // Nested clickable wrappers for the same search are one target. Distinct
    // sibling targets remain ambiguous; never choose by coordinates or list order.
    private fun innermost(nodes: List<Node>, candidates: List<Int>): List<Int> = candidates.filter { ancestor ->
        candidates.none { child ->
            var cursor=nodes[child].parent
            var steps=0
            var found=false
            while(cursor in nodes.indices && steps++ < nodes.size) {
                if(cursor==ancestor) { found=true;break }
                cursor=nodes[cursor].parent
            }
            child!=ancestor && found
        }
    }
    private fun search(n: Node) = searchLabel(n.text) || searchLabel(n.description) || searchLabel(n.hint) ||
        searchResource(n.id)
    // Android resource names and WebView IDs use different separators and casing.
    // Inspect the resource name, never a package name or arbitrary substring.
    private fun searchResource(id:String):Boolean {
        val name=id.substringAfterLast('/').substringAfterLast(':')
        val words=name.replace(Regex("([a-z0-9])([A-Z])"),"$1_$2")
            .lowercase().split(Regex("[^a-z0-9]+"))
        return "search" in words || words.any {
            Regex("^(product|instrument)?search(input|field|text|query|view|box|bar)$").matches(it)
        }
    }
    // Retry enclosing wrappers, then one independently labelled Markets search.
    // Aggregate pages, order launchers and coordinates are never fallbacks.
    fun searchClickChain(nodes: List<Node>, action: Action): List<Int> {
        if (action.kind != Kind.SEARCH || action.index !in nodes.indices) return emptyList()
        val result = mutableListOf(action.index)
        val seen = mutableSetOf(action.index)
        var parent = nodes[action.index].parent
        while (parent in nodes.indices && seen.add(parent) && result.size < 3) {
            val n = nodes[parent]
            if (n.sensitive || n.password || n.editable || n.containsInput || !rowSearch(n)) break
            if (listOf(n.text,n.description,n.hint).filter(String::isNotBlank).any { !searchLabel(it) }) break
            if (canClick(n)) result += parent
            parent = n.parent
        }
        marketToolbarSearch(nodes, action)?.let { if(it !in result) result += it }
        return result
    }
    private fun marketToolbarSearch(nodes: List<Node>, action: Action): Int? {
        if(nodes.any { it.editable || it.containsInput || it.password || it.sensitive }) return null
        if(!nodes.any { it.text.trim()=="Märkte" } || !nodes.any { it.text.trim()=="Indizes" }) return null
        val selected=nodes[action.index]
        val label="Mit Namen, ISIN oder Symbol suchen"
        if(listOf(selected.text,selected.description,selected.hint,selected.row).none { normalized(it).equals(label,true) }) return null
        val cause=protection(nodes)
        if(cause!=null && (cause!="PROTECTED_ORDER_CONFIRM" || marketSearchBesideLauncher(nodes)!=action.index)) return null
        val generic=Regex("(?iu)^(suche|suchen|search)$")
        val candidates=nodes.indices.filter { i ->
            val n=nodes[i]
            val values=listOf(n.text,n.description,n.hint).filter(String::isNotBlank)
            i!=action.index && canClick(n) && values.isNotEmpty() && values.all { generic.matches(normalized(it)) } &&
                n.row.lines().filter(String::isNotBlank).all { generic.matches(normalized(it)) }
        }
        return innermost(nodes,candidates).singleOrNull()
    }
    fun isSearchInput(id: String, description: String, hint: String): Boolean =
        search(Node("", id=id, description=description, hint=hint))
    // Android may expose a placeholder as text, without hintText or a view ID.
    // A full product-search prompt is explicit even if a WebView omits the hint flag.
    // Short labels still require the Android placeholder flag.
    fun inputHint(hint: String, text: String, showingHint: Boolean): String =
        hint.ifBlank { if ((showingHint && searchLabel(text)) ||
            normalized(text).equals("Mit Namen, ISIN oder Symbol suchen",ignoreCase=true)) text else "" }
    private fun protection(nodes: List<Node>): String? {
        if (nodes.any { n -> listOf(n.text,n.description,n.hint).any(VerificationChallenge::detected) }) return "PROTECTED_VERIFICATION"
        if (nodes.any { it.password }) return "PROTECTED_PASSWORD"
        if (nodes.any { it.sensitive && it.editable }) return "PROTECTED_SENSITIVE_INPUT"
        if (nodes.any { it.sensitive }) return "PROTECTED_SENSITIVE_CONTENT"
        if (nodes.any { n -> listOf(n.text,n.description,n.hint).any(LocalWorkflow.biometricWord::containsMatchIn) }) return "PROTECTED_LOGIN"
        val labels = nodes.flatMap { listOf(it.text,it.description,it.hint) }.filter(String::isNotBlank)
        val hasUnknownEditor = nodes.any { it.editable && !search(it) }
        val opaqueEditor = nodes.none { it.editable } && nodes.any { it.containsInput }
        val orderGroups = orderMarkers.count { (_, marker) -> labels.any(marker::containsMatchIn) }
        val operationalOrderControl = nodes.any { n -> canClick(n) && orderMarkers.any { (_, marker) ->
            listOf(n.text,n.hint,n.description).any(marker::containsMatchIn)
        } }
        if (!operationalOrderControl && !hasUnknownEditor && !opaqueEditor && !LoginDialogPolicy.modalEvidence(labels.toSet())) {
            // Passive captions do not accumulate into an order form on an independently
            // verified Markets landing. Actionable order controls, unknown inputs and
            // actual dialogs retain the existing protection.
            val passiveFieldCaptionsOnly = labels.none(orderMarkers.first().second::containsMatchIn)
            if ((orderGroups <= 1 || passiveFieldCaptionsOnly) &&
                LoginDialogPolicy.verifiedMarkets(labels.toSet(), false)) return null
            val product = orderGroups <= 1 && labels.any { it.trim() == "Kursdaten" || it.trim() == "Produktdetails" } &&
                ProductScreenEvidence.productSurface(labels, labels.flatMap { ids.findAll(it.uppercase()).map { m -> m.value }.toList() }.distinct().singleOrNull())
            if (product) return null
        }
        if (nodes.any { n -> (n.editable || n.clickable || n.containsInput) && listOf(n.text,n.description,n.hint).any(login::containsMatchIn) }) return "PROTECTED_LOGIN"
        // Export only a fixed cause code, never the matching screen text.
        for ((code, marker) in orderMarkers)
            if (nodes.any { n -> listOf(n.text,n.description,n.hint).any(marker::containsMatchIn) }) return code
        if (nodes.any { it.editable && !search(it) }) return "UNRECOGNIZED_INPUT"
        return null
    }
    /** Only an isolated global launcher beside an identified read-only product.
     * This grants READ only; it never returns a click/search/submit target. */
    /** The DEGIRO Markets landing page can expose a separate global "Order
     * platzieren" accessibility button next to its RECENT products. The
     * presence of that button does not turn the read-only recent-list page into
     * an order form. Only its isolated, uniquely labelled search BAR may be
     * clicked. The order launcher and K/V buttons are never action targets. */
    private fun recentMarketSearchBesideLauncher(nodes: List<Node>): Int? {
        if(nodes.size>500 || nodes.any { it.editable || it.containsInput || it.password || it.sensitive }) return null
        val values: (Node)->List<String> = { listOf(it.text,it.description,it.hint) }
        if(nodes.any { n -> values(n).any(login::containsMatchIn) ||
            orderMarkers.drop(1).any { (_,marker) -> values(n).any(marker::containsMatchIn) } }) return null
        fun has(label:String)=nodes.any { normalized(it.text).equals(label,true) }
        // Samsung DEGIRO virtualizes the recent-list header as the screen
        // scrolls. ZULETZT / Alle löschen can disappear from accessibility
        // even while the exact Markets search bar remains visible.
        // Require Markets AND at least one independently labelled Markets
        // landing section, alongside the unique isolated search and launcher
        // checks below. Missing recent items never authorizes an order click.
        if(!has("Märkte") || !(has("Nach Produkttyp durchsuchen") ||
            (has("Zuletzt") && has("Alle löschen")))) return null
        // A genuine product detail or order form is never a Markets landing.
        if(nodes.any { n -> normalized(n.text).lowercase() in setOf(
                "kursdaten","produktdetails","order bestätigen","orderdetails",
                "orderübersicht","orderzusammenfassung","orderart","limitpreis","stückzahl") }) return null
        val marked=nodes.indices.filter { i ->
            values(nodes[i]).any(orderMarkers.first().second::containsMatchIn)
        }
        val launcherIndex=marked.singleOrNull() ?: return null
        val launcher=nodes[launcherIndex]
        val exactOrder=Regex("(?iu)^order platzieren$")
        if(!canClick(launcher) || values(launcher).filter(String::isNotBlank).any {
                !exactOrder.matches(normalized(it)) } ||
            launcher.row.lines().filter(String::isNotBlank).any { !exactOrder.matches(normalized(it)) })
            return null
        fun descends(child:Int,parent:Int):Boolean {
            var cursor=nodes[child].parent;var count=0
            while(cursor in nodes.indices && count++<nodes.size) {
                if(cursor==parent)return true
                cursor=nodes[cursor].parent
            }
            return false
        }
        if(nodes.indices.any { it!=launcherIndex && descends(it,launcherIndex) }) return null
        // A button nested under a product row is not a global launcher.
        // Never let it authorize touching the Markets search bar.
        var cursor=launcher.parent
        var depth=0
        while(cursor in nodes.indices && depth++<nodes.size) {
            val ancestor=nodes[cursor]
            if(ids.containsMatchIn(ancestor.text.uppercase()) ||
                (Regex("(?iu)\\b(gold|xau)\\b").containsMatchIn(ancestor.text) &&
                 Regex("(?iu)\\b(turbo|mini[ -]?future|knock[ -]?out)\\b").containsMatchIn(ancestor.text)))
                return null
            cursor=ancestor.parent
        }
        val prompt="Mit Namen, ISIN oder Symbol suchen"
        fun isolated(i:Int):Boolean {
            val n=nodes[i]
            return i!=launcherIndex && n.enabled && !n.editable && !n.containsInput &&
                !n.password && !n.sensitive && !descends(i,launcherIndex) &&
                !descends(launcherIndex,i) &&
                n.row.lines().filter(String::isNotBlank).all { normalized(it).equals(prompt,true) }
        }
        val targets=nodes.indices.mapNotNull { i ->
            val n=nodes[i]
            val labels=values(n).filter(String::isNotBlank)
            if(!isolated(i) || labels.isEmpty() || !labels.all { normalized(it).equals(prompt,true) }) return@mapNotNull null
            if(canClick(n)) return@mapNotNull i
            // Samsung may put the label in a child and ACTION_CLICK on its wrapper.
            val parent=n.parent
            if(parent !in nodes.indices || !isolated(parent) || !canClick(nodes[parent])) return@mapNotNull null
            if(!values(nodes[parent]).all { it.isBlank() || normalized(it).equals(prompt,true) }) return@mapNotNull null
            if(nodes.indices.any { it!=i && descends(it,parent) }) return@mapNotNull null
            parent
        }.distinct()
        val search=innermost(nodes,targets).singleOrNull()
        return search
    }

    /** Exact informational footer groups; never sufficient to start a read. */
    fun detailFooter(texts: List<String>): Boolean {
        val labels=texts.map { normalized(it).lowercase() }.toSet()
        return labels.containsAll(setOf("notizen", "notiz hinzufügen")) ||
            labels.containsAll(setOf("kontaktdaten", "website", "e-mail", "telefon"))
    }
    enum class DetailIssue { INPUT_OR_TARGET, MARKER_COUNT, LAUNCHER_LABEL, LAUNCHER_CHILD,
        PROTECTED_CONTENT, ORDER_FIELD, SECTION_MISSING, IDENTITY_CONTEXT }
    private val detailActionLabel = Regex("(?iu)^(order platzieren|place order|order abschließen)$")
    fun detailLauncherIndex(nodes: List<Node>, target: String, anchored: Boolean = false, symbolProbe: Boolean = false, rejected: (DetailIssue) -> Unit = {}, explicitOwnerTarget: Boolean = false): Int? {
        fun reject(issue: DetailIssue): Int? { rejected(issue); return null }
        if(nodes.size>500 || !SeriesEvidence.validIsin(target) ||
            nodes.any { it.editable || it.containsInput || it.password || it.sensitive }) return reject(DetailIssue.INPUT_OR_TARGET)
        val values: (Node) -> List<String> = { listOf(it.text,it.description,it.hint) }
        val marked=nodes.indices.filter { i -> values(nodes[i]).any {
            orderMarkers.first().second.containsMatchIn(it) || normalized(it).equals("Order abschließen",true)
        } }
        val index=marked.firstOrNull() ?: return reject(DetailIssue.MARKER_COUNT)
        if (nodes.any { n -> values(n).any { value -> orderMarkers.drop(1).any { (_, marker) -> marker.containsMatchIn(value) } } })
            return reject(DetailIssue.PROTECTED_CONTENT)
        val labels=mutableSetOf<String>()
        for (i in marked) {
            val action=nodes[i]
            val parts=(values(action) + action.row.lines()).filter(String::isNotBlank).map(::normalized)
            val label=parts.map { it.lowercase() }.distinct().singleOrNull()
            if(label==null || !detailActionLabel.matches(label) || !canClick(action)) return reject(DetailIssue.LAUNCHER_LABEL)
            if(!labels.add(label)) return reject(DetailIssue.MARKER_COUNT)
        }
        for(i in nodes.indices) {
            var cursor=nodes[i].parent;var steps=0
            while(cursor in nodes.indices && steps++<nodes.size) {
                if(cursor in marked) return reject(DetailIssue.LAUNCHER_CHILD)
                cursor=nodes[cursor].parent
            }
        }
        val cleaned=nodes.mapIndexed { i,n -> if(i in marked) Node("") else n }
        if(protection(cleaned)!=null) return reject(DetailIssue.PROTECTED_CONTENT)
        if(cleaned.any { n -> values(n).any { Regex("(?iu)order type|limit price|quantity").containsMatchIn(it) } }) return reject(DetailIssue.ORDER_FIELD)
        val seen=cleaned.flatMap { n -> values(n).flatMap { ids.findAll(it.uppercase()).map { m -> m.value }.toList() } }.toSet()
        val section=cleaned.any { n -> values(n).any { Regex("(?iu)^(übersicht|overview|kursdaten|produktdetails)$").matches(normalized(it)) } }
        if(!section) return reject(DetailIssue.SECTION_MISSING)
        val productTitle=cleaned.any { n ->
            (if (explicitOwnerTarget) ownerProductTitle(n.text, target) else
            Regex("(?iu)\\b(gold|xau)\\b").containsMatchIn(n.row) &&
                (Regex("(?iu)\\b(turbo|knock[ -]?out|mini[ -]?(future|long|short))\\b").containsMatchIn(n.row) || unlimitedGoldRow(n.row))) &&
                ids.findAll(n.row.uppercase()).map { it.value }.toSet().let { it.isEmpty() || it==setOf(target) }
        }
        // A missing header is allowed only during an already anchored same-window
        // transaction, with quote labels or an exact informational footer group.
        val quoteSection=cleaned.any { normalized(it.text).equals("Kursdaten",true) }
        fun label(name:String)=cleaned.any { Regex("(?iu)^$name(?:\\s|[:：]|$)").containsMatchIn(normalized(it.text)) }
        val quotes=quoteSection && label("Geld") && label("Brief")
        val footer=detailFooter(cleaned.map { it.text })
        return index.takeIf { (seen==setOf(target) && (productTitle || quotes)) ||
            (symbolProbe && seen.isEmpty() && productTitle && ProductSymbolMemory.detailSymbol(cleaned.map { it.text })!=null) ||
            (anchored && (seen.isEmpty() || seen==setOf(target)) && (quotes || footer)) } ?: reject(DetailIssue.IDENTITY_CONTEXT)
    }
    /** This only attests that it is safe to LEAVE the broker for Bob's own
     * status screen after a failed product return. No DEGIRO gesture, quote
     * reading, or subsequent product is authorized by this test. */
    fun safeStatusReturn(nodes: List<Node>, previousTarget: String): Boolean {
        if (!SeriesEvidence.validIsin(previousTarget) || nodes.isEmpty() ||
            nodes.size > 500 || protection(nodes) != null) return false
        val visible=ids.findAll(nodes.joinToString("\n") { it.text.uppercase() })
            .map { it.value }.toSet()
        fun has(label: String) = nodes.any { normalized(it.text).equals(label,true) }
        val markets=has("Märkte") && (has("Top Ergebnisse") ||
            has("Nach Produkttyp durchsuchen") || has("Alle löschen"))
        val product=(visible == setOf(previousTarget)) &&
            (has("Übersicht") || has("Kursdaten") || has("Produktdetails"))
        return markets || product
    }

    /** Only after a persisted, owner-requested COMPLETE read, a last-item
     * system BACK may leave a verified informational product screen. Normal
     * DEGIRO detail pages expose an isolated global "Order platzieren" launcher;
     * safeStatusReturn() deliberately rejects it for generic abort paths.
     * Reuse the existing audited detailLauncherIndex() exception here WITHOUT
     * authorizing any click on that launcher, any order input, or any new read.
     *
     * Unlike the normal anchored detail reader, this final handoff requires
     * the exact ISIN STILL visibly present. A hidden/mismatched/unknown product
     * must not be used to justify a back gesture.
     */
    fun safeCompletedLastProductBack(nodes: List<Node>, target: String,
                                     window: Int, readWindow: Int?, code: String): Boolean {
        if (code != "READ" || readWindow != window || !SeriesEvidence.validIsin(target)) return false
        if (!returnAfterRead(nodes,target,window,readWindow,code)) return false
        if (safeStatusReturn(nodes,target)) return true
        // The ONLY additional valid screen is a DEGIRO informational detail
        // with one separate, exact, unambiguous global order launcher. The
        // launcher is never tapped: the service only uses GLOBAL_ACTION_BACK.
        if (detailLauncherIndex(nodes,target,anchored=true,symbolProbe=true)==null) return false
        val visible=ids.findAll(nodes.joinToString("\n") { it.text.uppercase() })
            .map { it.value }.toSet()
        return visible==setOf(target) && nodes.any {
            normalized(it.text).lowercase() in setOf("übersicht","overview",
                "kursdaten","produktdetails")
        }
    }

    /** One BACK from a previously observed product window, never from an order form. */
    fun returnAfterRead(nodes: List<Node>, target: String, window: Int, readWindow: Int?, code: String): Boolean {
        if (readWindow != window || code !in setOf("READ", "NO_QUOTES", "RETURN_FAILED", "SEEK_LIMIT", "SCROLL_LIMIT", "INVALID_QUOTES")) return false
        if (detailLauncherIndex(nodes, target, anchored=true, symbolProbe=true) != null) return true
        if (protection(nodes) != null || nodes.size > 500 || !SeriesEvidence.validIsin(target)) return false
        val action = detailDecision(nodes, target, true)
        if (action.kind == Kind.READ) return true
        // Android's WebView can remove the clickable launcher/scroll markers
        // after a bounded page read. Permit only the one existing global BACK,
        // NEVER an order click, if the real previous ISIN is STILL visible on
        // an unprotected informational product screen in the same window.
        // The next product remains blocked until an independently verified
        // Markets search screen is observed by ProductReturnTransition.
        if (protection(nodes) != null || nodes.any {
                it.editable || it.containsInput || it.password || it.sensitive
            }) return false
        val shown = ids.findAll(nodes.joinToString("\n") { it.text.uppercase() })
            .map { it.value }.toSet()
        val section=nodes.any {
            normalized(it.text).lowercase() in setOf("übersicht", "overview",
                "kursdaten", "produktdetails")
        }
        return shown == setOf(target) && section
    }
    fun detailReadLines(nodes: List<Node>, lines: List<QuoteLayout.Line>, target: String,
                        anchored: Boolean = false, symbolProbe: Boolean = false): List<QuoteLayout.Line> {
        if(detailLauncherIndex(nodes,target,anchored,symbolProbe)==null) return lines
        // A second traversal must not smuggle a compound order label past the
        // strict parser. Remove only the exact isolated launcher label.
        return lines.filterNot { detailActionLabel.matches(normalized(it.text)) }
    }
    /** A market navigation launcher is not an open order form. This exception
     * permits only opening an isolated, explicit product search on Markets;
     * never entering text, opening results, reading, or activating the launcher. */
    private fun marketSearchBesideLauncher(nodes: List<Node>): Int? {
        if (nodes.any { it.editable || it.containsInput || it.sensitive || it.password }) return null
        fun values(n: Node) = listOf(n.text,n.description,n.hint)
        fun exact(value: String, label: String) = value.trim().equals(label,ignoreCase=true)
        if (!nodes.any { exact(it.text,"Märkte") } || !nodes.any { exact(it.text,"Indizes") }) return null
        if (orderMarkers.drop(1).any { (_,marker) -> nodes.any { n -> values(n).any(marker::containsMatchIn) } }) return null
        val launchLabel=Regex("(?iu)^(order platzieren|place order)$")
        val marked=nodes.filter { n -> values(n).any(orderMarkers.first().second::containsMatchIn) }
        if (marked.size != 1) return null
        val launcher=marked.single()
        if (!canClick(launcher) || values(launcher).filter(String::isNotBlank).any { !launchLabel.matches(it.trim()) } ||
            launcher.row.lines().filter(String::isNotBlank).any { !launchLabel.matches(it.trim()) }) return null
        val productLabel="Mit Namen, ISIN oder Symbol suchen"
        val searches=nodes.indices.filter { index ->
            val n=nodes[index]
            canClick(n) && (values(n).any { exact(normalized(it),productLabel) } || exact(normalized(n.row),productLabel)) &&
                values(n).filter(String::isNotBlank).all { exact(normalized(it),productLabel) } && rowSearch(n)
        }
        return innermost(nodes, searches).singleOrNull()
    }
    fun decide(nodes: List<Node>, target: String, lookupSymbol: (String) -> String? = { null }): Action {
        if (!SeriesEvidence.validIsin(target)) return Action(Kind.BLOCK, code="INVALID_VIEW")
        return navigate(nodes,target,false,lookupSymbol)
    }
    /** A gesture may target only a unique product-name label, never the row's K/V controls. */
    fun resultTapIndex(nodes: List<Node>, target: String, explicitOwnerTarget: Boolean = false): Int? {
        if (!SeriesEvidence.validIsin(target)) return null
        // A DEGIRO search results page can retain a separate "Order platzieren"
        // launcher. It is NOT a permission to touch that button. Validate the
        // isolated exact launcher and search input, then ignore only that one
        // launcher while selecting a separately validated product-name label.
        // A real order form, compound launcher, extra input or confirmation
        // remains protected; no other order marker may be stripped.
        val initial=decide(nodes,target)
        val launcherIds=nodes.indices.filter { i ->
            listOf(nodes[i].text,nodes[i].description,nodes[i].hint).any {
                normalized(it).equals("Order platzieren",true) ||
                    normalized(it).equals("Place order",true)
            }
        }
        // navigate() can already return WAIT after verifying the separate
        // launcher (for example RESULT_MISSING on a K/V result card). This
        // guard must cover that WAIT state, not only BLOCK.
        val validated=if(launcherIds.isNotEmpty()) {
            if(initial.kind==Kind.BLOCK && initial.code!="PROTECTED_ORDER_CONFIRM") return null
            // A genuine global launcher is outside the individual product card.
            // Refuse a launcher nested inside an identified result even if its
            // isolated button label is otherwise valid.
            val launcherIndex=launcherIds.filter { canClick(nodes[it]) }
                .singleOrNull() ?: return null
            var parent=nodes[launcherIndex].parent
            var steps=0
            while(parent in nodes.indices && steps++<nodes.size) {
                val n=nodes[parent]
                if(n.parent !in nodes.indices) break // page root is not a card
                val idMatches=ids.findAll(n.row.uppercase()).map { it.value }.toSet()
                if(target in idMatches) return null
                parent=n.parent
            }
            productSearchWithoutLauncher(nodes) ?: return null
        } else nodes
        val action=if(validated===nodes) initial else decide(validated,target)
        if(action.kind !in setOf(Kind.RESULT,Kind.WAIT,Kind.SUBMIT)) return null
        val input=validated.filter { it.editable }.singleOrNull() ?: return null
        if(input.text!=target || !isSearchInput(input.id,input.description,input.hint)) return null
        val controls=Regex("(?iu)\\b(k|v|kauf|kaufen|verkauf|verkaufen|buy|sell|order)\\b")
        fun productName(value: String): Boolean {
            if (explicitOwnerTarget) return ownerProductTitle(value, target)
            return Regex("(?iu)\\b(gold|xau)\\b").containsMatchIn(value) &&
                (Regex("(?iu)\\b(turbo|knock[ -]?out|mini[ -]?(future|long|short))\\b").containsMatchIn(value) || unlimitedGoldRow(value))
        }
        fun safe(n:Node)=n.enabled && !n.editable && !n.containsInput && !n.password && !n.sensitive
        val groups=validated.indices.filter { i ->
            val n=validated[i]
            safe(n) && n.row.length<=800 &&
                ids.findAll(n.row.uppercase()).map { it.value }.toSet()==setOf(target) &&
                productName(n.row) && !controls.containsMatchIn(n.row)
        }
        val group=innermost(validated,groups).singleOrNull()
        fun ancestorOf(ancestor:Int, child:Int):Boolean {
            var at=child;var steps=0
            while(at in validated.indices && steps++<validated.size) {
                if(at==ancestor)return true
                at=validated[at].parent
            }
            return false
        }
        // Prefer the original isolated product group when it has no trading
        // controls. Never tap its wrapper: only its exact product-name label.
        if(group!=null) {
            innermost(validated,validated.indices.filter { i ->
                val n=validated[i]
                ancestorOf(group,i) && safe(n) && !n.containsInput &&
                    productName(n.text) && !controls.containsMatchIn(n.row)
            }).singleOrNull()?.let { return it }
        }
        // Samsung DEGIRO also renders a single product title/ISIN and separate
        // K/V trading buttons inside the SAME WebView card. In that case the
        // original group filter correctly refuses the aggregate row; however a
        // unique isolated name label is still a safe read-only gesture target.
        //
        // Demand one verified result, one exact input, the leverage category,
        // no order/login form, and a nearby enclosing product identity. Neither
        // the K/V validated nor their enclosing row may ever be a tap target.
        if(validated.any { it.password || it.sensitive } || protection(validated)!=null ||
            (!explicitOwnerTarget && validated.none { normalized(it.text).equals("Hebelprodukte",ignoreCase=true) })) return null
        val visible=validated.filterNot { it.editable }.flatMap { n ->
            ids.findAll(n.text.uppercase()).map { it.value }.toList()
        }.toSet()
        if(visible!=setOf(target))return null
        val isolated=innermost(validated,validated.indices.filter { i ->
            val name=validated[i]
            if(!safe(name) || name.containsInput || !productName(name.text) ||
                controls.containsMatchIn(name.text) ||
                controls.containsMatchIn(name.description) ||
                controls.containsMatchIn(name.hint) ||
                controls.containsMatchIn(name.row))return@filter false
            // Never use a name node that encloses any trading button.
            if(validated.indices.any { j -> j!=i && ancestorOf(i,j) &&
                listOf(validated[j].text,validated[j].description).any(controls::containsMatchIn) })return@filter false
            var parent=i;var steps=0;var linked=false
            while(parent in validated.indices && steps++<6) {
                val container=validated[parent]
                // The root may contain unrelated navigation and trade actions.
                if((parent==i || container.parent in validated.indices) &&
                    container.row.length in 1..800 &&
                    ids.findAll(container.row.uppercase()).map { it.value }.toSet()==setOf(target) &&
                    productName(container.row)) {
                    // If K/V is visible in the card, it must be isolated in
                    // child controls, never baked into this title label.
                    if(!controls.containsMatchIn(container.row) || validated.indices.any { j ->
                        ancestorOf(parent,j) && !ancestorOf(i,j) &&
                        normalized(validated[j].text).lowercase() in setOf("k","v","kauf","verkauf","buy","sell")
                    })linked=true
                }
                if(linked)break
                parent=container.parent
            }
            linked
        })
        isolated.singleOrNull()?.let { return it }
        // On certain Samsung WebView builds the exact product-name text
        // includes its ISIN, while the node's recorded *row* also contains
        // separate sibling K/V controls. Do not tap the row or either control.
        // Select only that single isolated title, and only when the K/V
        // controls are independent clickable siblings within the same card.
        // The later gesture layer additionally rejects any coordinates
        // overlapping a trading control.
        val inlineTitle=innermost(validated,validated.indices.filter { i ->
            val title=validated[i]
            if(!safe(title) || title.containsInput || !productName(title.text) ||
                controls.containsMatchIn(title.text) ||
                controls.containsMatchIn(title.description) ||
                controls.containsMatchIn(title.hint) ||
                title.row.length !in 1..800 ||
                ids.findAll(title.text.uppercase()).map { it.value }.toSet()!=setOf(target) ||
                ids.findAll(title.row.uppercase()).map { it.value }.toSet()!=setOf(target))
                return@filter false
            // The aggregate row may contain ONLY separately-rendered K/V
            // labels, never an order form or a compound buy/sell title.
            val parts=title.row.lines().map(::normalized).filter(String::isNotBlank)
            val controlParts=parts.filter(controls::containsMatchIn)
            if(controlParts.toSet()!=setOf("K","V") || controlParts.size!=2) return@filter false
            if(validated.indices.any { j -> j!=i && ancestorOf(i,j) &&
                listOf(validated[j].text,validated[j].description).any(controls::containsMatchIn) })
                return@filter false
            val parent=title.parent
            if(parent !in validated.indices || parent==i) return@filter false
            val card=validated[parent]
            if(!safe(card) || card.row.length !in 1..800 ||
                ids.findAll(card.row.uppercase()).map { it.value }.toSet()!=setOf(target) ||
                !productName(card.row)) return@filter false
            val siblings=validated.indices.filter { j ->
                j!=i && validated[j].parent==parent &&
                    normalized(validated[j].text).uppercase() in setOf("K","V") &&
                    safe(validated[j]) && canClick(validated[j])
            }.map { normalized(validated[it].text).uppercase() }
            siblings.toSet()==setOf("K","V") && siblings.size==2
        })
        return inlineTitle.singleOrNull()
    }

    /** Android's keyboard must be dismissed before a Gold category strip
     * scroll, category tap or list capture; otherwise WebView may report
     * accepted scrolls without exposing the next visible tab. */
    fun goldNeedsKeyboardDismissal(kind: Kind, openingProduct: Boolean): Boolean =
        kind in setOf(Kind.CATEGORY,Kind.CATEGORY_SCROLL,Kind.COLLECT) ||
            (openingProduct && kind==Kind.RESULT)

    fun searchLeveraged(nodes: List<Node>, query: String, categoryTapped: Boolean = false): Action {
        if (query !in setOf("Gold","Silber")) return Action(Kind.BLOCK,code="INVALID_VIEW")
        return navigate(nodes,query,true,{ null },searchOnly=true,categoryTapped=categoryTapped)
    }
    /** A generic Turbo directory can return to Markets rather than directly
     * to Gold Top Ergebnisse. Permit ONLY the existing verified search/tab
     * navigation to restore that context once; no link, card or order clicks
     * are authorized here. The caller owns the bounded retry and time budget. */
    fun safeGoldSearchRecovery(nodes: List<Node>): Boolean {
        if(nodes.isEmpty() || nodes.size>500 ||
            nodes.any { it.password || it.sensitive } ||
            genericTurboDirectory(nodes) ||
            nodes.any { normalized(it.text).equals("Top Ergebnisse",true) })
            return false
        val cause=protection(nodes)
        if(cause!=null && cause!="PROTECTED_ORDER_CONFIRM")return false
        val markets=nodes.any { normalized(it.text).equals("Märkte",true) } &&
            nodes.any { normalized(it.text).equals("Nach Produkttyp durchsuchen",true) }
        val searchInputs=nodes.filter { it.editable }
        val searchPage=searchInputs.size==1 && search(searchInputs.single()) &&
            (searchInputs.single().text in setOf("","Gold") ||
                normalized(searchInputs.single().text).equals(
                    "Mit Namen, ISIN oder Symbol suchen",true))
        if(!markets && !searchPage)return false
        val route=discoverGold(nodes)
        return route.kind in setOf(Kind.SEARCH,Kind.FOCUS,Kind.QUERY,
            Kind.SUBMIT,Kind.CATEGORY,Kind.CATEGORY_SCROLL) ||
            (searchPage && route.kind==Kind.WAIT &&
                route.code in setOf("CATEGORY_RESULTS_PENDING","GOLD_IDENTITIES_MISSING"))
    }

    fun discoverGold(nodes: List<Node>): Action = navigate(nodes,"Gold",true,{ null })
    /** A real search control takes precedence over another backward scroll. */
    fun detailSearchRestore(nodes: List<Node>, importedListRun: Boolean): Action? {
        if(!importedListRun || nodes.any { it.editable } || importedListSearch(nodes)!=null) return null
        return captureGoldList(nodes,true).takeIf { it.kind==Kind.COLLECT }
    }
    private fun importedListSearch(nodes: List<Node>): Action? {
        if(nodes.any { it.editable } || captureGoldList(nodes,true).kind!=Kind.COLLECT) return null
        val context=nodes + Node("Gold",id="search-input",editable=true)
        val validated=productSearchWithoutLauncher(context) ?: return null
        // The synthetic input validates list context only; remove it before choosing a target.
        val action=navigate(validated.dropLast(1),"",false,{ null })
        if(action.kind!=Kind.SEARCH || action.index !in nodes.indices) return null
        val n=nodes[action.index]
        // Never let a search-labelled aggregate wrapper include a product or order control.
        if(n.row.lines().filter(String::isNotBlank).any {
            !searchLabel(it) && !normalized(it).equals("Gold",true)
        }) return null
        return action
    }
    /** Exact owner ISIN lookup can open any identified product, without changing Gold import rules. */
    private fun ownerProductTitle(value: String, target: String): Boolean {
        val label = normalized(value.replace(target, "", ignoreCase=true)).trim(' ', '|', ':')
        return label.length in 3..800 && Regex("(?iu)\\p{L}{3,}").containsMatchIn(label) &&
            label.lowercase() !in setOf("isin", "produkt", "übersicht", "overview", "kursdaten", "produktdetails", "hebelprodukte", "top ergebnisse")
    }
    fun ownerProductDecision(nodes: List<Node>, target: String, keyboardReady: Boolean = true): Action {
        if (ConnectionErrorPolicy.errorPage(nodes.flatMap { listOf(it.text, it.description) }))
            return Action(Kind.BLOCK, code="CONNECTION_ERROR")
        if (detailLauncherIndex(nodes, target, explicitOwnerTarget=true) != null) return Action(Kind.READ)
        return detailDecision(nodes, target, false, keyboardReady)
    }
    fun detailDecision(nodes: List<Node>, target: String, importedListRun: Boolean,
                       keyboardReady: Boolean = true, resultOpened: Boolean = true, lookupSymbol: (String) -> String? = { null }): Action {
        if(!SeriesEvidence.validIsin(target)) return Action(Kind.BLOCK,code="INVALID_VIEW")
        if(importedListRun) importedListSearch(nodes)?.let { return it }
        val action=navigate(nodes,target,false,lookupSymbol,symbolProbe=importedListRun)
        // Each batch attempt must open its own exact search result. A numeric
        // header left by the preceding attempt cannot identify the new target.
        if (!resultOpened && action.kind == Kind.READ) return Action(Kind.BACK)
        // A WebView can retain focus after hiding the keyboard. Open it before editing.
        return if(action.kind==Kind.QUERY && !keyboardReady) action.copy(kind=Kind.FOCUS) else action
    }
    /** A Samsung Gold results preview can keep a separate global
     * "Order platzieren" launcher even after the WebView has temporarily
     * hidden its search EditText. This recovers ONLY the uniquely identified
     * read-only search launcher (or waits for a rebuilt field). No synthetic
     * input is ever returned as a click target, and no order/form node is
     * accepted. Genuine confirm, quantity, price, PIN and ambiguous views
     * still return the original PROTECTED_ORDER_CONFIRM block.
     */
    private fun isolatedGoldSearchAfterLauncher(nodes:List<Node>):Action? {
        if(nodes.isEmpty() || nodes.size>500 ||
            protection(nodes)!="PROTECTED_ORDER_CONFIRM" ||
            nodes.any { it.editable || it.containsInput || it.sensitive || it.password } ||
            genericTurboDirectory(nodes)) return null
        fun exact(value:String,label:String)=normalized(value).equals(label,true)
        // Following the completed Gold-list capture Samsung often scrolls the
        // search header out of the accessibility tree. Requiring Markets AND
        // Top Ergebnisse AND a visible Gold row misclassified that genuine
        // read-only search as PROTECTED_ORDER_CONFIRM. A distinct Gold context
        // must still be present, but never manufacture an input or a target.
        if(nodes.count { exact(it.text,"Hebelprodukte") }!=1 ||
            nodes.any { n -> normalized(n.text).lowercase() in setOf(
                "kursdaten","produktdetails","orderdetails","orderübersicht",
                "orderzusammenfassung","order bestätigen","confirm order") })
            return null
        val markets=nodes.any { exact(it.text,"Märkte") }
        val topResults=nodes.count { exact(it.text,"Top Ergebnisse") }==1
        val product=nodes.any { n ->
            !n.editable && !n.containsInput &&
            Regex("(?iu)\\b(gold|xau)\\b").containsMatchIn(n.row) &&
            (Regex("(?iu)\\b(turbo|knock[ -]?out|mini[ -]?(future|long|short))\\b")
                .containsMatchIn(n.row) || unlimitedGoldRow(n.row)) &&
            ids.findAll(n.row.uppercase()).any { SeriesEvidence.validIsin(it.value) }
        }
        // Top Ergebnisse+Hebelprodukte is sufficient for a passive rebuild
        // wait; Markets+Hebelprodukte+an authentic Gold product is the
        // equivalent virtualized list after header scrolling.
        if(!topResults && !(markets && product)) return null
        // The verified ONE isolated leaf launcher is ignored only for
        // classification. This fake EditText is never used as an action
        // index or user input; the returned index must exist in the REAL UI.
        val check=nodes+Node("Gold",id="bob:search_input",editable=true)
        val clean=productSearchWithoutLauncher(check) ?: return null
        if(protection(clean)!=null) return null
        val markers=nodes.indices.filter { i ->
            listOf(nodes[i].text,nodes[i].description,nodes[i].hint)
                .any(orderMarkers.first().second::containsMatchIn)
        }
        val launcher=markers.singleOrNull() ?: return null
        val button=nodes[launcher]
        val exactLauncher=Regex("(?iu)^order platzieren$")
        if(!canClick(button) || button.containsInput || button.editable ||
            listOf(button.text,button.description,button.hint)
                .filter(String::isNotBlank).any {
                    !exactLauncher.matches(normalized(it))
                } ||
            button.row.lines().filter(String::isNotBlank).any {
                !exactLauncher.matches(normalized(it))
            }) return null
        fun descendant(child:Int,ancestor:Int):Boolean {
            var p=nodes[child].parent; var steps=0
            while(p in nodes.indices && steps++<nodes.size) {
                if(p==ancestor)return true
                p=nodes[p].parent
            }
            return false
        }
        if(nodes.indices.any { i -> i!=launcher && descendant(i,launcher) })
            return null
        // A launcher embedded in a product card is NOT the global Markets
        // launcher, even if its leaf label is exactly "Order platzieren".
        var ancestor=button.parent;var hops=0
        while(ancestor in nodes.indices && hops++<nodes.size) {
            val text=nodes[ancestor].text
            val aggregate=nodes[ancestor].row
            if(ids.containsMatchIn(text.uppercase()) ||
                ids.containsMatchIn(aggregate.uppercase()) ||
                (Regex("(?iu)\\b(gold|xau)\\b").containsMatchIn(text) &&
                 Regex("(?iu)\\b(turbo|knock[ -]?out)\\b").containsMatchIn(text)))
                return null
            ancestor=nodes[ancestor].parent
        }
        fun nestedInProduct(index:Int):Boolean {
            var p=nodes[index].parent;var steps=0
            while(p in nodes.indices && steps++<nodes.size) {
                val title=nodes[p].text
                if(ids.containsMatchIn(title.uppercase()) ||
                    ids.containsMatchIn(nodes[p].row.uppercase()) ||
                    (Regex("(?iu)\\b(gold|xau)\\b").containsMatchIn(title) &&
                     Regex("(?iu)\\b(turbo|knock[ -]?out)\\b").containsMatchIn(title)))
                    return true
                p=nodes[p].parent
            }
            return false
        }
        // If the search bar is temporarily virtualized, open only an
        // individually labelled, uniquely clickable search control.
        // Do not choose an account icon, result row or K/V control.
        val searchButtons=innermost(nodes,nodes.indices.filter { i ->
            val n=nodes[i]
            i!=launcher && !descendant(i,launcher) && !descendant(launcher,i) &&
                !nestedInProduct(i) && n.enabled &&
                (canClick(n) ||
                    normalized(n.text).equals("Mit Namen, ISIN oder Symbol suchen",true)) &&
                !n.editable && !n.containsInput &&
                !n.sensitive && !n.password &&
                listOf(n.text,n.description,n.hint,n.row)
                    .filter(String::isNotBlank).let { labels ->
                        labels.isNotEmpty() && labels.all { label ->
                            searchLabel(label) &&
                                normalized(label).lowercase() in setOf(
                                    "suche","suchen","search",
                                    "mit namen, isin oder symbol suchen")
                        }
                    }
        })
        // A search-labelled widget whose aggregate row also contains K/V
        // or another action is NOT a harmless absent search control. Block,
        // rather than entering the passive wait path and hiding ambiguity.
        if(searchButtons.isEmpty() && nodes.indices.any { i ->
                val n=nodes[i]
                i!=launcher && canClick(n) &&
                    (search(n) || rowSearch(n))
            }) return null
        return if(searchButtons.size==1) Action(Kind.SEARCH,
                searchButtons.single(),code="GOLD_GLOBAL_LAUNCHER_SEARCH")
            // Crucial: missing Search EditText is a bounded, read-only
            // rebuilding state, NOT an order confirmation. No gesture,
            // query, product tap or imported-list approval occurs on WAIT.
            else if(searchButtons.isEmpty()) Action(Kind.WAIT,code="GOLD_SEARCH_REBUILDING")
            else null
    }

    /** The independently verified read-only Gold preview can retain the
     * standalone global "Order platzieren" launcher. For locally quarantined
     * research, permit ONLY focus/text replacement in the one genuine Gold
     * search field; ordinary detailDecision still owns result/card/return
     * decisions and every protected order/input surface still blocks.
     */
    /** Pure, passive classification for the short window immediately after
     * an owner-initiated Gold research handoff. A virtualized WebView may drop
     * the search input for a few frames while leaving the standalone global
     * Order launcher. This can authorize a NO-ACTION RETRY only: never FOCUS,
     * QUERY, click, photo, quote, broker order, or a new session. The caller
     * must additionally enforce its original ticket/window and a short clock
     * deadline. Real order fields and ambiguous views still fail closed. */
    fun passiveGoldSearchRebuild(nodes: List<Node>): Boolean {
        if (nodes.isEmpty() || nodes.size>500 || genericTurboDirectory(nodes) ||
            protection(nodes)!="PROTECTED_ORDER_CONFIRM" ||
            nodes.any { it.editable || it.containsInput || it.password || it.sensitive })
            return false
        fun exact(value:String,label:String)=normalized(value).equals(label,true)
        if (nodes.none { n -> setOf("Märkte","Hebelprodukte","Top Ergebnisse")
                .any { exact(n.text,it) } }) return false
        val prohibited=Regex("(?iu)order bestätigen|confirm order|orderart|ordertyp|limitpreis|stückzahl|anzahl kaufen|passwort|password|login|anmelden|kursdaten|produktdetails|orderübersicht|orderdetails")
        if (nodes.any { n ->
            listOf(n.text,n.description,n.hint,n.row)
                .any(prohibited::containsMatchIn)
        }) return false
        val markers=nodes.indices.filter { i ->
            listOf(nodes[i].text,nodes[i].description,nodes[i].hint)
                .any(orderMarkers.first().second::containsMatchIn)
        }
        // DEGIRO WebView can expose one actual global launcher and up to
        // three *passive* accessibility copies. A second actionable order
        // button is never an inert duplicate. This grants only a brief WAIT,
        // not a click, text entry, quote read or order operation.
        if(markers.size !in 1..4)return false
        val actionable=markers.filter { canClick(nodes[it]) }
        val index=actionable.singleOrNull() ?: return false
        val launcher=nodes[index]
        val exactOrder=Regex("(?iu)^(order platzieren|place order)$")
        for(marker in markers) {
            val n=nodes[marker]
            val values=listOf(n.text,n.description,n.hint,n.row)
                .flatMap { it.lines() }.filter(String::isNotBlank)
            if(!n.enabled || n.editable || n.containsInput ||
                n.password || n.sensitive || values.isEmpty() ||
                values.any { !exactOrder.matches(normalized(it)) } ||
                (marker!=index && canClick(n)))return false
        }
        fun below(child:Int,ancestor:Int):Boolean {
            var at=nodes[child].parent;var count=0
            while(at in nodes.indices && count++<nodes.size) {
                if(at==ancestor)return true
                at=nodes[at].parent
            }
            return false
        }
        if(nodes.indices.any { it!=index && below(it,index) }) return false
        // A passive duplicate may be an ancestor of the launcher, but not
        // a parent of another product, control or input (order form wrapper).
        for(passive in markers.filter { it!=index }) {
            if(nodes.indices.any { other -> other!=passive &&
                below(other,passive) && other!=index &&
                !below(index,other) }) return false
        }
        val id=Regex("\\b[A-Z]{2}[A-Z0-9]{9}[0-9]\\b")
        var at=launcher.parent;var hops=0
        while(at in nodes.indices && hops++<nodes.size) {
            val n=nodes[at]
            if(id.containsMatchIn(n.text.uppercase()) ||
                id.containsMatchIn(n.row.uppercase())) return false
            at=n.parent
        }
        return true
    }

    /** Local, owner-started, research-only Gold list recovery after a
     * rejected nine-row screenshot batch. A duplicate "Order platzieren"
     * label does NOT make the one real Gold search EditText an order form.
     * The action is limited to this independently labelled SEARCH field,
     * or a passive WAIT if WebView has virtualized the field away.
     *
     * Never permits an order-button click, arbitrary input, confirmation,
     * K/V control, account form, synthetic EditText, or data approval.
     */
    private fun readOnlyGoldResearchWithOrderLabel(nodes: List<Node>,
                                                     target: String,
                                                     keyboardReady: Boolean): Action? {
        if(!SeriesEvidence.validIsin(target) || nodes.isEmpty() ||
            nodes.size>500 || genericTurboDirectory(nodes) ||
            protection(nodes)!="PROTECTED_ORDER_CONFIRM") return null
        val unsafe=goldResearchProtectedForm
        if(nodes.any { n -> n.password || n.sensitive ||
            listOf(n.text,n.description,n.hint,n.row)
                .any { hasActualOrderOrPrivateMarker(it,unsafe) } }) return null
        fun label(value:String,exact:String)=normalized(value).equals(exact,true)
        // Permit at most one actionable global launcher. Passive copies must
        // contain only that exact label; a second button or mixed order form
        // can never be a research-search exception.
        val orderLabels=nodes.indices.filter { i ->
            listOf(nodes[i].text,nodes[i].description,nodes[i].hint)
                .any(orderMarkers.first().second::containsMatchIn)
        }
        if(orderLabels.size !in 1..4)return null
        val clickableOrder=orderLabels.filter { canClick(nodes[it]) }
        if(clickableOrder.size!=1)return null
        val exactOrder=Regex("(?iu)^(order platzieren|place order)$")
        for(index in orderLabels) {
            val n=nodes[index]
            val labels=listOf(n.text,n.description,n.hint,n.row).filter(String::isNotBlank)
            if(!n.enabled || n.editable || n.containsInput || n.password ||
                n.sensitive || labels.isEmpty() || labels.any { value ->
                    value.lines().filter(String::isNotBlank)
                        .any { !exactOrder.matches(normalized(it)) }
                })return null
        }
        fun ancestorOf(ancestor:Int,child:Int):Boolean {
            var at=nodes[child].parent;var hops=0
            while(at in nodes.indices && hops++<nodes.size) {
                if(at==ancestor)return true
                at=nodes[at].parent
            }
            return false
        }
        val launcher=clickableOrder.single()
        if(nodes.indices.any { it!=launcher && ancestorOf(launcher,it) })return null
        if(orderLabels.any { i ->
            var at=nodes[i].parent;var hops=0;var related=false
            while(at in nodes.indices && hops++<nodes.size) {
                val n=nodes[at]
                if(ids.containsMatchIn(n.text.uppercase()) ||
                    ids.containsMatchIn(n.row.uppercase()))related=true
                at=n.parent
            }
            related
        })return null
        if(nodes.count { label(it.text,"Hebelprodukte") }!=1)return null
        // Only the existing Gold preview, not the generic market directory
        // or an unrelated product detail, can reach this exception.
        val preview=nodes.any { label(it.text,"Top Ergebnisse") }
        val goldRow=nodes.any { n ->
            !n.editable && Regex("(?iu)\\b(gold|xau)\\b").containsMatchIn(n.row) &&
            ids.findAll(n.row.uppercase()).any { SeriesEvidence.validIsin(it.value) } &&
            (Regex("(?iu)\\b(turbo|knock[ -]?out|mini[ -]?(future|long|short))\\b")
                .containsMatchIn(n.row) || unlimitedGoldRow(n.row))
        }
        val markets=nodes.any { label(it.text,"Märkte") }
        if(!preview && !(markets && goldRow))return null
        val inputs=nodes.indices.filter { nodes[it].editable }
        // With no actual EditText, an ambiguous or nested search button
        // can never be downgraded to harmless passive WAIT. The existing
        // isolatedGoldSearchAfterLauncher owns the one-safe-search case.
        if(inputs.isEmpty() && nodes.any { n ->
            canClick(n) && (search(n) || rowSearch(n))
        })return null
        fun below(child:Int,ancestor:Int):Boolean {
            var at=nodes[child].parent;var hops=0
            while(at in nodes.indices && hops++<nodes.size) {
                if(at==ancestor)return true
                at=nodes[at].parent
            }
            return false
        }
        if(inputs.isNotEmpty()) {
            // Samsung may expose the SAME Gold search field as two nested,
            // equally labelled editable WebView nodes. Only the unique
            // deepest descendant can be acted on. Two unrelated search fields
            // are ambiguous: WAIT without touching either; any other editable
            // field (price, amount, unknown input) remains a hard BLOCK.
            if(inputs.any { i ->
                val n=nodes[i]
                !n.enabled || n.password || n.sensitive ||
                !isSearchInput(n.id,n.description,n.hint) ||
                n.text !in setOf("Gold","",target)
            })return null
            val unique=innermost(nodes,inputs).singleOrNull()
                ?: return Action(Kind.WAIT,code="GOLD_SEARCH_REBUILDING")
            val index=unique
            val input=nodes[index]
            if(inputs.any { i -> i!=index &&
                (!below(index,i) || nodes[i].text!=input.text) })
                return Action(Kind.WAIT,code="GOLD_SEARCH_REBUILDING")
            // Never focus a search field nested in an order launcher, nor
            // treat an order node nested in this input as a search target.
            val markers=nodes.indices.filter { i ->
                listOf(nodes[i].text,nodes[i].description,nodes[i].hint)
                    .any(orderMarkers.first().second::containsMatchIn)
            }
            if(markers.any { it==index || below(index,it) || below(it,index) })
                return null
            // Aggregated WebView search parents may advertise containsInput.
            // They are safe only when they lead to this ONE real EditText.
            if(nodes.indices.any { i -> nodes[i].containsInput &&
                i!=index && !below(index,i) })return null
            if(input.text==target) {
                // Search already contains this exact ISIN. Never retype it
                // or trust an aggregate K/V row as a product click. Open
                // only the title independently accepted by resultTapIndex.
                // Duplicate ancestor inputs are proven identical and can
                // be neutralized for the existing title-only verification.
                // Indices remain unchanged; no synthetic click target.
                val clean=nodes.mapIndexed { i,n ->
                    if(i in inputs && i!=index) Node("") else n
                }
                val title=resultTapIndex(clean,target)
                return if(title!=null)
                    Action(Kind.RESULT,title,code="GOLD_READONLY_RESULT_RECOVERED")
                else Action(Kind.WAIT,code="RESULT_MISSING")
            }
            return Action(if(input.focused && keyboardReady) Kind.QUERY
                else Kind.FOCUS,index,code="GOLD_READONLY_SEARCH_RECOVERED")
        }
        if(nodes.any { it.containsInput })return null
        // No input means NO ACTION. Let the caller's original finite session
        // lease re-check the same DEGIRO window, never manufacture controls.
        return Action(Kind.WAIT,code="GOLD_SEARCH_REBUILDING")
    }


    /** Owner-started Gold research ONLY: the user's screenshot proves that
     * Samsung can show the already entered "Gold" above the leverage
     * preview even when Accessibility temporarily exposes no EditText.
     * Reopen only that one exact noneditable search label. Never type here;
     * the next cycle must recover a genuine searchable EditText first.
     * Keep the regular detail/product ancestry guard fully unchanged.
     */
    private fun visibleGoldSearchTextAfterLauncher(nodes:List<Node>): Action? {
        if(nodes.isEmpty() || nodes.size>500 || genericTurboDirectory(nodes) ||
            protection(nodes) !in setOf(null,"PROTECTED_ORDER_CONFIRM") ||
            nodes.any { it.editable || it.containsInput || it.password || it.sensitive })
            return null
        if(nodes.any { n -> listOf(n.text,n.description,n.hint,n.row)
                .any { hasActualOrderOrPrivateMarker(it,goldResearchProtectedForm) } })
            return null
        fun exact(value:String,label:String)=normalized(value).equals(label,true)
        if(listOf("Märkte","Hebelprodukte","Top Ergebnisse",
                "Alle Ergebnisse in Hebelprodukte")
                .any { label -> nodes.count { exact(it.text,label) }!=1 })
            return null
        val marked=nodes.indices.filter { i ->
            listOf(nodes[i].text,nodes[i].description,nodes[i].hint)
                .any(orderMarkers.first().second::containsMatchIn)
        }
        if(marked.size>1)return null
        val launcher=marked.singleOrNull()
        if(launcher!=null) {
            val order=nodes[launcher]
            val exactOrder=Regex("(?iu)^(order platzieren|place order)$")
            if(!canClick(order) || order.editable || order.containsInput ||
                order.password || order.sensitive ||
                listOf(order.text,order.description,order.hint,order.row)
                    .filter(String::isNotBlank).flatMap { it.lines() }
                    .filter(String::isNotBlank)
                    .let { it.isEmpty() || it.any { label ->
                        !exactOrder.matches(normalized(label))
                    } })return null
        }
        fun below(child:Int,ancestor:Int):Boolean {
            var p=nodes[child].parent;var steps=0
            while(p in nodes.indices && steps++<nodes.size) {
                if(p==ancestor)return true
                p=nodes[p].parent
            }
            return false
        }
        if(launcher!=null && nodes.indices.any { it!=launcher && below(it,launcher) })return null
        // Do not treat a button embedded in a product card as the global
        // Markets launcher. Ignore the root's aggregate row ONLY here.
        fun inProductCard(index:Int):Boolean {
            var p=nodes[index].parent;var steps=0
            while(p in nodes.indices && steps++<nodes.size) {
                if(nodes[p].parent !in nodes.indices)break
                val ancestor=nodes[p]
                if(ids.containsMatchIn(ancestor.text.uppercase()) ||
                    ids.containsMatchIn(ancestor.row.uppercase()))
                    return true
                p=ancestor.parent
            }
            return false
        }
        if(launcher!=null && inProductCard(launcher))return null
        // A separately actionable search exists but failed verification;
        // do not bypass that failure by clicking a bare Gold label instead.
        if(nodes.indices.any { i -> canClick(nodes[i]) &&
            (search(nodes[i]) || rowSearch(nodes[i])) })return null
        val leverageIndex=nodes.indexOfFirst { exact(it.text,"Hebelprodukte") }
        val target=nodes.indices.filter { i ->
            val n=nodes[i]
            i<leverageIndex && n.parent in nodes.indices &&
                n.enabled && !n.editable && !n.containsInput &&
                !n.password && !n.sensitive &&
                exact(n.text,"Gold") &&
                n.row.lines().filter(String::isNotBlank)
                    .all { exact(it,"Gold") } &&
                (launcher==null || (!below(i,launcher) && !below(launcher,i))) &&
                !inProductCard(i) &&
                nodes.indices.none { j -> j!=i && below(j,i) }
        }.singleOrNull() ?: return null
        return Action(Kind.SEARCH,target,code="GOLD_GLOBAL_LAUNCHER_SEARCH")
    }

    /** Samsung can expose a focused search query as text while its IME is hidden.
     * Tree order can put the tabs first and the toolbar can have a second loupe.
     * Resolve the word by its displayed bounds, above the verified results tab.
     */
    private fun goldHeaderWithHiddenKeyboard(nodes:List<Node>):Int? {
        if(nodes.size !in 1..500 || nodes.any { it.editable || it.password || it.sensitive } ||
            protection(nodes) !in setOf(null,"PROTECTED_ORDER_CONFIRM") ||
            genericTurboDirectory(nodes)) return null
        fun boundsFor(label:String)=nodes.filter { normalized(it.text).equals(label,true) }
            .mapNotNull { it.bounds }.filter { it.valid() }.distinct()
        val tabs=boundsFor("Hebelprodukte")
        val links=boundsFor("Alle Ergebnisse in Hebelprodukte")
        val headings=boundsFor("Top Ergebnisse")
        if(tabs.isEmpty() || links.isEmpty() || headings.isEmpty())return null
        val tabTop=tabs.minOf { it.top }
        if(links.minOf { it.top } < tabs.maxOf { it.bottom } ||
            headings.minOf { it.top } < links.maxOf { it.bottom })return null
        val candidates=nodes.indices.filter { i ->
            val n=nodes[i]
            val box=n.bounds
            n.enabled && box!=null && box.valid() && box.bottom<=tabTop &&
                normalized(n.text).equals("Gold",true) &&
                n.row.lines().filter(String::isNotBlank).all { normalized(it).equals("Gold",true) } &&
                nodes.none { it.parent==i }
        }
        return candidates.singleOrNull()
    }

    fun opticalFocusAllowed(nodes:List<Node>):Boolean =
        nodes.isNotEmpty() && nodes.size<=500 && protection(nodes) in setOf(null,"PROTECTED_ORDER_CONFIRM") &&
            nodes.none { n -> n.editable || n.sensitive || n.password ||
                listOf(n.text,n.description,n.hint,n.row).any {
                    hasActualOrderOrPrivateMarker(it,goldResearchProtectedForm)
                } }

    fun localResearchDecision(nodes: List<Node>, target: String,
                              keyboardReady: Boolean = true,
                              resultOpened: Boolean = true, seekOpenedSymbol:Boolean = false): Action {
        // The older generic productSearchWithoutLauncher() may find a valid
        // search control even when an account/order summary is elsewhere in
        // the same WebView. Refuse such surfaces BEFORE any ordinary
        // search fast-path. Exact lone bottom-nav "Portfolio" is inert text.
        if(nodes.any { n ->
                n.password || n.sensitive ||
                    listOf(n.text,n.description,n.hint,n.row)
                        .any { hasActualOrderOrPrivateMarker(it,goldResearchProtectedForm) }
            })return Action(Kind.BLOCK,code="PROTECTED_PRIVATE_OR_ORDER")
        // Clearing Gold can replace the preview with recent searches immediately.
        // An explicit, focused broker search prompt still identifies the destination.
        if(keyboardReady && !resultOpened && SeriesEvidence.validIsin(target)) {
            val field=nodes.indices.singleOrNull { nodes[it].editable }
            if(field!=null) {
                val input=nodes[field]
                if(input.enabled && input.focused && input.text.isBlank() &&
                    listOf(input.hint,input.description).any(SearchInputCluster::explicitPrompt) &&
                    !ConnectionErrorPolicy.errorPage(nodes.flatMap { listOf(it.text,it.description) }) &&
                    (protection(nodes)==null || (protection(nodes)=="PROTECTED_ORDER_CONFIRM" &&
                        productSearchWithoutLauncher(nodes)?.let { protection(it)==null }==true)))
                    return Action(Kind.QUERY,field)
            }
        }
        if(!keyboardReady && !resultOpened && SeriesEvidence.validIsin(target)) {
            goldHeaderWithHiddenKeyboard(nodes)?.let { index ->
                return Action(Kind.SEARCH,index,code="GOLD_GLOBAL_LAUNCHER_SEARCH")
            }
        }
        // After the exact result tap, the overview can show only the numeric
        // broker symbol. READ enters the existing bounded identity search.
        if(resultOpened && seekOpenedSymbol && detailLauncherIndex(nodes,target,symbolProbe=true)!=null)
            return Action(Kind.READ)
        val ordinary=detailDecision(nodes,target,false,keyboardReady,resultOpened)
        if(!resultOpened && protection(nodes)==null) {
            visibleGoldSearchTextAfterLauncher(nodes)?.let { return it }
        }
        if(ordinary.kind==Kind.BLOCK && ordinary.code=="PROTECTED_ORDER_CONFIRM") {
            // Only an original, owner-started quarantined Gold research run
            // can use this narrow extra classification. Genuine order views
            // stay BLOCK: the actual search must be separately labelled.
            visibleGoldSearchTextAfterLauncher(nodes)?.let { return it }
            isolatedGoldSearchAfterLauncher(nodes)?.let { return it }
            readOnlyGoldResearchWithOrderLabel(nodes,target,keyboardReady)?.let { return it }
            // After an exact ISIN was typed, Samsung sometimes drops the
            // "Hebelprodukte" header while retaining the isolated global
            // order launcher AND the real search-result title. Reuse the
            // independently validated product title ONLY. No K/V or order
            // button can be selected by resultTapIndex.
            if(!resultOpened) resultTapIndex(nodes,target)?.let { title ->
                return Action(Kind.RESULT,title,code="GOLD_READONLY_RESULT_RECOVERED")
            }
            // CRITICAL: do not fall through to importedListSearch(), which
            // may create a synthetic Gold input for SCROLL classification.
            // That older helper must never downgrade a protected form or
            // an embedded product-card order launcher to a search click.
            return ordinary
        }
        if(ordinary.kind==Kind.BLOCK && protection(nodes)!=null) return ordinary
        if(ordinary.kind in setOf(Kind.BACK,Kind.WAIT,Kind.BLOCK)) {
            // After the Gold list scroll, a live WebView can expose the
            // original Gold input before the category/row nodes settle.
            // Reuse the same strictly validated, READ-ONLY Gold field for
            // focus or one exact target ISIN replacement. No other input,
            // result, K/V or order surface becomes actionable here.
            postCaptureGoldSearchFocusIndex(nodes,setOf(target))?.let { index ->
                val field=nodes[index]
                return Action(if(field.focused && keyboardReady) Kind.QUERY else Kind.FOCUS,index)
            }
            // When WebView has scrolled away the EditText entirely, reuse
            // the old read-only exact Markets search launcher from the
            // independently validated Gold list. Never target a card or K/V.
            importedListSearch(nodes)?.let { return it }
        }
        if(ordinary.kind != Kind.BLOCK && ordinary.kind != Kind.WAIT)return ordinary
        // Samsung virtualizes product rows after the existing reader
        // scrolls BACK to the Gold search header. Requiring COLLECT here
        // incorrectly demands product rows that have already scrolled away.
        // Only authorize the *search input* on a read-only Gold preview with
        // independently recognizable Gold text, leverage category and
        // exactly one original search field; NEVER a product result or order.
        if(!SeriesEvidence.validIsin(target) || nodes.isEmpty() || nodes.size>500 ||
            genericTurboDirectory(nodes))return ordinary
        val protectionCause=protection(nodes)
        if(protectionCause!=null && !(
            protectionCause=="PROTECTED_ORDER_CONFIRM" &&
            productSearchWithoutLauncher(nodes)!=null))return ordinary
        val leverage=nodes.filter { normalized(it.text).equals("Hebelprodukte",true) }
        if(leverage.size!=1 ||
            !(leverage.single().selected || nodes.any {
                normalized(it.text).equals("Top Ergebnisse",true)
            }))return ordinary
        val inputs=nodes.indices.filter { nodes[it].editable }
        if(inputs.size!=1)return ordinary
        val index=inputs.single()
        val field=nodes[index]
        if(!field.enabled || field.password || field.sensitive ||
            !isSearchInput(field.id,field.description,field.hint) ||
            field.text !in setOf("Gold",""))return ordinary
        return Action(if(field.focused && keyboardReady) Kind.QUERY else Kind.FOCUS,index)
    }

    /** After an owner-started Gold list CAPTURE (not a verified import), only
     * allow activating the same visible search EditText again. Captured IDs
     * prove local capture scope, NEVER a broker list, quote or trade. The
     * caller must keep the keyboard/text untouched until server receipt. */
    fun postCaptureGoldSearchFocusIndex(nodes: List<Node>, captured: Set<String>): Int? {
        // Post-capture FOCUS is not list verification: Android's virtualized
        // Gold view can expose fewer than ten of the captured row identities.
        // Only exact, non-empty, distinct, valid observed ISINs may authorize
        // re-focusing a separately proven Gold search field. Server 10/10
        // validation and the quarantined 9/10 research gate stay unchanged.
        if(captured.size !in 1..10 || captured.any { !SeriesEvidence.validIsin(it) } ||
            nodes.isEmpty() || nodes.size>500 || genericTurboDirectory(nodes)) return null
        when(protection(nodes)) {
            null -> Unit
            "PROTECTED_ORDER_CONFIRM" -> if(productSearchWithoutLauncher(nodes)==null) return null
            else -> return null
        }
        // Samsung does not always report the selected tab after the reader
        // has scrolled back (LIST_TAB_SELECTION_UNREPORTED). The single
        // leverage label plus the original ten captured identities and same
        // foreground/window (caller) are sufficient to ACTIVATE Gold input,
        // never sufficient to type an ISIN or approve the imported list.
        if(nodes.count { normalized(it.text).equals("Hebelprodukte",true) }!=1)
            return null
        val fields=nodes.indices.filter { nodes[it].editable }
        val index=fields.singleOrNull() ?: return null
        val field=nodes[index]
        if(!field.enabled || field.password || field.sensitive ||
            field.text!="Gold" || !isSearchInput(field.id,field.description,field.hint))
            return null
        return index
    }

    /** Move back toward the existing search only after ten exact list identities
     * were captured. This permits SCROLL_BACKWARD, not a product tap, input, or
     * acceptance of still-pending server OCR. Reject every ambiguous surface. */
    fun listReturnScrollTarget(nodes: List<Node>, backwardIndices: Set<Int>, capturedIsins: Set<String>): Int? {
        if (capturedIsins.size != 10 || capturedIsins.any { !SeriesEvidence.validIsin(it) } ||
            nodes.any { it.editable || it.password || it.sensitive }) return null
        val action=captureGoldList(nodes,true)
        if (action.kind!=Kind.COLLECT || action.isins.isEmpty() ||
            !capturedIsins.containsAll(action.isins)) return null
        val candidates=backwardIndices.filter { i ->
            i in nodes.indices && nodes[i].enabled && !nodes[i].containsInput &&
                !nodes[i].password && !nodes[i].sensitive &&
                action.isins.any { nodes[i].row.contains(it) }
        }
        return innermost(nodes,candidates).singleOrNull()
    }

    /** For an owner-started quarantined 9/10 local research run, only
     * SCROLL_BACKWARD on the already observed Gold product-list container.
     * The original 10/10 listReturnScrollTarget gate remains unchanged.
     *
     * This returns a container index, NEVER an input, order, product or
     * broker-approval target. Caller revalidates window/session/unlock.
     */
    fun quarantinedGoldReturnScrollTarget(
        nodes:List<Node>,backwardIndices:Set<Int>,localCandidates:Set<String>
    ):Int? {
        if(localCandidates.size !in 1..10 ||
            localCandidates.any { !SeriesEvidence.validIsin(it) } ||
            nodes.isEmpty() || nodes.size>500 ||
            nodes.any { it.editable || it.containsInput || it.password || it.sensitive } ||
            genericTurboDirectory(nodes)) return null
        val cause=protection(nodes)
        var readOnlyNodes=nodes
        if(cause!=null) {
            if(cause!="PROTECTED_ORDER_CONFIRM")return null
            // The actual Gold WebView can repeat the SAME global launcher as
            // passive text. An older scroll guard required only one marker,
            // contradicting the existing read-only ISIN search exception.
            // This is only a semantic BACKWARD scroll on a pre-existing,
            // observed Gold product row; never a launcher or order click.
            val marked=nodes.indices.filter { i ->
                listOf(nodes[i].text,nodes[i].description,nodes[i].hint)
                    .any(orderMarkers.first().second::containsMatchIn)
            }
            if(marked.size !in 1..4)return null
            val exact=Regex("(?iu)^(order platzieren|place order)$")
            if(marked.any { i ->
                val n=nodes[i]
                !n.enabled || n.editable || n.containsInput || n.password ||
                    n.sensitive || listOf(n.text,n.description,n.hint,n.row)
                        .filter(String::isNotBlank)
                        .flatMap { it.lines() }.filter(String::isNotBlank)
                        .any { !exact.matches(normalized(it)) }
            })return null
            val actionable=marked.filter { canClick(nodes[it]) }
            if(actionable.size!=1)return null
            // Genuine order forms cannot be reclassified because they also
            // happen to contain a harmless global launcher elsewhere.
            val form=goldResearchProtectedForm
            if(nodes.any { n ->
                listOf(n.text,n.description,n.hint,n.row)
                    .any { hasActualOrderOrPrivateMarker(it,form) }
            })return null
            fun descends(child:Int,ancestor:Int):Boolean {
                var p=nodes[child].parent;var steps=0
                while(p in nodes.indices && steps++<nodes.size) {
                    if(p==ancestor)return true
                    p=nodes[p].parent
                }
                return false
            }
            val clickableLauncher=actionable.single()
            if(nodes.indices.any { it!=clickableLauncher &&
                    descends(it,clickableLauncher) })return null
            if(marked.any { marker ->
                var p=nodes[marker].parent;var hops=0;var productAncestor=false
                while(p in nodes.indices && hops++<nodes.size) {
                    if(ids.containsMatchIn(nodes[p].text.uppercase()) ||
                        (!(p==0 && nodes[p].parent==-1 && nodes[p].text.isBlank()) &&
                         ids.containsMatchIn(nodes[p].row.uppercase())))
                        productAncestor=true
                    p=nodes[p].parent
                }
                productAncestor ||
                    nodes.indices.any { i -> i!=marker && descends(i,marker) &&
                        (ids.containsMatchIn(nodes[i].text.uppercase()) ||
                         ids.containsMatchIn(nodes[i].row.uppercase()) ||
                         nodes[i].editable || nodes[i].sensitive ||
                         nodes[i].password)
                    }
            })return null
            // The neutralized copies are used ONLY for checking which
            // pre-existing product-scoped list container can scroll backward.
            // Node indices remain identical; no synthetic clickable element.
            readOnlyNodes=nodes.mapIndexed { i,n ->
                if(i in marked)n.copy(text="",description="",hint="",row="",
                    clickable=false,clickAction=false) else n
            }
            if(protection(readOnlyNodes)!=null)return null
        }
        val visible=captureGoldList(readOnlyNodes,true)
        if(visible.kind!=Kind.COLLECT || visible.isins.isEmpty() ||
            visible.isins.any { it !in localCandidates }) return null
        val candidates=backwardIndices.filter { i ->
            i in nodes.indices && nodes[i].enabled &&
                !nodes[i].editable && !nodes[i].containsInput &&
                !nodes[i].password && !nodes[i].sensitive &&
                visible.isins.any { nodes[i].row.contains(it) }
        }
        return innermost(nodes,candidates).singleOrNull()
    }

    /** Continue only an already captured Top Results list. The search header may
     * scroll out of the accessibility tree. A synthetic context node is used only
     * for policy validation; no action can target it or any product row. */
    fun captureGoldList(nodes: List<Node>, continuing: Boolean, fullPage: Boolean = false): Action {
        // DEGIRO's WebView may draw the selected tab without exposing Android's
        // selected/checked flag. A captured Top Results page is stronger evidence.
        val tabs=innermost(nodes,nodes.indices.filter { nodes[it].enabled && normalized(nodes[it].text).equals("Hebelprodukte",true) })
        val topResults=nodes.any { normalized(it.text).equals("Top Ergebnisse",true) }
        val verifiedFullHeading=fullPage && nodes.any { !canClick(it) &&
            normalized(it.text).equals("Alle Ergebnisse in Hebelprodukte",true) }
        if((tabs.size!=1 && !verifiedFullHeading) ||
            !(verifiedFullHeading || tabs.size==1 && (nodes[tabs.single()].selected || continuing || topResults)))
            return discoverGold(nodes)
        val context=if(continuing && nodes.none { it.editable })
            nodes + Node("Gold",id="search-input",editable=true) else nodes
        val action=navigate(context,"Gold",true,{ null },captureAll=true)
        if(context !== nodes && action.kind !in setOf(Kind.COLLECT,Kind.BLOCK))
            return Action(Kind.WAIT,code="GOLD_IDENTITIES_MISSING")
        return action
    }
    /**
     * Only the isolated `Alle Ergebnisse in Hebelprodukte` link from a real
     * Gold search may be selected. Never tap a card/wrapper containing K/V,
     * an order launcher or an unverified search input. This is a read-only
     * navigation target, not a product or trading action.
     */
    /** Observation only: a visible Top-Ergebnisse link must never be silently
     * treated as the complete catalog when Android omits click metadata. */
    fun fullGoldResultsLinkVisible(nodes: List<Node>): Boolean =
        nodes.any { normalized(it.text).equals("Top Ergebnisse", true) } &&
        nodes.any { n -> !n.editable && !n.password && !n.sensitive &&
            listOf(n.text,n.description,n.hint).any { value ->
                Regex("(?iu)^Alle Ergebnisse in Hebelprodukte(?:\\s*[›»→>])?$")
                    .matches(normalized(value))
            }
        }

    /** The original Samsung Gold results link currently opens the unfiltered
     * global Turbos directory. Use the EXISTING, read-only Gold preview
     * capture/scroll path instead of activating that link. This verifies only
     * the search context, NOT a complete ten-row catalog; the server retains
     * its strict ten-complete-original-rows requirement. */
    fun preferGoldPreviewRead(nodes: List<Node>): Boolean =
        fullGoldResultsLink(nodes)!=null &&
            nodes.any { normalized(it.text).equals("Top Ergebnisse",true) }

    fun fullGoldResultsLink(nodes: List<Node>): Int? {
        if (nodes.size > 500 ||
            nodes.count { normalized(it.text).equals("Top Ergebnisse", true) } != 1 ||
            nodes.count { normalized(it.text).equals("Hebelprodukte", true) } != 1) return null
        // Reuse the existing narrowly scoped launcher isolation: an unrelated
        // exact global 'Order platzieren' button may coexist with a Gold search.
        // An order form, a second launcher, a password or any other input still
        // blocks this path. Never click the neutralized launcher.
        val clean = when (protection(nodes)) {
            null -> nodes
            "PROTECTED_ORDER_CONFIRM" -> productSearchWithoutLauncher(nodes) ?: return null
            else -> return null
        }
        if (protection(clean) != null) return null
        val inputs = clean.filter { it.editable }
        if (inputs.size != 1 || !inputs.single().enabled ||
            inputs.single().text != "Gold" || !search(inputs.single())) return null
        val label = "Alle Ergebnisse in Hebelprodukte"
        // A Samsung WebView may expose the *visible* exact label and chevron
        // without a clickable flag. The existing bounded semantic gesture can
        // tap its measured text bounds; no new coordinate or remote click path.
        fun linkText(value: String) = normalized(value)
            .replace(Regex("[\\s]*[›»→>]$"), "").trim()
        fun chevron(value: String) = Regex("[›»→>]$").containsMatchIn(normalized(value))
        val candidates = clean.indices.filter { index ->
            val n = clean[index]
            val values = listOf(n.text, n.description, n.hint, n.row)
                .map(::linkText).filter(String::isNotBlank)
            n.enabled && !n.editable && !n.containsInput &&
                !n.password && !n.sensitive && values.isNotEmpty() &&
                values.all { it.equals(label, true) } &&
                // A single exact visible title is sufficient for the EXISTING
                // bounded semantic gesture. Samsung can expose its chevron as
                // an independent sibling, not an Android click flag or text.
                // Require the same strict row isolation for text-only targets.
                (canClick(n) || listOf(n.text,n.description,n.row).any(::chevron) ||
                 normalized(n.text).equals(label,true))
        }
        fun below(child:Int,ancestor:Int):Boolean {
            var p=nodes[child].parent;var steps=0
            while(p in nodes.indices && steps++<nodes.size) {
                if(p==ancestor)return true
                p=nodes[p].parent
            }
            return false
        }
        // Prefer one already validated clickable wrapper when every other
        // exact-label candidate is its own text descendant. Otherwise a
        // text-only label stays individually tappable, but unrelated duplicate
        // labels remain ambiguous and are never selected by list order.
        val clickable=candidates.filter { canClick(clean[it]) }
        val chosen=if(clickable.size==1 && candidates.all {
                it==clickable.single() || below(it,clickable.single())
            }) clickable.single()
            else innermost(clean,candidates).singleOrNull() ?: return null
        // Never treat a link nested in the launcher (or the launcher nested
        // inside a link's wrapper) as an independent informational target.
        if(clean !== nodes) {
            val launcher=nodes.indices.filter { i ->
                listOf(nodes[i].text,nodes[i].description,nodes[i].hint)
                    .any { normalized(it).equals("Order platzieren",true) ||
                           normalized(it).equals("Place order",true) }
            }.singleOrNull() ?: return null
            if(chosen==launcher || below(chosen,launcher) || below(launcher,chosen))return null
        }
        return chosen
    }

    /** DEGIRO may navigate the Gold search CTA to its unfiltered global
     * Structured Products > Turbos directory. That directory is NOT a Gold
     * search result, even though some instruments have highlighted GOLD text.
     * This is a read-only shape classifier, never permission to interact with
     * the generic directory or to infer missing product identities. */
    fun genericTurboDirectory(nodes: List<Node>): Boolean {
        if(nodes.size>500 ||
            nodes.any { it.editable || it.containsInput || it.password || it.sensitive })return false
        // An unrelated global 'Order platzieren' button on Markets can appear
        // in accessibility even on a purely informational Turbo directory.
        // Ignore ONLY one exact, separately clickable leaf launcher for the
        // purpose of identifying the directory and issuing one guarded BACK.
        // Never allow a trade input, confirmation, nested/compound launcher,
        // unknown order marker, credential or other protected screen here.
        val cleaned=when(protection(nodes)) {
            null -> nodes
            "PROTECTED_ORDER_CONFIRM" -> {
                val marked=nodes.indices.filter { i ->
                    listOf(nodes[i].text,nodes[i].description,nodes[i].hint)
                        .any(orderMarkers.first().second::containsMatchIn)
                }
                val index=marked.singleOrNull() ?: return false
                val launcher=nodes[index]
                val exact=Regex("(?iu)^(order platzieren|place order)$")
                if(!canClick(launcher) ||
                    listOf(launcher.text,launcher.description,launcher.hint)
                        .filter(String::isNotBlank).any { !exact.matches(normalized(it)) } ||
                    launcher.row.lines().filter(String::isNotBlank)
                        .any { !exact.matches(normalized(it)) })return false
                fun inside(child:Int,ancestor:Int):Boolean {
                    var parent=nodes[child].parent;var hops=0
                    while(parent in nodes.indices && hops++<nodes.size) {
                        if(parent==ancestor)return true
                        parent=nodes[parent].parent
                    }
                    return false
                }
                if(nodes.indices.any { it!=index && inside(it,index) })return false
                var parent=launcher.parent;var hops=0
                while(parent in nodes.indices && hops++<nodes.size) {
                    if(ids.containsMatchIn(nodes[parent].text.uppercase()))return false
                    parent=nodes[parent].parent
                }
                nodes.mapIndexed { i,n -> if(i==index) Node("") else n }
                    .takeIf { protection(it)==null } ?: return false
            }
            else -> return false
        }
        val labels=cleaned.map { normalized(it.text) }
        fun has(value:String)=labels.any { it.equals(value,true) }
        val count=Regex("(?iu)\\b[0-9][0-9., ]*\\s+von\\s+[0-9][0-9., ]*\\s+turbos\\s+verfügbar\\b")
        return has("Hebelprodukte") && has("Turbos") &&
            (has("Strukturierte Produkte") || has("Zertifikate")) &&
            labels.any(count::containsMatchIn) &&
            !has("Top Ergebnisse")
    }

    /** Distinguish an unfiltered DEGIRO Turbo directory from a verified Gold
     * full-list result. In an explicitly owner-started full Gold-list session
     * ONE local BACK can leave the proven safe informational Turbo directory,
     * including when DEGIRO was already parked there before Bob started.
     * The returned screen still has to pass safeGoldSearchRecovery; an
     * unrelated page, second directory or protected view stops the reader.
     * GOLD highlighted inside a Turbo row is NEVER proof of a Gold filter. */
    enum class GenericTurboRecovery { NOT_GENERIC, RETURN_ONCE, RETURN_FROM_START, RETURN_STUCK }
    fun genericTurboRecovery(nodes: List<Node>, goldContextVerified: Boolean,
                             backAlreadySent: Boolean): GenericTurboRecovery {
        if(!genericTurboDirectory(nodes))return GenericTurboRecovery.NOT_GENERIC
        if(backAlreadySent)return GenericTurboRecovery.RETURN_STUCK
        return if(goldContextVerified) GenericTurboRecovery.RETURN_ONCE
            else GenericTurboRecovery.RETURN_FROM_START
    }

    /** Full-list evidence only after that exact link was activated during this
     * same bounded, unlocked session. A visible top-results header or the old
     * link means navigation has NOT been demonstrated. */
    fun fullGoldResultsView(nodes: List<Node>): Boolean {
        if (nodes.size > 500 || protection(nodes) != null ||
            genericTurboDirectory(nodes) ||
            nodes.any { normalized(it.text).equals("Top Ergebnisse", true) }) return false
        val heading = nodes.any { !canClick(it) &&
            normalized(it.text).equals("Alle Ergebnisse in Hebelprodukte", true) }
        if(nodes.any { canClick(it) &&
            normalized(it.text).equals("Alle Ergebnisse in Hebelprodukte", true) } ||
            (!heading && nodes.count { normalized(it.text).equals("Hebelprodukte", true) } != 1))
            return false
        val inputs = nodes.filter { it.editable }
        if (inputs.size > 1 || inputs.any { !search(it) || it.text != "Gold" }) return false
        return captureGoldList(nodes, true, fullPage=true).let {
            it.kind == Kind.COLLECT && it.isins.isNotEmpty()
        }
    }

    /** Search pages retain the global order launcher. Recognize only its exact,
     * isolated label beside one explicitly labelled product input. Keep indexes
     * unchanged and re-run every protection against the remaining nodes. */
    enum class LauncherIssue { NONE, INPUT_COUNT, INPUT_DISABLED, INPUT_LABEL, MARKER_COUNT,
        LAUNCHER_UNSAFE, LAUNCHER_LABEL, LAUNCHER_ROW, RELATED_TARGETS }
    fun launcherSearchIssue(nodes: List<Node>): LauncherIssue {
        var issue=LauncherIssue.NONE
        productSearchWithoutLauncher(nodes) { issue=it }
        return issue
    }
    private fun productSearchWithoutLauncher(nodes: List<Node>, rejected: (LauncherIssue) -> Unit = {}): List<Node>? {
        fun reject(issue: LauncherIssue): List<Node>? { rejected(issue); return null }
        val inputs=nodes.filter { it.editable }
        if (inputs.size != 1) return reject(LauncherIssue.INPUT_COUNT)
        if (!inputs.single().enabled) return reject(LauncherIssue.INPUT_DISABLED)
        val input=inputs.single()
        // Use the same semantic input identity as navigationTree and the normal
        // query path: Android may expose a search resource ID or short hint.
        // User-entered text alone never establishes a search input here.
        if (!isSearchInput(input.id,input.description,input.hint)) return reject(LauncherIssue.INPUT_LABEL)
        val marked=nodes.indices.filter { i ->
            listOf(nodes[i].text,nodes[i].description,nodes[i].hint).any(orderMarkers.first().second::containsMatchIn)
        }
        // Samsung may expose ONE real global order launcher alongside a
        // passive duplicate accessibility text label. Never permit two
        // actionable order buttons, or a non-exact duplicate/aggregate form.
        if(marked.size !in 1..4) return reject(LauncherIssue.MARKER_COUNT)
        val index=marked.filter { canClick(nodes[it]) }.singleOrNull()
            ?: return reject(LauncherIssue.MARKER_COUNT)
        val launcher=nodes[index]
        val exact=Regex("(?iu)^(order platzieren|place order)$")
        for(passiveIndex in marked.filter { it!=index }) {
            val passive=nodes[passiveIndex]
            if(passive.clickable || passive.clickAction || passive.editable ||
               passive.containsInput || passive.password || passive.sensitive)
                return reject(LauncherIssue.MARKER_COUNT)
            if(listOf(passive.text,passive.description,passive.hint,passive.row)
                    .filter(String::isNotBlank)
                    .any { !exact.matches(normalized(it)) })
                return reject(LauncherIssue.LAUNCHER_LABEL)
        }
        if (!canClick(launcher) || launcher.editable || launcher.containsInput || launcher.password || launcher.sensitive) return reject(LauncherIssue.LAUNCHER_UNSAFE)
        if (listOf(launcher.text,launcher.description,launcher.hint).filter(String::isNotBlank)
                .any { !exact.matches(normalized(it)) }) return reject(LauncherIssue.LAUNCHER_LABEL)
        if (launcher.row.lines().filter(String::isNotBlank).any { !exact.matches(normalized(it)) })
            return reject(LauncherIssue.LAUNCHER_ROW)
        // The search must not be nested in the launcher (or vice versa).
        fun below(child: Int, ancestor: Int): Boolean {
            var cursor=nodes[child].parent
            var steps=0
            while(cursor in nodes.indices && steps++ < nodes.size) {
                if(cursor==ancestor) return true
                cursor=nodes[cursor].parent
            }
            return false
        }
        val inputIndex=nodes.indexOf(input)
        if(marked.any { below(inputIndex,it) || below(it,inputIndex) })
            return reject(LauncherIssue.RELATED_TARGETS)
        if(nodes.indices.any { it!=index && below(it,index) })
            return reject(LauncherIssue.LAUNCHER_UNSAFE)
        return nodes.mapIndexed { i,n -> if(i in marked) Node("") else n }
    }
    // DEGIRO also labels BNP knock-out rows "GOLD Unlimited Long/Short".
    // Require the issuer, direction and explicit SL/STR/R terms; "Unlimited"
    // alone must never make an unrelated certificate a Gold KO candidate.
    private fun unlimitedGoldRow(value: String): Boolean = Regex(
        "(?iu)^BNP\\s+GOLD\\s+Unlimited\\s+(?:Long|Short)\\s+SL\\s+\\d+(?:[.,]\\d+)?\\s+STR\\s+\\d+(?:[.,]\\d+)?\\s+R\\s+\\d+(?:[.,]\\d+)?\\b"
    ).containsMatchIn(value.trim())

    private fun navigate(nodes: List<Node>, target: String, discovery: Boolean, lookupSymbol: (String) -> String?, captureAll: Boolean = false, symbolProbe: Boolean = false, searchOnly: Boolean = false, categoryTapped: Boolean = false): Action {
        if (nodes.size > 500) return Action(Kind.BLOCK, code="INVALID_VIEW")
        if (ConnectionErrorPolicy.errorPage(nodes.flatMap { listOf(it.text,it.description) }))
            return Action(Kind.BLOCK,code="CONNECTION_ERROR")
        protection(nodes)?.let { cause ->
            if (cause == "PROTECTED_ORDER_CONFIRM") {
                if(!discovery) {
                    if(detailLauncherIndex(nodes,target,symbolProbe=symbolProbe)!=null) return Action(Kind.READ)
                    // After finishing one item, leave only a separately validated
                    // product page before searching for the next requested ISIN.
                    val current=nodes.flatMap { n -> ids.findAll(n.text.uppercase()).map { it.value }.toList() }
                        .toSet().singleOrNull()
                    // Recent-search lists contain other product ISINs but
                    // are not the opened detail of that product. A synthetic
                    // detail label in the same tree must not trigger BACK.
                    val recentList=nodes.any { normalized(it.text).equals("ZULETZT",true) } ||
                        nodes.any { normalized(it.text).equals("Nach Produkttyp durchsuchen",true) }
                    if(!recentList && current!=null && current!=target &&
                        detailLauncherIndex(nodes,current)!=null)
                        return Action(Kind.BACK)
                }
                marketSearchBesideLauncher(nodes)?.let { return Action(Kind.SEARCH,it) }
                recentMarketSearchBesideLauncher(nodes)?.let { return Action(Kind.SEARCH,it) }
                productSearchWithoutLauncher(nodes)?.let { searchNodes ->
                    val action=navigate(searchNodes,target,discovery,lookupSymbol,captureAll,symbolProbe,searchOnly,categoryTapped)
                    if(action.kind in setOf(Kind.FOCUS,Kind.QUERY,Kind.SUBMIT,Kind.CATEGORY,Kind.CATEGORY_SCROLL,Kind.RESULT,Kind.COLLECT,Kind.WAIT)) return action
                }
            }
            return Action(Kind.BLOCK, code=cause)
        }
        val inputs = nodes.indices.filter { nodes[it].editable && search(nodes[it]) }
        if (inputs.size > 1) return Action(Kind.WAIT, code="SEARCH_AMBIGUOUS")
        if (inputs.size == 1) {
            val i = inputs.single()
            if (!nodes[i].enabled) return Action(Kind.WAIT,code="SEARCH_NOT_ACTIONABLE")
            if (nodes[i].text != target) return Action(if(nodes[i].focused) Kind.QUERY else Kind.FOCUS, i)
            if (discovery) {
                if (searchOnly) {
                    val category = goldCategory(nodes)
                    if (category?.code == "CATEGORY_RESULTS_PENDING")
                        return Action(Kind.COLLECT,code="LEVERAGE_SEARCH_READY")
                    if (categoryTapped) {
                        // Some DEGIRO WebViews omit selected state. A fresh results
                        // page may finish navigation, but must not claim selection verified.
                        if (category?.kind == Kind.CATEGORY && nodes.any { normalized(it.text).equals("Top Ergebnisse",true) })
                            return Action(Kind.COLLECT,code="LEVERAGE_SEARCH_TAPPED")
                        return Action(Kind.WAIT,code="CATEGORY_RESULTS_PENDING")
                    }
                    return category ?: Action(if(nodes[i].imeEnter) Kind.SUBMIT else Kind.WAIT,index=i,code="CATEGORY_MISSING")
                }
                // Only visible, explicit identities in Gold leverage-product rows.
                // This is a bounded candidate sample, never a complete catalog or
                // proof of the underlying, quote freshness, or trade approval.
                val candidates=nodes.filter { it.enabled && !it.editable && !it.containsInput && (!captureAll || it.captureComplete) }.mapNotNull { n ->
                    val row=n.row
                    val found=ids.findAll(row.uppercase()).map { it.value }.toSet().singleOrNull()
                    found?.takeIf { SeriesEvidence.validIsin(it) &&
                        Regex("(?iu)\\b(gold|xau)\\b").containsMatchIn(row) &&
                        (Regex(if(captureAll) "(?iu)\\b(turbo|knock[ -]?out|mini[ -]?(future|long|short)|faktor|factor|constant\\s+leverage)\\b" else "(?iu)\\b(turbo|knock[ -]?out|mini[ -]?(future|long|short))\\b").containsMatchIn(row) || unlimitedGoldRow(row)) &&
                        !Regex(if(captureAll) "(?iu)\\b(kauf|kaufen|verkauf|verkaufen|buy|sell|order)\\b" else "(?iu)\\b(faktor|factor|kauf|kaufen|verkauf|verkaufen|buy|sell|order)\\b").containsMatchIn(row) }
                }.distinct().take(12)
                if(candidates.isNotEmpty()) return Action(Kind.COLLECT,isins=candidates)
                goldCategory(nodes)?.let { return it }
                return Action(if(nodes[i].imeEnter) Kind.SUBMIT else Kind.WAIT,index=i,code="GOLD_IDENTITIES_MISSING")
            }
            val candidates = nodes.indices.filter { j ->
                val n = nodes[j]
                canClick(n) && !n.editable && !n.containsInput && ids.findAll(n.row.uppercase()).map { it.value }.toSet() == setOf(target) &&
                    !Regex("(?iu)\\b(kauf|verkauf|buy|sell|order)\\b").containsMatchIn(n.row)
            }
            val smallest = candidates.minByOrNull { nodes[it].row.length }
            return if (smallest == null) Action(if(nodes[i].imeEnter) Kind.SUBMIT else Kind.WAIT,index=i, code="RESULT_MISSING") else Action(Kind.RESULT, smallest)
        }
        val visibleIds = nodes.filterNot { it.editable }.flatMap { ids.findAll(it.text.uppercase()).map { m -> m.value }.toList() }.toSet()
        val detail = nodes.any { Regex("(?iu)^(übersicht|overview|kursdaten|produktdetails)$").matches(it.text.trim()) }
        if (symbolProbe && visibleIds.isEmpty() && ProductSymbolMemory.detailSymbol(nodes.map { it.text })!=null) return Action(Kind.READ)
        if (visibleIds == setOf(target) && detail) return Action(Kind.READ)
        // A known symbol may open the bounded page reader, but cannot publish
        // quotes. That reader still requires a real visible ISIN before export.
        // Use individual non-input labels, never aggregate rows or search results.
        if (detail && visibleIds.isEmpty() && ProductSymbolMemory.resolveTexts(
                nodes.filterNot { it.editable || it.containsInput }.map { it.text }, lookupSymbol) == target)
            return Action(Kind.READ)
        // Some accessibility trees put the search label on a child of the clickable icon.
        // Accept only a single exact search label; never an aggregate page/list row.
        val buttons = innermost(nodes, nodes.indices.filter {
            val n=nodes[it]
            canClick(n) && !n.containsInput && (search(n) || (n.text.isBlank() && rowSearch(n)))
        })
        // Markets exposes both a toolbar magnifier and the explicitly labelled
        // product-search bar. Prefer that unique bar over generic search icons.
        val explicit=buttons.filter { index ->
            val n=nodes[index]
            listOf(n.text,n.description,n.hint,n.row).any {
                normalized(it).equals("Mit Namen, ISIN oder Symbol suchen",ignoreCase=true)
            }
        }
        if(explicit.size==1) return Action(Kind.SEARCH,explicit.single())
        if (buttons.size == 1) return Action(Kind.SEARCH, buttons.single())
        if (buttons.size > 1) return Action(Kind.WAIT, code="SEARCH_AMBIGUOUS")
        return if (detail) Action(Kind.BACK) else Action(Kind.WAIT, code=when {
            nodes.any { search(it) || rowSearch(it) } -> "SEARCH_NOT_ACTIONABLE"
            nodes.all { it.text.isBlank() && it.description.isBlank() && it.hint.isBlank() } -> "SEARCH_TREE_EMPTY"
            else -> "SEARCH_MISSING"
        })
    }

    private fun goldCategory(nodes:List<Node>):Action? {
        val labels=setOf("alle","aktien","etfs","anleihen","investmentfonds","hebelprodukte","zertifikate","optionen","futures")
        fun parts(n:Node)=listOf(n.text,n.description,n.hint,n.row).flatMap { it.lines() }
            .map { normalized(it).lowercase() }.filter(String::isNotBlank).distinct()
        fun safe(n:Node)=n.enabled && !n.editable && !n.containsInput && !n.password && !n.sensitive
        val tabs=innermost(nodes,nodes.indices.filter { safe(nodes[it]) && canClick(nodes[it]) && parts(nodes[it])==listOf("hebelprodukte") })
        if(tabs.size>1) return Action(Kind.WAIT,code="CATEGORY_AMBIGUOUS")
        tabs.singleOrNull()?.let { return if(nodes[it].selected) Action(Kind.WAIT,code="CATEGORY_RESULTS_PENDING") else Action(Kind.CATEGORY,it) }
        val strips=innermost(nodes,nodes.indices.filter {
            val n=nodes[it];val names=parts(n)
            safe(n) && n.scrollRight && names.size>=2 && names.all { name -> name in labels }
        })
        return when(strips.size) {
            1 -> Action(Kind.CATEGORY_SCROLL,strips.single())
            0 -> null
            else -> Action(Kind.WAIT,code="CATEGORY_STRIP_AMBIGUOUS")
        }
    }
}

