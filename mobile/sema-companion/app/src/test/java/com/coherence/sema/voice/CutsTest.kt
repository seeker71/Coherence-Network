package com.coherence.sema.voice

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.PI
import kotlin.math.pow
import kotlin.math.sin
import kotlin.random.Random

class CutsTest {
    private val chance = Random(7)
    private fun noise(db: Float) = ShortArray(1600) { ((chance.nextFloat() * 2 - 1) * 32768 * 10f.pow(db / 20) * 1.73f).toInt().coerceIn(-32768, 32767).toShort() }
    private fun voice(db: Float) = ShortArray(1600) { (sin(2 * PI * 200 * it / 16000) * 32768 * 10f.pow(db / 20) * 1.41).toInt().coerceIn(-32768, 32767).toShort() }
    private fun Cuts.all(blocks: List<ShortArray>) = blocks.mapNotNull { add(it) }.map { it.size / 1600 }

    @Test fun measuresLoudness() {
        assertEquals(-90f, Cuts.level(ShortArray(0)), 0f); assertEquals(-90.3f, Cuts.level(ShortArray(1600)), 0.1f)
        assertEquals(-20f, Cuts.level(voice(-20f)), 0.2f); assertEquals(-40f, Cuts.level(noise(-40f)), 0.5f)
        // A microphone that stands beside zero is not loud.
        assertTrue(Cuts.level(ShortArray(1600) { 5000 }) < -80f)
    }

    @Test fun aQuietRoomSaysNothing() {
        for (db in listOf(-85f, -60f, -45f, -30f)) assertEquals("$db", emptyList<Int>(), Cuts().all(List(600) { noise(db) }))
    }

    @Test fun cutsWhereSomeonePauses() {
        val cuts = Cuts()
        // Two sentences with a second between them, each with what stood just before it and a little after.
        val said = cuts.all(List(20) { noise(-60f) } + List(30) { voice(-25f) } + List(10) { noise(-60f) } + List(12) { voice(-30f) } + List(3) { noise(-60f) })
        assertEquals(listOf(4 + 30 + 4), said); assertTrue(cuts.speaking)
        assertEquals(listOf(4 + 12 + 4), cuts.all(List(6) { noise(-60f) })); assertFalse(cuts.speaking)
    }

    @Test fun aKnockIsNoVoice() {
        assertEquals(emptyList<Int>(), Cuts().all(List(20) { noise(-60f) } + List(1) { voice(-10f) } + List(20) { noise(-60f) }))
    }

    @Test fun aLongSpeechIsCutWhereItIsQuietestAndNothingIsLost() {
        val cuts = Cuts(); val blocks = List(20) { noise(-60f) } + List(400) { if (it % 50 == 40) voice(-33f) else voice(-25f) } + List(12) { noise(-60f) }
        val said = cuts.all(blocks)
        assertTrue("$said", said.size in 3..4 && said.all { it <= 150 }); assertEquals(4 + 400 + 4, said.sum())
    }

    @Test fun aFanThatBeginsIsSoonTheQuietOfTheRoom() {
        val cuts = Cuts(); cuts.all(List(50) { noise(-65f) }); cuts.all(List(300) { noise(-48f) })
        assertEquals(emptyList<Int>(), cuts.all(List(300) { noise(-48f) })); assertFalse(cuts.speaking)
    }
}
