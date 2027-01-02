#!/usr/bin/env bash
# install.sh : puts this Mac's half of the shared map into ~/.coherence-presence, where the heartbeat asks it.
# Wants sox (the distance), swiftc and a built checkout of coherence-seed (SEED, else ~/source/coherence-seed).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; to="${TO:-$HOME/.coherence-presence}"; seed="${SEED:-$HOME/source/coherence-seed}"
command -v sox >/dev/null; mkdir -p "$to/nums/ice" "$to/nums/form"
cp "$here/world.py" "$here/span.py" "$here/space.py" "$here/music.py" "$here/words.py" "$here/sight.py" "$here/span-find.swift" "$to/"
swiftc -O "$here/span-find.swift" -o "$to/span-find"
swiftc -O "$here/names.swift" -o "$to/names"
swiftc -O "$here"/sight/*.swift -o "$to/sight"
swiftc -O "$here/tune.swift" -o "$to/tune"
# This Mac and the phone must read a recording alike, or neither knows a piece the other learned.
"$to/tune" proof | cmp - "$here/../nums/tune-proof" || { echo "tune.swift reads otherwise than nums/tune-proof says" >&2; exit 1; }
# Made anew only when one changed: macOS remembers the yes for the camera and for the microphone for these very bytes.
for sense in eye ear; do
  app="$to/Sema's $sense.app"; in="$app/Contents"
  cat "$here/$sense.swift" "$here/$sense.plist" | cmp -s - "$in/Resources/from" && continue
  mkdir -p "$in/MacOS" "$in/Resources"; cp "$here/$sense.plist" "$in/Info.plist"
  swiftc -O "$here/$sense.swift" -o "$in/MacOS/$sense"
  cat "$here/$sense.swift" "$here/$sense.plist" > "$in/Resources/from"
  codesign -s - -f "$app" 2>/dev/null
done
cp "$seed/ck" "$to/nums/ck.new"; mv "$to/nums/ck.new" "$to/nums/ck"
cp "$seed/ice/seed.ck" "$to/nums/ice/"; cp "$seed/form/print.ck" "$to/nums/form/"
for program in world things music; do
  (cd "$seed" && ./ck text lens/to-nodes.ck lens/all.ck < "$here/../nums/$program.words") > "$to/nums/$program.ck"
done
# The same questions the phone asks before it takes a program.
grep -E '^(world|music).ck ' "$here/../nums/proofs" | while read -r program given want; do
  got="$(printf '%s' "$given" | xxd -r -p | CK_HOME="$to/nums" CK_NO_BOOT=1 "$to/nums/ck" run "$to/nums/$program")"
  [ "$got" = "$want" ] || { echo "$program asked $given said $got, not $want" >&2; exit 1; }
done
# Words: the seed's hearing at the commit the phone's programs are made of, with its own ck, and the pack for the language of this Mac.
language="${LANGUAGE_HEARD:-$(defaults read -g AppleLanguages 2>/dev/null | sed -n 's/^ *"\{0,1\}\([a-z]*\).*/\1/p' | grep . | head -1 || true)}"; language="${language:-en}"
packs="${HEARING_CACHE:-$HOME/Library/Caches/coherence-seed/hearing}"; commit="$(cat "$here/../nums/COMMIT")"
if [ "$(cat "$to/hearing/commit" 2>/dev/null)" != "$commit" ]; then
  new="$to/hearing.new"; rm -rf "$new"; mkdir -p "$new"
  git -C "$seed" archive "$commit" bmf form hearing host ice lens nums region share translation bootstrap | tar x -C "$new"
  cc -std=c99 -O2 -w -pthread "$new/bootstrap/ck.c" -o "$new/ck"; rm -r "$new/bootstrap"
  (cd "$new" && CK_NO_BOOT=1 CK_IMAGES= CK_MEMORY_BYTES=4294967296 ./ck text hearing/metal.ck > native.metal
   xcrun -sdk macosx metal -std=macos-metal2.4 -c native.metal -o native.air; xcrun -sdk macosx metallib native.air -o native.metallib; rm native.metal native.air)
  echo "$commit" > "$new/commit"; rm -rf "$to/hearing"; mv "$new" "$to/hearing"
fi
if row="$(cd "$to/hearing" && printf %s "$language" | CK_NO_BOOT=1 CK_IMAGES= ./ck text hearing/choose.ck)" && [ -s "$packs/${row%% *}.tzf" ]; then
  printf '%s\n%s\n' "$packs/${row%% *}.tzf" "$language" > "$to/hearing/pack"
else
  rm -f "$to/hearing/pack"; echo "no words yet: this Mac has no language pack for $language. Fetch it in $seed: make hear-pack LANGUAGE=$language" >&2
fi
echo "the shared map is in $to: python3 $to/world.py"
echo "what music is heard here: python3 $to/music.py"
echo "what is said near by, as it is said: python3 $to/words.py"
echo "to measure and fetch a room while someone walks it: python3 $to/world.py stay"
