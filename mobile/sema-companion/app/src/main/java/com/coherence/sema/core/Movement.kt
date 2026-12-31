package com.coherence.sema.core

// What this phone remembers of how it moved, and what NUMS learns from it (nums/foretell.words).
// A minute is eight bytes: which minute since 1970 (four bytes, the lowest first), how many readings in it were
// still, on foot and riding, and in how many of them steps were felt. No place is in it, and it stays on the phone.

import android.content.Context
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.TimeZone

object Movement {
    const val STILL = 0
    const val ON_FOOT = 1
    const val RIDING = 2
    private const val BYTES = 8
    private const val MOST = 10_000   // about a week; NUMS learns from them in a second

    data class Reading(val at: Long, val kind: Int, val steps: Boolean)
    data class Minute(val at: Int, val still: Int = 0, val foot: Int = 0, val riding: Int = 0, val steps: Int = 0) {
        fun and(kind: Int, felt: Boolean) = Minute(at, more(still, kind == STILL), more(foot, kind == ON_FOOT), more(riding, kind == RIDING), more(steps, felt))
        private fun more(n: Int, one: Boolean) = if (one) (n + 1).coerceAtMost(255) else n
    }
    // What NUMS said: how it was last, what comes most likely a minute later and how sure that is (of 1000), and how it did
    // on the newest quarter, which had no part in choosing the rule: right, right by saying that nothing changes, and of how many.
    data class Learned(val minutes: Int, val kind: String, val next: String, val sure: Int, val right: Int, val same: Int, val of: Int, val looks: List<String>)

    fun minute(at: Long): Int = (at / 60_000).toInt()

    // By speed, and by steps where a runner and a slow ride are equally fast.
    fun kind(kmh: Float, steps: Boolean): Int = if (kmh < 2f) STILL else if (kmh < (if (steps) 15f else 9f)) ON_FOOT else RIDING

    fun bytes(minutes: List<Minute>): ByteArray {
        val out = ByteBuffer.allocate(minutes.size * BYTES).order(ByteOrder.LITTLE_ENDIAN)
        for (m in minutes) { out.putInt(m.at); for (n in listOf(m.still, m.foot, m.riding, m.steps)) out.put(n.toByte()) }
        return out.array()
    }

    fun gather(readings: Sequence<Reading>): List<Minute> {
        val out = ArrayList<Minute>()
        for (r in readings) {
            val at = minute(r.at); val open = out.lastOrNull()?.takeIf { it.at == at }?.also { out.removeAt(out.lastIndex) } ?: Minute(at)
            out.add(open.and(r.kind, r.steps))
        }
        return out
    }

    // A row of journeys.jsonl, which an earlier version wrote. Its word for the kind called riding walking, so the kind is read
    // from the speed; and a row that came from the network has no speed that was measured.
    fun old(row: String): Reading? {
        fun part(name: String) = row.substringAfter("\"$name\":", "").takeWhile { it != ',' && it != '}' }.trim(' ', '"')
        if (part("provider") == "network") return null
        val at = part("ts").toLongOrNull() ?: return null
        val kmh = part("speed_kmh").toFloatOrNull() ?: return null
        val steps = part("gait") == "true"
        return Reading(at, kind(kmh, steps), steps)
    }

    // The newest minutes, told by the clock on the wall here, since the time of day is one of the things a rule may look at.
    fun given(kept: ByteArray, ahead: Int): ByteArray {
        val much = kept.size / BYTES; val from = (much - MOST).coerceAtLeast(0)
        val out = ByteBuffer.wrap(kept.copyOfRange(from * BYTES, much * BYTES)).order(ByteOrder.LITTLE_ENDIAN)
        for (k in 0 until much - from) out.putInt(k * BYTES, out.getInt(k * BYTES) + ahead)
        return out.array()
    }

    fun learned(said: String): Learned? {
        val all = Nums.read(said) as? List<*> ?: return null
        val best = all.getOrNull(2) as? List<*> ?: return null
        val did = best.getOrNull(1) as? List<*> ?: return null
        val odds = best.drop(2).map { (it as? Long)?.toInt() ?: return null }
        fun of(k: Int) = (did.getOrNull(k) as? Long)?.toInt()
        return Learned((all[0] as? Long)?.toInt() ?: return null, all.getOrNull(3) as? String ?: return null, all.getOrNull(4) as? String ?: return null,
            odds.maxOrNull() ?: return null, of(8) ?: return null, of(9) ?: return null, of(7) ?: return null, (all.getOrNull(5) as? List<*>).orEmpty().filterIsInstance<String>())
    }

    // ── on the phone ─────────────────────────────────────────────────────

    // The first time, what the earlier version noted is gathered into it; its own file stays as it is.
    @Synchronized
    fun file(context: Context): File {
        val kept = File(context.filesDir, "movement.bin")
        if (kept.exists()) return kept
        val rows = File(context.filesDir, "journeys.jsonl"); val made = File(context.filesDir, "movement.part")
        made.writeBytes(if (rows.exists()) rows.useLines { lines -> bytes(gather(lines.mapNotNull(::old))) } else ByteArray(0))
        made.renameTo(kept)
        return kept
    }

    @Synchronized
    fun keep(context: Context, minutes: List<Minute>) { if (minutes.isNotEmpty()) file(context).appendBytes(bytes(minutes)) }

    fun last(kept: ByteArray): Long? = (kept.size / BYTES).takeIf { it > 0 }?.let { ByteBuffer.wrap(kept).order(ByteOrder.LITTLE_ENDIAN).getInt((it - 1) * BYTES) * 60_000L }

    // Learned anew from all of it each time: the rule is no older than the readings.
    fun learn(context: Context, kept: ByteArray): Pair<Learned?, String> {
        val tree = Nums.tree(context)
        if (!File(tree, "foretell.ck").exists() || kept.size < 2 * BYTES) return null to ""
        val (said, why) = Nums.run(context, tree, "foretell.ck", given(kept, TimeZone.getDefault().getOffset(System.currentTimeMillis()) / 60_000))
        val learned = said?.let(::learned)
        return learned to if (learned != null) "" else why.ifEmpty { "said ${said?.take(90)}" }
    }
}

// When to listen and what to write down. While the phone lies still its motion sensor watches alone, and those minutes are
// known to be still; when it stirs, speed is read until nothing has moved for three minutes.
class Watch(private val write: (List<Movement.Minute>) -> Unit) {
    private var open: Movement.Minute? = null
    private var last = 0                 // the last minute that is written or open
    private var since: Int? = null       // from which minute on the motion sensor watches; none while speed is read
    private var movedAt = 0L
    private var moved = false
    private var vain = 0                 // how often in a row it stirred and went nowhere

    fun resting(): Boolean = since != null

    fun rests(at: Long) { if (since == null) since = Movement.minute(at) }

    // All whole minutes until now were still.
    fun stays(at: Long) {
        val now = Movement.minute(at); told(now)
        val from = maxOf(since ?: return, last + 1)
        if (from >= now) return
        close(); write((from until now).map { Movement.Minute(it, still = 1) }); last = now - 1
    }

    fun stirs(at: Long) {
        if (since == null) return
        stays(at); reading(at, Movement.STILL, false)   // until this moment it was
        since = null; movedAt = at; moved = false
    }

    fun reading(at: Long, kind: Int, steps: Boolean) {
        val now = Movement.minute(at); told(now)
        if (open?.at != now) close()
        open = (open ?: Movement.Minute(now)).and(kind, steps); last = now
        if (kind != Movement.STILL && since == null) { movedAt = at; moved = true; vain = 0 }
    }

    // Where the clock was set back it goes on from the new time, and does not wait for the old one to come again.
    private fun told(now: Int) {
        since = since?.coerceAtMost(now)
        if (now < last) { close(); last = now - 1 }
    }

    // Null while it goes on listening, else how long to leave the phone alone before the motion sensor watches again:
    // carried about a house it stirs often and goes nowhere, and looking for satellites there costs the most.
    fun enough(at: Long): Long? {
        if (at < movedAt) movedAt = at
        if (since != null || at - movedAt < 3 * 60_000L) return null
        if (moved) return 0
        vain++
        return minOf(5L shl (vain - 1).coerceAtMost(2), 20L) * 60_000L
    }

    fun close() { open?.let { write(listOf(it)) }; open = null }
}

// Steps, felt as an even beat of one to three a second. A motor shakes faster or unevenly.
class Steps {
    private var level = 9.81f
    private var above = false
    private val beats = ArrayDeque<Long>()

    fun feel(size: Float, nanos: Long) {
        level += (size - level) * 0.05f
        if (size - level < 0.3f) above = false
        else if (!above && size - level > 1.2f) { above = true; beats.addLast(nanos) }
        while (beats.isNotEmpty() && nanos - beats.first() > SPAN) beats.removeFirst()
    }

    fun felt(nanos: Long): Boolean {
        val now = beats.filter { nanos - it in 0..SPAN }
        if (now.size !in 6..15) return false
        val between = now.zipWithNext { a, b -> b - a }
        return between.max() < 2 * between.min()
    }

    private companion object { const val SPAN = 5_000_000_000L }
}
