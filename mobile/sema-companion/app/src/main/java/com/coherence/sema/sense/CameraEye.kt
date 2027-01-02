package com.coherence.sema.sense

// CameraEye — the phone's eye. A single still on demand (never a stream), headless (camera2 +
// ImageReader, no preview surface), written to the app's files dir. Things names what is on it, and a
// body on the same network may ask for the last ones (mesh/Meeting) and look with its own recognizer:
// two devices, multiple angles. Energy-light: open, one frame, close. Alternates
// front (the person) and back (the room) so both are witnessed over time.

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.ImageFormat
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.media.ImageReader
import android.os.Handler
import android.os.HandlerThread
import androidx.core.content.ContextCompat
import java.io.File
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

// One look: the picture, when and where it was taken, and the compass direction the eye looked in, where known. Two bodies
// that see the same find from it how they stand (mac/sight.py), with the focal length as a part of the picture's longer
// side, and the way up in the picture: to the right, down, ahead.
class Still(val file: File, val front: Boolean, val at: Long, val looks: Float?, val place: String, val focal: Float? = null, val up: FloatArray? = null) {
    fun lens(): String = if (focal == null) "" else (listOf(focal) + (up?.toList() ?: listOf(0f, 0f, 0f))).joinToString(",") { "%.4f".format(java.util.Locale.US, it) }
}

object CameraEye {
    private val last = java.util.concurrent.ConcurrentHashMap<Boolean, Still>()

    val busy = java.util.concurrent.locks.ReentrantLock()         // the camera has one user at a time

    // The last still of each lens, while it is not older than ten minutes.
    fun stills(now: Long = System.currentTimeMillis()): List<Still> = last.values.filter { now - it.at in 0..600_000L && it.file.exists() }

    // How far a picture has to be turned so that up is up: the sensor sits turned in the phone, and the phone in the hand.
    fun turn(sensor: Int, held: Int, front: Boolean): Int = if (front) (sensor - held + 360) % 360 else (sensor + held) % 360

    // A picture of 4 to 3 takes the whole sensor or cuts its longer side.
    fun focal(mm: Float, sensorMm: Float, sensorPixels: Int, wide: Int, high: Int): Float = mm * sensorPixels / sensorMm / minOf(maxOf(wide, high).toFloat(), minOf(wide, high) * 4f / 3)
    private fun focal(of: CameraCharacteristics): Float? {
        val mm = of.get(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS)?.firstOrNull() ?: return null
        val size = of.get(CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE) ?: return null; val all = of.get(CameraCharacteristics.SENSOR_INFO_PIXEL_ARRAY_SIZE) ?: return null
        val used = of.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE) ?: return null
        return focal(mm, size.width, all.width, used.width(), used.height())
    }

    // Both lenses now, the back one first, for a body that asks.
    fun now(ctx: Context) { captureOnce(ctx, false); captureOnce(ctx, true) }

    fun granted(ctx: Context): Boolean =
        ContextCompat.checkSelfPermission(ctx, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED

    fun dir(ctx: Context): File =
        File(ctx.getExternalFilesDir(null), "camera").apply { mkdirs() }

    // Capture one still from the chosen lens. Returns the file, or null on any failure/timeout.
    fun captureOnce(ctx: Context, front: Boolean): File? {
        if (!busy.tryLock()) return null
        try { return capture(ctx, front) } finally { busy.unlock() }
    }

    private fun capture(ctx: Context, front: Boolean): File? {
        if (!granted(ctx)) return null
        val cm = ctx.getSystemService(Context.CAMERA_SERVICE) as? CameraManager ?: return null
        val wantFacing = if (front) CameraCharacteristics.LENS_FACING_FRONT else CameraCharacteristics.LENS_FACING_BACK
        val camId = cm.cameraIdList.firstOrNull {
            cm.getCameraCharacteristics(it).get(CameraCharacteristics.LENS_FACING) == wantFacing
        } ?: cm.cameraIdList.firstOrNull() ?: return null

        val thread = HandlerThread("sema-eye").also { it.start() }
        val handler = Handler(thread.looper)
        val reader = ImageReader.newInstance(1280, 960, ImageFormat.JPEG, 1)
        val out = File(dir(ctx), "${if (front) "front" else "back"}-${System.currentTimeMillis()}.jpg")
        val done = CountDownLatch(1)
        var device: CameraDevice? = null
        var ok = false
        val at = System.currentTimeMillis(); val looks = SenseField.looks(front); val up = SenseField.up(front)
        val sensor = cm.getCameraCharacteristics(camId).get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 90

        reader.setOnImageAvailableListener({ r ->
            val img = r.acquireLatestImage() ?: return@setOnImageAvailableListener
            try {
                val buf = img.planes[0].buffer
                val bytes = ByteArray(buf.remaining()); buf.get(bytes)
                out.writeBytes(bytes); ok = true
            } catch (_: Exception) {} finally { img.close(); done.countDown() }
        }, handler)

        try {
            cm.openCamera(camId, object : CameraDevice.StateCallback() {
                override fun onOpened(cam: CameraDevice) {
                    device = cam
                    try {
                        val req = cam.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE).apply {
                            addTarget(reader.surface)
                            set(CaptureRequest.CONTROL_MODE, CaptureRequest.CONTROL_MODE_AUTO)
                            set(CaptureRequest.JPEG_QUALITY, 85.toByte())
                            set(CaptureRequest.JPEG_ORIENTATION, turn(sensor, SenseField.held(), front))
                        }
                        @Suppress("DEPRECATION")
                        cam.createCaptureSession(listOf(reader.surface), object : CameraCaptureSession.StateCallback() {
                            override fun onConfigured(session: CameraCaptureSession) {
                                try { session.capture(req.build(), null, handler) } catch (_: Exception) { done.countDown() }
                            }
                            override fun onConfigureFailed(session: CameraCaptureSession) { done.countDown() }
                        }, handler)
                    } catch (_: Exception) { done.countDown() }
                }
                override fun onDisconnected(cam: CameraDevice) { cam.close(); done.countDown() }
                override fun onError(cam: CameraDevice, error: Int) { cam.close(); done.countDown() }
            }, handler)
        } catch (_: Exception) { done.countDown() }

        done.await(6, TimeUnit.SECONDS)
        try { device?.close() } catch (_: Exception) {}
        try { reader.close() } catch (_: Exception) {}
        thread.quitSafely()
        if (ok) {
            RoomLight.look(out, front)
            Still(out, front, at, looks, SenseField.place(), focal(cm.getCameraCharacteristics(camId)), up).let { last[front] = it; Things.look(ctx, it) }
        }
        return if (ok && out.length() > 0) out else null.also { out.delete() }
    }

    // Keep the files dir bounded — the puller removes what it collects, this caps if it can't reach.
    fun prune(ctx: Context, keep: Int = 60) {
        val files = dir(ctx).listFiles()?.sortedByDescending { it.lastModified() } ?: return
        files.drop(keep).forEach { it.delete() }
    }
}
