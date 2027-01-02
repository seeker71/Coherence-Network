package com.coherence.sema.core

import com.coherence.sema.mesh.Fact
import com.coherence.sema.mesh.Meeting
import com.coherence.sema.mesh.SoundSpan
import com.coherence.sema.mesh.World
import kotlinx.coroutines.flow.MutableStateFlow
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.net.ServerSocket
import java.net.Socket
import java.util.Random
import kotlin.concurrent.thread

class WorldTest {
    // The rule as nums/world.words has it, for what is not about the rule; its own proofs are in nums/proofs.
    private fun stands(given: ByteArray): String {
        val n = java.nio.ByteBuffer.wrap(given); val now = n.getInt(0)
        val rows = (1 until given.size / 16).map { r -> listOf(n.getInt(r * 16), n.getInt(r * 16 + 4), n.getInt(r * 16 + 8), n.getInt(r * 16 + 12), r) }
            .filter { it[2] <= now + 120 && now < it[2] + it[3] }
        val said = rows.groupBy { it[0] to it[1] }.values.map { of -> of.maxByOrNull { it[2] * 1000L - it[4] }!![4] }.sorted()
        return "node (#16" + said.joinToString("") { " [#4 %s]".format("%04x".format(it).chunked(2).reversed().joinToString("")) } + ")"
    }

    @Before fun anEmptyWorld() {
        World.stand = null; World.kept = null; World.own = { emptyList() }; World.lendEar = null
        World::class.java.getDeclaredField("_heard").apply { isAccessible = true }.let { @Suppress("UNCHECKED_CAST") (it.get(World) as MutableStateFlow<List<Fact>>).value = emptyList() }
        World.stand = ::stands
    }

    @Test fun aFactKeepsItsPlacesAndNothingElseIsOne() {
        val fact = Fact("mac", "light", "20 lux | dim\n", "the study", 1_000, 60)
        assertEquals("fact|mac|light|20 lux   dim|the study|1000|60", fact.line())
        assertEquals("20 lux   dim", World.fact(fact.line())!!.value)
        for (no in listOf("", "fact|a|b|c|d|1", "fact||b|c|d|1|1", "fact|a|b|c|d|x|1", "fact|a|b|c|d|1|0", "fact|a|b|c|d|-5|9", "fact|a|b|c|d|1|99999999"))
            assertNull(no, World.fact(no))
    }

    @Test fun theNewestStandsAndWhatIsOverFalls() {
        fun light(value: String, at: Long) = Fact("mac", "light", value, "", at, 60)
        assertTrue(World.take("me", listOf(light("new", 1_000), light("old", 990), Fact("me", "light", "mine", "", 1_000, 60)), 1_010))
        assertEquals(listOf("new"), World.heard.value.map { it.value })
        World.take("me", listOf(light("older", 980)), 1_010)
        assertEquals(listOf("new"), World.now(1_010).map { it.value })
        assertTrue(World.now(1_060).isEmpty())
        World.stand = { null }
        assertFalse(World.take("me", listOf(light("newer", 1_020)), 1_020))
        assertEquals(listOf("new"), World.heard.value.map { it.value })
    }

    @Test fun aBodyOfTheServersMeshIsOnTheMap() {
        val facts = World.ofOrgan("nums", "NUMS", "hostinger", listOf("doors 9/9 open", "presence", "light"), "2026-12-31T02:35:14.977548+00:00")
        assertEquals(listOf("name" to "NUMS", "doors" to "9/9 open"), facts.map { it.what to it.value })
        assertTrue(World.ofOrgan("nums", "", "", emptyList(), "").isEmpty())
    }

    @Test fun twoBodiesTellEachOtherWhatTheyKnow() {
        val now = World.seconds()
        World.own = { listOf(Fact("phone", "name", "The phone", "", now, 60), Fact("phone", "motion", "still", "", now, 60)) }
        World.take("phone", listOf(Fact("server", "doors", "9/9 open", "", now, 60)))
        val server = ServerSocket(0)
        val meeting = thread { server.accept().use { Meeting.hold(it, "phone", 7) } }
        Socket("127.0.0.1", server.localPort).use { peer ->
            peer.soTimeout = 4_000
            val from = peer.getInputStream().bufferedReader(); val to = peer.getOutputStream().bufferedWriter()
            fun say(line: String) { to.write("$line\n"); to.flush() }
            assertEquals("sema-mesh|phone|7|name=The phone|motion=still", from.readLine())
            say("sema-mesh|mac|1|name=The Mac"); say("world|give")
            val told = generateSequence { from.readLine() }.takeWhile { it != "world|end" }.map { World.fact(it)!! }.toList()
            assertEquals(setOf("name", "motion", "doors"), told.filter { it.by != "mac" }.map { it.what }.toSet())
            say("fact|mac|apart phone|1.24 m|the study|$now|60"); say("fact|lamp|light|on||$now|60"); say("world|end")
            assertEquals("world|taken", from.readLine())
            say("sound|ear"); assertEquals("sound|the ear is not free", from.readLine())
            say("sound|span"); assertEquals("sound|the ear is not free", from.readLine())
        }
        meeting.join(5_000)
        assertEquals(setOf("mac name", "mac apart phone", "lamp light", "server doors"), World.heard.value.map { "${it.by} ${it.what}" }.toSet())
    }

    // Two devices whose clocks and starts differ: only what each counts between the two tones is used.
    private fun room(seed: Long, vararg tones: Triple<Int, Boolean, Int>): ShortArray {
        val noise = Random(seed); val heard = DoubleArray(SoundSpan.RATE * 9 / 5) { noise.nextGaussian() * 300 }
        for ((at, rising, loud) in tones) SoundSpan.tone(rising).forEachIndexed { i, x -> heard[at + i] += x * loud.toDouble() }
        return ShortArray(heard.size) { heard[it].toInt().toShort() }
    }

    @Test fun countsTheWayOfSound() {
        for (way in listOf(0, 14, 140, 1_400)) {   // samples: 0, 10 cm, 1 m, 10 m
            val phone = room(1, Triple(20_000 + way, false, 500), Triple(45_000, true, 9_000))
            val mac = room(2, Triple(9_000, false, 9_000), Triple(34_000 + way, true, 500), Triple(34_000 + way + 150, true, 700))   // and a wall
            val (phoneOwn, phoneOther) = SoundSpan.both(phone, rising = true); val (macOwn, macOther) = SoundSpan.both(mac, rising = false)
            assertEquals(2.0 * way, (macOther!!.at - macOwn!!.at - (phoneOwn!!.at - phoneOther!!.at)).toDouble(), 3.0)
        }
        assertEquals(listOf<Byte>(1, 0, -2, -1, 0, 1), SoundSpan.bytes(shortArrayOf(1, -2, 256)).toList())
        assertNull(SoundSpan.find(room(3), true))
        assertNull(SoundSpan.find(ShortArray(SoundSpan.RATE), true))
    }
}
