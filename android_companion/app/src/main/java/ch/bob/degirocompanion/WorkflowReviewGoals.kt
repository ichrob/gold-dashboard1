package ch.bob.degirocompanion

/** A local, read-only goal planner. Dependencies describe required evidence,
 * not an assertion that a module succeeded. All existing checks remain in
 * the respective module; a plan is never a broker action. */
internal object WorkflowReviewGoals {
    enum class Fact { PRODUCT_SNAPSHOT, PRODUCT_QUALITY, MARKET_CONTEXT, DEPOT_CONTEXT, POSITION_CALCULATIONS, COMBINED_REPORT }
    data class Capability(val output: Fact, val needs: List<Fact>, val label: String)
    enum class Goal(val result: Fact) {
        PRODUCT_QUALITY(Fact.PRODUCT_QUALITY), COMBINED_REVIEW(Fact.COMBINED_REPORT)
    }
    private val catalog = listOf(
        Capability(Fact.PRODUCT_SNAPSHOT, emptyList(), "Vorhandenen Produktlesestand übernehmen"),
        Capability(Fact.PRODUCT_QUALITY, listOf(Fact.PRODUCT_SNAPSHOT), "ISINs und Datenqualität prüfen"),
        Capability(Fact.MARKET_CONTEXT, emptyList(), "Bestehende Marktanalyse auswerten"),
        Capability(Fact.DEPOT_CONTEXT, listOf(Fact.PRODUCT_QUALITY), "Vorhandene Depotdaten nach ISIN abgleichen"),
        Capability(Fact.POSITION_CALCULATIONS, listOf(Fact.DEPOT_CONTEXT), "Vorhandene Positionsberechnungen übernehmen"),
        Capability(Fact.COMBINED_REPORT, listOf(Fact.PRODUCT_QUALITY, Fact.MARKET_CONTEXT, Fact.POSITION_CALCULATIONS), "Gemeinsamen Bericht mit offenen Nachweisen anzeigen")
    ).associateBy { it.output }

    fun plan(goal: Goal): List<Capability> {
        val result = mutableListOf<Capability>()
        val visited = mutableSetOf<Fact>()
        fun add(fact: Fact) {
            if (!visited.add(fact)) return
            val step = catalog.getValue(fact)
            step.needs.forEach(::add)
            result.add(step)
        }
        add(goal.result)
        return result
    }

    private val product = "(?:meine |die )?(?:bereits )?(?:gelesenen |eingelesenen )?(?:goldprodukte|produktdaten|produkte)"
    private val depot = "(?:mein(?:em)? |das |dem )?(?:depot|portfolio)"
    private val market = "(?:die |der |dem |den )?(?:marktanalyse|marktrichtung|markt)"
    private val calculations = "(?:die )?(?:positionsberechnungen|positionswerte|gewinn- und verlustberechnungen)"
    private val compare = Regex("^(?:vergleiche|gleiche|prüfe) $product mit ($depot|$market)(?: und ($depot|$market|$calculations))?(?: und ($calculations))?(?: ab| gemeinsam)?$")
    private val together = Regex("^(?:prüfe|vergleiche) $product,? (?:und )?($depot|$market)(?:,? und ($depot|$market|$calculations))?(?: gemeinsam)?$")
    private val quality = setOf("produktdaten prüfen", "prüfe produktdaten", "prüfe produktdaten und zeige lücken",
        "produktlücken anzeigen", "zeige fehlende produktdaten")
    fun resolve(raw: String): Goal? {
        if (raw.length !in 1..240 || raw.any { it.isISOControl() }) return null
        val text = LocalWorkflow.normalize(raw).trimEnd('.', '!', '?')
        if (text in quality) return Goal.PRODUCT_QUALITY
        if (text in setOf("gemeinsamen produkt- und depotbericht anzeigen", "produkt-, markt- und depotbericht anzeigen",
                "prüfe goldprodukte und depot", "vergleiche goldprodukte mit depot")) return Goal.COMBINED_REVIEW
        return if (compare.matches(text) || together.matches(text)) Goal.COMBINED_REVIEW else null
    }
}
