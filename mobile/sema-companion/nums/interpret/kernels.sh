#!/usr/bin/env bash
# kernels.sh : interpret.comp into the sixteen kernels beside it, those of a matrix for one place and, with a w, for eight at once.
# Wants glslangValidator (brew install glslang) and is run by hand when interpret.comp changes; `made-of` says which
# interpret.comp they come from, and build.sh asks it.
set -euo pipefail
cd "$(dirname "$0")"
while read -r name kernel tiles; do
  glslangValidator --target-env vulkan1.2 -S comp "-Dinterpret_$kernel" "-DTILES=$tiles" -DCAPACITY=1024 interpret.comp -o "$name.spv" > /dev/null
done <<'KERNELS'
mv4 mv4 1
mv8 mv8 1
mv6 mv6 1
mv4w mv4 8
mv8w mv8 8
mv6w mv6 8
head head 1
embed embed 1
norm norm 1
residual residual 1
swiglu swiglu 1
turn turn 1
attend attend 1
best best 1
pack8 pack8 1
pack6 pack6 1
KERNELS
openssl dgst -sha256 -r interpret.comp | cut -c1-64 > made-of
