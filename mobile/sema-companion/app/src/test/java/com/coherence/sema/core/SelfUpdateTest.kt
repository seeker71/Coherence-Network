package com.coherence.sema.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class SelfUpdateTest {
    @Test fun aHalfDownloadIsNotTaken() {
        val file = File.createTempFile("sema", ".apk")
        try {
            assertFalse(SelfUpdate.whole(file, 5))
            file.writeText("abc")
            assertFalse(SelfUpdate.whole(file, 5))
            file.writeText("abcde")
            assertTrue(SelfUpdate.whole(file, 5))
        } finally { file.delete() }
        assertFalse(SelfUpdate.whole(file, 5))
    }

    @Test fun aRefusalEndsWhenItsVersionIsHere() {
        assertEquals("update waits for a tap", SelfUpdate.waiting("update waits for a tap", 6093, 6088))
        assertNull(SelfUpdate.waiting("update waits for a tap", 6093, 6093))
        assertNull(SelfUpdate.waiting(null, 6093, 6088))
    }
}
