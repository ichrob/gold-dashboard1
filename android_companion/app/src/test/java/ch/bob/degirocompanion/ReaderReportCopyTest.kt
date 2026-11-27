package ch.bob.degirocompanion

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Test

class ReaderReportCopyTest {
    @Test fun showsResultAndOnlyRecognizedMissingFields() {
        assertEquals("2. PARTIAL · Versuche: 1 · Fehlt: Geld, Hebel",
            ReaderReportCopy.row(2, "PARTIAL", 1, listOf("Geld", "Hebel", "Geld")))
    }
    @Test fun unknownCodesAndFieldsDoNotLeakIntoClipboard() {
        val row = ReaderReportCopy.row(1, "private password", 999, listOf("secret", "Brief"))
        assertEquals("1. OTHER · Versuche: 2 · Fehlt: Brief", row)
        assertFalse(row.contains("private"))
        assertFalse(row.contains("secret"))
    }
}
