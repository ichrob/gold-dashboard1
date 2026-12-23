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

    private fun runLocalBudget(approvalId: String? = null) {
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
            isAllCaps = false
            isEnabled = false
            root.addView(this)
        }
        val status = android.widget.TextView(this).apply {
            text = "Offline-Test: Bestätigen wird gesucht."
            root.addView(this)
        }
        setContentView(root)
        var automatic = false
        var clickCount = 0
        val success = "Testklick bestätigt · 0 Orders"
        fun active() = hasWindowFocus() && !isFinishing && !isDestroyed &&
            root.isAttachedToWindow && root.isShown
        fun fixtureMatches() = fields.indices.all { fields[it].text.toString() == lines[it] }

        button.setOnClickListener {
            if (automatic && active() && clickCount == 0 &&
                button.isShown && button.text.toString() == "Bestätigen" && fixtureMatches()) {
                clickCount++
                button.isEnabled = false
                status.text = success
            }
        }

        // Read and locate only the fixed, locally constructed offline screen.
        // No accessibility service, external window, gesture, or order path.
        fun collectButtons(view: android.view.View, into: MutableList<android.widget.Button>) {
            if (view is android.widget.Button) into.add(view)
            if (view is android.view.ViewGroup) {
                for (i in 0 until view.childCount) collectButtons(view.getChildAt(i), into)
            }
        }
        fun observe(view: android.widget.Button): LocalBudgetClickPolicy.Candidate {
            val rect = android.graphics.Rect()
            val visible = view.isAttachedToWindow && view.isShown && view.alpha > 0f &&
                view.getGlobalVisibleRect(rect) && !rect.isEmpty
            return LocalBudgetClickPolicy.Candidate(
                view.text.toString(), visible, view.isEnabled, view.isClickable && view.hasOnClickListeners()
            )
        }
        fun fail(code: String) {
            status.text = "Offline-Test angehalten: $code"
            setResult(RESULT_CANCELED, Intent().putExtra("outcome", code))
            finish()
        }
        fun attempt(remaining: Int) {
            if (isFinishing || isDestroyed) return
            if (!active()) {
                if (remaining > 0) root.postDelayed({ attempt(remaining - 1) }, 150L)
                else fail("LOCAL_WINDOW_NOT_READY")
                return
            }
            if (!fixtureMatches()) {
                fail("LOCAL_FIXTURE_CHANGED")
                return
            }
            button.isEnabled = true
            val candidates = mutableListOf<android.widget.Button>()
            collectButtons(root, candidates)
            val index = LocalBudgetClickPolicy.select(candidates.map(::observe))
            val target = candidates.getOrNull(index)
            // Even a different matching local View is not the synthetic test button.
            if (target !== button) {
                button.isEnabled = false
                fail("LOCAL_CONFIRM_NOT_UNIQUE_VISIBLE")
                return
            }
            status.text = "Bestätigen erkannt und sichtbar."
            automatic = true
            val dispatched = try { button.performClick() } finally { automatic = false }
            if (LocalBudgetClickPolicy.isVerified(dispatched, clickCount, status.text.toString() == success)
                && !button.isEnabled && fixtureMatches()) {
                val receipt = Intent()
                    .putExtra("outcome", "LOCAL_CLICK_OK")
                    .putExtra("observed_label", "Bestätigen")
                    .putExtra("click_count", clickCount)
                    .putExtra("local_only", true)
                if (approvalId != null) receipt.putExtra(OwnerOfflineBudgetProtocol.ID, approvalId)
                setResult(RESULT_OK, receipt)
                finish()
            } else {
                button.isEnabled = false
                fail("LOCAL_CLICK_NOT_VERIFIED")
            }
        }
        root.postDelayed({ attempt(4) }, 1600L)
    }
}
