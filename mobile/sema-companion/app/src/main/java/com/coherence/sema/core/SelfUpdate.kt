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
import com.coherence.sema.BuildConfig
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

object SelfUpdate {
    private const val RELEASE_API =
        "https://api.github.com/repos/seeker71/Coherence-Network/releases/tags/sema-companion-latest"
    const val ACTION_INSTALL_STATUS = "com.coherence.sema.INSTALL_STATUS"
    private const val CHANNEL_ID = "sema-self-update"
    private const val NOTIF_ID = 72

    fun refused(context: Context): String? =
        context.getSharedPreferences("update", Context.MODE_PRIVATE).getString("refused", null)

    fun checkAndStage(context: Context) {
        val release = fetch(RELEASE_API) ?: return
        val json = JSONObject(release)
        val remoteCode = Regex("versionCode:\\s*(\\d+)").find(json.optString("body", ""))
            ?.groupValues?.get(1)?.toIntOrNull() ?: return
        if (remoteCode <= BuildConfig.VERSION_CODE) return

        val assets = json.optJSONArray("assets") ?: return
        // The release may hold several builds: only the one the version names is the update.
        val apkUrl = (0 until assets.length()).map { assets.getJSONObject(it) }
            .firstOrNull { it.optString("name") == "sema-companion-$remoteCode.apk" }
            ?.optString("browser_download_url")
        val url = apkUrl ?: return

        val dir = File(context.cacheDir, "updates").apply { mkdirs() }
        val apk = File(dir, "sema-companion-$remoteCode.apk")
        if (!apk.exists() || apk.length() == 0L) {
            if (!download(url, apk)) return
        }
        installSilently(context, apk, remoteCode)
    }

    private fun installSilently(context: Context, apk: File, versionCode: Int) {
        val installer = context.packageManager.packageInstaller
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
            session.commit(pending.intentSender)
        }
    }

    private fun fetch(url: String): String? = try {
        val conn = URL(url).openConnection() as HttpURLConnection
        conn.connectTimeout = 10_000; conn.readTimeout = 10_000
        conn.setRequestProperty("Accept", "application/vnd.github+json")
        conn.inputStream.bufferedReader().use { it.readText() }
    } catch (e: Exception) { null }

    private fun download(url: String, dest: File): Boolean = try {
        var conn = URL(url).openConnection() as HttpURLConnection
        conn.instanceFollowRedirects = true
        conn.connectTimeout = 15_000; conn.readTimeout = 60_000
        if (conn.responseCode in 301..308) {
            val next = conn.getHeaderField("Location"); conn.disconnect()
            conn = URL(next).openConnection() as HttpURLConnection
            conn.connectTimeout = 15_000; conn.readTimeout = 60_000
        }
        conn.inputStream.use { input -> dest.outputStream().use { input.copyTo(it) } }
        dest.length() > 0
    } catch (e: Exception) { dest.delete(); false }

    // How the install went.
    class InstallReceiver : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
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
            // STATUS_SUCCESS: silent install completed — nothing to say, the body renewed itself.
            // Anything else is a refusal, kept so that the next beat says it on the mesh.
            val refused = if (status == PackageInstaller.STATUS_SUCCESS || status == PackageInstaller.STATUS_PENDING_USER_ACTION) null
                else "update refused: ${intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: "status $status"}".take(160)
            context.getSharedPreferences("update", Context.MODE_PRIVATE).edit().putString("refused", refused).apply()
        }
    }
}
