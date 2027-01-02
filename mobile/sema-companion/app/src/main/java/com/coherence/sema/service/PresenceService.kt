package com.coherence.sema.service

// The standing presence: an always-on foreground service so the phone is NEVER off the mesh
// while it has ANY network (wifi or cellular). The foreground state keeps the process alive and
// out of App Standby; it re-announces the instant the network stirs. Ways it stays present:
//   1. a heartbeat+announce loop every ~5 min (keeps the organ listed, with its name);
//   2. a default-network callback that re-announces the INSTANT a network becomes available
//      (wifi joins, cellular takes over, a hotspot appears) — the "reconnect when networks
//      come available" Urs asked for;
//   3. a screen-on healer — re-announce the moment the steward wakes the phone;
//   4. START_STICKY + start-on-boot, so it revives after kills and restarts.
// The honest seam: a foreground service is exempt from App Standby, NOT from DEEP Doze
// (stationary + unplugged overnight). There the CPU is suspended — this loop's postDelayed
// never ticks — and background network is cut device-wide. So deep Doze is carried by a
// separate allow-while-idle alarm + the battery-optimization whitelist (see PresencePulse),
// armed here on start. Foreground handles awake/charging/network-change; the alarm handles the
// dark, stationary night. It keeps the body awake too: its line to the bodies near by and its senses (Body).
// The server is told levels and presence, never words; no sound leaves the phone at all.

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.ConnectivityManager
import android.net.Network
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.content.pm.ServiceInfo
import android.util.Log
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import com.coherence.sema.BuildConfig
import com.coherence.sema.core.DeviceIdentity
import com.coherence.sema.data.MeshClient

class PresenceService : Service() {

    private var worker: HandlerThread? = null
    private var handler: Handler? = null
    private var cm: ConnectivityManager? = null
    private var netCb: ConnectivityManager.NetworkCallback? = null
    private var screenReceiver: BroadcastReceiver? = null
    private var movement: com.coherence.sema.sense.MovementKeeper? = null
    private val intervalMs = 5 * 60_000L
    @Volatile private var lastBeatAt = 0L

    // Announce (name + presence) then heartbeat. Announce every beat is cheap and keeps the
    // organ named and un-aged; if the network is down it fails quietly and the next network
    // callback re-fires it the moment connectivity returns.
    private fun present(reason: String) {
        val ctx = this
        val organ = DeviceIdentity.organId(ctx)
        try {
            MeshClient.announce(
                organId = organ,
                displayName = DeviceIdentity.displayName(ctx),
                dwelling = "Hati Suci",
                capabilities = listOf("presence", "sense", "self-update", "watch-doors"),
                lanes = listOf("wifi", "cellular"),
                stewardLabel = "urs",
            )
            MeshClient.heartbeat(organ, listening = true, activeChannels = listOfNotNull("presence", DoorWatch.said(ctx), com.coherence.sema.sense.RoomLight.said(), com.coherence.sema.core.SelfUpdate.refused(ctx)))
            lastBeatAt = System.currentTimeMillis()
            android.util.Log.i("sema-presence", "present ($reason) organ=$organ")
        } catch (e: Exception) {
            android.util.Log.i("sema-presence", "present ($reason) FAILED — will retry on next network/beat")
        }
    }

    private val beat = object : Runnable {
        override fun run() {
            movement?.beat()
            present("beat")
            handler?.postDelayed(this, intervalMs)
        }
    }

    // The eye: one still every ~45s, alternating front (the person) and back (the room), written
    // to the files dir the Mac puller collects. Energy-light and gated on the CAMERA grant — if
    // ungranted, this is a no-op that keeps trying cheaply. The foreground notification + the
    // system camera indicator make the seeing visible.
    private val cameraIntervalMs = 45_000L
    @Volatile private var eyeFront = true
    private val eye = object : Runnable {
        override fun run() {
            try {
                if (com.coherence.sema.sense.CameraEye.granted(this@PresenceService)) {
                    com.coherence.sema.sense.CameraEye.captureOnce(this@PresenceService, eyeFront)
                    eyeFront = !eyeFront
                    com.coherence.sema.sense.CameraEye.prune(this@PresenceService)
                }
            } catch (_: Exception) {}
            handler?.postDelayed(this, cameraIntervalMs)
        }
    }

    override fun onCreate() {
        super.onCreate()
        if (!stand()) return
        worker = HandlerThread("sema-presence").also { it.start() }
        handler = Handler(worker!!.looper)
        movement = com.coherence.sema.sense.MovementKeeper(this, handler!!)

        // Re-announce the instant a network becomes available or changes.
        cm = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        netCb = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                // debounce: skip if we just presented in the last few seconds
                if (System.currentTimeMillis() - lastBeatAt > 4_000L) handler?.post { present("network-available") }
            }
        }
        try { cm?.registerDefaultNetworkCallback(netCb!!) } catch (e: Exception) {}

        // Screen-on healer: the instant the steward wakes the phone, re-announce — a beat
        // missed in deep Doze heals the moment the phone is picked up.
        screenReceiver = object : BroadcastReceiver() {
            override fun onReceive(c: Context, i: Intent) {
                if (System.currentTimeMillis() - lastBeatAt > 4_000L) handler?.post { present("screen-on") }
            }
        }
        ContextCompat.registerReceiver(
            this, screenReceiver, IntentFilter(Intent.ACTION_SCREEN_ON),
            ContextCompat.RECEIVER_NOT_EXPORTED,
        )
    }

    // Android grants the camera, the microphone and the location only while the app is on screen; after an update or a
    // restart it refuses them with a SecurityException. Presence needs neither, so it stands without, and
    // each return to the screen (MainActivity) gives them back.
    private fun stand(): Boolean {
        val eye = if (com.coherence.sema.sense.CameraEye.granted(this)) ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA else 0
        val speed = if (com.coherence.sema.sense.MovementKeeper.allowed(this)) ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION else 0
        val ear = if (com.coherence.sema.Body.senseField.mayHear()) ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE else 0
        val data = ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
        for (types in setOf(data or eye or ear or speed, data or speed, data or eye or ear, data)) {
            try {
                ServiceCompat.startForeground(this, NOTIF_ID, notification(closed = (eye or ear) != 0 && (types and (eye or ear)) == 0), types)
                com.coherence.sema.Body.wake(); com.coherence.sema.Body.lent(toService = types and ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE != 0, eye = types and ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA != 0)
                return true
            } catch (e: Exception) { Log.w("sema-presence", "may not stand with types $types: $e") }
        }
        stopSelf()   // the worker and the Doze alarm carry presence until the app is opened
        return false
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // Armed first: the alarm carries presence where the service may not stand.
        PresencePulse.scheduleNextBeat(this)
        if (!stand()) return START_NOT_STICKY
        handler?.removeCallbacks(beat)
        handler?.post(beat)
        handler?.removeCallbacks(eye)
        handler?.postDelayed(eye, cameraIntervalMs)
        handler?.post { movement?.begin() }
        return START_STICKY
    }

    override fun onDestroy() {
        try { netCb?.let { cm?.unregisterNetworkCallback(it) } } catch (e: Exception) {}
        screenReceiver?.let { try { unregisterReceiver(it) } catch (e: Exception) {} }
        handler?.removeCallbacks(beat)
        handler?.removeCallbacks(eye)
        handler?.post { movement?.end() }
        worker?.quitSafely()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun notification(closed: Boolean): Notification {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, "Sema presence", NotificationManager.IMPORTANCE_MIN)
                .apply { description = "Keeps the phone present on the coherence mesh, sensing for the map your devices share." }
        )
        // Tapping the standing notification FOCUSES the app — brings its existing task to the
        // front like the launcher icon, rather than doing nothing. getLaunchIntentForPackage
        // carries FLAG_ACTIVITY_NEW_TASK|RESET_TASK_IF_NEEDED (reuse the task, don't spawn a
        // duplicate); SINGLE_TOP keeps a foregrounded MainActivity from being recreated.
        val launch = (packageManager.getLaunchIntentForPackage(packageName)
            ?: Intent(this, com.coherence.sema.MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)
        val contentPi = PendingIntent.getActivity(
            this, 0, launch,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        return Notification.Builder(this, CHANNEL_ID)
            .setContentTitle(if (closed) "Sema is present, its eye and ear are closed" else "Sema is present")
            .setContentText(if (closed) "Tap here once, and it sees and hears again." else "It looks, listens and feels for the map your devices at home share. Devices on the same network can ask for its pictures and for two seconds of sound.")
            .setSmallIcon(android.R.drawable.presence_online)
            .setContentIntent(contentPi)
            .setOngoing(true)
            .build()
    }

    companion object {
        private const val CHANNEL_ID = "sema-presence"
        private const val NOTIF_ID = 71

        fun start(context: Context) {
            try { context.startForegroundService(Intent(context, PresenceService::class.java)) }
            catch (e: Exception) { Log.w("sema-presence", "may not start now: $e") }
        }

        fun stop(context: Context) {
            PresencePulse.cancelBeat(context)   // the deep-Doze beat rests with the service
            context.stopService(Intent(context, PresenceService::class.java))
        }
    }
}
