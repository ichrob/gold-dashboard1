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
        if (intent.action == OwnerOfflineBudgetProtocol.ACTION) {
            // This signed native caller may only run the fixed local fixture.
            // No broker launch, accessibility action, remote command or order path.
            setResult(RESULT_CANCELED)
            val id = acceptOwnerOfflineTest(state)
            if (id == null) finish() else runLocalBudget(id)
            return
        }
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

    private fun acceptOwnerOfflineTest(state: Bundle?): String? {
        if (state != null || intent.data != null || intent.type != null || intent.clipData != null ||
            !OwnerBridgeTrust.trusted(this, OwnerOfflineBudgetProtocol.ACTION)) return null
        return try {
            val keys = intent.extras?.keySet() ?: return null
            if (keys != setOf(OwnerOfflineBudgetProtocol.CASE, OwnerOfflineBudgetProtocol.ID, OwnerOfflineBudgetProtocol.ISSUED)) return null
            val id = intent.getStringExtra(OwnerOfflineBudgetProtocol.ID) ?: return null
            val issued = intent.getLongExtra(OwnerOfflineBudgetProtocol.ISSUED, 0L)
            val prefs = getSharedPreferences("owner_offline_budget_receipts_v1", MODE_PRIVATE)
            if (!OwnerOfflineBudgetProtocol.valid(intent.getStringExtra(OwnerOfflineBudgetProtocol.CASE),
                    id, issued, System.currentTimeMillis(), prefs.getLong("last_issued", 0L))) return null
            // Persist consumption before any local View click; Android runs this activity on its main thread.
            if (!prefs.edit().putLong("last_issued", issued).commit()) return null
            id
        } catch (_: RuntimeException) { null }
    }

    private fun runLocalBudget(approvalId: String? = null) =
        LocalBudgetTestScreen.show(this, approvalId)
}
