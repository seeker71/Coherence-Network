package com.coherence.sema.core

import com.coherence.sema.mesh.Meeting
import com.coherence.sema.sense.CameraEye
import org.junit.Assert.assertFalse
import com.coherence.sema.mesh.World
import com.coherence.sema.sense.SenseField
import com.coherence.sema.sense.Still
import com.coherence.sema.sense.Thing
import com.coherence.sema.sense.Things
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.io.File
import java.net.ServerSocket
import java.net.Socket
import kotlin.concurrent.thread

class ThingsTest {
    private fun text(word: String) = "[#2 ${word.toByteArray().joinToString("") { "%02x".format(it) }}]"
    private fun still(at: Long, looks: Float? = null) = Still(File("none"), false, at, looks, "the study", 0.66f, floatArrayOf(0f, -1f, 0f))

    @Test fun manyNamesAreOneThing() {
        val words = Things.words("node (#16 (#16 ${text("sofa")} ${text("couch")}) (#16 ${text("chair")} ${text("swivel chair")}))")
        assertEquals(mapOf("sofa" to 0.9f, "chair" to 0.7f),
            Things.named(listOf("Couch" to 0.8f, "sofa" to 0.9f, "swivel_chair" to 0.7f, "Fun" to 0.99f), words))
        assertEquals(emptyMap<String, String>(), Things.words("fault (#16)"))
    }

    @Test fun whatWasSeenKeepsWhenWhereAndWhichWay() {
        val now = 10_000_000_000L
        Things.keep(listOf(Thing("chair", 0.8f, still(now, 44f)), Thing("cup", 0.7f, still(now))), now)
        Things.keep(listOf(Thing("cup", 0.9f, still(now + 60_000))), now + 60_000)
        val facts = Things.facts("phone", now + 60_000).associateBy { it.what }
        assertEquals("80% to the northeast", facts["thing chair"]!!.value)
        assertEquals("the study", facts["thing chair"]!!.where)
        assertEquals("90%", facts["thing cup"]!!.value)
        assertEquals((now + 60_000) / 1000, facts["thing cup"]!!.at)
        assertEquals(listOf("thing cup"), Things.facts("phone", now + 3_600_000).map { it.what })
        Things.keep(emptyList(), now + 3_600_000)
        assertEquals(setOf("cup"), Things.seen.value.keys)
    }

    @Test fun aCoveredLensSeesNothing() {
        assertEquals(true, Things.dark(IntArray(576) { 0xff0a0508.toInt() }))
        assertEquals(false, Things.dark(IntArray(576) { if (it == 300) 0xff806040.toInt() else 0xff000000.toInt() }))
    }

    // The rows of the matrix are east, north and up, each told along the phone's right, top and front.
    @Test fun theBackLensLooksAwayFromTheFront() {
        val uprightFacingNorth = floatArrayOf(1f, 0f, 0f, 0f, 0f, -1f, 0f, 1f, 0f)
        assertEquals(0f, SenseField.over(uprightFacingNorth, front = false)!!, 0.01f)
        assertEquals(180f, SenseField.over(uprightFacingNorth, front = true)!!, 0.01f)
        assertNull(SenseField.over(floatArrayOf(1f, 0f, 0f, 0f, 1f, 0f, 0f, 0f, 1f), front = false))
    }

    @Test fun aPictureIsTurnedUpright() {
        assertEquals(listOf(0, 270, 180, 90, 0), listOf(floatArrayOf(0f, 9.8f, 0f), floatArrayOf(9.8f, 0f, 0f), floatArrayOf(0f, -9.8f, 0f), floatArrayOf(-9.8f, 0f, 0f), floatArrayOf(1f, 1f, 9.7f)).map(SenseField::quarter))
        assertEquals(listOf(90, 0, 270, 0), listOf(CameraEye.turn(90, 0, false), CameraEye.turn(90, 270, false), CameraEye.turn(270, 0, true), CameraEye.turn(270, 270, true)))
    }

    @Test fun anotherBodyMayLookToo() {
        val file = File.createTempFile("back", ".jpg").apply { deleteOnExit(); writeBytes(ByteArray(70_000) { (it % 251).toByte() }) }
        val at = System.currentTimeMillis()
        @Suppress("UNCHECKED_CAST")
        val last = CameraEye::class.java.getDeclaredField("last").apply { isAccessible = true }.get(CameraEye) as MutableMap<Boolean, Still>
        last[false] = Still(file, false, at, 123.4f, "the study", 0.66f, floatArrayOf(0f, -1f, 0f)); last[true] = Still(file, true, at - 700_000, null, "")
        val server = ServerSocket(0); val meeting = thread { server.accept().use { Meeting.hold(it, "phone", 7) } }
        Socket("127.0.0.1", server.localPort).use { peer ->
            peer.soTimeout = 4_000; val from = java.io.DataInputStream(peer.getInputStream())
            fun line() = buildString { while (true) { val c = from.read(); if (c == '\n'.code || c < 0) break; append(c.toChar()) } }
            line(); peer.getOutputStream().write("eye|give\n".toByteArray())
            assertEquals("eye|back|${at / 1000}|123|the study|70000|0.6600,0.0000,-1.0000,0.0000", line())
            assertArrayEquals(file.readBytes(), ByteArray(70_000).also { from.readFully(it) })
            assertEquals("eye|end", line())
        }
        meeting.join(5_000); last.clear()
    }

    // Two bodies that see the same find from it how they stand; for that an eye tells how its lens is and where up lies.
    @Test fun tellsHowTheEyeStood() {
        fun near(want: List<Float>, got: FloatArray?) = want.zip(got!!.toList()).forEach { (a, b) -> assertEquals(a, b, 0.02f) }
        for (front in listOf(false, true)) for (held in listOf(floatArrayOf(0f, 9.8f, 0f), floatArrayOf(9.8f, 0f, 0f), floatArrayOf(-9.8f, 0f, 0f), floatArrayOf(0f, -9.8f, 0f)))
            near(listOf(0f, -1f, 0f), SenseField.upIn(held, front))               // whichever way it is held, up is up in the picture
        near(listOf(0f, -0.866f, 0.5f), SenseField.upIn(floatArrayOf(0f, 8.5f, -4.9f), false))      // the back looks up, so up lies ahead
        near(listOf(0f, -0.866f, -0.5f), SenseField.upIn(floatArrayOf(0f, 8.5f, -4.9f), true))
        near(listOf(-0.259f, -0.966f, 0f), SenseField.upIn(floatArrayOf(-2.54f, 9.47f, 0f), false)) // tipped a little: up leans to its left
        assertNull(SenseField.upIn(floatArrayOf(0f, 15f, 0f), false))
        assertEquals(5.4f / 8.16f, CameraEye.focal(5.4f, 8.16f, 4080, 4080, 3072), 0.005f)
        assertEquals("0.6618,0.0000,-1.0000,0.0000", Still(File("x"), false, 1, null, "", 0.66176f, floatArrayOf(0f, -1f, 0f)).lens())
        assertEquals("", Still(File("x"), false, 1, null, "").lens())
        assertEquals(2.2f to -0.4f, World.place("2.2 m ahead, 0.4 m left, 0.3 m up")); assertEquals(-1f to 0f, World.place("1.0 m behind, 0.0 m right, 0.3 m down"))
        assertFalse(World.greets("stands chair"))
    }
}
