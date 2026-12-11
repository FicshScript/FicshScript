#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# F3 Part B: on Vulkan 1.0/1.1 an access through a buffer picked at run time is an OpSwitch over the bindings, which
# ends the current block in the switch's merge block. The @coop_mma fallback loop and the trap poison guard of a load
# or atomic built an OpPhi naming the block they had opened before such an access, not the block that branches to the
# phi, so spirv-val rejected every tests/gpu/k6_coop_wg.fsc module and the guarded accesses of f3_phi_split.fsc on
# Vulkan 1.0/1.1 (and RADV ran them wrong).
#
#   1. spirv-val accepts every module of every @kernel source in tests/gpu and tests/gpu/cases at Vulkan 1.0-1.4,
#      -O0 and -O2 (sources a target refuses are skipped; an internal compiler error fails).
#   2. f3_phi_split.fsc and k6_coop_wg.fsc on Vulkan 1.0/1.1: an OpPhi names a switch merge block (the split path is
#      covered) and every module is valid.
#   3. Live RADV and lavapipe, Vulkan 1.0 and 1.1, with the validation layer: both programs pass.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

if gpu_tool spirv "F3 spirv-val sweep"; then
    # 1. the sweep
    grep -l '@kernel' "$ROOT"/tests/gpu/*.fsc "$ROOT"/tests/gpu/cases/*.fsc > "$WORK/files.txt"
    python3 -I - "$FICSHC" "$ROOT" "$WORK" "$WORK/files.txt" << 'PY' || exit 1
import os, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
fc, root, work, flist = (os.path.abspath(x) for x in sys.argv[1:5])
files = [l.strip() for l in open(flist) if l.strip()]
VERS = ("1.0", "1.1", "1.2", "1.3", "1.4")
def task(a):
    i, f, v, o = a
    d = os.path.join(work, f"s{i}")
    os.makedirs(d)
    p = subprocess.run([fc, o, "-I", root, f"--gpu=vulkan:{v}", "--gpu-emit-only", f"--gpu-emit-dir={d}", f],
                       capture_output=True, text=True, cwd=d)
    mods, bad, ice = 0, [], None
    if p.returncode == 0:
        for k in sorted(os.listdir(d)):
            if k.endswith(".spv"):
                mods += 1
                q = subprocess.run(["spirv-val", "--target-env", "vulkan" + v, os.path.join(d, k)],
                                   capture_output=True, text=True)
                if q.returncode != 0:
                    bad.append(f"{os.path.relpath(f, root)} vulkan {v} {o} {k}: "
                               f"{(q.stdout + q.stderr).strip().splitlines()[0][:240]}")
    elif "internal" in p.stderr.lower() or p.returncode >= 64:
        ice = f"{os.path.relpath(f, root)} vulkan {v} {o}: rc {p.returncode}: {p.stderr.strip()[-300:]}"
    shutil.rmtree(d, ignore_errors=True)
    return p.returncode == 0, mods, bad, ice
work_items = [(n, f, v, o) for n, (f, v, o) in enumerate((f, v, o) for f in files for v in VERS for o in ("-O0", "-O2"))]
ok = mods = 0
bad, ices = [], []
with ThreadPoolExecutor(min(8, os.cpu_count() or 1)) as ex:
    for c, m, b, i in ex.map(task, work_items):
        ok += c; mods += m; bad += b
        if i: ices.append(i)
if ices:
    sys.exit("FAIL: internal compiler errors:\n  " + "\n  ".join(ices[:10]))
if bad:
    sys.exit(f"FAIL: spirv-val rejects {len(bad)} modules:\n  " + "\n  ".join(bad[:10]))
print(f"  ok: spirv-val accepts all {mods} modules of {len(files)} @kernel sources (tests/gpu, tests/gpu/cases) at "
      f"Vulkan 1.0-1.4 x -O0/-O2 ({ok} of {len(work_items)} builds compile; the rest are refused by the target)")
PY

    # 2. the split path is covered
    for src in f3_phi_split k6_coop_wg; do
        for v in 1.0 1.1; do
            for o in O0 O2; do
                d="$WORK/$src$v$o"
                mkdir -p "$d"
                "$FICSHC" -$o -I "$ROOT" --gpu=vulkan:$v --gpu-emit-only --gpu-emit-dir="$d" "$ROOT/tests/gpu/$src.fsc" \
                    > /dev/null 2> "$d/err.txt" || fail "$src.fsc does not compile for vulkan:$v -$o: $(head -n 3 "$d/err.txt")"
                for f in "$d"/*.spv; do
                    spirv-val --target-env vulkan$v "$f" > "$d/val.txt" 2>&1 ||
                        fail "spirv-val vulkan$v -$o $src $(basename "$f"): $(head -c 600 "$d/val.txt")"
                    spirv-dis --raw-id "$f" -o "${f%.spv}.dis"
                done
            done
        done
    done
    python3 -I - "$WORK" << 'PY'
import glob, os, re, sys
work = sys.argv[1]
n = 0
for src, want in (("f3_phi_split", 1), ("k6_coop_wg", 9)):
    for d in sorted(glob.glob(os.path.join(work, src + "1.[01]O[02]"))):
        hit = 0
        for f in sorted(glob.glob(os.path.join(d, "*.dis"))):
            lines = [l.strip() for l in open(f)]
            merges = {lines[i - 1].split()[1] for i, l in enumerate(lines)
                      if l.startswith("OpSwitch ") and lines[i - 1].startswith("OpSelectionMerge ")}
            phis = [l for l in lines if re.match(r"%\d+ = OpPhi ", l)]
            if any(set(p.split()[5::2]) & merges for p in phis):
                hit += 1
        assert hit == want, f"{os.path.basename(d)}: {hit} of {want} kernels have an OpPhi after a buffer switch"
        n += hit
print(f"  ok: {n} Vulkan 1.0/1.1 kernels (f3_phi_split.fsc, k6_coop_wg.fsc; -O0/-O2) have an OpPhi whose predecessor "
      f"is a buffer switch's merge block, and spirv-val accepts every module")
PY
fi

# 3. live, Vulkan 1.0 and 1.1
live() { # live <backend> <validate 0|1>
    local be="$1" val="$2" src v out rc
    for src in f3_phi_split k6_coop_wg; do
        [ -x "$WORK/$src" ] || "$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:1.0,vulkan:1.1 "$ROOT/tests/gpu/$src.fsc" \
            -o "$WORK/$src" 2> "$WORK/$src.build.err" || fail "build $src.fsc: $(head -n 3 "$WORK/$src.build.err")"
        for v in 1.0 1.1; do
            out="$WORK/${src}_${be}_$v"
            set +e
            FICSH_GPU_BACKEND=$be FICSH_GPU_VK_VERSION=$v FICSH_GPU_VK_VALIDATE=$val timeout 300 "$WORK/$src" \
                > "$out.out" 2> "$out.err"
            rc=$?
            set -e
            gpu_vk_val_clean "$src $be Vulkan $v" "$out.out" "$out.err" || exit 1
            [ "$rc" = 0 ] && grep -q "^PASS $src backend=" "$out.out" ||
                fail "$src on $be Vulkan $v exited $rc: $(head -c 600 "$out.out") $(head -c 400 "$out.err")"
        done
    done
    echo "  ok: live $be Vulkan 1.0 and 1.1$([ "$val" = 1 ] && echo ' (validation layer: no messages)'): f3_phi_split and k6_coop_wg pass"
}
if gpu_has vulkan "F3 live RADV"; then
    VAL=0
    gpu_has vulkan "F3 live RADV, validation layer" validate && VAL=1
    live vulkan "$VAL"
fi
if gpu_has lavapipe "F3 live lavapipe"; then
    VAL=0
    gpu_has lavapipe "F3 live lavapipe, validation layer" validate && VAL=1
    live lavapipe "$VAL"
fi

gpu_summary
echo "PASS: test_f3_spv_phi_split.sh (F3 Part B)"
