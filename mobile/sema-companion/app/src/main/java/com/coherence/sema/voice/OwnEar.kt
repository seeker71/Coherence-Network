package com.coherence.sema.voice

// The phone's own ear: the microphone as it is, cut where someone pauses, and each piece made into words by the
// phone's GPU (core/Hearing.kt). It plays no tone, silences nothing and asks for no audio focus, so whatever plays
// goes on. The last seconds are held for who listens for music (sense/Music.kt); nothing of the sound is kept.

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import com.coherence.sema.core.Hearing
import java.util.concurrent.ArrayBlockingQueue
import kotlin.math.log10
import kotlin.math.sqrt

// Cuts a stream of blocks of a tenth of a second into what was said. The quiet of the room is learned as it goes:
// what stands ten decibels above it is taken for a voice.
class Cuts(private val most: Int = 150) {
    private var floor = 0f
    private val blocks = ArrayList<ShortArray>(); private val levels = ArrayList<Float>()
    private var loud = 0; private var quiet = 0; private var talking = false
    val speaking: Boolean get() = talking

    fun add(block: ShortArray): ShortArray? {
        val level = level(block)
        val voice = level > maxOf(floor + 10f, -52f)
        // Down at once and up slowly, slower still while someone talks: a long sentence is not the quiet of the room.
        // It begins with the first it hears.
        floor = if (level < floor) maxOf(level, -80f) else minOf(floor + (if (talking) 0.05f else 0.3f), level)
        blocks += block; levels += level
        if (!talking) {
            loud = if (voice) loud + 1 else 0
            if (loud >= 2) { talking = true; quiet = 0 } else while (blocks.size > 5) { blocks.removeAt(0); levels.removeAt(0) }
            return null
        }
        quiet = if (voice) 0 else quiet + 1
        // What is left of the pause stays: the next sentence may begin at once, and its first sound is soft.
        if (quiet >= 8) return take(blocks.size - 4).also { loud = 0; quiet = 0; talking = false }
        if (blocks.size < most) return null
        // Nobody paused: cut where it was quietest in the last three seconds, and go on with what follows.
        val at = (most - 30 until most).minByOrNull { levels[it] }!!
        return take(at + 1)
    }

    private fun take(n: Int): ShortArray {
        val all = ShortArray(blocks.take(n).sumOf { it.size }); var at = 0
        repeat(n) { val one = blocks.removeAt(0); levels.removeAt(0); one.copyInto(all, at); at += one.size }
        return all
    }

    companion object {
        // Loudness in decibels below the loudest there is.
        fun level(block: ShortArray): Float {
            if (block.isEmpty()) return -90f
            val mean = block.sumOf { it.toDouble() } / block.size
            val power = block.sumOf { (it - mean) * (it - mean) } / block.size
            return (20 * log10(maxOf(sqrt(power), 1.0) / 32768)).toFloat()
        }
    }
}

class OwnEar(private val context: Context, private val level: (Float, Boolean) -> Unit, private val words: (String) -> Unit) {
    private class Run { @Volatile var on = true; val last = ArrayDeque<ShortArray>() }
    @Volatile private var run: Run? = null
    private companion object { const val HELD = 120 }   // twelve seconds

    val open: Boolean get() = run?.on == true

    // The last seconds as they came, or null while the ear has not been open that long.
    fun last(seconds: Int): ShortArray? {
        val now = run?.takeIf { it.on } ?: return null
        val blocks = synchronized(now.last) { if (now.last.size < seconds * 10) return null else now.last.takeLast(seconds * 10) }
        val all = ShortArray(blocks.sumOf { it.size }); var at = 0
        for (one in blocks) { one.copyInto(all, at); at += one.size }
        return all
    }

    // Opens the microphone, or says why it does not. Without words it only says how loud it is.
    @SuppressLint("MissingPermission")   // without the permission the recorder is not initialized, and that is said
    @Synchronized
    fun start(words: Boolean): String? {
        if (open) return null
        val block = Hearing.RATE / 10
        val least = AudioRecord.getMinBufferSize(Hearing.RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val recorder = try {
            AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, Hearing.RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(least, block * 20))
        } catch (e: IllegalArgumentException) { return "no microphone" } catch (e: SecurityException) { return "the microphone is not allowed" }
        if (recorder.state != AudioRecord.STATE_INITIALIZED) { recorder.release(); return "the microphone is not free" }
        try { recorder.startRecording() } catch (e: IllegalStateException) { recorder.release(); return "the microphone is not free" }
        val now = Run(); run = now
        val said = ArrayBlockingQueue<ShortArray>(3)   // when the GPU does not keep up, the oldest is let go
        Thread({ listen(now, recorder, block, said) }, "own-ear").start()
        if (words) Thread({
            while (now.on || said.isNotEmpty()) {
                val sound = said.poll(500, java.util.concurrent.TimeUnit.MILLISECONDS) ?: continue
                val heard = try { Hearing.hear(context, sound) } catch (e: java.io.IOException) { null }
                heard?.text?.takeIf { text -> text.any(Char::isLetterOrDigit) }?.let(this.words)
            }
        }, "own-words").start()
        return null
    }

    @Synchronized
    fun stop() { run?.on = false; run = null }

    private fun listen(now: Run, recorder: AudioRecord, block: Int, said: ArrayBlockingQueue<ShortArray>) {
        val cuts = Cuts()
        try {
            while (now.on) {
                val some = ShortArray(block); val n = recorder.read(some, 0, block)
                if (n <= 0) break
                val one = if (n == block) some else some.copyOf(n)
                synchronized(now.last) { now.last.addLast(one); if (now.last.size > HELD) now.last.removeFirst() }
                val whole = cuts.add(one)
                synchronized(this) { if (now.on) level(Cuts.level(one), cuts.speaking) }   // after stop() nothing more is said
                if (whole != null) while (!said.offer(whole)) said.poll()
            }
        } finally { try { recorder.stop() } catch (_: IllegalStateException) {}; recorder.release(); now.on = false }
    }
}
