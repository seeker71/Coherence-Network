package com.coherence.sema.voice

// RoomEars — the phone's continuous ear, on the phone alone: no sound leaves it. One mic serves both, the
// level and the words. With a language pack here it hears by itself (OwnEar.kt): no tone, nothing silenced.
// Without one it asks Android's recogniser, restarted across the silences so that it listens without end.
//
// SpeechRecognizer is an utterance engine; continuous listening is restart-on-end. It must be
// driven from the main thread, so every call hops through the main Handler.

import android.content.Context
import android.content.Intent
import android.media.AudioManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import com.coherence.sema.core.Hearing
import java.util.Locale

class RoomEars(private val context: Context) {

    data class Heard(
        val partial: String = "",              // the words forming right now
        val lines: List<String> = emptyList(), // recent finished lines, newest last
        val rmsDb: Float = 0f,                  // loudness from the same mic
        val live: Boolean = false,
        val available: Boolean = true,
        val note: String = "",
    ) {
        // level 0..1 for the meter, from the recognizer's dB (roughly -2..10)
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
    private var sr: SpeechRecognizer? = null
    private var running = false
    private var paused = false
    private val audio = context.getSystemService(Context.AUDIO_SERVICE) as? AudioManager

    // The recognizer plays a tone at every start, and it starts again at every silence. While nothing plays, the
    // speaker is silent for that moment. While music plays nothing is touched: the ear rests until it is over.
    // Notifications are never silenced: they are for the person.
    private val hush = context.getSharedPreferences("room-ears", Context.MODE_PRIVATE)
    private val toned = listOf(AudioManager.STREAM_MUSIC, AudioManager.STREAM_SYSTEM)
    private fun muteStream(stream: Int, mute: Boolean) {
        try {
            audio?.adjustStreamVolume(stream, if (mute) AudioManager.ADJUST_MUTE else AudioManager.ADJUST_UNMUTE, 0)
        } catch (_: Exception) {}
    }
    private fun silenceStartTone() {
        hush.edit().putBoolean("on", true).commit()   // written down first: whoever is stopped now must be able to undo it
        toned.forEach { muteStream(it, true) }
        main.removeCallbacks(sound); main.postDelayed(sound, 450)
    }
    private val sound = Runnable {
        toned.forEach { muteStream(it, false) }
        hush.edit().putBoolean("on", false).apply()
    }

    // A run that was stopped in that moment left the phone silent. Versions before this one wrote nothing down and
    // silenced notifications too, so the first start undoes all of it.
    init {
        if (hush.getBoolean("on", true)) {
            if (!hush.contains("on")) muteStream(AudioManager.STREAM_NOTIFICATION, false)
            sound.run()
        }
    }

    private val own = OwnEar(context,
        // From decibels below the loudest there is to the scale of the recogniser, -2 to 10.
        level = { db, talking -> if (running && !paused) _heard.update { it.copy(live = true, available = true, note = "", rmsDb = ((db + 55f) / 45f * 12f - 2f).coerceIn(-2f, 10f), partial = if (talking) "…" else "") } },
        words = ::appendLine)
    private val looks = java.util.concurrent.Executors.newSingleThreadExecutor { Thread(it, "own-ear-ready").apply { isDaemon = true } }

    fun musicPlays(): Boolean = audio?.isMusicActive == true

    fun start() {
        running = true
        main.post { listen() }
    }

    fun stop() {
        running = false
        main.post { main.removeCallbacks(again); own.stop(); destroy(); _heard.update { it.copy(live = false, partial = "", note = "") } }
    }

    // Yield the mic to the chat recognizer / satsang recorder, then take it back.
    fun pause() {
        paused = true
        main.post { own.stop(); try { sr?.cancel() } catch (_: Exception) {} ; _heard.update { it.copy(live = false, partial = "") } }
    }

    fun resume() {
        if (!paused) return
        paused = false
        main.post { listen() }
    }

    private fun ensure() {
        if (sr != null) return
        if (!SpeechRecognizer.isRecognitionAvailable(context)) {
            _heard.value = _heard.value.copy(available = false, note = "no speech engine on this device")
            return
        }
        sr = try {
            if (Build.VERSION.SDK_INT >= 31) SpeechRecognizer.createOnDeviceSpeechRecognizer(context)
            else SpeechRecognizer.createSpeechRecognizer(context)
        } catch (e: Exception) {
            try { SpeechRecognizer.createSpeechRecognizer(context) } catch (e2: Exception) { null }
        }
        sr?.setRecognitionListener(listener)
    }

    private fun destroy() {
        try { sr?.destroy() } catch (_: Exception) {}
        sr = null
    }

    private fun intent() = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
        putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
        putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
        putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true)   // keep the audio on the phone
        putExtra(RecognizerIntent.EXTRA_LANGUAGE, Locale.getDefault().toLanguageTag())
        putExtra(RecognizerIntent.EXTRA_CALLING_PACKAGE, context.packageName)
    }

    // Whether a pack is here is looked up beside the main thread: it reads files.
    private fun listen() {
        if (!running || paused) return
        if (musicPlays()) {
            own.stop()
            _heard.update { it.copy(live = false, partial = "", note = "resting while music plays") }
            return restartSoon(REST_MS)
        }
        if (own.open && Hearing.works) return restartSoon(REST_MS)   // it listens on; look again whether music has begun
        own.stop()
        looks.execute { val ready = try { Hearing.ready(context) } catch (e: Exception) { false }; main.post { if (ready) byItself() else byAndroid() } }
    }

    private fun byItself() {
        if (!running || paused || musicPlays()) return listen()
        destroy()
        own.start()?.let { why -> _heard.update { it.copy(live = false, partial = "", note = why) } }
        restartSoon(REST_MS)
    }

    private fun byAndroid() {
        if (!running || paused || musicPlays()) return listen()
        ensure()
        val r = sr ?: return
        silenceStartTone()
        try { r.startListening(intent()) } catch (e: Exception) { restartSoon(600) }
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
        _heard.update { if (it.lines.lastOrNull() == t) it else it.copy(lines = (it.lines + t).takeLast(40), partial = "") }
    }

    private val listener = object : RecognitionListener {
        override fun onReadyForSpeech(params: Bundle?) { _heard.value = _heard.value.copy(live = true, note = "") }
        override fun onBeginningOfSpeech() {}
        override fun onRmsChanged(rmsdB: Float) { _heard.value = _heard.value.copy(rmsDb = rmsdB) }
        override fun onBufferReceived(buffer: ByteArray?) {}
        override fun onEndOfSpeech() {}
        override fun onError(error: Int) {
            // NO_MATCH / SPEECH_TIMEOUT are the ordinary sound of silence — just listen again.
            val backoff = if (error == SpeechRecognizer.ERROR_RECOGNIZER_BUSY) { destroy(); 800L } else 400L
            _heard.value = _heard.value.copy(live = false)
            restartSoon(backoff)
        }
        override fun onResults(results: Bundle?) {
            results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()?.let { appendLine(it) }
            _heard.value = _heard.value.copy(live = false)
            restartSoon(250)
        }
        override fun onPartialResults(partialResults: Bundle?) {
            partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()?.let {
                if (it.isNotBlank()) _heard.value = _heard.value.copy(partial = it)
            }
        }
        override fun onEvent(eventType: Int, params: Bundle?) {}
    }
}
