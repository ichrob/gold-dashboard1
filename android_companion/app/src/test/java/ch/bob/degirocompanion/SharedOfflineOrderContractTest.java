package ch.bob.degirocompanion;
import org.junit.Test;
import static org.junit.Assert.*;

public class SharedOfflineOrderContractTest {
    @Test public void exactFixtureMatchesPython() {
        String p = SharedOfflineOrderContract.PREPARATION;
        assertTrue(SharedOfflineOrderContract.review(p, SharedOfflineOrderContract.digest(p)));
        String proof = SharedOfflineOrderContract.proof("UNKNOWN", true);
        assertEquals("17e8dbd11962b369cb1e10e729c9cb7be894e117cd521ca5a801ae6788a57eb0",
            SharedOfflineOrderContract.digest(proof));
    }
    @Test public void unknownIsNeverFilled() {
        String p = SharedOfflineOrderContract.proof("UNKNOWN", true);
        assertTrue(p.contains("|FILLED=0|REAL_ORDERS=0"));
        assertFalse(SharedOfflineOrderContract.verify("FILLED", p, SharedOfflineOrderContract.digest(p)));
    }
    @Test public void rejectsChangedCurrencyAndProof() {
        String p = SharedOfflineOrderContract.PREPARATION.replace("|EUR|", "|CHF|");
        assertFalse(SharedOfflineOrderContract.review(p, SharedOfflineOrderContract.digest(p)));
        String proof = SharedOfflineOrderContract.proof("UNKNOWN", true) + " ";
        assertFalse(SharedOfflineOrderContract.verify("UNKNOWN", proof, SharedOfflineOrderContract.digest(proof)));
    }
    @Test(expected = IllegalArgumentException.class)
    public void noLiveCase() { SharedOfflineOrderContract.proof("LIVE", true); }
    @Test(expected = IllegalArgumentException.class)
    public void noUnverifiedClick() { SharedOfflineOrderContract.proof("UNKNOWN", false); }
}
