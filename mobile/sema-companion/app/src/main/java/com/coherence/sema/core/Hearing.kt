package com.coherence.sema.core

// Speech into words on this phone's own GPU: the small open model TinyASR (Apache-2.0), run by the NUMS programs
// `hear-pack` and `hear` (nums/README.md). A language pack is fetched once, when someone asks for it. After that
// nothing is asked of a network, and no sound is ever written down or sent.

import android.content.Context
import java.io.File
import java.io.InputStream
import java.security.MessageDigest
import java.util.Locale
import java.util.concurrent.atomic.AtomicBoolean

object Hearing {
    data class Pack(val name: String, val digest: String, val languages: List<String>)
    data class Heard(val text: String, val millis: Long)

    const val RATE = 16_000
    const val LONGEST = RATE * 20            // the window of the model
    private const val FROM = "https://huggingface.co/TelegramMessenger/TinyASR/resolve/main/models"
    private const val LARGEST = 80_000_000L  // the packs hold 34 to 50 MB

    @Volatile var loading: Int? = null; private set   // how much of a pack has come, in percent
    @Volatile var why = ""; private set               // why there is none, or why the last sound gave no words
    @Volatile var hears = 0; private set
    @Volatile var took: Long? = null; private set
    @Volatile var long: Int? = null; private set

    private fun root(context: Context) = File(context.filesDir, "hearing")
    fun folder(context: Context, pack: Pack) = File(root(context), pack.name)

    // The pack this phone would hear with, and the name its language has there: one that is here already, else the first that speaks it.
    fun chosen(context: Context): Pair<Pack, String>? {
        val packs = try { packs(File(Nums.tree(context), "hear/packs").readText()) } catch (e: java.io.IOException) { return null }
        return choose(packs, Locale.getDefault()) { File(folder(context, it), "pack.tzf").exists() }
    }

    fun here(context: Context): Boolean = chosen(context)?.let { File(folder(context, it.first), "pack.tzf").exists() } == true

    // Three sounds in a row without an answer: this GPU cannot do it now, and Android's recogniser hears until the app begins again.
    @Volatile private var missed = 0
    val works: Boolean get() = missed < 3
    fun ready(context: Context): Boolean = works && here(context)
    // Why it makes no words now, for whoever looks; null when it does.
    fun without(context: Context): String? = when {
        !works -> "no words: this GPU does not answer"
        here(context) -> null
        chosen(context) == null -> "no words: there is no pack for this language yet"
        else -> "no words until its language pack is here: Self, “Fetch it”"
    }

    // The words of a sound, 16 bits, 16,000 a second, one ear, or null where the program did not answer.
    fun hear(context: Context, sound: ShortArray): Heard? {
        val (pack, language) = chosen(context) ?: return null
        val folder = folder(context, pack); val tree = Nums.tree(context)
        if (!planned(context, tree, folder)) { missed++; return null }
        val (said, not) = Nums.run(context, tree, "hear.ck", asked(folder.path, language, sound), beside = true)
        val heard = said?.let(::heard)
        long = sound.size * 10 / RATE; why = if (heard == null) not.ifEmpty { "said ${said?.take(90)}" } else ""
        missed = if (heard == null) missed + 1 else 0
        if (heard != null) { took = heard.millis; if (heard.text.isNotEmpty()) hears++ }
        return heard
    }

    // A pack as the GPU wants it: made by NUMS from the pack, again when other programs have come.
    @Synchronized
    private fun planned(context: Context, tree: File, folder: File): Boolean {
        val plan = File(folder, "plan.ck"); val by = File(folder, "plan-by"); val now = "${Nums.version(tree)} ${tree.name}"
        if (plan.exists() && by.exists() && by.readText() == now) return true
        val (said, not) = Nums.run(context, tree, "hear-pack.ck", File(folder, "pack.tzf").path.toByteArray(), beside = true)
        val bytes = said?.let(::records)
        if (bytes == null) { why = not.ifEmpty { "the pack was not read: ${said?.take(90)}" }; return false }
        by.delete(); plan.writeBytes(bytes); by.writeText(now)
        return true
    }

    private val fetching = AtomicBoolean()

    // Fetches the pack for this phone's language, keeps it only when its digest is the one named, and unpacks it.
    fun fetch(context: Context) {
        val (pack, _) = chosen(context) ?: return
        val folder = folder(context, pack); val whole = File(folder, "pack.tzf"); val part = File(folder, "pack.gz"); val open = File(folder, "pack.new")
        if (whole.exists() || !fetching.compareAndSet(false, true)) return
        try {
            loading = 0; why = ""; folder.mkdirs()
            var last = 0L
            if (!SelfUpdate.download("$FROM/${pack.name}.tzf.gz", part) { have, all -> if (all > 0 && have - last > all / 100) { last = have; loading = (have * 100 / all).toInt() } })
                why = "the pack did not arrive"
            else if (part.inputStream().use(::digest) != pack.digest) why = "what came is not the pack ${pack.name}"
            else {
                java.util.zip.GZIPInputStream(part.inputStream()).use { from -> open.outputStream().use { copy(from, it, LARGEST) } }
                if (!open.renameTo(whole)) why = "the pack could not be kept"
                else planned(context, Nums.tree(context), folder)
            }
        } catch (e: java.io.IOException) { why = "${e.message}".take(120) } finally {
            part.delete(); open.delete(); loading = null; fetching.set(false)
        }
    }

    // ── read without a phone, so that it can be tested ───────────────────

    fun packs(said: String): List<Pack> = (Nums.read(said) as? List<*>).orEmpty().mapNotNull { row ->
        val words = (row as? List<*>)?.map { it as? String ?: return@mapNotNull null } ?: return@mapNotNull null
        if (words.size < 3 || !words[0].matches(Regex("[a-z][a-z-]*")) || !words[1].matches(Regex("[0-9a-f]{64}"))) null
        else Pack(words[0], words[1], words.drop(2))
    }

    // The language with its country or its script where a pack names it so, else the language alone, else the first of its kind.
    fun choose(packs: List<Pack>, speaks: Locale, here: (Pack) -> Boolean): Pair<Pack, String>? {
        val script = speaks.script.ifEmpty { if (speaks.language == "zh") (if (speaks.country in setOf("TW", "HK", "MO")) "Hant" else "Hans") else "" }
        val language = if (speaks.language == "in") "id" else speaks.language   // Java's older name of Indonesian
        val named = listOf("$language-${speaks.country}", "$language-$script", language)
        for (all in listOf(packs.filter(here), packs)) {
            for (name in named) all.firstOrNull { name in it.languages }?.let { return it to name }
            all.firstOrNull { pack -> pack.languages.any { it.startsWith("$language-") } }?.let { return it to it.languages.first { name -> name.startsWith("$language-") } }
        }
        return null
    }

    // Two short texts, each with its length before it, in 512 bytes; then how many samples, three empty numbers, and the sound.
    fun asked(folder: String, language: String, sound: ShortArray): ByteArray {
        val samples = minOf(sound.size, LONGEST); val all = java.nio.ByteBuffer.allocate(512 + 16 + samples * 2).order(java.nio.ByteOrder.LITTLE_ENDIAN)
        val texts = listOf(folder, language).map { it.toByteArray() }
        require(texts.all { it.size < 250 })
        for (text in texts) { all.put(text.size.toByte()); all.put(text) }
        all.position(512); all.putInt(samples); all.position(528)
        all.asShortBuffer().put(sound, 0, samples)
        return all.array()
    }

    fun heard(said: String): Heard? {
        val all = Nums.read(said) as? List<*> ?: return null
        if (all.size != 7 || all[0] != "heard") return null
        val times = all.drop(4).map { it as? Long ?: return null }
        return Heard((all[1] as? String ?: return null).replace(Regex("\\s+"), " ").trim(), times.sum())
    }

    // Records as NUMS prints them: one leaf of bytes in hex.
    fun records(said: String): ByteArray? {
        val hex = Regex("^node \\[#1 ([0-9a-f]+)]$").find(said)?.groupValues?.get(1) ?: return null
        if (hex.length % 2 != 0 || !hex.startsWith("434b4e4f444553")) return null   // CKNODES
        return ByteArray(hex.length / 2) { (Character.digit(hex[it * 2], 16) * 16 + Character.digit(hex[it * 2 + 1], 16)).toByte() }
    }

    fun digest(from: InputStream): String {
        val sum = MessageDigest.getInstance("SHA-256"); val some = ByteArray(65_536)
        while (true) { val n = from.read(some); if (n < 0) break; sum.update(some, 0, n) }
        return sum.digest().joinToString("") { "%02x".format(it) }
    }

    fun copy(from: InputStream, to: java.io.OutputStream, most: Long) {
        val some = ByteArray(65_536); var all = 0L
        while (true) {
            val n = from.read(some); if (n < 0) return
            all += n; if (all > most) throw java.io.IOException("the pack is larger than any there is")
            to.write(some, 0, n)
        }
    }

    // The languages of a pack in words: "English, Russian".
    fun speaks(pack: Pack): String = pack.languages.map { Locale.forLanguageTag(it).getDisplayLanguage(Locale.US).ifEmpty { it } }.distinct().joinToString(", ")
}
