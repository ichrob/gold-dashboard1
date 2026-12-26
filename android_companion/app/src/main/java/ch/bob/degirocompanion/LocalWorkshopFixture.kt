package ch.bob.degirocompanion

import android.content.Context
import android.widget.Button
import android.widget.EditText

/** Detached synthetic Android widgets only. Never addresses the live screen or another app. */
internal object LocalWorkshopFixture {
    data class Evidence(val text: Boolean, val click: Boolean, val sequence: Boolean)

    fun exercise(context: Context): Evidence {
        val input = EditText(context)
        val submit = Button(context).apply { isSoundEffectsEnabled = false }
        val clear = Button(context).apply { isSoundEffectsEnabled = false }
        val fixed = "BOB-TEST-417"
        var received = 0
        var accepted = false
        submit.setOnClickListener {
            received++
            accepted = input.text.toString() == fixed
        }
        clear.setOnClickListener {
            input.setText("")
            accepted = false
        }
        input.setText(fixed)
        val text = input.text.toString() == fixed
        val click = submit.performClick() && received == 1 && accepted
        val cleared = clear.performClick() && input.text.isEmpty() && !accepted
        val rejectsEmpty = submit.performClick() && received == 2 && !accepted
        return Evidence(text, click, text && click && cleared && rejectsEmpty)
    }
}
