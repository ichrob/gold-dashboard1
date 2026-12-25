package ch.bob.orderflowlab;

import ch.bob.degirocompanion.SharedOfflineOrderContract;

/** Test both native candidate surfaces against Python's proof without Android or an account. */
public class OrderFlowHarness {
    public static void main(String[] a) {
        if (a.length != 5 || !OwnerOfflineReview.review(a[0], a[1], a[2], a[3], a[4]))
            throw new AssertionError("Owner rejected Python receipt");
        if (!SharedOfflineOrderContract.proof(a[2], true).equals(a[3]))
            throw new AssertionError("Handy mismatch");
        if (OwnerOfflineReview.review(a[0].replace("|EUR|", "|CHF|"), a[1], a[2], a[3], a[4])
                || OwnerOfflineReview.review(a[0], a[1], a[2], a[3]+" ", a[4])
                || OwnerOfflineReview.review(a[0], a[1], a[2], a[3], "tampered")
                || OwnerOfflineReview.review(a[0], a[1], "LIVE", a[3], a[4]))
            throw new AssertionError("Tampered or live fixture accepted");
        try {
            SharedOfflineOrderContract.proof(a[2], false);
            throw new AssertionError("Unverified click accepted");
        } catch (IllegalArgumentException expected) {}
        OwnerOfflineReview.HandyReceipt actual = OwnerOfflineReview.reviewHandyReceipt(true, a[3], a[4]);
        OwnerOfflineReview.HandyReceipt expected = "UNKNOWN".equals(a[2])
                ? OwnerOfflineReview.HandyReceipt.VERIFIED_LOCAL_UNKNOWN : OwnerOfflineReview.HandyReceipt.INVALID;
        if (actual != expected
                || OwnerOfflineReview.reviewHandyReceipt(false, a[3], a[4]) != OwnerOfflineReview.HandyReceipt.INVALID
                || OwnerOfflineReview.reviewHandyReceipt(true, null, null) != OwnerOfflineReview.HandyReceipt.LEGACY_ONLY
                || OwnerOfflineReview.reviewHandyReceipt(true, a[3], null) != OwnerOfflineReview.HandyReceipt.INVALID)
            throw new AssertionError("Handy local receipt improperly classified");
        System.out.println("BOB_SHARED_PAPER_PROOF " + a[2] + " " + a[4]);
    }
}
