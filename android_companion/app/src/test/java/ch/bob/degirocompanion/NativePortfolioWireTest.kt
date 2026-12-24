package ch.bob.degirocompanion

import org.junit.Test
import org.junit.Assert.*
import java.security.KeyPairGenerator
import java.security.Signature
import java.security.interfaces.ECPublicKey
import java.security.spec.ECGenParameterSpec

class NativePortfolioWireTest {
    @Test fun fixedReadOnlyProtocolAndSignature() {
        val gen=KeyPairGenerator.getInstance("EC").apply{initialize(ECGenParameterSpec("secp256r1"))}
        val pair=gen.generateKeyPair()
        val raw=NativePortfolioWire.rawPoint(pair.public as ECPublicKey)
        assertEquals(65,raw.size)
        assertEquals(64,NativePortfolioWire.fingerprint(raw).length)
        assertEquals("https://bob-entwickler.robsimon.workers.dev\nGET\n/api/v19/native\n123\n",String(NativePortfolioWire.signedMessage(123)))
        val signer=Signature.getInstance("SHA256withECDSA").apply{initSign(pair.private);update(NativePortfolioWire.signedMessage(123))}
        assertEquals(64,NativePortfolioWire.p1363(signer.sign()).size)
    }
    @Test fun malformedDerFailsClosed() {
        try{NativePortfolioWire.p1363(byteArrayOf(1,2,3));fail("invalid DER accepted")}catch(_:IllegalArgumentException){}
    }
}
