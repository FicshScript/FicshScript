#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
cat > "$TMP/vec.fsc" <<'SRC'
@kernel(workgroup = [64, 1, 1])
fn vec_add_k(out: []global f32, a: []const global f32, b: []const global f32, n: u32) {
    let i = @global_id_x()
    if i < n { out[i] = a[i] + b[i] }
}
fn main() -> i64 { return 0 }
SRC

# Keep exact legacy versions so these modules remain usable with older drivers.
failed=0
checked=0
while read -r version targets; do
    for sm in $targets; do
        target="sm_$sm"
        ptx="$TMP/$target.ptx"
        "$FICSHC" -O2 --gpu-emit-only --gpu="nvidia-ptx:$target" "$TMP/vec.fsc" -o "$ptx"
        if ! grep -Fxq ".version $version" "$ptx" || ! grep -Fxq ".target $target" "$ptx"; then
            echo "FAIL: expected .version $version and .target $target"
            grep -E '^\.(version|target) ' "$ptx"
            failed=$((failed + 1))
        fi
        checked=$((checked + 1))
    done
done <<'VERSIONS'
7.0 60 61 62 70 72 75
7.8 80 86 87 89
8.0 90 90a
8.7 100 100a 120 120a
8.8 100f 103 103a 103f 120f 121 121a 121f
9.0 110 110a 110f
VERSIONS

if [ "$failed" -ne 0 ]; then
    echo "FAIL: $failed/$checked PTX headers"
    exit 1
fi

# Alter a representative header at each floor. Omit --expect-sm so the
# verifier runs its own checks without invoking an installed ptxas.
rejected=0
while read -r sm old_version required_version; do
    ptx="$TMP/sm_$sm.ptx"
    python3 -I "$ROOT/tools/verify_nv_cubin.py" --ptx "$ptx" >/dev/null
    sed "s/^\.version .*/.version $old_version/" "$ptx" > "$TMP/bad.ptx"
    if python3 -I "$ROOT/tools/verify_nv_cubin.py" --ptx "$TMP/bad.ptx" > "$TMP/bad.log" 2>&1; then
        echo "FAIL: verifier accepted .version $old_version for sm_$sm"
        exit 1
    fi
    grep -Fqx "PTX_VERIFY_FAIL: PTX .target sm_$sm requires .version $required_version or newer" "$TMP/bad.log"
    rejected=$((rejected + 1))
done <<'VERSIONS'
100 8.5 8.6
120a 8.6 8.7
100f 8.7 8.8
103a 8.7 8.8
110f 8.8 9.0
120f 8.7 8.8
121 8.7 8.8
VERSIONS

echo "PASS: $checked PTX target headers and $rejected version-floor rejections"
