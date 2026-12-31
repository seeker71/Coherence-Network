package com.coherence.sema.core

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class NumsTest {
    @Test fun readsTheNumbersNumsPrints() {
        assertEquals(211L, Nums.number("node [#4 d300]"))
        assertEquals(1006L, Nums.number("node [#4 ee03]"))
        assertEquals(0L, Nums.number("node [#4]"))
        assertEquals(-1L, Nums.number("node [#4 ff]"))
        assertNull(Nums.number("ck: no seed beside the executable, ice/seed.ck"))
        assertNull(Nums.number("node [#2 6869]"))
    }

    @Test fun laysTheQuestionOutAsTheRecipeReadsIt() {
        assertArrayEquals(byteArrayOf(3, 0xee.toByte(), 3, 0xac.toByte(), 1), Nums.journeyBytes(1006, 940, true))
        assertArrayEquals(byteArrayOf(0, 0, 0xff.toByte(), 0xff.toByte(), 0), Nums.journeyBytes(-5, 99999, false))
    }

    // What rooms.ck answered for 11 lux at the glass, 162 by the eye, no speed, still, 352 degrees, 17 ms, 6100, 6101.
    private val said = "node (#16 (#16 [#2 726f6f6d] [#2 73656e736573] (#16 [#2 73656374696f6e] [#2 6d6f74696f6e2026206c69676874]) (#16 [#2 726f77] [#2 6d6f76696e67206173] [#2 7374696c6c]) (#16 [#2 7175696574] [#2 7370656564] [#2 756e72656164]) (#16 ^8 [#2 6c69676874] [#2 61626f75742025206c757820c2b7206c6974] [#4 a200]) (#16 ^12 [#2 202061742074686520676c617373] [#2 25206c7578] [#4 0b]) (#16 ^12 [#2 202062792074686520657965] [#2 61626f75742025206c7578] ^18) (#16 ^8 [#2 68656164696e67] [#2 25c2b020c2b7206e6f727468] [#4 6001]) (#16 ^5 [#2 4e554d5320696e2074686520706f636b6574]) (#16 ^8 [#2 68657265] [#2 616e73776572656420696e2025206d73] [#4 11]) (#16 ^12 [#2 70726f6772616d73] [#2 76657273696f6e2025] [#4 d517]) (#16 ^12 [#2 617070] ^38 [#4 d417]) (#16 [#2 74657874] [#2 5468657365206c696e65732061726520646563696465642062792061204e554d532070726f6772616d20696e207468652070686f6e652e204e65772070726f6772616d7320617272697665206279207468656d73656c7665732e])))"

    @Test fun readsTheRoomsAProgramSays() {
        val senses = Nums.lines(said)!!.getValue("senses")
        assertEquals(Nums.Line("section", listOf("motion & light")), senses.first())
        assertEquals(Nums.Line("row", listOf("light", "about 162 lux · lit")), senses[3])
        assertEquals(Nums.Line("quiet", listOf("  by the eye", "about 162 lux")), senses[5])
        assertEquals(Nums.Line("row", listOf("heading", "352° · north")), senses[6])
        assertEquals(Nums.Line("quiet", listOf("programs", "version 6101")), senses[9])
        assertEquals(Nums.Line("quiet", listOf("app", "version 6100")), senses[10])
    }

    @Test fun saysNothingWhereNumsFaults() {
        assertNull(Nums.lines("refused syntax"))
        assertNull(Nums.lines("node (#16 [#2 61"))
        assertNull(Nums.lines("node (#16 ^9)"))
        assertNull(Nums.lines("node [#4 05]"))
    }

    @Test fun anUnreadReadingIsAllOnes() {
        assertArrayEquals(byteArrayOf(0, 0, 1, 0, -1, -1, -1, -1, 0, 0, 0, 0), Nums.readingBytes(listOf(256, null, -3)))
    }
}
