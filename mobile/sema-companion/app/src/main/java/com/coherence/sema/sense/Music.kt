package com.coherence.sema.sense

// Music: what music is in the room. A player on this phone says what it plays (Players.kt); a piece in the air is known by
// its marks (Tunes.kt). Whether what was heard is music at all, and whether a piece was surely known again, is
// judged by nums/music.words. Listening plays nothing, mutes nothing and asks for nobody's silence.

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import com.coherence.sema.core.Nums
import com.coherence.sema.mesh.Fact
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.min

// What a player plays now: how far into it in seconds, and how long it is, 0 where that is not known.
data class Playing(val title: String, val artist: String, val second: Double, val long: Double)

object Music {
    const val SECONDS = 12
    const val LASTS = 5 * 60

    // Whether it is music, its beats a minute or 0, and whether the best match is surely that piece.
    data class Judged(val music: Boolean, val beats: Int, val known: Boolean)
    // `unnamed` is the id of a piece nobody named yet.
    data class Now(val said: String, val at: Long, val where: String, val unnamed: String = "")

    private val _now = MutableStateFlow<Now?>(null)
    val now: StateFlow<Now?> = _now
    @Volatile var heardLast = ""; private set          // what came of the last listening, for the log
    private var before: Pair<Long, Marks>? = null      // music nobody knows, once: it is kept when it is heard twice

    fun given(measures: IntArray, match: Tunes.Match): ByteArray = Nums.readingBytes(measures.toList() + listOf(null, match.best, match.second))
    fun judged(said: String?): Judged? = said?.let { Nums.read(it) as? List<*> }?.mapNotNull { it as? Long }?.takeIf { it.size == 3 }
        ?.let { Judged(it[0] == 1L, it[1].toInt(), it[2] == 1L) }

    private fun say(said: String, by: String, beats: Int, where: String, at: Long, unnamed: String = "") {
        _now.value = Now(listOfNotNull(said, by, if (beats > 0) "about $beats beats a minute" else null).joinToString(" · "), at, where, unnamed)
    }

    private fun worthLearning(plays: Playing) = plays.long in 30.0..900.0      // no radio, no talk of an hour

    // What is known without listening.
    fun plays(plays: Playing, where: String, at: Long) = say(Piece("", plays.title, plays.artist, at, Marks(IntArray(0), IntArray(0))).said, "played by this phone", 0, where, at)

    // Is there something to learn by listening while this plays?
    fun wants(plays: Playing): Boolean = worthLearning(plays) &&
        Tunes.titled(plays.title, plays.artist)?.let { !Tunes.covers(it, Tune.windows(plays.second), Tune.windows(plays.second + SECONDS)) } ?: true

    // Looks through one recording. `plays` is what this phone's player said as it began. False where NUMS did not answer.
    @Synchronized
    fun hear(heard: ShortArray, plays: Playing?, where: String, at: Long, judge: (ByteArray) -> String?): Boolean {
        val strengths = Tune.strengths(heard); val marks = Tune.marks(strengths); val match = Tunes.match(marks)
        val judged = judged(judge(given(Tune.measures(strengths), match))) ?: return false
        heardLast = "${if (judged.music) "music" else "no music"}, ${marks.size} marks, ${match.best} in step and ${match.second} of another, ${strengths.size} windows"
        if (plays != null) {
            plays(plays, where, at)
            // A piece with another name sounds louder here than what the player plays, so there is nothing to learn from it.
            val other = judged.known && match.piece!!.named && Tunes.titled(plays.title, plays.artist)?.id != match.piece.id
            if (judged.music && !other && worthLearning(plays)) {
                // Found by its sound before it had a name: now it has one, and its times are the player's. Where in the piece
                // this is the player says too: by its sound a refrain is in several places.
                val begins = Tune.windows(plays.second)
                if (judged.known && !match.piece!!.named && Tunes.titled(plays.title, plays.artist) == null) Tunes.name(match.piece.id, plays.title, plays.artist, begins - match.from)
                val piece = Tunes.titled(plays.title, plays.artist) ?: Tunes.new(at, plays.title, plays.artist)
                Tunes.learn(piece, marks, begins)
            }
            before = null
            return true
        }
        if (!judged.music) { before = null; return true }
        if (judged.known) {
            val piece = match.piece!!
            if (piece.named) say(piece.said, "known by its sound", judged.beats, where, at)
            else say("a piece heard before", "first ${DAY.withZone(ZoneId.systemDefault()).format(Instant.ofEpochSecond(piece.at))}", judged.beats, where, at, piece.id)
            if (!piece.named) Tunes.learn(piece, marks, match.from)
            before = null
            return true
        }
        // One recording may be taken for music and be none; two in a row seldom are.
        val once = before; before = at to marks
        if (once == null || at - once.first > 4 * 60) return true
        before = null                   // what comes next begins anew, so that no two pieces hold the same
        val piece = Tunes.learn(Tunes.new(once.first), once.second, 0)
        Tunes.learn(piece, marks, Tune.windows((at - once.first).toDouble()))
        say("a piece not known yet", "heard here", judged.beats, where, at, piece.id)
        return true
    }
    private val DAY = DateTimeFormatter.ofPattern("d MMM, HH:mm", Locale.US)

    // A piece was given its name.
    fun named(id: String, title: String) {
        val piece = Tunes.name(id, title) ?: return
        val now = _now.value ?: return
        if (now.unnamed == id && piece.named) _now.value = now.copy(said = piece.said + " · named here", unnamed = "")
    }

    fun fact(by: String, now: Long): Fact? = _now.value?.takeIf { now < it.at + LASTS }?.let { Fact(by, "music", it.said, it.where, it.at, LASTS) }
    fun forget() { _now.value = null; before = null }

    // Twelve seconds of this room, or null where the ear is closed or `until` says that someone else wants it.
    @SuppressLint("MissingPermission")
    fun record(until: () -> Boolean): ShortArray? {
        val least = AudioRecord.getMinBufferSize(Tune.RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val ear = AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, Tune.RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(least, Tune.RATE))
        if (ear.state != AudioRecord.STATE_INITIALIZED) { ear.release(); return null }
        val heard = ShortArray(Tune.RATE * SECONDS); var had = 0
        try {
            ear.startRecording()
            while (had < heard.size) {
                if (until()) return null
                val n = ear.read(heard, had, min(Tune.RATE / 10, heard.size - had)); if (n <= 0) return null
                had += n
            }
        } finally { runCatching { ear.stop() }; ear.release() }
        return heard.takeIf { it.any { v -> v.toInt() != 0 } }
    }
}
