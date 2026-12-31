package com.coherence.sema.core

// New NUMS programs, without a new app. Each beat looks at the release sema-pocket-latest. What it
// takes is signed with the key this app itself is signed with, is made for the ck this app carries,
// and answers its own proofs right on this phone. Until then the programs that are here stay.

import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.io.File
import java.security.PublicKey
import java.security.Signature
import java.security.cert.CertificateFactory
import java.util.zip.ZipInputStream

object Pocket {
    private const val RELEASE = "https://api.github.com/repos/seeker71/Coherence-Network/releases/tags/sema-pocket-latest"
    private const val MOST_BYTES = 16_000_000
    private val names = Regex("([a-z][a-z-]*/)?[a-z][a-z-]*(\\.ck)?")

    private fun root(context: Context) = File(context.filesDir, "pocket")
    private fun kept(context: Context) = context.getSharedPreferences("pocket", Context.MODE_PRIVATE)

    fun arrived(context: Context, needs: String): File? =
        File(root(context), "${kept(context).getInt("version", 0)}")
            .takeIf { File(it, "ready").exists() && File(it, "needs").readText().trim() == needs }

    // For the mesh: which programs are here, and why newer ones are not.
    fun said(context: Context): String =
        listOfNotNull("pocket ${Nums.version(Nums.tree(context))}", kept(context).getString("refused", null)).joinToString(" ")

    fun refused(context: Context): String? = kept(context).getString("refused", null)

    @Synchronized
    fun check(context: Context) {
        val release = JSONObject(SelfUpdate.fetch(RELEASE) ?: return)
        val version = Regex("version:\\s*(\\d+)").find(release.optString("body"))?.groupValues?.get(1)?.toIntOrNull() ?: return
        if (version <= Nums.version(Nums.tree(context))) {
            // Nothing newer is waiting, so nothing is refused either: a new app may have brought what the last one could not take.
            kept(context).edit().remove("refused").apply()
            return
        }
        val assets = release.optJSONArray("assets") ?: return
        fun asset(name: String): ByteArray? {
            val url = (0 until assets.length()).map { assets.getJSONObject(it) }.firstOrNull { it.optString("name") == name }
                ?.optString("browser_download_url") ?: return null
            val part = File(context.cacheDir, name)
            return try { if (SelfUpdate.download(url, part) && part.length() < MOST_BYTES) part.readBytes() else null } finally { part.delete() }
        }
        val zip = asset("pocket-$version.zip") ?: return
        val signature = asset("pocket-$version.zip.sig") ?: return
        // What is refused is tried again with the next beat: a full disk or a busy phone passes.
        val why = take(context, version, zip, signature)
        kept(context).edit().apply {
            if (why == null) putInt("version", version)
            putString("refused", why?.let { "refused $version: $it" })
        }.apply()
    }

    private fun take(context: Context, version: Int, zip: ByteArray, signature: ByteArray): String? = try {
        val tree = File(root(context), "$version")
        when {
            !signed(zip, signature, key(context)) -> "not signed with this app's key"
            else -> {
                val files = unpacked(zip)
                tree.deleteRecursively()
                for ((name, bytes) in files) File(tree, name).apply { parentFile?.mkdirs() }.writeBytes(bytes)
                val needs = context.assets.open("nums/needs").bufferedReader().use { it.readText().trim() }
                val wrong = when {
                    Nums.version(tree) != version -> "calls itself ${Nums.version(tree)}"
                    File(tree, "needs").readText().trim() != needs -> "needs a newer app"
                    else -> proofs(File(tree, "proofs").readText()).firstNotNullOfOrNull { (program, given, want) ->
                        val (said, why) = Nums.run(context, tree, program, given, count = false)
                        if (said != null && said.startsWith(want)) null else "$program said ${said?.take(60) ?: why}"
                    }
                }
                if (wrong == null) {
                    File(tree, "ready").createNewFile()
                    // The one before stays, for whoever is still reading it.
                    root(context).listFiles()?.filter { it != tree && it.name != "${kept(context).getInt("version", 0)}" }?.forEach { it.deleteRecursively() }
                } else tree.deleteRecursively()
                wrong
            }
        }
    } catch (e: Exception) { "${e.javaClass.simpleName}: ${e.message}".take(120) }

    fun signed(bytes: ByteArray, signature: ByteArray, key: PublicKey): Boolean = try {
        Signature.getInstance("SHA256withRSA").run { initVerify(key); update(bytes); verify(signature) }
    } catch (e: Exception) { false }

    // Only plain names, one folder deep, and no more than a phone can hold.
    fun unpacked(zip: ByteArray): Map<String, ByteArray> {
        val files = LinkedHashMap<String, ByteArray>(); var all = 0
        ZipInputStream(ByteArrayInputStream(zip)).use { from ->
            while (true) {
                val entry = from.nextEntry ?: break
                if (entry.isDirectory) continue
                require(names.matches(entry.name)) { "a file named ${entry.name}" }
                val to = java.io.ByteArrayOutputStream(); val some = ByteArray(65536)
                while (true) { val n = from.read(some); if (n < 0) break; all += n; require(all < MOST_BYTES) { "too large" }; to.write(some, 0, n) }
                files[entry.name] = to.toByteArray()
            }
        }
        require(listOf("ice/seed.ck", "form/print.ck", "version", "needs", "proofs").all { it in files }) { "not whole" }
        return files
    }

    // A line of proofs: the program, what it is given in hex, and how its answer begins.
    fun proofs(text: String): List<Triple<String, ByteArray, String>> = text.lines().filter { it.isNotBlank() }.map { line ->
        val (program, given, want) = line.split(" ", limit = 3)
        Triple(program, given.chunked(2).map { it.toInt(16).toByte() }.toByteArray(), want)
    }

    @Suppress("DEPRECATION")
    private fun key(context: Context): PublicKey {
        val pm = context.packageManager
        val signer = if (Build.VERSION.SDK_INT >= 28)
            pm.getPackageInfo(context.packageName, PackageManager.GET_SIGNING_CERTIFICATES).signingInfo!!.apkContentsSigners[0]
        else pm.getPackageInfo(context.packageName, PackageManager.GET_SIGNATURES).signatures!![0]
        return CertificateFactory.getInstance("X.509").generateCertificate(ByteArrayInputStream(signer.toByteArray())).publicKey
    }
}
