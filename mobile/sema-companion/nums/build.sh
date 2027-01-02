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
rm -rf "$out/jniLibs" "$out/assets"; mkdir -p "$out/jniLibs/arm64-v8a" "$out/assets/nums"
"$cc" -std=c99 -O2 -Wall -Wextra -Werror -pthread -include "$here/phone.h" "$seed/bootstrap/ck.c" -o "$out/jniLibs/arm64-v8a/libck.so" -ldl
# What every program needs, after it what one needs that calls the phone's own libraries (gpu.words), and in the lines after
# the first what reads a language pack (hear-pack.words), and in the last what makes text into tokens (interpret.words).
for file in ice/seed form/print host/all host/host form/doors region/layout nums/search nums/slots nums/classes nums/blueprints nums/access nums/templates nums/arm nums/part \
  form/nodes form/operations form/spread hearing/pack hearing/plan host/metal-batch ice/remake nums/block nums/launch \
  nums/magnitude nums/numbers nums/quantized nums/substitution share/common share/load share/share translation/unicode-classes \
  translation/unicode-space translation/unicode translation/unicode-categories translation/json model/bpe \
  interpret/plan interpret/tokens interpret/speak interpret/languages; do
  mkdir -p "$out/assets/nums/${file%/*}"; cp "$seed/$file.ck" "$out/assets/nums/$file.ck"
done
make -s -C "$seed" ck
# The kernels of hearing, made by hear/kernels.sh, and the packs there are: name, digest and languages of each.
for kind in hear interpret; do
  [ "$(openssl dgst -sha256 -r "$here/$kind/$kind.comp" | cut -c1-64)" = "$(cat "$here/$kind/made-of")" ] || { echo "$kind.comp has changed: run nums/$kind/kernels.sh" >&2; exit 1; }
done
mkdir "$out/assets/nums/hear"; cp "$here"/hear/*.spv "$out/assets/nums/hear/"
CK_NO_BOOT=1 "$seed/ck" run "$seed/hearing/packs.ck" > "$out/assets/nums/hear/packs"
# Translating: its kernels, the name and digest of its weights, and its plan, which asks nothing of the weights and is made here.
cp "$here"/interpret/*.spv "$out/assets/nums/interpret/"
CK_NO_BOOT=1 "$seed/ck" text "$seed/interpret/choose.ck" > "$out/assets/nums/interpret/weights"
mkdir "$out/assets/nums/rooms"
nodes() {   # nodes WORDS OUT : words into nodes, or why not
  (cd "$seed" && ./ck text lens/to-nodes.ck lens/all.ck < "$1") > "$2"
  ! head -c 6 "$2" | grep -aq '^fault' || { echo "$1: $(cat "$2")" >&2; exit 1; }
}
all() { for one in "$@"; do wait "$one" || exit 1; done; }   # what was begun beside each other, or why not
begun=()
for words in "$here"/*.words; do nodes "$words" "$out/assets/nums/$(basename "$words" .words).ck" & begun+=($!); done
all "${begun[@]}"; begun=()
nodes "$here/interpret/stages.words" "$out/stages.ck"
stages="$(cd "$seed" && CK_NO_BOOT=1 CK_MEMORY_BYTES=268435456 ./ck run "$out/stages.ck")"
[[ "$stages" == "node [#1 434b4e4f444553"* ]] || { echo "interpret/stages.words: ${stages:0:300}" >&2; exit 1; }
printf '%s' "${stages:9}" | perl -ne 's/\]\s*$//; print pack "H*", $_' > "$out/assets/nums/interpret/stages.ck"
# A room is written with the names of the readings it uses; each name reads its place in the file `readings`.
rm -rf "$out/rooms"; mkdir "$out/rooms"
for room in "$here"/rooms/*.words; do
  name="$(basename "$room")"
  {
    cat <<'WORDS'
(call
  {given |
    (let
      read-at {k |
        ((((byte given (k * 4)) * 256 + (byte given (k * 4 + 1))) * 256 + (byte given (k * 4 + 2))) * 256
          + (byte given (k * 4 + 3)))}
WORDS
    # A name in quotes is a text; what is left names a reading.
    names=" $(sed 's/"[^"]*"//g' "$room" | tr '()\n' '   ') "
    place=0
    while read -r reading; do
      case "$names" in *" $reading "*) echo "      $reading (call read-at $place)";; esac
      place=$((place + 1))
    done < "$here/readings"
    sed 's/^/      /' "$room"
    echo '    )}'
    echo '  (file "/dev/stdin"))'
  } > "$out/rooms/$name"
  nodes "$out/rooms/$name" "$out/assets/nums/rooms/${name%.words}.ck" & begun+=($!)
done; all "${begun[@]}"
[ "$(ls "$out"/assets/nums/rooms/*.ck | wc -l)" -eq "$(ls "$here"/rooms/*.words | wc -l)" ]
cp "$here/readings" "$out/assets/nums/"
# Which readings a room uses: the app asks again when one of them has moved.
for room in "$out"/rooms/*.words; do echo "$(basename "$room" .words) $(sed -n 's/^      \([a-z-]*\) (call read-at [0-9]*)$/\1/p' "$room" | tr '\n' ' ')"; done > "$out/assets/nums/uses"
# What a program was made for travels with it: the phone asks the same questions before it takes a new one.
# For the rooms these are the answers given here, as the app opens, with nothing read, zeros, ones, and each reading its place.
count="$(wc -l < "$here/readings")"; sensed="$(sed -n '/^gpu-of$/=' "$here/readings")"   # up to here, what a sense or the phone itself says
answers() {   # answers ROOM : its line for each way of asking
  local room="$1" value given said k n
  for value in first 4294967295 0 1 place; do
    # The first answer is what the app shows before it has asked: no sense read, and none of anything yet.
    given="$(for ((k = 0; k < count; k++)); do
      n="$value"; [ "$value" != place ] || n="$k"
      if [ "$value" = first ]; then n=0; [ "$k" -ge "$sensed" ] || n=4294967295; fi
      printf %08x "$n"
    done)"
    said="$(printf "$(printf '%s' "$given" | sed 's/../\\x&/g')" | CK_NO_BOOT=1 "$seed/ck" run "$room")"
    [[ "$said" == "node (#16 "* ]] || { echo "$room says $said" >&2; exit 1; }
    echo "rooms/$(basename "$room") $given $said"
  done
}
begun=()
for room in "$out"/assets/nums/rooms/*.ck; do
  answers "$room" > "$out/rooms/$(basename "$room" .ck).answers" & begun+=($!)
  [ "${#begun[@]}" -lt 6 ] || { all "${begun[@]}"; begun=(); }
done
all ${begun[@]+"${begun[@]}"}
cat "$here/proofs" "$out"/rooms/*.answers > "$out/assets/nums/proofs"
# The ck it was made with, and the kinds of line the app must know (README.md).
echo "$(cat "$seed/bootstrap/ck.c" "$here/phone.h" | openssl dgst -sha256 -r | cut -c1-16)-$(cat "$here/draws")" > "$out/assets/nums/needs"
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
asks() {
  local got
  got="$(printf "$(printf '%s' "$given" | sed 's/../\\x&/g')" | CK_HOME="$out/met" CK_NO_BOOT=1 CK_MEMORY_BYTES=67108864 "$ask" run "$out/met/$program" 2>&1)" || true
  [[ "$got" == "$want"* ]] || { echo "$program asked $given said $got, not $want" >&2; exit 1; }
}
begun=()
while read -r program given want; do
  asks & begun+=($!)
  [ "${#begun[@]}" -lt 6 ] || { all "${begun[@]}"; begun=(); }
done < "$out/met/proofs"
all ${begun[@]+"${begun[@]}"}
echo "NUMS for the phone: $(wc -l < "$out/met/proofs" | tr -d ' ') answers as expected"
