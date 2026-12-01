package ch.bob.degirocompanion

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.os.Bundle

class FormTestLinkActivity : Activity() {
    override fun onCreate(savedInstanceState:Bundle?) {
        super.onCreate(savedInstanceState)
        val uri=intent.data
        val raw=if(uri?.scheme=="bobhandy" && uri.host=="form-test")
            uri.getQueryParameter("draft").orEmpty() else ""
        val draft=StopLossDraftCodec.parse(raw,System.currentTimeMillis(),allowBuyTest=true,allowPreview=true)
        if(draft==null || !SeriesEvidence.validIsin(draft.isin)) {
            AlertDialog.Builder(this).setMessage("Testentwurf ungültig oder abgelaufen. Rangliste aktualisieren.")
                .setPositiveButton("Schließen"){_,_->finish()}.setOnCancelListener{finish()}.show()
            return
        }
        val ending=if(draft.preview && draft.budgetCents!=null) "Bob schließt die Tastatur, öffnet einmal die separate Kontrollseite und scrollt bis die Bestätigung sichtbar ist. Bestätigen wird niemals betätigt." else if(draft.preview) "Bob tippt einmal auf Order platzieren und endet vor der Bestätigung." else "Der Test endet im Formular."
        val side=if(draft.buyLimit) "Kauf-Limit" else "Verkauf-Stop"
        val budgetInfo=if(draft.budgetCents!=null) "\nBudgetobergrenze: ${draft.budgetCents / 100},${(draft.budgetCents % 100).toString().padStart(2, '0')} EUR. Warenwert ohne noch offene Gebühren. Bob verwendet nach diesem lokalen Start die bereits eingerichtete, bestätigte PIN höchstens einmal und setzt erst nach bestätigter Anmeldung fort. Keine Orderausführung." else ""
        AlertDialog.Builder(this).setTitle(if(draft.budgetCents!=null) "Budgettest lokal starten?" else "Fiktiven Eingabetest starten?")
            .setMessage("${draft.isin} · ${draft.quantity} Stück · $side ${draft.stopText} EUR. Bob sucht das Produkt und prüft die Eingaben. $ending$budgetInfo")
            .setPositiveButton("Test starten"){_,_->
                startActivity(Intent(this,ProductReadActivity::class.java).putExtra("localFormTest",raw));finish()
            }.setNegativeButton("Abbrechen"){_,_->finish()}.setOnCancelListener{finish()}.show()
    }
}
