#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G1b: AMD SGPR spill temps. The register allocator's SGPR pool, its spill/reload/copy temps, the EXEC save around
# spill code, the --gpu-watchdog counter and the long-branch reservation come from one per-generation map, so they
# cannot overlap. Before, the gfx10+ pool (s0..s97) overlapped the temps hard-coded at s94..s101, and on gfx9 the
# watchdog counter s97 sat inside the temps.
#
#   1. sg_spill (60 live u64 uniforms: ~20 SGPR spills) simulates exactly on gfx908/942/1030/1101/1200 at -O2
#      (and -O0 on gfx942/gfx1101). Before, gfx10+ gave out[0] = 0x9e383ea6 instead of 0x9e384495.
#   2. wd_mask (a divergent loop whose wave64 lane masks are spilled) on gfx908/gfx942/gfx1101, without and with
#      --gpu-watchdog: exact and trap-free while the loop stays under the limit, a watchdog trap (kind 6) once it
#      does not. Before, on gfx9 a lane-mask reload overwrote the counter s97 (a spurious watchdog trap), and the
#      lane mask of v_cndmask_b32_e64 was reloaded 32 bits wide (lanes 32..63 wrong). verify_amd_hsaco
#      --require-watchdog finds the counter (s93 on gfx9, s97 on gfx10+).
#   3. Live on gfx1101 via ROCr: sg_spill and wd_mask (skipped without a device).

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

python3 -I - "$WORK" << 'PY'
import os, sys
work = sys.argv[1]
NS = 60

def sg_kernel():
    defs = "\n".join(f"    let a{k} = (n as u64) * {2 * k + 3}u64 + {7 * k + 1}u64" for k in range(NS))
    x = " ^ ".join(f"a{k}" for k in range(NS))
    return f"""@kernel(workgroup = [64, 1, 1])
fn sg_spill(out: []global u32, data: []const global u32, n: u32, reps: u32) {{
    let i = @global_id_x()
{defs}
    var acc: u32 = i
    var r: u32 = 0u32
    while r < reps {{
        acc = acc * 3u32 + data[(i + r) & 1023u32]
        r += 1u32
    }}
    out[i] = acc + (({x}) & 0xFFFFFFFFu64) as u32
}}
"""

def wd_kernel():
    defs = "\n".join(f"    let a{k} = (n as u64) * {2 * k + 3}u64 + {0xF0000000_00000000 + (k << 40) + 7 * k + 1}u64"
                     for k in range(NS))
    x = " ^ ".join(f"a{k}" for k in range(NS))
    return f"""@kernel(workgroup = [64, 1, 1])
fn wd_mask(out: []global u32, data: []const global u32, n: u32, reps: u32) {{
    let i = @global_id_x()
{defs}
    var acc: u32 = i
    var r: u32 = 0u32
    while r < reps + (i & 3u32) {{
        acc = acc * 3u32 + data[(i + r) & 1023u32]
        if (acc & 1u32) == 0u32 {{
            acc = acc ^ 0x5555u32
        }}
        r += 1u32
    }}
    let x = {x}
    out[i] = acc + ((x ^ (x >> 32u64)) & 0xFFFFFFFFu64) as u32
}}
"""

HOST = """
fn ref_sg(i: u32, n: u32, reps: u32, data: []u32) -> u32 {
    var x: u64 = 0u64
    var k: u64 = 0u64
    while k < 60u64 {
        x = x ^ ((n as u64) * (2u64 * k + 3u64) + 7u64 * k + 1u64)
        k += 1u64
    }
    var acc: u32 = i
    var r: u32 = 0u32
    while r < reps {
        acc = acc * 3u32 + data[((i + r) & 1023u32) as i64]
        r += 1u32
    }
    return acc + (x & 0xFFFFFFFFu64) as u32
}

fn ref_wd(i: u32, n: u32, reps: u32, data: []u32) -> u32 {
    var x: u64 = 0u64
    var k: u64 = 0u64
    while k < 60u64 {
        x = x ^ ((n as u64) * (2u64 * k + 3u64) + 0xF000000000000000u64 + (k << 40u64) + 7u64 * k + 1u64)
        k += 1u64
    }
    var acc: u32 = i
    var r: u32 = 0u32
    while r < reps + (i & 3u32) {
        acc = acc * 3u32 + data[((i + r) & 1023u32) as i64]
        if (acc & 1u32) == 0u32 { acc = acc ^ 0x5555u32 }
        r += 1u32
    }
    return acc + ((x ^ (x >> 32u64)) & 0xFFFFFFFFu64) as u32
}

fn check(name: *const u8, got: []u32, want: []u32) -> i64 {
    var bad: i64 = 0
    for k in 0..128 { if got[k] != want[k] { bad += 1 } }
    if bad != 0 { io_print("BAD "); io_print(name); io_print(" mismatches="); io_print_i64(bad); io_println("") }
    return bad
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { io_eprintln("SKIP: no GPU device"); return 77 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    let n = 40u32
    let reps = 2u32
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 2u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    let pd = heap_alloc(1024 * 4); defer heap_free(pd)
    let po = heap_alloc(128 * 4); defer heap_free(po)
    let pw = heap_alloc(128 * 4); defer heap_free(pw)
    let hd = (pd as *u32)[0..1024]
    let ho = (po as *u32)[0..128]
    let hw = (pw as *u32)[0..128]
    for k in 0..1024 { hd[k] = (k as u32) * 2654435761u32 + 12345u32 }
    var dd = gpu_alloc[u32](&dev, 1024); defer gpu_free(&dev, &dd)
    var dout = gpu_alloc[u32](&dev, 128); defer gpu_free(&dev, &dout)
    if gpu_upload(&q, &dd, hd) != GPU_OK { return 2 }
    var bad: i64 = 0

    for k in 0..128 { ho[k] = 0xEEEEEEEEu32; hw[k] = ref_sg(k as u32, n, reps, hd) }
    if gpu_upload(&q, &dout, ho) != GPU_OK { return 2 }
    let rc_sg = @gpu_launch(&q, cfg, sg_spill, gpu_slice(&dout), gpu_slice(&dd), n, reps)
    if rc_sg != GPU_OK { io_print("sg_spill launch rc="); io_print_i64(rc_sg); io_println(""); return 3 }
    if gpu_download(&q, ho, &dout) != GPU_OK { return 4 }
    bad += check("sg_spill", ho, hw)

    for k in 0..128 { ho[k] = 0xEEEEEEEEu32; hw[k] = ref_wd(k as u32, n, reps, hd) }
    if gpu_upload(&q, &dout, ho) != GPU_OK { return 2 }
    let rc_wd = @gpu_launch(&q, cfg, wd_mask, gpu_slice(&dout), gpu_slice(&dd), n, reps)
    if rc_wd != GPU_OK { io_print("wd_mask launch rc="); io_print_i64(rc_wd); io_println(""); return 3 }
    if gpu_download(&q, ho, &dout) != GPU_OK { return 4 }
    bad += check("wd_mask", ho, hw)

    if bad != 0 { return 1 }
    io_println("ok")
    return 0
}
"""

HDR = "import std.io\nimport std.mem\nimport std.gpu\n\n"
with open(os.path.join(work, "g1b.fsc"), "w") as f:
    f.write(HDR + sg_kernel() + "\n" + wd_kernel() + HOST)
PY

SIM_TARGETS="gfx908 gfx942 gfx1030 gfx1101 gfx1200"
WD_TARGETS="gfx908 gfx942 gfx1101"

# Build: -O2 on every simulated target, -O0 on one gfx9 and one gfx11 target, and --gpu-watchdog=1000 / =20.
# One code object holds both kernels; it is named after the first (sg_spill.hsaco).
build() { # build <dir> <flags...>
    local d="$1"; shift
    mkdir -p "$d"
    "$FICSHC" -I "$ROOT" "$@" --debug-gpu=report --gpu-emit-only --gpu-emit-dir="$d" "$WORK/g1b.fsc" 2> "$d/err.txt" ||
        fail "g1b.fsc did not compile ($*): $(head -n 3 "$d/err.txt")"
}
for t in $SIM_TARGETS; do
    build "$WORK/O2/$t" -O2 --gpu=amd:$t
    sp=$(sed -n "s/.*fn sg_spill arch=$t .* spills=\([0-9]*\).*/\1/p" "$WORK/O2/$t/err.txt")
    [ "${sp:-0}" -ge 8 ] || fail "$t: sg_spill spills only ${sp:-0} values; the test needs SGPR spills"
done
for t in gfx942 gfx1101; do build "$WORK/O0/$t" -O0 --gpu=amd:$t; done
for t in $WD_TARGETS; do
    build "$WORK/wd1000/$t" -O2 --gpu=amd:$t --gpu-watchdog=1000
    build "$WORK/wd20/$t" -O2 --gpu=amd:$t --gpu-watchdog=20
done
echo "  ok: sg_spill and wd_mask compile with SGPR spills for $SIM_TARGETS (-O2), gfx942/gfx1101 (-O0), with --gpu-watchdog for $WD_TARGETS"

if gpu_tool llvm "simulator / verify_amd_hsaco SGPR spill checks"; then

    python3 -I - "$ROOT/tools" "$WORK" "$SIM_TARGETS" "$WD_TARGETS" << 'PY'
import os, struct, sys
tools, work = sys.argv[1:3]
sim_targets, wd_targets = sys.argv[3].split(), sys.argv[4].split()
sys.path.insert(0, tools)
import run_gpu_isa_sim as R
import sim_amd_hsaco as S
M = 0xFFFFFFFF
M64 = 0xFFFFFFFFFFFFFFFF
data = [(k * 2654435761 + 12345) & M for k in range(1024)]
N = 40

def ref_sg(i, reps):
    x = 0
    for k in range(60):
        x ^= (N * (2 * k + 3) + 7 * k + 1) & M64
    acc = i
    for r in range(reps):
        acc = (acc * 3 + data[(i + r) & 1023]) & M
    return (acc + (x & M)) & M

def ref_wd(i, reps):
    x = 0
    for k in range(60):
        x ^= (N * (2 * k + 3) + 0xF000000000000000 + (k << 40) + 7 * k + 1) & M64
    acc = i
    r = 0
    while r < reps + (i & 3):
        acc = (acc * 3 + data[(i + r) & 1023]) & M
        if acc & 1 == 0:
            acc ^= 0x5555
        r += 1
    return (acc + ((x ^ (x >> 32)) & M)) & M

parsed = {}
parse = S.parse_hsaco
def parse_once(path):  # run_bin and run_kernel each disassemble the code object; do it once per file
    if path not in parsed:
        parsed[path] = parse(path)
    return parsed[path]
S.parse_hsaco = parse_once

def run(h, kname, ref, reps, want_trap=False):
    mem = S.SimMemory()
    p_out = mem.alloc(128 * 4, b"\xee" * 512, tag="out")
    p_d = mem.alloc(1024 * 4, struct.pack("<1024I", *data), tag="data")
    p_trap = mem.alloc(64, b"\0" * 64, tag="trap")
    args = R.pack_slice(p_out, 128) + R.pack_slice(p_d, 1024) + struct.pack("<II", N, reps)
    R.run_bin("amd", h, kname, (2, 1, 1), (64, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
    got = struct.unpack("<128I", mem.read_bytes(p_out, 512))
    trap = struct.unpack("<8I", mem.read_bytes(p_trap, 32))
    tag = f"{os.path.relpath(h, work)} reps={reps}"
    if want_trap:
        assert trap[0] != 0 and trap[1] == 6, f"{tag}: expected a watchdog trap (kind 6), got {trap[:4]}"
        return
    assert trap[0] == 0, f"{tag}: unexpected trap {trap[:4]} (a clobbered watchdog counter trips early)"
    bad = [i for i in range(128) if got[i] != ref(i, reps)]
    assert not bad, (f"{tag}: {len(bad)} wrong outputs, first out[{bad[0]}]=0x{got[bad[0]]:x}, "
                     f"expected 0x{ref(bad[0], reps):x} (lanes {bad[:4]}...)")

for t in sim_targets:
    run(os.path.join(work, "O2", t, "sg_spill.hsaco"), "sg_spill", ref_sg, 2)
for t in ("gfx942", "gfx1101"):
    run(os.path.join(work, "O0", t, "sg_spill.hsaco"), "sg_spill", ref_sg, 2)
print(f"  ok: sg_spill simulated exactly on {' '.join(sim_targets)} (-O2) and gfx942, gfx1101 (-O0)")
for t in wd_targets:
    for reps in (2, 30):
        run(os.path.join(work, "O2", t, "sg_spill.hsaco"), "wd_mask", ref_wd, reps)
        run(os.path.join(work, "wd1000", t, "sg_spill.hsaco"), "wd_mask", ref_wd, reps)
    run(os.path.join(work, "wd20", t, "sg_spill.hsaco"), "wd_mask", ref_wd, 2)
    run(os.path.join(work, "wd20", t, "sg_spill.hsaco"), "wd_mask", ref_wd, 30, want_trap=True)
print(f"  ok: wd_mask simulated exactly without and with --gpu-watchdog on {' '.join(wd_targets)}; "
      "the watchdog trips only when the loop exceeds the limit")
PY
    for t in $SIM_TARGETS; do
        python3 -I "$ROOT/tools/verify_amd_hsaco.py" "$WORK/O2/$t/sg_spill.hsaco" > /dev/null || fail "$t: verify_amd_hsaco sg_spill"
    done
    for t in $WD_TARGETS; do
        for w in wd1000 wd20; do
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog "$WORK/$w/$t/sg_spill.hsaco" > /dev/null ||
                fail "$t: verify_amd_hsaco --require-watchdog wd_mask ($w)"
        done
    done
    echo "  ok: verify_amd_hsaco passes; --require-watchdog finds the counter (s93 on gfx9, s97 on gfx10+)"
fi

# 3. live gfx1101 via ROCr
if gpu_has amd "G1b live AMD SGPR spills"; then
    "$FICSHC" -O2 -I "$ROOT" --gpu=amd:gfx1101 "$WORK/g1b.fsc" -o "$WORK/g1b_live" || fail "build g1b_live"
    "$FICSHC" -O2 -I "$ROOT" --gpu=amd:gfx1101 --gpu-watchdog=1000 "$WORK/g1b.fsc" -o "$WORK/g1b_live_wd" || fail "build g1b_live_wd"
    for b in g1b_live g1b_live_wd; do
        set +e
        FICSH_GPU_BACKEND=amd "$WORK/$b" > "$WORK/$b.out" 2>&1
        rc=$?
        set -e
        [ "$rc" = 0 ] || fail "$b on amd exited $rc: $(cat "$WORK/$b.out")"
        grep -qx "ok" "$WORK/$b.out" || fail "$b on amd: $(cat "$WORK/$b.out")"
    done
    echo "  ok: live gfx1101 (ROCr): sg_spill and wd_mask (also with --gpu-watchdog) match the host reference"
fi

gpu_summary
echo "PASS: test_g1b_amd_sgpr_temps.sh (G1b)"
