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
        fun recognize(bitmap:Bitmap, complete:(Label?)->Unit) {
            val full=recognizer.process(InputImage.fromBitmap(bitmap,0))
            full.addOnCompleteListener(service.mainExecutor) { task ->
                if(!task.isSuccessful) { complete(null);return@addOnCompleteListener }
                fun label(text:String,box:Rect?)=box?.let { Label(text.trim(),it.centerX(),it.centerY()) }
                val blocks=task.result.textBlocks.flatMap { it.lines }
                val words=blocks.flatMap { it.elements }.mapNotNull { label(it.text,it.boundingBox) }
                val lines=blocks.mapNotNull { label(it.text,it.boundingBox) }
                val direct=query(words,lines)
                if(direct!=null) { complete(direct);return@addOnCompleteListener }
                // The blue border and text-selection handle can fuse with the word.
                // Locate both long blue edges above the tab, then read just their interior.
                val link=lines.singleOrNull { it.text.contains("Alle Ergebnisse in Hebelprodukte",true) }
                val tab=words.singleOrNull { it.text.equals("Hebelprodukte",true) && link!=null && it.y<link.y }
                if(tab==null || tab.y<=0 || tab.y>=bitmap.height) { complete(null);return@addOnCompleteListener }
                val edges=mutableListOf<IntRange>()
                var start=-1
                val w=bitmap.width
                for(y in 0 until tab.y) {
                    var blue=0
                    for(x in 0 until w step 4) {
                        val c=bitmap.getPixel(x,y)
                        val red=android.graphics.Color.red(c)
                        if(android.graphics.Color.blue(c)>red+35 && android.graphics.Color.green(c)>red+20)blue++
                    }
                    if(blue*4>w*0.65) { if(start<0)start=y }
                    else if(start>=0) { edges.add(start until y);start=-1 }
                }
                val pairs=edges.zipWithNext().filter { (a,b) ->
                    a.count()<=w/60+1 && b.count()<=w/60+1 && b.first-a.last in w/15..w/5
                }
                val pair=pairs.singleOrNull()
                if(pair==null) { complete(null);return@addOnCompleteListener }
                val height=pair.second.first-pair.first.last
                val top=pair.first.last+height/5
                val left=w*13/100
                val inner=Bitmap.createBitmap(bitmap,left,top,w*60/100,height*55/100)
                val scaled=try { Bitmap.createScaledBitmap(inner,inner.width*2,inner.height*2,true) }
                    finally { inner.recycle() }
                val fieldTask=try { recognizer.process(InputImage.fromBitmap(scaled,0)) }
                    catch(_:RuntimeException) { scaled.recycle();complete(null);return@addOnCompleteListener }
                fieldTask.addOnCompleteListener(service.mainExecutor) { field ->
                    scaled.recycle()
                    val word=if(field.isSuccessful) field.result.textBlocks.flatMap { it.lines }
                        .flatMap { it.elements }.singleOrNull() else null
                    val box=word?.boundingBox
                    val recovered=if(word!=null && box!=null)
                        Label(word.text,left+box.centerX()/2,top+box.centerY()/2) else null
                    complete(recovered?.let { query(words+it,lines) })
                }
            }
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
                    recognize(cropped) callback@{ candidate ->
                        cropped.recycle()
                        if(!current()) { finish(false);return@callback }
                        if(candidate==null) { finish(false);return@callback }
                        if(previous==null) { handler.postDelayed({ capture(candidate) },650);return@callback }
                        if(kotlin.math.abs(previous.x-candidate.x)>3 || kotlin.math.abs(previous.y-candidate.y)>3 ||
                            SystemClock.elapsedRealtime()-at>2500L) { finish(false);return@callback }
                        val path=Path().apply { moveTo((frame.left+candidate.x).toFloat(),(frame.top+cropTop+candidate.y).toFloat()) }
                        val gesture=GestureDescription.Builder()
                            .addStroke(GestureDescription.StrokeDescription(path,0,60)).build()
                        val accepted=service.dispatchGesture(gesture,object:AccessibilityService.GestureResultCallback() {
                            override fun onCompleted(gestureDescription:GestureDescription?) { finish(true) }
                            override fun onCancelled(gestureDescription:GestureDescription?) { finish(false) }
                        },handler)
                        if(!accepted)finish(false)
                    }
                }
            })
        }
        capture(null)
    }
}
