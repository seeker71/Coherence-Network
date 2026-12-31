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
  nodes="$out/assets/nums/$(basename "$words" .words).ck"
  (cd "$seed" && ./ck text lens/to-nodes.ck lens/all.ck < "$words") > "$nodes"
  ! head -c 6 "$nodes" | grep -aq '^fault' || { echo "$words: $(cat "$nodes")" >&2; exit 1; }
done
# What a program was made for travels with it: the phone asks the same questions before it takes a new one.
cp "$here/proofs" "$out/assets/nums/"
cat "$seed/bootstrap/ck.c" "$here/phone.h" | openssl dgst -sha256 -r | cut -c1-16 > "$out/assets/nums/needs"
echo "${POCKET_VERSION:-1}" > "$out/assets/nums/version"
: > "$out/assets/nums/ck"   # an empty file by which the phone's ck knows its folder (phone.h)
rm -f "$out/pocket.zip"; (cd "$out/assets/nums" && zip -qrX "$out/pocket.zip" .)
# The proofs are asked of the bundle as the phone meets it: unpacked, and, where memory is as on Android, by
# the same ck with phone.h, which finds nothing beside itself.
rm -rf "$out/met"; mkdir "$out/met"; unzip -q "$out/pocket.zip" -d "$out/met"
ask="$seed/ck"
if [ "$(uname)" = Linux ]; then
  mkdir -p "$out/alone"; ask="$out/alone/libck.so"
  cc -std=c99 -O2 -w -pthread -include "$here/phone.h" "$seed/bootstrap/ck.c" -o "$ask" -ldl -lrt
fi
while read -r program given want; do
  got="$(printf "$(printf '%s' "$given" | sed 's/../\\x&/g')" | CK_HOME="$out/met" CK_NO_BOOT=1 CK_MEMORY_BYTES=67108864 "$ask" run "$out/met/$program" 2>&1)" || true
  [[ "$got" == "$want"* ]] || { echo "$program asked $given said $got, not $want" >&2; exit 1; }
done < "$here/proofs"
echo "NUMS for the phone: $(wc -l < "$here/proofs" | tr -d ' ') answers as expected"
