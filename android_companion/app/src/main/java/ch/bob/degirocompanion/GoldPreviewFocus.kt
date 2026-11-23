package ch.bob.degirocompanion

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Bitmap
import android.graphics.Path
import android.graphics.Rect
import android.os.Build
import android.os.Handler
import android.os.SystemClock
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.latin.TextRecognizerOptions

/** On-device focus only. Each coordinate is derived from two current DEGIRO frames. */
internal object GoldPreviewFocus {
    data class Label(val text:String,val x:Int,val y:Int)
    fun query(words:List<Label>, lines:List<Label>):Label? {
        val heading=lines.singleOrNull { it.text.equals("Top Ergebnisse",true) } ?: return null
        val link=lines.singleOrNull { it.text.contains("Alle Ergebnisse in Hebelprodukte",true) } ?: return null
        val tab=words.singleOrNull { it.text.equals("Hebelprodukte",true) && it.y<link.y } ?: return null
        if(link.y>=heading.y)return null
        return words.singleOrNull { it.y<tab.y && it.text.trimEnd('|','¦').equals("Gold",true) }
    }

    fun start(service:AccessibilityService, handler:Handler, window:Int, frame:Rect,
              current:()->Boolean, done:(Boolean)->Unit) {
        if(Build.VERSION.SDK_INT<34 || frame.isEmpty || !current()) { done(false);return }
        val cropTop=frame.height()/10
        val cropHeight=frame.height()/2
        val recognizer=TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS)
        var ended=false
        fun finish(sent:Boolean) {
            if(ended)return
            ended=true
            recognizer.close()
            done(sent)
        }
        fun capture(previous:Label?) {
            if(!current()) { finish(false);return }
            val at=SystemClock.elapsedRealtime()
            service.takeScreenshotOfWindow(window,service.mainExecutor,object:AccessibilityService.TakeScreenshotCallback {
                override fun onFailure(errorCode:Int) { finish(false) }
                override fun onSuccess(result:AccessibilityService.ScreenshotResult) {
                    val buffer=result.hardwareBuffer
                    val cropped=try {
                        Bitmap.wrapHardwareBuffer(buffer,result.colorSpace)?.let { source ->
                            try {
                                if(source.width!=frame.width() || source.height!=frame.height()) null
                                else {
                                    val region=Bitmap.createBitmap(source,0,cropTop,source.width,cropHeight)
                                    try { region.copy(Bitmap.Config.ARGB_8888,false) } finally { region.recycle() }
                                }
                            } finally { source.recycle() }
                        }
                    } catch(_:RuntimeException) { null } finally { buffer.close() }
                    if(cropped==null) { finish(false);return }
                    val task=try { recognizer.process(InputImage.fromBitmap(cropped,0)) }
                        catch(_:RuntimeException) { cropped.recycle();finish(false);return }
                    task.addOnCompleteListener(service.mainExecutor) { completed ->
                        cropped.recycle()
                        if(!completed.isSuccessful || !current()) { finish(false);return@addOnCompleteListener }
                        val lines=completed.result.textBlocks.flatMap { it.lines }
                        fun label(text:String,box:Rect?)=box?.let { Label(text.trim(),it.centerX(),it.centerY()) }
                        val candidate=query(lines.flatMap { it.elements }.mapNotNull { label(it.text,it.boundingBox) },
                            lines.mapNotNull { label(it.text,it.boundingBox) })
                        if(candidate==null) { finish(false);return@addOnCompleteListener }
                        if(previous==null) { handler.postDelayed({ capture(candidate) },650);return@addOnCompleteListener }
                        if(kotlin.math.abs(previous.x-candidate.x)>3 || kotlin.math.abs(previous.y-candidate.y)>3 ||
                            SystemClock.elapsedRealtime()-at>2500L) { finish(false);return@addOnCompleteListener }
                        val path=Path().apply { moveTo((frame.left+candidate.x).toFloat(),(frame.top+cropTop+candidate.y).toFloat()) }
                        finish(service.dispatchGesture(GestureDescription.Builder()
                            .addStroke(GestureDescription.StrokeDescription(path,0,60)).build(),null,null))
                    }
                }
            })
        }
        capture(null)
    }
}
