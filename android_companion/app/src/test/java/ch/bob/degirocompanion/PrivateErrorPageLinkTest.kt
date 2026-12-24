package ch.bob.degirocompanion

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PrivateErrorPageLinkTest {
    private val id = "page_" + "a".repeat(32)
    private val valid = "https://chatgpt.com/space/" + id

    @Test fun acceptsCanonicalOwnerLink() {
        assertEquals(valid, PrivateErrorPageLink.validated(valid))
        assertEquals(valid, PrivateErrorPageLink.validated("  " + valid + " "))
    }

    @Test fun rejectsNonCanonicalLinks() {
        listOf("", "http://chatgpt.com/space/"+id,
            "https://chatgpt.com.example.org/space/"+id,
            "https://chatgpt.com@evil.example/space/"+id,
            "https://chatgpt.com/space/"+id+"?x=1",
            "https://chatgpt.com/space/"+id+"#fragment",
            "https://chatgpt.com:443/space/"+id,
            "https://chatgpt.com/space/invalid",
            "https://chatgpt.com/share/"+id,
            "javascript:alert(1)").forEach { assertNull(PrivateErrorPageLink.validated(it)) }
    }
}
