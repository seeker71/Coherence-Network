package com.coherence.sema.sense

// Space: a room as small cubes that were seen, each with its colour, and what stands where in it. Lengths are
// metres; y is up; the way north is told as the degrees to add to a direction, clockwise from -z.

import java.io.ByteArrayOutputStream
import java.io.DataOutputStream
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.sin
import kotlin.math.sqrt

data class Spot(val x: Float, val y: Float, val z: Float) {
    fun to(o: Spot): Float = sqrt((x - o.x) * (x - o.x) + (y - o.y) * (y - o.y) + (z - o.z) * (z - o.z))
}
// Something in the room: a thing with how sure its name is, or a body with how well its place is known, in metres.
data class Stands(val kind: String, val name: String, val sure: Float, val at: Spot)

class Space(val at: Long, val place: String, val north: Float, val where: ShortArray, val colours: IntArray, val stands: List<Stands>) {
    val cells: Int get() = colours.size
    val floor: Float by lazy { floorOf(where) }
    val size: Triple<Float, Float, Float> by lazy { sizeOf(where, floor) }
    fun said(): String = size.let { (long, wide, high) -> "%.1f × %.1f m, %.1f m high".format(java.util.Locale.US, long, wide, high) }

    // Lines of text, an empty line, then nine bytes for each cube: x, y, z in cubes, red, green, blue. What the Mac
    // reads too (mac/space.py).
    fun bytes(): ByteArray {
        val out = ByteArrayOutputStream(); val data = DataOutputStream(out)
        fun clean(t: String) = t.replace(Regex("[|\\p{Cntrl}]"), " ")
        val (long, wide, high) = size
        val head = listOf("space|1|$at|${(CELL * 1000).toInt()}|$north|${clean(place)}|$long|$wide|$high|$floor") +
            stands.map { "${it.kind}|${clean(it.name)}|${it.sure}|${it.at.x}|${it.at.y}|${it.at.z}" } + "cells|$cells" + ""
        out.write(head.joinToString("\n", postfix = "\n").toByteArray())
        for (i in 0 until cells) {
            for (k in 0..2) data.writeShort(where[i * 3 + k].toInt())
            data.writeByte(colours[i] shr 16); data.writeByte(colours[i] shr 8); data.writeByte(colours[i])
        }
        return out.toByteArray()
    }

    companion object {
        const val CELL = 0.05f

        fun read(bytes: ByteArray): Space? = try {
            val data = java.io.DataInputStream(bytes.inputStream())
            fun line() = ByteArrayOutputStream().let { while (true) { val c = data.readUnsignedByte(); if (c == 10) break; it.write(c) }; it.toString("UTF-8") }
            val head = line().split("|"); require(head[0] == "space" && head[1] == "1")
            val stands = ArrayList<Stands>(); var cells = 0
            while (true) {
                val said = line(); if (said.isEmpty()) break
                val p = said.split("|")
                if (p[0] == "cells") cells = p[1].toInt() else stands.add(Stands(p[0], p[1], p[2].toFloat(), Spot(p[3].toFloat(), p[4].toFloat(), p[5].toFloat())))
            }
            require(cells in 0..SpaceMaker.MOST)
            val where = ShortArray(cells * 3); val colours = IntArray(cells)
            for (i in 0 until cells) {
                for (k in 0..2) where[i * 3 + k] = data.readShort()
                colours[i] = (data.readUnsignedByte() shl 16) or (data.readUnsignedByte() shl 8) or data.readUnsignedByte()
            }
            Space(head[2].toLong(), head[5], head[4].toFloat(), where, colours, stands)
        } catch (e: Exception) { null }

        // The floor is the fullest level in the lower half of what was seen.
        fun floorOf(where: ShortArray): Float {
            if (where.isEmpty()) return 0f
            val levels = HashMap<Int, Int>(); for (i in 1 until where.size step 3) levels.merge(where[i].toInt(), 1, Int::plus)
            val low = levels.keys.min(); val middle = (low + levels.keys.max()) / 2
            return levels.filterKeys { it <= middle }.maxByOrNull { it.value }!!.key * CELL
        }

        // Length, width and height of what was seen. The walls say how the room lies: the turn in which it takes the
        // least ground. A few cubes in a hundred on each side are left out, since some light comes through doors.
        fun sizeOf(where: ShortArray, floor: Float): Triple<Float, Float, Float> {
            val n = where.size / 3; if (n < 50) return Triple(0f, 0f, 0f)
            fun across(of: FloatArray): Float { of.sort(); return of[(n * 0.98f).toInt()] - of[(n * 0.02f).toInt()] + CELL }
            var best = Triple(0f, 0f, Float.MAX_VALUE)
            for (turn in 0 until 90 step 3) {
                val c = cos(turn * PI / 180).toFloat(); val s = sin(turn * PI / 180).toFloat()
                val a = across(FloatArray(n) { (where[it * 3] * c + where[it * 3 + 2] * s) * CELL })
                val b = across(FloatArray(n) { (where[it * 3 + 2] * c - where[it * 3] * s) * CELL })
                if (a * b < best.third) best = Triple(maxOf(a, b), minOf(a, b), a * b)
            }
            val high = FloatArray(n) { where[it * 3 + 1] * CELL }.also { it.sort() }[(n * 0.98f).toInt()] - floor
            return Triple(best.first, best.second, maxOf(high, 0f))
        }

        // Where a body stands that was so far from each of some spots: the place where the distances fit best, looked
        // for in ever finer steps between the floor and shoulder height. Then how far off they are on the middle.
        // Spots in one line leave two places open, so they have to lie apart in both directions.
        fun placeOf(heard: List<Pair<Spot, Float>>, floor: Float): Pair<Spot, Float>? {
            if (heard.size < 4) return null
            val mx = heard.map { it.first.x }.average().toFloat(); val mz = heard.map { it.first.z }.average().toFloat()
            var xx = 0f; var zz = 0f; var xz = 0f
            for ((s, _) in heard) { xx += (s.x - mx) * (s.x - mx); zz += (s.z - mz) * (s.z - mz); xz += (s.x - mx) * (s.z - mz) }
            val narrow = ((xx + zz) - sqrt((xx - zz) * (xx - zz) + 4 * xz * xz)) / 2 / heard.size
            if (sqrt(maxOf(narrow, 0f)) < 0.25f) return null
            fun off(p: Spot) = heard.sumOf { (s, far) -> abs(p.to(s) - far).toDouble() }     // not squared: one false echo then pulls little
            val reach = heard.maxOf { it.second }
            var step = maxOf(reach / 10, 0.1f); var best = Spot(mx, floor + 0.7f, mz); var around = 10
            while (step > 0.01f) {
                val from = best
                for (i in -around..around) for (j in -around..around) for (k in -3..3) {
                    val p = Spot(from.x + i * step, (from.y + k * step).coerceIn(floor, floor + 1.5f), from.z + j * step)
                    if (off(p) < off(best)) best = p
                }
                step /= 2.5f; around = 4
            }
            return best to heard.map { (s, far) -> abs(best.to(s) - far) }.sorted()[heard.size / 2]
        }
    }
}

// Gathers cubes while the eye walks. A cube stands once it was seen three times, so that a single false depth does not.
class SpaceMaker {
    private class Cell(var n: Int = 0, var r: Int = 0, var g: Int = 0, var b: Int = 0)
    private val seen = HashMap<Long, Cell>()
    private val named = ArrayList<Stands>()

    @Synchronized
    fun add(x: Float, y: Float, z: Float, colour: Int) {
        val i = floor(x / Space.CELL).toInt(); val j = floor(y / Space.CELL).toInt(); val k = floor(z / Space.CELL).toInt()
        if (abs(i) > 32_000 || abs(j) > 32_000 || abs(k) > 32_000) return
        val key = ((i + 32_768).toLong() shl 32) or ((j + 32_768).toLong() shl 16) or (k + 32_768).toLong()
        val cell = seen[key] ?: if (seen.size < 4 * MOST) Cell().also { seen[key] = it } else return
        if (cell.n >= 200) return
        cell.n++; cell.r += colour shr 16 and 255; cell.g += colour shr 8 and 255; cell.b += colour and 255
    }

    // The same name within a step and a half is the same thing, and stands where it was seen most surely.
    @Synchronized
    fun name(thing: Stands) {
        val near = named.indexOfFirst { it.name == thing.name && it.at.to(thing.at) < 1.2f }
        if (near < 0) named.add(thing) else if (named[near].sure < thing.sure) named[near] = thing
    }

    @Synchronized
    fun space(at: Long, place: String, north: Float, bodies: List<Stands>): Space {
        val standing = seen.entries.filter { it.value.n >= 3 }.let { if (it.size <= MOST) it else it.sortedByDescending { e -> e.value.n }.take(MOST) }
        val where = ShortArray(standing.size * 3)
        val colours = IntArray(standing.size) { n ->
            val (key, c) = standing[n]
            where[n * 3] = ((key shr 32) - 32_768).toInt().toShort(); where[n * 3 + 1] = ((key shr 16 and 0xffff) - 32_768).toInt().toShort()
            where[n * 3 + 2] = ((key and 0xffff) - 32_768).toInt().toShort()
            (c.r / c.n shl 16) or (c.g / c.n shl 8) or (c.b / c.n)
        }
        return Space(at, place, north, where, colours, named + bodies)
    }

    companion object { const val MOST = 100_000 }
}

// Looking at a space from outside: turned around its middle, tilted, from some way off.
class SpaceEye(space: Space, val turn: Float, val tilt: Float, val near: Float, val wide: Int, val high: Int) {
    private val mid: Spot; private val off: Float; private val lens = wide * 1.1f
    private val ct = cos(turn); private val st = sin(turn); private val cp = cos(tilt); private val sp = sin(tilt)
    // From above, the roof would hide the room.
    val top = if (tilt > 0.35f) space.floor + 2f else Float.MAX_VALUE
    init {
        val n = space.cells; val c = Space.CELL
        fun middle(k: Int) = if (n == 0) 0f else IntArray(n) { space.where[it * 3 + k].toInt() }.also { it.sort() }[n / 2] * c
        mid = Spot(middle(0), space.floor + 1f, middle(2))
        off = maxOf(2f, sqrt(space.size.first * space.size.first + space.size.second * space.size.second)) * 1.35f / near
    }

    // Where on the picture a spot is, and how far; null behind the eye.
    fun see(x: Float, y: Float, z: Float): FloatArray? {
        val dx = x - mid.x; val dy = y - mid.y; val dz = z - mid.z
        val a = dx * ct + dz * st; val b = dz * ct - dx * st
        val u = dy * cp - b * sp; val far = off - (b * cp + dy * sp)
        if (far < 0.2f) return null
        return floatArrayOf(wide / 2f + a / far * lens, high / 2f - u / far * lens, far)
    }

    fun draw(space: Space, ground: Int): IntArray {
        val picture = IntArray(wide * high) { ground }; val depth = FloatArray(wide * high) { Float.MAX_VALUE }
        val c = Space.CELL
        for (i in 0 until space.cells) {
            val y = (space.where[i * 3 + 1] + 0.5f) * c
            if (y > top) continue
            val at = see((space.where[i * 3] + 0.5f) * c, y, (space.where[i * 3 + 2] + 0.5f) * c) ?: continue
            val half = maxOf(1, (c / at[2] * lens * 0.6f).toInt()); val px = at[0].toInt(); val py = at[1].toInt()
            for (q in maxOf(0, py - half)..minOf(high - 1, py + half)) for (p in maxOf(0, px - half)..minOf(wide - 1, px + half))
                if (at[2] < depth[q * wide + p]) { depth[q * wide + p] = at[2]; picture[q * wide + p] = space.colours[i] or (0xff shl 24) }
        }
        return picture
    }
}
