package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test

class SharedOfflineOrderContractTest {
    private val contract = SharedOfflineOrderContract

    @Test fun allFiveOutcomesMatchPythonAndOwner() {
        val expected = mapOf(
            "FILLED" to "920384ac7a5000a40f259a043a5f987694e23693105af67cc152445c7ef8237e",
            "REJECTED" to "3c5a7c834b48b2fcc9471079a5e44e26c71b5c25707b6e6dffc4b8e046c59a16",
            "CANCELLED" to "a42fe966076f71a960dd81863ff37730f9ec5e04776bc0a8432c4cdeec128339",
            "UNKNOWN" to "17e8dbd11962b369cb1e10e729c9cb7be894e117cd521ca5a801ae6788a57eb0",
            "OPEN" to "64287de2abf2a67e5075115cc011ab6937a1d3b211d7d44e7f5dd59ecf55c105"
        )
        assertTrue(contract.review(contract.PREPARATION, contract.digest(contract.PREPARATION)))
        for ((outcome, hash) in expected) {
            val proof = contract.proof(outcome, true)
            assertEquals(hash, contract.digest(proof))
            assertTrue(contract.verify(outcome, proof, hash))
        }
    }

    @Test fun localClickIsUnknownNotFilled() {
        val proof = contract.proof("UNKNOWN", true)
        assertTrue(proof.contains("|FILLED=0|REAL_ORDERS=0"))
        assertFalse(contract.verify("FILLED", proof, contract.digest(proof)))
    }

    @Test fun changedProductOrReceiptFails() {
        val prep = contract.PREPARATION.replace("|EUR|", "|CHF|")
        assertFalse(contract.review(prep, contract.digest(prep)))
        val proof = contract.proof("UNKNOWN", true) + " "
        assertFalse(contract.verify("UNKNOWN", proof, contract.digest(proof)))
        assertFalse(contract.review(null, null))
        assertFalse(contract.verify("UNKNOWN", null, null))
    }

    @Test(expected = IllegalArgumentException::class)
    fun noLiveCase() { contract.proof("LIVE", true) }

    @Test(expected = IllegalArgumentException::class)
    fun noUnverifiedClick() { contract.proof("UNKNOWN", false) }
}
