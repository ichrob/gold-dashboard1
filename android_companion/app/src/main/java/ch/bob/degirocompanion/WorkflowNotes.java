package ch.bob.degirocompanion;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.UUID;

final class WorkflowNotes {
    interface OpenImage {
        InputStream open() throws IOException;
    }

    private final File directory;

    WorkflowNotes(File directory) {
        this.directory = directory;
    }

    File save(String text, OpenImage image) throws IOException {
        if (text.trim().isEmpty()) throw new IOException("Auftrag ist leer");
        Path root = Files.createDirectories(directory.toPath());
        String id = UUID.randomUUID().toString();
        Path staging = Files.createDirectory(root.resolve("." + id));
        try {
            Files.write(staging.resolve("auftrag.txt"), text.getBytes(StandardCharsets.UTF_8));
            if (image != null) {
                try (InputStream input = image.open();
                     OutputStream output = Files.newOutputStream(staging.resolve("screenshot"))) {
                    byte[] buffer = new byte[16384];
                    long size = 0;
                    int count;
                    while ((count = input.read(buffer)) != -1) {
                        size += count;
                        if (size > 32L * 1024 * 1024) throw new IOException("Screenshot größer als 32 MB");
                        output.write(buffer, 0, count);
                    }
                    if (size == 0) throw new IOException("Screenshot ist leer");
                }
            }
            return Files.move(staging, root.resolve(id), StandardCopyOption.ATOMIC_MOVE).toFile();
        } finally {
            Files.deleteIfExists(staging.resolve("screenshot"));
            Files.deleteIfExists(staging.resolve("auftrag.txt"));
            Files.deleteIfExists(staging);
        }
    }

    List<File> list() {
        List<File> notes = new ArrayList<>();
        File[] entries = directory.listFiles();
        if (entries != null) {
            for (File entry : entries) {
                if (entry.isDirectory() && !entry.getName().startsWith(".")) notes.add(entry);
            }
        }
        notes.sort(Comparator.comparingLong(File::lastModified).reversed());
        return notes;
    }
}
