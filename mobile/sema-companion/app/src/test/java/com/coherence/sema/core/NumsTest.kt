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

    @Test fun saysAReadingInWords() {
        assertEquals("climbing or descending, pressure falling, on the cable", Nums.journeyWords(211))
        assertEquals("no known height, pressure steady", Nums.journeyWords(0))
    }
}
