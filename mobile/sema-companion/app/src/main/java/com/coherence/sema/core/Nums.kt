package com.coherence.sema.core

// NUMS on this phone: its program travels in the APK as libck.so and runs as a process of its own,
// so whatever happens to it cannot take the app along. Its programs are data. The app brings a
// first set as assets, and newer ones arrive by themselves (Pocket.kt). See nums/README.md.

import android.content.Context
import com.coherence.sema.BuildConfig
import java.io.File
import java.util.concurrent.TimeUnit

object Nums {
    // What NUMS answered: a number, or why there is none.
    data class Answer(val number: Long?, val why: String = "", val millis: Long = 0)

    // Pressure before and now in whole hPa, and whether the phone is on its cable:
    // phase * 100 + trend * 10 + cable.
    fun journey(context: Context, before: Int, now: Int, cable: Boolean): Answer =
        ask(context, "journey-phase.ck", journeyBytes(before, now, cable))

    fun journeyBytes(before: Int, now: Int, cable: Boolean): ByteArray {
        val b = before.coerceIn(0, 65535); val n = now.coerceIn(0, 65535)
        return byteArrayOf((b shr 8).toByte(), b.toByte(), (n shr 8).toByte(), n.toByte(), if (cable) 1 else 0)
    }

    // One question whose answer is known, so that "NUMS is here" is something seen on this phone.
    fun here(context: Context): Answer {
        val said = journey(context, 1006, 940, true)
        return if (said.number == null || said.number == 211L) said else Answer(null, "answered ${said.number} where 211 is right")
    }

    // Whole numbers of four bytes, the highest first; what is not read is all ones.
    fun readingBytes(readings: List<Int?>): ByteArray {
        val bytes = java.nio.ByteBuffer.allocate(readings.size * 4)
        for (n in readings) bytes.putInt(n?.coerceAtLeast(0) ?: -1)
        return bytes.array()
    }

    private fun ask(context: Context, recipe: String, given: ByteArray): Answer {
        val from = System.nanoTime()
        val (said, why) = try { run(context, tree(context), recipe, given) } catch (e: java.io.IOException) { null to "${e.message}" }
        val number = said?.let { number(it) }
        return Answer(number, if (number != null) "" else why.ifEmpty { "said ${said?.take(90)}" }, (System.nanoTime() - from) / 1_000_000)
    }

    // How each program did since the app began: how often it was asked and answered, how long the last answer took,
    // and why the last one that is missing did not come.
    data class Tally(val program: String, val asked: Int, val answered: Int, val millis: Long, val why: String)
    private val tallied = java.util.concurrent.ConcurrentHashMap<String, Tally>()
    fun tallies(): List<Tally> = tallied.values.sortedByDescending { it.asked }

    fun counted(before: Tally?, program: String, millis: Long, why: String?): Tally =
        Tally(program, (before?.asked ?: 0) + 1, (before?.answered ?: 0) + if (why == null) 1 else 0, millis, why ?: before?.why.orEmpty())

    // Runs one program of a tree: what it said, or why nothing came. One at a time; what takes seconds, as hearing
    // does, runs `beside` the others, so that no screen waits for it.
    // Proofs asked of programs that are not here yet do not count.
    fun run(context: Context, tree: File, program: String, given: ByteArray, count: Boolean = true, beside: Boolean = false): Pair<String?, String> =
        synchronized(if (beside) besides else this) {
            val from = System.nanoTime(); val said = start(context, tree, program, given, beside)
            if (!count) return said
            count(program.removePrefix("rooms/").removeSuffix(".ck"), (System.nanoTime() - from) / 1_000_000, if (said.first == null) said.second else null)
            return said
        }

    fun count(name: String, millis: Long, why: String?) { tallied.compute(name) { _, before -> counted(before, name, millis, why) } }

    private val besides = Any()

    private val clocks = java.util.concurrent.Executors.newSingleThreadScheduledExecutor { Thread(it, "nums-clock").apply { isDaemon = true } }

    private fun start(context: Context, tree: File, program: String, given: ByteArray, beside: Boolean): Pair<String?, String> = try {
        val mark = if (beside) "-beside" else ""; val seconds = if (beside) 15L else 5L
        val asked = File(context.cacheDir, "nums-asked$mark").apply { writeBytes(given) }
        val answer = File(context.cacheDir, "nums-said$mark")
        val process = ProcessBuilder(File(context.applicationInfo.nativeLibraryDir, "libck.so").path, "run", "$tree/$program")
            .directory(tree).redirectErrorStream(true).redirectInput(asked).redirectOutput(answer)
            .apply { environment().putAll(mapOf("CK_HOME" to tree.path, "CK_NO_BOOT" to "1", "CK_MEMORY_BYTES" to "67108864")) }
            .start()
        // Waiting with a limit looks only every 100 ms on Android, three times what most programs take: so wait
        // for the end itself, and let a clock beside it end what takes too long.
        val late = java.util.concurrent.atomic.AtomicBoolean()
        val clock = clocks.schedule({ late.set(true); process.destroyForcibly() }, seconds, TimeUnit.SECONDS)
        process.waitFor(); clock.cancel(false)
        if (late.get()) null to "no answer in $seconds seconds"
        else {
            val said = answer.readText().trim()
            if (process.exitValue() == 0) said to "" else null to "ended with ${process.exitValue()}: ${said.takeLast(90)}"
        }
    } catch (e: Exception) { null to "${e.javaClass.simpleName}: ${e.message}".take(120) } finally {
        // What is asked beside is a sound, and the answer its words: neither is kept.
        if (beside) for (name in listOf("nums-asked-beside", "nums-said-beside")) File(context.cacheDir, name).delete()
    }

    // The newest programs that are whole and made for this app: arrived ones, else those it brought.
    fun tree(context: Context): File {
        val own = laidOut(context)
        return Pocket.arrived(context, File(own, "needs").readText().trim())?.takeIf { version(it) > version(own) } ?: own
    }

    fun version(tree: File): Int = File(tree, "version").takeIf { it.exists() }?.readText()?.trim()?.toIntOrNull() ?: 0

    // Under the lock of run: the screen and a beat can both be the first to ask.
    @Synchronized
    private fun laidOut(context: Context): File {
        val root = File(context.filesDir, "nums"); val tree = File(root, "${BuildConfig.VERSION_CODE}")
        // By the moment this app was installed: a build of the same version may bring other programs.
        val ready = File(tree, "ready"); val since = "${context.packageManager.getPackageInfo(context.packageName, 0).lastUpdateTime}"
        if (ready.exists() && ready.readText() == since) return tree
        root.deleteRecursively()
        fun lay(name: String) {
            val inside = context.assets.list("nums$name").orEmpty()
            if (inside.isNotEmpty()) { File("$tree$name").mkdirs(); inside.forEach { lay("$name/$it") } }
            else context.assets.open("nums$name").use { from -> File("$tree$name").outputStream().use { from.copyTo(it) } }
        }
        lay("")
        ready.writeText(since)
        return tree
    }

    // Reads what NUMS prints: (#16 a b) is a list, [#2 hex] a text, [#4 hex] an int, ^n the n-th node printed before.
    fun read(said: String): Any? {
        val signs = Regex("""\(#16|\)|\[#(\d+) ?([0-9a-f]*)]|\^(\d+)|\S+""").findAll(said.removePrefix("node ")).iterator()
        val seen = ArrayList<Any?>()
        fun one(sign: MatchResult): Any? {
            if (sign.value == "(#16") {
                val list = ArrayList<Any?>(); seen.add(list)
                while (true) { val next = signs.next(); if (next.value == ")") return list; list.add(one(next)) }
            }
            if (sign.value.startsWith("^")) return seen[sign.groupValues[3].toInt()]
            val hex = sign.groupValues[2]
            val leaf: Any? = when (sign.groupValues[1]) {
                "2" -> String(hex.chunked(2).map { it.toInt(16).toByte() }.toByteArray())
                "4" -> number("node [#4 $hex]")
                else -> throw IllegalArgumentException(sign.value)
            }
            seen.add(leaf); return leaf
        }
        return try { if (signs.hasNext()) one(signs.next()) else null } catch (e: RuntimeException) { null }
    }

    // NUMS prints an int as its bytes in hex, the lowest first and the sign in the highest; none is 0.
    fun number(said: String): Long? {
        val hex = Regex("^node \\[#4 ?([0-9a-f]*)]$").find(said)?.groupValues?.get(1) ?: return null
        if (hex.length % 2 != 0 || hex.length > 16) return null
        val bytes = hex.chunked(2).map { it.toInt(16) }
        var n = if (bytes.isNotEmpty() && bytes.last() > 127) -1L else 0L
        for (b in bytes.reversed()) n = (n shl 8) or b.toLong()
        return n
    }
}
