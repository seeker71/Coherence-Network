package com.coherence.sema.core

import com.coherence.sema.mesh.Meeting
import com.coherence.sema.mesh.World
import com.coherence.sema.sense.Talk
import kotlinx.coroutines.flow.MutableStateFlow
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.net.ServerSocket
import java.net.Socket
import kotlin.concurrent.thread

class TalkTest {
    @Before fun nobodySpoke() {
        Talk::class.java.getDeclaredField("_said").apply { isAccessible = true }.let {
            @Suppress("UNCHECKED_CAST")
            (it.get(Talk) as MutableStateFlow<List<Talk.Said>>).value = emptyList()
        }
        World.own = { emptyList() }
    }

    @Test fun aSentenceStandsForTenMinutes() {
        Talk.hear("  Shall we look at the | garden? ", "home", 1_000); Talk.hear(" ", "home", 1_001)
        val fact = Talk.facts("phone", 1_010).single()
        assertEquals(listOf("said 1", "Shall we look at the   garden?".replace("   ", " "), "home"), listOf(fact.what, fact.value, fact.where))
        assertEquals(fact, World.fact(fact.line()))
        assertTrue(Talk.facts("phone", 1_000L + Talk.LASTS).isEmpty())
    }

    @Test fun aLongSentenceIsPartedBetweenWordsAndNoneIsLost() {
        val long = (1..120).joinToString(" ") { "word$it" }
        Talk.hear(long, "", 1_000)
        val facts = Talk.facts("phone", 1_000)
        assertEquals(long, facts.joinToString(" ") { World.fact(it.line())!!.value })
        assertEquals(listOf(150, 150, 20), Talk.pieces("a".repeat(320)).map { it.length })
    }

    @Test fun theMapHoldsTheLastFortyOfABody() {
        for (k in 1..100) Talk.hear("sentence $k", "", 1_000L + k)
        val facts = Talk.facts("phone", 1_100)
        assertEquals((61..100).map { "sentence $it" }, facts.map { it.value })
        assertEquals(Talk.MOST, facts.map { it.what }.toSet().size)        // each has its own place, so none pushes out another
    }

    @Test fun whoListensHearsEachSentenceAtOnceAndMayLeave() {
        Talk.hear("before anyone listened", "", World.seconds())
        World.own = { Talk.facts("phone", World.seconds()) }
        val server = ServerSocket(0); val meeting = thread { server.accept().use { Meeting.hold(it, "phone", 7) } }
        Socket("127.0.0.1", server.localPort).use { peer ->
            peer.soTimeout = 4_000
            val from = peer.getInputStream().bufferedReader(); val to = peer.getOutputStream()
            assertEquals("sema-mesh|phone|7", from.readLine())             // no sentence stands in a greeting
            to.write("words|live\n".toByteArray()); to.flush()
            assertEquals("words|here", from.readLine())
            val began = System.nanoTime(); Talk.hear("the first", "", 5_000); Talk.hear("the second", "", 5_001)
            assertEquals(listOf("the first", "the second"), List(2) { World.fact(from.readLine())!!.value })
            assertTrue(System.nanoTime() - began < 1_000_000_000L)
        }
        meeting.join(9_000); assertFalse(meeting.isAlive)
    }
}
