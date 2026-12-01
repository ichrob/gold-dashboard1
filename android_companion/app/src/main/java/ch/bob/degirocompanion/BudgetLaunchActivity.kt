package ch.bob.degirocompanion

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.os.Bundle
import android.widget.Toast

class BudgetLaunchActivity : Activity() {
    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        if (state == null && intent.action == Intent.ACTION_VIEW &&
            intent.dataString == "bobhandy://open-degiro") {
            val launch = packageManager.getLaunchIntentForPackage(ProductScreenEvidence.PACKAGE)
            try {
                if (launch == null) throw ActivityNotFoundException()
                startActivity(launch)
            } catch (_: ActivityNotFoundException) {
                Toast.makeText(this, "DEGIRO-App auf diesem Gerät nicht startbar.", Toast.LENGTH_LONG).show()
            }
        }
        finish()
    }
}
