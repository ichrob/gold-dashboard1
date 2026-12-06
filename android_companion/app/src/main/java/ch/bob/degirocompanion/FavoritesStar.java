package ch.bob.degirocompanion;

/** Match the light, outlined Favorites star only within an independently verified tab crop. */
final class FavoritesStar {
    private static final int[] OUTLINE = {
        0x0180, 0x0380, 0x03c0, 0x03c0, 0x07c0, 0xfe7e, 0xfe7f, 0x700e,
        0x381c, 0x0c30, 0x0c30, 0x19b0, 0x1fd8, 0x1e78, 0x3c38, 0x1018
    };

    // Same measured icon with a thinner stroke; retain a separate strict match
    // instead of lowering the overlap threshold for every possible shape.
    private static final int[] THIN_OUTLINE = {
        0x0180, 0x0180, 0x0180, 0x0280, 0x0240, 0x0660, 0xfc3f, 0x6006,
        0x1008, 0x0810, 0x0810, 0x0110, 0x03c0, 0x1e70, 0x1c38, 0x1018
    };

    static final int NO_LIGHT_PIXELS = -2;
    static final int MULTIPLE_MATCHES = -3;
    static final int EDGE_COMPONENT = -4;

    // Returns the center pixel index, or a negative diagnostic outcome.
    static int locate(int[] pixels, int width, int height) {
        if (width < 12 || height < 12 || width > 512 || height > 320 || pixels.length != width * height) return -1;
        boolean[] light = new boolean[pixels.length];
        boolean hasLight = false;
        for (int i = 0; i < pixels.length; i++) {
            int rgb = pixels[i], red = rgb >> 16 & 255, green = rgb >> 8 & 255, blue = rgb & 255;
            int low = Math.min(red, Math.min(green, blue));
            light[i] = (rgb >>> 24) == 255 && low > 135 && Math.max(red, Math.max(green, blue)) - low < 70;
            hasLight |= light[i];
        }
        if (!hasLight) return NO_LIGHT_PIXELS;
        int[] queue = new int[pixels.length];
        int result = -1;
        boolean edgeCandidate = false;
        for (int i = 0; i < light.length; i++) {
            if (!light[i]) continue;
            int size = 1, left = i % width, right = left, top = i / width, bottom = top;
            boolean touchesMask = false;
            queue[0] = i;
            light[i] = false;
            for (int head = 0; head < size; head++) {
                int x = queue[head] % width, y = queue[head] / width;
                left = Math.min(left, x);
                right = Math.max(right, x);
                top = Math.min(top, y);
                bottom = Math.max(bottom, y);
                for (int row = Math.max(0, y - 1); row <= Math.min(height - 1, y + 1); row++) {
                    for (int col = Math.max(0, x - 1); col <= Math.min(width - 1, x + 1); col++) {
                        int next = row * width + col;
                        if ((pixels[next] >>> 24) != 255) touchesMask = true;
                        if (light[next]) {
                            light[next] = false;
                            queue[size++] = next;
                        }
                    }
                }
            }
            int w = right - left + 1, h = bottom - top + 1;
            if (w < 12 || h < 12 || w > 128 || h > 128 || Math.abs(w - h) > Math.max(w, h) / 5) continue;
            int center = ((top + bottom) / 2) * width + (left + right) / 2;
            if (touchesMask || (pixels[center] >>> 24) != 255 ||
                    left == 0 || top == 0 || right == width - 1 || bottom == height - 1) {
                edgeCandidate = true;
                continue;
            }
            boolean[] component = new boolean[w * h];
            for (int k = 0; k < size; k++) {
                int x = queue[k] % width - left;
                int y = queue[k] / width - top;
                component[y * w + x] = true;
            }
            int intersection = 0, union = 0, thinIntersection = 0, thinUnion = 0;
            for (int k = 0; k < 256; k++) {
                int samples = 0;
                for (int dy = 0; dy < 4; dy++) {
                    int y = ((k / 16 * 8 + dy * 2 + 1) * h) / 128;
                    for (int dx = 0; dx < 4; dx++) {
                        int x = ((k % 16 * 8 + dx * 2 + 1) * w) / 128;
                        if (component[y * w + x]) samples++;
                    }
                }
                boolean actual = samples >= 7;
                boolean expected = (OUTLINE[k / 16] & (0x8000 >>> (k % 16))) != 0;
                if (actual && expected) intersection++;
                if (actual || expected) union++;
                boolean thin = (THIN_OUTLINE[k / 16] & (0x8000 >>> (k % 16))) != 0;
                if (actual && thin) thinIntersection++;
                if (actual || thin) thinUnion++;
            }
            if (intersection * 100 < union * 75 && thinIntersection * 100 < thinUnion * 83) continue;
            if (result >= 0) return MULTIPLE_MATCHES;
            result = center;
        }
        return result < 0 && edgeCandidate ? EDGE_COMPONENT : result;
    }
}

