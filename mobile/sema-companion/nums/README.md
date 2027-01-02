# NUMS on the phone

`ck`, the seed of NUMS, is part of the app. What it runs is data and arrives by itself: a change here reaches
the phone with its next beat (about 15 minutes), without a new app and without a tap.

- `*.words` and `rooms/*.words` are the programs. `build.sh OUT` reads them into nodes with NUMS from [coherence-seed](https://github.com/seeker71/coherence-seed)
  at `COMMIT`, builds `ck` for the phone as `libck.so`, asks the programs their `proofs` and packs `pocket.zip`.
  Gradle runs it for the app. It wants a C compiler, `openssl`, `zip` and the Android NDK; `SEED=<checkout>` takes a local checkout.
- `proofs`: a program, what it is given in hex, and how its answer begins. They travel along, and the phone
  asks them before it takes new programs. If one answers otherwise, the old programs stay and the mesh hears why.
- `sign.sh` signs the bundle with the app's own key. The phone takes nothing else (`core/Pocket.kt`).
- `needs` names the `ck` the programs were made with, and `draws`. When `bootstrap/ck.c` changes at a new `COMMIT`, the phone waits
  for an app that carries it: run the workflow `sema-companion-apk` by hand.

## Rooms

Every screen of the app is drawn from a program in `rooms/`. `frame.words` says the head and the doors, the others one room each.
Text, order, colours, conditions and what a tap does are changed here, without a new app. A room is `(tuple "room" name part ..)`, a part
`(tuple "kind tone .." words .. numbers .. parts ..)`. In the words, `%` takes the part's next number and `{name}` a text the app knows; of a list, the one at hand.

| kinds | |
|---|---|
| `section` `row` `text` `say` `title` `large` `big` `small` | words; `row` has a label and a value |
| `panel` (`high`) `bar` (`apart`, `top`) `stack` `flow` `bubble` (`own`) `chip` `tag` | what holds other parts, or a word in a frame |
| `dot` `line` `icon` `image` | on for 1; how full, 0 to 1; by name; by address |
| `space` | the room as this phone walked it, in 3D; a finger turns it |
| `rings` | a list, each a ring around this phone as wide as its `metres` |
| `plan` | a list from above, each at its `ahead` and `right` in metres, seen from the eye that tells it |
| `input` (`tall`) `switch` | a field, by name, and a hint |
| `button` (`wide`, `quiet`, `chosen`, `off`) `touch` | what is done stands inside as `(tuple "do" what words ..)` |
| `each` list, `when` / `unless` name, `is` / `isnt` name value | their parts stand for each of a list, or by what a name holds |
| `top` `foot` `follow` list or text .., `start` field value, `from` list path name | stays in place; moves to the end as they change; what a field holds at first; a list out of an answer of our API (`/api/..`), its members by name, a moment also as `NAME-day` |

Tones for all: `body` `witness` `edge` `ink` `dim` `faint` `italic`, `brief` for three lines at most. A kind the app does not know is drawn as text.
What can be done: `set` field value, `need` words (else the rest is left), `open` room, `close`, `ask`, `listen`, `quiet`, `record`, `stop-record`,
`compile` (asks the GPU again), `players` (opens where Android asks whether the players may tell what they play), `name-tune` id words, `fetch-hearing` (brings the language pack), `fetch-interpreting` (brings the weights of the translator), `remember` text source, `invite` name consent, `introduce` member friend, `visit` address, `share` words, `again` list, `assign` domain id person, `release` domain person, `play` address.
The texts and lists are in `Rooms.kt`, one name each.

`readings` names the numbers a program can use, in the order they are given: whole numbers of four bytes, all ones where nothing is read.
A program writes the name and `build.sh` finds its place. `count-LIST`, `field-FIELD`, `fact-TEXT` and `handle-FIELD` work for any list, field or
text the app has: a new one is a line in `readings`, no new app. The app asks a program again when a reading it uses has moved.

The proofs of the rooms are made by `build.sh`: what each says as the app opens, with nothing read, with zeros, ones and each reading its place.
The first is also what stands on the screen before NUMS has answered. `RoomTest` holds each of them against what the app knows.
`draws` is the number of the kinds and names above. When the app learns a new one and a program uses it, raise it: phones with the app before then wait for the new one.

## World

`world.words` is the rule of the shared map (`mesh/World.kt`, `mac/world.py`): which facts stand. It is given the moment now and three
empty numbers, then for each fact who, what, when and for how many seconds, whole numbers of four bytes. It answers the rows that stand, counted from 1: of what one body says of
one thing the newest, unless its time is over or it lies more than two minutes ahead. Every body asks the same program.

## Things

`things.words` is the vocabulary of what the eyes recognize: each row is one thing, first the word every body of the mesh uses, then the
other names it goes by in the recognizers of the phone and the Mac, small letters, blanks between words. A name that is in no row is left out.

## Where things stand

Two eyes that see the same things can tell where they stand, and with that a room begins: some two thousand points that stood out in both pictures,
how each looks and where it is (`mac/sight/room.swift`). From then on one picture is enough to tell where its eye was. Each picture that is placed
makes the points it shows more exact and adds new ones. So no sound is needed again, nor a picture of the Mac's own; music may play, and a Mac that was
moved finds itself. The eyes tell every direction but no length: the length is the distance measured by sound, the middle of all measured in that room.
Rooms are files beside `mac/sight.py` on the Mac, which hold points and looks, not pictures.

For the distance each plays a tone of 50 ms, 15 to 19 kHz, and hears both (`mac/span.py`, `mesh/SoundSpan.kt`). The phone hands the Mac the 1.8 s it heard
(`sound|ear`), and the Mac looks through both recordings: where one hears the other clearly, that tells where a faint tone must lie in the other. So how well it is found
needs no new app. The Mac plays its tone at a volume of 75 and then puts back what was set, where nothing else plays and only its own speakers hear it.

Facts `stands NAME` say it from the Mac's eye, "2.2 m ahead, 0.4 m left, 0.3 m up", for the phone and for each thing that was named, and the room `world`
draws them from above. The phone's compass gives the Mac its heading. Each round of `mac/world.py` does this, and `world.py stay` does it with every new
picture the phone took of itself. Where it is not sure, it says why and places nothing. macOS does not tell how wide the Mac's lens is: that is found
from views with depth in them, and after three it is known. Where it does not come out of the first pair, a usual lens is taken, and only if a
sixth more or less would not turn the answer by more than 10 degrees. What lies on people is left out, since they move: macOS finds them (`still` in
`mac/sight/marks.swift`).

Where nearly all that both see lies on one wall, many stands fit the same pairs. Then what is known of rooms decides (`mac/sight/wall.swift`): a wall stands
upright, the phone feels which way is up, and the Mac does not lean to a side. Its lens, its tilt and the wall are the same for each picture of the phone, so
where one leaves it open `world.py` takes up to four more, and they decide together. Measured on 40 fresh made-up rooms with one wall, four pictures each: 18
begun, 3 degrees off in the middle and 5.6 at most, where the general way with one picture was sure of 6 and wrong by 10 to 38 degrees in 3 of them. Of 40 fresh rooms with depth 38 were begun, 2.2 at most.

The first real room, 2027-01-02, one wall with someone before it and the phone in the hand, 0.79 m away by sound: five pictures of the phone within 20 seconds,
each asked with the others, put it 0.7 m ahead, 0.1 to 0.2 m right and 0.3 m up, and the wall 3.1 m ahead. Once begun with one of them, each other picture alone
said the same to 0.1 m. Nobody has checked it with a tape.
A first pair with something else large that moves can still be wrong while the Mac's lens is not known: in 80 made-up
rooms with such a thing 59 were begun, 12 of them more than 10 degrees off.

Measured on 2027-01-02 on made-up rooms, drawn with noise and the compression of a photo, the lens told 1 % wrong and the way up 0.7 degrees, in 20 rooms no
limit was chosen by:

| | rooms begun | pictures placed after | off, middle | nine of ten within | most |
|---|---|---|---|---|---|
| nobody moves | 13 of 14 | 182 of 182 | 5 to 6 cm | 10 cm | 29 cm |
| someone walks through | 3 of 6 | 42 of 42 | 7 cm | 11 cm | 20 cm |

It says itself how far it may be off, and was within that in 96 to 100 of 100. One picture takes 0.7 seconds. None of 90 questions with pictures of
other rooms was taken for a known one. With someone walking through it mostly waits for a better pair to begin with; 17 of 30 such pairs were taken, at most
2.7 degrees off. A room that shows nothing but one flat wall is not begun. How a real room does is not measured yet.

## Music

`music.words` judges what an ear heard for twelve seconds. It is given twelve numbers: nine measures (`sense/Tune.kt` and `mac/tune.swift` say
which), how sure a recognizer is that it is music, in thousandths (all ones where there is none, as on the phone), how many marks fell in step
with the piece that fits best, and with the next best of another name. It answers `(tuple music beats known)`: 1 for music; its beats a minute, or 0
where they are not clear; 1 where it is surely that piece. A piece is known by sixteen marks in step, and twice as many as the next.

The marks are pairs of pitches that stand out and the time between them. `tune-proof` holds the measures and marks of one made recording; the
phone's tests and `mac/install.sh` are held against it, so that a piece one body learned is known to the other.

Measured on 2027-01-02 with 322 pieces mixed from Apple's loops, 242 of them learned whole, in takes of twelve seconds: 186 of 200 known again through echo,
noise or a voice as loud as the music (clean 50 of 50, room 49, noise 45, voice 42), none of them called by a wrong name, and none of 152 others (pieces never
learned, speech, noise) taken for a known one. With ten marks it would be 188, and one wrong name. A phone hears less than that: soft music across a room
drowned in what its microphone hums, and was not known. Whether
it is music at all, by the phone's rule on recordings it had not seen: 290 of 320 takes of music, 168 of 173 of speech, rain, engines, insects and
fans. So music nobody knows counts only when it is heard twice in a row. The beats are right for three of four pieces, which is why they are told with
"about"; the key was right for one in three and is not told.

## Self

`rooms/self.words` shows this body to itself: memory, storage, warmth, traffic, what is held here and since when, what was
compiled here, how its programs did, the mesh, and how the app ended before. `core/Self.kt` reads it, only while someone looks.

`gpu.words` calls the phone's own Vulkan from NUMS, with no code of ours in between. It writes a program for the GPU
(SPIR-V, `b = a * b + b`), lets the phone's driver compile it, runs it on 1024 numbers and counts the right ones. It answers
`(tuple "gpu" name vulkan window bytes written compiled ran right of)`, times in nanoseconds, or a fault that names the call that
failed. The numbers in it are those of SPIR-V 1.3 and Vulkan 1.1: `entry` is one instruction and its words, `lay` puts
(place, width, value) of a structure into memory. `build.sh` cannot ask it, since it has no such GPU: the phone does, once for
each set of programs. What a GPU reaches at once (`window`) is a limit to keep: beyond it an Adreno 740 answers wrongly and says nothing.

## Hearing

`hear.words` makes speech into words on the phone's own GPU, with the small open model TinyASR (Apache-2.0). `hear-pack.words` reads a language pack
with the seed's own programs (`hearing/pack.ck`, `hearing/plan.ck`) and answers its plan as records: the kernels, the sizes of the buffers, 489 stages or
so, which tokens a language may write, its languages, and where the letters of each token lie in the pack. It takes half a second, once for a pack.
`hear.words` is given the folder of `pack.tzf` and `plan.ck`, a language and up to 20 s of sound (`Hearing.asked`), and answers
`(tuple "heard" text tokens steps ready-ms kernels-ms ran-ms)`. On an SM-S918U1 6.7 s of speech take about 1.3 s in all, 20 s take 2.2 s.

- `hear/hear.comp` holds the sixteen kernels, the same as the seed's for Metal (`hearing/metal.ck`). `hear/kernels.sh` makes the `.spv` beside it and is run by
  hand when it changes; `build.sh` refuses kernels that were made of another one. Every buffer is an address, so none is bound and the window of 128 MB does not matter.
- The work goes to the GPU in pieces of 24 stages at low priority. In one piece a full window lost the device (`-4`), and the screen has to come first.
- An Adreno 740 answers 1 for `gl_NumSubgroups` where eight run: `hear_search` counts them itself.
- `build.sh` cannot ask these programs, since it has neither the GPU nor a pack. `ground/hearing.ck` in the seed holds how a pack is read.

`core/Hearing.kt` picks the pack for the phone's language, fetches it when someone taps in the room `self`, and keeps it only when its digest is the one the seed
names. `voice/OwnEar.kt` cuts the sound where someone pauses. It plays no tone and asks for no audio focus; while music plays the ear rests, as before.
No sound is kept or sent. The words stand on the map the bodies near by share (`sense/Talk.kt`), each sentence as the fact `said N` for ten minutes, forty of each
body; the phone keeps its own in no file, and the server is told none. `words|live` on the line between two bodies brings each sentence as it is heard. The Mac makes words with the
seed's own `hearing/run.ck` (`mac/words.py`) and writes what was said into its `dialog-log.md`. Measured on 2027-01-02 with the English pack on the Mac: 21 recordings of engines, sea, rain,
fire and noise and 10 of music gave no word at all; talk under music as loud gave most of its words, some of them wrong. Without a pack the ear says how loud it is and makes no words. It never asks Android's
recogniser: that one plays a tone as a notification each time it ends and begins.

## Translating

`interpret.words` makes a text into another language on the phone's own GPU, with the open model Hy-MT3-1.8B (Apache-2.0, 1.35 GB in 4, 6 and 8 bits).
The model, its plan, its tokens and its prompt are the seed's (`interpret/`, spec/interpreting.md); here are the kernels for Vulkan and the program that asks them.

- It stays. It takes the weights' place, the languages and a text as one record of 4096 bytes (`Interpreting.asked`) and answers `SAID`, how many bytes,
  milliseconds and tokens, and the text; then it waits for the next record and ends when there is none. On an SM-S918U1 it needs 6 s to begin and holds 1.6 GB;
  after that a short sentence takes 1.5 to 5 s, a token about 0.1 s. What a prompt has in common with the one before is not computed again.
- A pair without English goes through English, as in the seed.
- `interpret/interpret.comp` holds the kernels and `interpret/kernels.sh` makes the sixteen `.spv`, as for hearing. `interpret/stages.words` makes the plan:
  `build.sh` runs it, since it asks nothing of the weights. Every block has a buffer of its own, and the rows of 6 and 8 bits are put in order once after reading.
- A token reads all weights once, which is the largest part of its time. Numbers of 16 bits, other sizes of groups and several rows for a thread brought nothing.
- An Adreno 740 does not take `unpack8` of a word here (`-13`), and its compiler crashes on a part of a vector chosen by a number that is not known:
  `unpackUnorm4x8` and reading the word itself do the same.
- `build.sh` cannot ask it, since it has neither the GPU nor the weights. Nine texts were compared with the seed on a Mac, token by token.

`core/Interpreting.kt` fetches the weights when someone taps in the room `self`, only over a network that does not count what comes, goes on where an earlier fetch stopped,
and keeps them only when their digest is the one the seed names. They lie where Android makes no backup. It begins the program for the first text, if so much memory is free
that no other app has to give way, and ends it two minutes after the last. The texts go through pipes, so none is written down. Without the weights, and for a
text that got no answer, `voice/LiveTranslator.kt` asks ML Kit as before.

## Foretelling

`foretell.words` learns from what the phone noted of its movement how it will move a minute later. It is given minutes of eight bytes
(`core/Movement.kt`): which minute since 1970 by the clock on the wall (four bytes, the lowest first), how many readings in it were still, on
foot and riding, and in how many steps were felt. Each minute is foretold from the one before and only then learned. A rule is a list of what
it looks at beside the movement now: how long that has lasted, how unmixed it is, the steps, what came before, the time of day. It begins with
none and takes the one that helps most on the older three quarters, as long as it betters the odds by a hundredth. The answer is
`(tuple minutes kind (tuple rule scores odds ..) kind-word next-word looks-at)`; the scores are of the older part, then of the newest quarter,
which had no part in choosing: how far the odds were off, the same by the kind alone, how many, how many right, how many by saying nothing changes.
The readings stay on the phone. `sense/MovementKeeper.kt` notes them, without the place, and `rooms/self.words` shows how it does.

## Journey

`journey-phase.words` reads two pressures and whether the phone is on its cable, as five bytes:
the pressure before and now in whole hPa (two bytes each, the higher first), then 1 or 0.
The answer is phase * 100 + trend * 10 + cable. Phase: 1 ground, 2 climbing or descending, 3 cruise, 0 none of them.
Trend: 1 falling, 2 rising, 0 steady.
