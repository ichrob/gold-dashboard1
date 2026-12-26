package ch.bob.degirocompanion

import android.content.Context

/** One bounded, build-specific record. No background workers or network. */
internal object LocalWorkshopStore {
    private fun prefs(context: Context) =
        context.getSharedPreferences("bob_local_workshop_v1", Context.MODE_PRIVATE)

    fun read(context: Context): LocalWorkshopPolicy.Result? = runCatching {
        LocalWorkshopPolicy.decode(prefs(context).getString("last", null))
    }.getOrNull()

    fun save(context: Context, result: LocalWorkshopPolicy.Result): Boolean = runCatching {
        prefs(context).edit().putString("last", LocalWorkshopPolicy.encode(result)).commit() &&
            read(context) == result
    }.getOrDefault(false)
}
