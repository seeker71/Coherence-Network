package com.coherence.sema.sense

// Talk: what was just said in the room, sentence by sentence, as this phone's own ear made it into words
// (voice/RoomEars.kt). The sentences stand on the shared map for ten minutes, then they are gone: here they are
// kept in no file, and the server is told none of them. A body near by may follow live (mesh/Meeting.kt).

import com.coherence.sema.mesh.Fact
import com.coherence.sema.mesh.World
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeoutOrNull

object Talk {
    const val LASTS = 10 * 60
    const val MOST = 40                       // of each body; the map has room for other things too
    private const val WIDE = 150              // a fact holds 160 letters
    data class Said(val n: Int, val text: String, val where: String, val at: Long)

    private val _said = MutableStateFlow<List<Said>>(emptyList())
    val said: StateFlow<List<Said>> = _said
    val last: Int get() = _said.value.lastOrNull()?.n ?: 0

    // A long sentence in pieces a fact can hold, parted between words.
    fun pieces(text: String): List<String> {
        val out = ArrayList<String>()
        for (word in World.letters(text).split(" ").filter { it.isNotEmpty() }.flatMap { it.chunked(WIDE) })
            if (out.isNotEmpty() && out.last().length + 1 + word.length <= WIDE) out[out.size - 1] += " $word" else out += word
        return out
    }

    @Synchronized fun hear(text: String, where: String, at: Long) {
        var n = last
        val new = pieces(text).map { Said(++n, it, where, at) }
        if (new.isNotEmpty()) _said.value = (_said.value + new).takeLast(MOST)
    }

    // The fortieth sentence after one takes its place, so that the map keeps as many of each body.
    fun fact(by: String, one: Said) = Fact(by, "said ${one.n % MOST}", one.text, one.where, one.at, LASTS)
    fun facts(by: String, now: Long): List<Fact> = _said.value.filter { now < it.at + LASTS }.map { fact(by, it) }

    // What was said after the sentence n; waits for it for as long as it is told.
    fun after(n: Int, millis: Long): List<Said> {
        runBlocking { withTimeoutOrNull(millis) { _said.first { all -> all.any { it.n > n } } } }
        return _said.value.filter { it.n > n }
    }
}
