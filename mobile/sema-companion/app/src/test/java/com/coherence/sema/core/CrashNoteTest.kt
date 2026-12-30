package com.coherence.sema.core

import org.junit.Assert.assertEquals
import org.junit.Test

class CrashNoteTest {
    private fun at(vararg places: StackTraceElement) = { e: Throwable -> e.apply { stackTrace = arrayOf(*places) } }
    private val android = StackTraceElement("android.app.Service", "startForeground", "Service.java", 1)
    private val ours = StackTraceElement("com.coherence.sema.service.PresenceService", "onCreate", "PresenceService.kt", 100)

    @Test fun tellsTheInnermostCauseAndOurPlaceButNotTheMessage() {
        val cause = at(android, ours)(SecurityException("something private"))
        assertEquals("crashed 0.1.9: SecurityException at PresenceService.onCreate:100",
            CrashNote.words("0.1.9", at(android)(RuntimeException("Unable to create service", cause))))
    }

    @Test fun tellsAnErrorThatNeverTouchedOurCode() {
        assertEquals("crashed 0.1.9: IllegalStateException", CrashNote.words("0.1.9", at(android)(IllegalStateException())))
    }
}
