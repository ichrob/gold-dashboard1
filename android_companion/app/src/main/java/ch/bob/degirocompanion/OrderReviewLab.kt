package ch.bob.degirocompanion

import android.app.Activity
import android.app.AlertDialog
import android.os.SystemClock
import android.text.InputType
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import java.util.UUID

/** Exercises the review gate on local synthetic Views only. No broker or account inputs. */
internal class OrderReviewLab(private val activity: Activity) {
    private var dialog: AlertDialog? = null

    fun close() = dialog?.dismiss()

    fun open() {
        close()
        if (BobSecurityV25Store.practiceLocked(activity)) {
            AlertDialog.Builder(activity).setMessage("Das künstliche Orderlabor ist durch die optionale Owner-Einstellung gesperrt. Echtgeldschutz unverändert.")
                .setPositiveButton("Schließen", null).show()
            return
        }
        val request = OrderReviewRequest(
            UUID.randomUUID().toString(),
            OrderReviewValues("DE000FB1KRE4","BUY",3,"LIMIT",1300,1300,"EUR","DAY","XSTU",100,4000,10000,0),
            maxSlippageBps = 0, maxFeeMinor = 100, maxOrderMinor = 5000, maxDayMinor = 10000
        )
        val ledger = LocalOrderReviewLedger(activity)
        val gate = OrderReviewGate(ledger, SystemClock::elapsedRealtime, System::currentTimeMillis)
        val frame = LinearLayout(activity).apply {
            orientation = LinearLayout.VERTICAL
            val inset = (16 * resources.displayMetrics.density).toInt()
            setPadding(inset, 0, inset, 0)
        }
        fun label(text: String) = TextView(activity).apply { this.text = text; frame.addView(this) }
        label("Fiktiver Sollauftrag: 3 Stück zu 13,00 EUR. Beträge der Testmaske in Cent.")
        // A separate fixture supplies visible fields. Observations never copy from the expected draft.
        val fields = linkedMapOf(
            "ISIN" to "DE000FB1KRE4", "Seite" to "BUY", "Anzahl" to "3", "Ordertyp" to "LIMIT",
            "Limit" to "1300", "Kurs" to "1300", "Währung" to "EUR", "Gültigkeit" to "DAY",
            "Handelsplatz" to "XSTU", "Gebühr" to "100", "Gesamt" to "4000",
            "Verfügbar" to "10000", "Tageseinsatz" to "0"
        ).mapValues { (key, value) ->
            label(key)
            if (key == "Anzahl") EditText(activity).apply {
                inputType = InputType.TYPE_CLASS_NUMBER
                setSingleLine(true)
                setText(value)
                frame.addView(this)
            } else label(value)
        }
        val status = label("Die Stückzahl kann für einen Negativtest geändert werden.")
        val panel = AlertDialog.Builder(activity).setTitle("Limit-Prüfung · Offline-Labor")
            .setView(ScrollView(activity).apply { addView(frame) })
            .setPositiveButton("Prüfen", null).setNegativeButton("Schließen", null).create()
        val windowId = UUID.randomUUID().toString()
        fun observe(): OrderReviewObservation {
            fun text(name: String) = fields.getValue(name).text.toString()
            val values = runCatching {
                OrderReviewValues(text("ISIN"), text("Seite"), text("Anzahl").toLong(), text("Ordertyp"),
                    text("Limit").toLong(), text("Kurs").toLong(), text("Währung"), text("Gültigkeit"),
                    text("Handelsplatz"), text("Gebühr").toLong(), text("Gesamt").toLong(),
                    text("Verfügbar").toLong(), text("Tageseinsatz").toLong())
            }.getOrNull()
            return OrderReviewObservation(values,windowId,panel.isShowing && values != null,
                panel.window?.decorView?.hasWindowFocus() != true,SystemClock.elapsedRealtime())
        }
        panel.setOnDismissListener { gate.cancel(); ledger.close(); if (dialog === panel) dialog = null }
        dialog = panel
        panel.show()
        val action = panel.getButton(AlertDialog.BUTTON_POSITIVE)
        var pending: OrderReviewGate.Snapshot? = null
        action.setOnClickListener {
            if (BobSecurityV25Store.practiceLocked(activity)) { gate.cancel(); panel.dismiss(); return@setOnClickListener }
            val snapshot = pending
            if (snapshot == null) {
                val result = gate.prepare(request, observe(), dryRun = true)
                pending = result.snapshot
                status.text = if (pending == null) "Gesperrt · ${result.code}" else "Soll und Ist stimmen überein."
                panel.setTitle(status.text)
                if (pending != null) action.text = "Go · Trockenlauf"
            } else {
                pending = null
                action.text = "Prüfen"
                if (!gate.approve(snapshot.id,snapshot.hash)) {
                    panel.setTitle("Freigabe abgelaufen oder ungültig.")
                } else {
                    action.isEnabled = false
                    action.postDelayed({
                        if (panel.isShowing && BobSecurityV25Store.practiceLocked(activity)) {
                            gate.cancel(); panel.dismiss()
                        } else if (panel.isShowing) {
                            val result = gate.consume(observe()).code
                            status.text = if (result == "DRY_RUN_NO_CLICK") "Trockenlauf bestanden · 0 Orders"
                                else "Gesperrt · $result"
                            panel.setTitle(status.text)
                            action.isEnabled = true
                        }
                    }, 50L)
                }
            }
        }
    }
}
