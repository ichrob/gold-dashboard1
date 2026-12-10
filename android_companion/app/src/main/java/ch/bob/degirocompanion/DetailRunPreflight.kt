package ch.bob.degirocompanion

import org.json.JSONObject

/** Checks device-owned fields before either network request. List ownership is checked by the server. */
internal object DetailRunPreflight {
    private val id = Regex("[a-f0-9]{32}")
    private val eventCodes = """CATEGORY_AMBIGUOUS CATEGORY_NO_PROGRESS CATEGORY_RESULTS_PENDING CATEGORY_STRIP_AMBIGUOUS COMPLETE CONNECTION_ERROR
ENTRY_START_APP_UNAVAILABLE ENTRY_START_BUSY ENTRY_START_DEVICE_LOCKED ENTRY_START_DIAGNOSTICS_UNPAIRED ENTRY_START_KEYPAD_UNVERIFIED ENTRY_START_LAUNCH_FAILED
ENTRY_START_LOGIN_FAILED ENTRY_START_PIN_UNAVAILABLE ENTRY_START_SERVICE_UNAVAILABLE ENTRY_START_SESSION_FAILED GOLD_IDENTITIES_MISSING IDENTITY_CHANGED
INVALID_QUOTES INVALID_VIEW KEYBOARD_HIDE_FAILED LIST_CAPTURE_ANDROID_VERSION LIST_CAPTURE_BOUNDS LIST_CAPTURE_FAILED
LIST_CAPTURE_SEARCH_MISSING LIST_CAPTURE_WINDOW_CHANGED LIST_FIRST_CAPTURED LIST_IMAGES_DELIVERED LIST_RESTORE_LIMIT LIST_RESTORE_NO_TARGET
LIST_RESTORE_REJECTED LIST_SCROLL_NO_PROGRESS LIST_SCROLL_REJECTED LIST_SCROLL_UNAVAILABLE LIST_TOP_RESULTS_INCOMPLETE LIST_TOP_RESULTS_MISSING
LIST_TOP_RESULTS_OVERFLOW LIST_UPLOAD_FAILED LOGIN_HANDOFF_DISABLED LOGIN_HANDOFF_NO_ROOT LOGIN_HANDOFF_OTHER_APP LOGIN_HANDOFF_START_FAILED
NAVIGATION_REJECTED NO_QUOTES PARTIAL PROTECTED_LOGIN PROTECTED_ORDER PROTECTED_ORDER_CONFIRM
PROTECTED_ORDER_PRICE PROTECTED_ORDER_QUANTITY PROTECTED_ORDER_TYPE PROTECTED_PASSWORD PROTECTED_SENSITIVE_CONTENT PROTECTED_SENSITIVE_INPUT
PROTECTED_VIEW QUOTES_UNAVAILABLE READ_ERROR READ_TIMEOUT REMOTE_STOP RESULT_MISSING
RESULT_TAP_REJECTED RESULT_TAP_SENT RETURN_FAILED RETURN_NOT_CONFIRMED RUN_TIMEOUT SCREEN_LOCKED
SCROLL_LAYOUT_CHANGED SCROLL_LIMIT SEARCH_AMBIGUOUS SEARCH_MISSING SEARCH_NOT_ACTIONABLE SEARCH_NO_PROGRESS
SEARCH_RETRY_PARENT SEARCH_TRANSITION_PENDING SEARCH_TREE_EMPTY SEEK_LIMIT SERVICE_INTERRUPTED SERVICE_MISSING
SERVICE_STOPPED SESSION_EXPIRED SESSION_MISMATCH START_BUSY START_DEGIRO_MISSING START_DIAGNOSTICS_UNPAIRED
START_LAUNCH_FAILED START_OTHER START_PIN_TEST_MISSING START_PIN_UNAVAILABLE START_SERVICE_NOT_READY START_SESSION_FAILED
STOPPED STORAGE_ERROR TRANSFER_ERROR UNRECOGNIZED_INPUT UNSAFE_VIEW USER_INTERRUPTED
USER_STOP""".trim().split(Regex("\\s+")).toSet()

    fun accepts(run: JSONObject): Boolean {
        if (!id.matches(run.optString("batchId")) || (run.opt("revision") as? Int ?: 0) !in 1..10000) return false
        val list = run.optJSONArray("isins") ?: return false
        if (list.length() !in 1..12) return false
        val isins = (0 until list.length()).map { list.opt(it) as? String ?: return false }
        if (isins.distinct().size != isins.size || isins.any { !SeriesEvidence.validIsin(it) }) return false
        // The importer requires exactly one nonempty field list per requested ISIN.
        // Older reports without a field plan remain eligible.
        if (!run.isNull("requestedFields")) {
            val plan = run.optJSONObject("requestedFields") ?: return false
            if (plan.length() != isins.size) return false
            for (isin in isins) {
                val names = plan.optJSONArray(isin) ?: return false
                if (names.length() !in 1..SelectiveDetailPlan.fields.size) return false
                val unique = mutableSetOf<String>()
                for (index in 0 until names.length()) {
                    val name = names.opt(index) as? String ?: return false
                    if (name !in SelectiveDetailPlan.fields || !unique.add(name)) return false
                }
            }
        }
        val results = run.optJSONArray("results") ?: return false
        val seen = mutableSetOf<String>()
        if (results.length() > 12) return false
        for (i in 0 until results.length()) {
            val row = results.optJSONObject(i) ?: return false
            val isin = row.optString("isin")
            if (isin !in isins || !seen.add(isin) || (row.opt("attempts") as? Int ?: 0) !in 1..2) return false
            if (row.optString("draft").isEmpty() && (row.optString("code") !in eventCodes ||
                    row.optString("code") in setOf("COMPLETE","PARTIAL","QUOTES_UNAVAILABLE"))) return false
        }
        val events = run.optJSONArray("events") ?: return false
        if (events.length() > 48) return false
        for (i in 0 until events.length()) {
            val event = events.optJSONObject(i) ?: return false
            if (event.optString("isin") !in isins || event.optString("code") !in eventCodes ||
                (event.opt("attempt") as? Int ?: 0) !in 1..2) return false
        }
        return true
    }
}
