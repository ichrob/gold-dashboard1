package ch.bob.degirocompanion

import android.app.Activity
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.Intent
import android.os.Bundle
import android.widget.Toast

class BudgetLaunchActivity : Activity() {
    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        if (intent.action == "ch.bob.zwei.LOCAL_BUDGET_V1") {
            if (state != null || callingPackage != "ch.bob.zwei.hilfe" ||
                intent.data != null || intent.getStringExtra("case") != "500/1/407") {
                finish()
                return
            }
            runLocalBudget()
            return
        }
        if (state != null || intent.action != Intent.ACTION_VIEW ||
            intent.dataString != "bobhandy://open-degiro") {
            finish()
            return
        }

        // The exported link itself is not authorization to use a credential.
        // Only a native owner tap may dispatch the existing local login capability.
        AlertDialog.Builder(this)
            .setTitle("DEGIRO für Budgettest öffnen")
            .setMessage("Bob kann die bereits lokal eingerichtete PIN einmal verwenden. Nur wählen, wenn die PIN korrekt ist und bei einer PIN-Abfrage alle fünf Felder leer sind. Keine Order und kein automatisches Ausfüllen einer Order. Alternativ DEGIRO nur öffnen und selbst anmelden.")
            .setPositiveButton("Einmal lokal anmelden") { _, _ ->
                startActivity(Intent(this, ProductReadActivity::class.java)
                    .putExtra(ProductReadActivity.EXTRA_CAPABILITY, "Gespeicherte PIN einmal eingeben"))
                finish()
            }
            .setNeutralButton("Nur öffnen") { _, _ -> openBroker() }
            .setNegativeButton("Abbrechen") { _, _ -> finish() }
            .setOnCancelListener { finish() }
            .show()
    }

    private fun openBroker() {
        val launch = packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE)
        try {
            if (launch == null) throw ActivityNotFoundException()
            startActivity(launch)
        } catch (_: ActivityNotFoundException) {
            Toast.makeText(this, "DEGIRO-App auf diesem Gerät nicht startbar.", Toast.LENGTH_LONG).show()
        } finally {
            finish()
        }
    }

    private fun runLocalBudget() {
        val root = android.widget.LinearLayout(this).apply {
            orientation = android.widget.LinearLayout.VERTICAL
            gravity = android.view.Gravity.CENTER
        }
        val lines = listOf("Bob Handy · Offline-Test", "Testprodukt · Keine Order",
            "Budget 5,00 EUR", "Stückzahl 1", "Limit 4,07 EUR", "Rest vor Gebühren 0,93 EUR")
        val fields = lines.map { label ->
            android.widget.TextView(this).apply {
                text = label
                textSize = 18f
                root.addView(this)
            }
        }
        val button = android.widget.Button(this).apply {
            text = "Bestätigen"
            isEnabled = false
            root.addView(this)
        }
        setContentView(root)
        var automatic = false
        button.setOnClickListener {
            if (automatic && hasWindowFocus() && !isFinishing && !isDestroyed &&
                button.isShown && button.text.toString() == "Bestätigen" &&
                fields.indices.all { fields[it].text.toString() == lines[it] }) {
                setResult(RESULT_OK, Intent().putExtra("outcome", "LOCAL_CLICK_OK"))
            }
            finish()
        }
        root.postDelayed({
            if (!isFinishing && !isDestroyed && hasWindowFocus() && button.isShown) {
                automatic = true
                button.isEnabled = true
                button.performClick()
                automatic = false
            }
            if (!isFinishing && !isDestroyed) finish()
        }, 1600L)
    }
}
