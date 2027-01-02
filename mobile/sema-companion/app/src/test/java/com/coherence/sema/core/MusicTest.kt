package com.coherence.sema.core

import com.coherence.sema.mesh.Meeting
import com.coherence.sema.sense.Marks
import com.coherence.sema.sense.Music
import com.coherence.sema.sense.Piece
import com.coherence.sema.sense.Players
import com.coherence.sema.sense.Playing
import com.coherence.sema.sense.Tune
import com.coherence.sema.sense.Tunes
import kotlinx.coroutines.flow.MutableStateFlow
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.net.ServerSocket
import java.net.Socket
import java.util.Random
import kotlin.concurrent.thread
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.pow
import kotlin.math.sin

class MusicTest {
    @get:Rule val folder = TemporaryFolder()

    // The rule as nums/music.words has it where a piece is known or not; its own proofs are in nums/proofs.
    private fun judge(music: Boolean) = { given: ByteArray ->
        val n = java.nio.ByteBuffer.wrap(given); val best = n.getInt(40); val second = n.getInt(44)
        if (best >= 16 && best >= 2 * second) "node (#16 [#4 01] ^1 ^1)" else if (music) "node (#16 [#4 01] [#4 62] [#4])" else "node (#16 [#4] ^1 ^1)"
    }

    @Before fun knowsNothing() {
        Music.forget()
        Tunes::class.java.getDeclaredField("_known").apply { isAccessible = true }.let {
            @Suppress("UNCHECKED_CAST")
            (it.get(Tunes) as MutableStateFlow<List<Piece>>).value = emptyList()
        }
        Tunes.remember(folder.newFolder())
    }

    // The same recording as proof() of mac/tune.swift.
    private fun proof() = ShortArray(12 * Tune.RATE) { i ->
        val steps = intArrayOf(0, 4, 7, 12, 9, 5, 2, 11)
        val t = i / Tune.RATE.toDouble(); val k = (t * 2.5).toInt(); val since = t - k / 2.5
        val high = 220 * 2.0.pow(steps[k * 3 % 8] / 12.0); val deep = 110 * 2.0.pow(steps[k / 4 % 8] / 12.0)
        val strings = sin(2 * PI * high * t) + 0.5 * sin(4 * PI * high * t) + 0.3 * sin(6 * PI * high * t)
        (6_000 * exp(-5 * since) * strings + 3_000 * sin(2 * PI * deep * t) + 1_500 * sin(5 * PI * deep * t)).toInt().toShort()
    }

    // A tune of its own for each seed: notes drawn by lot, each with its overtones, at a pace of its own of three to five a second.
    private fun tune(seed: Long, seconds: Int): ShortArray {
        val lot = Random(seed); val pace = 3 + 2 * lot.nextDouble(); val notes = List(seconds * 5) { 196 * 2.0.pow(lot.nextInt(25) / 12.0) }
        return ShortArray(seconds * Tune.RATE) { i ->
            val t = i / Tune.RATE.toDouble(); val k = (t * pace).toInt(); val f = notes[k]; val under = notes[k / 4] / 2
            (7_000 * exp(-4 * (t - k / pace)) * (sin(2 * PI * f * t) + 0.5 * sin(4 * PI * f * t) + 0.25 * sin(6 * PI * f * t)) + 2_500 * sin(2 * PI * under * t)).toInt().toShort()
        }
    }
    // As a room gives it back: a part of it, softer, with the echo of a wall and noise, which is never the same twice.
    private var takes = 0L
    private fun inRoom(tune: ShortArray, from: Double, noise: Int = 250): ShortArray {
        val at = (from * Tune.RATE).toInt(); val lot = Random(900 + takes++)
        return ShortArray(12 * Tune.RATE) { i -> (tune[at + i] * 0.15 + (if (i > 700) tune[at + i - 700] * 0.06 else 0.0) + lot.nextGaussian() * noise).toInt().toShort() }
    }
    private fun marks(heard: ShortArray) = Tune.marks(Tune.strengths(heard))

    @Test fun thePhoneAndTheMacReadAlike() {
        val said = File("../nums/tune-proof").readLines().map { line -> line.split(" ").map { it.toInt() } }
        val strengths = Tune.strengths(proof()); val marks = Tune.marks(strengths)
        Tune.measures(strengths).zip(said[0]).forEach { (here, mac) -> assertTrue("$here $mac", abs(here - mac) <= 2) }
        val mac = said.drop(1).map { it[0] to it[1] }.toSet(); val here = (0 until marks.size).map { marks.what[it] to marks.at[it] }.toSet()
        assertTrue(mac.size > 300)
        assertTrue("${(mac intersect here).size} of ${mac.size}", (mac intersect here).size >= mac.size * 99 / 100)
        assertEquals(0, Tune.marks(Tune.strengths(ShortArray(100))).size)
        assertTrue(Tune.measures(Tune.strengths(ShortArray(1_000))).all { it == 0 })
    }

    @Test fun aPieceIsKnownAgainInARoomAndNoOtherIs() {
        val pieces = (1L..6L).map { Piece("t-$it-test", "Tune $it", "", it, marks(tune(it, 30))) }
        for (k in 1L..6L) {
            val found = Tunes.match(marks(inRoom(tune(k, 30), 7.0 + k)), pieces)
            assertEquals("Tune $k", found.piece!!.title)
            assertTrue("$found", found.best >= 16 && found.best >= 2 * found.second)
            assertEquals(7.0 + k, found.from * 0.032, 0.1)
        }
        val unknown = Tunes.match(marks(inRoom(tune(77, 30), 8.0)), pieces)
        assertTrue("${unknown.best}", unknown.best < 16)
        assertEquals(0, Tunes.match(marks(inRoom(tune(1, 30), 1.0)), emptyList()).best)
    }

    @Test fun learnsWhatAPlayerNamesAndKnowsItWithoutThePlayer() {
        val tune = tune(5, 40)
        for (from in listOf(0.0, 12.5, 25.0)) assertTrue(Music.hear(inRoom(tune, from), Playing("River", "The Band", from, 200.0), "home", 1_000, judge(true)))
        assertEquals("River — The Band · played by this phone", Music.now.value!!.said)
        assertEquals(1, Tunes.known.value.size)
        assertFalse(Music.wants(Playing("River", "The Band", 13.0, 200.0))); assertTrue(Music.wants(Playing("River", "The Band", 90.0, 200.0)))
        // A refrain that comes back is learned where it comes back.
        Music.hear(inRoom(tune, 0.0), Playing("River", "The Band", 90.0, 200.0), "home", 1_100, judge(true)); assertFalse(Music.wants(Playing("River", "The Band", 90.0, 200.0)))
        Music.forget()
        assertTrue(Music.hear(inRoom(tune, 20.0), null, "garden", 2_000, judge(false)))
        assertEquals("River — The Band · known by its sound", Music.now.value!!.said.substringBefore(" · about"))
        val fact = Music.fact("phone", 2_100)!!
        assertEquals(listOf("music", "garden"), listOf(fact.what, fact.where)); assertNull(Music.fact("phone", 2_000L + Music.LASTS))
        // Out of the folder again, as after a restart.
        val kept = Tunes.known.value; Tunes.remember(File(Tunes::class.java.getDeclaredField("kept").apply { isAccessible = true }.get(Tunes).toString()))
        assertEquals(kept[0].marks, Tunes.known.value.single().marks)
    }

    @Test fun talkRadioAndAnotherPieceTeachNothing() {
        Music.hear(inRoom(tune(5, 20), 1.0), Playing("A talk", "", 1.0, 4_000.0), "", 1_000, judge(true))
        Music.hear(inRoom(tune(5, 20), 1.0), Playing("Radio", "", 1.0, 0.0), "", 1_000, judge(true))
        Music.hear(inRoom(tune(5, 20), 1.0), Playing("With headphones", "", 1.0, 200.0), "", 1_000, judge(false))
        assertTrue(Tunes.known.value.isEmpty())
        Tunes.take(Piece("t-1-test", "Known", "", 1, marks(tune(5, 20))))
        Music.hear(inRoom(tune(5, 20), 1.0), Playing("Another", "", 1.0, 200.0), "", 1_000, judge(true))
        assertEquals(listOf("Known"), Tunes.known.value.map { it.title })
        assertFalse(Music.hear(inRoom(tune(5, 20), 1.0), null, "", 1_000) { null })
    }

    @Test fun musicNobodyNamedIsKeptWhenHeardTwiceAndMayBeNamed() {
        val tune = tune(8, 120)
        Music.hear(inRoom(tune, 10.0), null, "", 1_000, judge(true))
        assertNull(Music.now.value); assertTrue(Tunes.known.value.isEmpty())
        Music.hear(inRoom(tune, 70.0), null, "", 1_060, judge(true))
        assertTrue(Music.now.value!!.said.startsWith("a piece not known yet · heard here"))
        Music.hear(inRoom(tune, 72.0), null, "", 9_000, judge(true))
        assertTrue(Music.now.value!!.said, Music.now.value!!.said.startsWith("a piece heard before · first "))
        val id = Music.now.value!!.unnamed; assertEquals(Tunes.known.value.single().id, id)
        Music.named(id, "Rain on the roof")
        assertEquals("Rain on the roof · named here", Music.now.value!!.said)
        Music.hear(inRoom(tune, 11.0), null, "", 20_000, judge(true))
        assertEquals("Rain on the roof · known by its sound", Music.now.value!!.said.substringBefore(" · about"))
        // An evening of music nobody knows: each two recordings make a piece, and none shares its marks with another.
        for (k in 0..3) Music.hear(inRoom(tune(40L + k, 20), 1.0), null, "", 21_000L + 60 * k, judge(true))
        assertEquals(Tunes.known.value.joinToString { "${it.title} ${it.marks.size}" } + Music.heardLast, 3, Tunes.known.value.size)
        val each = Tunes.known.value.map { it.marks.what.toSet() }
        for (a in each.indices) for (b in 0 until a) assertTrue((each[a] intersect each[b]).size < minOf(each[a].size, each[b].size) / 4)
        Music.forget()
        // Something else in between: the first one is let go.
        Music.hear(inRoom(tune(30, 20), 1.0), null, "", 30_000, judge(true)); Music.hear(ShortArray(12 * Tune.RATE), null, "", 30_060, judge(false)); Music.hear(inRoom(tune(31, 20), 1.0), null, "", 30_120, judge(true))
        assertEquals(3, Tunes.known.value.size)
    }

    @Test fun twoBodiesGiveEachOtherWhatTheyLearned() {
        Tunes.take(Piece("t-1-phone", "", "", 50, marks(tune(1, 30))))
        val server = ServerSocket(0); val meeting = thread { server.accept().use { Meeting.hold(it, "phone", 7) } }
        val mac = Piece("t-2-mac", "Sea | wind", "Somebody", 60, marks(tune(2, 120)))
        Socket("127.0.0.1", server.localPort).use { peer ->
            peer.soTimeout = 4_000
            val from = peer.getInputStream().bufferedReader(); val to = peer.getOutputStream().bufferedWriter()
            fun say(line: String) { to.write("$line\n"); to.flush() }
            from.readLine(); say("tunes|list")
            assertEquals("tune|t-1-phone|${Tunes.known.value[0].marks.size}|0", from.readLine()); assertEquals("tunes|end", from.readLine())
            say("tune|give|t-1-phone")
            val lines = ArrayList<String>(); do lines.add(from.readLine()) while (lines.last() != "tune|end")
            assertTrue(lines.all { it.length < 2_000 }); assertEquals(Tunes.known.value[0].marks, Tunes.read(lines)!!.marks)
            say("tune|give|nothing"); assertEquals("tune|end", from.readLine())
            mac.lines().forEach(::say); assertEquals("tune|taken", from.readLine())
            mac.lines().forEach(::say); assertEquals("tune|known", from.readLine())
            Piece("t-1-phone", "Named there", "", 50, marks(tune(1, 30))).lines().forEach(::say); assertEquals("tune|taken", from.readLine())
            say("tune|broken"); say("marks|???"); say("tune|end"); assertEquals("tune|known", from.readLine())
        }
        meeting.join(5_000)
        assertEquals(setOf("Sea   wind", "Named there"), Tunes.known.value.map { it.title }.toSet())
    }

    @Test fun theNamedStayWhereThereIsNoRoom() {
        fun piece(k: Int, title: String) = Piece("t-$k-test", title, "", k.toLong(), Marks(intArrayOf(k), intArrayOf(0)))
        Tunes.take(piece(0, "The oldest")); for (k in 1..Tunes.MOST + 5) Tunes.take(piece(k, ""))
        assertEquals(Tunes.MOST, Tunes.known.value.size); assertTrue(Tunes.known.value.any { it.title == "The oldest" }); assertTrue(Tunes.known.value.none { it.id == "t-3-test" })
        // All of them named: what nobody named finds no room, in memory or in the folder.
        for (k in 1..Tunes.MOST) Tunes.take(piece(1_000 + k, "Named $k"))
        for (k in 1..5) assertFalse(Tunes.take(piece(5_000 + k, "")))
        val at = Tunes::class.java.getDeclaredField("kept").apply { isAccessible = true }.get(Tunes) as File
        assertEquals(Tunes.known.value.map { "${it.id}.tune" }.toSet(), at.list()!!.toSet()); assertEquals(Tunes.MOST, at.list()!!.size)
    }

    @Test fun aPlayerIsWhereItWasAndWentOnSince() {
        assertEquals(Playing("Song", "Her", 12.0, 200.0), Players.playing(" Song ", "Her", 10_000, 1_000, 2f, 200_000))
        assertEquals(Playing("Song", "", 0.0, 0.0), Players.playing("Song", null, -1, 0, 1f, -1))
        assertNull(Players.playing(" ", "Her", 0, 0, 1f, 0))
    }
}
