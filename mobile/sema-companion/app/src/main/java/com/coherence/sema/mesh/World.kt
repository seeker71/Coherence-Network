package com.coherence.sema.mesh

// World: one map of what the bodies of this mesh sense, and every body holds a copy. A fact says what was
// sensed, where, when, by whom, and for how long it counts. When two bodies meet, each gives the other all it
// holds, so what one heard reaches a third it never met. Which facts still stand is one rule for all of them,
// a NUMS program (nums/world.words). The things a body recognized are facts like any other, "thing chair",
// and so are the sentences it heard, "said 7".

import com.coherence.sema.core.Nums
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import java.io.File

data class Fact(val by: String, val what: String, val value: String, val where: String, val at: Long, val lasts: Int) {
    fun line(): String = listOf("fact", by, what, value, where, "$at", "$lasts").joinToString("|") { World.clean(it) }
}

object World {
    private const val MOST = 300
    private const val TOLD_FOR = 20 * 60         // a body beats every quarter of an hour

    @Volatile var own: () -> List<Fact> = { emptyList() }                 // what this phone senses now
    @Volatile var stand: ((ByteArray) -> String?)? = null                 // asks nums/world.words
    @Volatile var kept: File? = null
    // Lends the microphone for a moment: runs what it is given, or answers false where the ear is not free.
    @Volatile var lendEar: ((() -> Unit) -> Boolean)? = null

    // Looks through both lenses now, while the senses are open.
    @Volatile var look: (() -> Unit)? = null

    private val _heard = MutableStateFlow<List<Fact>>(emptyList())        // what the others said
    val heard: StateFlow<List<Fact>> = _heard

    fun letters(text: String): String = text.replace(Regex("[|\\p{Cntrl}]"), " ").trim()
    fun clean(word: String): String = letters(word).take(160)
    fun seconds(): Long = System.currentTimeMillis() / 1000

    fun fact(line: String): Fact? {
        val said = line.split("|")
        if (said.size != 7 || said[0] != "fact") return null
        val at = said[5].toLongOrNull() ?: return null; val lasts = said[6].toIntOrNull() ?: return null
        if (said[1].isBlank() || said[2].isBlank() || at !in 1..0xffffffffL || lasts !in 1..30 * 86_400) return null
        return Fact(clean(said[1]), clean(said[2]), clean(said[3]), clean(said[4]), at, lasts)
    }

    // The first line of a meeting, "sema-mesh|organ|version|name=value|…", holds what its speaker senses now,
    // but for the things it saw and where they stand, the music and the words it heard: those keep when that was, and are told as facts.
    fun greets(what: String) = what != "music" && !what.startsWith("thing ") && !what.startsWith("said ") && !what.startsWith("stands ")
    fun greeting(organ: String, version: Int): String =
        (listOf("sema-mesh", organ, "$version") + own().filter { greets(it.what) }.map { "${clean(it.what)}=${clean(it.value)}" }).joinToString("|")
    fun greeted(line: String, now: Long = seconds()): List<Fact>? {
        val said = line.split("|")
        if (said.size < 3 || said[0] != "sema-mesh" || said[1].isBlank()) return null
        return said.drop(3).filter { "=" in it }.map { Fact(clean(said[1]), clean(it.substringBefore("=")), clean(it.substringAfter("=")), "", now, TOLD_FOR) }
    }

    // A body's line on the mesh of the server, where each channel is a word and what is said: "doors 9/9 open".
    fun ofOrgan(organ: String, name: String, dwelling: String, channels: List<String>, seen: String): List<Fact> {
        val at = try { java.time.OffsetDateTime.parse(seen).toEpochSecond() } catch (e: java.time.DateTimeException) { return emptyList() }
        return listOf(Fact(organ, "name", clean(name.ifBlank { organ }), clean(dwelling), at, 86_400)) +
            channels.filter { it.substringBefore(" ") in setOf("doors", "light", "motion", "sound") && " " in it }
                .map { Fact(organ, it.substringBefore(" "), clean(it.substringAfter(" ")), clean(dwelling), at, 40 * 60) }
    }

    // Now, then four numbers for each fact: who, what, when, for how long. The rule answers which rows stand.
    fun rows(facts: List<Fact>, now: Long): ByteArray {
        val names = HashMap<String, Int>(); fun number(name: String) = names.getOrPut(name) { names.size }
        val bytes = java.nio.ByteBuffer.allocate((facts.size + 1) * 16).putInt(now.toInt()).putInt(0).putInt(0).putInt(0)
        for (f in facts) bytes.putInt(number("by ${f.by}")).putInt(number("what ${f.what}")).putInt(f.at.toInt()).putInt(f.lasts)
        return bytes.array()
    }

    // Takes facts in. Where NUMS does not answer, the map stays as it was.
    @Synchronized
    fun take(me: String, facts: List<Fact>, now: Long = seconds()): Boolean {
        val known = _heard.value.toSet()
        if (facts.none { it.by != me && it !in known }) return true
        val all = (_heard.value + facts).filter { it.by != me }.distinct().sortedByDescending { it.at }.take(MOST)
        val said = stand?.invoke(rows(all, now))?.let { Nums.read(it) } as? List<*> ?: return false
        val next = said.mapNotNull { row -> (row as? Long)?.let { all.getOrNull(it.toInt() - 1) } }
        _heard.value = next
        kept?.let { runCatching { it.writeText(next.joinToString("\n") { f -> f.line() }) } }
        return true
    }

    fun remember(from: File) {
        kept = from
        if (_heard.value.isEmpty() && from.exists()) runCatching { _heard.value = from.readLines().mapNotNull(::fact) }
    }

    // How far ahead and to the right of its teller something stands, in metres.
    fun place(said: String): Pair<Float, Float> {
        fun far(more: String, less: String) = Regex("([0-9.]+) m ($more|$less)").find(said)?.let { (it.groupValues[1].toFloatOrNull() ?: 0f) * if (it.groupValues[2] == more) 1 else -1 } ?: 0f
        return far("ahead", "behind") to far("right", "left")
    }

    fun now(now: Long = seconds()): List<Fact> = own() + _heard.value.filter { now < it.at + it.lasts }
}
