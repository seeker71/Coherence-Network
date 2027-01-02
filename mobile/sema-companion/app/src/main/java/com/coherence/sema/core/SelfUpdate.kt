package com.coherence.sema.core

// The app checks the rolling release (CI builds on every merge), downloads a newer APK and installs
// it over itself without asking. Android 12 and later allow that to an app that updates itself when
//   - it declares UPDATE_PACKAGES_WITHOUT_USER_ACTION and asks for USER_ACTION_NOT_REQUIRED,
//   - the new APK targets a recent Android: 34 is enough up to Android 16, Android 17 wants 35,
//   - the new APK is signed with the key of the installed one; CI signs with the key this phone has.
// Where Android asks all the same, the question is shown as a notification; a refusal goes on the
// mesh with the next beat.

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Build
import com.coherence.sema.Body
import com.coherence.sema.BuildConfig
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.util.Calendar

object SelfUpdate {
    private const val RELEASE_API =
        "https://api.github.com/repos/seeker71/Coherence-Network/releases/tags/sema-companion-latest"
    const val ACTION_INSTALL_STATUS = "com.coherence.sema.INSTALL_STATUS"
    private const val CHANNEL_ID = "sema-self-update"
    private const val NOTIF_ID = 72

    // Why a newer version is not here yet, for the mesh; null once it is.
    fun refused(context: Context): String? {
        val kept = context.getSharedPreferences("update", Context.MODE_PRIVATE)
        return waiting(kept.getString("refused", null), kept.getInt("version", 0), BuildConfig.VERSION_CODE)
    }

    // What keeps the newer version away, said with every beat until it is here.
    private fun say(context: Context, version: Int, said: String?) = context.getSharedPreferences("update", Context.MODE_PRIVATE)
        .edit().putString("refused", said).putInt("version", version).apply()

    // Android may hold an update without a word, as while Play Protect asks. What it holds is not handed over again for six hours.
    fun held(version: Int, handed: Int, known: Boolean, since: Long): Boolean = known && version == handed && since in 0..6 * 3_600_000L

    private fun withAndroid(context: Context, version: Int): Boolean {
        val kept = context.getSharedPreferences("update", Context.MODE_PRIVATE)
        val known = context.packageManager.packageInstaller.getSessionInfo(kept.getInt("session", 0)) != null
        return held(version, kept.getInt("handed", 0), known, System.currentTimeMillis() - kept.getLong("handed-at", 0))
    }

    fun waiting(said: String?, version: Int, here: Int): String? = said?.takeIf { version > here }

    // A new app closes the eye and the ear until someone opens it. So where they are open it waits for the night, three days at most.
    fun timely(senses: Boolean, hour: Int, waited: Long): Boolean = !senses || hour in 1..4 || waited > 3 * 86_400_000L

    // Whole when it has the size the release names. A download that stopped halfway is not.
    fun whole(file: File, size: Long): Boolean = file.exists() && file.length() > 0 && (size <= 0 || file.length() == size)

    // What is here already need not be kept as a file: the download of an installed version goes.
    fun tidy(dir: File, here: Int) {
        for (file in dir.listFiles().orEmpty())
            if ((Regex("^sema-companion-(\\d+)\\.apk(\\.part)?$").find(file.name)?.groupValues?.get(1)?.toIntOrNull() ?: continue) <= here) file.delete()
    }

    // One at a time: two beats can meet, and the second must not take the first one's half download.
    @Synchronized
    fun checkAndStage(context: Context) {
        tidy(File(context.cacheDir, "updates"), BuildConfig.VERSION_CODE)
        val release = fetch(RELEASE_API) ?: return
        val json = JSONObject(release)
        val remoteCode = Regex("versionCode:\\s*(\\d+)").find(json.optString("body", ""))
            ?.groupValues?.get(1)?.toIntOrNull() ?: return
        if (remoteCode <= BuildConfig.VERSION_CODE) return

        val assets = json.optJSONArray("assets") ?: return
        // The release may hold several builds: only the one the version names is the update.
        val asset = (0 until assets.length()).map { assets.getJSONObject(it) }
            .firstOrNull { it.optString("name") == "sema-companion-$remoteCode.apk" } ?: return
        val size = asset.optLong("size")

        val dir = File(context.cacheDir, "updates").apply { mkdirs() }
        val apk = File(dir, "sema-companion-$remoteCode.apk")
        dir.listFiles()?.filter { it != apk }?.forEach { it.delete() }
        if (!whole(apk, size)) {
            val part = File(dir, "${apk.name}.part")
            if (!download(asset.optString("browser_download_url"), part) || !whole(part, size)) return say(context, remoteCode, "update $remoteCode: the download broke off")
            apk.delete()
            if (!part.renameTo(apk)) return
        }
        if (withAndroid(context, remoteCode)) return   // and what was said of it stays said
        if (!timely(Body.senses(), Calendar.getInstance().get(Calendar.HOUR_OF_DAY), System.currentTimeMillis() - apk.lastModified())) return say(context, remoteCode, "update $remoteCode waits for the night, as eye or ear is open")
        try { installSilently(context, apk, remoteCode) }
        catch (e: Exception) {
            context.getSharedPreferences("update", Context.MODE_PRIVATE).edit().remove("handed").apply()   // so that the next beat tries again
            say(context, remoteCode, "update $remoteCode could not be handed over: $e".take(160))
        }
    }

    private fun installSilently(context: Context, apk: File, versionCode: Int) {
        val installer = context.packageManager.packageInstaller
        val kept = context.getSharedPreferences("update", Context.MODE_PRIVATE)
        // What was handed over before and never answered is taken back, and so is a half written one.
        for (old in installer.mySessions) try { installer.abandonSession(old.sessionId) } catch (e: Exception) { }
        val params = PackageInstaller.SessionParams(
            PackageInstaller.SessionParams.MODE_FULL_INSTALL
        ).apply {
            setAppPackageName(context.packageName)
            if (Build.VERSION.SDK_INT >= 31) {
                setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
            }
        }
        val sessionId = installer.createSession(params)
        installer.openSession(sessionId).use { session ->
            session.openWrite("sema", 0, apk.length()).use { out ->
                apk.inputStream().use { it.copyTo(out) }
                session.fsync(out)
            }
            val statusIntent = Intent(ACTION_INSTALL_STATUS)
                .setPackage(context.packageName)
                .putExtra("versionCode", versionCode)
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or
                (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0)
            val pending = PendingIntent.getBroadcast(context, sessionId, statusIntent, flags)
            // Said before, as the answer may come at once and a successful one ends this process.
            kept.edit().putInt("session", sessionId).putInt("handed", versionCode).putLong("handed-at", System.currentTimeMillis()).apply()
            say(context, versionCode, "update $versionCode is with Android, no answer yet")
            session.commit(pending.intentSender)
        }
    }

    internal fun fetch(url: String): String? = try {
        val conn = URL(url).openConnection() as HttpURLConnection
        conn.connectTimeout = 10_000; conn.readTimeout = 10_000
        conn.setRequestProperty("Accept", "application/vnd.github+json")
        conn.inputStream.bufferedReader().use { it.readText() }
    } catch (e: Exception) { null }

    internal fun download(url: String, dest: File, came: (Long, Long) -> Unit = { _, _ -> }): Boolean = try {
        var conn = URL(url).openConnection() as HttpURLConnection
        conn.instanceFollowRedirects = true
        conn.connectTimeout = 15_000; conn.readTimeout = 60_000
        if (conn.responseCode in 301..308) {
            val next = conn.getHeaderField("Location"); conn.disconnect()
            conn = URL(next).openConnection() as HttpURLConnection
            conn.connectTimeout = 15_000; conn.readTimeout = 60_000
        }
        val all = conn.contentLengthLong; var have = 0L; val some = ByteArray(65_536)
        conn.inputStream.use { input -> dest.outputStream().use { out ->
            while (true) { val n = input.read(some); if (n < 0) break; out.write(some, 0, n); have += n; came(have, all) }
        } }
        dest.length() > 0
    } catch (e: Exception) { dest.delete(); false }

    // How the install went.
    class InstallReceiver : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            // One that was taken back also answers, and would speak over the one that took its place.
            if (intent.getIntExtra(PackageInstaller.EXTRA_SESSION_ID, 0) != context.getSharedPreferences("update", Context.MODE_PRIVATE).getInt("session", 0)) return
            val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, -1)
            if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                val confirm = if (Build.VERSION.SDK_INT >= 33) {
                    intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
                } else {
                    @Suppress("DEPRECATION") intent.getParcelableExtra(Intent.EXTRA_INTENT)
                } ?: return
                confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
                nm.createNotificationChannel(
                    NotificationChannel(CHANNEL_ID, "Sema self-update", NotificationManager.IMPORTANCE_DEFAULT)
                        .apply { description = "Shown only when Android wants a tap for an update." }
                )
                val pending = PendingIntent.getActivity(
                    context, 0, confirm,
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
                )
                nm.notify(
                    NOTIF_ID,
                    Notification.Builder(context, CHANNEL_ID)
                        .setContentTitle("Sema has an update")
                        .setContentText("Android asks for your yes this time.")
                        .setSmallIcon(android.R.drawable.stat_sys_download_done)
                        .setContentIntent(pending)
                        .setAutoCancel(true)
                        .build()
                )
            }
            // Installed: nothing to say, the body renewed itself. Anything else the next beat says on the mesh.
            val said = when (status) {
                PackageInstaller.STATUS_SUCCESS -> null
                PackageInstaller.STATUS_PENDING_USER_ACTION -> "update waits for a tap"
                else -> "update refused: ${intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: "status $status"}".take(160)
            }
            say(context, intent.getIntExtra("versionCode", 0), said)
        }
    }
}
