package com.coherence.sema

// Body: what this phone senses, and its line to the bodies near by. It lives as long as the process does, which the
// standing service keeps (service/PresenceService), so it is there whether or not a screen of the app is open. The screens
// look at it (AppState). Android lends the camera and the microphone to an app on screen, and to a service that began
// while it was; without that loan the ear stays closed, since it would hear nothing and take that for silence.

import android.app.Application
import com.coherence.sema.core.DeviceIdentity
import com.coherence.sema.core.Nums
import com.coherence.sema.mesh.Fact
import com.coherence.sema.mesh.MeshTransports
import com.coherence.sema.mesh.World
import com.coherence.sema.sense.CameraEye
import com.coherence.sema.sense.Music
import com.coherence.sema.sense.Players
import com.coherence.sema.sense.RoomLight
import com.coherence.sema.sense.SenseField
import com.coherence.sema.sense.SpaceScan
import com.coherence.sema.sense.Talk
import com.coherence.sema.sense.Things
import com.coherence.sema.sense.Tunes
import com.coherence.sema.voice.RoomEars
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.io.File
import java.util.concurrent.atomic.AtomicBoolean

object Body {
    private lateinit var app: Application
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val organ by lazy { DeviceIdentity.organId(app) }
    private val name by lazy { DeviceIdentity.displayName(app) }

    val senseField by lazy { SenseField(app) }
    val roomEars by lazy {
        RoomEars(app) { text ->
            // What this phone says itself is heard too, and made into words a little after: that is nobody talking.
            if (!speaks && World.seconds() - spoke > 4) Talk.hear(text, senseField.reading.value.placeName.orEmpty(), World.seconds())
        }
    }
    @Volatile var speaks = false                                // this phone says something
    @Volatile var spoke = 0L                                    // when it last did
    @Volatile var taken: () -> Boolean = { false }              // the recorder or the chat has the microphone
    @Volatile private var hears = false                         // the microphone is lent to us
    private var shown = false; private var lentToService = false; private var eyeLent = false

    fun begin(app: Application) {
        this.app = app
        World.own = ::sensedNow
        World.stand = { rows -> Nums.run(app, Nums.tree(app), "world.ck", rows).first }
    }

    // Everything that needs no loan: the line, the map, how the phone lies and turns, the light. Asked again it changes nothing.
    private var awake = false
    fun wake() {
        if (awake) return
        awake = true
        World.remember(File(app.filesDir, "world")); SpaceScan.remember(File(app.filesDir, "space")); Tunes.remember(File(app.filesDir, "tunes"))
        World.look = { CameraEye.now(app) }
        senseField.start(scope, near = shown)
        MeshTransports.startAll(app, BuildConfig.VERSION_CODE)
    }

    // A screen of the app is open, or no longer; the service has the microphone, or not.
    fun shown(on: Boolean) { shown = on; wake(); senseField.start(scope, near = on); ear() }
    fun lent(toService: Boolean, eye: Boolean) { lentToService = toService; eyeLent = eye; ear() }
    fun senses() = lentToService || eyeLent
    private fun ear() = scope.launch {
        val now = (shown || lentToService) && senseField.mayHear()
        if (now == hears) return@launch
        hears = now
        if (now) { roomEars.start(); World.lendEar = ::lendEar; listenForMusic() }
        else { roomEars.stop(); World.lendEar = null; musicJob?.cancel() }
    }

    // What this phone puts on the map: words and levels, and the names of the things it saw.
    private fun sensedNow(): List<Fact> {
        val now = World.seconds(); val sensed = senseField.reading.value; val heard = roomEars.heard.value
        val where = sensed.placeName.orEmpty()
        fun fact(what: String, value: String, lasts: Int = 20 * 60) = Fact(organ, what, value, where, now, lasts)
        return listOfNotNull(
            fact("name", name, 86_400),
            RoomLight.said()?.let { fact("light", it.removePrefix("light ")) },
            if (senseField.feels()) fact("motion", if (sensed.moving) "moving" else "still") else null,
            sensed.headingDeg?.takeIf { senseField.feels() }?.let { fact("heading", "%.0f°".format(it)) },
            if (heard.live) fact("sound", heard.word()) else null,
            if (CameraEye.stills().isNotEmpty()) fact("eye", "open") else null,
            if (SpaceScan.going.value.on) fact("walk", "on") else null,
            SpaceScan.space.value?.takeIf { !SpaceScan.going.value.on }
                ?.let { Fact(organ, "room", "${it.said()} · ${it.at}", it.place, it.at, 30 * 86_400) },
            Music.fact(organ, now),
        ) + Things.facts(organ) + Talk.facts(organ, now)
    }

    // The microphone has one user at a time: the room's ear steps aside and takes it back.
    private fun lendEar(use: () -> Unit): Boolean = !roomEars.musicPlays() && lend(use)
    private fun earWanted() = !hears || taken() || speaks || SpaceScan.going.value.on
    private fun lend(use: () -> Unit): Boolean {
        if (!hears || taken() || speaks || !senseField.mayHear()) return false
        if (!lent.compareAndSet(false, true)) return false
        roomEars.pause()
        try { Thread.sleep(600); use() } finally { lent.set(false); earBack() }   // its own start silences the speaker for 450 ms
        return true
    }

    // While this phone plays, its ear rests and is free to learn the piece; the player is not touched. Otherwise this reads
    // along with the phone's own ear, and takes it from nobody.
    private var musicJob: Job? = null
    private fun listenForMusic() {
        musicJob?.cancel()
        musicJob = scope.launch(Dispatchers.IO) {
            val music = Music; val players = Players
            fun now() = android.os.SystemClock.elapsedRealtime()
            var next = now() + 15_000
            // Plays this phone something, it may say what; listens where that helps, and says how long to wait.
            fun round(): Long {
                val here = roomEars.musicPlays(); val plays = if (here) players.now(app) else null
                val where = senseField.reading.value.placeName.orEmpty()
                if (plays != null) music.plays(plays, where, World.seconds())
                fun judge(given: ByteArray) = Nums.run(app, Nums.tree(app), "music.ck", given).first
                fun said(what: String) { android.util.Log.i("sema-music", what) }
                val along = if (here) null else roomEars.last(music.SECONDS)
                if (along != null) { music.hear(along, null, where, World.seconds() - music.SECONDS, ::judge); said(music.heardLast); return 60_000 }
                if (!here || earWanted()) return 1_000      // the ear has not been open that long, or someone else has it
                if (plays != null && !music.wants(plays)) return 15_000
                val lent = lend {
                    // Asked again now that the ear is free: a piece has gone on meanwhile, or another began.
                    val begins = players.now(app)
                    val recorded = music.record(::earWanted) ?: return@lend said("the ear gave nothing")
                    if (begins?.title != players.now(app)?.title) return@lend
                    said(if (music.hear(recorded, begins, where, World.seconds() - music.SECONDS, ::judge)) music.heardLast else "NUMS did not answer")
                }
                if (!lent) said("the ear is not free")
                return if (plays != null) 3_000 else 60_000
            }
            while (isActive) {
                delay(1_000)
                if (now() < next) continue
                val wait = try { round() } catch (e: Exception) { android.util.Log.i("sema-music", "not listened: $e"); 60_000L }
                if (wait > 1_000) next = now() + wait
            }
        }
    }
    private val lent = AtomicBoolean(false)

    // The room's ear listens again once nobody else has the microphone.
    fun earBack() { if (!lent.get() && !taken()) roomEars.resume() }
}
