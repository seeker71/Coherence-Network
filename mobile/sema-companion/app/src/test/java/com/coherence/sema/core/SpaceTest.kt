package com.coherence.sema.core

import com.coherence.sema.sense.Space
import com.coherence.sema.sense.SpaceEye
import com.coherence.sema.sense.SpaceMaker
import com.coherence.sema.sense.Spot
import com.coherence.sema.sense.Stands
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Random
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.sin

class SpaceTest {
    private val chance = Random(5)

    // A room of 5 by 4 m and 2.8 m high, turned by 25 degrees, its floor 1.3 m below where the walk began, seen with
    // two centimetres of error, and some false depths in the air.
    private fun walked(): SpaceMaker {
        val maker = SpaceMaker(); val a = Math.toRadians(25.0)
        fun see(x: Double, y: Double, z: Double, colour: Int) {
            fun off() = chance.nextGaussian() * 0.02
            val u = x - 2.5 + off(); val w = z - 2 + off()
            maker.add((u * cos(a) - w * sin(a)).toFloat(), (y - 1.3 + off()).toFloat(), (u * sin(a) + w * cos(a)).toFloat(), colour)
        }
        repeat(300_000) {
            val p = chance.nextDouble(); val q = chance.nextDouble()
            when (chance.nextInt(5)) {
                0, 1 -> see(p * 5, 0.0, q * 4, 0x804020)
                2 -> see(p * 5, 2.8, q * 4, 0xf0f0f0)
                3 -> see(if (chance.nextBoolean()) 0.0 else 5.0, q * 2.8, p * 4, 0x2040c0)
                else -> see(p * 5, q * 2.8, if (chance.nextBoolean()) 0.0 else 4.0, 0x20c040)
            }
        }
        repeat(2_000) { see(chance.nextDouble() * 5, chance.nextDouble() * 2.8, chance.nextDouble() * 4, 0xff0000) }
        return maker
    }

    @Test fun aRoomComesOutAsLargeAsItIs() {
        val room = walked().space(1_000, "the study", 12f, emptyList()); val (long, wide, high) = room.size
        assertTrue("$long", abs(long - 5f) < 0.2f); assertTrue("$wide", abs(wide - 4f) < 0.2f); assertTrue("$high", abs(high - 2.8f) < 0.2f)
        assertTrue("${room.floor}", abs(room.floor + 1.3f) < 0.08f)
        assertTrue("false depths stand", room.colours.count { it == 0xff0000 } < room.cells / 200)
    }

    @Test fun aRoomIsReadAsItWasWritten() {
        val stands = listOf(Stands("thing", "chair", 0.8f, Spot(1f, -0.5f, 2f)), Stands("body", "a|b", 0.1f, Spot(-1f, 0f, 0f)))
        val room = walked().space(1_000, "the study", 12f, stands); val again = Space.read(room.bytes())!!
        assertArrayEquals(room.where, again.where); assertArrayEquals(room.colours, again.colours)
        assertEquals(room.said(), again.said()); assertEquals(listOf("chair", "a b"), again.stands.map { it.name })
        java.io.File("build/room-of-a-test").writeBytes(room.bytes())      // for a look with mac/space.py
        assertEquals(stands[0], again.stands[0]); assertEquals(12f, again.north)
        for (broken in listOf(ByteArray(0), room.bytes().copyOf(5_000), "space|2|x\n\n".toByteArray())) assertNull(Space.read(broken))
    }

    @Test fun aBodyIsPlacedByHowFarItSounds() {
        val mac = Spot(1.4f, -0.6f, -1.9f)
        val spots = listOf(Spot(0f, 0f, 0f), Spot(2f, 0.1f, 1f), Spot(-1.5f, 0f, 1.2f), Spot(0.5f, -0.1f, 2f), Spot(-1f, 0.1f, -1f), Spot(2.4f, 0f, -0.5f))
        val heard = spots.map { it to it.to(mac) + (chance.nextGaussian() * 0.04).toFloat() } + (Spot(1f, 0f, 1f) to 7f)      // the last is an echo
        val (at, off) = Space.placeOf(heard, floor = -1.3f)!!
        assertTrue("$at", at.to(mac) < 0.25f); assertTrue("$off", off < 0.1f)
        assertNull(Space.placeOf(heard.take(3), -1.3f))
        assertNull("in one line two places fit", Space.placeOf((0..5).map { Spot(it * 0.5f, 0f, 0f) }.map { it to it.to(mac) }, -1.3f))
    }

    @Test fun aThingSeenAgainIsOne() {
        val maker = SpaceMaker()
        for ((name, sure, x) in listOf(Triple("chair", 0.7f, 0f), Triple("chair", 0.9f, 0.4f), Triple("chair", 0.8f, 3f), Triple("cup", 0.6f, 0f))) maker.name(Stands("thing", name, sure, Spot(x, 0f, 0f)))
        assertEquals(listOf("chair" to 0.4f, "chair" to 3f, "cup" to 0f), maker.space(1, "", 0f, emptyList()).stands.map { it.name to it.at.x })
    }

    @Test fun theRoomIsDrawnWithTheNearInFront() {
        val room = walked().space(1_000, "", 0f, emptyList())
        for (tilt in listOf(0f, 0.6f, 1.5f)) {
            val eye = SpaceEye(room, 0.4f, tilt, 1f, 200, 200); val from = System.nanoTime(); val picture = eye.draw(room, 0)
            assertTrue("tilt $tilt", picture.count { it != 0 } > 6_000)
            assertNotNull(eye.see(0f, room.floor + 1f, 0f))
            assertTrue("slow", System.nanoTime() - from < 500_000_000)
        }
        // Straight from above the roof is left out and the floor is seen.
        assertEquals(0x804020, SpaceEye(room, 0f, 1.5f, 1f, 200, 200).draw(room, 0)[100 * 200 + 100] and 0xffffff)
        val eye = SpaceEye(room, 0f, 0f, 1f, 200, 200)
        assertTrue("up is up", eye.see(0f, 1f, 0f)!![1] < eye.see(0f, -1f, 0f)!![1])
        assertTrue("right is right", eye.see(1f, 0f, 0f)!![0] > eye.see(-1f, 0f, 0f)!![0])
    }
}
