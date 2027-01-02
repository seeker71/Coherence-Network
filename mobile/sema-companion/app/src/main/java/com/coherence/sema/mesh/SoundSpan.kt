package com.coherence.sema.mesh

// SoundSpan: how far two bodies are apart, by sound. Both listen; each plays one short, very high tone and
// notes in its own recording how many samples lie between its own tone and the other's. No clock is shared:
// what the two counts differ by is the way of sound there and back (Peng et al., BeepBeep, SenSys 2007).
// The recording is looked through here and let go. A body that asks "sound|ear" gets the 1.8 s themselves and does the finding,
// so how well that is done needs no new app.

import android.annotation.SuppressLint
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt

object SoundSpan {
    const val RATE = 48_000
    private const val LOW = 15_000.0
    private const val HIGH = 19_000.0
    const val LENGTH = 2_400              // 50 ms
    private const val STEP = 4             // the fit of a tone is about 24 samples wide
    const val CLEAR = 12f                 // a tone stands this many times over the rest of the recording

    data class Found(val at: Int, val over: Float)

    // The phone's tone rises, the other body's falls, so each knows which it hears.
    fun tone(rising: Boolean): FloatArray = wave(rising, 0.0)

    private fun wave(rising: Boolean, turn: Double) = FloatArray(LENGTH) { i ->
        val t = i / RATE.toDouble(); val whole = LENGTH / RATE.toDouble()
        val from = if (rising) LOW else HIGH; val to = if (rising) HIGH else LOW
        (sin(2 * PI * (from * t + (to - from) * t * t / (2 * whole)) + turn) * (0.5 - 0.5 * cos(2 * PI * i / (LENGTH - 1)))).toFloat()
    }

    // Where a tone arrives first. How well it fits at a place is asked of the tone and of the same tone a quarter
    // turn on, so the answer rises and falls once and not with every swing. A wall may send a tone back stronger
    // than it came: the first rise at least half as high as the highest counts, in the 10 ms before that one.
    fun find(heard: ShortArray, rising: Boolean): Found? {
        if (heard.size < LENGTH * 2) return null
        val tone = wave(rising, 0.0); val turned = wave(rising, PI / 2)
        fun fit(from: Int): Float {
            var a = 0f; var b = 0f
            for (i in 0 until LENGTH) { val x = heard[from + i]; a += x * tone[i]; b += x * turned[i] }
            return sqrt(a * a + b * b)
        }
        val fits = FloatArray((heard.size - LENGTH) / STEP) { fit(it * STEP) }
        val best = fits.indices.maxByOrNull { fits[it] } ?: return null
        val rest = sqrt(fits.sumOf { it.toDouble() * it } / fits.size).toFloat()
        if (rest == 0f || fits[best] < CLEAR * rest) return null
        var rise = (maxOf(0, best - RATE / 100 / STEP)..best).first { fits[it] >= fits[best] / 2 }
        while (rise < best && fits[rise + 1] > fits[rise]) rise++
        val at = (maxOf(0, (rise - 1) * STEP)..min(heard.size - LENGTH, (rise + 1) * STEP)).maxByOrNull(::fit)!!
        return Found(at, fits[best] / rest)
    }

    // By how many samples its own tone came after the other's, or why that is not known.
    fun count(listening: () -> Unit): String {
        val (heard, why) = listen(listening); if (heard == null) return why
        val (own, other) = both(heard, rising = true)
        return if (own == null) "own tone unheard" else if (other == null) "other tone unheard" else "${own.at - other.at}"
    }

    // As other bodies read it: 16 bit, the low octet first.
    fun bytes(heard: ShortArray): ByteArray = ByteBuffer.allocate(heard.size * 2).order(ByteOrder.LITTLE_ENDIAN).also { it.asShortBuffer().put(heard) }.array()

    // Listens, says when it does, plays the phone's tone, and gives the 1.8 s it heard, or why it heard nothing.
    @SuppressLint("MissingPermission")
    fun listen(listening: () -> Unit): Pair<ShortArray?, String> {
        val heard = ShortArray(RATE * 9 / 5)
        val source = MediaRecorder.AudioSource.VOICE_RECOGNITION   // the one without gain control and echo removal
        val least = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val ear = AudioRecord(source, RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(least, RATE))
        if (ear.state != AudioRecord.STATE_INITIALIZED) { ear.release(); return null to "no ear" }
        val tone = tone(rising = true); val loud = ShortArray(tone.size) { (tone[it] * 26_000).toInt().toShort() }
        val mouth = AudioTrack.Builder()
            .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).build())
            .setAudioFormat(AudioFormat.Builder().setSampleRate(RATE).setEncoding(AudioFormat.ENCODING_PCM_16BIT).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
            .setTransferMode(AudioTrack.MODE_STATIC).setBufferSizeInBytes(loud.size * 2).build()
        try {
            mouth.write(loud, 0, loud.size)
            ear.startRecording()
            var had = 0; var told = false; var played = false
            while (had < heard.size) {
                val n = ear.read(heard, had, min(960, heard.size - had))
                if (n <= 0) return null to "no ear"
                had += n
                if (!told) { told = true; listening() }
                if (!played && had >= RATE * 9 / 10) { played = true; mouth.play() }
            }
        } finally { runCatching { ear.stop() }; ear.release(); mouth.release() }
        return if (heard.all { it.toInt() == 0 }) null to "the ear is closed" else heard to ""
    }

    // The own tone is far louder than the other and would pass for it, so it is taken out, with 100 ms of its echo.
    fun both(heard: ShortArray, rising: Boolean): Pair<Found?, Found?> {
        val own = find(heard, rising) ?: return null to null
        val rest = heard.copyOf().also { it.fill(0, own.at, min(it.size, own.at + LENGTH + RATE / 10)) }
        return own to find(rest, !rising)
    }
}
