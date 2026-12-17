package ch.bob.degirocompanion;
import org.junit.Test;
import static org.junit.Assert.*;
import java.io.*;
import java.net.URI;
import java.nio.file.*;
import java.security.*;
import java.util.*;

public class HandsetArchiveAndroidWireTest {
    @Test public void strictlyBoundedOriginAndRoutes() throws Exception {
        URI origin=HandsetArchiveAndroidWire.origin("https://archive.example.invalid/");
        assertEquals("https://archive.example.invalid/v1/archive",HandsetArchiveAndroidWire.target(origin,"/v1/archive").toString());
        for(String bad:new String[]{"http://archive.example.invalid","https://user@archive.example.invalid",
            "https://archive.example.invalid/x","https://archive.example.invalid?q=x","https://archive.example.invalid/#x",
            "https://archive.example.invalid:8443","//archive.example.invalid"}) {
            try{HandsetArchiveAndroidWire.origin(bad);fail(bad);}catch(GeneralSecurityException expected){}
        }
        for(String bad:new String[]{"//evil.example.invalid","/v1/recover","/v1/archive?x=1","/v1/../v1/archive"}) {
            try{HandsetArchiveAndroidWire.target(origin,bad);fail(bad);}catch(GeneralSecurityException expected){}
        }
    }
    @Test public void boundedResponses() throws Exception {
        assertEquals(32768,HandsetArchiveAndroidWire.bounded(new ByteArrayInputStream(new byte[32768])).length);
        for(int n:new int[]{0,32769})try{
            HandsetArchiveAndroidWire.bounded(new ByteArrayInputStream(new byte[n]));fail();
        }catch(IOException expected){}
    }
    @Test public void rejectWrongCipherBeforeAnyNetwork() throws Exception {
        byte[] bytes=new byte[45];
        StringBuilder hex=new StringBuilder();
        for(byte b:MessageDigest.getInstance("SHA-256").digest(bytes))hex.append(String.format("%02x",b&255));
        HandsetArchiveRequest.Request request=new HandsetArchiveRequest.Request(
            "/v1/archive","unused","bob-handset-list/v1/"+hex,bytes.length,Collections.emptyMap());
        Path p=Files.createTempFile("archive-wire-test",".cipher");
        try {
            Files.write(p,bytes);
            try(RandomAccessFile f=HandsetArchiveAndroidWire.openCiphertext(p,request)){assertEquals(0,f.getFilePointer());}
            bytes[0]=1;Files.write(p,bytes);
            try{HandsetArchiveAndroidWire.post(URI.create("https://archive.example.invalid"),request,p);fail();}
            catch(GeneralSecurityException expected){}
        }finally{Files.deleteIfExists(p);}
    }
}
