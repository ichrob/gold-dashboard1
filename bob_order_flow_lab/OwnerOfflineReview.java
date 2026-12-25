package ch.bob.orderflowlab;

import ch.bob.degirocompanion.SharedOfflineOrderContract;

/** Owner-side candidate for receipt validation; deliberately not installed, no order permission. */
public final class OwnerOfflineReview {
    public static boolean review(String preparation, String preparationHash, String outcome,
                                 String proof, String proofHash) {
        return SharedOfflineOrderContract.review(preparation, preparationHash)
                && SharedOfflineOrderContract.verify(outcome, proof, proofHash);
    }
}
