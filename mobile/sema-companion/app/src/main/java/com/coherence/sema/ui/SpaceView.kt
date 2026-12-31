package com.coherence.sema.ui

// The room as the phone walked it: turned with one finger, nearer with two. While nobody touches it, it turns by itself.

import android.graphics.Bitmap
import androidx.compose.foundation.Image
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.dp
import com.coherence.sema.mesh.World
import com.coherence.sema.sense.SpaceEye
import com.coherence.sema.sense.SpaceScan
import com.coherence.sema.ui.theme.SemaColors
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.conflate
import kotlinx.coroutines.withContext

@Composable
fun SpaceView(modifier: Modifier = Modifier) {
    val space by SpaceScan.space.collectAsState()
    val room = space ?: return
    var turn by remember { mutableFloatStateOf(0.6f) }; var tilt by remember { mutableFloatStateOf(0.6f) }; var near by remember { mutableFloatStateOf(1f) }
    var touched by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { while (!touched) { delay(80); turn += 0.012f } }
    BoxWithConstraints(modifier.fillMaxWidth().aspectRatio(1f).clipToBounds().pointerInput(Unit) {
        detectTransformGestures { _, pan, zoom, _ ->
            touched = true; turn += pan.x / size.width * 3f; tilt = (tilt + pan.y / size.height * 2f).coerceIn(-0.3f, 1.55f); near = (near * zoom).coerceIn(0.5f, 6f)
        }
    }) {
        val side = 480; var seen by remember { mutableStateOf<Pair<ImageBitmap, SpaceEye>?>(null) }
        LaunchedEffect(room) {
            snapshotFlow { Triple(turn, tilt, near) }.conflate().collect { (a, b, c) ->
                seen = withContext(Dispatchers.Default) {
                    val eye = SpaceEye(room, a, b, c, side, side)
                    Bitmap.createBitmap(eye.draw(room, SemaColors.Night.toArgb()), side, side, Bitmap.Config.ARGB_8888).asImageBitmap() to eye
                }
            }
        }
        val (picture, eye) = seen ?: return@BoxWithConstraints
        Image(picture, "the room", Modifier.fillMaxSize(), contentScale = ContentScale.FillBounds)
        val measure = rememberTextMeasurer(); val style = MaterialTheme.typography.labelSmall
        androidx.compose.foundation.Canvas(Modifier.fillMaxSize()) {
            val scale = size.width / side
            for (one in room.stands) {
                val at = eye.see(one.at.x, one.at.y, one.at.z) ?: continue
                val body = one.kind == "body"; val colour = if (body) SemaColors.Witness else SemaColors.Body; val spot = Offset(at[0] * scale, at[1] * scale)
                if (spot.x !in 0f..size.width || spot.y !in 0f..size.height) continue
                drawCircle(colour, (if (body) 6.dp else 3.dp).toPx(), spot)
                val name = if (body) World.now().firstOrNull { it.by == one.name && it.what == "name" }?.value ?: one.name else one.name
                drawText(measure.measure(name, style.copy(color = colour)), topLeft = Offset(spot.x + 6.dp.toPx(), spot.y - 8.dp.toPx()))
            }
        }
    }
}
