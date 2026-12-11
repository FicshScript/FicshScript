#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G8/F3: the memory model of SPIR-V atomics, fences and barriers (compiler/spirv/spv_emit.fsc), per Vulkan version.
# G8: a seq_cst atomic load or store carried AcquireRelease semantics and a compare-exchange with release success
# ordering carried Release as its Unequal semantics, which the Vulkan environment forbids; RADV (Mesa 26.3) deleted a
# @shared atomic store that its own invocation does not read again (g8_litmus.fsc mp_lds lost every message on 1.2-1.4).
# F3: on Vulkan 1.0/1.1 (GLSL450) the buffers were not Coherent, so message passing through global memory read stale
# data on RADV (mp_st_ld, mp_rmw, mp_fence, and mp_bar: every message), the @shared store deletion lost every mp_lds
# message, and RADV merged relaxed atomic loads, so a relaxed spin-wait read its flag once (f3_litmus.fsc lost every
# message on 1.1-1.4); ordered atomics ordered only the memory they updated, @atomic_fence only global memory,
# @barrier_subgroup() only @shared memory, and plain @shared accesses were private under the Vulkan memory model.
#
#   1. Atomic load, store, fetch_add and compare-exchange with every ordering, on global and @shared memory, 32 and 64
#      bits (64-bit @shared atomics need Vulkan 1.2), fences and barriers compile for Vulkan 1.0, 1.1, 1.2, 1.3 and 1.4,
#      with and without trap records, and spirv-val accepts every module at its own Vulkan version.
#   2. Every atomic, fence and barrier has exactly the scope and semantics of the per-version rules (see the checker),
#      @shared plain accesses are NonPrivatePointer and buffers Coherent where the rules say; a mutation self-test
#      shows that the checker reports each kind of deviation.
#   3. Live RADV, Vulkan 1.0-1.4 with the validation layer, and lavapipe, Vulkan 1.0, 1.1 and 1.3: g8_litmus.fsc and
#      f3_litmus.fsc pass every message (a few spins that give up before the producer runs are only noted).

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }
VERSIONS="1.0 1.1 1.2 1.3 1.4"

# 1. the probes: one kernel per case
python3 -I - "$WORK" $VERSIONS << 'PY'
import sys
work = sys.argv[1]
for ver in sys.argv[2:]:
    w64sh = ver not in ("1.0", "1.1")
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
                    for s_ in ("acq_rel", "seq_cst", "relaxed", "acquire", "release"):
                        if o.startswith(s_ + "_"):
                            f_ = o[len(s_) + 1:]
                            break
                    body = f"    o[i] = @atomic_cas_val({ptr}, 0, v, {s_}, {f_})\n"
                out.append(f"@kernel(workgroup = [64, 1, 1])\nfn {name}(a: []global {ty}, o: []global {ty}, v: {ty}) {{\n"
                           f"{dec}    let i = @local_id_x()\n{body}}}\n")
    for o in ("acquire", "release", "acq_rel", "seq_cst"):
        out.append(f"@kernel(workgroup = [64, 1, 1])\nfn fence_{o}(a: []global u32) {{\n    a[0] = 1u32\n"
                   f"    @atomic_fence({o})\n    a[1] = 2u32\n}}\n")
    for b in ("barrier_workgroup", "barrier_workgroup_all", "barrier_subgroup"):
        if b == "barrier_subgroup" and ver == "1.0":
            continue
        out.append(f"@kernel(workgroup = [64, 1, 1])\nfn k_{b}(a: []global u32) {{\n    @shared var c: [64]u32\n"
                   f"    let i = @local_id_x()\n    c[i] = i\n    a[i] = i\n    @{b}()\n"
                   f"    a[i + 64u32] = c[63u32 - i] + a[63u32 - i]\n}}\n")
    out.append("fn main() -> i64 { return 0 }\n")
    open(f"{work}/mm{ver}.fsc", "w").write("\n".join(out))
PY

# vk<v>: as built by default (trap records use atomics too); vk<v>_notrap: --gpu-trap=off, so a kernel's only atomic
# is the one under test
for v in $VERSIONS; do
    for t in "" _notrap; do
        mkdir -p "$WORK/vk$v$t"
        "$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:$v $([ -n "$t" ] && echo --gpu-trap=off) --gpu-emit-only \
            --gpu-emit-dir="$WORK/vk$v$t" "$WORK/mm$v.fsc" > /dev/null 2> "$WORK/vk$v$t.err" ||
            fail "mm$v.fsc did not compile for Vulkan $v${t:+ (--gpu-trap=off)}: $(head -c 600 "$WORK/vk$v$t.err")"
    done
done
echo "  ok: $(for v in $VERSIONS; do printf '%s ' "$(ls "$WORK/vk$v" | wc -l)"; done)(Vulkan $VERSIONS) atomic, fence and barrier kernels compile, with and without trap records"

if gpu_tool spirv "G8/F3 spirv-val and memory semantics of SPIR-V atomics"; then
    bad=""
    for v in $VERSIONS; do
        for f in "$WORK/vk$v"/*.spv "$WORK/vk${v}_notrap"/*.spv; do
            spirv-val --target-env "vulkan$v" "$f" > "$WORK/val.txt" 2>&1 ||
                bad="$bad Vulkan $v $(basename "$(dirname "$f")")/$(basename "$f" .spv): $(grep -o 'VUID-[A-Za-z0-9-]*' "$WORK/val.txt" | head -n 1);"
            spirv-dis --raw-id "$f" -o "${f%.spv}.dis"
        done
    done
    [ -z "$bad" ] || fail "spirv-val rejects:$bad"
    echo "  ok: spirv-val accepts every module (Vulkan $VERSIONS, each at its own version)"

    # 2. the per-version rules, and the checker's mutation self-test
    python3 -I - "$WORK" $VERSIONS << 'PY'
import os, re, sys
work, versions = sys.argv[1], sys.argv[2:]
ACQ, REL, ACQREL, UNIF, WG, AV, VIS, VOL = 0x2, 0x4, 0x8, 0x40, 0x100, 0x2000, 0x4000, 0x8000
DEVICE, WORKGROUP, SUBGROUP = 1, 2, 3
ORD = {"relaxed": 0, "acquire": 1, "release": 2, "acq_rel": 3, "seq_cst": 4}

def sem_of(o, vmm, vol):
    # the semantics an atomic with ordering o (after the per-op clamps) must carry
    if o == 0:
        return VOL if vol else 0
    s = (UNIF | WG) | {1: ACQ, 2: REL}.get(o, ACQREL)
    if vmm:
        s |= {1: VIS, 2: AV}.get(o, AV | VIS)
    return s | (VOL if vol else 0)

def expect(name, vmm):
    """(op, scope, [semantics], trailing_barrier) for a probe kernel, None for a fence/barrier kernel"""
    sp, rest = name[0], name.split("_", 1)[1]
    kind, o = rest.split("_", 1)
    op = {"ld": "AtomicLoad", "st": "AtomicStore", "add": "AtomicIAdd", "cas": "AtomicCompareExchange"}[kind]
    if kind == "cas":
        for s_ in ("acq_rel", "seq_cst", "relaxed", "acquire", "release"):
            if o.startswith(s_ + "_"):
                o = s_
                break
    ordv = ORD[o]
    if kind == "ld":
        ordv = 1 if ordv >= 3 else ordv
        if ordv == 0 and not vmm:
            ordv = 1       # Vulkan 1.0/1.1: a relaxed load is an acquire load (no Volatile semantics)
    if kind == "st" and ordv >= 3:
        ordv = 2
    vol = vmm and (sp == "s" or kind == "ld")
    sems = [sem_of(ordv, vmm, vol)]
    if kind == "cas":
        neq = 1 if ordv >= 3 else (0 if ordv == 2 else ordv)
        sems.append(sem_of(neq, vmm, vol))
    return op, (DEVICE if sp == "g" else WORKGROUP), sems, (sp == "s" and kind != "ld" and not vmm)

def orders(name):
    if name.startswith(("fence_", "k_barrier_workgroup_all", "k_barrier_subgroup")):
        return True
    if name.startswith("k_"):
        return False
    rest = name.split("_", 1)[1].split("_", 1)[1]
    return not rest.startswith("relaxed")

def check(text, ver, name):
    vmm = ver not in ("1.0", "1.1")
    lines = [l.strip() for l in text.split("\n") if l.strip() and not l.startswith(";")]
    consts = {}
    for l in lines:
        m = re.match(r"(%\d+) = OpConstant %\d+ (\d+)$", l)
        if m:
            consts[m.group(1)] = int(m.group(2))
    ptr_sc, def_ty = {}, {}
    for l in lines:
        m = re.match(r"(%\d+) = OpTypePointer (\w+) ", l)
        if m:
            ptr_sc[m.group(1)] = m.group(2)
        m = re.match(r"(%\d+) = Op(?:AccessChain|InBoundsAccessChain|Variable|PtrAccessChain) (%\d+)", l)
        if m:
            def_ty[m.group(1)] = m.group(2)
    errs = []
    def e(msg):
        errs.append(f"Vulkan {ver} {name}: {msg}")
    mm = [l for l in lines if l.startswith("OpMemoryModel ")]
    want_mm = "OpMemoryModel PhysicalStorageBuffer64 Vulkan" if vmm else "OpMemoryModel Logical GLSL450"
    if mm != [want_mm]:
        e(f"memory model {mm}, expected '{want_mm}'")
    # buffers: Coherent on every buffer variable when the kernel orders memory (1.0/1.1), never under the VMM
    bufs = {m.group(1) for l in lines for m in [re.match(r"(%\d+) = OpVariable (%\d+) (StorageBuffer|Uniform)$", l)] if m}
    coh = {l.split()[1] for l in lines if re.match(r"OpDecorate %\d+ Coherent$", l)}
    want_coh = bufs if (not vmm and orders(name)) else set()
    if coh != want_coh:
        e(f"Coherent on {sorted(coh)}, expected {sorted(want_coh)} (buffers {sorted(bufs)})")
    # plain @shared accesses: NonPrivatePointer under the VMM
    for l in lines:
        m = re.match(r"(?:%\d+ = OpLoad %\d+ (%\d+)|OpStore (%\d+) %\d+)(.*)$", l)
        if m:
            p = m.group(1) or m.group(2)
            if ptr_sc.get(def_ty.get(p, ""), "") == "Workgroup" and vmm and "NonPrivatePointer" not in m.group(3):
                e(f"@shared access without NonPrivatePointer: {l}")
    atoms = [(i, l) for i, l in enumerate(lines) if re.search(r"\bOpAtomic\w+", l)]
    bars = [(i, l) for i, l in enumerate(lines) if re.match(r"Op(Memory|Control)Barrier ", l)]
    if name.startswith("fence_"):
        o = ORD[name[len("fence_"):]]
        want = [f"OpMemoryBarrier {DEVICE} {sem_of(o, vmm, False)}"]
        got = [f"OpMemoryBarrier {consts.get(l.split()[1])} {consts.get(l.split()[2])}" for _, l in bars
               if l.startswith("OpMemoryBarrier")]
        if got != want or len(bars) != 1 or atoms:
            e(f"fence {[l for _, l in bars]} = {got}, expected {want} and no other barrier or atomic")
        return errs
    if name.startswith("k_"):
        b = name[2:]
        sc = SUBGROUP if b == "barrier_subgroup" else WORKGROUP
        sem = ACQREL | WG | (UNIF if b != "barrier_workgroup" else 0) | ((AV | VIS) if vmm else 0)
        want = [f"OpControlBarrier {sc} {sc} {sem}"]
        got = [f"OpControlBarrier {consts.get(l.split()[1])} {consts.get(l.split()[2])} {consts.get(l.split()[3])}"
               for _, l in bars if l.startswith("OpControlBarrier")]
        if got != want or len(bars) != 1 or atoms:
            e(f"barrier {got}, expected {want} and no other barrier or atomic")
        return errs
    op, scope, sems, trailing = expect(name, vmm)
    if len(atoms) != 1:
        e(f"{len(atoms)} atomic instructions, expected 1 (built with --gpu-trap=off)")
        return errs
    i, l = atoms[0]
    t = l.split()
    if t[0] != "Op" + op and not (len(t) > 2 and t[2] == "Op" + op):
        e(f"{l}: expected Op{op}")
        return errs
    a = t[1:] if t[0] == "OpAtomicStore" else t[4:]
    got_scope = consts.get(a[1])
    got_sems = [consts.get(a[2])] + ([consts.get(a[3])] if op == "AtomicCompareExchange" else [])
    if got_scope != scope:
        e(f"scope {got_scope}, expected {scope}: {l}")
    if got_sems != sems:
        e(f"semantics {[hex(s) if s is not None else None for s in got_sems]}, expected {[hex(s) for s in sems]}: {l}")
    want_bars = [f"OpMemoryBarrier {WORKGROUP} {ACQREL | WG}"] if trailing else []
    got_bars = [f"{l2.split()[0]} {' '.join(str(consts.get(x)) for x in l2.split()[1:])}" for _, l2 in bars]
    if got_bars != want_bars or (trailing and bars[0][0] != i + 1):
        e(f"barriers {got_bars}, expected {want_bars}{' right after the atomic' if trailing else ''}")
    return errs

mods = {}
for ver in versions:
    d = os.path.join(work, f"vk{ver}_notrap")
    for f in sorted(os.listdir(d)):
        if f.endswith(".dis"):
            mods[(ver, f[:-4])] = open(os.path.join(d, f)).read()
errs, n_atom = [], 0
for (ver, name), text in mods.items():
    errs += check(text, ver, name)
if errs:
    sys.exit("FAIL: SPIR-V memory model:\n  " + "\n  ".join(errs[:20]))
print(f"  ok: {len(mods)} kernels (Vulkan {', '.join(versions)}): every atomic, fence and barrier has the scope and "
      f"semantics of its version's rules, @shared plain accesses are NonPrivatePointer under the Vulkan memory model, "
      f"buffers Coherent exactly in the Vulkan 1.0/1.1 kernels that order memory, @shared atomic writes followed by a "
      f"workgroup barrier on 1.0/1.1")

# mutation self-test: each kind of deviation must be reported
def ids(text):
    return [int(x) for x in re.findall(r"%(\d+)", text)]
def new_const(text, val):
    ty = re.search(r"%\d+ = OpConstant (%\d+) \d+\n", text).group(1)
    nid = f"%{max(ids(text)) + 1}"
    return text + f"\n{nid} = OpConstant {ty} {val}\n", nid
def swap_operand(text, pat, idx, fn):
    # replace operand idx of the first line matching pat with a new constant fn(old value)
    lines = text.split("\n")
    consts = {m.group(1): int(m.group(2)) for m in re.finditer(r"(%\d+) = OpConstant %\d+ (\d+)\n", text)}
    for k, l in enumerate(lines):
        if re.search(pat, l):
            t = l.split()
            text2, nid = new_const("\n".join(lines), fn(consts[t[idx]]))
            lines2 = text2.split("\n")
            t[idx] = nid
            lines2[k] = "         " + " ".join(t)
            return "\n".join(lines2)
    return None
def flip_sem(text, bit):
    t = re.search(r"[^\n]*OpAtomic\w+[^\n]*", text).group(0).split()
    return swap_operand(text, r"OpAtomic\w+", 3 if t[0] == "OpAtomicStore" else 6, lambda v: v ^ bit)
muts = []
def mut(ver, name, what, fn):
    if (ver, name) in mods:
        muts.append((ver, name, what, fn(mods[(ver, name)])))
for ver in versions:
    vmm = ver not in ("1.0", "1.1")
    for name, bit in (("gu32_ld_acquire", ACQ | REL), ("gu32_st_release", UNIF), ("su32_add_acq_rel", WG),
                      ("gu32_add_seq_cst", ACQREL | ACQ), ("su32_ld_relaxed", VOL if vmm else ACQ | UNIF | WG),
                      ("gu32_st_relaxed", VOL), ("gu32_add_release", AV if vmm else REL),
                      ("su32_ld_acquire", VIS if vmm else ACQ)):
        mut(ver, name, f"semantics ^ 0x{bit:x}", lambda t, b=bit: flip_sem(t, b))
    mut(ver, "gu32_cas_release_relaxed", "Unequal semantics with Release",
        lambda t: swap_operand(t, r"OpAtomicCompareExchange", 7, lambda v: v | REL | UNIF | WG))
    mut(ver, "gu32_add_relaxed", "scope Workgroup", lambda t: swap_operand(t, r"OpAtomicIAdd", 5, lambda v: WORKGROUP))
    mut(ver, "su32_add_relaxed", "scope Device", lambda t: swap_operand(t, r"OpAtomicIAdd", 5, lambda v: DEVICE))
    mut(ver, "fence_acquire", "fence without WorkgroupMemory",
        lambda t: swap_operand(t, r"OpMemoryBarrier", 2, lambda v: v & ~WG))
    mut(ver, "k_barrier_workgroup_all", "barrier memory scope Device",
        lambda t: swap_operand(t, r"OpControlBarrier", 2, lambda v: DEVICE))
    mut(ver, "k_barrier_workgroup_all", "barrier without UniformMemory",
        lambda t: swap_operand(t, r"OpControlBarrier", 3, lambda v: v & ~UNIF))
    mut(ver, "gu32_ld_acquire", "other memory model",
        lambda t: t.replace("PhysicalStorageBuffer64 Vulkan", "PhysicalStorageBuffer64 GLSL450") if vmm else
        t.replace("Logical GLSL450", "Logical Vulkan"))
    if vmm:
        mut(ver, "su32_st_relaxed", "@shared load without NonPrivatePointer",
            lambda t: re.sub(r"(= OpLoad %\d+ %\d+) NonPrivatePointer", r"\1", t, count=1))
        mut(ver, "k_barrier_workgroup", "@shared store without NonPrivatePointer",
            lambda t: re.sub(r"(OpStore %\d+ %\d+) NonPrivatePointer", r"\1", t, count=1))
        mut(ver, "fence_release", "fence without MakeAvailable",
            lambda t: swap_operand(t, r"OpMemoryBarrier", 2, lambda v: v & ~AV))
    else:
        mut(ver, "gu32_ld_acquire", "a buffer not Coherent", lambda t: re.sub(r"\n\s*OpDecorate %\d+ Coherent", "", t, count=1))
        mut(ver, "gu32_ld_relaxed", "Coherent buffers in a kernel that does not order memory",
            lambda t: re.sub(r"(\n\s*OpDecorate (%\d+) DescriptorSet 0)", r"\1\n OpDecorate \2 Coherent", t, count=1))
        mut(ver, "su32_st_release", "no barrier after the @shared atomic store",
            lambda t: re.sub(r"(OpAtomicStore [^\n]*)\n\s*OpMemoryBarrier [^\n]*", r"\1", t, count=1))
        mut(ver, "su32_cas_relaxed_relaxed", "no barrier after the @shared compare-exchange",
            lambda t: re.sub(r"(OpAtomicCompareExchange [^\n]*)\n\s*OpMemoryBarrier [^\n]*", r"\1", t, count=1))
missed = []
for ver, name, what, t in muts:
    if t is None or t == mods[(ver, name)]:
        missed.append(f"Vulkan {ver} {name}: mutation '{what}' did not apply")
    elif not check(t, ver, name):
        missed.append(f"Vulkan {ver} {name}: mutation '{what}' not reported")
if missed:
    sys.exit("FAIL: memory-model checker self-test:\n  " + "\n  ".join(missed[:20]))
print(f"  ok: checker self-test: all {len(muts)} mutations (semantics bits, Unequal semantics, scopes, fence and "
      f"barrier semantics, memory model, NonPrivatePointer, Coherent, the @shared write barrier) are reported")
PY
fi

# 3. live: the litmus programs on RADV (Vulkan 1.0-1.4) and lavapipe (Vulkan 1.0, 1.1, 1.3), validation layer on
live() { # live <backend> <versions> <validate 0|1>
    local be="$1" vs="$2" val="$3" v p out rc
    for p in g8_litmus f3_litmus; do
        [ -x "$WORK/$p" ] || "$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:1.0,vulkan:1.1,vulkan:1.2,vulkan:1.3 \
            "$ROOT/tests/gpu/$p.fsc" -o "$WORK/$p" 2> "$WORK/$p.err" || fail "build $p.fsc for Vulkan: $(head -n 3 "$WORK/$p.err")"
    done
    for v in $vs; do
        for p in g8_litmus f3_litmus; do
            out="$WORK/${p}_${be}_$v"
            set +e
            FICSH_GPU_BACKEND=$be FICSH_GPU_VK_VERSION=$v FICSH_GPU_VK_VALIDATE=$val timeout 300 "$WORK/$p" \
                > "$out.out" 2> "$out.err"
            rc=$?
            set -e
            gpu_vk_val_clean "$p $be Vulkan $v" "$out.out" "$out.err" || exit 1
            [ "$rc" = 0 ] || fail "$p on $be Vulkan $v exited $rc: $(cat "$out.out") $(head -c 400 "$out.err")"
        done
        echo "  ok: live $be Vulkan $v$([ "$val" = 1 ] && echo ' (validation layer: no messages)'): $(cat "$WORK"/g8_litmus_${be}_$v.out "$WORK"/f3_litmus_${be}_$v.out | grep -c '^[a-z_0-9]*: rounds=') litmus kernels pass every message$(grep -q 'skipped' "$WORK/g8_litmus_${be}_$v.out" && echo "; $(grep -o '^mp_[a-z0-9_]*: skipped' "$WORK/g8_litmus_${be}_$v.out" | sed 's/: skipped//' | paste -sd, -) skipped (device)")"
    done
}
if gpu_has vulkan "G8/F3 live RADV litmus"; then
    VAL=0
    gpu_has vulkan "G8/F3 live RADV litmus, validation layer" validate && VAL=1
    live vulkan "$VERSIONS" "$VAL"
fi
if gpu_has lavapipe "G8/F3 live lavapipe litmus"; then
    VAL=0
    gpu_has lavapipe "G8/F3 live lavapipe litmus, validation layer" validate && VAL=1
    live lavapipe "1.0 1.1 1.3" "$VAL"
fi

gpu_summary
echo "PASS: test_g8_spv_atomics.sh (G8, F3)"
