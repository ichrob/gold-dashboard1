package ch.bob.degirocompanion

import kotlin.math.abs

/** Local visual fallback for the known post-login portfolio promotion only.
 * Match a white diagonal cross on its cyan/blue banner, never a guessed tap.
 * Inputs are the small banner crop only; no image is stored or transmitted. */
internal object LoginPromoCross {
    data class Point(val x: Int, val y: Int)
    fun locate(width: Int, height: Int, screenWidth: Int, pixel: (Int, Int) -> Int): Point? {
        if (width < 16 || height < 16 || screenWidth !in 240..2400 ||
            width > screenWidth / 2 || height > screenWidth) return null
        fun red(c: Int) = c ushr 16 and 255
        fun green(c: Int) = c ushr 8 and 255
        fun blue(c: Int) = c and 255
        fun white(x: Int, y: Int): Boolean {
            val c = pixel(x, y)
            return red(c) >= 230 && green(c) >= 230 && blue(c) >= 230
        }
        fun banner(x: Int, y: Int): Boolean {
            val c = pixel(x, y)
            return blue(c) >= 145 && green(c) >= 100 &&
                blue(c) - red(c) >= 45 && green(c) - red(c) >= 30
        }
        val step = (screenWidth / 350).coerceAtLeast(1)
        val candidates = mutableListOf<Point>()
        for (r in (screenWidth * 18 / 1000)..(screenWidth * 38 / 1000) step step) {
            if (r < 4) continue
            for (y in r + 1 until height - r - 1 step step)
                for (x in r + 1 until width - r - 1 step step) {
                    if (!white(x, y) || !banner(x - r, y) || !banner(x + r, y) ||
                        !banner(x, y - r) || !banner(x, y + r)) continue
                    val offsets = listOf(-r, -r * 2 / 3, -r / 3, r / 3, r * 2 / 3, r)
                    if (offsets.count { d -> white(x + d, y + d) && white(x + d, y - d) } < 5) continue
                    // A cross has four empty quadrants at the horizontal and vertical midpoints.
                    val m = r * 2 / 3
                    if (!banner(x + m, y) || !banner(x - m, y) ||
                        !banner(x, y + m) || !banner(x, y - m)) continue
                    val point = Point(x, y)
                    if (candidates.any { abs(it.x - x) > screenWidth / 40 || abs(it.y - y) > screenWidth / 40 })
                        return null
                    candidates += point
                    if (candidates.size > 200) return null
                }
        }
        if (candidates.isEmpty()) return null
        return Point(candidates.map { it.x }.average().toInt(), candidates.map { it.y }.average().toInt())
    }
}
