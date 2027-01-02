package com.coherence.sema.core

// Text into another language on this phone's own GPU: the open model Hy-MT3-1.8B (Apache-2.0), run by the NUMS program
// `interpret` (nums/README.md). Its weights are fetched once, when someone asks for them. After that nothing is asked of a
// network, and no text is ever written down or sent: it goes to the program and comes back through pipes.
// The program takes some seconds to begin and 1.6 GB while it runs, so it stays for the next text and ends when none comes.

import android.app.ActivityManager
import android.content.Context
import android.net.ConnectivityManager
import java.io.DataInputStream
import java.io.EOFException
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URL
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

object Interpreting {
    data class Weights(val name: String, val digest: String)
    data class Said(val text: String, val millis: Long, val tokens: Int)

    private const val FROM = "https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF/resolve/main"
    const val SIZE = 1_348_432_160L
    private const val NEEDS = 1_700_000_000L   // what the running program holds
    private const val STAYS = 120L             // seconds without a text until it ends
    private const val ANSWERS = 60L            // seconds until a text without an answer is given up
    const val RECORD = 4096
    private const val MOST = 1500              // bytes of one text: more than 20 s of speech

    @Volatile var loading: Int? = null; private set   // how much of the weights has come, in percent
    @Volatile var why = ""; private set               // why they did not come, or why the last text stayed as it was
    @Volatile var did = 0; private set
    @Volatile var took: Long? = null; private set

    fun folder(context: Context) = File(context.noBackupFilesDir, "interpreting")
    private fun weights(context: Context): Weights? = try { weights(File(Nums.tree(context), "interpret/weights").readText()) } catch (e: IOException) { null }
    private fun file(context: Context): File? = weights(context)?.let { File(folder(context), "${it.name}.gguf") }
    fun here(context: Context): Boolean = file(context)?.exists() == true

    // Three texts in a row without an answer: this GPU cannot do it now, until the app begins again.
    @Volatile private var missed = 0
    val works: Boolean get() = missed < 3
    fun ready(context: Context): Boolean = works && here(context)

    // ── the program that stays ───────────────────────────────────────────

    private class Running(val process: Process, val tree: String) { val said = DataInputStream(process.inputStream.buffered()) }
    private var running: Running? = null
    private var ends: ScheduledFuture<*>? = null
    private val clocks = Executors.newScheduledThreadPool(2) { Thread(it, "interpret-clock").apply { isDaemon = true } }   // one may wait for an answer

    // A text in another language, or null where the program did not answer. One at a time; the first takes some seconds more.
    @Synchronized
    fun say(context: Context, text: String, from: String, to: String): Said? {
        val file = file(context)?.takeIf { it.exists() } ?: return null
        val given = asked(file.path, code(from), code(to), text) ?: return null.also { why = "the text is too long" }
        ends?.cancel(false)
        val tree = Nums.tree(context); val before = System.nanoTime(); val late = AtomicBoolean()
        if (running?.tree != tree.path) close()   // other programs have come
        val now = running ?: begin(context, tree)?.also { running = it } ?: return null
        val clock = clocks.schedule({ late.set(true); now.process.destroyForcibly() }, ANSWERS, TimeUnit.SECONDS)
        val (said, not) = try {
            now.process.outputStream.apply { write(given); flush() }
            read(now.said)
        } catch (e: IOException) { null to "${e.message}" } finally { clock.cancel(false) }
        Nums.count("interpret", (System.nanoTime() - before) / 1_000_000, if (said == null) not.ifEmpty { "no answer" } else null)
        if (said == null) {
            why = if (late.get()) "no answer in $ANSWERS seconds" else not; missed++; close()
            return null
        }
        why = ""; missed = 0; did++; took = said.millis
        ends = clocks.schedule({ rest() }, STAYS, TimeUnit.SECONDS)
        return said
    }

    private fun begin(context: Context, tree: File): Running? {
        val memory = ActivityManager.MemoryInfo().also { (context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager).getMemoryInfo(it) }
        // What is missing Android would take from other apps, and one of them may be playing music.
        if (!room(memory.availMem, memory.threshold)) { why = "not enough memory is free now: it needs 1.7 GB"; return null }
        return try {
            Running(ProcessBuilder(File(context.applicationInfo.nativeLibraryDir, "libck.so").path, "text", "$tree/interpret.ck")
                .directory(tree).redirectErrorStream(true)
                .apply { environment().putAll(mapOf("CK_HOME" to tree.path, "CK_NO_BOOT" to "1", "CK_MEMORY_BYTES" to "134217728")) }
                .start(), tree.path)
        } catch (e: IOException) { why = "${e.message}".take(120); missed++; null }
    }

    // The last text is long ago: what it holds goes back to the phone. One that is being answered is waited for.
    @Synchronized private fun rest() { if (ends?.isCancelled != true) close() }

    @Synchronized
    fun close() { running?.process?.destroyForcibly(); running = null }

    // ── the weights ──────────────────────────────────────────────────────

    private val fetching = AtomicBoolean()

    // Fetches the weights and keeps them only when their digest is the one named. What has come stays when the network goes,
    // and the next tap goes on from there.
    fun fetch(context: Context) {
        val weights = weights(context) ?: return; val whole = file(context) ?: return
        if (whole.exists() || !fetching.compareAndSet(false, true)) return
        val part = File(folder(context), "${weights.name}.part")
        try {
            why = ""; folder(context).mkdirs(); loading = (part.length() * 100 / SIZE).toInt()
            val net = context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
            if (net.isActiveNetworkMetered) { why = "1.35 GB wait for a network that does not count them, such as Wi-Fi"; return }
            if (context.noBackupFilesDir.usableSpace < SIZE - part.length() + 500_000_000L) { why = "there is no room: it needs 1.35 GB and some air"; return }
            if (part.length() < SIZE) come("$FROM/${weights.name}.gguf", part)
            if (part.length() != SIZE) { why = "${part.length() * 100 / SIZE} % have come: tap to go on"; return }
            if (part.inputStream().use(Hearing::digest) != weights.digest) { part.delete(); why = "what came is not ${weights.name}" }
            else if (!part.renameTo(whole)) why = "the weights could not be kept"
            else missed = 0
        } catch (e: IOException) { why = "${part.length() * 100 / SIZE} % have come, then: ${e.message}".take(120) } finally { loading = null; fetching.set(false) }
    }

    internal fun come(url: String, part: File) {
        val have = part.length(); var conn = open(url, have)
        if (conn.responseCode in 301..308) { val next = conn.getHeaderField("Location"); conn.disconnect(); conn = open(next, have) }
        try {
            val goesOn = goesOn(conn.responseCode, have) ?: throw IOException("the address answered ${conn.responseCode}")
            java.io.FileOutputStream(part, goesOn).use { to ->
                var all = if (goesOn) have else 0L; val some = ByteArray(262_144)
                while (true) {
                    val n = conn.inputStream.read(some); if (n < 0) break
                    all += n; if (all > SIZE) throw IOException("more came than there is")
                    to.write(some, 0, n); loading = (all * 100 / SIZE).toInt()
                }
            }
        } finally { conn.disconnect() }
    }

    private fun open(url: String, have: Long) = (URL(url).openConnection() as HttpURLConnection).apply {
        instanceFollowRedirects = false; connectTimeout = 15_000; readTimeout = 60_000
        setRequestProperty("Accept-Encoding", "identity")
        if (have > 0) setRequestProperty("Range", "bytes=$have-")
    }

    // ── read without a phone, so that it can be tested ───────────────────

    // Whether what comes is added to what is here (206) or is the whole from its beginning (200); null when nothing comes.
    fun goesOn(answer: Int, have: Long): Boolean? = when (answer) { 206 -> have > 0; 200 -> false; else -> null }

    fun room(free: Long, threshold: Long): Boolean = free - threshold > NEEDS

    fun weights(said: String): Weights? = said.trim().split(" ").takeIf { it.size == 2 && it[0].matches(Regex("[A-Za-z0-9._-]+")) && it[1].matches(Regex("[0-9a-f]{64}")) }
        ?.let { Weights(it[0], it[1]) }

    // The model names languages without their country; written in the older way, Chinese is a language of its own.
    fun code(language: String): String = if (language in setOf("zh-Hant", "zh-TW", "zh-HK")) "zh-TR" else language.substringBefore('-').let { if (it == "in") "id" else it }

    // Three short texts, each with its length before it, in 512 bytes: where the weights are, from which language, into
    // which. Then how many bytes the text has, and the text.
    fun asked(weights: String, from: String, to: String, text: String): ByteArray? {
        val body = text.toByteArray(); if (body.isEmpty() || body.size > MOST) return null
        val all = ByteBuffer.allocate(RECORD).order(ByteOrder.LITTLE_ENDIAN); val heads = listOf(weights, from, to).map { it.toByteArray() }
        require(heads.sumOf { it.size + 1 } <= 512 && heads.all { it.size < 250 })
        for (head in heads) { all.put(head.size.toByte()); all.put(head) }
        all.position(512); all.putInt(body.size); all.put(body)
        return all.array()
    }

    // SAID, how many bytes, milliseconds and tokens, and then the text. Anything else is why there is none.
    fun read(from: DataInputStream): Pair<Said?, String> {
        val head = ByteArray(16); val n = fill(from, head)
        if (n < 16 || String(head, 0, 4) != "SAID") return null to "said ${String(head, 0, n)}${String(ByteArray(200).let { it.copyOf(if (n < 16) 0 else fill(from, it)) })}".trim().take(160)
        val numbers = ByteBuffer.wrap(head).order(ByteOrder.LITTLE_ENDIAN); val size = numbers.getInt(4)
        if (size !in 0..24_000) return null to "an answer of $size bytes"
        val text = ByteArray(size); if (fill(from, text) < size) throw EOFException("the answer broke off")
        return Said(String(text).replace(Regex("\\s+"), " ").trim(), numbers.getInt(8).toLong(), numbers.getInt(12)) to ""
    }

    private fun fill(from: InputStream, to: ByteArray): Int { var n = 0; while (n < to.size) { val got = from.read(to, n, to.size - n); if (got < 0) break; n += got }; return n }
}
