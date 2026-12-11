#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G6a: the AMD hazard recognizer, a port of LLVM 23.1.5's GCNHazardRecognizer and AMDGPUWaitSGPRHazards
# (compiler/amdgpu/amd_hazard.fsc), and check 9 of tools/verify_amd_hsaco.py, which re-derives every rule from the
# code object. Before, ficshc padded only the gfx9 store-data hazard; the kernels below left these hazards in the code:
# VALU-written SGPR/VCC read by a VALU (gfx942/gfx950, 2 wait states), v_readfirstlane of a VALU result (gfx942/950),
# an MFMA result read and its srcC overwritten too soon and a DOT result read too soon (gfx90a/942/950), a VMEM load
# joining a soft clause that overwrites its own address (gfx9 XNACK), an SGPR/EXEC write while a VMEM or LDS access
# still reads it and an LDS access after a branch that follows a VMEM access or the reverse (gfx1010-gfx1013), a VALU
# reading a TRANS result (gfx1100-gfx1103), and SGPRs read by a VALU after an uncommitted SALU or VALU write (gfx12).
# hz_w64 requires 64-lane subgroups (K2: wave64 on RDNA); on gfx11 its divergent loop reads VGPRs written on both sides
# of an EXEC change (VALU partial forwarding) and rewrites SGPR pairs a VALU read as a lane mask (VALU mask write).
#
#   1. The kernels compile at -O0/-O2 for gfx908/90a/942/950/1010/1030/1100/1101/1151/1200 (hz_w64 as wave64 on every
#      target); verify_amd_hsaco --listing passes every code object (check 9 finds no hazard).
#   2. Taking each hazard instruction out (or shortening an s_nop by one wait state) makes check 9 report each rule
#      the kernels expose on each target; each instruction only the port inserts is needed where it is.
#   3. verify_amd_hsaco rejects code objects with one such instruction patched out, naming the rule.
#   4. With llc 23.1.x: for every ported rule (also those no kernel here reaches: vmem-sgpr, div_fmas, trans forwarding,
#      DOT write-after-write, MFMA-MFMA, the 64-bit shift bug, SMEM-to-vector write, WMMA, gfx11 wave64 partial
#      forwarding and mask write, also a mask-write wait LLVM merges into a later SGPR write's wait), check 9 agrees
#      with what llc inserts.
#   5. hz_lds, hz_rl, hz_dot, hz_trans and hz_w64 run exactly in the simulator on gfx908/942/1010/1101/1200 (-O0/-O2);
#      the simulator has no timing, so it shows the inserted instructions change no result, not the hazards themselves.
#   6. Live gfx1101 (ROCr): hz_trans, hz_lds and hz_w64 (wave64) match the host.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

cat > "$WORK/g6a.fsc" << 'FSC'
import std.io
import std.mem
import std.gpu

// LDS reads in a loop, then a global store
@kernel(workgroup = [64, 1, 1])
fn hz_lds(out: []global u32, n: u32) {
    @shared var s: [64]u32
    let lx = @local_id_x()
    s[lx] = lx * 3u32
    @barrier_workgroup()
    var acc: u32 = 0u32
    var k: u32 = 0u32
    while k < n {
        acc = acc + s[(lx + k) & 63u32]
        k += 1u32
    }
    out[@global_id_x()] = acc
}

// A 64-bit atomic through a pointer picked at run time
@kernel(workgroup = [64, 1, 1])
fn hz_rl(a: []global u64, b: []global u64, sel: u32) {
    let i = @global_id_x()
    var p: *global u64 = &b[0]
    if (sel & 1u32) == 0u32 { p = &a[0] }
    let _ = @atomic_fetch_add(&p[i], 0x100000001u64, relaxed)
}

// Division and square roots
@kernel(workgroup = [64, 1, 1])
fn hz_trans(r: []global f32, x: []const global f32, y: []const global f32) {
    let i = @global_id_x()
    r[2u32 * i] = x[i] / y[i]
    r[2u32 * i + 1u32] = @sqrt(x[i]) + y[i]
}

// A dot product whose result feeds the next one and a VALU right away
@kernel(workgroup = [64, 1, 1])
fn hz_dot(out: []global u32, x: []const global u32, y: []const global u32) {
    let i = @global_id_x()
    let a = x[i]
    let b = y[i]
    let d0 = @dot4x8_u32(a, b, i)
    let d1 = @dot4x8_u32(d0, b, a)
    out[i] = d1 + d0 * 3u32
}

// A matrix multiply-accumulate
@kernel(workgroup = [64, 1, 1])
fn hz_mma(a: *const global u16, b: *const global u16, c: *const global f32, d: *global f32, stride: u32) {
    @coop_mma_16x16x16_f16_f32(a, b, c, d, stride)
}

// Two accumulating matrix multiplies
@kernel(workgroup = [64, 1, 1])
fn hz_mma2(a: *const global u16, b: *const global u16, c: *const global f32, d: *global f32, stride: u32) {
    @coop_mma_16x16x16_f16_f32(a, b, c, d, stride)
    @coop_mma_16x16x16_f16_f32(a, b, d as *const global f32, d, stride)
}

struct PtrArgs {
    dst: *global u32,
    src: *const global u32,
    n: u32,
}

struct SArgs {
    dst: []global u32,
    src: []const global u32,
}

struct TailPad {
    a: u64,
    b: u32,
}

struct IntPad {
    tag: u8,
    val: u64,
}

@device
fn pick_buf(sel: u32, a: *global u32, b: *global u32) -> *global u32 {
    if (sel & 1u32) == 0u32 { return a }
    return b
}

// Pointer selects, private arrays and a load through a pointer into them right before a global load (at -O2 on gfx9
// the scratch load overwrites its own address and the global load would join its soft clause)
@kernel(workgroup = [64, 1, 1])
fn hz_clause(a: *global u32, b: *global u32, c: *global u32, pa: PtrArgs, sa: SArgs, sel: u32) {
    let i = @global_id_x()
    if i >= pa.n { return }
    var p_ls = b
    if (sel & 1u32) == 0u32 { p_ls = a }
    let v = p_ls[i]
    p_ls[i] = v + 1u32
    let _old = @atomic_fetch_add(&p_ls[i], 3u32, relaxed)
    var r = a
    var step: u32 = 0u32
    while step < 2u32 {
        if ((sel + step) & 1u32) == 0u32 { r = a } else { r = c }
        step += 1u32
    }
    *(&r) = pick_buf(sel, b, c)
    r[i] = r[i] + *(pa.src + i)
    pa.dst[i] = sa.src[i] + sa.dst[i]
    var m2: [4][4]u32
    m2[i & 3u32][(i + 1u32) & 3u32] = i + 5u32
    var m3: [2][2][2]u32
    m3[i & 1u32][(i >> 1u32) & 1u32][1u32] = m2[i & 3u32][(i + 1u32) & 3u32]
    var pt = &m2[0][0]
    if (i & 1u32) != 0u32 {
        pt = &m3[1][0][1]
    }
    a[i] = *pt + a[i]
    let tp = TailPad { a: (i as u64) * 10u64, b: i }
    let ip = IntPad { tag: (i & 255u32) as u8, val: (i as u64) + 99u64 }
    var tp_arr: [2]TailPad
    tp_arr[0] = tp
    let dst_tp = (b + 16u32) as *global TailPad
    dst_tp[i] = tp_arr[0]
    let dst_ip = (c + 16u32) as *global IntPad
    dst_ip[i] = ip
}

// 64-lane subgroups: divergent loops and branches (EXEC changes between VALU writes and reads), 64-bit lane masks in
// SGPR pairs rewritten right after a VALU reads them, a cross-half shuffle and a reduction after reconvergence
@kernel(workgroup = [64, 1, 1], subgroup_size = 64)
fn hz_w64(out: []global u32, data: []const global u32) {
    let i = @global_id_x()
    let lane = @subgroup_lane()
    var acc: u32 = data[i & 255u32]
    var k: u32 = 0u32
    let trips = (lane % 7u32) + (lane >> 5u32) * 3u32
    while k < trips {
        if (acc & 1u32) == 0u32 { acc = acc * 3u32 + k } else { acc = acc ^ (k << 4u32) }
        if lane >= 48u32 && k == 2u32 { break }
        k += 1u32
    }
    let b = @subgroup_ballot((acc & 2u32) != 0u32)
    out[i] = acc + @subgroup_shuffle_xor(acc, 32u32) * 7u32 + (b >> 32u64) as u32 + @subgroup_add(1u32) * 0x10000u32
}

fn w64_acc(lane: u32, d: u32) -> u32 {
    var acc = d
    var k: u32 = 0u32
    let trips = (lane % 7u32) + (lane >> 5u32) * 3u32
    while k < trips {
        if (acc & 1u32) == 0u32 { acc = acc * 3u32 + k } else { acc = acc ^ (k << 4u32) }
        if lane >= 48u32 && k == 2u32 { break }
        k += 1u32
    }
    return acc
}

fn fbits(k: u32, salt: u32) -> u32 {
    // the bits of a positive normal f32 value over a wide exponent range
    let e = 97u32 + ((k * 7u32 + salt) % 60u32)
    let m = (k * 2654435761u32 + salt * 40503u32) & 0x7FFFFFu32
    return (e << 23u32) | m
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { io_eprintln("SKIP: no GPU device"); return 77 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    let n = 128
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 2u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    let px = heap_alloc(n * 4); defer heap_free(px)
    let py = heap_alloc(n * 4); defer heap_free(py)
    let pr = heap_alloc(2 * n * 4); defer heap_free(pr)
    let pw = heap_alloc(2 * n * 4); defer heap_free(pw)
    let hxu = (px as *u32)[0..n]
    let hyu = (py as *u32)[0..n]
    for k in 0..n {
        hxu[k] = fbits(k as u32, 1u32)
        hyu[k] = fbits(k as u32, 2u32)
    }
    let hx = (px as *f32)[0..n]
    let hy = (py as *f32)[0..n]
    let hr = (pr as *f32)[0..2 * n]
    let hw = (pw as *f32)[0..2 * n]
    for k in 0..n {
        hw[2 * k] = hx[k] / hy[k]
        hw[2 * k + 1] = @sqrt(hx[k]) + hy[k]
    }
    var dx = gpu_alloc[f32](&dev, n); defer gpu_free(&dev, &dx)
    var dy = gpu_alloc[f32](&dev, n); defer gpu_free(&dev, &dy)
    var dr = gpu_alloc[f32](&dev, 2 * n); defer gpu_free(&dev, &dr)
    if gpu_upload(&q, &dx, hx) != GPU_OK { return 2 }
    if gpu_upload(&q, &dy, hy) != GPU_OK { return 2 }
    let rc = @gpu_launch(&q, cfg, hz_trans, gpu_slice(&dr), gpu_slice(&dx), gpu_slice(&dy))
    if rc != GPU_OK { io_print("hz_trans launch rc="); io_print_i64(rc); io_println(""); return 3 }
    if gpu_download(&q, hr, &dr) != GPU_OK { return 4 }
    let hru = (pr as *u32)[0..2 * n]
    let hwu = (pw as *u32)[0..2 * n]
    var bad: i64 = 0
    for k in 0..2 * n {
        if hru[k] != hwu[k] {
            if bad < 4 {
                io_print("hz_trans r["); io_print_i64(k); io_print("] = "); io_print_i64(hru[k] as i64)
                io_print(", want "); io_print_i64(hwu[k] as i64); io_println("")
            }
            bad += 1
        }
    }
    let iters = 37u32
    var dl = gpu_alloc[u32](&dev, n); defer gpu_free(&dev, &dl)
    let rc2 = @gpu_launch(&q, cfg, hz_lds, gpu_slice(&dl), iters)
    if rc2 != GPU_OK { io_print("hz_lds launch rc="); io_print_i64(rc2); io_println(""); return 3 }
    let hl = hru[0..n]
    if gpu_download(&q, hl, &dl) != GPU_OK { return 4 }
    for k in 0..n {
        let lx = (k as u32) & 63u32
        var want: u32 = 0u32
        var j: u32 = 0u32
        while j < iters {
            want = want + ((lx + j) & 63u32) * 3u32
            j += 1u32
        }
        if hl[k] != want {
            if bad < 4 { io_print("hz_lds lane "); io_print_i64(k); io_print(": "); io_print_i64(hl[k] as i64); io_println("") }
            bad += 1
        }
    }
    let pd = heap_alloc(256 * 4); defer heap_free(pd)
    let hd = (pd as *u32)[0..256]
    for k in 0..256 { hd[k] = ((k * 2654435761) & 0xFFFFFFFF) as u32 }
    var dd = gpu_alloc[u32](&dev, 256); defer gpu_free(&dev, &dd)
    if gpu_upload(&q, &dd, hd) != GPU_OK { return 2 }
    let rc3 = @gpu_launch(&q, cfg, hz_w64, gpu_slice(&dl), gpu_const_slice(&dd))
    if rc3 != GPU_OK { io_print("hz_w64 launch rc="); io_print_i64(rc3); io_println(""); return 3 }
    if gpu_download(&q, hl, &dl) != GPU_OK { return 4 }
    for g in 0..2 {
        var ball: u64 = 0u64
        for l in 0..64 {
            if (w64_acc(l as u32, hd[(g * 64 + l) & 255]) & 2u32) != 0u32 { ball = ball | (1u64 << (l as u64)) }
        }
        for l in 0..64 {
            let a = w64_acc(l as u32, hd[(g * 64 + l) & 255])
            let x = w64_acc((l ^ 32) as u32, hd[(g * 64 + (l ^ 32)) & 255])
            let want = a + x * 7u32 + (ball >> 32u64) as u32 + 64u32 * 0x10000u32
            if hl[g * 64 + l] != want {
                if bad < 4 { io_print("hz_w64 lane "); io_print_i64(g * 64 + l); io_print(": "); io_print_i64(hl[g * 64 + l] as i64); io_println("") }
                bad += 1
            }
        }
    }
    if bad != 0 { return 1 }
    io_println("ok")
    return 0
}
FSC

TARGETS="gfx908 gfx90a gfx942 gfx950 gfx1010 gfx1030 gfx1100 gfx1101 gfx1151 gfx1200"
SIM_TARGETS="gfx908 gfx942 gfx1010 gfx1101 gfx1200"

# 1. compile (one code object, hz_lds.hsaco, holds every kernel; the listing of all of them goes to stderr)
for o in O0 O2; do
    for t in $TARGETS; do
        d="$WORK/$o/$t"
        mkdir -p "$d"
        "$FICSHC" -$o -I "$ROOT" --gpu=amd:$t --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$WORK/g6a.fsc" \
            2> "$d/err.txt" > /dev/null ||
            fail "g6a.fsc did not compile (-$o, $t): $(grep -v '^===\|^BB\|^    ' "$d/err.txt" | head -n 3)"
    done
done
echo "  ok: 8 kernels compile for $TARGETS (-O0/-O2)"

if gpu_tool llvm "verify_amd_hsaco / check 9 / simulator G6a checks"; then
    for o in O0 O2; do
        for t in $TARGETS; do
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" --listing "$WORK/$o/$t/err.txt" "$WORK/$o/$t/hz_lds.hsaco" \
                > "$WORK/verify.txt" 2>&1 || fail "-$o $t: verify_amd_hsaco: $(tail -n 6 "$WORK/verify.txt")"
        done
    done
    echo "  ok: verify_amd_hsaco --listing passes every code object (check 9: no hazard left)"

    # 2. every rule the kernels expose is covered, and the port pads no more than a hazard needs
    EXPECT="gfx908:soft-clause,gfx90a:soft-clause,gfx90a:mfma-read,gfx90a:mfma-srcc-war,gfx90a:dot-read"
    for t in gfx942 gfx950; do
        EXPECT="$EXPECT,$t:soft-clause,$t:mfma-read,$t:valu-sgpr-valu,$t:readlane-vgpr,$t:dot-read"
    done
    EXPECT="$EXPECT,gfx1010:vmem-to-scalar-write,gfx1010:lds-branch-vmem-war,gfx1100:valu-trans-use"
    EXPECT="$EXPECT,gfx1101:valu-trans-use,gfx1200:sgpr-read-hazard"
    for t in gfx1100 gfx1101 gfx1151; do
        EXPECT="$EXPECT,$t:valu-partial-forwarding,$t:valu-mask-write"
    done
    python3 -I "$ROOT/tests/gpu/g6a_hazard_lib.py" mutate "$ROOT/tools" "$EXPECT" \
        "$WORK"/O2/*/hz_lds.hsaco "$WORK"/O0/*/hz_lds.hsaco

    # 3. verify_amd_hsaco itself rejects a code object with one hazard instruction patched out
    p() { python3 -I "$ROOT/tests/gpu/g6a_hazard_lib.py" patch "$ROOT/tools" "$WORK/O2/$1/hz_lds.hsaco" \
              "$WORK/O2/$1/$2.amd-$1.s" "${@:3}"; }
    p gfx942 hz_rl valu-sgpr-valu 's_nop 0x1'
    p gfx90a hz_mma2 mfma-read 's_nop 0x[2-9a-f]'
    p gfx950 hz_dot dot-read 's_nop 0x[1-9a-f]' 'v_dot4_u32_u8 .*'
    p gfx1010 hz_lds vmem-to-scalar-write 's_waitcnt_depctr 0xffe3'
    p gfx1010 hz_lds lds-branch-vmem-war 's_waitcnt_vscnt null, 0x0' 's_and_saveexec_b32 .*'
    p gfx1101 hz_trans valu-trans-use 's_waitcnt_depctr 0xf9f'
    p gfx1200 hz_lds sgpr-read-hazard 's_wait_alu 0xf19f'
    p gfx1101 hz_w64 valu-partial-forwarding 's_waitcnt_depctr 0xf9f'
    p gfx1101 hz_w64 valu-mask-write 's_waitcnt_depctr 0xf19f' 'v_cmp_ne_u32_e64 .*'
    p gfx1101 hz_w64 valu-mask-write 's_waitcnt_depctr 0xff9e' 's_mov_b32 s[0-9]+, .*'

    # 5. simulator
    python3 -I - "$ROOT/tools" "$ROOT/tests/gpu" "$WORK" "$SIM_TARGETS" << 'PY'
import math, struct, sys
tools, lib, work, targets = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4].split()
sys.path.insert(0, tools)
sys.path.insert(0, lib)
import g5_kernarg_lib as K
import run_gpu_isa_sim as R
import sim_amd_hsaco as S

N, ITERS = 128, 37
M64 = (1 << 64) - 1
f32 = lambda v: struct.unpack("<f", struct.pack("<f", v))[0]
bits = lambda v: struct.unpack("<I", struct.pack("<f", v))[0]

def fbits(k, salt):
    e = 97 + ((k * 7 + salt) % 60)
    m = ((k * 2654435761 + salt * 40503) & 0xFFFFFFFF) & 0x7FFFFF
    return struct.unpack("<f", struct.pack("<I", (e << 23) | m))[0]

xs = [fbits(k, 1) for k in range(N)]
ys = [fbits(k, 2) for k in range(N)]
want_t = []
for k in range(N):
    want_t += [bits(f32(xs[k] / ys[k])), bits(f32(f32(math.sqrt(xs[k])) + ys[k]))]
want_l = [sum(((k & 63) + j) & 63 for j in range(ITERS)) * 3 & 0xFFFFFFFF for k in range(N)]
def dot4(a, b, c):
    return (c + sum(((a >> (8 * j)) & 255) * ((b >> (8 * j)) & 255) for j in range(4))) & 0xFFFFFFFF

dx = [(k * 0x9E3779B9 + 0x7F00FF01) & 0xFFFFFFFF for k in range(N)]
dy = [(k * 0x85EBCA6B + 0x12345678) & 0xFFFFFFFF for k in range(N)]
want_d = []
for k in range(N):
    d0 = dot4(dx[k], dy[k], k)
    want_d.append((dot4(d0, dy[k], dx[k]) + d0 * 3) & 0xFFFFFFFF)
hd = [(k * 2654435761) & 0xFFFFFFFF for k in range(256)]
def w64_acc(lane, acc):
    trips, k = (lane % 7) + (lane >> 5) * 3, 0
    while k < trips:
        acc = (acc * 3 + k) & 0xFFFFFFFF if (acc & 1) == 0 else acc ^ (k << 4)
        if lane >= 48 and k == 2:
            break
        k += 1
    return acc
want_w = []
for g in range(2):
    accs = [w64_acc(l, hd[(g * 64 + l) & 255]) for l in range(64)]
    ball = sum(1 << l for l in range(64) if accs[l] & 2)
    want_w += [(accs[l] + accs[l ^ 32] * 7 + (ball >> 32) + 64 * 0x10000) & 0xFFFFFFFF for l in range(64)]
a0 = [(k * 0x9E3779B97F4A7C15) & M64 for k in range(N)]
b0 = [(k * 0xC2B2AE3D27D4EB4F + 5) & M64 for k in range(N)]

errs = []
def run(h, kern, params, mem, md):
    pt = mem.alloc(64, b"\0" * 64, tag="trap")
    R.run_bin("amd", h, kern, (2, 1, 1), (64, 1, 1), mem, K._kernargs(md[kern], params), trap_addr=pt, has_traps=True)
    if struct.unpack("<I", mem.read_bytes(pt, 4))[0] != 0:
        errs.append(f"{h} {kern}: unexpected trap")

for o in ("O0", "O2"):
    for t in targets:
        h = f"{work}/{o}/{t}/hz_lds.hsaco"
        md = K.kernel_metadata(open(h, "rb").read())
        mem = S.SimMemory(high_addr=True)
        px = mem.alloc(4 * N, struct.pack(f"<{N}f", *xs), tag="x")
        py = mem.alloc(4 * N, struct.pack(f"<{N}f", *ys), tag="y")
        pr = mem.alloc(8 * N, b"\xEE" * (8 * N), tag="r")
        run(h, "hz_trans", [R.pack_slice(pr, 2 * N), R.pack_slice(px, N), R.pack_slice(py, N)], mem, md)
        got = list(struct.unpack(f"<{2 * N}I", mem.read_bytes(pr, 8 * N)))
        bad = [i for i in range(2 * N) if got[i] != want_t[i]]
        if bad:
            errs.append(f"-{o} {t} hz_trans: {len(bad)} wrong, r[{bad[0]}] = 0x{got[bad[0]]:08x}, want 0x{want_t[bad[0]]:08x}")
        mem = S.SimMemory(high_addr=True)
        po = mem.alloc(4 * N, b"\xEE" * (4 * N), tag="out")
        run(h, "hz_lds", [R.pack_slice(po, N), struct.pack("<I", ITERS)], mem, md)
        got = list(struct.unpack(f"<{N}I", mem.read_bytes(po, 4 * N)))
        if got != want_l:
            i = [k for k in range(N) if got[k] != want_l[k]][0]
            errs.append(f"-{o} {t} hz_lds: out[{i}] = {got[i]}, want {want_l[i]}")
        mem = S.SimMemory(high_addr=True)
        px = mem.alloc(4 * N, struct.pack(f"<{N}I", *dx), tag="x")
        py = mem.alloc(4 * N, struct.pack(f"<{N}I", *dy), tag="y")
        po = mem.alloc(4 * N, b"\xEE" * (4 * N), tag="out")
        run(h, "hz_dot", [R.pack_slice(po, N), R.pack_slice(px, N), R.pack_slice(py, N)], mem, md)
        got = list(struct.unpack(f"<{N}I", mem.read_bytes(po, 4 * N)))
        if got != want_d:
            i = [k for k in range(N) if got[k] != want_d[k]][0]
            errs.append(f"-{o} {t} hz_dot: out[{i}] = 0x{got[i]:08x}, want 0x{want_d[i]:08x}")
        mem = S.SimMemory(high_addr=True)
        pd = mem.alloc(4 * 256, struct.pack("<256I", *hd), tag="data")
        po = mem.alloc(4 * N, b"\xEE" * (4 * N), tag="out")
        run(h, "hz_w64", [R.pack_slice(po, N), R.pack_slice(pd, 256)], mem, md)
        got = list(struct.unpack(f"<{N}I", mem.read_bytes(po, 4 * N)))
        if got != want_w:
            i = [k for k in range(N) if got[k] != want_w[k]][0]
            errs.append(f"-{o} {t} hz_w64: out[{i}] = 0x{got[i]:08x}, want 0x{want_w[i]:08x}")
        for sel in (0, 1):
            mem = S.SimMemory(high_addr=True)
            pa = mem.alloc(8 * N, struct.pack(f"<{N}Q", *a0), tag="a")
            pb = mem.alloc(8 * N, struct.pack(f"<{N}Q", *b0), tag="b")
            run(h, "hz_rl", [R.pack_slice(pa, N), R.pack_slice(pb, N), struct.pack("<I", sel)], mem, md)
            ga = list(struct.unpack(f"<{N}Q", mem.read_bytes(pa, 8 * N)))
            gb = list(struct.unpack(f"<{N}Q", mem.read_bytes(pb, 8 * N)))
            wa = [(v + 0x100000001) & M64 for v in a0] if sel == 0 else a0
            wb = b0 if sel == 0 else [(v + 0x100000001) & M64 for v in b0]
            if ga != wa or gb != wb:
                errs.append(f"-{o} {t} hz_rl sel={sel}: wrong")
if errs:
    print("FAIL: " + "\n      ".join(errs[:8]), file=sys.stderr)
    sys.exit(1)
print(f"  ok: hz_trans, hz_lds, hz_dot, hz_rl and hz_w64 (wave64) exact in the simulator on {' '.join(targets)} (-O0/-O2)")
PY
fi

# 4. llc 23.1.x differential for every ported rule
if command -v llc > /dev/null && command -v ld.lld > /dev/null && llc --version 2> /dev/null | grep -q "LLVM version 23\.1\." &&
    llc --version 2> /dev/null | grep -q "amdgcn"; then
    mkdir -p "$WORK/llc"
    python3 -I "$ROOT/tests/gpu/g6a_hazard_lib.py" llc-diff "$ROOT/tools" "$WORK/llc"
else
    gpu_skip tools "G6a llc 23.1.x differential" "needs llc 23.1.x with the AMDGPU target and ld.lld" || true
fi

# 6. live gfx1101
if gpu_has amd "G6a live AMD hazards"; then
    "$FICSHC" -O2 -I "$ROOT" --gpu=amd:gfx1101 "$WORK/g6a.fsc" -o "$WORK/g6a_live" || fail "build g6a_live"
    set +e
    FICSH_GPU_BACKEND=amd "$WORK/g6a_live" > "$WORK/live.out" 2>&1
    rc=$?
    set -e
    [ "$rc" = 0 ] || fail "g6a_live on amd exited $rc: $(cat "$WORK/live.out")"
    grep -qx "ok" "$WORK/live.out" || fail "g6a_live on amd: $(cat "$WORK/live.out")"
    echo "  ok: live gfx1101 (ROCr): hz_trans (division, square root), hz_lds and hz_w64 (wave64) match the host bit for bit"
fi

gpu_summary
echo "PASS: test_g6a_amd_hazards.sh (G6a)"
