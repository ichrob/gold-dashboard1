package ch.bob.degirocompanion

import android.app.Activity
import android.content.Intent

/** Only constructs and operates the fixed synthetic offline Budget test; no external input or UI. */
internal object LocalBudgetTestScreen {
    fun show(activity: Activity, approvalId: String? = null) = with(activity) {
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
            textSize = 18f
            gravity = android.view.Gravity.CENTER
            setPadding(12, 20, 12, 20)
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
            setResult(Activity.RESULT_CANCELED, Intent().putExtra("outcome", code))
            finish()
        }
        // Re-read the owned View tree immediately before dispatch, after the
        // recognition and visible press phases. Never retain a stale target.
        fun currentTarget(): android.widget.Button? {
            val candidates = mutableListOf<android.widget.Button>()
            collectButtons(root, candidates)
            return candidates.getOrNull(LocalBudgetClickPolicy.select(candidates.map(::observe)))
        }
        fun verifyReady(): Boolean = active() && fixtureMatches() && currentTarget() === button
        fun clearPress() {
            button.isPressed = false
            button.scaleX = 1f
            button.scaleY = 1f
        }
        fun stop(code: String) {
            clearPress()
            button.isEnabled = false
            fail(code)
        }
        fun clickOnce() {
            if (isFinishing || isDestroyed) return
            if (!verifyReady()) { stop("LOCAL_CONFIRM_CHANGED_BEFORE_CLICK"); return }
            automatic = true
            val dispatched = try { button.performClick() } finally {
                automatic = false
                clearPress()
            }
            if (LocalBudgetClickPolicy.isVerified(dispatched, clickCount, status.text.toString() == success)
                && !button.isEnabled && fixtureMatches()) {
                // Only fixed synthetic transition scenarios; no DEGIRO or broker status.
                // The click alone is not a fill: record UNKNOWN in the common offline contract.
                val sharedPreparation = SharedOfflineOrderContract.PREPARATION
                val sharedDigest = SharedOfflineOrderContract.digest(sharedPreparation)
                val sharedProof = SharedOfflineOrderContract.proof("UNKNOWN", true)
                val sharedProofDigest = SharedOfflineOrderContract.digest(sharedProof)
                if (!SharedOfflineOrderContract.review(sharedPreparation, sharedDigest) ||
                    !SharedOfflineOrderContract.verify("UNKNOWN", sharedProof, sharedProofDigest)) {
                    stop("LOCAL_SHARED_CONTRACT_FAILED"); return
                }
                val traceProof = OfflineOrderTraceLab.proof()
                val cacheProof = CachedOrderJournalAdapter.proof()
                if (!OfflineOrderTraceLab.verified(traceProof) || !CachedOrderJournalAdapter.verified(cacheProof)) {
                    stop("LOCAL_TRACE_REGRESSION_FAILED"); return
                }
                val traceSaved = try {
                    activity.getSharedPreferences("offline_order_trace_v1", android.content.Context.MODE_PRIVATE)
                        .edit().putString("proof", traceProof).putString("cache_proof", cacheProof).putInt("local_clicks", clickCount)
                        .putString(SharedOfflineOrderContract.KEY, sharedProof)
                        .putString(SharedOfflineOrderContract.HASH_KEY, sharedProofDigest)
                        .putLong("at_ms", System.currentTimeMillis()).commit()
                } catch (_: RuntimeException) { false }
                if (!traceSaved) { stop("LOCAL_TRACE_STORAGE_FAILED"); return }
                // Preserve the exact visible success marker; synthetic proofs are stored separately.
                val receipt = Intent()
                    .putExtra(OfflineOrderTraceLab.KEY, traceProof)
                    .putExtra(CachedOrderJournalAdapter.PROOF_KEY, cacheProof)
                    .putExtra(SharedOfflineOrderContract.KEY, sharedProof)
                    .putExtra(SharedOfflineOrderContract.HASH_KEY, sharedProofDigest)
                    .putExtra("outcome", "LOCAL_CLICK_OK")
                    .putExtra("observed_label", "Bestätigen")
                    .putExtra("click_count", clickCount)
                    .putExtra("local_only", true)
                if (approvalId != null) receipt.putExtra(OwnerOfflineBudgetProtocol.ID, approvalId)
                setResult(Activity.RESULT_OK, receipt)
                // Keep the verified result visible before returning to the caller.
                // No second dispatch during this dwell.
                root.postDelayed({
                    if (!isFinishing && !isDestroyed) finish()
                }, 1800L)
            } else stop("LOCAL_CLICK_NOT_VERIFIED")
        }
        fun showPress() {
            if (isFinishing || isDestroyed) return
            if (!verifyReady()) { stop("LOCAL_CONFIRM_CHANGED_BEFORE_PRESS"); return }
            // Visible press on this exact local test Button; the actual click
            // still occurs once through its own listener and is verified there.
            status.text = "Bestätigen wird gedrückt …"
            button.isPressed = true
            button.scaleX = 0.94f
            button.scaleY = 0.94f
            root.postDelayed({ clickOnce() }, 400L)
        }
        fun attempt(remaining: Int) {
            if (isFinishing || isDestroyed) return
            if (!active()) {
                if (remaining > 0) root.postDelayed({ attempt(remaining - 1) }, 150L)
                else fail("LOCAL_WINDOW_NOT_READY")
                return
            }
            if (!fixtureMatches()) { fail("LOCAL_FIXTURE_CHANGED"); return }
            button.isEnabled = true
            if (currentTarget() !== button) { stop("LOCAL_CONFIRM_NOT_UNIQUE_VISIBLE"); return }
            status.text = "Bestätigen erkannt und sichtbar."
            root.postDelayed({ showPress() }, 800L)
        }
        root.postDelayed({ attempt(4) }, 1000L)
    }
}

