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
}
