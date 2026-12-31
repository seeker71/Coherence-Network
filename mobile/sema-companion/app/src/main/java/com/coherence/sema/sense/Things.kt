package com.coherence.sema.sense

// Things: what the phone's eye recognizes in a still, by the recognizer inside the app. Its many names are
// brought to the words all bodies of the mesh share, nums/things.words; a name that is not among them is left
// out. What was seen keeps when, where and which way the eye looked.

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.media.ExifInterface
import com.coherence.sema.core.Nums
import com.coherence.sema.mesh.Fact
import com.google.android.gms.tasks.Tasks
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.label.ImageLabeling
import com.google.mlkit.vision.label.defaults.ImageLabelerOptions
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import java.io.File
import java.util.concurrent.TimeUnit

data class Thing(val name: String, val sure: Float, val still: Still)

object Things {
    private const val SURE = 0.75f          // at 0.7 the edge of a head was a dog
    private const val LASTS = 60 * 60            // seconds a thing counts as being where it was seen

    private val _seen = MutableStateFlow<Map<String, Thing>>(emptyMap())
    val seen: StateFlow<Map<String, Thing>> = _seen
    @Volatile private var words: Map<String, String> = emptyMap()
    private val labeler by lazy { ImageLabeling.getClient(ImageLabelerOptions.Builder().setConfidenceThreshold(SURE).build()) }

    // Each row of the program is one thing: the word we share, then the other names it goes by.
    fun words(said: String): Map<String, String> = (Nums.read(said) as? List<*>).orEmpty().mapNotNull { row -> (row as? List<*>)?.filterIsInstance<String>() }
        .filter { it.isNotEmpty() }.flatMap { row -> row.map { it to row[0] } }.toMap()

    fun named(labels: List<Pair<String, Float>>, words: Map<String, String>): Map<String, Float> =
        labels.mapNotNull { (label, sure) -> words[label.lowercase().replace('_', ' ')]?.let { it to sure } }
            .groupBy({ it.first }, { it.second }).mapValues { it.value.max() }

    // What is nearest drowns the rest, so the picture is looked at whole and in three overlapping columns.
    private fun parts(whole: Bitmap): List<Bitmap> =
        listOf(whole) + listOf(0f, 0.3f, 0.6f).map { Bitmap.createBitmap(whole, (it * whole.width).toInt(), 0, (whole.width * 0.4f).toInt(), whole.height) }

    private fun upright(file: File): Bitmap? {
        val picture = BitmapFactory.decodeFile(file.path) ?: return null
        val turned = when (ExifInterface(file.path).getAttributeInt(ExifInterface.TAG_ORIENTATION, 1)) {
            ExifInterface.ORIENTATION_ROTATE_90 -> 90f; ExifInterface.ORIENTATION_ROTATE_180 -> 180f; ExifInterface.ORIENTATION_ROTATE_270 -> 270f; else -> return picture
        }
        return Bitmap.createBitmap(picture, 0, 0, picture.width, picture.height, Matrix().apply { postRotate(turned) }, true)
    }

    // A covered lens gives a black picture, and a recognizer takes black for the night sky. Told by the brightest of
    // a few hundred spots, 0 to 255 each.
    fun dark(spots: IntArray): Boolean = spots.maxOf { maxOf(it shr 16 and 255, it shr 8 and 255, it and 255) } < 40

    private fun spots(whole: Bitmap): IntArray = Bitmap.createScaledBitmap(whole, 24, 24, true).let { small -> IntArray(576).also { small.getPixels(it, 0, 24, 0, 0, 24, 24) } }

    private val later = java.util.concurrent.ThreadPoolExecutor(1, 1, 0, TimeUnit.SECONDS, java.util.concurrent.LinkedBlockingQueue())
    fun free(): Boolean = later.activeCount == 0
    fun nameLater(ctx: Context, picture: Bitmap, then: (Map<String, Float>) -> Unit) = later.execute {
        try { then(names(ctx, listOf(picture))) } catch (e: Exception) { android.util.Log.i("sema-things", "nothing recognized: ${e.message}") }
    }

    private fun names(ctx: Context, pictures: List<Bitmap>): Map<String, Float> {
        if (words.isEmpty()) words = Nums.run(ctx, Nums.tree(ctx), "things.ck", ByteArray(0)).first?.let(::words).orEmpty()
        if (words.isEmpty()) return emptyMap()
        val labels = pictures.flatMap { Tasks.await(labeler.process(InputImage.fromBitmap(it, 0)), 10, TimeUnit.SECONDS) }
        return named(labels.map { it.text to it.confidence }, words)
    }

    // Waits for the recognizer, so not on the main thread.
    fun look(ctx: Context, still: Still) {
        try {
            val whole = upright(still.file) ?: return
            if (!dark(spots(whole))) keep(names(ctx, parts(whole)).map { (name, sure) -> Thing(name, sure, still) })
        } catch (e: Exception) { android.util.Log.i("sema-things", "nothing recognized: ${e.message}") }
    }

    @Synchronized
    fun keep(things: List<Thing>, now: Long = System.currentTimeMillis()) {
        _seen.value = (_seen.value + things.associateBy { it.name }).filterValues { stands(it, now) }
    }

    private fun stands(thing: Thing, now: Long) = now - thing.still.at < LASTS * 1000L

    // Asked now, since the eye may have closed long ago.
    fun facts(by: String, now: Long = System.currentTimeMillis()): List<Fact> = _seen.value.values.filter { stands(it, now) }.map {
        Fact(by, "thing ${it.name}", said(it.sure, it.still.looks), it.still.place, it.still.at / 1000, LASTS)
    }

    fun said(sure: Float, looks: Float?): String = listOfNotNull("%.0f%%".format(sure * 100), looks?.let { "to the " + SenseReading(headingDeg = it).headingWord() }).joinToString(" ")
}
