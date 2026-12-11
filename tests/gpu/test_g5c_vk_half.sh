#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G5c Part B: @f32_to_f16 / @f16_to_f32 give the host's bits on every Vulkan version.
#
# On Vulkan 1.0/1.1 they were GLSL PackHalf2x16 / UnpackHalf2x16, whose f32 -> f16 rounding the GLSL spec leaves to the
# implementation: RADV truncates (toward zero; 65520 and up gave 0x7BFF instead of infinity). From 1.2 they were
# OpFConvert to and from the f16 type: RADV kept signaling f16 NaNs signaling in f16 -> f32, and lavapipe replaced
# every f32 -> f16 NaN by the canonical one. The host (x86 F16C, AArch64 FCVT) and the AMD and NVIDIA backends round to
# nearest even, keep subnormals, and quiet a NaN keeping its payload. Both conversions are now integer sequences on
# every Vulkan version, so they no longer declare the f16 type (no Float16 capability, no f16 bundle cap).
#
#   1. The reference (tests/gpu/g5c_half_lib.py) agrees with CPython's correctly rounded binary16 packing on every
#      non-NaN input and follows the NaN rule both ways; the inputs cover every f16 value, the dense f32 edge set and
#      1,000,000 random values.
#   2. g5c_h / g5c_g compile for Vulkan 1.0-1.4 at -O0, -O2 and -O2 --fast-math and pass spirv-val; no module uses
#      PackHalf2x16 / UnpackHalf2x16, the f16 type or the Float16 capability, and no bundle entry needs f16.
#   3. Live RADV and lavapipe on Vulkan 1.0, 1.1, 1.2 and 1.4 (-O0/-O2) with the validation layer: every result
#      bit-exact, no validation message. AMD (ROCr), when present, gives the same bits (the host conversion).
#   4. A kernel that computes with f16 values (@coop_mma_16x16x16_f16_f32) still declares the f16 type and asks
#      DenormPreserve 16 (Vulkan 1.2-1.4), which g5b_h16 (tests/gpu/test_g5b_vk_denorm.sh) covered before: live on
#      Vulkan 1.2 with f16 subnormal inputs, exact where the device keeps f16 subnormals, else the runtime's note
#      names f16 and each result is exact or flushed; no validation message.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

# 1. reference, inputs, expected output
python3 -I - "$ROOT/tests/gpu" "$WORK" << 'PY' || fail "g5c_half_lib self check"
import sys
sys.path.insert(0, sys.argv[1])
import g5c_half_lib as L
w, k = L.inputs()
bad = L.self_check(w, k)
for b in bad[:12]:
    print("  " + b, file=sys.stderr)
if bad:
    sys.exit(1)
open(sys.argv[2] + "/half.fsc", "w").write(L.program())
open(sys.argv[2] + "/in.bin", "wb").write(L.pack_input(w, k))
open(sys.argv[2] + "/want.bin", "wb").write(L.expected(w, k))
c = L.classes(w)
print(f"  ok: reference agrees with CPython binary16 on every non-NaN input and quiets NaNs keeping the payload; "
      f"{len(w)} f32 inputs ({', '.join(f'{n} {v}' for v, n in c.items())}), all {len(k)} f16 values")
PY

# 2. offline: spirv-val, no PackHalf/UnpackHalf, no f16 type, no f16 cap
VKS="1.0 1.1 1.2 1.3 1.4"
gpus="$(for v in $VKS; do printf 'vulkan:%s,' "$v"; done)"
CFGS="O0 O2 O2f"
cflags() { case "$1" in O0) echo "-O0" ;; O2) echo "-O2" ;; O2f) echo "-O2 --fast-math" ;; esac; }
for c in $CFGS; do
    # shellcheck disable=SC2046
    "$FICSHC" $(cflags "$c") -I "$ROOT" --gpu="${gpus%,}" "$WORK/half.fsc" -o "$WORK/fat_$c" 2> "$WORK/fat_$c.err" ||
        fail "$c: g5c_h/g5c_g did not build for Vulkan 1.0-1.4: $(head -n 3 "$WORK/fat_$c.err")"
    python3 -I - "$WORK/fat_$c" "$c" << 'PY' || exit 1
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
seen = set()
for m in range(meta_cnt):
    kid, be, sub = struct.unpack_from('<III', data, mbase + m * 88)
    cap_lo, = struct.unpack_from('<Q', data, mbase + m * 88 + 56)
    if be != 1:
        continue
    seen.add((names[kid], sub))
    if cap_lo & (1 << 1):
        print(f"FAIL: {sys.argv[2]}: {names[kid]} vk{sub} needs f16 (cap_lo=0x{cap_lo:x}); the conversions use no f16 type",
              file=sys.stderr)
        sys.exit(1)
want = {(k, s) for k in ("g5c_h", "g5c_g") for s in (10, 11, 12, 13, 14)}
if seen != want:
    print(f"FAIL: {sys.argv[2]}: Vulkan bundle entries {sorted(seen)}", file=sys.stderr)
    sys.exit(1)
PY
done
echo "  ok: no bundle entry of g5c_h/g5c_g needs f16 (Vulkan 1.0-1.4, -O0/-O2/-O2 --fast-math)"
if gpu_tool spirv "G5c spirv-val of the half conversions"; then
    for c in $CFGS; do
        d="$WORK/spv_$c"
        mkdir -p "$d"
        # shellcheck disable=SC2046
        "$FICSHC" $(cflags "$c") -I "$ROOT" --gpu="${gpus%,}" --gpu-emit-only --gpu-emit-dir="$d" "$WORK/half.fsc" \
            2> "$d/err.txt" || fail "$c: --gpu-emit-only: $(head -n 3 "$d/err.txt")"
        for k in g5c_h g5c_g; do
            for v in $VKS; do
                s="$d/$k.vk${v/./}.spv"
                [ -f "$s" ] || fail "$c: no Vulkan $v module for $k"
                spirv-val --target-env "vulkan$v" "$s" > "$d/val.txt" 2>&1 || fail "$c $k vulkan:$v: spirv-val: $(head -n 3 "$d/val.txt")"
                a="$d/$k.vk${v/./}.spvasm"
                spirv-dis "$s" > "$a" 2>&1 || fail "$c $k vulkan:$v: spirv-dis"
                if grep -qE 'PackHalf2x16|UnpackHalf2x16|OpTypeFloat 16|OpCapability Float16$' "$a"; then
                    fail "$c $k vulkan:$v: the conversion uses $(grep -oE 'PackHalf2x16|UnpackHalf2x16|OpTypeFloat 16|OpCapability Float16$' "$a" | sort -u | tr '\n' ' ')"
                fi
            done
        done
    done
    echo "  ok: spirv-val for Vulkan 1.0-1.4 (-O0/-O2/-O2 --fast-math); no PackHalf2x16/UnpackHalf2x16, f16 type or Float16"
fi

# 3. live, bit-exact against the reference
compare() { # compare <what> <out>
    cmp -s "$2" "$WORK/want.bin" && return 0
    python3 -I - "$ROOT/tests/gpu" "$WORK/in.bin" "$2" "$1" << 'PY'
import struct, sys
sys.path.insert(0, sys.argv[1])
import g5c_half_lib as L
w, k = L.inputs()
cnt, ex = L.mismatches(w, k, open(sys.argv[3], "rb").read())
print(f"FAIL: {sys.argv[4]}: results differ from the host's bits: {cnt}", file=sys.stderr)
for e in ex:
    print("  " + e, file=sys.stderr)
PY
    exit 1
}
vk_live() { # vk_live <backend>
    local be="$1" o v out rc
    for o in O0 O2; do
        [ -x "$WORK/vk_$o" ] || "$FICSHC" -$o -I "$ROOT" --gpu=vulkan:1.0,vulkan:1.1,vulkan:1.2,vulkan:1.4 \
            "$WORK/half.fsc" -o "$WORK/vk_$o" 2> "$WORK/vk_$o.err" || fail "build vk_$o: $(head -n 3 "$WORK/vk_$o.err")"
        for v in 1.0 1.1 1.2 1.4; do
            out="$WORK/${be}_${o}_$v"
            set +e
            FICSH_GPU_BACKEND=$be FICSH_GPU_VK_VERSION=$v FICSH_GPU_VK_VALIDATE=1 timeout 300 \
                "$WORK/vk_$o" < "$WORK/in.bin" > "$out.out" 2> "$out.err"
            rc=$?
            set -e
            gpu_vk_val_clean "-$o $be Vulkan $v" "$out.out" "$out.err" || exit 1
            [ "$rc" = 0 ] || fail "-$o $be Vulkan $v: exited $rc: $(head -c 600 "$out.err")"
            compare "-$o $be Vulkan $v" "$out.out"
            rm -f "$out.out"
        done
    done
    echo "  ok: live $be: @f32_to_f16 / @f16_to_f32 bit-exact on Vulkan 1.0, 1.1, 1.2, 1.4 (-O0/-O2; validation layer on, no message on stdout or stderr)"
}
if gpu_has vulkan "G5c live half conversions (hardware Vulkan)" validate; then
    vk_live vulkan
fi
if gpu_has lavapipe "G5c live half conversions (lavapipe)" validate; then
    vk_live lavapipe
fi
if gpu_has amd "G5c live half conversions (AMD ROCr: the same bits on the native backend)"; then
    "$FICSHC" -O2 -I "$ROOT" --gpu=amd:gfx1101 "$WORK/half.fsc" -o "$WORK/amd" 2> "$WORK/amd.err" ||
        fail "build amd: $(head -n 3 "$WORK/amd.err")"
    set +e
    FICSH_GPU_BACKEND=amd timeout 300 "$WORK/amd" < "$WORK/in.bin" > "$WORK/amd.out" 2> "$WORK/amd.run.err"
    rc=$?
    set -e
    [ "$rc" = 0 ] || fail "AMD: exited $rc: $(head -c 600 "$WORK/amd.run.err")"
    compare "AMD (ROCr) -O2" "$WORK/amd.out"
    echo "  ok: live AMD (ROCr): the same bits as the reference"
fi

# 4. f16 arithmetic still declares the f16 type (DenormPreserve 16)
cat > "$WORK/cm.fsc" << 'EOF'
import std.io
import std.gpu

// D = A * B + C with A diagonal (f16 subnormals, both signs), B[k][c] = 2^c, C = 0: one nonzero product per result,
// exact in f32 (a subnormal f16 times a power of two is a normal f32)
@kernel(workgroup = [64, 1, 1])
fn g5c_cm(a: *const global u16, b: *const global u16, c: *const global f32, d: *global f32, stride: u32) {
    @coop_mma_16x16x16_f16_f32(a, b, c, d, stride)
}

fn main() -> i32 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { io_eprintln("SKIP: no GPU device"); return 77i32 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var ha: [256]u16
    var hb: [256]u16
    var hc: [256]f32
    var hd: [256]f32
    for i in 0..256 { ha[i] = 0u16; hc[i] = 0.0f32; hd[i] = 0.0f32 }
    for r in 0..16 {
        var s = ((r as u32) * 61u32 + 1u32) & 0x3FFu32
        if (r & 1) == 1 { s = s | 0x8000u32 }
        ha[r * 16 + r] = s as u16
    }
    for k in 0..16 { for cc in 0..16 { hb[k * 16 + cc] = (0x3C00u32 + ((cc as u32) << 10u32)) as u16 } }
    var da = gpu_alloc[u16](&dev, 256); defer gpu_free(&dev, &da)
    var db = gpu_alloc[u16](&dev, 256); defer gpu_free(&dev, &db)
    var dc = gpu_alloc[f32](&dev, 256); defer gpu_free(&dev, &dc)
    var dd = gpu_alloc[f32](&dev, 256); defer gpu_free(&dev, &dd)
    if gpu_upload(&q, &da, ha[0..256]) != GPU_OK { return 2i32 }
    if gpu_upload(&q, &db, hb[0..256]) != GPU_OK { return 2i32 }
    if gpu_upload(&q, &dc, hc[0..256]) != GPU_OK { return 2i32 }
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    let rc = @gpu_launch(&q, cfg, g5c_cm, gpu_const_ptr[u16](&da), gpu_const_ptr[u16](&db), gpu_const_ptr[f32](&dc),
                         gpu_ptr[f32](&dd), 16u32)
    if rc == GPU_ERR_UNSUPPORTED { io_eprintln("g5c_cm: GPU_ERR_UNSUPPORTED"); return 4i32 }
    if rc != GPU_OK { io_eprintln("launch g5c_cm failed"); return 3i32 }
    if gpu_download(&q, hd[0..256], &dd) != GPU_OK { return 5i32 }
    var exact: i64 = 0
    var flushed: i64 = 0
    var other: i64 = 0
    for r in 0..16 {
        let s = ha[r * 16 + r] as u32
        for cc in 0..16 {
            var want = ((s & 0x3FFu32) as f32)
            for e in 0..24 { want = want * 0.5f32 }
            for p in 0..cc { want = want * 2.0f32 }
            if (s & 0x8000u32) != 0u32 { want = -want }
            let got = hd[r * 16 + cc]
            if got == want { exact += 1 } else if got == 0.0f32 { flushed += 1 } else { other += 1 }
        }
    }
    io_print("exact "); io_print_i64(exact); io_print(" flushed "); io_print_i64(flushed); io_println("")
    if other != 0 { io_eprintln("FAIL g5c_cm: results neither exact nor flushed"); return 1i32 }
    return 0i32
}
EOF
if gpu_tool spirv "G5c f16 type of @coop_mma_16x16x16_f16_f32"; then
    d="$WORK/spv_cm"
    mkdir -p "$d"
    "$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:1.2,vulkan:1.3,vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$d" "$WORK/cm.fsc" \
        2> "$d/err.txt" || fail "g5c_cm: --gpu-emit-only: $(head -n 3 "$d/err.txt")"
    for v in 1.2 1.3 1.4; do
        s="$d/g5c_cm.vk${v/./}.spv"
        [ -f "$s" ] || fail "no Vulkan $v module for g5c_cm"
        spirv-val --target-env "vulkan$v" "$s" > "$d/val.txt" 2>&1 || fail "g5c_cm vulkan:$v: spirv-val: $(head -n 3 "$d/val.txt")"
        spirv-dis "$s" > "$d/cm.spvasm" 2>&1 || fail "g5c_cm vulkan:$v: spirv-dis"
        grep -q 'OpTypeFloat 16' "$d/cm.spvasm" || fail "g5c_cm vulkan:$v: no f16 type"
        grep -qE 'OpExecutionMode %[A-Za-z0-9_]+ DenormPreserve 16$' "$d/cm.spvasm" || fail "g5c_cm vulkan:$v: no DenormPreserve 16"
    done
    echo "  ok: @coop_mma_16x16x16_f16_f32 declares the f16 type and DenormPreserve 16 (Vulkan 1.2-1.4, spirv-val)"
fi
cm_live() { # cm_live <backend>
    local be="$1" out="$WORK/cm_$1" rc kept
    [ -x "$WORK/cm" ] || "$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:1.2 "$WORK/cm.fsc" -o "$WORK/cm" 2> "$WORK/cm.err" ||
        fail "build cm: $(head -n 3 "$WORK/cm.err")"
    set +e
    FICSH_GPU_BACKEND=$be FICSH_GPU_VK_VERSION=1.2 FICSH_GPU_VK_VALIDATE=1 FICSH_GPU_DEBUG=1 timeout 60 "$WORK/cm" \
        > "$out.out" 2> "$out.err"
    rc=$?
    set -e
    gpu_vk_val_clean "$be Vulkan 1.2 g5c_cm" "$out.out" "$out.err" || exit 1
    if [ "$rc" = 4 ] && grep -q "@gpu_launch rejected: kernel 'g5c_cm' requires capability" "$out.err"; then
        echo "  note: $be: g5c_cm refused ($(grep -o "requires capability [^;]*" "$out.err" | head -n 1)); f16 subnormals not checked"
        return 0
    fi
    [ "$rc" = 0 ] || fail "$be Vulkan 1.2 g5c_cm: exited $rc: $(head -c 600 "$out.err")"
    kept="$(sed -n 's/^\[ficsh-gpu vulkan\] subnormals kept in kernels: //p' "$out.err")"
    case ", $kept, " in
        *", f16, "*)
            grep -qx "exact 256 flushed 0" "$out.out" || fail "$be Vulkan 1.2 g5c_cm: keeps f16 subnormals ($kept) but: $(cat "$out.out")"
            if grep -q "note: Vulkan device" "$out.err"; then fail "$be Vulkan 1.2 g5c_cm: keeps f16 subnormals but printed the note"; fi
            echo "  ok: live $be Vulkan 1.2: f16 subnormal inputs of g5c_cm kept (DenormPreserve 16 honoured; validation layer on, no message)" ;;
        *)
            grep -q "^\[ficsh-gpu\] note: .*cannot keep .*f16.* subnormals in kernels; kernel 'g5c_cm'" "$out.err" ||
                fail "$be Vulkan 1.2 g5c_cm: keeps '$kept' but the note does not name f16: $(head -c 600 "$out.err")"
            echo "  ok: live $be Vulkan 1.2: no f16 subnormals ($kept): the note names f16, g5c_cm runs: $(cat "$out.out") (validation layer on, no message)" ;;
    esac
}
if gpu_has vulkan "G5c live f16 subnormals of @coop_mma (hardware Vulkan)" validate; then
    cm_live vulkan
fi
if gpu_has lavapipe "G5c live f16 subnormals of @coop_mma (lavapipe)" validate; then
    cm_live lavapipe
fi

gpu_summary
echo "PASS: test_g5c_vk_half.sh (G5c Part B)"
