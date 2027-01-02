#!/usr/bin/env bash
# kernels.sh : hear.comp into the sixteen kernels beside it. Wants glslangValidator (brew install glslang) and is run by hand
# when hear.comp changes; `made-of` says which hear.comp they come from, and build.sh asks it.
set -euo pipefail
cd "$(dirname "$0")"
while read -r kernel by; do
  glslangValidator --target-env vulkan1.2 -S comp "-Dhear_$kernel" "-D$by" hear.comp -o "$kernel.spv" > /dev/null
done <<'KERNELS'
mel ROWS
conv FLAT
patch FLAT
linear FLAT
turn FLAT
norm ROWS
language FLAT
places FLAT
attend ROWS
gate FLAT
weigh FLAT
depth FLAT
bypass FLAT
columns FLAT
down FLAT
search FLAT
KERNELS
openssl dgst -sha256 -r hear.comp | cut -c1-64 > made-of
