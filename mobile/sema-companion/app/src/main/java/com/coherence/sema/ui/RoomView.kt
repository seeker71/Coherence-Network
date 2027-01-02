package com.coherence.sema.ui

// Draws the parts a NUMS program says of a room (nums/README.md names the kinds). Which parts there
// are, their words, their order and what a tap does are the program's; how a kind looks is here.

import android.media.MediaPlayer
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.AllInclusive
import androidx.compose.material.icons.filled.Circle
import androidx.compose.material.icons.filled.GraphicEq
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.filled.Groups
import androidx.compose.material.icons.filled.Hub
import androidx.compose.material.icons.filled.Lightbulb
import androidx.compose.material.icons.filled.Memory
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.Psychology
import androidx.compose.material.icons.filled.RecordVoiceOver
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Share
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material.icons.filled.WbSunny
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.coherence.sema.Rooms
import com.coherence.sema.core.Part
import com.coherence.sema.core.Room
import com.coherence.sema.core.Shown
import com.coherence.sema.ui.theme.SemaColors
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.net.HttpURLConnection
import java.net.URL

// What a part needs to be drawn: what is known now, the fields, and what is done with a tap.
class Drawing(val seen: Rooms.Seen, val fields: MutableMap<String, String>, val does: (List<String>) -> Boolean) {
    constructor(rooms: Rooms, seen: Rooms.Seen) : this(seen, rooms.fields, rooms::act)
    fun look(name: String): String = fields[name] ?: seen.texts[name].orEmpty()
    fun open(parts: List<Part>, one: Map<String, String> = emptyMap()): List<Shown> = Room.open(parts, one, seen.lists, ::look)
    fun words(shown: Shown): List<String> = shown.part.words.map { w -> Room.fill(w) { shown.one[it] ?: look(it) } }
    fun inside(shown: Shown): List<Shown> = open(shown.part.parts.filter { it.kind != "do" }, shown.one)
    // The words are filled as each thing is done, so that a field can be read and then emptied.
    fun act(shown: Shown) {
        for (part in shown.part.parts) if (part.kind == "do" && !does(words(Shown(part, shown.one)))) return
    }
}

@Composable
fun RoomView(rooms: Rooms, room: String) {
    val said by rooms.said.collectAsState()
    val seen by rooms.seen.collectAsState()
    val silent by rooms.silent.collectAsState()
    RoomParts(Drawing(rooms, seen), said[room].orEmpty(), silent)
}

@Composable
fun RoomParts(drawing: Drawing, parts: List<Part>, silent: String) {
    fun of(kind: String) = parts.filter { it.kind == kind }
    val body = drawing.open(parts.filter { it.kind !in setOf("top", "foot", "follow", "start", "from") })
    val list = rememberLazyListState()

    // By what it holds, not by its length: words still forming, and a list that keeps only its newest, move the end too.
    val followed = of("follow").flatMap { it.words }.map { drawing.seen.lists[it] ?: drawing.look(it).chunked(1000) }.filter { it.isNotEmpty() }
    LaunchedEffect(followed) { if (followed.isNotEmpty() && body.isNotEmpty()) list.animateScrollToItem(body.size - 1) }

    Column(Modifier.fillMaxSize().imePadding()) {
        for (top in of("top")) Edge(drawing, top)
        LazyColumn(state = list, modifier = Modifier.weight(1f).fillMaxWidth().padding(horizontal = 14.dp)) {
            if (silent.isNotEmpty()) item { Text("NUMS is silent: $silent", style = MaterialTheme.typography.bodySmall, color = SemaColors.Edge) }
            items(body) { Box(Modifier.fillMaxWidth().padding(bottom = if (it.part.kind == "section") 0.dp else 8.dp)) { Draw(drawing, it) } }
            item { Box(Modifier.height(20.dp)) }
        }
        for (foot in of("foot")) Edge(drawing, foot)
    }
}

// What stays in place above or below a room while it moves.
@Composable
private fun Edge(drawing: Drawing, part: Part) =
    Column(Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        drawing.open(part.parts).forEach { Draw(drawing, it) }
    }

private fun tint(tones: Set<String>): Color? = when {
    "body" in tones -> SemaColors.Body
    "witness" in tones -> SemaColors.Witness
    "edge" in tones -> SemaColors.Edge
    "ink" in tones -> SemaColors.Ink
    "dim" in tones -> SemaColors.InkDim
    "faint" in tones -> SemaColors.InkFaint
    else -> null
}

fun icon(name: String) = when (name) {
    "hub" -> Icons.Filled.Hub
    "voice" -> Icons.Filled.RecordVoiceOver
    "circle" -> Icons.Filled.AllInclusive
    "mind" -> Icons.Filled.Psychology
    "waves" -> Icons.Filled.GraphicEq
    "body" -> Icons.Filled.Memory
    "send" -> Icons.AutoMirrored.Filled.Send
    "mic" -> Icons.Filled.Mic
    "stop" -> Icons.Filled.Stop
    "sun" -> Icons.Filled.WbSunny
    "idea" -> Icons.Filled.Lightbulb
    "heart" -> Icons.Filled.Favorite
    "people" -> Icons.Filled.Groups
    "share" -> Icons.Filled.Share
    "again" -> Icons.Filled.Refresh
    else -> Icons.Filled.Circle
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun Draw(drawing: Drawing, shown: Shown, modifier: Modifier = Modifier) {
    val part = shown.part; val tones = part.tones; val color = tint(tones); val type = MaterialTheme.typography
    val words = drawing.words(shown); val word = words.firstOrNull().orEmpty()
    @Composable fun Inside() = drawing.inside(shown).forEach { Draw(drawing, it) }
    @Composable fun Words(style: androidx.compose.ui.text.TextStyle, usual: Color) =
        Text(words.joinToString(" "), modifier, style = style, color = color ?: usual, fontStyle = if ("italic" in tones) FontStyle.Italic else null,
            maxLines = if ("brief" in tones) 3 else Int.MAX_VALUE, overflow = TextOverflow.Ellipsis)

    when (part.kind) {
        "section" -> SectionLabel(word, modifier)
        "row" -> KeyValueRow(word, words.getOrElse(1) { "" }, color ?: SemaColors.Ink)
        "say" -> Words(type.bodyMedium, SemaColors.Ink)
        "title" -> Words(type.titleSmall, SemaColors.Ink)
        "large" -> Words(type.titleMedium, SemaColors.Ink)
        "big" -> Words(type.headlineSmall, SemaColors.Ink)
        "small" -> Words(type.labelMedium, SemaColors.InkFaint)
        "dot" -> Box(modifier) { LiveDot(on = word == "1") }
        "panel" -> Panel(modifier, if ("high" in tones) SemaColors.PanelHigh else SemaColors.Panel) {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) { Inside() }
        }
        "stack" -> Column(modifier, verticalArrangement = Arrangement.spacedBy(4.dp)) { Inside() }
        "flow" -> FlowRow(modifier, horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) { Inside() }
        "bar" -> Row(
            if ("apart" in tones) modifier.fillMaxWidth() else modifier,
            horizontalArrangement = if ("apart" in tones) Arrangement.SpaceBetween else Arrangement.spacedBy(8.dp),
            verticalAlignment = if ("top" in tones) Alignment.Top else Alignment.CenterVertically,
        ) { drawing.inside(shown).forEach { Draw(drawing, it, wide(it.part.kind)) } }
        "bubble" -> Column(modifier.fillMaxWidth(), horizontalAlignment = if ("own" in tones) Alignment.End else Alignment.Start) {
            Column(Modifier.widthIn(max = 320.dp).background(if ("own" in tones) SemaColors.PanelHigh else SemaColors.Panel, RoundedCornerShape(10.dp))
                .padding(horizontal = 10.dp, vertical = 7.dp)) { Inside() }
        }
        "chip" -> Row(
            modifier.clip(RoundedCornerShape(6.dp)).background(SemaColors.PanelHigh).padding(horizontal = 7.dp, vertical = 3.dp),
            horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically,
        ) { Text(word, style = type.labelSmall, color = color ?: SemaColors.Body); Inside() }
        "tag" -> (color ?: SemaColors.InkDim).let { c ->
            Text(word, modifier.border(1.dp, c.copy(alpha = 0.5f), RoundedCornerShape(4.dp)).padding(horizontal = 5.dp, vertical = 2.dp), style = type.labelSmall, color = c)
        }
        "touch" -> Column(modifier.clip(RoundedCornerShape(8.dp)).clickable { drawing.act(shown) }.padding(if (shown.part.parts.any { it.kind == "panel" }) 0.dp else 6.dp)) { Inside() }
        "button" -> {
            val size = if ("wide" in tones) modifier.fillMaxWidth() else modifier
            val narrow = PaddingValues(horizontal = 12.dp, vertical = 4.dp)
            if ("quiet" in tones) OutlinedButton({ drawing.act(shown) }, size, contentPadding = narrow) { Text(word, style = type.labelLarge, color = SemaColors.InkDim) }
            else Button(
                { drawing.act(shown) }, size, enabled = "off" !in tones,
                colors = ButtonDefaults.buttonColors(containerColor = if ("chosen" in tones) SemaColors.BodyDim else color ?: SemaColors.Body),
                contentPadding = if ("chosen" in tones) narrow else ButtonDefaults.ContentPadding,
            ) { Text(word, style = type.labelLarge, color = if ("chosen" in tones) SemaColors.Ink else SemaColors.Night) }
        }
        "icon" -> IconButton({ drawing.act(shown) }, modifier) { Icon(icon(word), contentDescription = word, tint = color ?: SemaColors.InkDim) }
        "input" -> OutlinedTextField(
            value = drawing.fields[word].orEmpty(), onValueChange = { drawing.fields[word] = it }, modifier = modifier.fillMaxWidth(),
            placeholder = { Text(words.getOrElse(1) { "" }, color = SemaColors.InkFaint) }, textStyle = type.bodyMedium,
            colors = OutlinedTextFieldDefaults.colors(focusedBorderColor = SemaColors.BodyDim, unfocusedBorderColor = SemaColors.Rule, cursorColor = SemaColors.Body),
            shape = RoundedCornerShape(10.dp), singleLine = "tall" !in tones, maxLines = if ("tall" in tones) 4 else 1,
        )
        "switch" -> Switch(
            checked = !drawing.fields[word].isNullOrBlank(), onCheckedChange = { drawing.fields[word] = if (it) "1" else "" }, modifier = modifier,
            colors = SwitchDefaults.colors(checkedTrackColor = SemaColors.BodyDim),
        )
        "line" -> Box(modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(3.dp)).background(SemaColors.Rule)) {
            val part_ = word.toFloatOrNull()?.takeIf { it > 0f }
            if (part_ != null) Box(Modifier.fillMaxWidth(part_.coerceIn(0.02f, 1f)).height(6.dp).clip(RoundedCornerShape(3.dp)).background(SemaColors.Body))
        }
        "space" -> SpaceView(modifier)
        "rings" -> Rings(drawing.seen.lists[word].orEmpty(), modifier)
        "plan" -> Plan(drawing.seen.lists[word].orEmpty(), modifier)
        "image" -> NetworkImage(word, modifier.fillMaxWidth().height(160.dp).clip(RoundedCornerShape(8.dp)))
        "text" -> Words(type.bodySmall, SemaColors.InkFaint)
        // Any kind this app does not know yet.
        else -> Column(modifier) { if (words.isNotEmpty()) Text(words.joinToString(" "), style = type.bodySmall, color = color ?: SemaColors.InkFaint); Inside() }
    }
}

// In a row, what is written into takes the room that is left; so does running text, which then breaks.
private fun RowScope.wide(kind: String): Modifier = when (kind) {
    "input" -> Modifier.weight(1f)
    "stack", "text" -> Modifier.weight(1f, fill = false)
    else -> Modifier
}

// A room from above, as one eye sees it: the eye below in the middle, looking up the picture, and a dot for each of a
// list by its `ahead` and `right`, in metres.
@Composable
private fun Plan(ones: List<Map<String, String>>, modifier: Modifier) {
    val all = ones.mapNotNull { one -> val a = one["ahead"]?.toFloatOrNull(); val r = one["right"]?.toFloatOrNull(); if (a == null || r == null) null else Triple(one, a, r) }
    if (all.isEmpty()) return
    val far = maxOf(1f, all.maxOf { it.second }); val back = maxOf(0f, all.maxOf { -it.second }); val side = maxOf(0.5f, all.maxOf { kotlin.math.abs(it.third) })
    val measure = androidx.compose.ui.text.rememberTextMeasurer(); val style = MaterialTheme.typography.labelSmall.copy(color = SemaColors.InkDim)
    androidx.compose.foundation.Canvas(modifier.fillMaxWidth().height(260.dp)) {
        val edge = 26.dp.toPx(); val scale = minOf((size.height - 2 * edge) / (far + back), (size.width / 2 - 2 * edge) / side)
        val eye = androidx.compose.ui.geometry.Offset(center.x, size.height - edge - back * scale)
        fun label(text: String, at: androidx.compose.ui.geometry.Offset) = measure.measure(text, style).let {
            drawText(it, topLeft = androidx.compose.ui.geometry.Offset((at.x - it.size.width / 2).coerceIn(0f, maxOf(0f, size.width - it.size.width)), at.y + 6.dp.toPx()))
        }
        for (metre in 1..far.toInt()) drawCircle(SemaColors.Rule, metre * scale, eye, style = androidx.compose.ui.graphics.drawscope.Stroke(1.dp.toPx()))
        for ((one, ahead, right) in all) {
            val at = androidx.compose.ui.geometry.Offset(eye.x + right * scale, eye.y - ahead * scale)
            drawCircle(if (one["here"] == "1") SemaColors.Witness else SemaColors.Body, 5.dp.toPx(), at); label(one["name"].orEmpty(), at)
        }
        drawCircle(SemaColors.InkDim, 5.dp.toPx(), eye); label(all[0].first["by"].orEmpty(), eye)
    }
}

// This phone in the middle and a ring for each of a list, as wide as it is far by its `metres`: how far is
// known, in which direction is not.
@Composable
private fun Rings(ones: List<Map<String, String>>, modifier: Modifier) {
    val far = ones.mapNotNull { one -> one["metres"]?.toFloatOrNull()?.takeIf { it >= 0f }?.let { one["name"].orEmpty() to it } }
    val widest = far.maxOfOrNull { it.second }?.coerceAtLeast(0.5f) ?: return
    val measure = androidx.compose.ui.text.rememberTextMeasurer(); val style = MaterialTheme.typography.labelSmall.copy(color = SemaColors.InkDim)
    androidx.compose.foundation.Canvas(modifier.fillMaxWidth().height(220.dp)) {
        val scale = (size.height / 2 - 22.dp.toPx()) / widest
        drawCircle(SemaColors.Witness, 5.dp.toPx())
        for ((name, metres) in far) {
            val r = (metres * scale).coerceAtLeast(9.dp.toPx())
            drawCircle(SemaColors.Body, r, style = androidx.compose.ui.graphics.drawscope.Stroke(1.5.dp.toPx()))
            val label = measure.measure("$name · %.2f m".format(metres), style)
            drawText(label, topLeft = androidx.compose.ui.geometry.Offset(center.x - label.size.width / 2, center.y - r - label.size.height - 2.dp.toPx()))
        }
    }
}

// tiny URL image loader (no external image lib)
@Composable
private fun NetworkImage(url: String, modifier: Modifier) {
    var seen by remember(url) { mutableStateOf<ImageBitmap?>(null) }
    LaunchedEffect(url) {
        seen = withContext(Dispatchers.IO) {
            try {
                val c = (URL(url).openConnection() as HttpURLConnection).apply { connectTimeout = 5000; readTimeout = 8000 }
                if (c.responseCode in 200..299) android.graphics.BitmapFactory.decodeStream(c.inputStream)?.asImageBitmap() else null
            } catch (e: Exception) { null }
        }
    }
    seen?.let { Image(it, contentDescription = null, modifier = modifier, contentScale = ContentScale.Crop) } ?: Box(modifier.background(SemaColors.PanelHigh))
}

private var player: MediaPlayer? = null
fun playUrl(url: String) {
    try {
        player?.release()
        player = MediaPlayer().apply {
            setDataSource(url)
            setOnPreparedListener { it.start() }
            setOnCompletionListener { it.release(); if (player === it) player = null }
            prepareAsync()
        }
    } catch (e: Exception) { /* the clip's door may have moved; the next look finds it */ }
}
