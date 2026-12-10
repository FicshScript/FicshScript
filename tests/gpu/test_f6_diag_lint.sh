#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# F6 regression suite:
#  1. Diagnostic text style lint (--no-allowlist -> 0 findings).
#  2. Flag-time validation of --gpu targets even with --check.
#  3. Structured [file:line] prefix and --diagnostics=json non-null file/line on GPU backend errors.
#  4. @allow(gpu_barrier_div) and @allow(gpu_barrier_uniform) alias acceptance.
#  5. gpu_ice internal compiler error formatting (text + JSON) and exit code 70 via fault injection.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
case "$FICSHC" in
    /*) ;;
    *) FICSHC="$(cd "$(dirname "$FICSHC")" && pwd)/$(basename "$FICSHC")" ;;
esac
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# 1. Lint gate with empty allowlist
python3 -I "$ROOT/tests/tools/lint_gpu_diag_text.py" --no-allowlist "$ROOT"
echo "  ok: GPU diagnostic style lint passed (0 findings with --no-allowlist)"

# 2. Flag-time validation under --check (CLI errors must reject invalid targets before emit)
cat > "$WORK/ok_k.fsc" << 'EOF'
@kernel(workgroup = [1, 1, 1])
fn k(out: []global u32) { out[0] = 1u32 }
fn main() -> i64 { return 0 }
EOF

rc=0
"$FICSHC" --check --gpu=amd:gfx9999 "$WORK/ok_k.fsc" > /dev/null 2> "$WORK/amd_flag.err" || rc=$?
[ "$rc" -eq 1 ] || { echo "FAIL: --gpu=amd:gfx9999 --check expected rc=1, got $rc"; cat "$WORK/amd_flag.err"; exit 1; }
grep -q "unsupported AMD target 'amd:gfx9999'" "$WORK/amd_flag.err" || { echo "FAIL: bad AMD flag message"; cat "$WORK/amd_flag.err"; exit 1; }

rc=0
"$FICSHC" --check --gpu=vulkan:1.4,vulkan:1.9 "$WORK/ok_k.fsc" > /dev/null 2> "$WORK/vk_flag.err" || rc=$?
[ "$rc" -eq 1 ] || { echo "FAIL: --gpu=vulkan:1.4,vulkan:1.9 --check expected rc=1, got $rc"; cat "$WORK/vk_flag.err"; exit 1; }
grep -q "unsupported Vulkan version 'vulkan:1.9'" "$WORK/vk_flag.err" || { echo "FAIL: bad multi Vulkan flag message"; cat "$WORK/vk_flag.err"; exit 1; }
echo "  ok: flag-time --gpu validation under --check passed"

# 3. [file:line] + --diagnostics=json non-null file and positive line on backend error
SAMPLE="$ROOT/tests/gpu/cases/F6_spv_shared_u8_store.fsc"
rc=0
"$FICSHC" -O2 --gpu=vulkan:1.4 "$SAMPLE" -o "$WORK/sample.out" > /dev/null 2> "$WORK/diag_txt.err" || rc=$?
[ "$rc" -eq 1 ] || { echo "FAIL: expected rc=1 for F6_spv_shared_u8_store.fsc, got $rc"; exit 1; }
grep -Eq '^ficshc error \[[^]]+:[0-9]+\]:' "$WORK/diag_txt.err" || { echo "FAIL: missing [file:line] prefix"; cat "$WORK/diag_txt.err"; exit 1; }

rc=0
"$FICSHC" -O2 --diagnostics=json --gpu=vulkan:1.4 "$SAMPLE" -o "$WORK/sample.out" > "$WORK/diag_json.err" 2>&1 || rc=$?
[ "$rc" -eq 1 ] || { echo "FAIL: expected rc=1 for JSON backend error, got $rc"; exit 1; }
python3 - "$WORK/diag_json.err" << 'PY'
import json, sys
raw = open(sys.argv[1]).read().strip().splitlines()
assert raw, "empty JSON stderr"
obj = json.loads(raw[-1])
assert obj.get("severity") == "error", obj
assert isinstance(obj.get("file"), str) and obj["file"].endswith("F6_spv_shared_u8_store.fsc"), obj
assert isinstance(obj.get("line"), int) and obj["line"] > 0, obj
assert "cannot store an 8-bit or 16-bit value to @shared memory" in obj.get("message", ""), obj
PY
echo "  ok: [file:line] text and --diagnostics=json file/line verification passed"

# 4. Barrier allow-attribute alias acceptance: both gpu_barrier_div and gpu_barrier_uniform
for cat in gpu_barrier_div gpu_barrier_uniform; do
    cat > "$WORK/bar_${cat}.fsc" << EOF
@allow(${cat})
@kernel(workgroup = [64, 1, 1])
fn k(out: []global u32) {
    let i = @local_id_x()
    if i < 32u32 {
        @barrier_workgroup()
    }
    if i == 0u32 { out[0] = 1u32 }
}
fn main() -> i64 { return 0 }
EOF
    "$FICSHC" --check --mem-warnings-as-errors --gpu=vulkan:1.4 "$WORK/bar_${cat}.fsc" > /dev/null 2> "$WORK/bar_${cat}.err" \
        || { echo "FAIL: @allow(${cat}) did not suppress barrier warning"; cat "$WORK/bar_${cat}.err"; exit 1; }
done
echo "  ok: @allow(gpu_barrier_div) and @allow(gpu_barrier_uniform) alias check passed"

# 5. Fault-injection test for gpu_ice (exit 70, "this is a bug in ficshc", text + JSON)
mkdir -p "$WORK/fi_ice"
cp -r "$ROOT/compiler" "$WORK/fi_ice/compiler"
python3 - "$WORK/fi_ice/compiler/spirv/spv_emit.fsc" << 'PY'
import sys
p = sys.argv[1]
s = open(p).read()
needle = 'spv_die(ctx, "cannot store an 8-bit or 16-bit value to @shared memory on Vulkan targets; use 32-bit or 64-bit elements in the @shared array (for example u32) and pack the bytes yourself")'
assert s.count(needle) == 1, s.count(needle)
open(p, "w").write(s.replace(needle, 'gpu_ice("SPIR-V backend", ctx.fi, "injected F6 ICE test")'))
PY
( cd "$WORK/fi_ice" && "$FICSHC" -O1 --target=x86_64-linux --cpu=baseline --memory=off compiler/ficshc.fsc -o "$WORK/fi_ficshc" ) \
    || { echo "FAIL: fault-injected compiler did not build"; exit 1; }

rc=0
"$WORK/fi_ficshc" -O1 --gpu=vulkan:1.4 "$SAMPLE" -o "$WORK/fi.out" > /dev/null 2> "$WORK/ice_txt.err" || rc=$?
[ "$rc" -eq 70 ] || { echo "FAIL: injected gpu_ice expected exit 70, got $rc"; cat "$WORK/ice_txt.err"; exit 1; }
grep -q "this is a bug in ficshc" "$WORK/ice_txt.err" || { echo "FAIL: ICE text missing bug note"; cat "$WORK/ice_txt.err"; exit 1; }
grep -q "injected F6 ICE test" "$WORK/ice_txt.err" || { echo "FAIL: ICE text missing injected reason"; cat "$WORK/ice_txt.err"; exit 1; }

rc=0
"$WORK/fi_ficshc" -O1 --diagnostics=json --gpu=vulkan:1.4 "$SAMPLE" -o "$WORK/fi.out" > "$WORK/ice_json.err" 2>&1 || rc=$?
[ "$rc" -eq 70 ] || { echo "FAIL: injected gpu_ice JSON expected exit 70, got $rc"; cat "$WORK/ice_json.err"; exit 1; }
python3 - "$WORK/ice_json.err" << 'PY'
import json, sys
raw = open(sys.argv[1]).read().strip().splitlines()
assert raw, "empty ICE JSON stderr"
obj = json.loads(raw[-1])
assert "injected F6 ICE test" in obj.get("message", ""), obj
assert obj.get("file"), obj
PY
echo "  ok: fault-injected gpu_ice check passed (exit 70, text + JSON)"

gpu_summary
echo "PASS: test_f6_diag_lint.sh"
