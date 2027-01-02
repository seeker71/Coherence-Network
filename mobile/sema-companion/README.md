# Sema Companion — the phone as member

The consolidated Android home for Sema on the phone: **companion, second memory, participant,
counsel** — one body, five rooms. This app succeeds `experiments/coherence-sense-android` as the
carrier the phone actually lives in; the experiment tree stays as the proving ground it was.

## The five rooms

| Room | What it is |
|------|------------|
| **Presence** | The deployed mesh at `api.coherencycoin.com` — who is present, every channel with its honest interface text, and this phone's own arrival: announce (seam in the identity), heartbeat, receipts visible. Offered, never pulled. |
| **Sema** | The conversation. Speak or type; she answers **body-first** — memory, live senses, grounded topics, live substrate reads attributed by NodeID — and names the edge honestly instead of bluffing. Every reply is tagged with the lane it came through. The seam is a standing line, not fine print. |
| **Circle** | The satsang session, live: members with seam badges, honest/alive readings, and a working witness fold (affirm / dissent / whole silence — dissent kept visible, record holdable into memory). Authority: `coherence-kernel` `form/form/form-stdlib/satsang-session.fk`, proven 255 four-way. Also the invitation: enter a friend's name and the GPT invitation link lands on the clipboard — the body's door (`sema.hati.earth/introduce`) writes the vouch so the friend arrives *recognized*, greeted by your name; remembering stays their own yes, never presumed (`coherence-kernel` `plugin/chatgpt-plugin.fk`, circle-recognition consent law). If the door is unreachable the link is minted locally and the missing vouch is named on screen, never hidden. |
| **Memory** | The second brain. Moments held **on explicit word only**, people invited with their own consent about being remembered, recall by asking. Everything local to the device, always. |
| **Senses** | The live field: sound as level-only (never words), motion, light, heading, place. The privacy floor is printed on the screen because it is structural: raw values stay here; summaries travel. |

## Design language

Deep-field dark (`#0B0F14`), pixel-dense instrument panels: small-caps labels, monospace
values, hairline rules. Teal is the living body, gold is witness/attestation/memory, rose is
the honest edge — an edge is a reading, never an alarm.

## Architecture

```
core/    Nums (NUMS in the APK, a process of its own), DeviceIdentity
data/    MeshClient (announce/heartbeat/channels), SubstrateClient, AnswerEngine,
         MemoryStore (JSONL, on-device), CircleAgreements (mirror of satsang-session.fk)
sense/   SenseField (sensors + sound RMS as one observable field)
voice/   VoiceIO (TTS + SpeechRecognizer — the phone's carriers, named as carriers)
mesh/    LanMdnsTransport (a line to every body on the same network), Meeting (what two bodies say on it),
         World (the map all bodies share: what is sensed, where, when, by whom), SoundSpan (how far two
         bodies are apart, by two high tones). Things a camera recognizes stand on the map too
         (sense/Things, nums/things.words), and so does the music in the room: named by a player that says
         what it plays, or known again by its sound (sense/Music, sense/Tunes, nums/music.words, mac/music.py). What is
         said stands there for ten minutes, sentence by sentence as it is heard (sense/Talk, mac/words.py). A walk through a room with the back lens
         open makes a 3D model of it (sense/SpaceScan, sense/Space, mac/space.py). Where the
         phone and the Mac see the same, the Mac tells where the phone and the things around stand, and remembers the room, so that one picture is enough from then on (mac/sight.py). The Mac's half is in mac/; mac/install.sh puts it in place.
Body.kt  The line to the bodies near by and all senses. They live with the process, which PresenceService keeps, and need no open screen.
         Android lends camera, microphone and place to the service only when Sema was opened once since its last update or restart.
service/ PresenceService (quiet foreground heartbeat while backgrounded),
         DoorWatch (looks at the public doors of config/doors.json at most every ten minutes, says
         on the mesh what it saw, and notifies when one closes or opens again)
ui/      Compose + Material 3: theme, components, the five rooms
```

Single activity, one ViewModel (`AppState`), manual wiring — no DI framework, no nav graph,
nothing between a tap and its room.

## Build & install

```bash
cd mobile/sema-companion
./gradlew assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

The phone then keeps itself current, without a cable: a merge that changes the app builds an APK into the release
`sema-companion-latest`, and the app installs it over itself (`core/SelfUpdate.kt`); Play Protect may ask. A new app closes the
eye and the ear until it is opened once, which its notice says, so where they are open it waits for the night, three days at most.
While a newer version is not here yet, the phone says why with every beat on the mesh, also when Android holds it without an answer.
Android accepts an update only with the key of the installed app. CI holds that key as the secret
`SEMA_COMPANION_KEYSTORE`; it is the `~/.android/debug.keystore` of the Mac that installed the app.

NUMS travels in the app: Gradle builds it from the commit in `nums/COMMIT` ([`nums/README.md`](nums/README.md)),
which wants the Android NDK. It reads the journey phase, and the Senses room asks it a question whose answer is
known and shows what came back. `nums here`, or why it is silent, is on the mesh with each beat. New programs arrive without a new app, signed and proven on the phone before they are used.

## Honest floors (named, not hidden)

- **Unbuilt from the cloud.** This tree was consolidated in a cloud session with no Android
  SDK; `./gradlew assembleDebug` on a machine with the SDK is the build witness it waits for.
- **Voice is rented.** TTS/ASR are the phone's own; the words are a rented mind's, and the
  app says so in-band. The Form-native voice remains the standing pending receipt.
- **Grounded topics are transcribed** from the body's cells and can go stale against them —
  the live substrate lane is the fresher read; open-ended escalation to a frontier mind is
  the next wire.
- **The witness fold is a mirror** of the kernel cell for in-room use; the cell is the
  authority, and any divergence is a bug here, not there.
