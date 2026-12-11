#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G6b: AMD VGPRs written with EXEC = all lanes. Subgroup reductions and scans (every AMD target) and the gfx11+ wave64
# cross-half shuffle run with EXEC = all lanes, but the VGPR allocator's liveness is per wave: a lane that is off (it
# left a loop by `break`, or reads a loop body's value after the loop) may still need a value in a register that the
# liveness calls free there, and the whole-wave write destroyed it. Whole-wave VGPRs now get their own block of
# registers (GpuVgprMap [wwm, wwm_end), allocated first, never given to a per-lane value), and the post-RA MIR check
# rejects a VGPR written with EXEC widened outside that block, or a per-lane write into it. On gfx10 (no
# v_permlane64_b32) the wave64 reduction and scan exchange the two halves through LDS with EXEC = all lanes: lanes of a
# partial wave that have no work-item stored at their (unset) linear id, inside other lanes' slots; they now address the
# wave's slot by lane 0's linear id and their lane id.
#
#   1. tests/gpu/g6b_wwm.fsc compiles for gfx908/942/1030/1101/1200 at -O0 and -O2, with and without --gpu-watchdog.
#   2. In every listing, the VGPRs written between `s_mov exec, -1` and the next EXEC write (a whole-wave region) are
#      never written by per-lane code of the same kernel. Before (b2513a0), e.g. -O0 gfx908 ww_hdr wrote v8 and v9
#      both ways (the loop-merge value and the subgroup max).
#   3. verify_amd_hsaco --listing passes every code object.
#   4. Simulator: every kernel exact on each target and build. Before (b2513a0), 44 of the 60 kernel runs without the
#      watchdog were wrong (ww_hdr 112/128 lanes on every target; ww_shuf64 96/128 on gfx1101/gfx1200). BASE
#      (26.3.1.0) stops at step 1 on every target: its post-RA check rejects ww_hdr ("use of potentially uninitialized
#      physical VGPR"). ww_part48 (48 work-items per 64-lane wave): before e31ecad, 94/96 lanes wrong on gfx1030 (and
#      gfx1010), with and without the watchdog; gfx9 and gfx11+ were right.
#   5. Live on gfx1101 via ROCr (-O0 and -O2) and on RADV (Vulkan 1.2, validation): every kernel matches the host
#      (skipped without a device).

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

SRC="$ROOT/tests/gpu/g6b_wwm.fsc"
TARGETS="gfx908 gfx942 gfx1030 gfx1101 gfx1200"

# 1. compile (the post-RA check runs on every kernel)
for t in $TARGETS; do
    for o in O0 O2; do
        for w in wd nowd; do
            d="$WORK/$o-$w/$t"
            mkdir -p "$d"
            wd=""
            [ "$w" = wd ] && wd="--gpu-watchdog=1000000"
            "$FICSHC" -$o --gpu=amd:$t $wd --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$SRC" 2> "$d/err.txt" \
                > /dev/null || fail "g6b_wwm.fsc does not compile (-$o $w, $t): $(grep -v '^===\|^BB\|^    ' "$d/err.txt" | head -n 3)"
        done
    done
done
echo "  ok: g6b_wwm.fsc compiles for $TARGETS (-O0, -O2, with and without --gpu-watchdog)"

# 2. whole-wave registers in the listings
python3 -I - "$WORK" "$TARGETS" << 'PY'
import re, sys
work, targets = sys.argv[1], sys.argv[2].split()
VREG = re.compile(r"^v(\d+)$|^v\[(\d+):(\d+)\]$")
RDNA11 = ("gfx1101", "gfx1200")

def vregs(op):
    m = VREG.match(op)
    if not m:
        return set()
    if m.group(1) is not None:
        return {int(m.group(1))}
    return set(range(int(m.group(2)), int(m.group(3)) + 1))

def kernels(path):
    """{kernel: (whole-wave VGPR writes, per-lane VGPR writes)} from a --debug-gpu=asm listing"""
    out, name = {}, None
    for line in open(path, encoding="utf-8", errors="replace"):
        m = re.match(r"=== GPU ASM: (\w+) \[amd ", line)
        if m:
            name = m.group(1)
            out[name] = (set(), set())
            mode, first_exec, bb = "lane", True, -1
            continue
        if name is None:
            continue
        m = re.match(r"BB(\d+):", line)
        if m:
            bb, mode = int(m.group(1)), "lane"
            continue
        if not line.startswith("    "):
            continue
        parts = line.split("//")[0].split(None, 1)
        if not parts:
            continue
        mn = parts[0]
        ops = [x.strip() for x in parts[1].split(",")] if len(parts) > 1 else []
        if (ops and ops[0] in ("exec", "exec_lo")) or "saveexec" in mn:
            if mn.startswith("s_mov") and ops[1] == "-1":
                mode = "lane" if (first_exec and bb == 0) else "wwm"  # the entry block's lane id is not one
            elif mn.startswith("s_mov") and ops[1] == "1":
                mode = "lane0"  # SGPR spill or the watchdog trip: lane 0 only
            else:
                mode = "lane"
            first_exec = False
            continue
        writes = (mn.startswith("v_") or (mn.startswith("ds_") and "store" not in mn) or
                  ("_load" in mn and not mn.startswith("s_")))
        if not writes or not ops or mode == "lane0":
            continue
        out[name][0 if mode == "wwm" else 1].update(vregs(ops[0]))
    return out

n = 0
for t in targets:
    for b in ("O0-wd", "O0-nowd", "O2-wd", "O2-nowd"):
        ks = kernels(f"{work}/{b}/{t}/err.txt")
        assert len(ks) == 7, f"{b} {t}: {sorted(ks)}"
        for k, (ww, pl) in ks.items():
            if k != "ww_shuf64" or t in RDNA11:
                assert ww, f"{b} {t} {k}: no whole-wave region in the listing"
            both = sorted(ww & pl)
            assert not both, f"{b} {t} {k}: v{both} written both with EXEC = all lanes and by per-lane code"
            n += 1
print(f"  ok: {n} listings: no VGPR is written both inside a whole-wave region and by per-lane code")
PY

if gpu_tool llvm "G6b verify_amd_hsaco / simulator"; then
    # 3. verifier
    for t in $TARGETS; do
        for b in O0-wd O0-nowd O2-wd O2-nowd; do
            req=""
            [ "${b#*-}" = wd ] && req="--require-watchdog"
            python3 -I "$ROOT/tools/verify_amd_hsaco.py" $req --listing "$WORK/$b/$t/err.txt" "$WORK/$b/$t/ww_hdr.hsaco" \
                > "$WORK/verify.txt" 2>&1 || fail "$b $t: verify_amd_hsaco: $(tail -n 6 "$WORK/verify.txt")"
        done
    done
    echo "  ok: verify_amd_hsaco --listing passes every code object"

    # 4. simulator
    python3 -I - "$ROOT/tools" "$FICSHC" "$WORK/sim" "$TARGETS" << 'PY'
import os, sys
tools, ficshc, tmp, targets = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4].split()
sys.path.insert(0, tools)
import run_gpu_isa_sim as R
os.makedirs(tmp, exist_ok=True)
for t in targets:
    for fl in (["-O0"], ["-O2"]):
        for wd in (False, True):
            try:
                R.test_g6b_wwm(ficshc, "amd", t, tmp, fl, f"g6b{fl[0]}{int(wd)}", wd)
            except AssertionError as e:
                sys.exit(f"FAIL: simulator {t} {fl[0]}{' --gpu-watchdog' if wd else ''}: {e}")
print(f"  ok: simulator: {', '.join(R.G6B_KERNELS)} exact on {' '.join(targets)} (-O0, -O2, with and without the watchdog)")
PY
fi

# 5. live
live() { # live <what> <binary> <env...>
    local what="$1" bin="$2"
    shift 2
    set +e
    env "$@" timeout 120 "$bin" > "$WORK/live.out" 2> "$WORK/live.err"
    local rc=$?
    set -e
    [ "$rc" = 0 ] || fail "$what exited $rc: $(head -c 600 "$WORK/live.out" "$WORK/live.err")"
    grep -q "^PASS g6b_wwm backend=.* ran=7$" "$WORK/live.out" || fail "$what: $(head -c 600 "$WORK/live.out" "$WORK/live.err")"
}
if gpu_has amd "G6b live ROCr gfx1101"; then
    for o in O0 O2; do
        "$FICSHC" -$o --gpu=amd:gfx1101 "$SRC" -o "$WORK/g6b_amd_$o" 2> "$WORK/build.err" ||
            fail "g6b_wwm live build (-$o): $(head -n 3 "$WORK/build.err")"
        live "g6b_wwm on amd (-$o)" "$WORK/g6b_amd_$o" FICSH_GPU_BACKEND=amd
    done
    echo "  ok: live gfx1101 (ROCr, -O0 and -O2): all 7 kernels match the host"
fi
if gpu_has vulkan "G6b live RADV with validation" validate; then
    "$FICSHC" -O2 --gpu=vulkan:1.2 "$SRC" -o "$WORK/g6b_vk" 2> "$WORK/build.err" ||
        fail "g6b_wwm Vulkan build: $(head -n 3 "$WORK/build.err")"
    live "g6b_wwm on vulkan 1.2" "$WORK/g6b_vk" FICSH_GPU_BACKEND=vulkan FICSH_GPU_VK_VERSION=1.2 FICSH_GPU_VK_VALIDATE=1
    gpu_vk_val_clean "g6b_wwm on vulkan 1.2" "$WORK/live.out" "$WORK/live.err" || exit 1
    echo "  ok: live Vulkan 1.2 (RADV): all 7 kernels match the host; validation clean"
fi

gpu_summary
echo "PASS: test_g6b_amd_wwm.sh (G6b)"
