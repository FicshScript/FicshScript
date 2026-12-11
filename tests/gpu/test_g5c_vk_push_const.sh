#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G5c Part A: 16- and 8-bit push constants (u16/i16 and u8/i8/bool kernel parameters) on every Vulkan version.
#
# A kernel with such parameters declares StoragePushConstant16 / StoragePushConstant8, which run only where the device
# reports storagePushConstant16 / storagePushConstant8 and the application enabled it. G5b checked that on Vulkan 1.0
# only; on 1.1+ the runtime neither read nor enabled the features, so a module with them was created on any device
# (VUID-RuntimeSpirv-storagePushConstant16-06333, -storagePushConstant8-06330). Each Vulkan module now records
# push_constant_16bit / push_constant_8bit in its bundle caps; the runtime sets them only for a feature it enabled, and
# refuses a kernel that needs a missing one at launch (one stderr line per kernel, then GPU_ERR_UNSUPPORTED).
#
#   1. Offline: kernels with u16/i16, u8/i8, bool, a struct with u16 and u8 fields, and only u32 parameters, for
#      Vulkan 1.0-1.4 at -O0/-O2: bundle cap bits push_constant_16bit/8bit exactly where the parameters need them,
#      storage_16bit/8bit (buffer access) not set by parameters, and every module passes spirv-val.
#   2. Live RADV and lavapipe on Vulkan 1.0, 1.1, 1.2 and 1.4 with the validation layer: every kernel exact.
#   3. The same under tests/gpu/vk_layer/vk_hide_layer.fsc hiding storagePushConstant16, storagePushConstant8 or both
#      (below the validation layer): the kernels that need a hidden feature are refused with one line each (also when
#      launched again), the others stay exact, and the validation layer reports nothing.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

cat > "$WORK/pc.fsc" << 'EOF'
import std.io
import std.gpu

struct SP { a: u16, b: u8, d: u32 }

@kernel(workgroup = [64, 1, 1])
fn g5c_p16(o: []global u32, a: u16, b: i16) {
    let i = @global_id_x()
    o[i] = (a as u32) + (((b as i32) * 3i32) as u32) + i
}

@kernel(workgroup = [64, 1, 1])
fn g5c_p8(o: []global u32, a: u8, b: i8) {
    let i = @global_id_x()
    o[i] = (a as u32) * 5u32 + (((b as i32) - 1i32) as u32) + i
}

@kernel(workgroup = [64, 1, 1])
fn g5c_pb(o: []global u32, f: bool, k: u32) {
    let i = @global_id_x()
    var v = k
    if f { v = v + 11u32 }
    o[i] = v + i
}

@kernel(workgroup = [64, 1, 1])
fn g5c_ps(o: []global u32, s: SP) {
    let i = @global_id_x()
    o[i] = (s.a as u32) + ((s.b as u32) << 16u32) + s.d + i
}

@kernel(workgroup = [64, 1, 1])
fn g5c_p32(o: []global u32, k: u32, m: i32) {
    let i = @global_id_x()
    o[i] = k + (m as u32) + i
}

fn report(name: *const u8, rc: i64, h: []u32, want: u32) -> bool {
    io_print(name)
    if rc == GPU_ERR_UNSUPPORTED { io_println(": unsupported"); return true }
    if rc != GPU_OK { io_println(": launch failed"); return false }
    var i: i64 = 0
    while i < 64 {
        if h[i] != want + (i as u32) { io_println(": wrong"); return false }
        i += 1
    }
    io_println(": ok")
    return true
}

fn main() -> i32 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { io_eprintln("SKIP: no GPU device"); return 77i32 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var bo = gpu_alloc[u32](&dev, 64)
    defer gpu_free(&dev, &bo)
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    var h: [64]u32
    var good = true
    var round = 0
    while round < 2 { // the second round relaunches refused kernels: still one stderr line each
        for i in 0..64 { h[i] = 0u32 }
        let _ = gpu_upload(&q, &bo, h[0..64])
        var rc = @gpu_launch(&q, cfg, g5c_p16, gpu_slice(&bo), 0xFFF0u16, -300i16)
        if rc == GPU_OK && gpu_download(&q, h[0..64], &bo) != GPU_OK { return 5i32 }
        good = report("g5c_p16", rc, h[0..64], 0xFFF0u32 + ((-900i32) as u32)) && good
        rc = @gpu_launch(&q, cfg, g5c_p8, gpu_slice(&bo), 0xC8u8, -100i8)
        if rc == GPU_OK && gpu_download(&q, h[0..64], &bo) != GPU_OK { return 5i32 }
        good = report("g5c_p8", rc, h[0..64], 1000u32 + ((-101i32) as u32)) && good
        rc = @gpu_launch(&q, cfg, g5c_pb, gpu_slice(&bo), true, 40u32)
        if rc == GPU_OK && gpu_download(&q, h[0..64], &bo) != GPU_OK { return 5i32 }
        good = report("g5c_pb", rc, h[0..64], 51u32) && good
        let s = SP { a: 0xBEEFu16, b: 0xA5u8, d: 0x01000000u32 }
        rc = @gpu_launch(&q, cfg, g5c_ps, gpu_slice(&bo), s)
        if rc == GPU_OK && gpu_download(&q, h[0..64], &bo) != GPU_OK { return 5i32 }
        good = report("g5c_ps", rc, h[0..64], 0xBEEFu32 + 0x00A50000u32 + 0x01000000u32) && good
        rc = @gpu_launch(&q, cfg, g5c_p32, gpu_slice(&bo), 0x12345678u32, -8i32)
        if rc == GPU_OK && gpu_download(&q, h[0..64], &bo) != GPU_OK { return 5i32 }
        good = report("g5c_p32", rc, h[0..64], 0x12345670u32) && good
        round += 1
    }
    if !good { return 1i32 }
    return 0i32
}
EOF

# 1. offline: bundle caps and spirv-val, Vulkan 1.0-1.4
VKS="1.0 1.1 1.2 1.3 1.4"
gpus="$(for v in $VKS; do printf 'vulkan:%s,' "$v"; done)"
for o in O0 O2; do
    "$FICSHC" -$o -I "$ROOT" --gpu="${gpus%,}" "$WORK/pc.fsc" -o "$WORK/pc_$o" 2> "$WORK/build_$o.err" ||
        fail "-$o: the push-constant kernels did not build for Vulkan 1.0-1.4: $(head -n 3 "$WORK/build_$o.err")"
    python3 -I - "$WORK/pc_$o" "$o" << 'PY' || exit 1
import struct, sys
data = open(sys.argv[1], 'rb').read()
opt = sys.argv[2]
off = data.find(b'FICSHGPU')
assert off >= 0, "no FICSHGPU bundle"
ver, k_cnt, blob_cnt, meta_cnt = struct.unpack_from('<IIII', data, off + 8)
assert ver == 2, f"expected bundle v2, got {ver}"
names = []
for k in range(k_cnt):
    _, _, _, _, noff, nlen = struct.unpack_from('<IIIIII', data, off + 32 + k * 24)
    names.append(data[off + noff: off + noff + nlen].decode())
mbase = off + 32 + k_cnt * 24
PC16, PC8, SB8, SB16 = 1 << 13, 1 << 14, 1 << 20, 1 << 21
want = {'g5c_p16': PC16, 'g5c_p8': PC8, 'g5c_pb': PC8, 'g5c_ps': PC16 | PC8, 'g5c_p32': 0}
seen = {}
bad = []
for m in range(meta_cnt):
    kid, be, sub = struct.unpack_from('<III', data, mbase + m * 88)
    cap_lo, = struct.unpack_from('<Q', data, mbase + m * 88 + 56)
    if be != 1:
        continue
    k = names[kid]
    seen.setdefault(k, set()).add(sub)
    got = cap_lo & (PC16 | PC8 | SB8 | SB16)
    if got != want[k]:
        bad.append(f"{k} vk{sub}: push_constant_16bit={bool(got & PC16)} push_constant_8bit={bool(got & PC8)} "
                   f"storage_16bit={bool(got & SB16)} storage_8bit={bool(got & SB8)} (want 16bit={bool(want[k] & PC16)} "
                   f"8bit={bool(want[k] & PC8)}, no storage bits; cap_lo=0x{cap_lo:x})")
for k in want:
    if seen.get(k) != {10, 11, 12, 13, 14}:
        bad.append(f"{k}: Vulkan modules {sorted(seen.get(k, []))}, want 10-14")
if bad:
    print(f"FAIL: -{opt}: bundle caps of 16/8-bit push constants:", file=sys.stderr)
    for b in bad[:12]:
        print("  " + b, file=sys.stderr)
    sys.exit(1)
PY
done
echo "  ok: bundle caps push_constant_16bit/8bit exactly for u16/i16, u8/i8, bool and struct parameters (Vulkan 1.0-1.4, -O0/-O2)"
if gpu_tool spirv "G5c spirv-val of 16/8-bit push constants"; then
    for o in O0 O2; do
        d="$WORK/spv_$o"
        mkdir -p "$d"
        "$FICSHC" -$o -I "$ROOT" --gpu="${gpus%,}" --gpu-emit-only --gpu-emit-dir="$d" "$WORK/pc.fsc" 2> "$d/err.txt" ||
            fail "-$o: --gpu-emit-only: $(head -n 3 "$d/err.txt")"
        for k in g5c_p16 g5c_p8 g5c_pb g5c_ps g5c_p32; do
            for v in $VKS; do
                s="$d/$k.vk${v/./}.spv"
                [ -f "$s" ] || fail "-$o: no Vulkan $v module for $k"
                spirv-val --target-env "vulkan$v" "$s" > "$d/val.txt" 2>&1 ||
                    fail "-$o $k vulkan:$v: spirv-val: $(head -n 3 "$d/val.txt")"
            done
        done
    done
    echo "  ok: every module passes spirv-val for its Vulkan version (-O0/-O2)"
fi

# 2./3. live, validation layer on (both streams checked), with and without hidden features
# check_run <label> <out> <err> <rc> <miss16 0|1> <miss8 0|1>
check_run() {
    local what="$1" out="$2" err="$3" rc="$4" m16="$5" m8="$6" k exp n caps
    gpu_vk_val_clean "$what" "$out" "$err" || exit 1
    [ "$rc" = 0 ] || fail "$what: exited $rc: $(head -c 600 "$err")"
    for k in g5c_p16 g5c_p8 g5c_pb g5c_ps g5c_p32; do
        exp=ok
        case "$k" in
            g5c_p16) [ "$m16" = 1 ] && exp=unsupported ;;
            g5c_p8 | g5c_pb) [ "$m8" = 1 ] && exp=unsupported ;;
            g5c_ps) { [ "$m16" = 1 ] || [ "$m8" = 1 ]; } && exp=unsupported ;;
        esac
        [ "$(grep -cx "$k: $exp" "$out")" = 2 ] || fail "$what: $k: want '$exp' in both rounds, got: $(grep "^$k:" "$out" | tr '\n' ' ')"
        n="$(grep -c "@gpu_launch rejected: kernel '$k' " "$err" || true)"
        if [ "$exp" = ok ]; then
            [ "$n" = 0 ] || fail "$what: $k ran but has a rejection line"
            continue
        fi
        [ "$n" = 1 ] || fail "$what: $k: want one rejection line over two launches, got $n: $(grep "kernel '$k'" "$err" | head -n 3)"
        caps=""
        case "$k" in
            g5c_p16) caps="push_constant_16bit" ;;
            g5c_p8 | g5c_pb) caps="push_constant_8bit" ;;
            g5c_ps)
                [ "$m16" = 1 ] && caps="push_constant_16bit"
                [ "$m8" = 1 ] && caps="${caps:+$caps, }push_constant_8bit" ;;
        esac
        grep -q "@gpu_launch rejected: kernel '$k' requires capability $caps not supported by this Vulkan device (api=1\.[0-9]); returning GPU_ERR_UNSUPPORTED" "$err" ||
            fail "$what: $k: rejection line does not name exactly '$caps': $(grep "kernel '$k'" "$err" | head -n 1)"
    done
}
vk_live() { # vk_live <backend>
    local be="$1" o v hide out rc m16 m8 dev16 dev8 notes=""
    gpu_vk_hide_layer "$WORK/layer" || exit 1
    for o in O0 O2; do
        [ -x "$WORK/live_$o" ] || "$FICSHC" -$o -I "$ROOT" --gpu=vulkan:1.0,vulkan:1.1,vulkan:1.2,vulkan:1.4 "$WORK/pc.fsc" \
            -o "$WORK/live_$o" 2> "$WORK/live_$o.err" || fail "build live_$o: $(head -n 3 "$WORK/live_$o.err")"
        for v in 1.0 1.1 1.2 1.4; do
            out="$WORK/${be}_${o}_${v}_none"
            set +e
            FICSH_GPU_BACKEND=$be FICSH_GPU_VK_VERSION=$v FICSH_GPU_VK_VALIDATE=1 FICSH_GPU_DEBUG=1 timeout 60 \
                "$WORK/live_$o" > "$out.out" 2> "$out.err"
            rc=$?
            set -e
            # what the device itself has, as the runtime reports it
            dev16=1; dev8=1
            if grep -qE '^\[ficsh-gpu vulkan\] (Vulkan 1\.0: )?no 16-bit' "$out.err"; then dev16=0; fi
            if grep -qE '^\[ficsh-gpu vulkan\] (Vulkan 1\.0: )?no (16-bit or )?8-bit' "$out.err"; then dev8=0; fi
            if [ "$dev16$dev8" = 11 ] && ! grep -qE "^\[ficsh-gpu vulkan\] (Vulkan 1\.0: )?16- and 8-bit push constants enabled" "$out.err"; then
                fail "-$o $be Vulkan $v: the runtime did not say whether it enabled 16/8-bit push constants (exit $rc): $(head -c 400 "$out.err")"
            fi
            check_run "-$o $be Vulkan $v" "$out.out" "$out.err" "$rc" $((1 - dev16)) $((1 - dev8))
            [ "$dev16$dev8" = 11 ] || notes="$notes (Vulkan $v device without 16/8-bit push constants: refused)"
            for hide in pc16 pc8 pc16,pc8; do
                out="$WORK/${be}_${o}_${v}_${hide/,/_}"
                set +e
                env $GPU_VK_HIDE_ENV FICSH_TEST_VK_HIDE=$hide FICSH_TEST_VK_HIDE_LOG=1 FICSH_GPU_BACKEND=$be \
                    FICSH_GPU_VK_VERSION=$v FICSH_GPU_VK_VALIDATE=1 FICSH_GPU_DEBUG=1 timeout 60 \
                    "$WORK/live_$o" > "$out.out" 2> "$out.err"
                rc=$?
                set -e
                grep -qE '^\[vk-hide\] VkPhysicalDevice(16BitStorage|8BitStorage|Vulkan11|Vulkan12)Features' "$out.err" ||
                    fail "-$o $be Vulkan $v hide=$hide: the test layer did not see a feature query (not loaded?): $(head -c 400 "$out.err")"
                m16=$((1 - dev16)); m8=$((1 - dev8))
                case ",$hide," in *,pc16,*) m16=1 ;; esac
                case ",$hide," in *,pc8,*) m8=1 ;; esac
                check_run "-$o $be Vulkan $v hide=$hide" "$out.out" "$out.err" "$rc" "$m16" "$m8"
            done
        done
    done
    echo "  ok: live $be: every kernel exact on Vulkan 1.0, 1.1, 1.2, 1.4$notes; with storagePushConstant16/8 hidden (pc16, pc8, both) exactly the kernels that need them refused, one line each (-O0/-O2; validation layer on, no message on stdout or stderr)"
}
if gpu_has vulkan "G5c live 16/8-bit push constants (hardware Vulkan)" validate; then
    vk_live vulkan
fi
if gpu_has lavapipe "G5c live 16/8-bit push constants (lavapipe)" validate; then
    vk_live lavapipe
fi

gpu_summary
echo "PASS: test_g5c_vk_push_const.sh (G5c Part A)"
