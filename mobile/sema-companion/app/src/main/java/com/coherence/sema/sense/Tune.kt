package com.coherence.sema.sense

// Tune: what a recording holds of music. `marks` are what a piece is known again by: where the pitches of a piece
// stand out from what is around them, two such places and the time between them make one mark, a number that echo,
// noise and a small speaker leave mostly as it is (Wang, An industrial-strength audio search algorithm, 2003).
// `measures` are what nums/music.words judges whether it is music by. The same steps as mac/tune.swift; both are
// held against nums/tune-proof. The recording is looked through here and let go.

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.ln
import kotlin.math.log2
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt

// Marks and when each is, in windows of 32 ms.
class Marks(val what: IntArray, val at: IntArray) {
    val size get() = what.size
    override fun equals(other: Any?) = other is Marks && what.contentEquals(other.what) && at.contentEquals(other.at)
    override fun hashCode() = what.contentHashCode()
}

object Tune {
    const val RATE = 16_000
    const val HOP = 512
    private const val WIDE = 2_048          // a window of 128 ms
    private const val LOW = 8               // 60 Hz to 4 kHz, which small speakers and rooms leave in place
    private const val HIGH = 512

    private val window = FloatArray(WIDE) { (0.5 - 0.5 * cos(2 * PI * it / WIDE)).toFloat() }
    private val c = FloatArray(WIDE / 2) { cos(2 * PI * it / WIDE).toFloat() }
    private val s = FloatArray(WIDE / 2) { -sin(2 * PI * it / WIDE).toFloat() }
    private val turned = IntArray(WIDE).also { for (i in 1 until WIDE) it[i] = it[i shr 1] shr 1 or (i and 1) * WIDE / 2 }
    private val note = IntArray(HIGH + 1) { f -> if (f == 0) 0 else ((69 + 12 * log2(f.toDouble() * RATE / WIDE / 440)).roundToInt() + 120) % 12 }

    fun windows(seconds: Double): Int = (seconds * RATE / HOP).roundToInt()

    // The strength of each pitch band over time, after the recording was brought to one loudness, so that near and
    // far, loud and soft are judged alike.
    fun strengths(heard: ShortArray): Array<FloatArray> {
        if (heard.size < WIDE) return emptyArray()
        var power = 0.0; for (v in heard) power += v.toDouble() * v
        val by = (3_277 / max(1.0, sqrt(power / heard.size))).toFloat()
        val re = FloatArray(WIDE); val im = FloatArray(WIDE)
        return Array((heard.size - WIDE) / HOP + 1) { n ->
            for (i in 0 until WIDE) { re[turned[i]] = heard[n * HOP + i] * by * window[i]; im[i] = 0f }
            var half = 1
            while (half < WIDE) {
                val step = WIDE / (2 * half)
                for (a in 0 until WIDE step 2 * half) for (k in 0 until half) {
                    val i = a + k; val j = i + half; val cr = c[k * step]; val ci = s[k * step]
                    val tr = re[j] * cr - im[j] * ci; val ti = re[j] * ci + im[j] * cr
                    re[j] = re[i] - tr; im[j] = im[i] - ti; re[i] += tr; im[i] += ti
                }
                half *= 2
            }
            FloatArray(HIGH + 1) { f -> ln(1 + sqrt(re[f] * re[f] + im[f] * im[f])) }
        }
    }

    private fun average(row: FloatArray): Float { var sum = 0f; for (f in LOW until HIGH) sum += row[f]; return sum / (HIGH - LOW) }

    private class Top(val t: Int, val f: Int, val high: Float)

    // Higher than all within 10 bands and 6 windows; of each second the 20 highest.
    private fun summits(s: Array<FloatArray>): List<Top> {
        fun top(t: Int, f: Int): Boolean {
            val v = s[t][f]
            for (u in max(0, t - 6)..min(s.size - 1, t + 6)) for (g in max(LOW, f - 10)..min(HIGH - 1, f + 10)) {
                val w = s[u][g]
                if (w > v || w == v && (u < t || u == t && g < f)) return false
            }
            return true
        }
        val order = compareBy<Top>({ it.t }, { it.f })
        return s.indices.step(31).flatMap { block ->
            val here = ArrayList<Top>()
            for (t in block until min(block + 31, s.size)) {
                val mean = average(s[t])
                for (f in LOW until HIGH) if (s[t][f] > mean + 1 && top(t, f)) here.add(Top(t, f, s[t][f]))
            }
            here.sortedWith(compareByDescending<Top> { it.high }.then(order)).take(20).sortedWith(order)
        }
    }

    // 9 bits, 9 bits, 6 bits. Each summit goes with the next four.
    fun marks(s: Array<FloatArray>): Marks {
        val tops = summits(s); val what = ArrayList<Int>(); val at = ArrayList<Int>()
        for (i in tops.indices) {
            var with = 0
            for (j in i + 1 until tops.size) {
                val dt = tops[j].t - tops[i].t
                if (dt > 63 || with == 4) break
                if (dt < 2 || abs(tops[j].f - tops[i].f) > 128) continue
                what.add(tops[i].f shl 15 or (tops[j].f shl 6) or dt); at.add(tops[i].t); with++
            }
        }
        return Marks(what.toIntArray(), at.toIntArray())
    }

    // Nine whole numbers. In thousandths: how much of the sound holds its pitch for a fifth of a second; how regular its
    // beats are; (beats in ten minutes;) how rough each window is over the pitches; how far its summits stand out; how the
    // twelve pitches change from half a second to the next, and to the fourth after; how the whole rises and falls; and
    // the share of the strongest pitch.
    fun measures(s: Array<FloatArray>): IntArray {
        if (s.size <= 100) return IntArray(9)
        var held = 0f; var all = 0f; var tonal = 0f; var sharp = 0f; var jump = 0f
        val pitch = FloatArray(12); var here = FloatArray(12); val halves = ArrayList<FloatArray>()
        fun ridge(t: Int, f: Int) = s[t][f] > s[t][f - 1] && s[t][f] >= s[t][f + 1]
        fun lasts(t: Int, f: Int, way: Int): Boolean {
            for (k in 1..6) { val u = t + way * k; if (u < 0 || u >= s.size || !ridge(u, f) && !ridge(u, f - 1) && !ridge(u, f + 1)) return false }
            return true
        }
        val tops = FloatArray(128)
        for (t in s.indices) {
            val mean = average(s[t]); var near = 0f; var rough = 0f; var n = 0
            if (t > 0) jump += abs(mean - average(s[t - 1]))
            for (f in 0 until 33) near += s[t][f]
            for (f in 16 until HIGH - 16) {
                if (f > 16) near += s[t][f + 16] - s[t][f - 17]
                val over = s[t][f] - near / 33; rough += over * over
                if (f >= 256 || !ridge(t, f)) continue
                tops[n++] = over
                if (over > 1.5f) here[note[f]] += over
                val v = s[t][f] - mean
                if (v > 1.5f) { all += v; if (lasts(t, f, -1) || lasts(t, f, 1)) { held += v; pitch[note[f]] += v } }
            }
            tonal += sqrt(rough / (HIGH - 32))
            tops.sort(0, n); for (k in max(0, n - 6) until n) sharp += tops[k] / 6
            if (t % 16 == 15) { val sum = here.sum() + 1e-9f; halves.add(FloatArray(12) { here[it] / sum }); here = FloatArray(12) }
        }
        fun change(apart: Int): Float {
            var sum = 0f; for (i in apart until halves.size) for (k in 0 until 12) sum += abs(halves[i][k] - halves[i - apart][k])
            return sum / (halves.size - apart)
        }
        val raw = FloatArray(s.size - 1) { t -> var sum = 0f; for (f in LOW until HIGH) sum += max(0f, s[t + 1][f] - s[t][f]); sum }
        val rise = FloatArray(raw.size) { i ->
            val from = max(0, i - 15); val to = min(raw.size - 1, i + 15); var sum = 0f
            for (k in from..to) sum += raw[k]
            raw[i] - sum / (to - from + 1)
        }
        var power = 1e-9f; for (r in rise) power += r * r
        fun again(lag: Int): Float {
            if (lag >= rise.size) return 0f
            var sum = 0f; for (i in 0 until rise.size - lag) sum += rise[i] * rise[i + lag]
            return sum / power * rise.size / (rise.size - lag)
        }
        // 60 to 180 beats a minute: the beat that also fits two and four times over, and finer by where the fourth falls.
        var beat = 10; var fit = -9f
        for (lag in 10..32) { val fits = (again(lag) + again(2 * lag) + again(4 * lag)) / 3; if (fits > fit) { beat = lag; fit = fits } }
        var fourth = 4 * beat - 3
        for (lag in 4 * beat - 3..4 * beat + 3) if (again(lag) > again(fourth)) fourth = lag
        fun thousandths(x: Float) = (1000 * x).roundToInt()
        return intArrayOf(thousandths(held / max(all, 1e-9f)), thousandths(max(0f, fit)), (600.0 * 4 * RATE / HOP / fourth).roundToInt(),
            thousandths(tonal / s.size), thousandths(sharp / s.size), thousandths(change(1)), thousandths(change(4)), thousandths(jump / s.size),
            thousandths(pitch.max() / (pitch.sum() + 1e-9f)))
    }
}
