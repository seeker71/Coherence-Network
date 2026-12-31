package com.coherence.sema.sense

// Notes how the phone moves, minute by minute, while the presence service stands: still, on foot or riding (core/Movement.kt).
// Asleep it costs next to nothing: Android's own motion sensor wakes it. No sound, no place, and nothing leaves the phone.

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.hardware.TriggerEvent
import android.hardware.TriggerEventListener
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Bundle
import android.os.Handler
import android.os.SystemClock
import android.util.Log
import androidx.core.content.ContextCompat
import com.coherence.sema.core.Movement
import com.coherence.sema.core.Steps
import com.coherence.sema.core.Watch
import kotlin.math.sqrt

// Everything here runs on the thread of the handler.
class MovementKeeper(private val context: Context, private val handler: Handler, private val now: () -> Long = System::currentTimeMillis) {
    companion object {
        @Volatile var waits: String = ""   // why nothing is noted, for the room that shows it
            private set
        fun allowed(context: Context) = ContextCompat.checkSelfPermission(context, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED
        private const val EVERY_MS = 10_000L
    }

    private val sensors = context.getSystemService(Context.SENSOR_SERVICE) as SensorManager
    private val places = context.getSystemService(Context.LOCATION_SERVICE) as LocationManager
    private val motion: Sensor? = sensors.getDefaultSensor(Sensor.TYPE_SIGNIFICANT_MOTION)
    private val watch = Watch { minutes -> try { Movement.keep(context, minutes) } catch (e: java.io.IOException) { Log.w("sema-movement", "not kept: $e") } }
    private var steps = Steps()
    private var going = false
    private var listening = false

    private val stirred = object : TriggerEventListener() {
        override fun onTrigger(event: TriggerEvent?) { handler.post { if (going && watch.resting()) { watch.stirs(now()); listen() } } }
    }
    private val shaken = object : SensorEventListener {
        override fun onSensorChanged(e: SensorEvent) { val (x, y, z) = e.values; steps.feel(sqrt(x * x + y * y + z * z), e.timestamp) }
        override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}
    }
    private val moved = object : LocationListener {
        override fun onLocationChanged(at: Location) {
            if (!at.hasSpeed() || !at.hasAccuracy() || at.accuracy > 50f) return
            val felt = steps.felt(SystemClock.elapsedRealtimeNanos())
            watch.reading(now(), Movement.kind(at.speed * 3.6f, felt), felt)
        }
        override fun onProviderEnabled(provider: String) {}
        override fun onProviderDisabled(provider: String) {}
        @Deprecated("asked by Android before 10") override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) {}
    }
    private val look = object : Runnable {
        override fun run() {
            if (!listening) return
            val pause = watch.enough(now())
            if (pause == null) { handler.postDelayed(this, 30_000L); return }
            quiet(); handler.postDelayed(rest, pause)
        }
    }
    private val rest = Runnable { if (going && !listening) arm() }

    // Again each time the app comes to the screen: by then the location may have been allowed.
    fun begin() {
        waits = when {
            motion == null -> "This phone has no sensor that notices when it starts to move."
            !allowed(context) -> "It needs to be allowed the location, to read the speed. The place is not kept."
            else -> ""
        }
        if (waits.isNotEmpty() || going) return
        going = true; arm()
    }

    fun beat() { if (going) watch.stays(now()) }

    fun end() { beat(); going = false; quiet(); motion?.let { sensors.cancelTriggerSensor(stirred, it) }; handler.removeCallbacks(rest); watch.close() }

    private fun arm() {
        if (sensors.requestTriggerSensor(stirred, motion)) watch.rests(now())
        else { going = false; waits = "Android did not lend the motion sensor." }
    }

    @SuppressLint("MissingPermission")
    private fun listen() {
        listening = true; steps = Steps()
        try { places.requestLocationUpdates(LocationManager.GPS_PROVIDER, EVERY_MS, 0f, moved, handler.looper) }
        catch (e: Exception) { Log.w("sema-movement", "no speed: $e") }   // it goes back to rest by itself
        sensors.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)?.let { sensors.registerListener(shaken, it, 50_000, handler) }
        handler.postDelayed(look, 30_000L)
    }

    private fun quiet() {
        listening = false; handler.removeCallbacks(look)
        places.removeUpdates(moved); sensors.unregisterListener(shaken)
    }
}
