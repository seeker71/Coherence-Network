package com.coherence.sema.sense

// Tunes: the pieces of music this body knows by their marks (Tune.kt). A piece is learned while a player here says
// what it plays; music nobody named is kept too, so that it is known when it comes again, and may be named then.
// Bodies give each other what they learned (mesh/Meeting.kt). Marks are kept, never the sound: it cannot be made from them.

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import java.io.File
import java.util.Base64

// `at`: when it was first heard, in seconds. Without a title it is a piece nobody named yet.
class Piece(val id: String, val title: String, val artist: String, val at: Long, val marks: Marks) {
    val named get() = title.isNotBlank()
    val said get() = if (artist.isBlank()) title else "$title — $artist"

    fun lines(): List<String> = listOf(listOf("tune", id, Tunes.clean(title), Tunes.clean(artist), "$at").joinToString("|")) +
        (0 until marks.size step 150).map { from ->
            val n = minOf(150, marks.size - from); val bytes = java.nio.ByteBuffer.allocate(n * 8)
            for (i in from until from + n) bytes.putInt(marks.what[i]).putInt(marks.at[i])
            "marks|" + Base64.getEncoder().encodeToString(bytes.array())
        } + "tune|end"
}

object Tunes {
    const val MOST = 150
    private const val MOST_MARKS = 60_000                 // about a quarter of an hour
    private val PART = Tune.windows(3.0)                  // a piece is learned in parts of three seconds, each once

    // How many marks fell in step, in the piece that fits best and in the next best one, and where in it the recording began.
    data class Match(val piece: Piece?, val best: Int, val second: Int, val from: Int)

    private val _known = MutableStateFlow<List<Piece>>(emptyList())
    val known: StateFlow<List<Piece>> = _known
    @Volatile private var kept: File? = null

    fun clean(word: String): String = word.replace(Regex("[|\\p{Cntrl}]"), " ").trim().take(120)
    private fun same(a: Piece, title: String, artist: String) = a.named && a.title.equals(title, true) && a.artist.equals(artist, true)

    fun read(lines: List<String>): Piece? = try {
        val head = lines.first().split("|")
        if (head.size != 5 || head[0] != "tune" || !head[1].matches(Regex("[a-z0-9-]{4,60}"))) null
        else {
            val bytes = lines.drop(1).filter { it.startsWith("marks|") }.map { Base64.getDecoder().decode(it.substring(6)) }
            val n = bytes.sumOf { it.size } / 8; val all = java.nio.ByteBuffer.allocate(bytes.sumOf { it.size }).also { b -> bytes.forEach(b::put); b.flip() }
            val what = IntArray(n); val at = IntArray(n)
            for (i in 0 until n) { what[i] = all.getInt(); at[i] = all.getInt() }
            if (n == 0 || n > MOST_MARKS) null else Piece(head[1], clean(head[2]), clean(head[3]), head[4].toLong(), Marks(what, at))
        }
    } catch (e: RuntimeException) { null }

    @Synchronized fun remember(from: File) {
        kept = from; from.mkdirs()
        _known.value = from.listFiles().orEmpty().filter { it.name.endsWith(".tune") }.mapNotNull { f -> runCatching { read(f.readLines()) }.getOrNull() }.sortedByDescending { it.at }
    }

    @Synchronized private fun put(piece: Piece, instead: List<Piece> = emptyList()) {
        // Where there is no room left, the oldest nobody named goes first.
        val all = _known.value.filter { old -> old.id != piece.id && instead.none { it.id == old.id } } + piece
        val stay = all.sortedWith(compareByDescending<Piece> { it.named }.thenByDescending { it.at }).take(MOST)
        val at = kept
        if (at != null) {
            if (piece in stay) runCatching { File(at, "${piece.id}.new").let { it.writeText(piece.lines().joinToString("\n")); it.renameTo(File(at, "${piece.id}.tune")) } }
            val ids = stay.mapTo(HashSet()) { it.id }
            _known.value.filter { it.id !in ids }.forEach { File(at, "${it.id}.tune").delete() }
        }
        _known.value = stay
    }

    // Marks that fall in step: the same shift between the piece and the recording, one window more or less.
    private fun inStep(piece: Piece, times: Map<Int, IntArray>): Pair<Int, Int> {
        val shifts = HashMap<Int, Int>()
        for (i in 0 until piece.marks.size) times[piece.marks.what[i]]?.forEach { shifts.merge(piece.marks.at[i] - it, 1, Int::plus) }
        var most = 0; var from = 0
        for ((shift, n) in shifts) { val both = n + (shifts[shift + 1] ?: 0); if (both > most || both == most && shift < from) { most = both; from = shift } }
        return most to from
    }

    // The next best one counts only where it has a name, and another name: a piece nobody named may be this very one.
    fun match(heard: Marks, among: List<Piece> = known.value): Match {
        val times = heard.what.indices.groupBy({ heard.what[it] }, { heard.at[it] }).mapValues { it.value.toIntArray() }
        val all = among.map { it to inStep(it, times) }.sortedByDescending { it.second.first }
        var found = all.firstOrNull() ?: return Match(null, 0, 0, 0)
        val named = all.firstOrNull { it.first.named }
        if (named != null && !found.first.named && named.second.first * 2 >= found.second.first) found = named
        val next = all.firstOrNull { it.first.named && it.first !== found.first && !(found.first.named && same(it.first, found.first.title, found.first.artist)) }
        return Match(found.first, found.second.first, next?.second?.first ?: 0, found.second.second)
    }

    // Adds the parts that were not there yet. `from` is where in the piece the recording began.
    @Synchronized fun learn(piece: Piece, heard: Marks, from: Int): Piece {
        val now = _known.value.firstOrNull { it.id == piece.id } ?: piece
        val there = now.marks.at.mapTo(HashSet()) { Math.floorDiv(it, PART) }
        val new = (0 until heard.size).filter { Math.floorDiv(heard.at[it] + from, PART) !in there }
        if (new.isEmpty() || now.marks.size + new.size > MOST_MARKS) return now.also { if (_known.value.none { k -> k.id == it.id }) put(it) }
        return Piece(now.id, now.title, now.artist, now.at, Marks(now.marks.what + new.map { heard.what[it] }, now.marks.at + new.map { heard.at[it] + from })).also { put(it) }
    }

    fun covers(piece: Piece, from: Int, to: Int): Boolean {
        val there = piece.marks.at.mapTo(HashSet()) { Math.floorDiv(it, PART) }
        val parts = Math.floorDiv(from, PART)..Math.floorDiv(to, PART)
        return parts.count { it in there } * 5 >= parts.count() * 4      // a silence inside a piece leaves no marks
    }

    fun titled(title: String, artist: String): Piece? = _known.value.firstOrNull { same(it, clean(title), clean(artist)) }

    fun new(at: Long, title: String = "", artist: String = ""): Piece =
        Piece("t-$at-${java.util.UUID.randomUUID().toString().take(6)}", clean(title), clean(artist), at, Marks(IntArray(0), IntArray(0)))

    // Gives a piece its name, and where a player knows better when its parts come, moves them by `later`.
    @Synchronized fun name(id: String, title: String, artist: String = "", later: Int = 0): Piece? {
        val piece = _known.value.firstOrNull { it.id == id } ?: return null
        if (clean(title).isBlank()) return piece
        return Piece(piece.id, clean(title), clean(artist), piece.at, Marks(piece.marks.what, IntArray(piece.marks.size) { piece.marks.at[it] + later })).also { put(it) }
    }

    // A piece another body learned. A name stands over none, and of two with one name the one that knows more stays.
    @Synchronized fun take(piece: Piece): Boolean {
        val old = _known.value.firstOrNull { it.id == piece.id } ?: if (piece.named) titled(piece.title, piece.artist) else null
        if (old == null) { put(piece); return piece in _known.value }
        val name = if (piece.named) piece else old; val more = if (piece.marks.size > old.marks.size) piece else old
        if (name === old && more === old) return false
        if (name.title == old.title && name.artist == old.artist && more === old) return false
        put(Piece(more.id, name.title, name.artist, minOf(piece.at, old.at), more.marks), instead = listOf(old))
        return true
    }
}
