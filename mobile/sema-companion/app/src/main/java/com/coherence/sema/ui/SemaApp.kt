package com.coherence.sema.ui

// The house around the rooms: a head, the room someone is in, and a door to each. NUMS programs say
// what stands in all of them (nums/rooms); a room opened from another takes the whole screen.

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.repeatOnLifecycle
import com.coherence.sema.AppState
import com.coherence.sema.core.Part
import com.coherence.sema.ui.theme.SemaColors

@Composable
fun SemaApp(state: AppState) {
    val rooms = state.rooms
    val shown by rooms.shown.collectAsState()
    val door by rooms.door.collectAsState()
    val said by rooms.said.collectAsState()
    val seen by rooms.seen.collectAsState()
    val drawing = Drawing(rooms, seen)

    // Only while someone looks.
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    LaunchedEffect(lifecycle) { lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) { rooms.stay() } }
    BackHandler(enabled = shown != door) { rooms.back() }

    Scaffold(
        containerColor = SemaColors.Night,
        topBar = {
            if (shown == door) Column(Modifier.padding(horizontal = 14.dp, vertical = 10.dp)) { drawing.open(said["head"].orEmpty()).forEach { Draw(drawing, it) } }
        },
        bottomBar = {
            if (shown == door) Doors(said["doors"].orEmpty(), door) { rooms.enter(it) }
        },
    ) { padding ->
        Column(Modifier.fillMaxSize().padding(padding)) { key(shown) { RoomView(rooms, shown) } }
    }
}

// Seven doors share a narrow screen: a name stays whole on one line, and colour says which is open.
@Composable
fun Doors(said: List<Part>, open: String, enter: (String) -> Unit) = NavigationBar(containerColor = SemaColors.Panel, tonalElevation = 0.dp) {
    for ((id, name, sign) in said.filter { it.kind == "door" && it.words.size == 3 }.map { it.words }) NavigationBarItem(
        selected = open == id,
        onClick = { enter(id) },
        icon = { Icon(icon(sign), contentDescription = null) },
        label = { Text(name, style = MaterialTheme.typography.labelMedium.copy(letterSpacing = 0.sp), maxLines = 1, softWrap = false, overflow = TextOverflow.Visible) },
        colors = NavigationBarItemDefaults.colors(
            selectedIconColor = SemaColors.Body,
            selectedTextColor = SemaColors.Body,
            unselectedIconColor = SemaColors.InkFaint,
            unselectedTextColor = SemaColors.InkFaint,
            indicatorColor = Color.Transparent,
        ),
    )
}
