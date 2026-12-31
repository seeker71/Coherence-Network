# NUMS on the phone

`ck`, the seed of NUMS, is part of the app. What it runs is data and arrives by itself: a change here reaches
the phone with its next beat (about 15 minutes), without a new app and without a tap.

- `*.words` are the programs. `build.sh OUT` reads them into nodes with NUMS from [coherence-seed](https://github.com/seeker71/coherence-seed)
  at `COMMIT`, builds `ck` for the phone as `libck.so`, asks the programs their `proofs` and packs `pocket.zip`.
  Gradle runs it for the app. It wants a C compiler, `openssl`, `zip` and the Android NDK; `SEED=<checkout>` takes a local checkout.
- `proofs`: a program, what it is given in hex, and how its answer begins. They travel along, and the phone
  asks them before it takes new programs. If one answers otherwise, the old programs stay and the mesh hears why.
- `sign.sh` signs the bundle with the app's own key. The phone takes nothing else (`core/Pocket.kt`).
- `needs` names the `ck` the programs were made with. When `bootstrap/ck.c` changes at a new `COMMIT`, the phone waits
  for an app that carries it: run the workflow `sema-companion-apk` by hand.

`rooms.words` says what stands in a room of the app: `(room name line ..)`, each line one of
`(section title)`, `(row label words)`, `(quiet label words)` and `(text words)`. A `%` in the words takes the next number of its line.
It is given whole numbers of four bytes, the highest first, all ones where nothing is read. New ones join at the end:

| place | reading |
|---|---|
| 0, 1 | light in lux, at the glass and by the eye |
| 2, 3 | speed in km/h; 1 while moving |
| 4 | heading in degrees |
| 5 | milliseconds the last answer took |
| 6, 7 | versions of the app and of these programs |

`journey-phase.words` reads two pressures and whether the phone is on its cable, as five bytes:
the pressure before and now in whole hPa (two bytes each, the higher first), then 1 or 0.
The answer is phase * 100 + trend * 10 + cable. Phase: 1 ground, 2 climbing or descending, 3 cruise, 0 none of them.
Trend: 1 falling, 2 rising, 0 steady.
