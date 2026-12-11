#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G8: the memory semantics of SPIR-V atomics (compiler/spirv/spv_emit.fsc). Before, a seq_cst atomic load or store
# carried AcquireRelease semantics and a compare-exchange with release success ordering carried Release as its
# Unequal semantics, which the Vulkan environment forbids (spirv-val rejected 12 of these 71 modules on Vulkan 1.3);
# and RADV (Mesa 26.3) deleted a @shared atomic store that its own invocation does not read again, so every message of
# g8_litmus.fsc's mp_lds timed out on Vulkan 1.2-1.4 (the same happens to GLSL compiled with glslang; Volatile
# semantics keep the store).
#
#   1. Atomic load, store, fetch_add and compare-exchange with every ordering, on global and @shared memory, 32 and 64
#      bits (no 64-bit @shared atomics on Vulkan 1.1), fences and barriers compile for Vulkan 1.1 and 1.3, and
#      spirv-val accepts every module.
#   2. A seq_cst load is Acquire, a seq_cst store Release, a failing release compare-exchange Relaxed; under the Vulkan
#      memory model (Vulkan 1.2+) every @shared atomic and every atomic load is Volatile, and nothing else is.
#   3. Live RADV, Vulkan 1.2, 1.3 and 1.4 with the validation layer, and lavapipe, Vulkan 1.3: the litmus kernels of
#      g8_litmus.fsc pass every message (a few spins that give up before the producer runs are only noted).

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

# 1. the probes: one kernel per case
python3 -I - "$WORK" << 'PY'
import sys
work = sys.argv[1]
for ver, w64sh in (("1.3", True), ("1.1", False)):
    out = ["import std.gpu\n"]
    for ty in ("u32", "u64"):
        cases = [("ld", o) for o in ("relaxed", "acquire", "seq_cst")] + \
                [("st", o) for o in ("relaxed", "release", "seq_cst")] + \
                [("add", o) for o in ("relaxed", "acquire", "release", "acq_rel", "seq_cst")] + \
                [("cas", s + "_" + f) for s, f in (("relaxed", "relaxed"), ("acquire", "acquire"),
                                                   ("release", "relaxed"), ("acq_rel", "acquire"),
                                                   ("seq_cst", "seq_cst"))]
        for kind, o in cases:
            for sp in ("g", "s"):
                if sp == "s" and ty == "u64" and not w64sh:
                    continue
                name = f"{sp}{ty}_{kind}_{o}"
                ptr = "&a[0]" if sp == "g" else "&c[0]"
                dec = "" if sp == "g" else f"    @shared var c: [4]{ty}\n"
                if kind == "ld":
                    body = f"    o[i] = @atomic_load({ptr}, {o})\n"
                elif kind == "st":
                    body = f"    @atomic_store({ptr}, v, {o})\n"
                    if sp == "s":
                        body += "    o[i] = c[1]\n"
                elif kind == "add":
                    body = f"    o[i] = @atomic_fetch_add({ptr}, v, {o})\n"
                else:
                    s_, f_ = o.split("_", 1) if o.count("_") == 1 else (o.rsplit("_", 2)[0], o.rsplit("_", 1)[1])
                    if o.startswith("acq_rel"):
                        s_, f_ = "acq_rel", o[len("acq_rel_"):]
                    elif o.startswith("seq_cst"):
                        s_, f_ = "seq_cst", "seq_cst"
                    body = f"    o[i] = @atomic_cas_val({ptr}, 0, v, {s_}, {f_})\n"
                out.append(f"@kernel(workgroup = [64, 1, 1])\nfn {name}(a: []global {ty}, o: []global {ty}, v: {ty}) {{\n"
                           f"{dec}    let i = @local_id_x()\n{body}}}\n")
    for o in ("acquire", "release", "acq_rel", "seq_cst"):
        out.append(f"@kernel(workgroup = [64, 1, 1])\nfn fence_{o}(a: []global u32) {{\n    a[0] = 1u32\n"
                   f"    @atomic_fence({o})\n    a[1] = 2u32\n}}\n")
    for b in ("barrier_workgroup", "barrier_workgroup_all", "barrier_subgroup"):
        out.append(f"@kernel(workgroup = [64, 1, 1])\nfn k_{b}(a: []global u32) {{\n    @shared var c: [64]u32\n"
                   f"    let i = @local_id_x()\n    c[i] = i\n    a[i] = i\n    @{b}()\n"
                   f"    a[i + 64u32] = c[63u32 - i] + a[63u32 - i]\n}}\n")
    out.append("fn main() -> i64 { return 0 }\n")
    open(f"{work}/mm{ver}.fsc", "w").write("\n".join(out))
PY

# vk<v>: as built by default (trap records use atomics too); vk<v>_notrap: --gpu-trap=off, so a kernel's only atomic
# is the one under test
for v in 1.3 1.1; do
    for t in "" _notrap; do
        mkdir -p "$WORK/vk$v$t"
        "$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:$v $([ -n "$t" ] && echo --gpu-trap=off) --gpu-emit-only \
            --gpu-emit-dir="$WORK/vk$v$t" "$WORK/mm$v.fsc" > /dev/null 2> "$WORK/vk$v$t.err" ||
            fail "mm$v.fsc did not compile for Vulkan $v${t:+ (--gpu-trap=off)}: $(head -c 600 "$WORK/vk$v$t.err")"
    done
done
echo "  ok: $(ls "$WORK/vk1.3" | wc -l) (Vulkan 1.3) and $(ls "$WORK/vk1.1" | wc -l) (Vulkan 1.1) atomic, fence and barrier kernels compile, with and without trap records"

if gpu_tool spirv "G8 spirv-val and memory semantics of SPIR-V atomics"; then
    bad=""
    for v in 1.3 1.1; do
        for f in "$WORK/vk$v"/*.spv "$WORK/vk${v}_notrap"/*.spv; do
            spirv-val --target-env "vulkan$v" "$f" > "$WORK/val.txt" 2>&1 ||
                bad="$bad Vulkan $v $(basename "$(dirname "$f")")/$(basename "$f" .spv): $(grep -o 'VUID-[A-Za-z0-9-]*' "$WORK/val.txt" | head -n 1);"
        done
    done
    [ -z "$bad" ] || fail "spirv-val rejects:$bad"
    echo "  ok: spirv-val accepts every module (Vulkan 1.3 and 1.1)"

    # 2. the semantics operands
    python3 -I - "$WORK" << 'PY'
import os, re, subprocess, sys
work = sys.argv[1]
ACQ, REL, ACQREL, VOL = 0x2, 0x4, 0x8, 0x8000
errs, n = [], 0
for ver in ("1.3", "1.1"):
    d = os.path.join(work, "vk" + ver + "_notrap")
    for f in sorted(os.listdir(d)):
        name = f[:-4]
        t = subprocess.run(["spirv-dis", "--raw-id", os.path.join(d, f)], capture_output=True, text=True,
                           check=True).stdout
        consts = {m.group(1): int(m.group(2)) for m in re.finditer(r"(%\d+) = OpConstant %\d+ (\d+)\n", t)}
        kind = name.split("_")[1]
        if kind in ("ld", "st", "add", "cas"):
            k = len(re.findall(r"OpAtomic", t))
            if k != 1:
                errs.append(f"Vulkan {ver} {name}: {k} atomic instructions, expected 1 (built with --gpu-trap=off)")
        for line in t.split("\n"):
            m = re.search(r"Op(AtomicLoad|AtomicStore|AtomicIAdd|AtomicCompareExchange)\s+(.*)", line)
            if not m:
                continue
            op, args = m.group(1), m.group(2).split()
            want_op = {"ld": "AtomicLoad", "st": "AtomicStore", "add": "AtomicIAdd", "cas": "AtomicCompareExchange"}
            if kind in want_op and op != want_op[kind]:
                errs.append(f"Vulkan {ver} {name}: unexpected Op{op} (built with --gpu-trap=off)")
                continue
            sem = [consts[args[2]]] if op == "AtomicStore" else [consts[args[3]]]
            if op == "AtomicCompareExchange":
                sem.append(consts[args[4]])
            n += 1
            ordb = sem[0] & (ACQ | REL | ACQREL)
            want_vol = ver != "1.1" and (name.startswith("s") or kind == "ld")
            if any(bool(s & VOL) != want_vol for s in sem):
                errs.append(f"Vulkan {ver} {name}: Volatile {'missing' if want_vol else 'set'} ({[hex(s) for s in sem]})")
            if name.endswith("_ld_seq_cst") and ordb != ACQ:
                errs.append(f"Vulkan {ver} {name}: seq_cst load semantics 0x{sem[0]:x}, expected Acquire")
            if name.endswith("_st_seq_cst") and ordb != REL:
                errs.append(f"Vulkan {ver} {name}: seq_cst store semantics 0x{sem[0]:x}, expected Release")
            if name.endswith("_cas_release_relaxed") and (sem[1] & (ACQ | REL | ACQREL)) != 0:
                errs.append(f"Vulkan {ver} {name}: Unequal semantics 0x{sem[1]:x}, expected Relaxed")
if errs:
    sys.exit("FAIL: SPIR-V atomic semantics:\n  " + "\n  ".join(errs[:20]))
print(f"  ok: {n} atomics: seq_cst loads Acquire, seq_cst stores Release, failing release compare-exchanges Relaxed; "
      f"@shared atomics and atomic loads Volatile under the Vulkan memory model, nothing else Volatile")
PY
fi

# 3. live: the litmus on RADV (Vulkan 1.2-1.4) and lavapipe (Vulkan 1.3), validation layer on
live() { # live <backend> <versions> <validate 0|1>
    local be="$1" vs="$2" val="$3" v out rc
    [ -x "$WORK/lit_vk" ] || "$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:1.2,vulkan:1.3 "$ROOT/tests/gpu/g8_litmus.fsc" \
        -o "$WORK/lit_vk" || fail "build g8_litmus for Vulkan"
    for v in $vs; do
        out="$WORK/${be}_$v"
        set +e
        FICSH_GPU_BACKEND=$be FICSH_GPU_VK_VERSION=$v FICSH_GPU_VK_VALIDATE=$val timeout 300 "$WORK/lit_vk" \
            > "$out.out" 2> "$out.err"
        rc=$?
        set -e
        gpu_vk_val_clean "g8_litmus $be Vulkan $v" "$out.out" "$out.err" || exit 1
        [ "$rc" = 0 ] || fail "g8_litmus on $be Vulkan $v exited $rc: $(cat "$out.out") $(head -c 400 "$out.err")"
        echo "  ok: live $be Vulkan $v$([ "$val" = 1 ] && echo ' (validation layer: no messages)'): $(grep -c '^mp_.*rounds=' "$out.out") litmus kernels pass every message$(grep -q 'skipped' "$out.out" && echo "; $(grep -o '^mp_[a-z0-9_]*: skipped' "$out.out" | sed 's/: skipped//' | paste -sd, -) skipped (device)")"
    done
}
if gpu_has vulkan "G8 live RADV litmus"; then
    VAL=0
    gpu_has vulkan "G8 live RADV litmus, validation layer" validate && VAL=1
    live vulkan "1.2 1.3 1.4" "$VAL"
fi
if gpu_has lavapipe "G8 live lavapipe litmus"; then
    VAL=0
    gpu_has lavapipe "G8 live lavapipe litmus, validation layer" validate && VAL=1
    live lavapipe "1.3" "$VAL"
fi

gpu_summary
echo "PASS: test_g8_spv_atomics.sh (G8)"
