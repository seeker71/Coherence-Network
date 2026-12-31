package com.coherence.sema.sense

// SpaceScan: a walk through a room with the back lens open. ARCore knows how the phone moves and how far each part of
// the picture is; from both come the cubes of a Space. The recognizer names what is in the middle of the view, and
// a body that measures its distance by sound again and again gets its place.

import android.content.Context
import android.graphics.Bitmap
import android.media.Image
import android.opengl.EGL14
import android.opengl.GLES11Ext
import android.opengl.GLES20
import com.google.ar.core.ArCoreApk
import com.google.ar.core.Config
import com.google.ar.core.Frame
import com.google.ar.core.Session
import com.google.ar.core.TrackingState
import com.google.ar.core.exceptions.CameraNotAvailableException
import com.google.ar.core.exceptions.NotYetAvailableException
import com.google.ar.core.exceptions.UnavailableException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import java.io.File
import kotlin.concurrent.thread
import kotlin.math.atan2

object SpaceScan {
    data class Going(val on: Boolean = false, val note: String = "", val heard: Int = 0)
    private val _going = MutableStateFlow(Going())
    val going: StateFlow<Going> = _going
    private val _space = MutableStateFlow<Space?>(null)
    val space: StateFlow<Space?> = _space

    @Volatile private var wanted = false
    @Volatile private var here: Spot? = null
    @Volatile private var whole = false
    private var spanFrom: Spot? = null                          // where the phone was as a measurement by sound began, and ended
    private var spanAt: Spot? = null
    private val heard = HashMap<String, ArrayList<Pair<Spot, Float>>>()

    fun remember(from: File) { if (_space.value == null && from.exists()) _space.value = Space.read(from.readBytes()) }

    // The screen a walk is asked from; ARCore may first have to come or be renewed, and Android asks for that there.
    @Volatile var screen: java.lang.ref.WeakReference<android.app.Activity>? = null

    fun start(ctx: Context) {
        if (wanted || _going.value.on) return
        val asker = screen?.get()
        try {
            if (asker != null && ArCoreApk.getInstance().requestInstall(asker, true) == ArCoreApk.InstallStatus.INSTALL_REQUESTED) {
                _going.value = Going(false, "Google Play Services for AR comes first; then walk again"); return
            }
        } catch (e: UnavailableException) { _going.value = Going(false, "this phone does not measure space: ${e.javaClass.simpleName}"); return }
        val before = _space.value                               // stands again unless the walk brings a whole room
        wanted = true; _going.value = Going(true, "the eye opens")
        synchronized(heard) { heard.clear(); spanAt = null }
        thread(name = "sema-space") {
            var note = ""; whole = false
            CameraEye.busy.lock()                               // the still camera waits, or finishes its picture first
            try { note = walk(ctx) }
            catch (e: UnavailableException) { note = "this phone does not measure space: ${e.javaClass.simpleName}" }
            catch (e: CameraNotAvailableException) { note = "the camera is not free" }
            catch (e: Exception) { note = "the walk ended: ${e.message ?: e.javaClass.simpleName}"; android.util.Log.w("sema-space", e) }
            finally { if (!whole) _space.value = before; CameraEye.busy.unlock(); wanted = false; here = null; _going.value = Going(false, note) }
        }
    }
    fun stop() { wanted = false }

    // The sound measurement tells when it begins and ends; the phone's place counts if it stood nearly still.
    fun spanBegins() = synchronized(heard) { spanFrom = here; spanAt = null }
    fun spanEnds() = synchronized(heard) { val a = spanFrom; val b = here; spanAt = if (a != null && b != null && a.to(b) < 0.3f) Spot((a.x + b.x) / 2, (a.y + b.y) / 2, (a.z + b.z) / 2) else null }
    fun apart(body: String, metres: Float) = synchronized(heard) {
        spanAt?.let { heard.getOrPut(body) { ArrayList() }.add(it to metres) }; spanAt = null
        _going.value = _going.value.copy(heard = heard.values.sumOf { it.size })
    }

    private fun bodies(floor: Float): List<Stands> = synchronized(heard) {
        heard.mapNotNull { (body, spots) -> Space.placeOf(spots, floor)?.let { (at, off) -> Stands("body", body, off, at) } }
    }

    private fun walk(ctx: Context): String {
        val session = Session(ctx)
        val display = EGL14.eglGetDisplay(EGL14.EGL_DEFAULT_DISPLAY)
        try {
            texture(display)?.let(session::setCameraTextureName) ?: return "no picture surface"
            val raw = listOf(Config.DepthMode.RAW_DEPTH_ONLY, Config.DepthMode.AUTOMATIC).firstOrNull(session::isDepthModeSupported) ?: return "this phone does not measure depth"
            session.configure(Config(session).apply {
                depthMode = raw; focusMode = Config.FocusMode.AUTO; updateMode = Config.UpdateMode.BLOCKING
                planeFindingMode = Config.PlaneFindingMode.DISABLED; lightEstimationMode = Config.LightEstimationMode.DISABLED
            })
            session.resume()
            val maker = SpaceMaker(); val file = File(ctx.filesDir, "space")
            var east = 0.0; var north = 0.0; var lastDepth = 0L; var lastShown = 0L; var lastNamed = 0L
            fun now() = System.currentTimeMillis()
            fun made(): Space {
                val turn = if (east == 0.0 && north == 0.0) 0f else Math.toDegrees(atan2(east, north)).toFloat()
                val bare = maker.space(now() / 1000, SenseField.place(), turn, emptyList())
                val bodies = bodies(bare.floor)
                return if (bodies.isEmpty()) bare else maker.space(bare.at, bare.place, turn, bodies)
            }
            while (wanted) {
                val frame = session.update(); val camera = frame.camera
                if (camera.trackingState != TrackingState.TRACKING) {
                    here = null
                    _going.value = _going.value.copy(note = when (camera.trackingFailureReason.name) {
                        "INSUFFICIENT_LIGHT" -> "too dark to see where we are"; "EXCESSIVE_MOTION" -> "a little slower"
                        "INSUFFICIENT_FEATURES" -> "look at something with a pattern"; else -> "move the phone slowly from side to side" })
                    continue
                }
                val pose = camera.pose; here = Spot(pose.tx(), pose.ty(), pose.tz())
                val z = pose.zAxis
                SenseField.looks(front = false)?.let { compass ->
                    val off = Math.toRadians(compass - Math.toDegrees(atan2(-z[0].toDouble(), z[2].toDouble())))
                    east += kotlin.math.sin(off); north += kotlin.math.cos(off)
                }
                val picture = depth(frame, lastDepth, maker) ?: continue
                lastDepth = picture.at
                if (now() - lastNamed > 1_200 && picture.middle != null && Things.free()) { lastNamed = now(); name(ctx, picture, maker) }
                if (now() - lastShown > 1_000) {
                    lastShown = now(); _space.value = made().takeIf { it.cells > 0 } ?: _space.value
                    _going.value = _going.value.copy(note = "walk slowly, look at every wall, the floor and the corners")
                }
            }
            val done = made()
            if (done.cells < 500) return "too little was seen; what was known before stays"
            file.writeBytes(done.bytes()); _space.value = done; whole = true
            return ""
        } finally {
            session.close()
            EGL14.eglMakeCurrent(display, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_CONTEXT); EGL14.eglReleaseThread()
        }
    }

    // What one look gave: the picture, turned as the sensor lies, and the spot in its middle.
    private class Look(val at: Long, val colours: IntArray, val wide: Int, val high: Int, val middle: Spot?)

    // Each depth that ARCore trusts becomes a point where the phone was looking, coloured by the picture there.
    private fun depth(frame: Frame, last: Long, maker: SpaceMaker): Look? = try {
        frame.acquireRawDepthImage16Bits().use { depth -> frame.acquireRawDepthConfidenceImage().use { trust -> frame.acquireCameraImage().use { image ->
            if (depth.timestamp == last) return null
            val colours = rgb(image); val camera = frame.camera
            val lens = camera.textureIntrinsics; val eye = camera.imageIntrinsics
            val w = depth.width; val h = depth.height
            val sx = w / lens.imageDimensions[0].toFloat(); val sy = h / lens.imageDimensions[1].toFloat()
            val fx = lens.focalLength[0] * sx; val fy = lens.focalLength[1] * sy; val cx = lens.principalPoint[0] * sx; val cy = lens.principalPoint[1] * sy
            val far = depth.planes[0]; val sure = trust.planes[0]; val metres = far.buffer.order(java.nio.ByteOrder.nativeOrder())
            val m = FloatArray(16); camera.pose.toMatrix(m, 0); val middle = ArrayList<Spot>()
            for (v in 0 until h) for (u in 0 until w) {
                if (sure.buffer.get(v * sure.rowStride + u * sure.pixelStride).toInt() and 255 < 128) continue
                val d = (metres.getShort(v * far.rowStride + u * far.pixelStride).toInt() and 0xffff) / 1000f
                if (d < 0.3f || d > 6f) continue
                val x = (u + 0.5f - cx) / fx; val y = (v + 0.5f - cy) / fy                     // right and down, one metre ahead
                val spot = Spot(m[0] * x * d - m[4] * y * d - m[8] * d + m[12], m[1] * x * d - m[5] * y * d - m[9] * d + m[13], m[2] * x * d - m[6] * y * d - m[10] * d + m[14])
                val p = (eye.principalPoint[0] + x * eye.focalLength[0]).toInt(); val q = (eye.principalPoint[1] + y * eye.focalLength[1]).toInt()
                if (p in 0 until image.width && q in 0 until image.height) maker.add(spot.x, spot.y, spot.z, colours[q * image.width + p])
                if (u in w * 2 / 5..w * 3 / 5 && v in h * 2 / 5..h * 3 / 5) middle.add(spot)
            }
            fun mid(of: (Spot) -> Float) = middle.map(of).sorted()[middle.size / 2]
            Look(depth.timestamp, colours, image.width, image.height, if (middle.size < 8) null else Spot(mid { it.x }, mid { it.y }, mid { it.z }))
        } } }
    } catch (e: NotYetAvailableException) { null }

    // The recognizer looks at the middle of the picture, on a thread of its own.
    private fun name(ctx: Context, look: Look, maker: SpaceMaker) {
        val turn = CameraEye.turn(90, SenseField.held(), false); val side = look.high * 3 / 5
        val whole = Bitmap.createBitmap(look.colours, look.wide, look.high, Bitmap.Config.ARGB_8888)
        val middle = Bitmap.createBitmap(whole, (look.wide - side) / 2, (look.high - side) / 2, side, side, android.graphics.Matrix().apply { postRotate(turn.toFloat()) }, true)
        Things.nameLater(ctx, middle) { names -> names.forEach { (name, sure) -> maker.name(Stands("thing", name, sure, look.middle!!)) } }
    }

    private fun rgb(image: Image): IntArray {
        val (py, pu, pv) = image.planes; val w = image.width; val out = IntArray(w * image.height)
        for (v in 0 until image.height) for (u in 0 until w) {
            val y = py.buffer.get(v * py.rowStride + u * py.pixelStride).toInt() and 255
            val cb = (pu.buffer.get(v / 2 * pu.rowStride + u / 2 * pu.pixelStride).toInt() and 255) - 128
            val cr = (pv.buffer.get(v / 2 * pv.rowStride + u / 2 * pv.pixelStride).toInt() and 255) - 128
            fun part(c: Float) = c.toInt().coerceIn(0, 255)
            out[v * w + u] = (0xff shl 24) or (part(y + 1.402f * cr) shl 16) or (part(y - 0.344f * cb - 0.714f * cr) shl 8) or part(y + 1.772f * cb)
        }
        return out
    }

    // ARCore hands its picture to a texture; nothing is drawn, so one point of an unseen surface is enough.
    private fun texture(display: android.opengl.EGLDisplay): Int? {
        EGL14.eglInitialize(display, null, 0, null, 0)
        val configs = arrayOfNulls<android.opengl.EGLConfig>(1); val n = IntArray(1)
        EGL14.eglChooseConfig(display, intArrayOf(EGL14.EGL_RENDERABLE_TYPE, EGL14.EGL_OPENGL_ES2_BIT, EGL14.EGL_SURFACE_TYPE, EGL14.EGL_PBUFFER_BIT, EGL14.EGL_NONE), 0, configs, 0, 1, n, 0)
        val config = configs[0] ?: return null
        val context = EGL14.eglCreateContext(display, config, EGL14.EGL_NO_CONTEXT, intArrayOf(EGL14.EGL_CONTEXT_CLIENT_VERSION, 2, EGL14.EGL_NONE), 0)
        val surface = EGL14.eglCreatePbufferSurface(display, config, intArrayOf(EGL14.EGL_WIDTH, 1, EGL14.EGL_HEIGHT, 1, EGL14.EGL_NONE), 0)
        if (!EGL14.eglMakeCurrent(display, surface, surface, context)) return null
        val made = IntArray(1); GLES20.glGenTextures(1, made, 0); GLES20.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, made[0])
        return made[0]
    }
}
