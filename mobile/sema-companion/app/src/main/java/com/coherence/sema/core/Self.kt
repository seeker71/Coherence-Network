package com.coherence.sema.core

// What this body knows about itself: its memory, storage, warmth and traffic, what it holds and since when,
// how its programs did, what it compiled for its own GPU, and how it last ended. Read only while someone
// looks at the room `self`; a NUMS program says what is shown of it.

import android.app.ActivityManager
import android.app.ApplicationExitInfo
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.TrafficStats
import android.os.BatteryManager
import android.os.Build
import android.os.Debug
import android.os.PowerManager
import android.os.Process
import android.os.StatFs
import com.coherence.sema.BuildConfig
import com.coherence.sema.satsang.SatsangRecorder
import com.coherence.sema.sense.MovementKeeper
import com.coherence.sema.service.DoorWatch
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

object Self {
    data class Facts(
        val numbers: Map<String, Int?> = emptyMap(), val texts: Map<String, String> = emptyMap(),
        val lists: Map<String, List<Map<String, String>>> = emptyMap(),
    )

    // What the GPU was asked and how it went: the program `gpu` says all of it.
    data class Gpu(val name: String, val vulkan: String, val window: Int, val bytes: Int, val written: Int, val compiled: Int, val ran: Int, val right: Int, val of: Int)

    private val _seen = MutableStateFlow(Facts())
    val seen: StateFlow<Facts> = _seen

    private const val WALK_MS = 30_000L
    private var walked = 0L
    private var held: List<Map<String, String>> = emptyList()
    private var whole = 0L
    private var moves = 0L
    private var moved: Triple<Movement.Learned?, String, Long?> = Triple(null, "", null)
    private fun kept(context: Context) = context.getSharedPreferences("self", Context.MODE_PRIVATE)

    @Synchronized
    fun look(context: Context) {
        val now = android.os.SystemClock.elapsedRealtime()
        if (walked == 0L || now - walked > WALK_MS) { held = holds(context); whole = size(context.dataDir) + size(SatsangRecorder.dir(context)) + size(File(context.applicationInfo.sourceDir)); walked = now; remember(context) }
        val (learned, unlearned, noted) = moved
        val ear = Hearing.chosen(context)?.first; val hears = Hearing.ready(context)
        val gpu = kept(context).getString("gpu", null)?.let(::gpu)
        val memory = ActivityManager.MemoryInfo().also { (context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager).getMemoryInfo(it) }
        val disk = StatFs(context.filesDir.path)
        val battery = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        fun charge(name: String) = battery?.getIntExtra(name, -1)?.takeIf { it >= 0 }
        fun traffic(bytes: Long) = if (bytes < 0) null else (bytes / 1000).coerceAtMost(Int.MAX_VALUE.toLong()).toInt()
        fun mega(bytes: Long) = (bytes / 1_000_000).toInt()
        _seen.value = Facts(
            mapOf(
                "memory-free" to mega(memory.availMem), "memory-all" to mega(memory.totalMem), "memory-own" to (Debug.getPss() / 1000).toInt(),
                "storage-free" to mega(disk.availableBytes / 1000), "storage-all" to mega(disk.totalBytes / 1000), "storage-own" to mega(whole),
                "warmth" to charge(BatteryManager.EXTRA_TEMPERATURE), "battery" to charge(BatteryManager.EXTRA_LEVEL),
                "charging" to charge(BatteryManager.EXTRA_PLUGGED)?.let { if (it > 0) 1 else 0 },
                "slowed" to if (Build.VERSION.SDK_INT >= 29) (context.getSystemService(Context.POWER_SERVICE) as PowerManager).currentThermalStatus else null,
                "gpu-busy" to busy(try { File("/sys/class/kgsl/kgsl-3d0/gpu_busy_percentage").readText() } catch (e: java.io.IOException) { "" }),
                "worked" to (Process.getElapsedCpuTime() / 1000).toInt(),
                "received" to traffic(TrafficStats.getUidRxBytes(Process.myUid())), "sent" to traffic(TrafficStats.getUidTxBytes(Process.myUid())),
                "asked" to Nums.tallies().sumOf { it.asked }, "answered" to Nums.tallies().sumOf { it.answered },
                "gpu-window" to gpu?.window, "gpu-bytes" to gpu?.bytes, "gpu-written" to gpu?.written, "gpu-compiled" to gpu?.compiled,
                "gpu-ran" to gpu?.ran, "gpu-right" to gpu?.right, "gpu-of" to gpu?.of,
                "moves" to (moves / 8).toInt(), "moves-right" to learned?.right, "moves-same" to learned?.same, "moves-of" to learned?.of,
                "hears" to if (hears) Hearing.hears else null, "hear-long" to Hearing.long, "hear-took" to Hearing.took?.toInt(), "hear-loading" to Hearing.loading,
                "interprets" to if (Interpreting.ready(context)) Interpreting.did else null, "interpret-took" to Interpreting.took?.toInt(), "interpret-loading" to Interpreting.loading,
            ),
            mapOf(
                "memory-used" to share(memory.totalMem - memory.availMem, memory.totalMem), "storage-used" to share(disk.totalBytes - disk.availableBytes, disk.totalBytes),
                "gpu-name" to gpu?.name.orEmpty(), "vulkan" to gpu?.vulkan.orEmpty(), "gpu-at" to stamp(kept(context).getLong("gpu-at", 0)),
                "gpu-why" to kept(context).getString("gpu-why", null).orEmpty(),
                "move-kind" to learned?.kind.orEmpty(), "move-at" to stamp(noted ?: 0), "move-looks" to learned?.looks.orEmpty().joinToString(" and "),
                // Foretold only from a minute that is just over: from an older one it would tell the past.
                "move-next" to if (learned != null && noted != null && System.currentTimeMillis() - noted < 7 * 60_000L) learned.next else "",
                "move-sure" to learned?.let { "${it.sure / 10}" }.orEmpty(), "move-why" to unlearned, "move-waits" to MovementKeeper.waits,
                "hear-speaks" to if (hears && ear != null) Hearing.speaks(ear) else "", "hear-offer" to if (ear != null && !Hearing.here(context)) Hearing.speaks(ear) else "",
                "hear-why" to Hearing.why, "interpret-why" to Interpreting.why, "interpret-offer" to if (Interpreting.here(context)) "" else "1",
                "road" to road(context), "doors-said" to DoorWatch.kept(context).orEmpty().removePrefix("doors "),
                "waits" to listOfNotNull(SelfUpdate.refused(context), Pocket.refused(context)).joinToString("; "),
            ),
            mapOf(
                "holds" to held, "ended" to ended(context),
                "asks" to Nums.tallies().map { mapOf("program" to it.program, "asked" to "${it.asked}", "answered" to "${it.answered}", "took" to "${it.millis}",
                    "missed" to if (it.asked > it.answered) "${it.asked - it.answered}" else "", "why" to it.why) },
            ),
        )
    }

    // What it remembers of its movement, learned from anew when a minute was added.
    private fun remember(context: Context) {
        val kept = try { Movement.file(context).readBytes() } catch (e: java.io.IOException) { return }
        if (kept.size.toLong() == moves && moved.first != null) return
        val (learned, why) = Movement.learn(context, kept)
        moves = kept.size.toLong(); moved = Triple(learned, why, Movement.last(kept))
    }

    // Lets NUMS write a program for the GPU here, have it compiled and run, and count what came out right.
    // Once for each set of programs, and whenever someone asks.
    @Synchronized
    fun compile(context: Context, again: Boolean = false) {
        val tree = Nums.tree(context); val by = "${Nums.version(tree)} ${Build.FINGERPRINT}"
        if (!File(tree, "gpu.ck").exists() || (!again && kept(context).getString("gpu-by", null) == by)) return
        val (said, why) = Nums.run(context, tree, "gpu.ck", ByteArray(0))
        val gpu = said?.let(::gpu)
        kept(context).edit().putString("gpu-by", by).putLong("gpu-at", System.currentTimeMillis())
            .putString("gpu", if (gpu != null) said else null)
            .putString("gpu-why", if (gpu != null) null else why.ifEmpty { "said ${said?.take(90)}" }).apply()
    }

    // ── read without a phone, so that it can be tested ───────────────────

    fun gpu(said: String): Gpu? {
        val all = Nums.read(said) as? List<*> ?: return null
        if (all.size != 10 || all[0] != "gpu") return null
        val name = all[1] as? String ?: return null
        val n = all.drop(2).map { it as? Long ?: return null }
        fun micros(nanos: Long) = (nanos / 1000).toInt()
        return Gpu(name, "${n[0] shr 22}.${(n[0] shr 12) and 1023}.${n[0] and 4095}", (n[1] / 1_048_576).toInt(), n[2].toInt(), micros(n[3]), micros(n[4]), micros(n[5]), n[6].toInt(), n[7].toInt())
    }

    fun busy(said: String): Int? = Regex("^\\s*(\\d+)").find(said)?.groupValues?.get(1)?.toIntOrNull()
    fun share(part: Long, of: Long): String = if (of <= 0) "" else String.format(Locale.US, "%.2f", part.toDouble() / of)
    fun amount(bytes: Long): String = when {
        bytes < 1_000 -> "$bytes B"
        bytes < 1_000_000 -> "${bytes / 1_000} KB"
        bytes < 10_000_000 -> String.format(Locale.US, "%.1f MB", bytes / 1e6)
        bytes < 1_000_000_000 -> "${bytes / 1_000_000} MB"
        else -> String.format(Locale.US, "%.1f GB", bytes / 1e9)
    }
    fun size(of: File): Long = of.walkTopDown().filter { it.isFile }.sumOf { it.length() }
    fun stamp(at: Long): String = if (at <= 0) "" else SimpleDateFormat("d MMM · HH:mm", Locale.US).format(Date(at))

    private val ill = setOf("crashed", "stopped answering", "used too much")

    // Which endings are told, the newest first: the last two, and up to three that went ill, however many updates came since.
    fun telling(endings: List<String>): List<Int> =
        endings.indices.filter { it < 2 || (endings[it] in ill && endings.take(it).count { one -> one in ill } < 3) }

    // How Android says a run of this app ended, in words.
    fun ending(reason: Int): String = when (reason) {
        ApplicationExitInfo.REASON_CRASH, ApplicationExitInfo.REASON_CRASH_NATIVE, ApplicationExitInfo.REASON_INITIALIZATION_FAILURE -> "crashed"
        ApplicationExitInfo.REASON_ANR -> "stopped answering"
        ApplicationExitInfo.REASON_LOW_MEMORY -> "closed to free memory"
        ApplicationExitInfo.REASON_EXCESSIVE_RESOURCE_USAGE -> "used too much"
        ApplicationExitInfo.REASON_USER_REQUESTED, ApplicationExitInfo.REASON_USER_STOPPED -> "closed by hand"
        ApplicationExitInfo.REASON_EXIT_SELF -> "ended by itself"
        16 -> "updated"   // REASON_PACKAGE_UPDATED, named since Android 14
        else -> "closed by Android"
    }

    // ── what is held here ────────────────────────────────────────────────

    private fun holds(context: Context): List<Map<String, String>> {
        fun one(name: String, file: File, at: Long = file.lastModified(), note: String = "", since: String = "arrived") = size(file).takeIf { it > 0 }?.let {
            mapOf("name" to name, "size" to amount(it), "at" to "$since ${stamp(at)}", "note" to note, "bytes" to "$it")
        }
        val app = try { context.packageManager.getPackageInfo(context.packageName, 0).lastUpdateTime } catch (e: Exception) { 0L }
        val tree = Nums.tree(context)
        // An earlier version kept a list of what it had synced; where to is not written there.
        val list = context.getSharedPreferences("recording-sync", Context.MODE_PRIVATE).all.keys
        fun synced(name: String) = if (list.any { it.startsWith(name) }) "noted as synced by an earlier version" else ""
        return (listOf(
            one("this app, ${BuildConfig.VERSION_CODE}", File(context.applicationInfo.sourceDir), app),
            one("NUMS programs, ${Nums.version(tree)}", tree, File(tree, "ready").lastModified()),
            one("movement, minute by minute", File(context.filesDir, "movement.bin"), since = "last added to"),
            one("hearing, a model of its own", File(context.filesDir, "hearing")),
            one("translating, a model of its own", Interpreting.folder(context)),
            one("movement remembered", File(context.filesDir, "journeys.jsonl"), note = synced("journeys.jsonl"), since = "last added to"),
            one("recordings", SatsangRecorder.dir(context), note = synced("satsang-"), since = "last added to"),
        ) + File(context.noBackupFilesDir, "com.google.mlkit.translate.models").listFiles().orEmpty().map {
            one("Google translation, ${it.name.replace('_', '–')}", it)
        } + File(context.cacheDir, "updates").listFiles().orEmpty().map { one("an update, ${it.name.filter(Char::isDigit)}", it, note = "waits to be installed") })
            .filterNotNull().sortedByDescending { it.getValue("bytes").toLong() }
    }

    private fun ended(context: Context): List<Map<String, String>> {
        if (Build.VERSION.SDK_INT < 30) return emptyList()
        return (context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager).getHistoricalProcessExitReasons(null, 0, 0)
            .filter { it.processName == context.packageName }.distinctBy { it.pid }   // Android tells some endings twice
            .let { all -> telling(all.map { ending(it.reason) }).map { all[it] } }
            .map { mapOf("how" to ending(it.reason), "at" to stamp(it.timestamp), "ill" to if (ending(it.reason) in ill) "1" else "") }
    }

    private fun road(context: Context): String {
        val net = context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val can = net.getNetworkCapabilities(net.activeNetwork) ?: return ""
        return when {
            can.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> "Wi-Fi"
            can.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "mobile network"
            can.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> "cable"
            else -> "another road"
        }
    }
}
