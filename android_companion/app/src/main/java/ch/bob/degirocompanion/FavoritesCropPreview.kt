package ch.bob.degirocompanion

import android.app.Activity
import android.app.AlertDialog
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.util.AtomicFile
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File

/** Private companion to one local test log. Only the already masked matcher input is accepted. */
internal class FavoritesCropPreview(
    private val pixels: IntArray, private val width: Int, private val height: Int,
    private val star: Int, private val approved: Boolean
) {
    fun save(log: File): Boolean = runCatching {
        require(width in 12..512 && height in 12..320 && pixels.size == width * height)
        require(star < pixels.size && (!approved || star >= 0))
        val bitmap = Bitmap.createBitmap(pixels, width, height, Bitmap.Config.ARGB_8888)
        try {
            val dest = AtomicFile(path(log))
            val out = dest.startWrite()
            try {
                val data = DataOutputStream(out)
                data.writeInt(star)
                data.writeBoolean(approved)
                check(bitmap.compress(Bitmap.CompressFormat.PNG, 100, data))
                data.flush()
                dest.finishWrite(out)
            } catch (ex: Throwable) {
                dest.failWrite(out)
                throw ex
            }
        } finally { bitmap.recycle() }
    }.isSuccess

    companion object {
        fun path(log: File) = File(log.parentFile, log.nameWithoutExtension + ".crop")

        fun show(activity: Activity, log: File?, showTrace: () -> Unit) {
            val dialog = AlertDialog.Builder(activity).setTitle("Diagnosebild · Erste Bildprüfung")
                .setNeutralButton("Testverlauf") { _, _ -> showTrace() }
                .setPositiveButton("Schließen", null)
            if (log == null || !path(log).isFile) {
                dialog.setMessage("Zu diesem Bericht ist kein lokales Diagnosebild verfügbar. Die Einzelheiten stehen im Testverlauf.").show()
                return
            }
            val view = runCatching {
                DataInputStream(AtomicFile(path(log)).openRead()).use { data ->
                    val star = data.readInt()
                    val approved = data.readBoolean()
                    val bitmap = requireNotNull(BitmapFactory.decodeStream(data, null,
                        BitmapFactory.Options().apply { inMutable = true }))
                    require(bitmap.width in 12..512 && bitmap.height in 12..320 && star < bitmap.width * bitmap.height)
                    val status = when {
                        approved -> "Grüner Ring: vorgesehener Tipppunkt auf dem erkannten Stern."
                        star >= 0 -> "Gelber Ring: Stern erkannt. Die Lage zur Beschriftung passt nicht."
                        star == FavoritesStar.MULTIPLE_MATCHES -> "Mehrere Sterne erkannt. Kein eindeutiges Tippziel."
                        star == FavoritesStar.EDGE_COMPONENT -> "Mögliche Kontur am Rand des geprüften Bereichs. Kein eindeutiges Tippziel."
                        star == FavoritesStar.NO_LIGHT_PIXELS -> "Keine ausreichend hellen Pixel für die Sternkontur gefunden."
                        else -> "Keine passende Sternkontur im geprüften Ausschnitt gefunden."
                    }
                    if (star >= 0) {
                        val ink = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                            color = if (approved) Color.GREEN else Color.YELLOW
                            style = Paint.Style.STROKE
                            strokeWidth = 2f
                        }
                        Canvas(bitmap).drawCircle(star % bitmap.width + 0.5f, star / bitmap.width + 0.5f,
                            maxOf(4f, minOf(bitmap.width, bitmap.height) / 12f), ink)
                    }
                    val pad = (16 * activity.resources.displayMetrics.density).toInt()
                    LinearLayout(activity).apply {
                        orientation = LinearLayout.VERTICAL
                        setPadding(pad, pad, pad, pad)
                        addView(ImageView(activity).apply {
                            setBackgroundColor(Color.rgb(91, 72, 109))
                            scaleType = ImageView.ScaleType.FIT_CENTER
                            adjustViewBounds = true
                            setImageBitmap(bitmap)
                            contentDescription = status
                        }, LinearLayout.LayoutParams(-1, -2))
                        addView(TextView(activity).apply {
                            setPadding(0, pad, 0, 0)
                            text = status + "\nViolette Flächen waren von der Prüfung ausgeschlossen."
                        })
                    }
                }
            }.getOrNull()
            if (view == null) dialog.setMessage("Das Diagnosebild konnte nicht gelesen werden.")
            else dialog.setView(android.widget.ScrollView(activity).apply { addView(view) })
            dialog.show()
        }
    }
}
