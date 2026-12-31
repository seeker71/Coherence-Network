package com.coherence.sema.ui

// Draws what a NUMS program says of a room (nums/rooms.words). Which lines there are, their words and
// their order are the program's; only the four kinds of line are the app's. An unknown kind is drawn as text.

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.repeatOnLifecycle
import com.coherence.sema.AppState
import com.coherence.sema.core.Nums
import com.coherence.sema.ui.theme.SemaColors
import kotlinx.coroutines.delay

@Composable
fun PocketLines(state: AppState, room: String) {
    val rooms by state.rooms.collectAsState()
    val silent by state.numsSilent.collectAsState()
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    LaunchedEffect(lifecycle) {
        // Only while someone looks.
        lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) { while (true) { state.askRooms(); delay(3_000) } }
    }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        for (group in groups(rooms[room].orEmpty())) {
            group.first?.let { SectionLabel(it) }
            if (group.second.isNotEmpty()) Panel { group.second.forEach { Line(it) } }
        }
        if (silent.isNotEmpty()) Panel { Line(Nums.Line("text", listOf("NUMS is silent: $silent"))) }
    }
}

// A section line begins a group; what follows it belongs to it.
private fun groups(lines: List<Nums.Line>): List<Pair<String?, List<Nums.Line>>> {
    val groups = mutableListOf<Pair<String?, MutableList<Nums.Line>>>()
    for (line in lines) {
        if (line.kind == "section") groups.add(line.words.firstOrNull() to mutableListOf())
        else { if (groups.isEmpty()) groups.add(null to mutableListOf()); groups.last().second.add(line) }
    }
    return groups
}

@Composable
private fun Line(line: Nums.Line) {
    val words = line.words
    when {
        line.kind == "row" && words.size >= 2 -> KeyValueRow(words[0], words[1])
        line.kind == "quiet" && words.size >= 2 -> KeyValueRow(words[0], words[1], SemaColors.InkDim)
        else -> Text(words.joinToString(" "), style = MaterialTheme.typography.bodySmall, color = SemaColors.InkFaint)
    }
}
