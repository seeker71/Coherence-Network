package com.coherence.sema.core

import com.coherence.sema.core.Movement.Minute
import com.coherence.sema.core.Movement.Reading
import com.coherence.sema.core.Movement.ON_FOOT
import com.coherence.sema.core.Movement.RIDING
import com.coherence.sema.core.Movement.STILL
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import kotlin.math.PI
import kotlin.math.sin

class MovementTest {
    private val t0 = 29_000_000 * 60_000L

    @Test fun tellsTheKindsApart() {
        assertEquals(listOf(STILL, STILL, ON_FOOT, ON_FOOT, RIDING, RIDING), listOf(0f, 1.9f, 2f, 8.9f, 9f, 80f).map { Movement.kind(it, false) })
        assertEquals(listOf(STILL, ON_FOOT, ON_FOOT, RIDING), listOf(0f, 9f, 14.9f, 15f).map { Movement.kind(it, true) })
    }

    // The word of the earlier version is not believed: it called riding walking.
    @Test fun readsWhatAnEarlierVersionNoted() {
        fun row(mode: String, kmh: String, gait: Boolean, by: String) = """{"ts":$t0,"journey_id":"j","mode":"$mode","lat":1.5,"lon":2.5,"accuracy_m":4,"speed_kmh":$kmh,"gait":$gait,"accel_energy":0.2,"provider":"$by"}"""
        assertEquals(Reading(t0, RIDING, false), Movement.old(row("walking", "41.7", false, "gps")))
        assertEquals(Reading(t0, ON_FOOT, true), Movement.old(row("motorbike", "11", true, "fused")))
        assertEquals(Reading(t0, STILL, false), Movement.old(row("still", "0", false, "gps")))
        assertNull(Movement.old(row("still", "0", false, "network")))
        for (torn in listOf("", "{", """{"ts":17""", """{"ts":$t0,"mode":"still"}""")) assertNull(torn, Movement.old(torn))
    }

    @Test fun gathersReadingsIntoMinutesOfEightBytes() {
        val minutes = Movement.gather(sequenceOf(Reading(t0, STILL, false), Reading(t0 + 59_999, ON_FOOT, true), Reading(t0 + 60_000, RIDING, false)))
        assertEquals(listOf(Minute(29_000_000, still = 1, foot = 1, steps = 1), Minute(29_000_001, riding = 1)), minutes)
        assertArrayEquals(byteArrayOf(0x40, 0x81.toByte(), 0xba.toByte(), 1, 1, 1, 0, 1, 0x41, 0x81.toByte(), 0xba.toByte(), 1, 0, 0, 1, 0), Movement.bytes(minutes))
        assertEquals(255, Movement.gather(List(400) { Reading(t0, STILL, false) }.asSequence()).single().still)
        assertEquals(t0 + 60_000, Movement.last(Movement.bytes(minutes)))
    }

    @Test fun givesTheNewestMinutesByTheClockOnTheWall() {
        assertArrayEquals(Movement.bytes(listOf(Minute(29_000_480, riding = 3))), Movement.given(Movement.bytes(listOf(Minute(29_000_000, riding = 3))) + byteArrayOf(1, 2), 480))
        val many = List(10_003) { Minute(it + 100, still = 1) }
        assertArrayEquals(Movement.bytes(many.drop(3)), Movement.given(Movement.bytes(many), 0))
    }

    // Read against what the program answers here; the proofs ask it the same.
    @Test fun readsWhatWasLearned() {
        val proof = File("build/nums/assets/nums/proofs").readLines().last { it.startsWith("foretell.ck ") }.split(" ", limit = 3)
        val learned = Movement.learned(proof[2])!!
        assertEquals(proof[1].length / 16, learned.minutes)
        assertTrue(learned.kind in listOf("still", "on foot", "riding") && learned.next in listOf("still", "on foot", "riding"))
        assertTrue(learned.sure in 334..1000 && learned.right in 0..learned.of && learned.same in 0..learned.of && learned.of in 1..learned.minutes / 4 + 1)
        assertTrue(learned.looks.isNotEmpty())
        for (other in listOf("node (#16 [#4 01])", "fault (#16 [#2 766b] [#4 ff])", "", "node [#4 05]")) assertNull(other, Movement.learned(other))
    }

    private val kept = ArrayList<Minute>()
    private val watch = Watch { kept += it }
    private fun at(minute: Int, second: Int = 0) = t0 + minute * 60_000L + second * 1000L
    private fun kinds() = kept.map { it.at - 29_000_000 to listOf(it.still, it.foot, it.riding) }

    @Test fun knowsTheMinutesItLayStill() {
        watch.rests(at(0, 30)); watch.stays(at(3, 5)); watch.stays(at(3, 50)); watch.stirs(at(5, 10))
        for (s in listOf(20, 30, 40, 50)) watch.reading(at(5, s), RIDING, false)
        watch.reading(at(6), RIDING, false); watch.close()
        assertEquals((0..4).map { it to listOf(1, 0, 0) } + listOf(5 to listOf(1, 0, 4), 6 to listOf(0, 0, 1)), kinds())
    }

    @Test fun restsAfterThreeMinutesWithoutMoving() {
        watch.rests(at(0)); assertNull(watch.enough(at(9))); watch.stirs(at(10))
        watch.reading(at(11), RIDING, false); watch.reading(at(13), STILL, false)
        assertNull(watch.enough(at(13, 59))); assertEquals(0L, watch.enough(at(14)))
        watch.rests(at(14)); watch.stays(at(16)); watch.close()
        // What was not seen is left out: nothing says that minute 12 was still.
        assertEquals((0..9).toList() + listOf(10, 11, 13, 14, 15), kinds().map { it.first })
    }

    @Test fun leavesThePhoneAloneLongerWhenItGoesNowhere() {
        val pauses = (0..4).map { k -> watch.rests(at(k * 10)); watch.stirs(at(k * 10 + 1)); watch.enough(at(k * 10 + 5)) }
        assertEquals(listOf(5L, 10L, 20L, 20L, 20L).map { it * 60_000 }, pauses)
        watch.rests(at(60)); watch.stirs(at(61)); watch.reading(at(62), ON_FOOT, true); assertEquals(0L, watch.enough(at(66)))
        watch.rests(at(70)); watch.stirs(at(71)); assertEquals(5 * 60_000L, watch.enough(at(75)))
    }

    @Test fun goesOnWhenTheClockIsSetBack() {
        watch.rests(at(50)); watch.stirs(at(52)); watch.reading(at(2), RIDING, false); watch.close()
        assertEquals(listOf(50, 51, 52, 2), kinds().map { it.first })
        assertNull(watch.enough(at(4))); assertEquals(0L, watch.enough(at(7)))
        watch.rests(at(7)); watch.stays(at(3)); watch.stays(at(5)); watch.close()
        assertEquals(listOf(3, 4), kinds().drop(4).map { it.first })
    }

    private fun shaken(hertz: Double, strength: Float, uneven: Boolean = false): Boolean {
        val steps = Steps(); var phase = 0.0; var now = 0L
        for (k in 0 until 200) {
            now = k * 50_000_000L; phase += hertz * (if (uneven && k / 20 % 2 == 0) 0.4 else 1.0) * 0.05
            steps.feel(9.81f + strength * sin(2 * PI * phase).toFloat(), now)
        }
        return steps.felt(now)
    }

    @Test fun feelsStepsAndNoMotor() {
        for (hertz in listOf(1.5, 1.9, 2.5)) assertTrue("$hertz", shaken(hertz, 4f))
        for (hertz in listOf(0.5, 4.0, 7.0)) assertFalse("$hertz", shaken(hertz, 4f))
        assertFalse(shaken(1.9, 0.5f)); assertFalse(shaken(2.4, 4f, uneven = true))
        assertFalse(Steps().felt(0))
        val walked = Steps(); for (k in 0 until 200) walked.feel(9.81f + 4 * sin(2 * PI * 1.9 * k * 0.05).toFloat(), k * 50_000_000L)
        assertFalse("steps of a while ago", walked.felt(200 * 50_000_000L + 6_000_000_000L))
    }
}
