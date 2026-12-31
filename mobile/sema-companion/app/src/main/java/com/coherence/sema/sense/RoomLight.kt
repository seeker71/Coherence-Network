package com.coherence.sema.sense

// How bright the room is, in lux. The light sensor lies behind the front glass and reads what falls
// there: a hand, a face or a dark ceiling above it and it reads far less than the room has. The eye
// sees the room itself, and each still says how long, how wide and how sensitively it looked.

import android.graphics.BitmapFactory
import android.graphics.Color
import android.media.ExifInterface
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import java.io.File
import kotlin.math.PI
import kotlin.math.pow

object RoomLight {
    private const val FRESH_MS = 5 * 60_000L

    // One number for each light sensor of the phone, and one for each lens with when it looked.
    data class Seen(
        val glass: Map<String, Float> = emptyMap(),
        val eye: Map<Boolean, Pair<Float, Long>> = emptyMap(),
    ) {
        fun atGlass(): Float? = glass.values.maxOrNull()

        fun byEye(now: Long): Float? =
            eye.values.filter { now - it.second in 0..FRESH_MS }.map { it.first }.takeIf { it.isNotEmpty() }?.average()?.toFloat()

        // The brighter of the two: shade makes either one read too little.
        fun lux(now: Long): Float? = listOfNotNull(atGlass(), byEye(now)).maxOrNull()
    }

    private val _seen = MutableStateFlow(Seen())
    val seen: StateFlow<Seen> = _seen

    @Synchronized
    fun glass(sensor: String, lux: Float) { _seen.value = _seen.value.let { it.copy(glass = it.glass + (sensor to lux)) } }

    // The sensors are no longer read: what they said last is not how it is now.
    @Synchronized
    fun glassRests() { _seen.value = _seen.value.copy(glass = emptyMap()) }

    @Synchronized
    private fun eye(front: Boolean, lux: Float) {
        _seen.value = _seen.value.let { it.copy(eye = it.eye + (front to (lux to System.currentTimeMillis()))) }
    }

    fun look(still: File, front: Boolean) {
        try {
            val exif = ExifInterface(still.path)
            val picture = BitmapFactory.decodeFile(still.path, BitmapFactory.Options().apply { inSampleSize = 16 }) ?: return
            val pixels = IntArray(picture.width * picture.height)
            picture.getPixels(pixels, 0, picture.width, 0, 0, picture.width, picture.height)
            picture.recycle()
            val mean = pixels.map { 0.2126 * linear(Color.red(it)) + 0.7152 * linear(Color.green(it)) + 0.0722 * linear(Color.blue(it)) }.average()
            lux(
                exif.getAttributeDouble(ExifInterface.TAG_F_NUMBER, 0.0),
                exif.getAttributeDouble(ExifInterface.TAG_EXPOSURE_TIME, 0.0),
                exif.getAttributeInt(ExifInterface.TAG_ISO_SPEED_RATINGS, 0),
                mean,
            )?.let { eye(front, it) }
        } catch (e: Exception) { /* a still without its exposure says nothing of the light */ }
    }

    private fun linear(value: Int): Double = (value / 255.0).pow(2.2)

    // A reflected light meter: a picture whose mean is 18 % grey was exposed for a luminance of
    // 12.5 N^2 / (t S), and a surface of 18 % grey shows that luminance under pi / 0.18 times as many lux.
    // The picture's own mean corrects for a camera that had not settled on its exposure.
    fun lux(aperture: Double, seconds: Double, iso: Int, mean: Double): Float? {
        if (aperture <= 0 || seconds <= 0 || iso <= 0 || mean.isNaN()) return null
        val luminance = 12.5 * aperture * aperture / (seconds * iso) * (mean / 0.18)
        return (luminance * PI / 0.18).toFloat()
    }

    fun word(lux: Float?): String = when {
        lux == null -> "unread"
        lux < 10f -> "dark"
        lux < 100f -> "soft"
        lux < 1000f -> "lit"
        else -> "bright"
    }

    fun said(now: Long = System.currentTimeMillis()): String? {
        val s = _seen.value
        if (s.lux(now) == null) return null
        return "light " + listOfNotNull(s.atGlass()?.let { "%.0f glass".format(it) }, s.byEye(now)?.let { "%.0f eye".format(it) }).joinToString(", ")
    }
}
