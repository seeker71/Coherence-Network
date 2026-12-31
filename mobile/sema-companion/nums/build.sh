#!/usr/bin/env bash
# build.sh OUT : NUMS for the phone, as nums/README.md says.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; mkdir -p "$1"; out="$(cd "$1" && pwd)"
seed="${SEED:-$out/seed}"
if [ -z "${SEED:-}" ] && [ "$(cat "$seed/.commit" 2>/dev/null)" != "$(cat "$here/COMMIT")" ]; then
  rm -rf "$seed"; mkdir -p "$seed"
  curl -fsSL --retry 3 "https://github.com/seeker71/coherence-seed/archive/$(cat "$here/COMMIT").tar.gz" | tar xzf - --strip-components 1 -C "$seed"
  cp "$here/COMMIT" "$seed/.commit"
fi
ndk="${ANDROID_NDK_HOME:-${ANDROID_NDK_LATEST_HOME:-$(ls -d /opt/homebrew/Caskroom/android-ndk/*/AndroidNDK*.app/Contents/NDK 2>/dev/null | tail -1)}}"
cc="$(ls "$ndk"/toolchains/llvm/prebuilt/*/bin/aarch64-linux-android30-clang)" || { echo "the Android NDK is needed: set ANDROID_NDK_HOME" >&2; exit 1; }
rm -rf "$out/jniLibs" "$out/assets"; mkdir -p "$out/jniLibs/arm64-v8a" "$out/assets/nums/ice" "$out/assets/nums/form"
"$cc" -std=c99 -O2 -Wall -Wextra -Werror -pthread -include "$here/phone.h" "$seed/bootstrap/ck.c" -o "$out/jniLibs/arm64-v8a/libck.so" -ldl
cp "$seed/ice/seed.ck" "$out/assets/nums/ice/"; cp "$seed/form/print.ck" "$out/assets/nums/form/"
make -s -C "$seed" ck
for words in "$here"/*.words; do
  (cd "$seed" && ./ck text lens/to-nodes.ck lens/all.ck < "$words") > "$out/assets/nums/$(basename "$words" .words).ck"
done
while read -r prev cur cable want; do
  bytes="$(printf '\\x%02x' $((prev / 256)) $((prev % 256)) $((cur / 256)) $((cur % 256)) "$cable")"
  hex="$(printf "$bytes" | CK_NO_BOOT=1 "$seed/ck" run "$out/assets/nums/journey-phase.ck" | sed -n 's/^node \[#4 *\([0-9a-f]*\)\]$/\1/p')x"
  [ "$hex" != x ] || [ "$want" = 0 ] || { echo "journey-phase gave no number for $prev $cur $cable" >&2; exit 1; }
  got=0; hex="${hex%x}"; [ -z "$hex" ] || got=$((16#${hex:0:2} + 256 * 16#0${hex:2:2}))
  [ "$got" = "$want" ] || { echo "journey-phase $prev $cur $cable gave $got, not $want" >&2; exit 1; }
done < "$here/expected.txt"
echo "NUMS for the phone: $(wc -l < "$here/expected.txt" | tr -d ' ') answers as expected"
