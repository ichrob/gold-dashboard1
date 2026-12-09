package ch.bob.degirocompanion;

/** Full German caption in the isolated Favorites control of the dark DEGIRO footer. */
final class FavoritesCaption {
    private static final long[] MASK = {
        0xf80000020000L, 0xf8000002c000L, 0xc0000000c000L, 0xc1ecde7af71fL,
        0xc3ecde7af79fL, 0xf82cb362ccd3L, 0xf9ffb362cfd1L, 0xc3f7b362cfd1L,
        0xc337b362cc11L, 0xc3371362cc91L, 0xc3f31e627791L, 0xc1f30c627311L
    };

    static int locate(int[] pixels, int width, int height) {
        if (width < 24 || width > 512 || height < 6 || height > 320 || pixels.length != width * height) return -1;
        boolean[] foreground = new boolean[pixels.length];
        int result = -1, top = -1, left = width, right = -1;
        for (int y = 0; y <= height; y++) {
            boolean ink = false;
            for (int x = 0; y < height && x < width; x++) {
                int p = pixels[y * width + x];
                int r = p >> 16 & 255, g = p >> 8 & 255, b = p & 255;
                int low = Math.min(r, Math.min(g, b));
                if (low <= 135 || Math.max(r, Math.max(g, b)) - low >= 70) continue;
                foreground[y * width + x] = true;
                ink = true;
                left = Math.min(left, x);
                right = Math.max(right, x);
            }
            if (ink) {
                if (top < 0) top = y;
            } else if (top >= 0) {
                int w = right - left + 1, h = y - top;
                if (top > 0 && left > 0 && right + 1 < width && y < height &&
                        h >= 7 && w >= 4.8 * h && w <= 6.8 * h &&
                        matches(foreground, width, left, top, w, h)) {
                    if (result >= 0) return -1;
                    result = (top + h / 2) * width + left + w / 2;
                }
                top = -1;
                left = width;
                right = -1;
            }
        }
        return result;
    }

    private static boolean matches(boolean[] ink, int stride, int left, int top, int w, int h) {
        int both = 0, either = 0;
        for (int row = 0; row < 12; row++) {
            for (int col = 0; col < 48; col++) {
                int votes = 0;
                for (int dy = 0; dy < 4; dy++) {
                    int y = top + (row * 8 + dy * 2 + 1) * h / 96;
                    for (int dx = 0; dx < 4; dx++) {
                        int x = left + (col * 8 + dx * 2 + 1) * w / 384;
                        if (ink[y * stride + x]) votes++;
                    }
                }
                boolean actual = votes >= 7;
                boolean expected = (MASK[row] & (1L << (47 - col))) != 0;
                if (actual && expected) both++;
                if (actual || expected) either++;
            }
        }
        return both * 100 >= either * 75;
    }
}
