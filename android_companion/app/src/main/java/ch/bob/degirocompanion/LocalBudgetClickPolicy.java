package ch.bob.degirocompanion;

import java.util.List;

/** Selection and receipt rules for the fixed on-device synthetic budget fixture only. */
final class LocalBudgetClickPolicy {
    private LocalBudgetClickPolicy() {}

    static final class Candidate {
        final String label;
        final boolean visible, enabled, clickable;

        Candidate(String label, boolean visible, boolean enabled, boolean clickable) {
            this.label = label;
            this.visible = visible;
            this.enabled = enabled;
            this.clickable = clickable;
        }
    }

    /** No fallback coordinate, substring match or guess; visible duplicates are refused. */
    static int select(List<Candidate> candidates) {
        int match = -1;
        for (int i = 0; i < candidates.size(); i++) {
            Candidate c = candidates.get(i);
            if (c.visible && "Bestätigen".equals(c.label)) {
                if (match != -1) return -1;
                match = i;
            }
        }
        if (match == -1) return -1;
        Candidate c = candidates.get(match);
        return c.enabled && c.clickable ? match : -1;
    }

    /** Android dispatch alone is not evidence of completion. */
    static boolean isVerified(boolean dispatched, int receivedClicks, boolean fixtureReceipt) {
        return dispatched && receivedClicks == 1 && fixtureReceipt;
    }
}
