package ch.bob.degirocompanion

internal object OrderSummaryEvidence {
    fun visible(captions: List<CharSequence?>): Boolean {
        val labels = captions.filterNotNull().map { it.toString().trim().lowercase() }.toSet()
        if ("order platzieren" in labels) return false
        if ("order bestätigen" in labels) return true
        return "gesamtbetrag der order" in labels &&
            ("erwartete transaktionsgebühr" in labels || "orderdauer" in labels ||
                ("bestätigen" in labels && "abbrechen" in labels))
    }
}
