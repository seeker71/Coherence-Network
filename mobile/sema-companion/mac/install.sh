#!/usr/bin/env bash
# install.sh : puts this Mac's half of the shared map into ~/.coherence-presence, where the heartbeat asks it.
# Wants sox, swiftc and a built checkout of coherence-seed (SEED, else ~/source/coherence-seed).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; to="${TO:-$HOME/.coherence-presence}"; seed="${SEED:-$HOME/source/coherence-seed}"
command -v sox >/dev/null; mkdir -p "$to/nums/ice" "$to/nums/form"
cp "$here/world.py" "$here/span.py" "$here/space.py" "$here/span-find.swift" "$to/"
swiftc -O "$here/span-find.swift" -o "$to/span-find"
swiftc -O "$here/names.swift" -o "$to/names"
# Made anew only when it changed: macOS remembers the camera's yes for these very bytes.
eye="$to/Sema's eye.app/Contents"
if ! cat "$here/eye.swift" "$here/eye.plist" | cmp -s - "$eye/Resources/from"; then
  mkdir -p "$eye/MacOS" "$eye/Resources"; cp "$here/eye.plist" "$eye/Info.plist"
  swiftc -O "$here/eye.swift" -o "$eye/MacOS/eye"
  cat "$here/eye.swift" "$here/eye.plist" > "$eye/Resources/from"
  codesign -s - -f "$to/Sema's eye.app" 2>/dev/null
fi
cp "$seed/ck" "$to/nums/ck.new"; mv "$to/nums/ck.new" "$to/nums/ck"
cp "$seed/ice/seed.ck" "$to/nums/ice/"; cp "$seed/form/print.ck" "$to/nums/form/"
for program in world things; do
  (cd "$seed" && ./ck text lens/to-nodes.ck lens/all.ck < "$here/../nums/$program.words") > "$to/nums/$program.ck"
done
# The same questions the phone asks before it takes a program.
grep '^world.ck ' "$here/../nums/proofs" | while read -r _ given want; do
  got="$(printf '%s' "$given" | xxd -r -p | CK_HOME="$to/nums" CK_NO_BOOT=1 "$to/nums/ck" run "$to/nums/world.ck")"
  [ "$got" = "$want" ] || { echo "asked $given it said $got, not $want" >&2; exit 1; }
done
echo "the shared map is in $to: python3 $to/world.py"
echo "to measure and fetch a room while someone walks it: python3 $to/world.py stay"
