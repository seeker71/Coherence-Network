package com.coherence.sema.core

import com.coherence.sema.mesh.Near
import com.coherence.sema.mesh.SoundSpan
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Random

class NearTest {
    @Test fun hearsABodyAndLetsItGo() {
        assertFalse(Near.heard("GET / HTTP/1.1", 1_000)); assertFalse(Near.heard("sema-mesh||1", 1_000))
        assertTrue(Near.heard("sema-mesh|mac|1|name=The Mac|apart=1.2 m|odd", 1_000))
        assertEquals(mapOf("name" to "The Mac", "apart" to "1.2 m"), Near.now(2_000).single().parts)
        assertTrue(Near.now(1_000 + 20 * 60_000L).isEmpty())
    }

    @Test fun aFrameStaysOneLine() {
        Near.senses = { mapOf("name" to "a|b\nc") }
        assertEquals("sema-mesh|me|7|name=a b c", Near.frame("me", 7))
        Near.senses = { emptyMap() }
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
        assertNull(SoundSpan.find(room(3), true))
        assertNull(SoundSpan.find(ShortArray(SoundSpan.RATE), true))
    }
}
