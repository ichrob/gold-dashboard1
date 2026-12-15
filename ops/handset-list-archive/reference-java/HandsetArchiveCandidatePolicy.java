package ch.bob.degirocompanion;

import java.io.IOException;
import java.nio.file.*;
import java.nio.file.attribute.FileTime;
import java.security.GeneralSecurityException;
import java.util.*;
import java.util.regex.Pattern;
import java.util.regex.Matcher;

/**
 * Isolated candidate gate. No I/O beyond private directory metadata,
 * no upload, no delete. The caller must obtain the protection snapshot
 * from the authenticated current owner state, never from a request.
 */
final class HandsetArchiveCandidatePolicy {
    private static final Pattern BATCH=Pattern.compile("[a-f0-9]{32}");
    private static final Pattern NAME=Pattern.compile("morning-list-confirmed-([a-f0-9]{32})\\.json(\\.gz)?");
    private static final long TTL=120_000L;
    static final class Protection {
        final String active;
        final Set<String> fallbacks;
        final long observedAt;
        final boolean complete, idle;
        Protection(String active,Set<String> fallbacks,long observedAt,boolean complete,boolean idle){
            this.active=active;
            this.fallbacks=fallbacks==null?null:Collections.unmodifiableSet(new HashSet<>(fallbacks));
            this.observedAt=observedAt;this.complete=complete;this.idle=idle;
        }
        boolean valid(long now){
            return complete&&idle&&active!=null&&BATCH.matcher(active).matches()&&fallbacks!=null
                    &&fallbacks.stream().allMatch(x->x!=null&&BATCH.matcher(x).matches())
                    &&observedAt>0&&observedAt<=now&&now-observedAt<=TTL;
        }
        boolean protects(String batch){return batch.equals(active)||fallbacks.contains(batch);}
    }
    static final class Entry {
        final String batch; Path raw,gzip; long newest;
        Entry(String batch){this.batch=batch;}
    }
    static Optional<Path> candidate(Path directory,String batch,Protection p,long now)
            throws IOException {
        if(batch==null||!BATCH.matcher(batch).matches()||p==null||!p.valid(now)||p.protects(batch)
                ||!Files.isDirectory(directory,LinkOption.NOFOLLOW_LINKS)) return Optional.empty();
        // A pending list or interrupted local replacement blocks concurrent preparation.
        if(Files.exists(directory.resolve("morning-list-pending.json"),LinkOption.NOFOLLOW_LINKS)
                ||Files.exists(directory.resolve("morning-list-pending.json.bak"),LinkOption.NOFOLLOW_LINKS)
                ||Files.exists(directory.resolve("morning-list-pending.json.new"),LinkOption.NOFOLLOW_LINKS))
            return Optional.empty();
        Map<String,Entry> entries=new HashMap<>();
        try(DirectoryStream<Path> paths=Files.newDirectoryStream(directory)){
            for(Path path:paths){
                Matcher m=NAME.matcher(path.getFileName().toString());
                if(!m.matches())continue;
                if(!Files.isRegularFile(path,LinkOption.NOFOLLOW_LINKS))return Optional.empty();
                long at=Files.getLastModifiedTime(path,LinkOption.NOFOLLOW_LINKS).toMillis();
                if(at<=0||at>now)return Optional.empty();
                Entry e=entries.computeIfAbsent(m.group(1),Entry::new);
                if(m.group(2)==null)e.raw=path;else e.gzip=path;
                e.newest=Math.max(e.newest,at);
            }
        }
        if(entries.size()<4)return Optional.empty();
        List<Entry> order=new ArrayList<>(entries.values());
        order.sort(Comparator.comparingLong((Entry e)->e.newest).reversed());
        Entry target=entries.get(batch);
        if(target==null||target.raw!=null||target.gzip==null||target.newest>=order.get(2).newest)
            return Optional.empty();
        Path legacy=directory.resolve("morning-list-received-"+batch+".json");
        if(Files.exists(legacy,LinkOption.NOFOLLOW_LINKS)||Files.exists(legacy.resolveSibling(legacy.getFileName()+".gz"),LinkOption.NOFOLLOW_LINKS))
            return Optional.empty();
        if(Files.exists(target.gzip.resolveSibling(target.gzip.getFileName()+".part"),LinkOption.NOFOLLOW_LINKS))
            return Optional.empty();
        return Optional.of(target.gzip);
    }
    /**
     * Call only with the device's archive lifecycle lock held and a trusted
     * fresh snapshot. This method creates only a new ciphertext staging file;
     * even a successful result has no deletion authority.
     */
    static HandsetListArchiveEnvelope.Envelope prepare(Path directory,String batch,Protection p,long now,
             java.security.PublicKey encryption,java.security.PublicKey device,
             HandsetListArchiveEnvelope.Signer signer,Path destination)
             throws IOException,GeneralSecurityException {
        Path selected=candidate(directory,batch,p,now)
                .orElseThrow(()->new GeneralSecurityException("archive-protected-or-unconfirmed"));
        return HandsetListArchiveEnvelope.seal(selected,batch,encryption,device,signer,destination);
    }
    private HandsetArchiveCandidatePolicy(){}
}
