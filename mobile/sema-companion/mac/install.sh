#!/usr/bin/env bash
# install.sh : puts this Mac's half of the shared map into ~/.coherence-presence, where the heartbeat asks it.
# Wants sox, swiftc and a built checkout of coherence-seed (SEED, else ~/source/coherence-seed).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; to="${TO:-$HOME/.coherence-presence}"; seed="${SEED:-$HOME/source/coherence-seed}"
command -v sox >/dev/null; mkdir -p "$to/nums/ice" "$to/nums/form"
cp "$here/world.py" "$here/span.py" "$here/span-find.swift" "$to/"
swiftc -O "$here/span-find.swift" -o "$to/span-find"
cp "$seed/ck" "$to/nums/ck.new"; mv "$to/nums/ck.new" "$to/nums/ck"
cp "$seed/ice/seed.ck" "$to/nums/ice/"; cp "$seed/form/print.ck" "$to/nums/form/"
(cd "$seed" && ./ck text lens/to-nodes.ck lens/all.ck < "$here/../nums/world.words") > "$to/nums/world.ck"
# The same questions the phone asks before it takes a program.
grep '^world.ck ' "$here/../nums/proofs" | while read -r _ given want; do
  got="$(printf '%s' "$given" | xxd -r -p | CK_HOME="$to/nums" CK_NO_BOOT=1 "$to/nums/ck" run "$to/nums/world.ck")"
  [ "$got" = "$want" ] || { echo "asked $given it said $got, not $want" >&2; exit 1; }
done
echo "the shared map is in $to: python3 $to/world.py"
