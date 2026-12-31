# NUMS on the phone

`build.sh` takes NUMS at the commit in `COMMIT` from [coherence-seed](https://github.com/seeker71/coherence-seed),
builds it for arm64 as `libck.so`, reads the `*.words` here into nodes, asks this machine's NUMS the
questions in `expected.txt`, and leaves what the app takes along. Gradle runs it. It wants a C compiler
and the Android NDK. `SEED=<checkout>` takes a local checkout instead of the commit.

`journey-phase.words` reads two pressures and whether the phone is on its cable, as five bytes:
the pressure before and now in whole hPa (two bytes each, the higher first), then 1 or 0.
The answer is phase * 100 + trend * 10 + cable. Phase: 1 ground, 2 climbing or descending, 3 cruise, 0 none of them.
Trend: 1 falling, 2 rising, 0 steady.
