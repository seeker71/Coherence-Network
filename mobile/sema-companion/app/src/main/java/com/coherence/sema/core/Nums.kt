package com.coherence.sema.core

// NUMS on this phone: its program travels in the APK as libck.so and runs as a process of its own,
// so whatever happens to it cannot take the app along. The seed and the recipes it reads are
// assets, laid out once for each version of the app. See nums/README.md.

import android.content.Context
import com.coherence.sema.BuildConfig
import java.io.File
import java.util.concurrent.TimeUnit

object Nums {
    // What NUMS answered: a number, or why there is none.
    data class Answer(val number: Long?, val why: String = "", val millis: Long = 0)

    private val files = listOf("ice/seed.ck", "form/print.ck", "journey-phase.ck")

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

    @Synchronized
    private fun ask(context: Context, recipe: String, given: ByteArray): Answer = try {
        val from = System.nanoTime()
        val tree = laidOut(context)
        val asked = File(tree, "asked").apply { writeBytes(given) }
        val process = ProcessBuilder(File(context.applicationInfo.nativeLibraryDir, "libck.so").path, "run", "$tree/$recipe")
            .directory(tree).redirectErrorStream(true).redirectInput(asked)
            .apply { environment().putAll(mapOf("CK_HOME" to tree.path, "CK_NO_BOOT" to "1", "CK_MEMORY_BYTES" to "67108864")) }
            .start()
        if (!process.waitFor(5, TimeUnit.SECONDS)) { process.destroyForcibly(); Answer(null, "no answer in 5 seconds") }
        else {
            val said = process.inputStream.bufferedReader().use { it.readText() }.trim()
            val number = number(said)
            val why = if (number != null) "" else "ended with ${process.exitValue()}: ${said.takeLast(90)}"
            Answer(number, why, (System.nanoTime() - from) / 1_000_000)
        }
    } catch (e: Exception) { Answer(null, "${e.javaClass.simpleName}: ${e.message}".take(120)) }

    private fun laidOut(context: Context): File {
        val root = File(context.filesDir, "nums"); val tree = File(root, "${BuildConfig.VERSION_CODE}")
        if (File(tree, "ready").exists()) return tree
        root.deleteRecursively()
        for (name in files) {
            val to = File(tree, name); to.parentFile?.mkdirs()
            context.assets.open("nums/$name").use { from -> to.outputStream().use { from.copyTo(it) } }
        }
        File(tree, "ck").createNewFile()   // stands for the program (nums/phone.h)
        File(tree, "ready").createNewFile()
        return tree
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

    fun journeyWords(read: Long): String =
        listOf("no known height", "on the ground", "climbing or descending", "at cruising height")[(read / 100).toInt().coerceIn(0, 3)] +
            listOf(", pressure steady", ", pressure falling", ", pressure rising")[(read / 10 % 10).toInt().coerceIn(0, 2)] +
            if (read % 10 == 1L) ", on the cable" else ""
}
