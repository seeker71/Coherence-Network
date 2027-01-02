package com.coherence.sema.voice

// RoomEars — the phone's continuous ear, on the phone alone: no sound leaves it. One mic serves both, the
// level and the words (OwnEar.kt). The words need a language pack; without one it hears how loud it is.
// It never asks Android's recogniser: that one ends at every silence, and plays a tone each time it ends and
// begins, as a notification, which nobody can silence without silencing the person's own.

import android.content.Context
import android.media.AudioManager
import android.os.Handler
import android.os.Looper
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import com.coherence.sema.core.Hearing

class RoomEars(private val context: Context, private val said: (String) -> Unit = {}) {

    data class Heard(
        val partial: String = "",              // the words forming right now
        val lines: List<String> = emptyList(), // recent finished lines, newest last
        val rmsDb: Float = 0f,                  // loudness from the same mic
        val live: Boolean = false,
        val available: Boolean = true,
        val note: String = "",
    ) {
        // level 0..1 for the meter, from -2..10
        fun level(): Float = ((rmsDb + 2f) / 12f).coerceIn(0f, 1f)
        fun word(): String = when {
            !live -> "quiet"
            rmsDb < 1f -> "quiet"
            rmsDb < 4f -> "murmuring"
            rmsDb < 7f -> "speaking"
            else -> "loud"
        }
    }

    private val _heard = MutableStateFlow(Heard())
    val heard: StateFlow<Heard> = _heard

    private val main = Handler(Looper.getMainLooper())
    private var running = false
    private var paused = false
    private val audio = context.getSystemService(Context.AUDIO_SERVICE) as? AudioManager

    // Versions before this one silenced the speaker for a moment at every start, and wrote down when they did. One
    // that was stopped in that moment left the phone silent: the first start after it undoes that.
    init {
        val hush = context.getSharedPreferences("room-ears", Context.MODE_PRIVATE)
        if (hush.getBoolean("on", true)) {
            val streams = listOf(AudioManager.STREAM_MUSIC, AudioManager.STREAM_SYSTEM) + if (hush.contains("on")) emptyList() else listOf(AudioManager.STREAM_NOTIFICATION)
            for (stream in streams) try { audio?.adjustStreamVolume(stream, AudioManager.ADJUST_UNMUTE, 0) } catch (_: SecurityException) {}
            hush.edit().putBoolean("on", false).apply()
        }
    }

    @Volatile private var without: String? = null   // why there are no words, or null when there are

    private val own = OwnEar(context,
        // From decibels below the loudest there is to the scale of Heard, -2 to 10.
        level = { db, talking -> if (running && !paused) _heard.update { it.copy(live = true, available = without == null, note = without ?: "", rmsDb = ((db + 55f) / 45f * 12f - 2f).coerceIn(-2f, 10f), partial = if (talking && without == null) "…" else "") } },
        words = ::appendLine)
    private val looks = java.util.concurrent.Executors.newSingleThreadExecutor { Thread(it, "own-ear-ready").apply { isDaemon = true } }

    // The last seconds of the room, where the phone hears by itself: to read along takes the ear from nobody.
    fun last(seconds: Int): ShortArray? = if (running && !paused) own.last(seconds) else null

    fun musicPlays(): Boolean = audio?.isMusicActive == true

    fun start() {
        running = true
        main.post { listen() }
    }

    fun stop() {
        running = false
        main.post { main.removeCallbacks(again); own.stop(); _heard.update { it.copy(live = false, partial = "", note = "") } }
    }

    // Yield the mic to the chat's recogniser or the satsang recorder, then take it back.
    fun pause() {
        paused = true
        main.post { own.stop(); _heard.update { it.copy(live = false, partial = "") } }
    }

    fun resume() {
        if (!paused) return
        paused = false
        main.post { listen() }
    }

    // Whether a pack is here is looked up beside the main thread: it reads files.
    private fun listen() {
        if (!running || paused) return
        if (musicPlays()) {
            own.stop()
            _heard.update { it.copy(live = false, partial = "", note = "resting while music plays") }
            return restartSoon(REST_MS)
        }
        looks.execute { val why = try { Hearing.without(context) } catch (e: java.io.IOException) { "${e.message}" }; main.post { open(why) } }
    }

    private fun open(why: String?) {
        if (!running || paused) return
        if (musicPlays()) return listen()
        if (own.open && why != without) own.stop()   // a pack has come, or the GPU has stopped answering
        without = why
        own.start(words = why == null)?.let { not -> _heard.update { it.copy(live = false, partial = "", note = not) } }
        restartSoon(REST_MS)   // it listens on; look again whether music has begun
    }

    private fun restartSoon(delayMs: Long) {
        if (!running || paused) return
        main.removeCallbacks(again); main.postDelayed(again, delayMs)
    }
    private val again = Runnable { listen() }

    private companion object { const val REST_MS = 5_000L }

    private fun appendLine(text: String) {
        val t = text.trim()
        if (t.isBlank()) return
        said(t)
        _heard.update { if (it.lines.lastOrNull() == t) it else it.copy(lines = (it.lines + t).takeLast(40), partial = "") }
    }
}
