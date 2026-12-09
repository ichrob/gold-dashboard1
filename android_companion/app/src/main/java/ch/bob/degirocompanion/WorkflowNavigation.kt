package ch.bob.degirocompanion

/** Confirm the named register by its selected control or by the DEGIRO destination view. */
internal object WorkflowNavigation {
    const val TEST_DURATION_MS = 600_000L
    // Only an already authorized passive Favorites test may discard a stale
    // same-app frame. A missing root or a different app is not a retry permit.
    fun staleFavoritesWindow(repairTab:Boolean, semanticSafe:Boolean, frame:WorkflowFrame,
        currentApp:String?, currentWindow:Int?):Boolean =
        repairTab && semanticSafe && frame.app==WorkflowAppRoute.DEGIRO &&
            currentApp==frame.app && currentWindow!=null && currentWindow!=frame.window
    // Closed diagnostic vocabulary; never export labels, identifiers or bounds.
    fun actionContextEvidence(hasTarget:Boolean, rootPresent:Boolean, expectedApp:String,
        expectedWindow:Int, currentApp:String?, currentWindow:Int?):Set<String> = buildSet {
        if (!hasTarget) add("ACTION_TARGET_MISSING")
        if (!rootPresent) add("ACTION_ROOT_MISSING")
        else {
            if (currentApp!=expectedApp) add("ACTION_APP_CHANGED")
            if (currentWindow!=expectedWindow) add("ACTION_WINDOW_CHANGED")
        }
    }
    fun nodeLabel(text: CharSequence?, hint: CharSequence?, description: CharSequence?): String {
        val label = text?.takeUnless { it.isBlank() } ?: hint?.takeUnless { it.isBlank() } ?: description
        return label?.take(500)?.toString().orEmpty()
    }

    fun marketPage(frame: WorkflowFrame) = frame.contains("Märkte") && frame.contains("News") && frame.contains("Terminkalender") &&
        frame.contains("Indizes") && frame.contains("Mit Namen, ISIN oder Symbol suchen") && !frame.contains("Produkt suchen")

    // This is a read-only classification for the explicitly requested Favorites tab.
    // It never makes a different button, order, credential or destructive action executable.
    private val formMarker = Regex("(?iu)order bestätigen|confirm order|orderzusammenfassung|orderdetails|orderübersicht|orderart|ordertyp|limitpreis|stückzahl|anzahl kaufen|order summary")
    private val identityMarker = Regex("(?iu)passwort|password|passcode|\\bpin\\b|\\btan\\b|anmelden|sign in|log.?in|fingerabdruck|biometric")
    enum class Region { OUTSIDE, OVERLAP, UNKNOWN }
    data class NavigationBox(val left:Int,val top:Int,val right:Int,val bottom:Int) {
        val valid get() = left < right && top < bottom
        val width get() = right-left
        val height get() = bottom-top
        val centerX get() = left+width/2
        val centerY get() = top+height/2
        fun contains(other:NavigationBox) = valid && other.valid && left<=other.left &&
            top<=other.top && right>=other.right && bottom>=other.bottom
        fun intersects(other:NavigationBox) = valid && other.valid && left<other.right &&
            other.left<right && top<other.bottom && other.top<bottom
    }
    fun navigationRegion(window:NavigationBox, control:NavigationBox, focused:Boolean):Region {
        if (focused || !window.contains(control)) return Region.UNKNOWN
        val strip=window.copy(top=window.top+(window.bottom-window.top)*3/4)
        return if (control.intersects(strip)) Region.OVERLAP else Region.OUTSIDE
    }
    private val isolatedMarketControls=setOf("kaufen","verkaufen","buy","sell","order platzieren","place order","alle löschen","clear all")
    private fun ordinaryMarketAction(raw:WorkflowFrame,node:WorkflowNode,area:Region):Boolean {
        val label=LocalWorkflow.normalize(node.label)
        if (node.editable || node.password) return false
        val recent=raw.contains("Nach Produkttyp durchsuchen") || (raw.contains("Zuletzt") && raw.contains("Alle löschen"))
        val launcher=label in setOf("order platzieren","place order")
        val launcherCount=if(launcher) raw.nodes.count { LocalWorkflow.normalize(it.label) in setOf("order platzieren","place order") } else 0
        return label in setOf("order","orders") ||
            (recent && label=="alle löschen") ||
            (recent && launcher && launcherCount==1) ||
            (!node.clickable && label in setOf("kaufen","verkaufen","buy","sell")) ||
            (node.clickable && label in isolatedMarketControls && area==Region.OUTSIDE && (!launcher || launcherCount==1))
    }
    // A closed diagnostic vocabulary, never the original label, identifier or coordinates.
    // Report blockers, not every unrelated action that happens to be visible.
    fun actionEvidence(raw:WorkflowFrame, includeAllowed:Boolean=false, region:(Int)->Region):Set<String> = buildSet {
        for ((i,node) in raw.nodes.withIndex()) {
            if (!node.clickable || !LocalWorkflow.privateCaptureLabel(node.label)) continue
            val label=LocalWorkflow.normalize(node.label)
            if (label in setOf("order","orders") || (!includeAllowed && ordinaryMarketAction(raw,node,region(i)))) continue
            val family=when {
                identityMarker.containsMatchIn(label) -> "IDENTITY"
                formMarker.containsMatchIn(label) -> "FORM"
                label in setOf("kaufen","verkaufen","buy","sell") -> "TRADE"
                label in setOf("order platzieren","place order") -> "LAUNCHER"
                label in setOf("alle löschen","clear all") -> "CLEAR"
                else -> "OTHER"
            }
            add("VISUAL_ACTION_"+family)
            add("VISUAL_ACTION_REGION_"+region(i).name)
        }
    }
    fun marketVisualBlock(raw: WorkflowFrame, region:(Int)->Region = { Region.UNKNOWN }): String? {
        if (raw.app != WorkflowAppRoute.DEGIRO || !marketPage(raw) || !raw.contains("Portfolio"))
            return "VISUAL_MARKET_MISSING"
        if (LocalWorkflow.protected(raw)) return "VISUAL_PROTECTED"
        if (LoginDialogPolicy.modalEvidence(raw.nodes.map { it.label }.toSet()) ||
            raw.nodes.any { formMarker.containsMatchIn(it.label) || identityMarker.containsMatchIn(it.label) ||
                VerificationChallenge.detected(it.label) }) return "VISUAL_FORM_BLOCK"
        // Only the exact empty Markets search prompt is a recognized non-secret editor.
        // The device service additionally requires it to be unfocused and outside the OCR strip.
        if (raw.nodes.any { it.editable && (LocalWorkflow.normalize(it.label) != "mit namen, isin oder symbol suchen" ||
                it.inputValue != "") }) return "VISUAL_INPUT_BLOCK"
        for ((i,node) in raw.nodes.withIndex()) {
            if (!LocalWorkflow.privateCaptureLabel(node.label)) continue
            // Recognized independent market controls may coexist with the bottom
            // navigation; none becomes a target of the Favorites task.
            if (ordinaryMarketAction(raw,node,region(i))) continue
            return if (node.clickable) "VISUAL_ACTION_BLOCK" else "VISUAL_LABEL_BLOCK"
        }
        return null
    }

    // Re-evaluation of the existing, uniquely labelled semantic Favorites action.
    // This does not authorize screenshots or gestures when the visual policy blocks them.
    fun semanticRetryEligible(raw:WorkflowFrame,resolved:WorkflowFrame,region:(Int)->Region):Boolean {
        if (raw.app!=WorkflowAppRoute.DEGIRO || raw.app!=resolved.app || raw.window!=resolved.window ||
            raw.nodes.size!=resolved.nodes.size || LocalWorkflow.protected(resolved)) return false
        val tab=resolved.nodes.withIndex().filter { isTab(it.value.label) && it.value.clickable }.singleOrNull() ?: return false
        val original=raw.nodes[tab.index]
        if (!original.clickable || original.editable || original.password || tab.value.editable ||
            tab.value.password || tab.value.selected) return false
        val block=marketVisualBlock(raw,region)
        if (block==null) return true
        if (block!="VISUAL_ACTION_BLOCK") return false
        // Only a single exact launcher elsewhere in the tree may explain the
        // visual veto. Do not interact with it or reinterpret an unknown label.
        val blockers=raw.nodes.withIndex().filter {
            LocalWorkflow.privateCaptureLabel(it.value.label) && !ordinaryMarketAction(raw,it.value,region(it.index))
        }
        val launcher=blockers.singleOrNull()?.value ?: return false
        return launcher.clickable && !launcher.editable && !launcher.password &&
            LocalWorkflow.normalize(launcher.label) in setOf("order platzieren","place order") &&
            raw.nodes.count { LocalWorkflow.normalize(it.label) in setOf("order platzieren","place order") }==1
    }

    // A target-only alternative, NOT a relaxation of the whole-strip policy.
    // The exact launcher and the actual Favorites button must be disjoint.
    // All other competing clickables and sensitive elements stay outside the crop.
    data class FocusedPlan(val window:Int,val targetIndex:Int,val target:NavigationBox,
        val launcher:NavigationBox,val markets:NavigationBox,val portfolio:NavigationBox,
        val layoutProof:List<Pair<Int,NavigationBox>> = emptyList(),
        val captureArea:NavigationBox = target, val parts:List<NavigationBox> = listOf(target))
    data class FocusedCheck(val plan:FocusedPlan?=null,val code:String="FOCUSED_VISUAL_CONTEXT",
        val evidence:Set<String> = emptySet())
    /** Actual Android parent links and capabilities; missing evidence never
     * identifies a layout as harmless. No class or node label is exported. */
    enum class BlockKind { LAYOUT, WEB, WIDGET, OTHER }
    data class NodeStructure(val parent:Int,val layoutOnly:Boolean,
        val kind:BlockKind=BlockKind.OTHER,val clickAction:Boolean?=null)
    private fun ancestorOf(ancestor:Int,child:Int,structure:List<NodeStructure>):Boolean {
        var cursor=child
        val seen=mutableSetOf<Int>()
        while (cursor in structure.indices && seen.add(cursor)) {
            val parent=structure[cursor].parent
            if (parent==ancestor) return true
            cursor=parent
        }
        return false
    }
    private fun passiveLayout(index:Int,target:Int,raw:WorkflowFrame,boxes:List<NavigationBox>,
        focused:Set<Int>,structure:List<NodeStructure>):Boolean {
        if (structure.size!=raw.nodes.size || index in focused) return false
        val node=raw.nodes[index]
        return structure[index].layoutOnly && structure[index].clickAction!=true && node.label.isBlank() &&
            !node.editable && !node.password && !node.selected &&
            ((ancestorOf(index,target,structure) && boxes[index].contains(boxes[target])) ||
             (ancestorOf(target,index,structure) && boxes[target].contains(boxes[index])))
    }
    // Join only fragments on one OCR line when the entire line spells a tab name.
    fun ocrTabFragmentCount(words: List<String>): Int {
        val exact = words.count(::isTab)
        if (exact > 0) return exact
        return if (words.size in 2..3 && words.all { it.isNotBlank() } && isTab(words.joinToString(""))) 1 else 0
    }

    /** A visible caption can validate the icon's location, but can never supply a tap point. */
    fun starAboveCaption(star: Int, caption: Int, width: Int): Boolean =
        width > 0 && star >= 0 && (caption < 0 ||
            (star / width < caption / width && kotlin.math.abs(star % width - caption % width) <= maxOf(4, width / 5)))

    enum class TapMethod { LABEL, CENTER, UPPER_INTERIOR, STAR }
    data class TapPoint(val method:TapMethod,val x:Int,val y:Int)
    /** New OCR proof per attempt. Candidate points stay entirely inside the
     * already isolated tab, with no fixed device coordinates or star guess.
     * The upper interior is considered only when the word occupies the lower
     * portion of that same button. It is not a claim of icon recognition.
     */
    fun focusedTapPoints(plan:FocusedPlan,word:NavigationBox):List<TapPoint> {
        val target=plan.target
        if (!target.contains(word) || target.width<16 || target.height<16) return emptyList()
        val inset=maxOf(4,minOf(target.width,target.height)/12)
        val inner=NavigationBox(target.left+inset,target.top+inset,target.right-inset,target.bottom-inset)
        if (!inner.valid || plan.launcher.intersects(target)) return emptyList()
        val points=mutableListOf<TapPoint>()
        fun add(method:TapMethod,x:Int,y:Int) {
            if (x !in inner.left until inner.right || y !in inner.top until inner.bottom) return
            if (points.any { kotlin.math.abs(it.x-x)<inset && kotlin.math.abs(it.y-y)<inset }) return
            points.add(TapPoint(method,x,y))
        }
        add(TapMethod.LABEL,word.centerX,word.centerY)
        if (points.isEmpty()) return emptyList()
        add(TapMethod.CENTER,target.centerX,target.centerY)
        if (word.top>=target.top+target.height/2 && word.top-target.top>=inset*3)
            add(TapMethod.UPPER_INTERIOR,target.centerX,target.top+(word.top-target.top)/2)
        return points
    }
    /** A competing control can leave multiple disjoint-from-control views of the same tab. */
    fun clearFavoritesCrops(current: List<NavigationBox>, excluded: NavigationBox): List<NavigationBox> {
        val candidates = current.flatMap { tab ->
            if (!tab.intersects(excluded)) listOf(tab) else listOf(
                tab.copy(right = minOf(tab.right, excluded.left)),
                tab.copy(left = maxOf(tab.left, excluded.right)),
                tab.copy(bottom = minOf(tab.bottom, excluded.top)),
                tab.copy(top = maxOf(tab.top, excluded.bottom)))
                .filter { tab.contains(it) && !it.intersects(excluded) }
        }.distinct()
        val maximal = candidates.filter { box -> candidates.none { it != box && it.contains(box) } }
        return if (maximal.size > 48) emptyList() else maximal.sortedByDescending { it.width.toLong() * it.height }
    }

    fun focusedVisualCheck(raw:WorkflowFrame,resolved:WorkflowFrame,window:NavigationBox,
        boxes:List<NavigationBox>,focused:Set<Int>,
        structure:List<NodeStructure> = emptyList(), cropAttempt:Int = 0):FocusedCheck {
        val evidence=linkedSetOf<String>()
        val layoutProof=mutableListOf<Pair<Int,NavigationBox>>()
        fun fail(code:String)=FocusedCheck(code=code,evidence=evidence.toSet())
        if (!window.valid || boxes.size!=raw.nodes.size || raw.nodes.size!=resolved.nodes.size)
            return fail("FOCUSED_VISUAL_GEOMETRY")
        fun region(i:Int)=navigationRegion(window,boxes[i],i in focused)
        val marketBlock = marketVisualBlock(raw, ::region)
        if ((marketBlock != null && marketBlock != "VISUAL_ACTION_BLOCK") ||
            !semanticRetryEligible(raw,resolved,::region)) return fail("FOCUSED_VISUAL_CONTEXT")
        val launcherIndex=raw.nodes.indices.filter { LocalWorkflow.normalize(raw.nodes[it].label) in
            setOf("order platzieren","place order") }.singleOrNull() ?: return fail("FOCUSED_VISUAL_CONTEXT")
        if (marketBlock == "VISUAL_ACTION_BLOCK" && region(launcherIndex)!=Region.OVERLAP) return fail("FOCUSED_VISUAL_CONTEXT")
        val i=resolved.nodes.indices.filter { isTab(resolved.nodes[it].label) &&
            resolved.nodes[it].clickable }.singleOrNull() ?: return fail("FOCUSED_VISUAL_CONTEXT")
        val target=boxes[i]
        val launcher=boxes[launcherIndex]
        val stripTop=window.top+window.height*3/4
        if (!window.contains(target) || target.top<stripTop || target.width>window.width/2 ||
            target.height>window.height/4 || i in focused)
            return fail("FOCUSED_VISUAL_GEOMETRY")
        val margin=NavigationBox(target.left-4,target.top-4,target.right+4,target.bottom+4)
        if (launcher.intersects(margin)) {
            if (launcher.intersects(target) && !launcher.contains(target) &&
                structure.getOrNull(launcherIndex)?.clickAction==true)
                evidence.add("FOCUSED_PARTIAL_CLICK_LAUNCHER")
            return fail("FOCUSED_VISUAL_TARGET_OVERLAP")
        }
        val captions=raw.nodes.indices.filter { isTab(raw.nodes[it].label) }
        if (captions.isEmpty() || captions.any { !target.contains(boxes[it]) ||
            raw.nodes[it].editable || raw.nodes[it].password })
            return fail("FOCUSED_VISUAL_GEOMETRY")
        // Neighbor captions are evidence, never additional action targets.
        // A larger clickable tab and its passive caption can have different bounds.
        // Collapse only when the actual parent chain and containment prove one tab.
        fun anchor(labels:Set<String>,left:Boolean):NavigationBox? {
            val side=if(left) "LEFT" else "RIGHT"
            val candidates=raw.nodes.indices.filter { n ->
                val box=boxes[n]
                LocalWorkflow.normalize(raw.nodes[n].label) in labels &&
                    !raw.nodes[n].editable && !raw.nodes[n].password && n !in focused && window.contains(box) &&
                    box.top>=stripTop && box.width<=window.width/2 && box.height<=window.height/4 &&
                    kotlin.math.abs(box.centerY-target.centerY)<=maxOf(box.height,target.height)/2 &&
                    if (left) box.right<=target.left else box.left>=target.right
            }
            if (candidates.isEmpty()) {
                evidence.add("FOCUSED_ANCHOR_"+side+"_MISSING")
                return null
            }
            val distinct=candidates.map { boxes[it] }.distinct()
            if (distinct.size==1) return distinct.single()
            if (structure.size==raw.nodes.size) {
                val outer=candidates.singleOrNull { parent ->
                    raw.nodes[parent].clickable && candidates.all { child ->
                        child==parent || (!raw.nodes[child].clickable &&
                            LocalWorkflow.normalize(raw.nodes[parent].label)==LocalWorkflow.normalize(raw.nodes[child].label) &&
                            ancestorOf(parent,child,structure) && boxes[parent].contains(boxes[child]))
                    }
                }
                if (outer!=null) {
                    evidence.add("FOCUSED_ANCHOR_NESTED")
                    return boxes[outer]
                }
            }
            evidence.add("FOCUSED_ANCHOR_"+side+"_AMBIGUOUS")
            return null
        }
        val markets=anchor(setOf("märkte","markte","markets"),true) ?: return fail("FOCUSED_VISUAL_ANCHORS")
        val portfolio=anchor(setOf("portfolio"),false) ?: return fail("FOCUSED_VISUAL_ANCHORS")
        var crops=listOf(target)
        var hasClippedOverlap=false
        var blocked=0
        fun recordBlock(index:Int) {
            blocked++
            val node=raw.nodes[index]
            val box=boxes[index]
            val info=structure.getOrNull(index)
            if (info!=null) {
                evidence.add("FOCUSED_BLOCK_KIND_"+info.kind.name)
                info.clickAction?.let { evidence.add(if(it) "FOCUSED_BLOCK_HAS_CLICK" else "FOCUSED_BLOCK_NO_CLICK") }
                if (info.parent==WorkflowTree.UNKNOWN_PARENT) evidence.add("FOCUSED_BLOCK_PARENT_UNKNOWN")
            }
            evidence.add(if(node.label.isBlank()) "FOCUSED_BLOCK_UNNAMED" else "FOCUSED_BLOCK_NAMED")
            if(box.contains(target)) evidence.add("FOCUSED_BLOCK_COVERS_TARGET")
            else if(box.intersects(target)) {
                evidence.add("FOCUSED_BLOCK_PARTIAL_TARGET")
                // Correlate label category, actual click capability and partial
                // overlap on the SAME node. This is evidence only, not permission.
                if (info?.clickAction==true) {
                    val label=LocalWorkflow.normalize(node.label)
                    evidence.add(when {
                        label in setOf("märkte","markte","markets","portfolio") -> "FOCUSED_PARTIAL_CLICK_NEIGHBOR"
                        label in setOf("order platzieren","place order") -> "FOCUSED_PARTIAL_CLICK_LAUNCHER"
                        node.label.isBlank() -> "FOCUSED_PARTIAL_CLICK_UNNAMED"
                        else -> "FOCUSED_PARTIAL_CLICK_OTHER_NAMED"
                    })
                }
            }
        }
        for ((index,node) in raw.nodes.withIndex()) {
            if (index==i) continue
            if (!(node.editable || node.password || node.clickable ||
                structure.getOrNull(index)?.clickAction==true || LocalWorkflow.privateCaptureLabel(node.label))) continue
            val box=boxes[index]
            if (!window.contains(box)) {
                // Android can report a clipped scroll item beyond the visible
                // root. A valid, fully disjoint non-sensitive item cannot
                // obstruct this target, even if its bounds are not contained.
                if (box.valid && !box.intersects(margin) && !node.editable &&
                    !node.password && !LocalWorkflow.privateCaptureLabel(node.label) && index !in focused) {
                    evidence.add("FOCUSED_DISJOINT_CLIPPED")
                    continue
                }
                evidence.add("FOCUSED_BLOCK_UNKNOWN_BOUNDS")
                recordBlock(index)
                continue
            }
            if (!box.intersects(margin)) continue
            // A verified adjacent navigation tab can touch the target edge.
            // Its pixels must remain outside the OCR crop and all tap points.
            val label=LocalWorkflow.normalize(node.label)
            if (!box.intersects(target) && !node.editable && !node.password && index !in focused &&
                ((box==markets && label in setOf("märkte","markte","markets")) ||
                 (box==portfolio && label=="portfolio"))) {
                evidence.add("FOCUSED_ADJACENT_ALLOWED")
                continue
            }
            if (passiveLayout(index,i,raw,boxes,focused,structure)) {
                evidence.add("FOCUSED_LAYOUT_ALLOWED")
                layoutProof.add(index to box)
                continue
            }
            // Keep a clear rectangle inside the verified tab. A named unrelated
            // control may clip its edge, but neither OCR nor a gesture may use
            // that control's pixels. The service recomputes this proof before tapping.
            if (structure.size==raw.nodes.size && structure[index].clickAction==true &&
                structure[index].parent!=WorkflowTree.UNKNOWN_PARENT && !ancestorOf(index,i,structure) &&
                !ancestorOf(i,index,structure) && index !in focused && node.label.isNotBlank() &&
                !node.editable && !node.password && !LocalWorkflow.privateCaptureLabel(node.label) &&
                label !in setOf("märkte","markte","markets","portfolio") && !isTab(node.label) &&
                !box.contains(target)) {
                val excluded=NavigationBox(box.left-4,box.top-4,box.right+4,box.bottom+4)
                if (crops.any { it.intersects(excluded) }) {
                    val clear=clearFavoritesCrops(crops,excluded)
                    if (clear.isNotEmpty()) {
                        crops=clear
                        hasClippedOverlap=true
                        continue
                    }
                } else continue
            }
            if (!box.intersects(target)) evidence.add("FOCUSED_BLOCK_MARGIN")
            else evidence.add(when {
                ancestorOf(index,i,structure) -> "FOCUSED_BLOCK_ANCESTOR"
                ancestorOf(i,index,structure) -> "FOCUSED_BLOCK_DESCENDANT"
                else -> "FOCUSED_BLOCK_OTHER"
            })
            if (node.editable || node.password || LocalWorkflow.privateCaptureLabel(node.label))
                evidence.add("FOCUSED_BLOCK_SENSITIVE")
            recordBlock(index)
        }
        if(blocked>0) {
            if(blocked>1) evidence.add("FOCUSED_MULTIPLE_BLOCKERS")
            return fail("FOCUSED_VISUAL_COMPETING_CONTROL")
        }
        if (hasClippedOverlap) evidence.add("FOCUSED_CLEAR_CROP")
        // The user-visible icon is above the passive label. Prioritize safe crops
        // that can contain it. The gesture still needs an actual unique outline.
        val label = captions.filter { it != i && !raw.nodes[it].clickable }
            .map { boxes[it] }.distinct().singleOrNull()
        val standalone = crops.filter { it.width >= 16 && it.height >= 16 }
        if (standalone.isEmpty()) return fail("FOCUSED_VISUAL_GEOMETRY")
        val ranked = if (label == null) standalone else standalone.sortedByDescending { area ->
            val overlap = (minOf(area.right, label.right) - maxOf(area.left, label.left)).coerceAtLeast(0)
            val above = (minOf(area.bottom, label.top) - area.top).coerceAtLeast(0)
            overlap.toLong() * above
        }
        val crop = ranked[cropAttempt.coerceAtLeast(0) % ranked.size]
        val combine = crops.size > 1 && target.width <= 512 && target.height <= 320 &&
            crops.sumOf { it.width.toLong() * it.height } <= 327680L
        val captureArea = if (combine) target else crop
        val parts = if (combine) crops else listOf(crop)
        return FocusedCheck(FocusedPlan(raw.window,i,crop,launcher,markets,portfolio,layoutProof,captureArea,parts),
            "FOCUSED_VISUAL_READY",evidence.toSet())
    }

    // An accepted accessibility click is not proof of a destination change. Only the
    // explicitly started favorites repair may try a second, visually corroborated route.
    // Use raw observations for all safety checks, and the SAME resolved navigation
    // nodes that are used by the normal click path for target identification.
    fun visualRetryBlock(raw: WorkflowFrame, resolved: WorkflowFrame,
        attempts: Int, visualAttempts: Int, region:(Int)->Region = { Region.UNKNOWN }): String? {
        if (raw.app != WorkflowAppRoute.DEGIRO || resolved.app != raw.app ||
            resolved.window != raw.window || resolved.nodes.size != raw.nodes.size) return "VISUAL_CONTEXT"
        if (attempts < 1) return "VISUAL_TOO_EARLY"
        if (visualAttempts >= 3) return "VISUAL_LIMIT"
        if (LocalWorkflow.protected(raw) || LocalWorkflow.protected(resolved)) return "VISUAL_PROTECTED"
        marketVisualBlock(raw,region)?.let { return it }
        val tabs = resolved.nodes.withIndex().filter { isTab(it.value.label) && it.value.clickable }
        val tab = tabs.singleOrNull() ?: return "VISUAL_TARGET_AMBIGUOUS"
        val original = raw.nodes[tab.index]
        if (!original.clickable || original.editable || original.password ||
            tab.value.editable || tab.value.password) return "VISUAL_TARGET_AMBIGUOUS"
        if (tab.value.selected) return "VISUAL_ALREADY_SELECTED"
        return null
    }
    fun canRetryVisually(frame: WorkflowFrame, attempts: Int, visualAttempts: Int): Boolean =
        visualRetryBlock(frame, frame, attempts, visualAttempts) == null


    fun blockedEvidence(frame: WorkflowFrame): Set<String> = LocalWorkflow.protectionEvidence(frame)

    // Only the requested tab may receive an action in this DEGIRO view.
    fun favoritesFrame(frame: WorkflowFrame, children: (Int) -> List<Int>? = { emptyList() }): WorkflowFrame {
        if (frame.app != WorkflowAppRoute.DEGIRO || LocalWorkflow.protected(frame)) return frame
        val resolved = resolveContainers(frame, children)
        if (frame.nodes.none { it.label.isNotBlank() && !LocalWorkflow.safeText(it.label) }) return resolved
        return resolved.copy(nodes = resolved.nodes.map { node ->
            if (node.editable || (node.clickable && !isTab(node.label)))
                node.copy(clickable=false, editable=false, inputValue=null)
            else node
        })
    }

    data class Caption(val text: String, val x: Int, val y: Int, val height: Int)
    fun visualTab(words: List<Caption>, width: Int, height: Int): Caption? {
        val row = words.filter { it.x in 0 until width && it.y in height * 3 / 4 until height && it.height > 0 }
        val tab = row.singleOrNull { isTab(it.text) } ?: return null
        fun aligned(word: Caption) = kotlin.math.abs(word.y - tab.y) <= maxOf(word.height, tab.height)
        val left = row.any { aligned(it) && it.x < tab.x && LocalWorkflow.normalize(it.text) in setOf("märkte","markte","markets") }
        val right = row.any { aligned(it) && it.x > tab.x && LocalWorkflow.normalize(it.text) in setOf("portfolio","inbox") }
        return tab.takeIf { left && right }
    }

    fun isTab(label: String) = LocalWorkflow.normalize(label) in setOf("favoriten", "favorites", "watchlist")

    // Some Android tab bars expose the caption and the clickable container as separate nodes.
    // Only transfer the caption within a fully visible, unambiguous tab in DEGIRO's navigation.
    fun resolveContainers(frame: WorkflowFrame, children: (Int) -> List<Int>?): WorkflowFrame {
        if (frame.app != WorkflowAppRoute.DEGIRO || frame.nodes.none { isTab(it.label) } || LocalWorkflow.protected(frame)) return frame
        val nodes = frame.nodes.toMutableList()
        for ((index, control) in frame.nodes.withIndex()) {
            if (!control.clickable || (control.label.isNotBlank() && !isTab(control.label)) || control.editable || control.password) continue
            // Discover the actual nesting at runtime. Reject the whole branch if any
            // descendant is hidden, interactive, ambiguous or outside the search budget.
            val pending = java.util.ArrayDeque<Pair<Int,Int>>()
            pending.add(index to 0)
            val seen = mutableSetOf(index)
            var caption: Int? = null
            var valid = true
            while (pending.isNotEmpty() && valid) {
                val (parent, depth) = pending.removeFirst()
                val group = children(parent)
                if (group == null || group.size > 4) { valid = false; break }
                for (child in group) {
                    val node = frame.nodes.getOrNull(child)
                    if (node == null || !seen.add(child) || seen.size > 32 || depth >= 5 ||
                        node.clickable || node.editable || node.password) { valid = false; break }
                    if (node.label.isNotBlank()) {
                        if (caption != null || !isTab(node.label)) { valid = false; break }
                        caption = child
                    }
                    pending.add(child to depth + 1)
                }
            }
            if (!valid || caption == null) continue
            val label = frame.nodes[caption]
            if (!isTab(label.label) || (control.label.isNotBlank() &&
                LocalWorkflow.normalize(control.label) != LocalWorkflow.normalize(label.label))) continue
            nodes[index] = control.copy(label=label.label, selected=control.selected || label.selected)
            // The caption belongs to the control. It is not a separate page heading.
            nodes[caption] = label.copy(label="", selected=false)
        }
        return frame.copy(nodes=nodes)
    }

    /** Read the page heading independently of the persistent bottom navigation.
     * DEGIRO may expose both the heading/list selector and the tab as clickable. */
    fun favoritesPageLayout(frame: WorkflowFrame, window: NavigationBox, boxes: List<NavigationBox>): Boolean {
        if (frame.app != WorkflowAppRoute.DEGIRO || !window.valid || boxes.size != frame.nodes.size ||
            LocalWorkflow.protected(frame) || frame.contains("Indizes") || marketPage(frame)) return false
        val headingBottom = window.top + window.height / 3
        val footerTop = window.top + window.height * 3 / 4
        val visible = frame.nodes.indices.filter { i ->
            window.contains(boxes[i]) && !frame.nodes[i].editable && !frame.nodes[i].password
        }
        val headings = visible.filter { i -> boxes[i].bottom <= headingBottom && isTab(frame.nodes[i].label) }
        if (headings.isEmpty()) return false
        val footer = visible.filter { boxes[it].top >= footerTop }
        fun aligned(a: NavigationBox, b: NavigationBox) = a.top < b.bottom && b.top < a.bottom
        return footer.any { i ->
            val tab = boxes[i]
            isTab(frame.nodes[i].label) &&
                footer.any { j -> LocalWorkflow.normalize(frame.nodes[j].label) in setOf("märkte", "markets") &&
                    boxes[j].right <= tab.left && aligned(tab, boxes[j]) } &&
                footer.any { j -> LocalWorkflow.normalize(frame.nodes[j].label) == "portfolio" &&
                    boxes[j].left >= tab.right && aligned(tab, boxes[j]) }
        }
    }

    data class PostClickState(val targetSelected:Boolean,val destinationVisible:Boolean)

    /** Read-only evidence after an issued Favorites click. These components are
     * deliberately separate: neither an accepted action nor the still-visible
     * target proves that the destination was selected. */
    fun postClickState(step:WorkflowStep,frame:WorkflowFrame):PostClickState {
        if (!isTab(step.target) || LocalWorkflow.protected(frame))
            return PostClickState(false,false)
        val matches = frame.nodes.filter {
            isTab(it.label) || it.id == step.target
        }
        val tab=matches.filter { it.clickable && !it.editable && !it.password }.singleOrNull()
        val targetSelected=matches.singleOrNull()?.let { it.selected && !it.editable && !it.password }==true ||
            tab?.selected==true
        val destinationVisible=frame.app==WorkflowAppRoute.DEGIRO && (frame.favoritesPageLayout || (tab!=null &&
            frame.contains("Märkte") && frame.contains("Portfolio") &&
            matches.any { !it.clickable && !it.editable && !it.password && it!==tab } && frame.contains("Produkt suchen")))
        return PostClickState(targetSelected,destinationVisible)
    }

    fun postClickEvidence(step:WorkflowStep,baseline:WorkflowFrame,frame:WorkflowFrame?):Set<String> = buildSet {
        if (!isTab(step.target)) return@buildSet
        if (frame==null) { add("POST_CLICK_ROOT_MISSING"); return@buildSet }
        if (frame.app!=baseline.app) {
            add("POST_CLICK_APP_CHANGED")
            if (frame.window!=baseline.window) add("POST_CLICK_WINDOW_CHANGED")
            return@buildSet
        }
        add(if (frame.window==baseline.window) "POST_CLICK_WINDOW_SAME" else "POST_CLICK_WINDOW_CHANGED")
        val state=postClickState(step,frame)
        add(if (state.targetSelected) "POST_CLICK_TARGET_SELECTED" else "POST_CLICK_TARGET_UNSELECTED")
        add(if (state.destinationVisible) "POST_CLICK_DESTINATION_VISIBLE" else "POST_CLICK_DESTINATION_MISSING")
    }

    fun selected(step: WorkflowStep, frame: WorkflowFrame): Boolean {
        val state=postClickState(step,frame)
        return state.targetSelected || state.destinationVisible
    }
}

/** Bounded, local reevaluation schedule for the explicitly started Favorites test.
 * No new action is authorized here: the service must revalidate the current
 * app, market context and exact unique target before every repeat.
 */
internal class FavoritesRetryCycle {
    enum class Decision { WAIT, REFRESH, RETRY }
    private var count=-1
    private var since=0L
    private var refreshedAt:Long?=null
    enum class Method { CLICK, SELECT, OBSERVE }

    // An obscured tap area can still have a unique semantic tab. After a
    // refreshed click has also failed, observe until the conflict changes.
    fun method(competingControl: Boolean, missedClicks: Int, supportsSelect: Boolean, selectTried: Boolean): Method = when {
        !competingControl || missedClicks < 2 -> Method.CLICK
        supportsSelect && !selectTried -> Method.SELECT
        selectTried || missedClicks >= 3 -> Method.OBSERVE
        else -> Method.CLICK
    }

    fun firstMethod(eligible: Boolean, supportsSelect: Boolean, firstAttempt: Boolean): Method =
        if (firstAttempt && eligible && supportsSelect) Method.SELECT else Method.OBSERVE

    fun reset() { count=-1; since=0L; refreshedAt=null }
    fun next(now:Long,attempts:Int,eligible:Boolean):Decision {
        if (attempts!=count) { count=attempts; since=now; refreshedAt=null }
        if (!eligible) { since=now; refreshedAt=null; return Decision.WAIT }
        if (attempts<2) return Decision.RETRY
        val refresh=refreshedAt
        if (refresh==null) {
            if (now-since<20_000L) return Decision.WAIT
            refreshedAt=now
            return Decision.REFRESH
        }
        return if (now-refresh>=2_000L) Decision.RETRY else Decision.WAIT
    }
}
