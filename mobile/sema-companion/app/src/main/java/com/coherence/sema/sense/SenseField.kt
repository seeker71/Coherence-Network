package com.coherence.sema.sense

// The phone's own body-sense: motion, light, heading, place, and room loudness — real
// readings from real sensors, held as one observable field. Raw values stay on the
// device; only summaries ever travel (the privacy floor the Android bridge recipes draw).

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlin.math.abs
import kotlin.math.roundToInt
import kotlin.math.sqrt

data class SenseReading(
    val accelMagnitude: Float = 0f,      // m/s² beyond gravity, smoothed
    val moving: Boolean = false,
    val speedMps: Float? = null,         // ground speed from GPS
    val headingDeg: Float? = null,
    val latitude: Double? = null,
    val longitude: Double? = null,
    val placeName: String? = null,       // reverse-geocoded — the name of where we are
    val soundRms: Int = 0,               // 0..~12000, room loudness
    val micLive: Boolean = false,
) {
    fun lightWord(): String = RoomLight.word(RoomLight.seen.value.lux(System.currentTimeMillis()))   // asked now: a look grows old

    fun speedKmh(): Float? = speedMps?.let { it * 3.6f }

    // Mode of transport, inferred from ground speed (the model will learn finer distinctions —
    // the walk vs the run, the car vs the train — from the whole field over time; for now the
    // honest read is the speed band). Car and train overlap in speed; named by likelihood.
    fun transportWord(): String {
        val s = speedMps
        if (s == null) return if (moving) "moving" else "still"
        val kmh = s * 3.6f
        return when {
            kmh < 1.5f -> "still"
            kmh < 7f -> "walking"
            kmh < 13f -> "running"
            kmh < 28f -> "cycling"
            kmh < 110f -> "driving"
            kmh < 350f -> "on a train"
            else -> "flying"
        }
    }

    fun soundWord(): String = when {
        !micLive -> "unheard (mic off)"
        soundRms < 300 -> "quiet"
        soundRms < 1500 -> "murmuring"
        soundRms < 5000 -> "lively"
        else -> "loud"
    }

    fun headingWord(): String {
        val h = headingDeg ?: return "unread"
        val names = listOf("north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest")
        return names[(((h + 22.5f) % 360f) / 45f).toInt().coerceIn(0, 7)]
    }
}

class SenseField(private val context: Context) : SensorEventListener {

    // How the phone is held, for the eye, while its senses are open.
    companion object {
        @Volatile private var turned: Pair<FloatArray, Long>? = null     // the rotation matrix: rows east, north, up; and when
        @Volatile private var pulled: FloatArray? = null
        @Volatile private var placed: Pair<String, Long>? = null

        // Which way a lens looks over the ground. The back lens looks out of the phone's back; one that looks
        // almost straight up or down looks in no direction.
        fun over(r: FloatArray, front: Boolean): Float? {
            val out = if (front) 1f else -1f
            val east = out * r[2]; val north = out * r[5]
            if (sqrt(east * east + north * north) < 0.35f) return null
            return ((Math.toDegrees(kotlin.math.atan2(east.toDouble(), north.toDouble())) + 360) % 360).toFloat()
        }
        fun looks(front: Boolean, now: Long = System.currentTimeMillis()): Float? = turned?.takeIf { now - it.second < 5_000 }?.let { over(it.first, front) }

        // Quarter turns clockwise from upright, in degrees; lying flat it counts as upright.
        fun quarter(a: FloatArray): Int {
            if (a[0] * a[0] + a[1] * a[1] < a[2] * a[2] / 4) return 0
            val degrees = 90 - Math.toDegrees(kotlin.math.atan2(a[1].toDouble(), -a[0].toDouble()))
            return (((degrees / 90).roundToInt() * 90) % 360 + 360) % 360
        }
        // The way up in an upright picture of a lens, to the right, down and ahead: the picture is turned by quarters, the phone by any angle.
        fun upIn(a: FloatArray, front: Boolean): FloatArray? {
            val long = sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2]); if (abs(long - 9.81f) > 1.5f) return null     // it is being moved
            var right = (if (front) -a[0] else a[0]) / long; var down = -a[1] / long
            repeat((if (front) 360 - quarter(a) else quarter(a)) / 90 % 4) { val was = right; right = -down; down = was }
            return floatArrayOf(right, down, (if (front) a[2] else -a[2]) / long)
        }
        fun up(front: Boolean): FloatArray? = pulled?.let { upIn(it, front) }
        fun held(): Int = pulled?.let(::quarter) ?: 0
        fun place(now: Long = System.currentTimeMillis()): String = placed?.takeIf { now - it.second < 30 * 60_000L }?.first.orEmpty()
    }

    private val _reading = MutableStateFlow(SenseReading())
    val reading: StateFlow<SenseReading> = _reading

    private var sensorManager: SensorManager? = null
    private var lastAccel: FloatArray? = null
    private var lastMag: FloatArray? = null
    private var smoothedAccel = 0f

    // While someone looks, the sensors answer at once; otherwise a few times a second, and told in bundles, which lets the
    // processor sleep between them.
    private var near: Boolean? = null
    fun start(scope: CoroutineScope, near: Boolean = true) {
        if (this.near == near) { if (near) startLocation(); return }      // the yes for the place may have come since
        val first = this.near == null; this.near = near
        geoScope = scope
        val sm = context.getSystemService(Context.SENSOR_SERVICE) as SensorManager
        sensorManager = sm
        sm.unregisterListener(this)
        listOf(Sensor.TYPE_ACCELEROMETER, Sensor.TYPE_MAGNETIC_FIELD).forEach { type ->
            sm.getDefaultSensor(type)?.let { if (near) sm.registerListener(this, it, SensorManager.SENSOR_DELAY_UI) else sm.registerListener(this, it, SensorManager.SENSOR_DELAY_NORMAL, 2_000_000) }
        }
        sm.getSensorList(Sensor.TYPE_LIGHT).forEach { sm.registerListener(this, it, SensorManager.SENSOR_DELAY_UI) }
        if (first || near) startLocation()
    }

    // Whether the phone is being felt: Android may stop telling an app without a screen.
    @Volatile private var feltAt = 0L
    fun feels(): Boolean = System.currentTimeMillis() - feltAt < 10_000

    fun mayHear(): Boolean = ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    fun stop() {
        near = null
        sensorManager?.unregisterListener(this)
        RoomLight.glassRests()
        _reading.value = _reading.value.copy(micLive = false)
    }

    override fun onSensorChanged(e: SensorEvent) {
        when (e.sensor.type) {
            Sensor.TYPE_ACCELEROMETER -> {
                feltAt = System.currentTimeMillis(); lastAccel = e.values.clone(); pulled = lastAccel
                val mag = sqrt(e.values[0] * e.values[0] + e.values[1] * e.values[1] + e.values[2] * e.values[2])
                val beyondGravity = abs(mag - 9.81f)
                smoothedAccel = smoothedAccel * 0.8f + beyondGravity * 0.2f
                _reading.value = _reading.value.copy(
                    accelMagnitude = smoothedAccel,
                    moving = smoothedAccel > 0.6f,
                )
                recomputeHeading()
            }
            Sensor.TYPE_MAGNETIC_FIELD -> { lastMag = e.values.clone(); recomputeHeading() }
            Sensor.TYPE_LIGHT -> e.values.firstOrNull()?.let { RoomLight.glass(e.sensor.name, it) }
        }
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}

    private fun recomputeHeading() {
        val a = lastAccel ?: return
        val m = lastMag ?: return
        val r = FloatArray(9)
        if (SensorManager.getRotationMatrix(r, null, a, m)) {
            turned = r to System.currentTimeMillis()
            val orient = FloatArray(3)
            SensorManager.getOrientation(r, orient)
            val az = Math.toDegrees(orient[0].toDouble()).toFloat()
            _reading.value = _reading.value.copy(headingDeg = if (abs(r[7]) < 0.7f) (az + 360f) % 360f else over(r, false))   // upright, its top points nowhere
        }
    }

    private var geoScope: CoroutineScope? = null
    private var lastGeocodeAt = 0L
    private val locationListener = LocationListener { loc: Location ->
        _reading.value = _reading.value.copy(
            latitude = loc.latitude,
            longitude = loc.longitude,
            speedMps = if (loc.hasSpeed()) loc.speed else _reading.value.speedMps,
        )
        maybeGeocode(loc)
    }

    // Turn the fix into the NAME of a place — a landmark, a street, a locality — the way we'd
    // say where we are, not a coordinate pair. Throttled; runs off the main thread. (The room's
    // own name is learned from listening + seeing; this is the outer place it sits in.)
    private fun maybeGeocode(loc: Location) {
        val now = System.currentTimeMillis()
        if (now - lastGeocodeAt < 60_000L) return
        lastGeocodeAt = now
        val scope = geoScope ?: return
        scope.launch(Dispatchers.IO) {
            try {
                @Suppress("DEPRECATION")
                val hits = android.location.Geocoder(context).getFromLocation(loc.latitude, loc.longitude, 1)
                val a = hits?.firstOrNull() ?: return@launch
                val name = a.featureName?.takeIf { it.isNotBlank() && it != a.thoroughfare }
                    ?: a.thoroughfare ?: a.subLocality ?: a.locality
                val where = listOfNotNull(name, a.locality?.takeIf { it != name })
                    .distinct().joinToString(", ").ifBlank { a.getAddressLine(0) }
                if (!where.isNullOrBlank()) { placed = where to System.currentTimeMillis(); _reading.value = _reading.value.copy(placeName = where) }
            } catch (e: Exception) { /* geocoder needs network; place-name stays unread, honestly */ }
        }
    }

    @SuppressLint("MissingPermission")
    private fun startLocation() {
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.ACCESS_FINE_LOCATION)
            != PackageManager.PERMISSION_GRANTED
        ) return
        try {
            val lm = context.getSystemService(Context.LOCATION_SERVICE) as LocationManager
            lm.getProviders(true).forEach { provider ->
                lm.requestLocationUpdates(provider, 30_000L, 25f, locationListener)
                lm.getLastKnownLocation(provider)?.let { locationListener.onLocationChanged(it) }
            }
        } catch (e: Exception) { /* location stays unread — an honest gap, not a failure */ }
    }
}
