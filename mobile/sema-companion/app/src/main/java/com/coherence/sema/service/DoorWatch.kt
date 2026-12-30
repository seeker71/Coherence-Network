package com.coherence.sema.service

// The phone as a witness of the hosted service. It is awake when the Mac sleeps and it is outside
// the server, so it sees what the hub's people see. The service loop and the worker walk; the
// Doze alarm sends the last word and wakes the worker; a walk through the doors happens at most every ten minutes.
// Urs hears once when a door closes and once when it opens again.

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.util.Log
import com.coherence.sema.data.DoorList
import com.coherence.sema.data.DoorReading
import com.coherence.sema.data.DoorWalk
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

object DoorWatch {
    private const val LIST = "https://raw.githubusercontent.com/seeker71/Coherence-Network/main/config/doors.json"
    private const val EVERY_MS = 10 * 60_000L
    private const val FRESH_MS = 30 * 60_000L
    private const val CHANNEL_ID = "hosted-service"

    // The last word while it is fresh, for a caller that cannot wait: the Doze alarm has seconds.
    fun kept(ctx: Context): String? {
        val kept = ctx.getSharedPreferences("doors", Context.MODE_PRIVATE)
        val since = System.currentTimeMillis() - kept.getLong("walked_at", 0)
        return if (since in 0 until FRESH_MS) kept.getString("said", null) else null
    }

    // What goes on the mesh beside this beat's own channel. It may walk, for up to a minute.
    @Synchronized
    fun said(ctx: Context): String {
        val kept = ctx.getSharedPreferences("doors", Context.MODE_PRIVATE)
        val now = System.currentTimeMillis()
        val since = now - kept.getLong("walked_at", 0)
        val before = kept.getString("said", null)
        if (before != null && since in 0 until EVERY_MS) return before
        val reading = list(ctx, kept.getString("list", null))?.let { DoorWalk().walk(it) }
            ?: DoorReading(0, emptyMap(), unseen = true)
        if (!reading.unseen) tell(ctx, reading, now)
        val said = reading.said()
        kept.edit().putLong("walked_at", now).putString("said", said).apply()
        Log.i("sema-doors", said)
        return said
    }

    // The newest list, else the last one held, else the one this app was built with.
    private fun list(ctx: Context, held: String?): DoorList? {
        val fresh = try {
            val c = (URL(LIST).openConnection() as HttpURLConnection).apply { connectTimeout = 6_000; readTimeout = 6_000 }
            if (c.responseCode == 200) c.inputStream.bufferedReader().use { it.readText() } else null
        } catch (e: Exception) { null }
        fresh?.let(DoorList::read)?.let {
            ctx.getSharedPreferences("doors", Context.MODE_PRIVATE).edit().putString("list", fresh).apply()
            return it
        }
        return held?.let(DoorList::read)
            ?: DoorList.read(ctx.assets.open("doors.json").bufferedReader().use { it.readText() })
    }

    private fun tell(ctx: Context, reading: DoorReading, now: Long) {
        val kept = ctx.getSharedPreferences("doors", Context.MODE_PRIVATE)
        val before = JSONObject(kept.getString("closed", "{}") ?: "{}")
        val after = JSONObject()
        reading.closed.forEach { (name, why) ->
            if (before.has(name)) after.put(name, before.getLong(name))
            else { after.put(name, now); say(ctx, name, "$name is not working", why) }
        }
        before.keys().forEach { name ->
            if (name !in reading.closed)
                say(ctx, name, "$name works again", "after ${(now - before.getLong(name)) / 60_000} minutes")
        }
        kept.edit().putString("closed", after.toString()).apply()
    }

    private fun say(ctx: Context, door: String, title: String, text: String) {
        val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, "Hosted service", NotificationManager.IMPORTANCE_HIGH)
                .apply { description = "A page or service people use stopped working, or works again." }
        )
        val open = ctx.packageManager.getLaunchIntentForPackage(ctx.packageName)?.let {
            PendingIntent.getActivity(ctx, 0, it, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        }
        nm.notify(
            "door:$door", 73,
            Notification.Builder(ctx, CHANNEL_ID)
                .setContentTitle(title).setContentText(text)
                .setSmallIcon(android.R.drawable.presence_online)
                .setContentIntent(open).setAutoCancel(true)
                .build()
        )
    }
}
