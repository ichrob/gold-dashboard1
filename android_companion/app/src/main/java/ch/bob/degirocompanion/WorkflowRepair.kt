package ch.bob.degirocompanion

import android.content.Context
import org.json.JSONObject
import java.util.UUID

/** One persistent diagnostic case for the explicitly named DEGIRO navigation test. */
internal object WorkflowRepair {
    fun applies(app: String, steps: List<WorkflowStep>?) = app == WorkflowAppRoute.DEGIRO &&
        steps?.singleOrNull()?.let { it.selectsTab && WorkflowNavigation.isTab(it.target) } == true

    fun image(c: Context) = java.io.File(c.noBackupFilesDir, "workflow-favorites-image.jpg")
    fun rememberImage(c: Context, bitmap: android.graphics.Bitmap): Boolean {
        val file = android.util.AtomicFile(image(c))
        return runCatching {
            val output = file.startWrite()
            try {
                check(bitmap.compress(android.graphics.Bitmap.CompressFormat.JPEG, 85, output))
                file.finishWrite(output)
            } catch (error: Exception) {
                file.failWrite(output)
                throw error
            }
        }.isSuccess
    }

    private fun prefs(c: Context) = c.getSharedPreferences("workflow_repair_v1", Context.MODE_PRIVATE)
    fun report(c: Context): JSONObject? = prefs(c).getString("case", null)?.let { JSONObject(it) }
    internal fun openId(state: String?, id: String?): String? = id?.takeIf {
        state == "OPEN" && runCatching { UUID.fromString(it) }.isSuccess
    }
    fun openId(c: Context): String? = report(c)?.let {
        openId(it.optString("state", null), it.optString("id", null))
    }
    private fun version(c: Context) = c.packageManager.getPackageInfo(c.packageName, 0).versionCode

    fun failed(c: Context, reason: String, previousVersion: Int = version(c), firstWindow: String? = null) {
        val code = when {
            "nicht zuordnen" in reason -> "UNKNOWN_EDITOR"
            "LOCAL_PIN_TIMEOUT" in reason -> "LOGIN_TIMEOUT"
            else -> WorkflowFailure.code(reason)
        }
        if (code in setOf("USER_STOP", "USER_INTERRUPTED") || reason == "Neue Sitzung") return
        val previous = report(c)?.takeIf { it.optString("state") in setOf("OPEN", "DEVICE_CONFIRMED") }
        val item = previous ?: JSONObject().put("id", UUID.randomUUID().toString())
            .put("firstVersion", previousVersion).put("firstReason", code)
        if (item.optString("state") == "DEVICE_CONFIRMED") {
            item.put("recurrences", item.optInt("recurrences") + 1)
            item.put("lastConfirmedVersion", item.optInt("lastVersion"))
        }
        item.put("firstForeignWindow", firstWindow)
        save(c, item.put("state", "OPEN").put("lastReason", code).put("lastVersion", version(c)))
    }

    fun confirmed(c: Context, id: String?, clicked: Boolean, method: String? = null) {
        val item = report(c) ?: return
        if (!clicked || id != item.getString("id") || item.getString("state") != "OPEN") return
        item.put("lastConfirmedMethod", method)
        save(c, item.put("state", "DEVICE_CONFIRMED").put("lastReason", "NONE").put("lastVersion", version(c)))
    }

    private fun save(c: Context, item: JSONObject) {
        prefs(c).edit().putString("case", item.toString()).commit()
        PhoneDiagnostics.queue(c)
    }
}
