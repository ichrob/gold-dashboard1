package ch.bob.degirocompanion

/** Only a canonical ChatGPT Page URL, explicitly supplied by the local owner.
 * No query parameters, fragment, alternate host, credentials or generic URL.
 * Access to the Page remains subject to the browser's ChatGPT login.
 */
internal object PrivateErrorPageLink {
    private val canonical = Regex("https://chatgpt\\.com/space/page_[0-9a-f]{32}")
    fun validated(value: String): String? =
        value.trim().takeIf { canonical.matches(it) }
}
