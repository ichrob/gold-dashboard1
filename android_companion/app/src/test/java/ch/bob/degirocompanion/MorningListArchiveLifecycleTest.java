package ch.bob.degirocompanion;

import org.junit.Test;
import static org.junit.Assert.*;
import java.nio.file.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicReference;

public class MorningListArchiveLifecycleTest {
    @Test public void realCompactorUsesExactOwnerMonitor()throws Exception{
        Path empty=Files.createTempDirectory("archive-lock");
        CountDownLatch entering=new CountDownLatch(1),finished=new CountDownLatch(1);
        AtomicReference<Throwable> error=new AtomicReference<>();
        Thread worker=new Thread(()->{
            entering.countDown();
            try{MorningListArchiveCompactor.compact(empty.toFile(),System.currentTimeMillis(),1,()->false);}
            catch(Throwable t){error.set(t);}
            finally{finished.countDown();}
        });
        try {
            Object owner=MorningListArchiveCompactor.lifecycleLock();
            assertEquals(MorningListArchiveCompactor.class,owner);
            synchronized(owner){
                worker.start();
                if(!entering.await(2,TimeUnit.SECONDS))fail("compaction did not start");
                long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(2);
                while(worker.getState()!=Thread.State.BLOCKED&&System.nanoTime()<deadline)Thread.sleep(5);
                assertEquals(Thread.State.BLOCKED,worker.getState());
                assertEquals(1L,finished.getCount());
            }
            if(!finished.await(2,TimeUnit.SECONDS))fail("compactor did not resume");
            assertEquals(null,error.get());
        }finally{worker.join(2000);Files.deleteIfExists(empty);}
    }
}
