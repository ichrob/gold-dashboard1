package ch.bob.degirocompanion;

import org.junit.Test;
import java.util.List;
import static org.junit.Assert.*;

public class LocalBudgetClickPolicyTest {
    private LocalBudgetClickPolicy.Candidate c(String label, boolean visible, boolean enabled, boolean clickable) {
        return new LocalBudgetClickPolicy.Candidate(label, visible, enabled, clickable);
    }
    @Test public void exactVisibleButtonSelectedDespiteOtherLabels() {
        assertEquals(1, LocalBudgetClickPolicy.select(List.of(c("Nicht bestätigen", true,true,true),
            c("Bestätigen",true,true,true), c("Bestätigen",false,true,true))));
    }
    @Test public void failsClosedForMissingHiddenDisabledOrNotClickable() {
        assertEquals(-1, LocalBudgetClickPolicy.select(List.of()));
        assertEquals(-1, LocalBudgetClickPolicy.select(List.of(c("Bitte bestätigen",true,true,true))));
        assertEquals(-1, LocalBudgetClickPolicy.select(List.of(c("Bestätigen",false,true,true))));
        assertEquals(-1, LocalBudgetClickPolicy.select(List.of(c("Bestätigen",true,false,true))));
        assertEquals(-1, LocalBudgetClickPolicy.select(List.of(c("Bestätigen",true,true,false))));
    }
    @Test public void refusesEvenDisabledVisibleDuplicate() {
        assertEquals(-1, LocalBudgetClickPolicy.select(List.of(c("Bestätigen",true,true,true),
            c("Bestätigen",true,false,true))));
    }
    @Test public void receiptRequiresExactlyOneObservedClick() {
        assertTrue(LocalBudgetClickPolicy.isVerified(true,1,true));
        assertFalse(LocalBudgetClickPolicy.isVerified(false,1,true));
        assertFalse(LocalBudgetClickPolicy.isVerified(true,0,true));
        assertFalse(LocalBudgetClickPolicy.isVerified(true,2,true));
        assertFalse(LocalBudgetClickPolicy.isVerified(true,1,false));
    }
}
