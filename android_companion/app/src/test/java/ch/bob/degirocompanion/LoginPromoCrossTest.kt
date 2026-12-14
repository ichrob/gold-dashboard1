package ch.bob.degirocompanion

import org.junit.Assert.*
import org.junit.Test
import kotlin.math.abs

class LoginPromoCrossTest {
    private val blue = 0xff119ed1.toInt()
    private val white = 0xffffffff.toInt()
    private fun image(centers: List<Pair<Int, Int>>, color: Int = blue,
                      cross: Boolean = true): (Int, Int) -> Int = { x, y ->
        if (centers.any { (cx, cy) ->
            val dx = x - cx; val dy = y - cy
            abs(dx) <= 19 && abs(dy) <= 19 &&
                if (cross) abs(abs(dx) - abs(dy)) <= 3 else abs(dx) <= 3 || abs(dy) <= 3
        }) white else color
    }
    @Test fun uniqueCrossOnBlueBanner() {
        val p = LoginPromoCross.locate(180, 200, 700, image(listOf(110 to 70)))
        assertNotNull(p)
        assertTrue(abs(p!!.x - 110) <= 3)
        assertTrue(abs(p.y - 70) <= 3)
    }
    @Test fun noBlindTapOnWrongColorPlusOrMultipleCrosses() {
        assertNull(LoginPromoCross.locate(180, 200, 700, image(emptyList())))
        assertNull(LoginPromoCross.locate(180, 200, 700, image(listOf(110 to 70), 0xff333333.toInt())))
        assertNull(LoginPromoCross.locate(180, 200, 700, image(listOf(110 to 70), cross = false)))
        assertNull(LoginPromoCross.locate(180, 200, 700, image(listOf(45 to 70, 130 to 70))))
    }
}
