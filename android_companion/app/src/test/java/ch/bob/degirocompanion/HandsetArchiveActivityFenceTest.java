package ch.bob.degirocompanion;

import org.junit.Test;
import static org.junit.Assert.*;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.atomic.AtomicReference;

public class HandsetArchiveActivityFenceTest {
    @Test public void foregroundInvalidationCannotBeErasedByArchiveStart(){
        HandsetArchiveActivityFence.Token old=HandsetArchiveActivityFence.observe();
        HandsetArchiveActivityFence.Permit permit=HandsetArchiveActivityFence.permit(old,1000);
        assertEquals(true,permit.valid(1000));
        HandsetArchiveActivityFence.invalidate();
        assertEquals(false,permit.valid(1001));
        assertEquals(null,HandsetArchiveActivityFence.beginIfCurrent(old));
        assertEquals(null,HandsetArchiveActivityFence.permit(old,1001));
        HandsetArchiveActivityFence.Token idle=HandsetArchiveActivityFence.observe();
        HandsetArchiveActivityFence.Token attempt=HandsetArchiveActivityFence.beginIfCurrent(idle);
        assertEquals(true,attempt.current());
        assertEquals(false,idle.current());
        assertEquals(false,permit.valid(1002));
    }
    @Test public void elapsedExpiryAndRollbackFailClosed(){
        HandsetArchiveActivityFence.Token token=HandsetArchiveActivityFence.observe();
        assertEquals(null,HandsetArchiveActivityFence.permit(token,-1));
        HandsetArchiveActivityFence.Permit rolled=HandsetArchiveActivityFence.permit(token,1000);
        assertEquals(false,rolled.valid(999));
        assertEquals(false,rolled.valid(1000)); // cancellation cannot revive
        HandsetArchiveActivityFence.Permit p=HandsetArchiveActivityFence.permit(token,1000);
        assertEquals(true,p.valid(120999));
        assertEquals(false,p.valid(121000));
        assertEquals(false,p.valid(1001));
        HandsetArchiveActivityFence.Permit screen=HandsetArchiveActivityFence.permit(token,1000);
        screen.cancel();
        assertEquals(false,screen.valid(1001));
    }
    @Test public void foregroundNeverWaitsForLifecycleMonitor(){
        HandsetArchiveActivityFence.Token token=HandsetArchiveActivityFence.observe();
        HandsetArchiveActivityFence.Permit p=HandsetArchiveActivityFence.permit(token,1000);
        CountDownLatch threadStarted=new CountDownLatch(1);
        AtomicReference<Boolean> completed=new AtomicReference<>(false);
        Thread fg=new Thread(()->{
            threadStarted.countDown();
            HandsetArchiveActivityFence.invalidate();
            completed.set(true);
        });
        synchronized(MorningListArchiveCompactor.lifecycleLock()){
            fg.start();
            try{
                threadStarted.await();
                fg.join(1000);
            }catch(InterruptedException e){throw new AssertionError(e);}
            assertEquals(true,completed.get());
            assertEquals(false,p.valid(1001));
        }
    }
}
