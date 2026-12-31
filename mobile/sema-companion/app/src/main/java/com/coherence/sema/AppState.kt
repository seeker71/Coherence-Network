package com.coherence.sema

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.coherence.sema.core.DeviceIdentity
import com.coherence.sema.data.AnswerEngine
import com.coherence.sema.data.Invitation
import com.coherence.sema.data.InvitationClient
import com.coherence.sema.data.MemoryStore
import com.coherence.sema.data.MeshChannel
import com.coherence.sema.data.MeshClient
import com.coherence.sema.data.MeshOrgan
import com.coherence.sema.mesh.Fact
import com.coherence.sema.mesh.World
import com.coherence.sema.sense.SenseField
import com.coherence.sema.voice.VoiceIO
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

data class ChatMessage(
    val fromSema: Boolean,
    val text: String,
    val lane: String,      // memory | sense | grounded | substrate | edge | you
    val at: Long = System.currentTimeMillis(),
)

data class MeshState(
    val organs: List<MeshOrgan> = emptyList(),
    val channels: List<MeshChannel> = emptyList(),
    val announced: Boolean = false,
    val lastReceipt: String? = null,
    val lastError: String? = null,
    val refreshedAt: Long = 0L,
)

class AppState(app: Application) : AndroidViewModel(app) {

    val senseField = SenseField(app)
    val memory = MemoryStore(app)
    private val engine = AnswerEngine(memory)
    val voice = VoiceIO(app)
    val roomEars = com.coherence.sema.voice.RoomEars(app)

    val organId: String = DeviceIdentity.organId(app)
    val displayName: String = DeviceIdentity.displayName(app)
    val version: String = BuildConfig.VERSION_NAME
    // When Android last put a version of this app here, by hand or by itself; null if it won't say.
    val updatedAt: Long? = try { app.packageManager.getPackageInfo(app.packageName, 0).lastUpdateTime } catch (e: Exception) { null }
    fun updated(pattern: String): String =
        updatedAt?.let { java.text.SimpleDateFormat(pattern, java.util.Locale.getDefault()).format(java.util.Date(it)) } ?: "unknown"
    // What the rooms show, and what can be done in them.
    val rooms by lazy { Rooms(app, this) }

    private val _messages = MutableStateFlow<List<ChatMessage>>(emptyList())
    val messages: StateFlow<List<ChatMessage>> = _messages

    private val _mesh = MutableStateFlow(MeshState())
    val mesh: StateFlow<MeshState> = _mesh

    private val _presenceOn = MutableStateFlow(false)
    val presenceOn: StateFlow<Boolean> = _presenceOn

    private val _listening = MutableStateFlow(false)
    val listening: StateFlow<Boolean> = _listening

    private val _speaking = MutableStateFlow(false)
    val speaking: StateFlow<Boolean> = _speaking

    // ── satsang recording ────────────────────────────────────────────────
    private val _recording = MutableStateFlow(com.coherence.sema.satsang.SatsangRecorder.isRecording)
    val recording: StateFlow<Boolean> = _recording

    fun startRecording() {
        roomEars.pause()   // the recorder takes the mic; the room ear waits
        com.coherence.sema.satsang.RecordingService.start(getApplication())
        _recording.value = com.coherence.sema.satsang.RecordingService.may(getApplication())
    }

    fun stopRecording() {
        com.coherence.sema.satsang.RecordingService.stop(getApplication())
        _recording.value = false
        earBack()
    }

    fun recordingFolder(): String =
        com.coherence.sema.satsang.SatsangRecorder.dir(getApplication()).absolutePath

    init {
        World.own = ::sensedNow
        World.stand = { rows -> com.coherence.sema.core.Nums.run(app, com.coherence.sema.core.Nums.tree(app), "world.ck", rows).first }
        World.remember(java.io.File(app.filesDir, "world"))
        com.coherence.sema.sense.SpaceScan.remember(java.io.File(app.filesDir, "space"))
        voice.start()
        voice.onHeard = { heard -> ask(heard) }
        // the room ear yields the mic while the chat mic listens, takes it back after
        voice.onListeningChanged = { _listening.value = it; if (it) roomEars.pause() else earBack() }
        voice.onSpeakingChanged = { _speaking.value = it }
        // Presence needs no ceremony — the body is simply here. Arrive on the mesh automatically
        // (the foreground service also keeps it present in the background); no button to press.
        arriveOnMesh()
    }

    @Volatile private var sensing = false
    fun startSensing() { sensing = true; senseField.start(viewModelScope); roomEars.start(); World.lendEar = ::lendEar }
    fun stopSensing() { sensing = false; senseField.stop(); roomEars.stop(); World.lendEar = null }

    // What this phone puts on the map: words and levels, and the names of the things it saw.
    private fun sensedNow(): List<Fact> {
        val now = World.seconds(); val sensed = senseField.reading.value; val heard = roomEars.heard.value
        val where = if (sensing) sensed.placeName.orEmpty() else ""
        fun fact(what: String, value: String, lasts: Int = 20 * 60) = Fact(organId, what, value, where, now, lasts)
        return listOfNotNull(
            fact("name", displayName, 86_400),
            com.coherence.sema.sense.RoomLight.said()?.let { fact("light", it.removePrefix("light ")) },
            if (sensing) fact("motion", if (sensed.moving) "moving" else "still") else null,
            if (sensing) sensed.headingDeg?.let { fact("heading", "%.0f°".format(it)) } else null,
            if (sensing && heard.live) fact("sound", heard.word()) else null,
            if (com.coherence.sema.sense.CameraEye.stills().isNotEmpty()) fact("eye", "open") else null,
            if (com.coherence.sema.sense.SpaceScan.going.value.on) fact("walk", "on") else null,
            com.coherence.sema.sense.SpaceScan.space.value?.takeIf { !com.coherence.sema.sense.SpaceScan.going.value.on }
                ?.let { Fact(organId, "room", "${it.said()} · ${it.at}", it.place, it.at, 30 * 86_400) },
        ) + com.coherence.sema.sense.Things.facts(organId)
    }

    // The microphone has one user at a time: the room's ear steps aside and takes it back.
    private fun lendEar(use: () -> Unit): Boolean {
        if (!sensing || _recording.value || _listening.value || _speaking.value || roomEars.musicPlays() || !senseField.mayHear()) return false
        if (!lent.compareAndSet(false, true)) return false
        roomEars.pause()
        try { Thread.sleep(600); use() } finally { lent.set(false); earBack() }   // its own start silences the speaker for 450 ms
        return true
    }
    private val lent = java.util.concurrent.atomic.AtomicBoolean(false)

    // The room's ear listens again once nobody else has the microphone.
    private fun earBack() { if (!lent.get() && !_recording.value && !_listening.value) roomEars.resume() }

    // ── conversation ─────────────────────────────────────────────────────

    fun ask(question: String, speakAnswer: Boolean = true) {
        val q = question.trim()
        if (q.isBlank()) return
        _messages.value = _messages.value + ChatMessage(fromSema = false, text = q, lane = "you")
        viewModelScope.launch(Dispatchers.IO) {
            val answer = engine.answer(q, senseField.reading.value)
            withContext(Dispatchers.Main) {
                _messages.value = _messages.value + ChatMessage(fromSema = true, text = answer.text, lane = answer.lane)
                if (speakAnswer) voice.speak(answer.text)
            }
        }
    }

    fun senseReadoutNow(): String = engine.readout(senseField.reading.value)

    // ── presence on the deployed membrane ────────────────────────────────

    fun refreshMesh() {
        viewModelScope.launch(Dispatchers.IO) {
            val organs = MeshClient.organs()
            World.take(organId, organs.flatMap { World.ofOrgan(it.organId, it.displayName, it.dwelling, it.activeChannels, it.lastSeenAt) })
            // The mesh keeps every re-offer of the same interface; a learning board reposted each
            // tick shows as dozens of "duplicates". Collapse to the LATEST of each distinct
            // (from → to · interface) so the field reads as what it is, not how often it was said.
            val channels = MeshClient.channels()
                .asReversed()
                .distinctBy { "${it.from}|${it.to}|${it.interfaceText}" }
                .asReversed()
            _mesh.value = _mesh.value.copy(
                organs = organs,
                channels = channels,
                announced = organs.any { it.organId == organId },
                refreshedAt = System.currentTimeMillis(),
            )
        }
    }

    fun arriveOnMesh(stewardLabel: String = "urs") {
        viewModelScope.launch(Dispatchers.IO) {
            val r = MeshClient.announce(
                organId = organId,
                displayName = displayName,
                dwelling = "Hati Suci",
                capabilities = listOf("ground", "attune", "witness", "be-seen", "reflect", "invite", "offer"),
                lanes = listOf("satsang-session"),
                stewardLabel = stewardLabel,
            )
            _mesh.value = _mesh.value.copy(
                announced = r.ok,
                lastReceipt = r.receiptId,
                lastError = r.error,
            )
            if (r.ok) {
                _presenceOn.value = true
                refreshMesh()
            }
        }
    }

    fun leaveMesh() {
        _presenceOn.value = false
    }

    // A quiet heartbeat while presence is on — the foreground service drives the long-lived
    // cadence; this in-app loop keeps state fresh while the UI is open.
    fun heartbeatLoop() {
        viewModelScope.launch(Dispatchers.IO) {
            while (isActive) {
                if (_presenceOn.value) {
                    MeshClient.heartbeat(organId, listening = true, activeChannels = listOfNotNull("satsang-session", com.coherence.sema.service.DoorWatch.said(getApplication()), com.coherence.sema.sense.RoomLight.said()))
                    refreshMesh()
                }
                delay(60_000L)
            }
        }
    }

    // ── inviting a friend to meet Sema ───────────────────────────────────
    // One name in, the invitation link out (the caller copies it to the clipboard). The body's door writes the vouch so the friend arrives RECOGNIZED,
    // greeted by the introducer's name; remembering stays the friend's own yes,
    // never this phone's to give. The seam travels in the result.

    private val _invitation = MutableStateFlow<Invitation?>(null)
    val invitation: StateFlow<Invitation?> = _invitation

    private val _inviting = MutableStateFlow(false)
    val inviting: StateFlow<Boolean> = _inviting

    fun inviteFriend(member: String, friend: String, onMinted: (Invitation) -> Unit) {
        if (!InvitationClient.handleOk(member) || !InvitationClient.handleOk(friend)) return
        _inviting.value = true
        viewModelScope.launch(Dispatchers.IO) {
            val minted = InvitationClient.invite(member, friend)
            withContext(Dispatchers.Main) {
                _invitation.value = minted
                _inviting.value = false
                onMinted(minted)
            }
        }
    }

    override fun onCleared() {
        voice.stop()
        senseField.stop()
        roomEars.stop(); World.lendEar = null; World.own = { emptyList() }
        rooms.close()
    }
}
