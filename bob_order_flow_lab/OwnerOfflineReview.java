package ch.bob.orderflowlab;

import ch.bob.degirocompanion.SharedOfflineOrderContract;

/** Owner-side candidate for receipt validation; deliberately not installed, no order permission. */
public final class OwnerOfflineReview {
    public enum HandyReceipt { INVALID, LEGACY_ONLY, VERIFIED_LOCAL_UNKNOWN }

    /** Call only after existing native signature, request correlation, and click checks. */
    public static HandyReceipt reviewHandyReceipt(boolean verifiedExtendedLocalReceipt, String proof, String hash) {
        if (!verifiedExtendedLocalReceipt) return HandyReceipt.INVALID;
        if (proof == null && hash == null) return HandyReceipt.LEGACY_ONLY;
        return SharedOfflineOrderContract.verify("UNKNOWN", proof, hash)
                ? HandyReceipt.VERIFIED_LOCAL_UNKNOWN : HandyReceipt.INVALID;
    }

    public static boolean review(String preparation, String preparationHash, String outcome,
                                 String proof, String proofHash) {
        return SharedOfflineOrderContract.review(preparation, preparationHash)
                && SharedOfflineOrderContract.verify(outcome, proof, proofHash);
    }
}
