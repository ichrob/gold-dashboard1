package ch.bob.degirocompanion

import java.math.BigInteger
import java.security.MessageDigest
import java.security.interfaces.ECPublicKey
import java.util.Base64

/** Public protocol material only. The private key never leaves AndroidKeyStore. */
object NativePortfolioWire {
    const val ORIGIN = "https://bob-entwickler.robsimon.workers.dev"
    const val PATH = "/api/v19/native"
    fun rawPoint(key: ECPublicKey): ByteArray = byteArrayOf(4) + fixed32(key.w.affineX) + fixed32(key.w.affineY)
    private fun fixed32(value: BigInteger): ByteArray {
        require(value.signum() >= 0 && value.bitLength() <= 256)
        val b = value.toByteArray()
        val start = if (b.size == 33 && b[0] == 0.toByte()) 1 else 0
        require(b.size - start <= 32)
        return ByteArray(32 - (b.size - start)) + b.copyOfRange(start,b.size)
    }
    fun fingerprint(raw: ByteArray): String {
        require(raw.size == 65 && raw[0] == 4.toByte())
        return MessageDigest.getInstance("SHA-256").digest(raw).joinToString("") { "%02x".format(it.toInt() and 255) }
    }
    fun signedMessage(time: Long): ByteArray = "$ORIGIN\nGET\n$PATH\n$time\n".toByteArray(Charsets.UTF_8)
    fun b64(value: ByteArray): String = Base64.getEncoder().encodeToString(value)
    /** JCA emits ASN.1 DER; WebCrypto expects the 64-byte P1363 R || S form. */
    fun p1363(der: ByteArray): ByteArray {
        require(der.size in 8..72 && der[0] == 0x30.toByte() && (der[1].toInt() and 255) == der.size - 2)
        var p = 2
        fun integer(): ByteArray {
            require(p + 2 <= der.size && der[p++] == 2.toByte())
            val n = der[p++].toInt() and 255
            require(n in 1..33 && p+n <= der.size)
            val b = der.copyOfRange(p,p+n); p += n
            require((b[0].toInt() and 128) == 0)
            require(b.size == 1 || b[0] != 0.toByte() || (b[1].toInt() and 128) != 0)
            return fixed32(BigInteger(1,b))
        }
        val r = integer(); val s = integer()
        require(p == der.size)
        return r+s
    }
}
