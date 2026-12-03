package ch.bob.researchlab;

import android.content.Context;
import android.content.pm.PackageManager;
import android.os.Debug;
import android.os.SystemClock;
import android.util.Log;

import androidx.test.core.app.ApplicationProvider;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.json.JSONObject;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;

import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class OfflineResearchDeviceTest {
    private String asset(Context c, String name) throws Exception {
        try (InputStream in = c.getAssets().open(name)) {
            return new String(in.readAllBytes(), StandardCharsets.UTF_8);
        }
    }

    @Test public void embeddedPythonMatchesHostResearchReport() throws Exception {
        Context c = ApplicationProvider.getApplicationContext();
        assertEquals("ch.bob.researchlab", c.getPackageName());
        assertEquals(PackageManager.PERMISSION_DENIED,
                c.checkSelfPermission("android.permission.INTERNET"));
        assertEquals(PackageManager.PERMISSION_DENIED,
                c.checkSelfPermission("com.termux.permission.RUN_COMMAND"));
        String input = asset(c, "fixture.json");
        String expected = asset(c, "expected.json");
        long started = SystemClock.elapsedRealtime();
        long pssBefore = Debug.getPss();
        if (!Python.isStarted()) Python.start(new AndroidPlatform(c));
        String actual = Python.getInstance().getModule("bob_native_lab")
                .callAttr("calculate_fixture", input).toJava(String.class);
        long elapsed = SystemClock.elapsedRealtime() - started;
        long pssAfter = Debug.getPss();
        assertEquals(expected, actual);
        JSONObject report = new JSONObject(actual);
        assertEquals("descriptive_only", report.getString("status"));
        assertFalse(report.getBoolean("automaticOrder"));
        assertFalse(report.getBoolean("storageWritten"));
        assertFalse(report.getBoolean("liveRuleChanged"));
        Log.i("BobOfflineResearchLab", "synthetic_parity=true elapsedMs=" + elapsed
                + " pssBeforeKiB=" + pssBefore + " pssAfterKiB=" + pssAfter);
    }
}
