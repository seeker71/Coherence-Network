package com.coherence.sema

// What stands behind the rooms: the texts, lists and numbers this phone holds, the fields a person fills,
// and the few things a room can do. What a room shows of them, and in which words, its NUMS program decides.

import android.app.Application
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.snapshotFlow
import androidx.lifecycle.viewModelScope
import com.coherence.sema.core.Hearing
import com.coherence.sema.core.Interpreting
import com.coherence.sema.core.Nums
import com.coherence.sema.core.Part
import com.coherence.sema.core.Pocket
import com.coherence.sema.core.Room
import com.coherence.sema.core.Self
import com.coherence.sema.core.SelfUpdate
import com.coherence.sema.data.CircleAgreements
import com.coherence.sema.data.InvitationClient
import com.coherence.sema.data.Member
import com.coherence.sema.data.MemberKind
import com.coherence.sema.data.Moment
import com.coherence.sema.data.Person
import com.coherence.sema.data.RecogBoard
import com.coherence.sema.data.RecogDomain
import com.coherence.sema.data.RecognitionClient
import com.coherence.sema.data.TrainingBoard
import com.coherence.sema.data.Verdict
import com.coherence.sema.data.Voice
import com.coherence.sema.mesh.World
import com.coherence.sema.sense.Music
import com.coherence.sema.sense.Players
import com.coherence.sema.sense.RoomLight
import com.coherence.sema.sense.SpaceScan
import com.coherence.sema.sense.Talk
import com.coherence.sema.sense.Tunes
import com.coherence.sema.voice.LiveTranslator
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.conflate
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.merge
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

private const val API = "https://api.coherencycoin.com"

class Rooms(private val app: Application, private val state: AppState) {
    data class Seen(val texts: Map<String, String> = emptyMap(), val lists: Map<String, List<Map<String, String>>> = emptyMap())
    private data class Held(val people: List<Person> = emptyList(), val moments: List<Moment> = emptyList())

    // What a person has typed, switched or chosen, by name.
    val fields = mutableStateMapOf<String, String>()
    private val _shown = MutableStateFlow("sema")   // the conversation is home
    val shown: StateFlow<String> = _shown
    private val _door = MutableStateFlow("sema")
    val door: StateFlow<String> = _door

    private val _said = MutableStateFlow<Map<String, List<Part>>>(emptyMap())
    val said: StateFlow<Map<String, List<Part>>> = _said
    private val _silent = MutableStateFlow("")
    val silent: StateFlow<String> = _silent

    private val held = MutableStateFlow(Held())
    private val board = MutableStateFlow<RecogBoard?>(null)
    private val gathered = MutableStateFlow<Map<String, List<Map<String, String>>>>(emptyMap())
    private val unreached = MutableStateFlow<Set<String>>(emptySet())
    private val nextLook = java.util.concurrent.ConcurrentHashMap<String, Long>()
    private val translations = mutableStateMapOf<String, String>()
    private val translator = lazy { LiveTranslator(app) }

    val seen: StateFlow<Seen> = merge(
        state.mesh, state.messages, state.invitation, held, board, gathered, unreached, World.heard, com.coherence.sema.sense.Things.seen, Music.now, Tunes.known, Talk.said, SpaceScan.going, SpaceScan.space, Self.seen, snapshotFlow { translations.toMap() },
        // Loudness and heading move many times a second and stand in no text.
        state.roomEars.heard.map { it.copy(rmsDb = 0f) }.distinctUntilChanged(),
        state.senseField.reading.map { Triple(it.placeName, it.latitude, it.longitude) }.distinctUntilChanged(),
    ).conflate().map { see() }.stateIn(state.viewModelScope, SharingStarted.WhileSubscribed(5_000), Seen())

    // ── what is known ────────────────────────────────────────────────────

    private fun circle() = listOf(Member("you", MemberKind.HUMAN), Member("sema", MemberKind.AGENT, seamNamed = true)) +
        held.value.people.map { Member(it.name, MemberKind.HUMAN) }

    private fun see(): Seen {
        val mesh = state.mesh.value; val sensed = state.senseField.reading.value; val heard = state.roomEars.heard.value
        val invited = state.invitation.value; val door = RecognitionClient.endpoint(mesh.channels); val known = board.value
        val stamp = SimpleDateFormat("MMM d · HH:mm", Locale.US); val clock = SimpleDateFormat("HH:mm", Locale.US)
        val world = World.now(); fun called(organ: String) = world.firstOrNull { it.by == organ && it.what == "name" }?.value ?: organ
        fun yes(is_: Boolean) = if (is_) "1" else ""
        val lat = sensed.latitude; val lon = sensed.longitude
        fun line(text: String) = mapOf("text" to text, "translated" to translations[text].orEmpty())
        fun people(of: RecogDomain?) = of?.known.orEmpty().map { mapOf("person" to it.person, "n" to "${it.n}") }
        fun pool(of: RecogDomain?, url: (String, String) -> String) = of?.pool.orEmpty().map { s ->
            mapOf("id" to s.id, "url" to url(door.orEmpty(), s.id), "near" to (s.nearestScore?.let { "nearest %.2f".format(it) } ?: s.id.take(8)))
        }
        return Seen(
            mapOf(
                "version" to state.version, "updated" to state.updated("d MMM yyyy, HH:mm"), "updated-short" to state.updated("d MMM HH:mm"),
                "phone" to state.displayName, "organ" to state.organId, "error" to mesh.lastError.orEmpty(),
                "walk-note" to SpaceScan.going.value.note, "room-size" to SpaceScan.space.value?.takeIf { it.cells >= 500 }?.said().orEmpty(),
                "room-at" to SpaceScan.space.value?.let { stamp.format(Date(it.at * 1000)) }.orEmpty(),
                "place" to sensed.placeName.orEmpty(), "fix" to if (lat != null && lon != null) "%.4f, %.4f".format(lat, lon) else "",
                "partial" to heard.partial, "heard-note" to heard.note,
                "board-door" to door.orEmpty(), "board" to yes(known != null),
                "unreached" to unreached.value.joinToString(","),
                "vouched" to yes(invited?.vouched == true), "invited" to invited?.friend.orEmpty(), "link" to invited?.link.orEmpty(),
                "invitation" to invited?.message.orEmpty(), "invitation-seam" to invited?.seam.orEmpty(),
            ) + Self.seen.value.texts,
            mapOf(
                "organs" to mesh.organs.map { mapOf("name" to it.displayName.ifBlank { it.organId }, "listening" to yes(it.listening),
                    "dwelling" to it.dwelling.ifBlank { "—" }, "state" to it.discoveryState, "offers" to it.capabilities.joinToString(" · "),
                    "seen" to it.lastSeenAt.take(19).replace('T', ' ')) },
                "bodies" to world.groupBy { it.by }.map { (by, facts) -> mapOf("name" to called(by), "here" to yes(by == state.organId),
                    "where" to facts.maxByOrNull { it.at }!!.let { f -> facts.firstOrNull { it.where.isNotBlank() && it.at == f.at }?.where.orEmpty() },
                    "senses" to facts.filter { it.what != "name" && it.what != "room" && World.greets(it.what) && !it.what.startsWith("apart ") && !it.what.startsWith("line ") }.joinToString(" · ") { "${it.what} ${it.value}" },
                    "at" to clock.format(Date(facts.maxOf { it.at } * 1000))) },
                "things" to world.filter { it.what.startsWith("thing ") }.groupBy { it.what }.values.sortedByDescending { of -> of.maxOf { it.at } }.map { of ->
                    mapOf("name" to of[0].what.removePrefix("thing "), "said" to of.joinToString(" · ") { "${called(it.by)}: ${it.value}" },
                        "at" to clock.format(Date(of.maxOf { it.at } * 1000))) },
                "music" to world.filter { it.what == "music" }.sortedByDescending { it.at }.map { f ->
                    mapOf("name" to f.value.substringBefore(" · "), "said" to listOf(called(f.by), f.value.substringAfter(" · ", "")).filter { it.isNotBlank() }.joinToString(" · "),
                        "at" to clock.format(Date(f.at * 1000)), "tune" to if (f.by == state.organId) Music.now.value?.unnamed.orEmpty() else "") },
                "talk" to world.filter { it.what.startsWith("said ") }.sortedByDescending { it.at }.take(12).map { f ->
                    mapOf("text" to f.value, "name" to called(f.by), "where" to f.where, "at" to SimpleDateFormat("HH:mm:ss", Locale.US).format(Date(f.at * 1000))) },
                // Where another body sees things stand, from where it stands itself: "2.2 m ahead, 0.4 m left, 0.3 m up".
                "stands" to world.filter { it.what.startsWith("stands ") }.sortedByDescending { it.at }.map { f ->
                    val what = f.what.removePrefix("stands "); val parts = World.place(f.value)
                    mapOf("name" to if (what == state.organId) "this phone" else called(what), "by" to called(f.by), "said" to f.value, "here" to yes(what == state.organId),
                        "ahead" to "${parts.first}", "right" to "${parts.second}", "at" to clock.format(Date(f.at * 1000))) },
                "standing" to SpaceScan.space.value?.let { room -> room.stands.map { mapOf("name" to if (it.kind == "body") called(it.name) else it.name, "body" to yes(it.kind == "body"),
                    "high" to "%.1f m up".format(maxOf(0f, it.at.y - room.floor)), "sure" to if (it.kind == "body") "to about %.0f cm".format(it.sure * 100) else "%.0f%%".format(it.sure * 100)) } }.orEmpty(),
                "apart" to world.filter { it.what.startsWith("apart ") }.mapNotNull { f ->
                    val to = f.what.removePrefix("apart "); val other = if (to == state.organId) f.by else if (f.by == state.organId) to else return@mapNotNull null
                    mapOf("name" to called(other), "metres" to f.value.removeSuffix(" m"), "at" to clock.format(Date(f.at * 1000))) },
                "channels" to mesh.channels.map { mapOf("from" to it.from, "to" to it.to, "protocol" to it.protocol, "status" to it.status, "about" to it.interfaceText) },
                "messages" to state.messages.value.map { mapOf("text" to it.text, "lane" to it.lane, "own" to yes(!it.fromSema)) },
                "members" to circle().map { mapOf("name" to it.name, "seam" to if (it.kind == MemberKind.AGENT) (if (it.seamNamed) "seam named" else "seam hidden") else "") },
                "people" to held.value.people.map { mapOf("name" to it.name, "remembered" to yes(it.consentRemembered), "at" to stamp.format(Date(it.invitedAt))) },
                "moments" to held.value.moments.map { mapOf("text" to it.text, "source" to it.source, "at" to stamp.format(Date(it.at))) },
                "domains" to TrainingBoard.from(mesh.channels).map { d -> mapOf("name" to d.name, "state" to d.state, "samples" to "${d.samples}", "target" to "${d.target}",
                    "progress" to "${d.progress}", "parity" to (d.parity?.let { "%.0f".format(it * 100) } ?: ""), "stream" to d.stream.joinToString(",")) },
                "heard" to heard.lines.map(::line),
                "recent" to heard.lines.takeLast(4).asReversed().map(::line),
                "languages" to listOf("pt" to "Português", "en" to "English", "id" to "Indonesia", "es" to "Español", "de" to "Deutsch")
                    .map { mapOf("code" to it.first, "label" to it.second) },
                "known-voices" to people(known?.speakers), "known-faces" to people(known?.faces),
                "pool-voices" to pool(known?.speakers, RecognitionClient::voiceUrl), "pool-faces" to pool(known?.faces, RecognitionClient::faceUrl),
            ) + Self.seen.value.lists + gathered.value,
        )
    }

    private fun numbers(): Map<String, Int?> {
        val sensed = state.senseField.reading.value; val light = RoomLight.seen.value; val heard = state.roomEars.heard.value; val circle = circle()
        val record = CircleAgreements.witness(circle.map { Voice(it, when (fields["verdict.${it.name}"]) {
            "affirm" -> Verdict.AFFIRM; "dissent" -> Verdict.DISSENT; else -> Verdict.SILENT }) })
        fun yes(is_: Boolean) = if (is_) 1 else 0
        return mapOf(
            "glass" to light.atGlass()?.toInt(), "eye" to light.byEye(System.currentTimeMillis())?.toInt(), "speed" to sensed.speedKmh()?.toInt(),
            "moving" to yes(sensed.moving), "heading" to sensed.headingDeg?.toInt(), "millis" to millis,
            "app-version" to BuildConfig.VERSION_CODE, "pocket-version" to Nums.version(Nums.tree(app)),
            "announced" to yes(state.mesh.value.announced), "speaking" to yes(state.speaking.value), "listening" to yes(state.listening.value),
            "players" to yes(Players.allowed(app)), "tunes" to Tunes.known.value.size, "tunes-named" to Tunes.known.value.count { it.named },
            "walking" to yes(SpaceScan.going.value.on), "cubes" to (SpaceScan.space.value?.cells ?: 0), "spans" to SpaceScan.going.value.heard,
            "recording" to yes(state.recording.value), "inviting" to yes(state.inviting.value),
            "honest" to yes(CircleAgreements.honest(circle)), "alive" to yes(CircleAgreements.alive(circle)),
            "heard-live" to yes(heard.live), "heard-ready" to yes(heard.available),
            "tally-affirm" to record.affirmed, "tally-dissent" to record.dissented,
        ) + Self.seen.value.numbers
    }

    // ── asking the programs ──────────────────────────────────────────────

    private var millis: Int? = null
    private val asked = HashMap<String, Any>()

    // While someone looks: ask the frame and the room shown again whenever something they use has moved.
    suspend fun stay(): Unit = withContext(Dispatchers.IO) {
        coroutineScope {
            launch { shown.collectLatest { while (true) { remind(); recognize(); gather(); itself(); delay(2_000) } } }
            launch { snapshotFlow { fields["translate"] to fields["language"] }.collect { translations.clear() } }
            merge(
                flow { while (true) { emit(Unit); delay(3_000) } }, seen, shown, state.speaking, state.listening, state.recording, state.inviting,
                snapshotFlow { fields.toMap() },
            ).conflate().collect { translate(); try { ask("frame"); ask(shown.value) } catch (e: java.io.IOException) { _silent.value = "${e.message}" } }
        }
    }

    private fun ask(room: String) {
        val tree = Nums.tree(app)
        fun lines(name: String) = java.io.File(tree, name).readLines().filter { it.isNotBlank() }
        if (asked["tree"] != tree.path) {
            // Each room's first proof is what it says with nothing known yet; it stands until NUMS has answered.
            val first = Pocket.proofs(java.io.File(tree, "proofs").readText()).filter { it.first.startsWith("rooms/") }.distinctBy { it.first }
                .mapNotNull { Room.rooms(it.third) }.fold(emptyMap<String, List<Part>>()) { all, some -> all + some }
            asked.clear(); asked["tree"] = tree.path
            say(if (_said.value.isEmpty()) first else first + _said.value.filterKeys { it in first })
        }
        val now = seen.value; val names = lines("readings")
        val given = Room.given(names, numbers(), now.texts, fields.toMap(), now.lists, InvitationClient::handleOk)
        val uses = lines("uses").firstOrNull { it.startsWith("$room ") }?.split(" ").orEmpty().toSet()
        // How long the last answer took is told, and is no reason to ask again.
        val moved = names.zip(given).filter { it.first in uses && it.first != "millis" }
        if (asked[room] == moved) return
        val from = System.nanoTime()
        val (answer, why) = Nums.run(app, tree, "rooms/$room.ck", Nums.readingBytes(given))
        millis = ((System.nanoTime() - from) / 1_000_000).toInt()
        val rooms = answer?.let { Room.rooms(it) }
        if (rooms != null) { asked[room] = moved; say(_said.value + rooms) }
        _silent.value = if (rooms != null) "" else why.ifEmpty { "said ${answer?.take(90)}" }
    }

    private fun say(rooms: Map<String, List<Part>>) {
        // (start name value) is what a field holds until someone changes it.
        for (part in rooms.values.flatten()) if (part.kind == "start" && part.words.size == 2) fields.putIfAbsent(part.words[0], part.words[1])
        _said.value = rooms
    }

    private fun remind() { held.value = Held(state.memory.people(), state.memory.moments()) }

    private fun recognize() {
        if (shown.value != "recognize") return
        val door = RecognitionClient.endpoint(state.mesh.value.channels)
        if (door == null) board.value = null else RecognitionClient.board(door)?.let { board.value = it }
    }

    // The room `self` shows this body to itself: read as someone looks, and the GPU is asked once for each set of programs.
    private fun itself() {
        if (shown.value != "self") return
        Self.look(app); Self.compile(app)
    }

    // (from name path list) in the room shown: a list our API answers there. It is kept for when there is no network,
    // and looked for again after five minutes, or after half a minute where nothing came.
    private fun gather() {
        for (part in _said.value[shown.value].orEmpty()) if (part.kind == "from" && part.words.size == 3) {
            val (name, path, list) = part.words
            if (!path.startsWith("/api/") || !name.matches(Regex("[a-z][a-z-]*"))) continue
            val kept = java.io.File(app.filesDir, "from/$name")
            if (name !in gathered.value && kept.exists()) Room.ones(kept.readText(), list)?.let { gathered.value += name to it }
            val now = android.os.SystemClock.elapsedRealtime()
            if (now < (nextLook[name] ?: 0)) continue
            val answer = SelfUpdate.fetch(API + path); val ones = answer?.let { Room.ones(it, list) }
            nextLook[name] = now + if (ones != null) 300_000 else 30_000
            if (ones != null) {
                kept.parentFile?.mkdirs(); kept.writeText(answer)
                gathered.value += name to ones; unreached.value -= name
            } else unreached.value += name
        }
    }

    private fun send(what: Intent) = try { app.startActivity(what.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) } catch (e: android.content.ActivityNotFoundException) { }

    private fun translate() {
        if (shown.value != "transcript" || fields["translate"].isNullOrBlank()) return
        val to = fields["language"]?.takeIf { it.isNotBlank() } ?: return
        translator.value.setTarget(to)
        for (line in state.roomEars.heard.value.lines) if (translations.putIfAbsent(line, "…") == null)
            translator.value.translate(line) { out -> if (fields["language"] == to) translations[line] = out }
    }

    fun close() { if (translator.isInitialized()) translator.value.close() }

    // ── what a room can do ───────────────────────────────────────────────

    fun enter(room: String) { _door.value = room; _shown.value = room }
    fun back() { _shown.value = _door.value }

    // Does one thing, and says whether what comes after it in the program still holds.
    fun act(what: List<String>): Boolean {
        fun word(i: Int) = what.getOrElse(i) { "" }.trim()
        val door = RecognitionClient.endpoint(state.mesh.value.channels)
        fun mac(ask: (String) -> RecogBoard?) { if (door != null) state.viewModelScope.launch(Dispatchers.IO) { ask(door)?.let { board.value = it } } }
        fun hold(keep: () -> Unit) { state.viewModelScope.launch(Dispatchers.IO) { keep(); remind() } }
        when (what.firstOrNull()) {
            "need" -> return word(1).isNotEmpty()
            "set" -> fields[word(1)] = word(2)
            "open" -> _shown.value = word(1)
            "close" -> back()
            "ask" -> state.ask(word(1), speakAnswer = false)
            "listen" -> state.voice.listenOnce()
            "quiet" -> state.voice.quiet()
            "players" -> send(Players.ask())
            "name-tune" -> if (word(2).isNotEmpty()) state.viewModelScope.launch(Dispatchers.IO) { Music.named(word(1), word(2)) }
            "walk" -> SpaceScan.start(app)
            "stop-walk" -> SpaceScan.stop()
            "record" -> state.startRecording()
            "stop-record" -> state.stopRecording()
            "remember" -> if (word(1).isNotEmpty()) hold { state.memory.remember(word(1), source = word(2).ifEmpty { "told" }) }
            "invite" -> if (word(1).isNotEmpty()) hold { state.memory.invite(word(1), consentRemembered = word(2) == "1") }
            "introduce" -> state.inviteFriend(word(1), word(2)) {
                (app.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager).setPrimaryClip(ClipData.newPlainText("invitation", it.link))
            }
            "assign" -> if (word(3).isNotEmpty()) mac { RecognitionClient.assign(it, word(1), word(2), word(3)) }
            "release" -> mac { RecognitionClient.release(it, word(1), word(2)) }
            "visit" -> if (Regex("https?://.+").matches(word(1))) send(Intent(Intent.ACTION_VIEW, Uri.parse(word(1))))
            "share" -> if (word(1).isNotEmpty())
                send(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, word(1)), null))
            "again" -> nextLook.remove(word(1))
            "fetch-hearing" -> state.viewModelScope.launch(Dispatchers.IO) { Hearing.fetch(app); Self.look(app) }
            "fetch-interpreting" -> state.viewModelScope.launch(Dispatchers.IO) { Interpreting.fetch(app); Self.look(app) }
            "compile" -> state.viewModelScope.launch(Dispatchers.IO) { Self.compile(app, again = true); Self.look(app) }
            "play" -> com.coherence.sema.ui.playUrl(word(1))
        }
        return true
    }
}
