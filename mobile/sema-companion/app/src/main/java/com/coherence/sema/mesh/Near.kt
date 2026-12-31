package com.coherence.sema.mesh

// Near: the bodies on this network, spoken with directly. Whoever connects hears what this phone senses
// now and may say what it senses itself; both are one line, "sema-mesh|organ|version|name=value|…".
// Levels and words only: a picture or a sound stays on the device that took it.

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

object Near {
    data class Body(val organ: String, val parts: Map<String, String>, val at: Long)

    private const val FRESH_MS = 20 * 60_000L   // a body beats every quarter of an hour
    private val _bodies = MutableStateFlow<Map<String, Body>>(emptyMap())
    val bodies: StateFlow<Map<String, Body>> = _bodies

    // What this phone senses now; the app says it while it is open.
    @Volatile var senses: () -> Map<String, String> = { emptyMap() }

    // Lends the microphone for a moment: runs what it is given, or answers false where the ear is not free.
    @Volatile var lendEar: ((() -> Unit) -> Boolean)? = null

    fun frame(organ: String, version: Int): String =
        (listOf("sema-mesh", organ, "$version") + senses().map { (name, value) -> "$name=${value.replace(Regex("[|\\r\\n]"), " ")}" }).joinToString("|")

    fun heard(line: String, now: Long = System.currentTimeMillis()): Boolean {
        val said = line.split("|")
        if (said.size < 3 || said[0] != "sema-mesh" || said[1].isBlank()) return false
        val parts = said.drop(3).filter { "=" in it }.associate { it.substringBefore("=").trim() to it.substringAfter("=").trim() }
        synchronized(this) { _bodies.value = (_bodies.value.filterValues { now - it.at < FRESH_MS } + (said[1] to Body(said[1], parts, now))).entries.toList().takeLast(12).associate { it.key to it.value } }
        return true
    }

    fun now(now: Long = System.currentTimeMillis()): List<Body> = _bodies.value.values.filter { now - it.at < FRESH_MS }.sortedByDescending { it.at }
}
