#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# K8: 64-bit atomics on SPIR-V (global on Vulkan 1.0-1.4, @shared on Vulkan 1.2+, K12 P2 dynamic select).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
. "$ROOT/tests/gpu/gpu_env.sh"
SRC="$ROOT/tests/gpu/k8_atomics64.fsc"
G10="$ROOT/tests/gpu/cases/K8_atomic64_global_vk10.fsc"
echo "=== K8: 64-bit atomics on SPIR-V ==="

# 1. Offline: every level validates, and declares what it uses (including P2 two-buffer 64-bit SSBO atomic)
cat > "$TMP/p2_g64.fsc" << 'EOF'
@kernel(workgroup = [64, 1, 1])
fn p2_k(a: []global u64, b: []global u64, sel: u32) {
    let i = @global_id_x()
    var p: *global u64 = &b[0]
    if (sel & 1u32) == 0u32 { p = &a[0] }
    let _ = @atomic_fetch_add(&p[i], 0x100000001u64, relaxed)
}
fn main() -> i64 { return 0 }
EOF

for v in 1.0 1.1 1.2 1.3 1.4; do
    d="$TMP/e$v"; mkdir -p "$d"
    src="$SRC"; case $v in 1.0|1.1) src="$G10" ;; esac
    "$FICSHC" -O2 --gpu=vulkan:$v --gpu-emit-only --gpu-emit-dir="$d" "$src" 2>/dev/null
    if [ "$v" = "1.0" ] || [ "$v" = "1.1" ]; then
        "$FICSHC" -O2 --gpu=vulkan:$v --gpu-emit-only --gpu-emit-dir="$d" "$TMP/p2_g64.fsc" 2>/dev/null
    fi
    if gpu_tool spirv "spirv-val vulkan$v"; then
        for f in "$d"/*.spv; do
            spirv-val --target-env vulkan$v "$f"
            spirv-dis "$f" -o "$f.s"
            grep -q "OpCapability Int64Atomics" "$f.s"
        done
        case $v in
            1.0|1.1)
                grep -q "ArrayStride 8" "$d/k.spv.s"
                [ "$(grep -c ' Aliased' "$d/k.spv.s")" -ge 4 ]
                grep -q "ArrayStride 8" "$d/p2_k.spv.s"
                grep -q "OpSwitch" "$d/p2_k.spv.s"
                [ "$(grep -c ' Aliased' "$d/p2_k.spv.s")" -eq 4 ]
                ;;
            *)
                grep -q "WorkgroupMemoryExplicitLayoutKHR" "$d/sall.spv.s"
                grep -q '"SPV_KHR_workgroup_memory_explicit_layout"' "$d/sall.spv.s"
                [ "$(grep -c ' Aliased' "$d/sall.spv.s")" -eq 2 ]
                ! grep -q "WorkgroupMemoryExplicitLayoutKHR" "$d/gall.spv.s"
                ! grep -q "WorkgroupMemoryExplicitLayoutKHR" "$d/p2_g64.spv.s"
                ;;
        esac
    fi
done
echo "  ok: emit + spirv-val vulkan1.0..1.4 (incl. P2 OpSwitch 64-bit)"

# 2. Offline: --debug-gpu=asm prints WorkgroupMemoryExplicitLayoutKHR & Aliased (no raw enum IDs)
"$FICSHC" -O2 --gpu=vulkan:1.4 --debug-gpu=asm "$SRC" -o "$TMP/k8_asm" 2>"$TMP/spv_asm.txt"
grep -q "OpCapability WorkgroupMemoryExplicitLayoutKHR" "$TMP/spv_asm.txt"
grep -q "OpDecorate .* Aliased" "$TMP/spv_asm.txt"
if grep -qE "OpCapability 4428|OpDecorate .* 20($| )" "$TMP/spv_asm.txt"; then
    echo "FAIL: raw enum ID in --debug-gpu=asm output" >&2
    exit 1
fi
echo "  ok: --debug-gpu=asm prints WorkgroupMemoryExplicitLayoutKHR and Aliased"

# 3. Offline: fat binary warns ONCE per kernel (text & JSON), omits sall@1.0/1.1, bundle v2 (88B stride) cap_lo
"$FICSHC" -O2 --gpu=vulkan:1.4,vulkan:1.1,vulkan:1.0 "$SRC" -o "$TMP/k8_fat" 2>"$TMP/warn.txt"
[ "$(grep -c "kernel 'sall' uses a 64-bit atomic on @shared memory" "$TMP/warn.txt")" -eq 1 ]

"$FICSHC" -O2 --diagnostics=json --gpu=vulkan:1.4,vulkan:1.1,vulkan:1.0 "$SRC" -o "$TMP/k8_fat_json" >"$TMP/warn.json" 2>&1
python3 -I - "$TMP/warn.json" <<'PY'
import json, sys
objs = [json.loads(line) for line in open(sys.argv[1]) if line.strip().startswith('{')]
warns = [o for o in objs if o.get('severity') == 'warning' and 'sall' in o.get('message', '')]
assert len(warns) == 1, f"expected 1 JSON warning, got {warns}"
assert warns[0].get('code') == 'gpu_target', warns[0]
assert warns[0].get('line', 0) > 0, warns[0]
PY

mkdir -p "$TMP/emit_fat"
"$FICSHC" -O2 --gpu=vulkan:1.4,vulkan:1.1,vulkan:1.0 --gpu-emit-only --gpu-emit-dir="$TMP/emit_fat" "$SRC" 2>/dev/null
[ -f "$TMP/emit_fat/gall.vk14.spv" ] && [ -f "$TMP/emit_fat/gall.vk11.spv" ] && [ -f "$TMP/emit_fat/gall.vk10.spv" ]
[ -f "$TMP/emit_fat/p2_g64.vk14.spv" ] && [ -f "$TMP/emit_fat/p2_g64.vk11.spv" ] && [ -f "$TMP/emit_fat/p2_g64.vk10.spv" ]
[ -f "$TMP/emit_fat/sall.vk14.spv" ]
[ ! -e "$TMP/emit_fat/sall.vk11.spv" ] && [ ! -e "$TMP/emit_fat/sall.vk10.spv" ]

# Single-kernel emit-only with omitted pre-1.2 blob -> only 1 blob remains -> sall.spv
cat > "$TMP/only_sall.fsc" << 'EOF'
@kernel(workgroup = [64, 1, 1])
fn sall_only(out: []global u64) {
    @shared var s: [1]u64
    if @local_id_x() == 0u32 { s[0] = 0u64 }
    @barrier_workgroup()
    let _ = @atomic_fetch_add(&s[0], 1u64, relaxed)
    @barrier_workgroup()
    if @local_id_x() == 0u32 { out[0] = s[0] }
}
fn main() -> i64 { return 0 }
EOF
mkdir -p "$TMP/emit_one"
"$FICSHC" -O2 --gpu=vulkan:1.4,vulkan:1.1 --gpu-emit-only --gpu-emit-dir="$TMP/emit_one" "$TMP/only_sall.fsc" 2>/dev/null
[ -f "$TMP/emit_one/sall_only.spv" ]

"$FICSHC" -O2 --gpu=vulkan:1.4,vulkan:1.3,vulkan:1.2,vulkan:1.1,vulkan:1.0 "$SRC" -o "$TMP/k8" 2>"$TMP/warn5.txt"
[ "$(grep -c "kernel 'sall' uses a 64-bit atomic on @shared memory" "$TMP/warn5.txt")" -eq 1 ]

python3 -I - "$TMP/k8" <<'PY'
import struct, sys
data = open(sys.argv[1], 'rb').read()
off = data.find(b'FICSHGPU')
assert off >= 0, "no FICSHGPU bundle"
ver, k_cnt, blob_cnt, meta_cnt = struct.unpack_from('<IIII', data, off + 8)
assert ver == 2, f"expected bundle v2, got {ver}"
names = []
for k in range(k_cnt):
    _, _, _, _, noff, nlen = struct.unpack_from('<IIIIII', data, off + 32 + k * 24)
    names.append(data[off + noff: off + noff + nlen].decode())
mbase = off + 32 + k_cnt * 24
META_STRIDE = 88
seen = {}
for m in range(meta_cnt):
    kid, be, sub = struct.unpack_from('<III', data, mbase + m * META_STRIDE)
    cap_lo, = struct.unpack_from('<Q', data, mbase + m * META_STRIDE + 56)
    if be != 1: continue
    kname = names[kid]
    seen.setdefault(kname, set()).add(sub)
    g = bool((cap_lo >> 32) & 1)
    s = bool((cap_lo >> 33) & 1)
    wg = bool((cap_lo >> 28) & 1)
    want = (False, True, True) if kname == 'sall' else (True, False, False)
    assert (g, s, wg) == want, f"{kname} vk{sub}: {(g, s, wg)} != {want} (cap_lo=0x{cap_lo:x})"
assert seen['gall'] == {10, 11, 12, 13, 14}, seen
assert seen['p2_g64'] == {10, 11, 12, 13, 14}, seen
assert seen['sall'] == {12, 13, 14}, seen
PY
echo "  ok: fat binary single warning (text+JSON), omitted emit-only, bundle v2 (88B) cap_lo"

# 4. Offline: when gpu_feature == "atomic_i64_global" / "atomic_i64_shared"
cat > "$TMP/when_k8.fsc" << 'EOF'
@kernel(workgroup = [64, 1, 1])
fn wf(out: []global u64) {
    @shared var s64: [1]u64
    @shared var s32: [1]u32
    let lx = @local_id_x()
    if lx == 0u32 { s64[0] = 0u64; s32[0] = 0u32 }
    @barrier_workgroup()
    when gpu_feature == "atomic_i64_global" {
        let _ = @atomic_fetch_add(&out[1], 1u64, relaxed)
    }
    when gpu_feature == "atomic_i64_shared" {
        let _ = @atomic_fetch_add(&s64[0], 1u64, relaxed)
    } else {
        let _ = @atomic_fetch_add(&s32[0], 1u32, relaxed)
    }
    @barrier_workgroup()
    if lx == 0u32 {
        when gpu_feature == "atomic_i64_shared" { out[0] = s64[0] }
        else { out[0] = s32[0] as u64 }
    }
}
fn main() -> i64 { return 0 }
EOF
mkdir -p "$TMP/when_d"
"$FICSHC" -O2 --gpu=vulkan:1.4,vulkan:1.1 --gpu-emit-only --gpu-emit-dir="$TMP/when_d" "$TMP/when_k8.fsc" 2>"$TMP/when_warn.txt"
[ ! -s "$TMP/when_warn.txt" ]
if gpu_tool spirv "spirv-val when gpu_feature"; then
    spirv-val --target-env vulkan1.4 "$TMP/when_d/wf.vk14.spv"
    spirv-val --target-env vulkan1.1 "$TMP/when_d/wf.vk11.spv"
    spirv-dis "$TMP/when_d/wf.vk14.spv" -o "$TMP/when_d/wf14.s"
    spirv-dis "$TMP/when_d/wf.vk11.spv" -o "$TMP/when_d/wf11.s"
    grep -q "WorkgroupMemoryExplicitLayoutKHR" "$TMP/when_d/wf14.s"
    ! grep -q "WorkgroupMemoryExplicitLayoutKHR" "$TMP/when_d/wf11.s"
    grep -q "OpCapability Int64Atomics" "$TMP/when_d/wf11.s"
fi
echo "  ok: when gpu_feature atomic_i64_global / atomic_i64_shared"

# 5. Live: every level on each Vulkan device, validation on
for be in vulkan lavapipe; do
    gpu_has $be "K8 live $be" validate || continue
    for v in 1.4 1.3 1.2 1.1 1.0; do
        FICSH_GPU_BACKEND=$be FICSH_GPU_VK_VERSION=$v FICSH_GPU_VK_VALIDATE=1 timeout 60 "$TMP/k8" > "$TMP/live.out" 2> "$TMP/live.err" ||
            { cat "$TMP/live.out" "$TMP/live.err"; echo "FAIL: K8 live $be $v"; exit 1; }
        gpu_vk_val_clean "K8 live $be $v" "$TMP/live.out" "$TMP/live.err" || exit 1
        out="$(cat "$TMP/live.out" "$TMP/live.err")"
        want="want_g=0 want_s=0"; case $v in 1.0|1.1) want="want_g=0 want_s=-4" ;; esac
        if [ "${K8_ALLOW_PARTIAL:-0}" != 1 ] && ! grep -q "$want" <<<"$out"; then
            echo "$out"; echo "FAIL: $be $v does not enable every 64-bit atomic feature ($want expected)"; exit 1
        fi
    done
    echo "  ok: live $be vulkan 1.0..1.4"
done
gpu_summary
echo "PASS: tests/gpu/test_k8_atomics64.sh"
