#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G1c: 16-byte private (scratch) loads and stores on AMD. A u32x4/f32x4 value in private memory (a union, an array
# of vectors, a vector local whose address is taken) is loaded with one scratch_load_b128 (dwordx4 on gfx9/gfx10)
# and stored with one scratch_store_b128 (two 8-byte halves until G1d modelled the GFX9 store-data hazard; see
# test_g1d_amd_store_hazard.sh). Before, every access of more than 8 bytes used the 8-byte opcodes: loads left
# the upper two VGPRs undefined (the post-RA machine-code check failed with an internal error, e.g. for
# F6_spv_union_unaligned on every amd:* target) and stores wrote 8 bytes or fewer (silent wrong code, e.g. arr_v).
#
#   1. un_rd, un_wr, arr_v and sl_v compile at -O0 and -O2 for gfx908/942/1030/1101/1200, with scratch_load_b128
#      (dwordx4) in every code object.
#   2. All four simulate exactly against a reference on those targets; verify_amd_hsaco passes.
#   3. Live on gfx1101 via ROCr: all four match the host reference (skipped without a device).

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

cat > "$WORK/g1c.fsc" << 'FSC'
import std.io
import std.mem
import std.gpu

union U16 { b: [16]u8, w: [4]u32, v: u32x4 }

// 16 bytes written one at a time, read back as one vector (the union pattern of F6_spv_union_unaligned)
@kernel(workgroup = [64, 1, 1])
fn un_rd(out: []global u32x4, data: []const global u32) {
    let i = @global_id_x()
    var u: U16
    var k: u32 = 0u32
    while k < 16u32 {
        u.b[k] = (data[(i * 16u32 + k) & 1023u32] & 0xFFu32) as u8
        k += 1u32
    }
    out[i] = u.v
}

// One vector stored into the union, read back byte by byte and as a word
@kernel(workgroup = [64, 1, 1])
fn un_wr(out: []global u32x4, data: []const global u32) {
    let i = @global_id_x()
    var u: U16
    u.v = u32x4(data[i & 1023u32], data[(i + 1u32) & 1023u32], data[(i + 2u32) & 1023u32], data[(i + 3u32) & 1023u32])
    var h: u32 = 0u32
    var k: u32 = 0u32
    while k < 16u32 {
        h = h * 31u32 + (u.b[k] as u32)
        k += 1u32
    }
    out[i] = u32x4(h, u.w[i & 3u32], 0u32, i)
}

// A private array of vectors indexed per lane
@kernel(workgroup = [64, 1, 1])
fn arr_v(out: []global u32x4, data: []const global u32) {
    let i = @global_id_x()
    var a: [4]u32x4
    var k: u32 = 0u32
    while k < 4u32 {
        let d = data[(i + k) & 1023u32]
        a[k] = u32x4(d, d ^ 0x1111u32, d + k, i)
        k += 1u32
    }
    out[i] = a[i & 3u32] + a[(i + 1u32) & 3u32]
}

// A vector local whose address is taken stays in a private slot
@kernel(workgroup = [64, 1, 1])
fn sl_v(out: []global u32x4, data: []const global u32) {
    let i = @global_id_x()
    var v = u32x4(data[i & 1023u32], i, 7u32, data[(i + 5u32) & 1023u32])
    var w: u32x4
    let p = &v
    *p = *p + u32x4.splat(data[(i + 1u32) & 1023u32])
    if (i & 1u32) != 0u32 { w = v + v } else { w = v }
    out[i] = v + w
}

fn byte_at(hd: []u32, i: u32, k: u32) -> u32 {
    return hd[((i * 16u32 + k) & 1023u32) as i64] & 0xFFu32
}

fn ref_lane(kn: i64, i: u32, j: i64, hd: []u32) -> u32 {
    if kn == 0 {
        let k = (j as u32) * 4u32
        return byte_at(hd, i, k) | (byte_at(hd, i, k + 1u32) << 8u32) | (byte_at(hd, i, k + 2u32) << 16u32) | (byte_at(hd, i, k + 3u32) << 24u32)
    }
    if kn == 1 {
        if j == 0 {
            var h: u32 = 0u32
            for q in 0..4 {
                let d = hd[((i + (q as u32)) & 1023u32) as i64]
                h = h * 31u32 + (d & 0xFFu32)
                h = h * 31u32 + ((d >> 8u32) & 0xFFu32)
                h = h * 31u32 + ((d >> 16u32) & 0xFFu32)
                h = h * 31u32 + (d >> 24u32)
            }
            return h
        }
        if j == 1 { return hd[((i + (i & 3u32)) & 1023u32) as i64] }
        if j == 2 { return 0u32 }
        return i
    }
    if kn == 2 {
        var s: u32 = 0u32
        for t in 0..2 {
            let k = (i + (t as u32)) & 3u32
            let d = hd[((i + k) & 1023u32) as i64]
            if j == 0 { s = s + d }
            else if j == 1 { s = s + (d ^ 0x1111u32) }
            else if j == 2 { s = s + d + k }
            else { s = s + i }
        }
        return s
    }
    let add = hd[((i + 1u32) & 1023u32) as i64]
    var v: u32 = 7u32
    if j == 0 { v = hd[(i & 1023u32) as i64] }
    else if j == 1 { v = i }
    else if j == 3 { v = hd[((i + 5u32) & 1023u32) as i64] }
    v = v + add
    if (i & 1u32) != 0u32 { return v * 3u32 }
    return v * 2u32
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { io_eprintln("SKIP: no GPU device"); return 77 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 2u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    let pd = heap_alloc(1024 * 4); defer heap_free(pd)
    let po = heap_alloc(128 * 16); defer heap_free(po)
    let hd = (pd as *u32)[0..1024]
    let ho = (po as *u32x4)[0..128]
    for k in 0..1024 { hd[k] = (k as u32) * 2654435761u32 + 12345u32 }
    var dd = gpu_alloc[u32](&dev, 1024); defer gpu_free(&dev, &dd)
    var dout = gpu_alloc[u32x4](&dev, 128); defer gpu_free(&dev, &dout)
    if gpu_upload(&q, &dd, hd) != GPU_OK { return 2 }
    var bad: i64 = 0
    for kn in 0..4 {
        for k in 0..128 { ho[k] = u32x4.splat(0xEEEEEEEEu32) }
        if gpu_upload(&q, &dout, ho) != GPU_OK { return 2 }
        var rc: i64 = 0
        if kn == 0 { rc = @gpu_launch(&q, cfg, un_rd, gpu_slice(&dout), gpu_slice(&dd)) }
        else if kn == 1 { rc = @gpu_launch(&q, cfg, un_wr, gpu_slice(&dout), gpu_slice(&dd)) }
        else if kn == 2 { rc = @gpu_launch(&q, cfg, arr_v, gpu_slice(&dout), gpu_slice(&dd)) }
        else { rc = @gpu_launch(&q, cfg, sl_v, gpu_slice(&dout), gpu_slice(&dd)) }
        if rc != GPU_OK { io_print("launch rc="); io_print_i64(rc); io_println(""); return 3 }
        if gpu_download(&q, ho, &dout) != GPU_OK { return 4 }
        var kb: i64 = 0
        for k in 0..128 {
            let g = ho[k]
            if g[0] != ref_lane(kn, k as u32, 0, hd) { kb += 1 }
            else if g[1] != ref_lane(kn, k as u32, 1, hd) { kb += 1 }
            else if g[2] != ref_lane(kn, k as u32, 2, hd) { kb += 1 }
            else if g[3] != ref_lane(kn, k as u32, 3, hd) { kb += 1 }
        }
        if kb != 0 { io_print("BAD kernel "); io_print_i64(kn); io_print(" mismatches="); io_print_i64(kb); io_println("") }
        bad += kb
    }
    if bad != 0 { return 1 }
    io_println("ok")
    return 0
}
FSC

TARGETS="gfx908 gfx942 gfx1030 gfx1101 gfx1200"

# 1. Build. One code object holds all four kernels; it is named after the first (un_rd.hsaco).
for o in O0 O2; do
    for t in $TARGETS; do
        d="$WORK/$o/$t"
        mkdir -p "$d"
        "$FICSHC" -I "$ROOT" -$o --gpu=amd:$t --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$WORK/g1c.fsc" \
            2> "$d/err.txt" || fail "g1c.fsc did not compile (-$o, $t): $(head -n 3 "$d/err.txt")"
        for k in un_rd un_wr arr_v sl_v; do
            sed -n "/GPU ASM: $k /,/GPU ASM: /p" "$d/err.txt" | grep -E "scratch_load_(b128|dwordx4) " > /dev/null ||
                fail "$k (-$o, $t) has no 16-byte private load; the test no longer covers the path"
        done
    done
done
echo "  ok: un_rd, un_wr, arr_v, sl_v compile at -O0/-O2 for $TARGETS with 16-byte private loads"

# 2. Simulator against a reference, then verify_amd_hsaco
if gpu_tool llvm "simulator / verify_amd_hsaco 16-byte private access checks"; then
    python3 -I - "$ROOT/tools" "$WORK" "$TARGETS" << 'PY'
import os, struct, sys
tools, work, targets = sys.argv[1], sys.argv[2], sys.argv[3].split()
sys.path.insert(0, tools)
import run_gpu_isa_sim as R
import sim_amd_hsaco as S
M = 0xFFFFFFFF
data = [(k * 2654435761 + 12345) & M for k in range(1024)]

def ref_un_rd(i):
    bs = bytes(data[(i * 16 + k) & 1023] & 0xFF for k in range(16))
    return [int.from_bytes(bs[4 * j:4 * j + 4], "little") for j in range(4)]

def ref_un_wr(i):
    d = [data[(i + j) & 1023] for j in range(4)]
    h = 0
    for b in b"".join(x.to_bytes(4, "little") for x in d):
        h = (h * 31 + b) & M
    return [h, d[i & 3], 0, i]

def ref_arr_v(i):
    a = []
    for k in range(4):
        d = data[(i + k) & 1023]
        a.append([d, d ^ 0x1111, (d + k) & M, i])
    return [(x + y) & M for x, y in zip(a[i & 3], a[(i + 1) & 3])]

def ref_sl_v(i):
    add = data[(i + 1) & 1023]
    v = [(x + add) & M for x in (data[i & 1023], i, 7, data[(i + 5) & 1023])]
    return [(x * (3 if i & 1 else 2)) & M for x in v]

parsed = {}
parse = S.parse_hsaco
def parse_once(path):  # run_bin and run_kernel each disassemble the code object; do it once per file
    if path not in parsed:
        parsed[path] = parse(path)
    return parsed[path]
S.parse_hsaco = parse_once

def run(h, kname, ref):
    mem = S.SimMemory()
    p_out = mem.alloc(128 * 16, b"\xee" * (128 * 16), tag="out")
    p_d = mem.alloc(1024 * 4, struct.pack("<1024I", *data), tag="data")
    p_trap = mem.alloc(64, b"\0" * 64, tag="trap")
    args = R.pack_slice(p_out, 128) + R.pack_slice(p_d, 1024)
    R.run_bin("amd", h, kname, (2, 1, 1), (64, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
    trap = struct.unpack("<8I", mem.read_bytes(p_trap, 32))
    tag = f"{os.path.relpath(h, work)} {kname}"
    assert trap[0] == 0, f"{tag}: unexpected trap {trap[:4]}"
    got = struct.unpack("<512I", mem.read_bytes(p_out, 128 * 16))
    bad = [i for i in range(128) if list(got[4 * i:4 * i + 4]) != ref(i)]
    assert not bad, (f"{tag}: {len(bad)} wrong outputs, first out[{bad[0]}]={[hex(x) for x in got[4 * bad[0]:4 * bad[0] + 4]]}, "
                     f"expected {[hex(x) for x in ref(bad[0])]}")

for o in ("O0", "O2"):
    for t in targets:
        h = os.path.join(work, o, t, "un_rd.hsaco")
        for kname, ref in (("un_rd", ref_un_rd), ("un_wr", ref_un_wr), ("arr_v", ref_arr_v), ("sl_v", ref_sl_v)):
            run(h, kname, ref)
print(f"  ok: un_rd, un_wr, arr_v, sl_v simulated exactly on {' '.join(targets)} at -O0 and -O2")
PY
    for o in O0 O2; do
        for t in $TARGETS; do
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" "$WORK/$o/$t/un_rd.hsaco" > /dev/null || fail "$t: verify_amd_hsaco (-$o)"
        done
    done
    echo "  ok: verify_amd_hsaco passes"
fi

# 3. live gfx1101 via ROCr
if gpu_has amd "G1c live AMD 16-byte private access"; then
    for o in O0 O2; do
        "$FICSHC" -$o -I "$ROOT" --gpu=amd:gfx1101 "$WORK/g1c.fsc" -o "$WORK/g1c_live_$o" || fail "build g1c_live_$o"
        set +e
        FICSH_GPU_BACKEND=amd "$WORK/g1c_live_$o" > "$WORK/g1c_live_$o.out" 2>&1
        rc=$?
        set -e
        [ "$rc" = 0 ] || fail "g1c_live_$o on amd exited $rc: $(cat "$WORK/g1c_live_$o.out")"
        grep -qx "ok" "$WORK/g1c_live_$o.out" || fail "g1c_live_$o on amd: $(cat "$WORK/g1c_live_$o.out")"
    done
    echo "  ok: live gfx1101 (ROCr): un_rd, un_wr, arr_v, sl_v match the host reference at -O0 and -O2"
fi

gpu_summary
echo "PASS: test_g1c_amd_priv_v128.sh (G1c)"
