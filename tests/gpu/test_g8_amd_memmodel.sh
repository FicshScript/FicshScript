#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G8: the AMD memory model, a port of LLVM 23.1.5's SIMemoryLegalizer (compiler/amdgpu/amd_memmodel.fsc), and check
# 11 of tools/verify_amd_hsaco.py, which re-derives it from the code object and the listing's memory-model tags.
# Before, an acquire load had no glc/sc bits and no invalidate after it, a release store waited after the store
# instead of before it, an acq_rel read-modify-write bypassed no cache, @atomic_fence(seq_cst) invalidated nothing
# and @barrier_workgroup_all() left the L0 lines of other waves stale; live on gfx1101 the message-passing litmus
# kernels of tests/gpu/g8_litmus.fsc read stale data in every run.
#
#   1. The litmus kernels and the probes below compile at -O0/-O2 for gfx908/90a/942/950/1010/1030/1100/1101/1151/
#      1200/1201; every atomic, fence and workgroup barrier carries a memory-model tag in the listing, and
#      verify_amd_hsaco --listing passes every code object (check 11).
#   2. Taking out each cache invalidate or writeback, swapping the gfx10/gfx11 invalidate pair, or clearing a cache-
#      policy bit an access needs makes check 11 report it; each rule the kernels reach is reported on each target.
#      With TG_SPLIT set (gfx90a+) a kernel with LDS or s_barrier is rejected; with WGP_MODE cleared (gfx10+) the
#      code passes, as CU mode needs less.
#   3. verify_amd_hsaco rejects code objects with one memory-model instruction patched out, or with TG_SPLIT set.
#   4. With llc 23.1.x: the instructions around every atomic (load, store, 8 read-modify-writes and compare-exchange,
#      each ordering, global and LDS, 32 and 64 bits), fence and barrier, and 8 wave64 cases, agree with llc's on all
#      11 targets.
#   5. Live gfx1101 (ROCr): the litmus passes every message (a few spins that give up before the producer runs are a
#      scheduling delay and only noted; stale data fails).

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }
LIB="$ROOT/tests/gpu/g8_memmodel_lib.py"

cat > "$WORK/probe.fsc" << 'FSC'
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn k_rmw_acq(out: []global u32, inp: []global u32, ga: []global u32) {
    @shared var sh: [64]u32
    let lx = @local_id_x()
    out[lx] = inp[lx]
    sh[lx] = lx
    let r = @atomic_fetch_add(&ga[0], 1u32, acq_rel)
    let x = inp[lx + 64u32]
    let y = sh[(lx + 1u32) & 63u32]
    out[lx + 64u32] = x + y + r
}

@kernel(workgroup = [64, 1, 1])
fn k_fence(out: []global u32, ga: []global u32) {
    let lx = @local_id_x()
    out[lx] = 1u32
    @atomic_fence(seq_cst)
    let x = ga[lx]
    out[lx + 64u32] = x
}

@kernel(workgroup = [64, 1, 1])
fn k_bar(out: []global u32) {
    @shared var sh: [64]u32
    let lx = @local_id_x()
    sh[lx] = lx
    out[lx] = 3u32
    @barrier_workgroup_all()
    let x = out[(lx + 1u32) & 63u32]
    @barrier_workgroup()
    out[lx + 64u32] = x + sh[(lx + 1u32) & 63u32]
    @barrier_subgroup()
}

@kernel(workgroup = [64, 1, 1])
fn k_mix(out: []global u32, ga: []global u32, gb: []global u64) {
    @shared var sh: [64]u32
    let lx = @local_id_x()
    out[lx] = 5u32
    sh[lx] = lx
    let a = @atomic_load(&ga[0], seq_cst)
    @atomic_store(&ga[1], a + 1u32, seq_cst)
    let c = @atomic_cas_val(&ga[2], a, lx, acq_rel, acquire)
    let d = @atomic_fetch_max(&gb[0], c as u64, acquire)
    let e = @atomic_fetch_add(&sh[(lx + 3u32) & 63u32], 1u32, acq_rel)
    let f = @atomic_xchg(&ga[3], e, release)
    @atomic_fence(acquire)
    let x = out[lx + 64u32]
    out[lx + 128u32] = x + f + (d as u32) + @atomic_load(&ga[4], relaxed)
}

fn main() -> i64 { return 0 }
FSC
cp "$ROOT/tests/gpu/g8_litmus.fsc" "$WORK/lit.fsc"

TARGETS="gfx908 gfx90a gfx942 gfx950 gfx1010 gfx1030 gfx1100 gfx1101 gfx1151 gfx1200 gfx1201"
# memory-model tags (atomics, fences, workgroup barriers; @barrier_subgroup emits nothing) per program: probe 1 + 1 +
# 2 + 8; litmus 3 x 3 (mp_st_ld, mp_rmw, mp_st_ld_w64: the producer's op, the first poll, the poll in the loop), 5
# (mp_fence: two fences, the relaxed store and two relaxed polls), 4 (mp_lds: the barrier, the LDS store, two LDS
# polls) and 2 (mp_bar)
declare -A NTAGS=([probe]=12 [lit]=20)

# 1. compile (one code object per program; the listing of every kernel goes to stderr)
for o in O0 O2; do
    for t in $TARGETS; do
        for p in probe lit; do
            d="$WORK/$o/$t/$p"
            mkdir -p "$d"
            "$FICSHC" -$o -I "$ROOT" --gpu=amd:$t --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$WORK/$p.fsc" \
                2> "$d/err.txt" > /dev/null ||
                fail "$p.fsc did not compile (-$o, $t): $(grep -v '^===\|^BB\|^    ' "$d/err.txt" | head -n 3)"
            n="$(grep -c '^ *// mm: ' "$d/err.txt" || true)"
            [ "$n" = "${NTAGS[$p]}" ] || fail "$p.fsc (-$o, $t): $n memory-model tags in the listing, expected ${NTAGS[$p]}"
        done
    done
done
echo "  ok: the probes and the litmus kernels compile for $TARGETS (-O0/-O2), every atomic, fence and workgroup barrier tagged"

if gpu_tool llvm "verify_amd_hsaco / check 11 G8 checks"; then
    for o in O0 O2; do
        for t in $TARGETS; do
            for p in probe lit; do
                d="$WORK/$o/$t/$p"
                hs="$(ls "$d"/*.hsaco)"
                python3 -I "$ROOT/tools/verify_amd_hsaco.py" --listing "$d/err.txt" "$hs" > "$WORK/verify.txt" 2>&1 ||
                    fail "-$o $t $p: verify_amd_hsaco: $(tail -n 6 "$WORK/verify.txt")"
            done
        done
    done
    echo "  ok: verify_amd_hsaco --listing passes every code object (check 11: the memory model holds)"

    # 2. mutations: every cache instruction and cache-policy bit is needed, and each rule is reached on each target
    EXPECT=""
    for t in $TARGETS; do
        EXPECT="$EXPECT,$t:mm-cpol,$t:mm-acquire,$t:mm-release"
        case $t in gfx90a|gfx942|gfx950) EXPECT="$EXPECT,$t:mm-mode" ;; esac
    done
    EXPECT="$EXPECT,gfx908:mm-barrier"
    pairs=()
    for o in O0 O2; do
        for t in $TARGETS; do
            for p in probe lit; do
                d="$WORK/$o/$t/$p"
                pairs+=("$(ls "$d"/*.hsaco):$d/err.txt")
            done
        done
    done
    python3 -I "$LIB" mutate "$ROOT/tools" "${EXPECT#,}" "${pairs[@]}"

    # 3. verify_amd_hsaco itself rejects a code object with one memory-model instruction patched out
    p() { python3 -I "$LIB" patch "$ROOT/tools" "$(ls "$WORK/O2/$1/$2"/*.hsaco)" "$WORK/O2/$1/$2/err.txt" "${@:3}"; }
    p gfx1101 lit mm-acquire 'buffer_gl1_inv'
    p gfx1101 lit mm-acquire 'buffer_gl0_inv'
    python3 -I "$LIB" patch-before-tag "$ROOT/tools" "$(ls "$WORK/O2/gfx1101/probe"/*.hsaco)" \
        "$WORK/O2/gfx1101/probe/err.txt" mm-release 's_waitcnt_vscnt null, 0x0'
    p gfx942 probe mm-release 'buffer_wbl2 sc1'
    p gfx942 lit mm-acquire 'buffer_inv sc1'
    p gfx90a lit mm-acquire 'buffer_wbinvl1_vol'
    p gfx1200 lit mm-acquire 'global_inv scope:SCOPE_DEV'
    python3 -I "$LIB" patch-kd "$ROOT/tools" "$(ls "$WORK/O2/gfx942/lit"/*.hsaco)" "$WORK/O2/gfx942/lit/err.txt" \
        tg_split 1 mm-mode
    python3 -I "$LIB" patch-kd "$ROOT/tools" "$(ls "$WORK/O2/gfx1101/lit"/*.hsaco)" "$WORK/O2/gfx1101/lit/err.txt" \
        wgp_mode 0 pass
fi

# 4. llc 23.1.x differential over ordering x scope x address space x op class x generation
if command -v llc > /dev/null && command -v ld.lld > /dev/null && llc --version 2> /dev/null | grep -q "LLVM version 23\.1\." &&
    llc --version 2> /dev/null | grep -q "amdgcn" && gpu_tool llvm "G8 llc 23.1.x differential"; then
    mkdir -p "$WORK/llc"
    python3 -I "$LIB" llc-gen "$WORK/llc"
    for t in $TARGETS; do
        mkdir -p "$WORK/llc/$t"
        # without trap paths, which llc's code has no counterpart of
        "$FICSHC" -O2 -I "$ROOT" --gpu=amd:$t --gpu-trap=off --gpu-emit-only --gpu-emit-dir="$WORK/llc/$t" "$WORK/llc/mm.fsc" \
            > /dev/null 2> "$WORK/llc/$t.err" || fail "llc differential mm.fsc did not compile ($t): $(head -c 400 "$WORK/llc/$t.err")"
        find "$WORK/llc/$t" -name '*.s' -delete
    done
    python3 -I "$LIB" llc-diff "$ROOT/tools" "$WORK/llc" $TARGETS > "$WORK/llc/diff.txt" ||
        fail "$(tail -n 12 "$WORK/llc/diff.txt")"
    echo "  ok: llc 23.1.x differential: $(grep -o '[0-9]* (case, target) pairs, 0 disagreements' "$WORK/llc/diff.txt")"
else
    gpu_skip tools "G8 llc 23.1.x differential" "needs llc 23.1.x with the AMDGPU target and ld.lld" || true
fi

# 5. live gfx1101
if gpu_has amd "G8 live AMD memory-model litmus"; then
    "$FICSHC" -O2 -I "$ROOT" --gpu=amd:gfx1101 "$WORK/lit.fsc" -o "$WORK/lit_live" || fail "build lit_live"
    set +e
    FICSH_GPU_BACKEND=amd timeout 300 "$WORK/lit_live" > "$WORK/live.out" 2>&1
    rc=$?
    set -e
    [ "$rc" = 0 ] || fail "g8_litmus on amd exited $rc: $(cat "$WORK/live.out")"
    echo "  ok: live gfx1101 (ROCr): $(grep -c '^mp_' "$WORK/live.out") litmus kernels pass every message$(grep -q 'note:' "$WORK/live.out" && echo " ($(grep -o '[0-9]* spins gave up' "$WORK/live.out" | paste -sd, -) before the producer ran)")"
fi

gpu_summary
echo "PASS: test_g8_amd_memmodel.sh (G8)"
