package ch.bob.degirocompanion

internal object OrderSummaryEvidence {
    private fun labels(captions: List<CharSequence?>) = captions.filterNotNull().map { it.toString().trim().lowercase(java.util.Locale.ROOT) }.toSet()
    fun budgetSummary(captions: List<CharSequence?>): Boolean {
        val l=labels(captions)
        return "order platzieren" !in l && "gesamtbetrag der order" in l &&
            ("orderdauer" in l || "erwartete transaktionsgebühr" in l || footerVisible(captions))
    }
    fun footerVisible(captions: List<CharSequence?>): Boolean {
        val l=labels(captions)
        return "order platzieren" !in l && "bestätigen" in l && "abbrechen" in l
    }
    // Accessibility may expose off-screen virtual nodes as visible. Require nonempty
    // screen bounds fully contained in the current summary viewport before success.
    data class Bounds(val left: Int, val top: Int, val right: Int, val bottom: Int) {
        fun contains(other: Bounds): Boolean =
            right > left && bottom > top && other.right > other.left && other.bottom > other.top &&
                other.left >= left && other.top >= top && other.right <= right && other.bottom <= bottom
    }
    data class PositionedCaption(val caption: CharSequence?, val bounds: Bounds)
    fun footerVisibleInViewport(captions: List<PositionedCaption>, viewport: Bounds): Boolean {
        if ("order platzieren" in labels(captions.map { it.caption })) return false
        return footerVisible(captions.filter { viewport.contains(it.bounds) }.map { it.caption })
    }
    fun safeSummaryViewport(captions: List<CharSequence?>): Boolean {
        val l=labels(captions)
        return "order platzieren" !in l && (visible(captions) || footerVisible(captions) ||
            "auswirkung auf finanzrahmen" in l || "erwartete transaktionsgebühr" in l)
    }
    fun visible(captions: List<CharSequence?>): Boolean {
        val labels = captions.filterNotNull().map { it.toString().trim().lowercase() }.toSet()
        if ("order platzieren" in labels) return false
        if ("order bestätigen" in labels) return true
        return "gesamtbetrag der order" in labels &&
            ("erwartete transaktionsgebühr" in labels || "orderdauer" in labels ||
                ("bestätigen" in labels && "abbrechen" in labels))
    }
}
