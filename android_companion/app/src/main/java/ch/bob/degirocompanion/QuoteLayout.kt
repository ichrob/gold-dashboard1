package ch.bob.degirocompanion

import kotlin.math.abs
import kotlin.math.max

/**
 * An OCR layout reader for consciously shared product screenshots.
 * Extracts only numbers spatially adjacent to explicit labels. It does not
 * infer executable quotes, broker permission or timestamps from the phone clock.
 * No app/package access or network dependency.
 */
internal object QuoteLayout {
    data class Line(val text: String, val left: Int, val top: Int, val right: Int, val bottom: Int) {
        val centerY: Int get() = (top + bottom) / 2
        val height: Int get() = max(1, bottom - top)
    }

    private val label = Regex("^(" + DegiroVocabulary.QUOTE_TOKEN + ")\\s*[:：]?$", RegexOption.IGNORE_CASE)
    private val numeric = Regex("^\\s*(?:(?:€|EUR|CHF)\\s*)?([0-9]{1,5}[,.][0-9]{2,4})(?:\\s*(?:€|EUR|CHF))?\\s*$", RegexOption.IGNORE_CASE)
    private val inline = Regex("^(" + DegiroVocabulary.QUOTE_TOKEN + ")\\s*[:：]?\\s*(?:(?:€|EUR|CHF)\\s*)?([0-9]{1,5}[,.][0-9]{2,4})(?:\\s*(?:€|EUR|CHF))?\\s*$", RegexOption.IGNORE_CASE)
    private val venue = Regex("(?i)\\b((?:SOCI[EÉ]T[EÉ]\\s+G[EÉ]N[EÉ]RALE|[A-ZÀ-ÿ]{2,18})\\s+(?:OTC|DOT))\\b")
    private val date = Regex("^(\\d{2}/\\d{2}/20\\d{2}\\s+\\d{2}:\\d{2})$")
    private val heading = Regex("^(?:Handelsplatz|Börse|Venue)\\s*[:：]?\\s*(.*)$", RegexOption.IGNORE_CASE)
    private val isin = Regex("(?i)\\bDE[A-Z0-9]{10}\\b")

    // Read the broker's compact title literally. Bv is an observed notation,
    // not a validated multiplier or a conversion to a product ratio.
    fun productParameters(lines: List<Line>): Map<String, String> {
        // The real Samsung SG Gold Future Turbo BEST header includes a
        // separate "Future" word before Turbo. It is still a literal
        // product title, never a quote, model future conversion or trade gate.
        val titles = lines.filter { Regex("(?i)\\bGold\\s+(?:Future\\s+)?(?:Turbo|Knock[ -]?Out\\s+Warrant|Mini[ -]?Future)\\b").containsMatchIn(it.text) }
        val values = mutableListOf<Map<String, String>>()
        var invalidLabelledLeverage = false
        // DEGIRO may show BAR/BP/Bv on an SG Mini-Future header without LV.
        // LV is optional, but NEVER inferred from the price/KO/graph.
        val pattern = Regex("(?i)\\b(?:BAR|Barriere|KO[-\\s]?(?:Schwelle|Level))\\s+([0-9]{1,5}(?:[.,][0-9]{1,4})?)\\s+(?:BP|Basispreis|Strike)\\s+([0-9]{1,5}(?:[.,][0-9]{1,4})?)\\s+(?:Bv|Bezugsverh(?:ältnis|aeltnis)|Ratio)\\s+([0-9]{1,5}(?:[.,][0-9]{1,4})?)(?:\\s+[0-9]{2}/[0-9]{2}/20[0-9]{2})?(?![0-9A-Za-z.,])")
        val leverageSuffix = Regex("(?i)^\\s+(?:LV|Hebel|Leverage)\\s+([0-9]{1,5}(?:[.,][0-9]{1,4})?)(?![0-9A-Za-z.,])")
        val leverageMarker = Regex("(?i)^\\s+(?:LV|Hebel|Leverage)\\b")
        for (title in titles) {
            // The SG title, BAR/BP/Bv and explicit LV can be separate Samsung
            // accessibility nodes spread across several visual rows.
            val text = lines.filter { it.top >= title.top && it.top <= title.bottom + max(160, title.height * 5) }
                .sortedWith(compareBy(Line::top, Line::left)).joinToString(" ") { it.text }
            for (match in pattern.findAll(text)) {
                val numbers = match.groupValues.drop(1).map { it.replace('.', ',') }
                if (numbers.any { (it.replace(',', '.').toDoubleOrNull() ?: 0.0) <= 0 }) continue
                val tail = text.substring(match.range.last + 1)
                val labelled = leverageMarker.containsMatchIn(tail)
                val lv = if (labelled) leverageSuffix.find(tail)?.groupValues?.get(1)?.replace('.', ',') else null
                // Never strip an invalid LV value and mistake it for a missing LV.
                if (labelled && (lv == null || (lv.replace(',', '.').toDoubleOrNull() ?: 0.0) <= 0)) {
                    invalidLabelledLeverage = true
                    continue
                }
                val fields = listOf("KO-Schwelle", "Basispreis", "Bv").zip(numbers).toMap().toMutableMap()
                if (lv != null) fields["Hebel"] = lv
                values += fields
            }
        }
        // BNP uses different literal labels. Preserve SL/STR and explicit LV;
        // R is not silently converted to the SG Bv notation or an inferred leverage.
        val bnpTitles = lines.filter { Regex("(?i)^BNP\\s+GOLD\\s+(?:Mini|Unlimited)\\s+(?:Long|Short)\\b").containsMatchIn(it.text.trim()) }
        val bnp = Regex("(?i)\\b(?:SL|Stop[-\\s]?Loss(?:[-\\s]?(?:Level|Niveau))?)\\s+([0-9]{1,5}(?:[.,][0-9]{1,4})?)\\s+(?:STR|Strike|Basispreis)\\s+([0-9]{1,5}(?:[.,][0-9]{1,4})?)\\s+(?:R|Ratio|Bezugsverh(?:ältnis|aeltnis))\\s+[0-9]{1,5}(?:[.,][0-9]{1,4})?(?![0-9A-Za-z.,])")
        for (title in bnpTitles) {
            val text = lines.filter { it.top >= title.top && it.top <= title.bottom + max(90, title.height * 3) }
                .sortedWith(compareBy(Line::top, Line::left)).joinToString(" ") { it.text }
            for (match in bnp.findAll(text)) {
                val numbers = match.groupValues.drop(1).map { it.replace('.', ',') }
                if (numbers.any { (it.replace(',', '.').toDoubleOrNull() ?: 0.0) <= 0 }) continue
                val fields = listOf("KO-Schwelle", "Basispreis").zip(numbers).toMap().toMutableMap()
                val leverage = Regex("(?i)^\\s+(?:LV|Hebel|Leverage)\\s+([0-9]{1,5}(?:[.,][0-9]{1,4})?)(?![0-9A-Za-z.,])")
                    .find(text.substring(match.range.last + 1))?.groupValues?.get(1)
                if (leverage != null && (leverage.replace(',', '.').toDoubleOrNull() ?: 0.0) > 0)
                    fields["Hebel"] = leverage.replace('.', ',')
                values += fields
            }
        }
        if (invalidLabelledLeverage || values.isEmpty()) return emptyMap()
        // A parent BAR/BP/Bv node and child BAR/BP/Bv/LV node may describe the
        // same product. Merge compatible, explicitly labelled fragments only.
        // Any conflict in prices, barriers, ratio or LV invalidates this read.
        val agreed = linkedMapOf<String, String>()
        for (reading in values) for ((field, value) in reading) {
            if (agreed[field]?.let { it != value } == true) return emptyMap()
            agreed[field] = value
        }
        return agreed
    }

    /** The account banner sits above the product title. Read the separate price/change
     * row only between a single product title and its overview tab. */
    fun productHeader(lines: List<Line>): String? {
        val title = lines.singleOrNull {
            Regex("""(?iu)\bGold\b.*\b(?:Turbo|Knock[ -]?Out|Mini[ -]?Future|Unlimited)\b""").containsMatchIn(it.text)
        } ?: return null
        val overview = lines.filter { it.top >= title.bottom && it.text.trim().equals("Übersicht", true) }
            .minByOrNull { it.top } ?: return null
        val region = lines.filter { it.top >= title.bottom && it.bottom <= overview.top }
        val number = """[+−-]?\d{1,7}(?:[.,]\d{1,5})?"""
        val rowPattern = Regex("""(?iu)^(CHF|EUR|€)\s*(\d{1,7}[.,]\d{1,5})\s+($number)\s*\(\s*($number)\s*%\s*\)$""")
        val rows = region.filter { Regex("""(?iu)^(CHF|EUR|€)""").containsMatchIn(it.text.trim()) }.mapNotNull { start ->
            val row = region.filter { it === start || it.left >= start.right && abs(it.centerY-start.centerY) <= max(8,start.height/2) }
                .sortedBy { it.left }.joinToString(" ") { it.text.trim() }
            val match = rowPattern.matchEntire(row) ?: return@mapNotNull null
            val (unit,price,change,percent) = match.destructured
            "$unit $price $change ($percent%)"
        }
        return rows.distinct().singleOrNull()
    }

    fun extract(lines: List<Line>, ocrTitleLines: List<Line>? = null): Map<String, String> {
        if (lines.isEmpty()) return emptyMap()
        val results = linkedMapOf<String, String>()
        fun addIfUnique(field: String, candidates: Collection<String>) {
            val distinct = candidates.distinct()
            if (distinct.size == 1) results[field] = distinct.single()
        }
        // Accept only explicitly labelled daily percentage changes. Account P/L and chart ticks
        // are also percentages and must never become product observations.
        val dailyPercent = Regex("""(?iu)^(?:Tagesänderung|Tagesveränderung|Veränderung zum Vortag)\s*(?:\(%\))?\s*[:：]?\s*([+−-]?\d{1,4}(?:[.,]\d{1,4})?)\s*%$""")
        val labelledChanges = lines.mapNotNull {
            dailyPercent.matchEntire(it.text.trim())?.groupValues?.get(1)?.replace('−','-')?.replace('.',',')
        }
        val headerChange = productHeader(lines)?.substringAfterLast('(')?.removeSuffix("%)")
            ?.replace('−','-')?.replace('.',',')
        addIfUnique("Tagesänderung (%)", labelledChanges + listOfNotNull(headerChange))
        val fullRow = Regex("(?i)^(?:" + DegiroVocabulary.QUOTE_TOKEN + "\\s*[:：]?\\s*(?:€|EUR|CHF)?\\s*(?:[0-9]{1,5}[,.][0-9]{2,4}|[—–-])(?:\\s*(?:€|EUR|CHF))?\\s*)+(?:[0-9]{2}/[0-9]{2}/20[0-9]{2}\\s+[0-9]{2}:[0-9]{2})?$")
        val rowField = Regex("(?i)(" + DegiroVocabulary.QUOTE_TOKEN + ")\\s*[:：]?\\s*(?:€|EUR|CHF)?\\s*([0-9]{1,5}[,.][0-9]{2,4})(?:\\s*(?:€|EUR|CHF))?")
        val inlineTimes = mutableListOf<String>()
        val expanded = lines.flatMap { line ->
            val texts = line.text.lineSequence().map { it.trim() }.toList()
            // A compact bid/ask row can be separated by a vertical bar.
            // Keep the original row for context and accept only two labelled amounts.
            val rows = texts.map { row ->
                val cells = row.split('|').map { it.trim() }
                if (cells.size == 2 && cells.map { cell ->
                        inline.matchEntire(cell)?.let { DegiroVocabulary.quoteLabel(it.groupValues[1]) }
                    }.toSet() == setOf("Geld", "Brief")) cells.joinToString(" ") else row
            }.filter { fullRow.matches(it) }
            if (rows.isEmpty()) listOf(line) else listOf(line) + rows.flatMap { row ->
                if (DegiroVocabulary.quoteLabel(rowField.find(row)?.groupValues?.get(1).orEmpty())=="Zuletzt")
                    Regex("[0-9]{2}/[0-9]{2}/20[0-9]{2}\\s+[0-9]{2}:[0-9]{2}$").find(row)?.let { inlineTimes += it.value }
                rowField.findAll(row).map { match ->
                    line.copy(text = DegiroVocabulary.quoteLabel(match.groupValues[1]).orEmpty() + " " + match.groupValues[2])
                }.toList()
            }
        }
        val sorted = expanded.filter { it.text.isNotBlank() }.sortedWith(compareBy(Line::top, Line::left))
        for (field in listOf("Geld", "Brief", "Zuletzt")) {
            val found = mutableListOf<String>()
            for (line in sorted) {
                val text = line.text.trim()
                val oneLine = inline.matchEntire(text)
                if (oneLine != null && DegiroVocabulary.quoteLabel(oneLine.groupValues[1]) == field) {
                    DegiroVocabulary.displayedDecimal(oneLine.groupValues[2])?.let { found += it }
                    continue
                }
                val labelMatch = label.matchEntire(text)
                if (labelMatch == null || DegiroVocabulary.quoteLabel(labelMatch.groupValues[1]) != field) continue
                val nearby = sorted.filter { candidate ->
                    candidate !== line &&
                    candidate.left >= line.right &&
                    candidate.left - line.right <= 540 &&
                    abs(candidate.centerY - line.centerY) <= max(16, line.height) &&
                    numeric.matches(candidate.text.trim())
                }.sortedWith(compareBy<Line> { it.left - line.right }.thenBy { abs(it.centerY - line.centerY) })
                // An adjacent second label on the same row limits the current column.
                val nextLabel = sorted.filter { other ->
                    other !== line && other.left > line.right &&
                    abs(other.centerY-line.centerY) <= max(16,line.height) &&
                    (label.matches(other.text.trim()) || heading.matches(other.text.trim()))
                }.minByOrNull { it.left }
                val value = nearby.firstOrNull { nextLabel == null || it.left < nextLabel.left }
                if (value != null) DegiroVocabulary.displayedDecimal(
                    numeric.matchEntire(value.text.trim())!!.groupValues[1])?.let { found += it }
            }
            addIfUnique(field, found)
        }

        // DEGIRO's product header is often split by ML Kit:
        // "DE000PJ9NB98", "•", "BNP", "OTC" are separate word elements.
        // Accept a venue only on the same visual row as a visible ISIN,
        // or next to an explicit "Börse/Handelsplatz" label. Never infer
        // venue merely from the issuer/product name elsewhere on screen.
        val venues = mutableListOf<String>()
        fun sameVisualRow(left: Line, right: Line): Boolean =
            abs(left.centerY - right.centerY) <= max(24, left.height)

        fun addVisibleVenue(value: String) {
            venue.find(value)?.groupValues?.getOrNull(1)?.trim()?.let { venues += it }
        }
        for (anchor in sorted) {
            val text = anchor.text.trim()
            val headingMatch = heading.matchEntire(text)
            val isHeader = isin.containsMatchIn(text)
            if (!isHeader && headingMatch == null) continue

            // Venue explicitly present in the same OCR line.
            if (isHeader) addVisibleVenue(text)
            if (headingMatch != null) addVisibleVenue(headingMatch.groupValues[1])

            // Venue positioned to the right of the ISIN or venue label.
            // OCR often separates the issuer and OTC into distinct elements.
            val neighbors = sorted.filter { other ->
                other !== anchor && sameVisualRow(anchor, other) &&
                other.left >= anchor.right - 12 &&
                other.left - anchor.right <= 460 &&
                other.left >= anchor.left
            }.sortedBy { it.left }

            for (neighbor in neighbors) addVisibleVenue(neighbor.text.trim())

            // Join only locally adjacent word elements, not separate rows.
            // This recovers ["BNP", "OTC"] alongside the recognized ISIN.
            for (index in 0 until neighbors.size - 1) {
                val first = neighbors[index]
                val second = neighbors[index + 1]
                if (sameVisualRow(first, second) &&
                    second.left >= first.right - 8 &&
                    second.left - first.right <= 54) {
                    addVisibleVenue(first.text.trim() + " " + second.text.trim())
                }
            }
        }
        addIfUnique("Handelsplatz", venues.map { it.uppercase().replace(Regex("\\s+"), " ") })

        // This is just what a screenshot displays next to "Zuletzt"; its
        // provenance/timezone is NOT validated, so it never becomes sourceTime.
        val displayedTimes = inlineTimes.toMutableList()
        // WebView can split the displayed broker date and time into adjacent
        // accessibility nodes. Bind both to the real Zuletzt row, never to
        // the Android status-bar clock or the device capture time.
        val dateFragment=Regex("^(?:0[1-9]|[12][0-9]|3[01])/(?:0[1-9]|1[0-2])/20[0-9]{2}$")
        val timeFragment=Regex("^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
        for (line in sorted) {
            if (DegiroVocabulary.quoteLabel(label.matchEntire(line.text.trim())?.groupValues?.get(1).orEmpty()) != "Zuletzt") continue
            val sameRow=sorted.filter { other ->
                other.left > line.right &&
                abs(other.centerY-line.centerY) <= max(16,line.height)
            }
            sameRow.forEach { other ->
                date.matchEntire(other.text.trim())?.let { displayedTimes += it.groupValues[1] }
            }
            for (day in sameRow.filter { dateFragment.matches(it.text.trim()) })
                for (clock in sameRow.filter { timeFragment.matches(it.text.trim()) })
                    if (clock.left >= day.right && clock.left - day.right <= 90)
                        displayedTimes += day.text.trim() + " " + clock.text.trim()
        }
        addIfUnique("Anzeigezeit", displayedTimes)
        // Product leverage can appear as a separate, explicitly labelled
        // field rather than "LV" in a compact title. Never use an unlabelled
        // chart/account number; never interpret prices or volumes as leverage.
        // A bare LV label is ONLY valid in the recognized product title above.
        // A chart/account number next to an isolated LV is not product leverage.
        val leverageLabel=Regex("(?i)^(Hebel|Leverage)\\s*[:：]?$")
        val leverageInline=Regex("(?i)^(?:Hebel|Leverage)\\s*[:：]?\\s*(?:[x×]\\s*)?([0-9]{1,5}(?:[,.][0-9]{1,4})?)\\s*[x×]?$")
        val leverageNumber=Regex("(?i)^\\s*(?:[x×]\\s*)?([0-9]{1,5}(?:[,.][0-9]{1,4})?)\\s*[x×]?\\s*$")
        val observedLeverage=mutableListOf<String>()
        for (line in sorted) {
            val current=line.text.trim()
            leverageInline.matchEntire(current)?.let { observedLeverage+=it.groupValues[1].replace('.', ',') }
            if(!leverageLabel.matches(current)) continue
            val nearby=sorted.filter { value ->
                value !== line && value.left>=line.right &&
                value.left-line.right<=540 &&
                abs(value.centerY-line.centerY)<=max(16,line.height) &&
                leverageNumber.matches(value.text.trim())
            }.sortedBy { it.left-line.right }
            nearby.firstOrNull()?.let {
                observedLeverage+=leverageNumber.matchEntire(it.text.trim())!!.groupValues[1].replace('.', ',')
            }
        }
        val explicitLeverage=observedLeverage.distinct().singleOrNull()?.takeIf {
            (it.replace(',', '.').toDoubleOrNull() ?: 0.0)>0
        }
        // ML Kit also supplies every word of each line. Reading both layers in
        // sequence duplicates labels between a wrapped LV and its value.
        val compact = productParameters(ocrTitleLines ?: sorted)
        results.putAll(compact)
        // Contradicting two labelled observations are not one valid value.
        if(observedLeverage.distinct().size>1 || (explicitLeverage!=null &&
                compact["Hebel"]!=null && compact["Hebel"]!=explicitLeverage))
            results.remove("Hebel")
        else if(explicitLeverage!=null) results["Hebel"]=explicitLeverage
        return results
    }
}
