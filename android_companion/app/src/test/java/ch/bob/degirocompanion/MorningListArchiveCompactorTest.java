package ch.bob.degirocompanion;

import org.junit.Test;
import static org.junit.Assert.*;
import java.io.*;
import java.nio.file.*;
import java.nio.file.attribute.FileTime;
import java.util.Arrays;
import java.util.zip.GZIPInputStream;
import java.util.zip.GZIPOutputStream;

public class MorningListArchiveCompactorTest {
    private static final long NOW=1_800_000_000_000L;
    private static String name(char c) { char[] chars=new char[32]; Arrays.fill(chars,c); return "morning-list-confirmed-"+new String(chars)+".json"; }
    private static byte[] data() { byte[] data=new byte[160_000]; for(int i=0;i<data.length;i++) data[i]=(byte)(i%53); return data; }
    private static Path source(Path dir,char c,int hours) throws IOException {
        Path p=Files.write(dir.resolve(name(c)),data()); Files.setLastModifiedTime(p,FileTime.fromMillis(NOW-hours*3600000L)); return p;
    }
    private static Path gzip(Path raw) { return raw.resolveSibling(raw.getFileName()+".gz"); }
    private static void cleanup(Path root) throws IOException {
        try(java.util.stream.Stream<Path> files=Files.walk(root)) { for(Path p:(Iterable<Path>)files.sorted(java.util.Comparator.reverseOrder())::iterator) Files.deleteIfExists(p); }
    }
    @Test public void onlyOlderConfirmedCopiesCompactAndRestoreExactly() throws Exception {
        Path dir=Files.createTempDirectory("bob-list-test");
        try {
            Path a=source(dir,'a',0),b=source(dir,'b',24),c=source(dir,'c',48),d=source(dir,'d',72),e=source(dir,'e',96);
            Path pending=Files.write(dir.resolve("morning-list-pending.json"),data());
            Path checkpoint=Files.write(dir.resolve("morning-list-checkpoint.json"),data());
            Path rejected=Files.write(dir.resolve("morning-list-previous-"+name('f').substring(22)),data());
            Path unknown=Files.write(dir.resolve(name('f').replace("confirmed","received")),data());
            Files.setLastModifiedTime(unknown,FileTime.fromMillis(NOW+7200000L));
            long saved=MorningListArchiveCompactor.compact(dir.toFile(),NOW,12,()->false);
            assertTrue(saved>0); assertTrue(Files.exists(a)); assertTrue(Files.exists(b)); assertTrue(Files.exists(c));
            assertTrue(Files.exists(pending)); assertTrue(Files.exists(checkpoint)); assertTrue(Files.exists(rejected)); assertTrue(Files.exists(unknown));
            for(Path p:new Path[]{d,e}) { assertFalse(Files.exists(p)); try(InputStream in=new GZIPInputStream(Files.newInputStream(gzip(p)))) { ByteArrayOutputStream out=new ByteArrayOutputStream(); byte[] buf=new byte[4096]; int n; while((n=in.read(buf))!=-1) out.write(buf,0,n); assertArrayEquals(data(),out.toByteArray()); } }
            MorningListArchiveCompactor.Review review=MorningListArchiveCompactor.review(dir.toFile(),NOW);
            assertEquals(2,review.externalReview); assertEquals(2,review.compacted); assertEquals(0,review.eligible);
            assertEquals(0,MorningListArchiveCompactor.compact(dir.toFile(),NOW,12,()->false));
        } finally { cleanup(dir); }
    }
    @Test public void mixedLegacyCannotDisplaceLatestConfirmedOrBeCompacted() throws Exception {
        Path dir=Files.createTempDirectory("bob-list-confirmation");
        try {
            Path a=source(dir,'a',5),b=source(dir,'b',6),c=source(dir,'c',7),d=source(dir,'d',8);
            Path legacy=Files.write(dir.resolve(name('e').replace("confirmed","received")),data());
            Files.setLastModifiedTime(legacy,FileTime.fromMillis(NOW-3600000L));
            assertTrue(MorningListArchiveCompactor.compact(dir.toFile(),NOW,12,()->false)>0);
            assertTrue(Files.exists(a)); assertTrue(Files.exists(b)); assertTrue(Files.exists(c));
            assertArrayEquals(data(),Files.readAllBytes(legacy)); assertFalse(Files.exists(gzip(legacy)));
            assertFalse(Files.exists(d)); assertTrue(Files.exists(gzip(d)));
            MorningListArchiveCompactor.Review review=MorningListArchiveCompactor.review(dir.toFile(),NOW);
            assertEquals(1,review.legacyUnknown);assertEquals(1,review.externalReview);
        } finally {cleanup(dir);}
    }
    @Test public void confirmedTimestampUncertaintyAndCutoffTiesFailClosed() throws Exception {
        Path dir=Files.createTempDirectory("bob-list-time");
        try {
            source(dir,'a',0);source(dir,'b',1);Path c=source(dir,'c',2),d=source(dir,'d',2);
            assertEquals(0,MorningListArchiveCompactor.compact(dir.toFile(),NOW,12,()->false));
            assertTrue(Files.exists(c));assertTrue(Files.exists(d));
            Path unknown=source(dir,'e',-1);
            Path older=source(dir,'f',10);
            assertEquals(0,MorningListArchiveCompactor.compact(dir.toFile(),NOW,12,()->false));
            assertTrue(Files.exists(older));assertTrue(Files.exists(unknown));
        } finally {cleanup(dir);}
    }
    @Test public void corruptOrDifferentArchiveNeverRemovesOriginal() throws Exception {
        Path dir=Files.createTempDirectory("bob-list-test");
        try {
            source(dir,'a',0);source(dir,'b',1);source(dir,'c',2);Path d=source(dir,'d',3),e=source(dir,'e',4);
            Files.write(gzip(d),new byte[]{1,2,3}); Files.setLastModifiedTime(gzip(d),Files.getLastModifiedTime(d));
            try(OutputStream out=new GZIPOutputStream(Files.newOutputStream(gzip(e)))) {out.write(new byte[40_000]);} Files.setLastModifiedTime(gzip(e),Files.getLastModifiedTime(e));
            assertEquals(0,MorningListArchiveCompactor.compact(dir.toFile(),NOW,12,()->false));
            assertArrayEquals(data(),Files.readAllBytes(d));assertArrayEquals(data(),Files.readAllBytes(e));
            assertArrayEquals(new byte[]{1,2,3},Files.readAllBytes(gzip(d)));
        } finally {cleanup(dir);}
    }
    @Test public void interruptedWorkAndOnlyThreeListsRemainProtected() throws Exception {
        Path dir=Files.createTempDirectory("bob-list-test");
        try {
            Path a=source(dir,'a',240),b=source(dir,'b',264),c=source(dir,'c',288);
            assertEquals(0,MorningListArchiveCompactor.compact(dir.toFile(),NOW,12,()->false));
            Path d=source(dir,'d',312);
            java.util.concurrent.atomic.AtomicInteger checks=new java.util.concurrent.atomic.AtomicInteger();
            assertEquals(0,MorningListArchiveCompactor.compact(dir.toFile(),NOW,12,()->checks.incrementAndGet()>4));
            assertArrayEquals(data(),Files.readAllBytes(d)); assertTrue(Files.exists(a));assertTrue(Files.exists(b));assertTrue(Files.exists(c));
            assertTrue(MorningListArchiveCompactor.compact(dir.toFile(),NOW,12,()->false)>0);
        } finally {cleanup(dir);}
    }
}
