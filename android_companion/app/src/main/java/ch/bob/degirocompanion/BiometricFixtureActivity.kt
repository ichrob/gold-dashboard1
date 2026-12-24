package ch.bob.degirocompanion

import android.app.Activity
import android.content.Intent
import android.hardware.biometrics.BiometricManager
import android.hardware.biometrics.BiometricPrompt
import android.os.Build
import android.os.Bundle
import android.os.CancellationSignal
import android.os.SystemClock
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import java.util.UUID

/** Only locally openable. A successful system biometric prompt starts the fixed external TEST app. */
class BiometricFixtureActivity : Activity() {
    private lateinit var status: TextView
    private lateinit var start: Button
    private var pending: CancellationSignal? = null
    private var active = false

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(24, 24, 24, 24) }
        root.addView(TextView(this).apply {
            text = "App-übergreifender Navigationstest\nNur die eigene, gleich signierte Offline-Test-App. Ein Klick, keine Broker-App."
            textSize = 18f
        })
        status = TextView(this).apply { textSize = 16f }
        root.addView(status)
        start = Button(this).apply {
            text = "Biometrisch freigeben und testen"
            isAllCaps = false
            setOnClickListener { authenticate() }
        }
        root.addView(start)
        root.addView(Button(this).apply {
            text = "STOPP"; setOnClickListener {
                pending?.cancel(); pending = null
                WorkflowService.stop(); showStatus()
            }
        })
        setContentView(root)
    }

    private fun showStatus() {
        val p = getSharedPreferences(BiometricFixtureSession.PREFS, MODE_PRIVATE)
        val value = p.getString("state", "NO_TEST")
        status.text = if (value == "PASSED" && p.getBoolean("destinationVerified", false) && p.getInt("clicks", 0) == 1)
            "Testziel bestätigt · 1 Klick · 0 Orders\nBiometrie erfolgreich · keine biometrischen Daten gespeichert"
        else "Letzter Test: " + value + " · Klicks: " + p.getInt("clicks", 0)
        start.isEnabled = pending == null
    }
    override fun onResume() { super.onResume(); active = true; showStatus() }
    override fun onPause() { active = false; super.onPause() }
    override fun onStop() {
        pending?.cancel(); pending = null
        super.onStop()
    }
    override fun onDestroy() { pending?.cancel(); pending = null; super.onDestroy() }

    private fun authenticate() {
        if (pending != null || !active || Build.VERSION.SDK_INT < 30) {
            status.text = "Starke Biometrie ab Android 11 erforderlich."; return
        }
        if (!BiometricFixtureSession.isTrustedFixture(this)) {
            status.text = "Gleich signierte Offline-Test-App fehlt. Kein Klick."; return
        }
        if (WorkflowService.instance == null) {
            status.text = "Auftrags-Bedienungshilfe einschalten. Kein Klick."; return
        }
        if (BobSecurityV25Store.practiceLocked(this) || !WorkflowSecuritySettings.permitsExecution(WorkflowSecuritySettings.load(this))) {
            status.text = "Nur-Lesen-Regel aktiv. Kein Klick."; return
        }
        val manager = getSystemService(BiometricManager::class.java)
        if (manager?.canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG) != BiometricManager.BIOMETRIC_SUCCESS) {
            status.text = "Keine starke Biometrie verfügbar. Kein Klick."; return
        }
        val signal = CancellationSignal()
        pending = signal
        start.isEnabled = false
        val id = UUID.randomUUID().toString()
        val prefs = getSharedPreferences(BiometricFixtureSession.PREFS, MODE_PRIVATE)
        if (!prefs.edit().clear().putString("runId", id).putString("state", "AUTH_PENDING")
                .putInt("clicks", 0).putBoolean("biometricVerified", false)
                .putBoolean("destinationVerified", false).commit()) {
            pending = null; start.isEnabled = true; status.text = "Testprotokoll nicht verfügbar. Kein Klick."; return
        }
        fun failed() {
            if (pending !== signal) return
            pending = null; start.isEnabled = true
            prefs.edit().putString("state", "AUTH_CANCELLED").commit()
            status.text = "Keine Freigabe · kein Klick."
        }
        try {
            BiometricPrompt.Builder(this)
                .setTitle("Einmaligen Offline-Navigationstest freigeben")
                .setSubtitle("Ein Klick in der eigenen Test-App, kein Handel")
                .setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_STRONG)
                .setConfirmationRequired(true)
                .setNegativeButton("Abbrechen", mainExecutor) { _, _ -> failed() }
                .build().authenticate(signal, mainExecutor, object : BiometricPrompt.AuthenticationCallback() {
                    override fun onAuthenticationError(errorCode: Int, errString: CharSequence) { failed() }
                    override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                        if (pending !== signal || signal.isCanceled || !active || isFinishing || isDestroyed) { failed(); return }
                        pending = null; start.isEnabled = true
                        val grant = BiometricFixturePermit.fromBiometricResult(id, SystemClock.elapsedRealtime(),
                            result.authenticationType == BiometricPrompt.AUTHENTICATION_RESULT_TYPE_BIOMETRIC)
                        if (grant == null || WorkflowService.instance?.startBiometricFixture(grant) != true) {
                            prefs.edit().putString("state", "AUTH_REJECTED").commit()
                            status.text = "Freigabe nicht verwendbar. Kein Klick."; return
                        }
                        try {
                            startActivity(Intent().setClassName(BiometricFixturePermit.PACKAGE,
                                BiometricFixturePermit.PACKAGE + ".MainActivity")
                                .putExtra("mode", BiometricFixturePermit.MODE)
                                .putExtra(BiometricFixturePermit.EXTRA_ID, id))
                        } catch (_: RuntimeException) {
                            WorkflowService.stop(); status.text = "Test-App nicht startbar. Kein Klick."
                        }
                    }
                })
        } catch (_: RuntimeException) { failed() }
    }
}
