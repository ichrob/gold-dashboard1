package ch.bob.degirocompanion;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

/** Fixed local Budget fixture, never a broker order or authorization. No Android or network APIs. */
public final class SharedOfflineOrderContract {
    public static final String KEY = "shared_offline_order_v1";
    public static final String HASH_KEY = "shared_offline_order_sha256";
    public static final String PREPARATION = "BOB_OFFLINE_V1|FIXTURE-LOCAL-BUDGET|EUR|BUY_PAPER|1|407|500|93|FEES_NOT_MODELED";
    private SharedOfflineOrderContract() {}
    public static String digest(String ascii) {
        try {
            byte[] hash = MessageDigest.getInstance("SHA-256").digest(ascii.getBytes(StandardCharsets.US_ASCII));
            StringBuilder b = new StringBuilder(64);
            for (byte value : hash) {
                int v = value & 255;
                b.append("0123456789abcdef".charAt(v >>> 4));
                b.append("0123456789abcdef".charAt(v & 15));
            }
            return b.toString();
        } catch (Exception e) { throw new IllegalStateException("SHA-256 unavailable", e); }
    }
    public static boolean review(String preparation, String checksum) {
        return PREPARATION.equals(preparation) && digest(PREPARATION).equals(checksum);
    }
    public static String proof(String outcome, boolean verifiedLocalClick) {
        if (!verifiedLocalClick || !("FILLED".equals(outcome) || "REJECTED".equals(outcome)
                || "CANCELLED".equals(outcome) || "UNKNOWN".equals(outcome) || "OPEN".equals(outcome)))
            throw new IllegalArgumentException("Fixed offline observation only");
        return PREPARATION + "|LOCAL_CLICK=1|OBSERVED_PAPER=" + outcome
                + "|FILLED=" + ("FILLED".equals(outcome) ? 1 : 0) + "|REAL_ORDERS=0";
    }
    public static boolean verify(String outcome, String receipt, String checksum) {
        try {
            return proof(outcome, true).equals(receipt) && digest(receipt).equals(checksum);
        } catch (IllegalArgumentException | NullPointerException e) { return false; }
    }
}
