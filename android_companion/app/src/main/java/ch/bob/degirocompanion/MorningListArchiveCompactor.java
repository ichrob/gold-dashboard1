package ch.bob.degirocompanion;

import java.io.*;
import java.nio.channels.FileChannel;
import java.nio.file.*;
import java.nio.file.attribute.FileTime;
import java.util.*;
import java.util.function.BooleanSupplier;
import java.util.regex.Pattern;
import java.util.zip.GZIPInputStream;
import java.util.zip.GZIPOutputStream;

/** Private, reversible local compaction. Never an off-device backup or permission to delete an archive. */
final class MorningListArchiveCompactor {
    private static final Pattern RAW = Pattern.compile("^morning-list-(confirmed|received)-[a-f0-9]{32}\\.json$");
    private static final Pattern CONFIRMED = Pattern.compile("^morning-list-confirmed-[a-f0-9]{32}\\.json$");
    private static final long MAX_BYTES = 64L * 1024 * 1024;
    private static final int BUFFER = 32 * 1024;
    private static final int KEEP = 3;

    static final class Review {
        final int externalReview, compacted, eligible, legacyUnknown;
        final long gzipBytes;
        Review(int externalReview, int compacted, int eligible, int legacyUnknown, long gzipBytes) {
            this.externalReview = externalReview; this.compacted = compacted;
            this.eligible = eligible; this.legacyUnknown=legacyUnknown; this.gzipBytes = gzipBytes;
        }
    }
    private static final class Entry {
        final String name; final Path raw, gzip; final long time;
        final boolean hasRaw, hasGzip;
        Entry(Path dir, String name, long now) throws IOException {
            this.name=name; raw=dir.resolve(name); gzip=dir.resolve(name+".gz");
            hasRaw=regular(raw); hasGzip=regular(gzip);
            // If a crash left both copies, rank by the newer timestamp to protect recent evidence.
            long r=hasRaw?Files.getLastModifiedTime(raw,LinkOption.NOFOLLOW_LINKS).toMillis():0;
            long g=hasGzip?Files.getLastModifiedTime(gzip,LinkOption.NOFOLLOW_LINKS).toMillis():0;
            long t=Math.max(r,g);
            time=t>0 && t<=now?t:0;
        }
    }
    private static boolean regular(Path p) { return Files.isRegularFile(p, LinkOption.NOFOLLOW_LINKS); }
    private static List<Entry> inventory(Path dir,long now) throws IOException {
        Set<String> names=new HashSet<>();
        try (DirectoryStream<Path> files=Files.newDirectoryStream(dir)) {
            for (Path p:files) {
                if (!regular(p)) continue;
                String name=p.getFileName().toString();
                if (name.endsWith(".gz")) name=name.substring(0,name.length()-3);
                if (RAW.matcher(name).matches()) names.add(name);
            }
        }
        List<Entry> entries=new ArrayList<>();
        for (String name:names) {
            Entry e=new Entry(dir,name,now);
            entries.add(e); // retain uncertainty in inventory; fail closed for confirmed compaction
        }
        entries.sort(Comparator.comparingLong((Entry e)->e.time).reversed().thenComparing(e->e.name));
        return entries;
    }
    /** Strictly older than the third explicit confirmation. Ties or an
     * uncertain confirmation timestamp never justify compaction. */
    private static long confirmedCutoff(List<Entry> entries) {
        int count=0; long cutoff=0;
        for(Entry e:entries) if(CONFIRMED.matcher(e.name).matches()) {
            if(e.time<=0) return 0;
            if(++count==KEEP) cutoff=e.time;
        }
        return cutoff;
    }
    static Review review(File directory,long now) throws IOException {
        List<Entry> entries=inventory(directory.toPath(),now);
        int external=0, compacted=0, eligible=0, legacy=0; long bytes=0;
        long cutoff=confirmedCutoff(entries);
        for (Entry e:entries) {
            if (!e.hasRaw && e.hasGzip) { compacted++; bytes+=Files.size(e.gzip); }
            if (!CONFIRMED.matcher(e.name).matches()) { legacy++; continue; }
            if (cutoff>0 && e.time<cutoff) { external++; if(e.hasRaw) eligible++; }
        }
        return new Review(external,compacted,eligible,legacy,bytes);
    }
    /** Shared monitor for the actual outbox/confirmed-file mutations and future
     * archive stage/cleanup. static synchronized compact() uses this exact
     * monitor. No network may be called while it is held. */
    static Object lifecycleLock() { return MorningListArchiveCompactor.class; }
    /** Bounded work; the latest three, outbox, checkpoints and unconfirmed files are untouched. */
    static synchronized long compact(File directory,long now,int maxAttempts,BooleanSupplier abort) throws IOException {
        List<Entry> entries=inventory(directory.toPath(),now);
        long saved=0; int attempts=0; long cutoff=confirmedCutoff(entries);
        if(cutoff<=0) return 0;
        for (Entry e:entries) {
            if(attempts>=maxAttempts || abort.getAsBoolean()) break;
            // Legacy receipt names never prove explicit list acceptance.
            // Count only confirmed names so mixed legacy entries cannot push
            // one of the three latest confirmed lists into compaction.
            if (!CONFIRMED.matcher(e.name).matches() || e.time>=cutoff || !e.hasRaw) continue;
            attempts++;
            try { saved+=compactOne(e,abort); }
            catch (IOException | RuntimeException ignored) { /* keep original, try again later */ }
        }
        return saved;
    }
    private static long compactOne(Entry e,BooleanSupplier abort) throws IOException {
        if (!regular(e.raw)) return 0;
        long size=Files.size(e.raw);
        FileTime mtime=Files.getLastModifiedTime(e.raw,LinkOption.NOFOLLOW_LINKS);
        if (size<=0 || size>MAX_BYTES || abort.getAsBoolean()) return 0;
        Path part=e.raw.resolveSibling(e.name+".gz.part");
        // A previous interruption may leave an incomplete temporary file. Only remove our
        // exact regular temp name while the complete raw original still exists.
        if (regular(part)) Files.delete(part);
        if (!Files.exists(e.gzip,LinkOption.NOFOLLOW_LINKS)) {
            // Avoid a second large copy on a nearly full device, fail closed if unavailable.
            if (Files.getFileStore(e.raw).getUsableSpace()<size+1024L*1024L) return 0;
            boolean created=false;
            try {
                Files.createFile(part); created=true;
                try (FileOutputStream file=new FileOutputStream(part.toFile());
                     GZIPOutputStream out=new GZIPOutputStream(new BufferedOutputStream(file,BUFFER),BUFFER);
                     InputStream in=new BufferedInputStream(Files.newInputStream(e.raw),BUFFER)) {
                    byte[] buffer=new byte[BUFFER]; int n;
                    while ((n=in.read(buffer))!=-1) {
                        if (abort.getAsBoolean()) return 0;
                        out.write(buffer,0,n);
                    }
                    out.finish(); out.flush(); file.getFD().sync();
                }
                if (abort.getAsBoolean() || Files.size(part)>=size || !same(e.raw,part,abort)) return 0;
                Files.setLastModifiedTime(part,mtime);
                // Same directory, no replace: a conflicting archive must never be overwritten.
                Files.move(part,e.gzip); created=false;
            } finally { if (created) Files.deleteIfExists(part); }
        }
        if (!regular(e.gzip) || Files.size(e.gzip)>=size || abort.getAsBoolean()) return 0;
        // Read the FINAL archive, decompress through EOF (including CRC), compare every byte
        // against the original independently of the compression stream. Force both file and
        // directory metadata before removing the redundant uncompressed representation.
        if (!same(e.raw,e.gzip,abort)) return 0;
        if (Files.size(e.raw)!=size || !Files.getLastModifiedTime(e.raw,LinkOption.NOFOLLOW_LINKS).equals(mtime)) return 0;
        try (FileChannel f=FileChannel.open(e.gzip,StandardOpenOption.WRITE)) { f.force(true); }
        try (FileChannel d=FileChannel.open(e.raw.getParent(),StandardOpenOption.READ)) { d.force(true); }
        if (abort.getAsBoolean()) return 0;
        long difference=size-Files.size(e.gzip);
        Files.delete(e.raw); // verified compressed original stays in the same private app directory
        return difference;
    }
    private static boolean same(Path raw,Path gzip,BooleanSupplier abort) throws IOException {
        try (InputStream a=new BufferedInputStream(Files.newInputStream(raw),BUFFER);
             InputStream b=new BufferedInputStream(new GZIPInputStream(Files.newInputStream(gzip),BUFFER),BUFFER)) {
            byte[] x=new byte[BUFFER], y=new byte[BUFFER];
            while (!abort.getAsBoolean()) {
                int n=fill(a,x), m=fill(b,y);
                if (n!=m) return false;
                if (n==0) return true;
                for(int i=0;i<n;i++) if(x[i]!=y[i]) return false;
            }
            return false;
        }
    }
    private static int fill(InputStream in,byte[] bytes) throws IOException {
        int at=0;
        while(at<bytes.length) { int n=in.read(bytes,at,bytes.length-at); if(n<0) break; at+=n; }
        return at;
    }
    private MorningListArchiveCompactor() {}
}
