package com.coherence.sema.core

// When the app falls over, the next beat says so on the mesh for a day: which version, what kind
// of error, and the place in our code. The error's own message stays on the phone.

import android.content.Context
import com.coherence.sema.BuildConfig

object CrashNote {
    private const val SAID_FOR_MS = 24 * 60 * 60_000L

    fun keep(context: Context) {
        val before = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, error ->
            try {
                context.getSharedPreferences("crash", Context.MODE_PRIVATE).edit()
                    .putString("said", words(BuildConfig.VERSION_NAME, error))
                    .putLong("at", System.currentTimeMillis())
                    .commit()   // the process ends right after
            } catch (e: Throwable) { /* the crash itself goes on to Android */ }
            before?.uncaughtException(thread, error)
        }
    }

    fun said(context: Context): String? {
        val kept = context.getSharedPreferences("crash", Context.MODE_PRIVATE)
        val since = System.currentTimeMillis() - kept.getLong("at", 0)
        return if (since in 0 until SAID_FOR_MS) kept.getString("said", null) else null
    }

    // Android wraps what a service or receiver threw: the innermost cause is the one to tell.
    fun words(version: String, error: Throwable): String {
        val cause = generateSequence(error) { it.cause }.take(9).last()
        val ours = (cause.stackTrace.asSequence() + error.stackTrace.asSequence())
            .firstOrNull { it.className.startsWith("com.coherence.sema") }
        val place = ours?.let { " at ${it.className.substringAfterLast('.')}.${it.methodName}:${it.lineNumber}" } ?: ""
        return "crashed $version: ${cause.javaClass.simpleName}$place".take(160)
    }
}
