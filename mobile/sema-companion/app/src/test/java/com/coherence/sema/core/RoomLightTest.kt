package com.coherence.sema.core

import com.coherence.sema.sense.RoomLight
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class RoomLightTest {
    // Known exposures: full sun is f/16 at 1/100 s and ISO 100; a lit room about f/2.8 at 1/30 s and ISO 400.
    @Test fun readsKnownExposures() {
        assertEquals(55_900f, RoomLight.lux(16.0, 1 / 100.0, 100, 0.18)!!, 100f)
        assertEquals(128f, RoomLight.lux(2.8, 1 / 30.0, 400, 0.18)!!, 1f)
        assertEquals(64f, RoomLight.lux(2.8, 1 / 30.0, 400, 0.09)!!, 1f)
        assertNull(RoomLight.lux(0.0, 1 / 30.0, 400, 0.18))
    }

    @Test fun shadeOnTheGlassDoesNotDarkenTheRoom() {
        val shaded = RoomLight.Seen(mapOf("front" to 8f), mapOf(true to (300f to 1_000L), false to (500f to 1_000L)))
        assertEquals(400f, shaded.lux(2_000L)!!, 0.1f)
        assertEquals("lit", RoomLight.word(shaded.lux(2_000L)))
        assertEquals(8f, shaded.lux(1_000_000L)!!, 0f)
        assertEquals(90f, RoomLight.Seen(mapOf("front" to 8f, "back" to 90f)).lux(0L)!!, 0f)
        assertNull(RoomLight.Seen().lux(0L))
    }

    @Test fun restingSensorsSayNothing() {
        RoomLight.glass("front", 900f)
        assertEquals("light 900 glass", RoomLight.said())
        RoomLight.glassRests()
        assertNull(RoomLight.said())
    }
}
