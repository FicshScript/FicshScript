#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# K2: @kernel(subgroup_size = N) is a requirement. Before, AMD ignored it (RDNA always ran wave32, CDNA wave64), NVIDIA
# ignored 64, and Vulkan launched with the device's default size when it could not ask for N. Now a 64-lane kernel runs
# wave64 on every RDNA target (gfx10: cross-half shuffles through an LDS exchange; gfx11+: v_permlane64_b32; WMMA in
# its wave64 layout; LLVM's gfx11 wave64 hazards VALU partial forwarding and VALU mask write), a target that cannot run
# N lanes skips the kernel with a warning (an error when no target is left), and a Vulkan launch that cannot get N
# lanes returns GPU_ERR_UNSUPPORTED with a message.
#
#   1. tests/gpu/k2_wave64.fsc and a control file compile for gfx1010/1030/1100/1101/1150/1200 and gfx942 (-O0/-O2,
#      --gpu-watchdog, also --debug-gpu=long-branch): the descriptor of every subgroup_size = 64 kernel clears
#      ENABLE_WAVEFRONT_SIZE32 and its metadata says .wavefront_size 64; RDNA kernels without the attribute (or with
#      subgroup_size = 32) stay wave32, with the same code as subgroup_size = 32.
#   2. verify_amd_hsaco --listing --require-watchdog passes every code object (wave64 decoding, check 9 hazards,
#      check 10 VGPR granules).
#   3. gfx11 wave64 long branches carry s_waitcnt_depctr depctr_sa_sdst(0) after s_getpc_b64 and before s_setpc_b64
#      (wave32 gfx11 ones do not).
#   4. Taking each hazard instruction out makes check 9 report valu-partial-forwarding and valu-mask-write on
#      gfx1100/1101/1150.
#   5. Simulator: every k2_wave64 kernel exact on gfx1010/1030/1100/1101/1150/1200 (-O0, -O2, long branches).
#   6. Live: gfx1101 via ROCr runs every kernel wave64; RADV (Vulkan 1.2/1.3/1.4, validation clean) runs them with 64
#      lanes; with subgroup size control hidden RADV still runs them (its fixed 64-lane default) and refuses
#      p2b_vk_caps's 32-lane kernel with GPU_ERR_UNSUPPORTED; lavapipe (8-lane subgroups) refuses them.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

SRC="$ROOT/tests/gpu/k2_wave64.fsc"
RDNA="gfx1010 gfx1030 gfx1100 gfx1101 gfx1150 gfx1200"
W64K="w64_ops w64_ballot w64_div w64_mask w64_mma w64_mma_cap"

# The same kernel without subgroup_size, with 32 and with 64
cat > "$WORK/ctl.fsc" << 'FSC'
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn c_def(out: []global u64, v: []global u32) {
    let i = @global_id_x()
    out[i] = @subgroup_ballot((v[i] & 1u32) != 0u32) + (@subgroup_size() as u64)
    v[i] = @subgroup_shuffle_xor(v[i], 16u32) + @subgroup_add(v[i])
}

@kernel(workgroup = [64, 1, 1], subgroup_size = 32)
fn c_32(out: []global u64, v: []global u32) {
    let i = @global_id_x()
    out[i] = @subgroup_ballot((v[i] & 1u32) != 0u32) + (@subgroup_size() as u64)
    v[i] = @subgroup_shuffle_xor(v[i], 16u32) + @subgroup_add(v[i])
}

@kernel(workgroup = [64, 1, 1], subgroup_size = 64)
fn c_64(out: []global u64, v: []global u32) {
    let i = @global_id_x()
    out[i] = @subgroup_ballot((v[i] & 1u32) != 0u32) + (@subgroup_size() as u64)
    v[i] = @subgroup_shuffle_xor(v[i], 16u32) + @subgroup_add(v[i])
}

fn main() -> i64 { return 0 }
FSC
# CDNA has no 32-lane waves: without c_32 (K2_sg32_cdna_only.fsc checks the error)
awk '/subgroup_size = 32/ { skip = 1 } skip && /^$/ { skip = 0; next } !skip' "$WORK/ctl.fsc" > "$WORK/ctl_cdna.fsc"
grep -q "fn c_64" "$WORK/ctl_cdna.fsc" && ! grep -q "fn c_32" "$WORK/ctl_cdna.fsc" || fail "ctl_cdna.fsc"
# c_def alone, without and with subgroup_size = 32
awk '/^fn c_32/ { exit } { print }' "$WORK/ctl.fsc" | grep -v "subgroup_size = 32" > "$WORK/one_def.fsc"
sed 's/^@kernel(workgroup = \[64, 1, 1\])$/@kernel(workgroup = [64, 1, 1], subgroup_size = 32)/' "$WORK/one_def.fsc" > "$WORK/one_32.fsc"
grep -q "subgroup_size = 32" "$WORK/one_32.fsc" || fail "one_32.fsc"

# 1. compile
for t in $RDNA gfx942; do
    for v in O0 O2 lbr; do
        d="$WORK/$v/$t"
        mkdir -p "$d/ctl"
        fl="-O2"
        [ "$v" = O0 ] && fl="-O0"
        dbg="asm,report"
        lb=""
        [ "$v" = lbr ] && dbg="asm,report,long-branch" && lb="--debug-gpu=long-branch"
        "$FICSHC" $fl --gpu=amd:$t --gpu-watchdog=1000000 --debug-gpu=$dbg --gpu-emit-only --gpu-emit-dir="$d" "$SRC" \
            2> "$d/err.txt" > /dev/null || fail "k2_wave64.fsc does not compile ($v, $t): $(grep -v '^\[gpu\|^BB\|^    ' "$d/err.txt" | head -n 3)"
        ctl="$WORK/ctl.fsc"
        [ "$t" = gfx942 ] && ctl="$WORK/ctl_cdna.fsc"
        "$FICSHC" $fl --gpu=amd:$t --gpu-watchdog=1000000 --debug-gpu=$dbg --gpu-emit-only --gpu-emit-dir="$d/ctl" \
            "$ctl" 2> "$d/ctl/err.txt" > /dev/null ||
            fail "$(basename "$ctl") does not compile ($v, $t): $(grep -v '^\[gpu\|^BB\|^    ' "$d/ctl/err.txt" | head -n 3)"
        [ "$t" = gfx942 ] && continue # the report names the wave size only where it is not the target's default
        for k in def 32; do
            mkdir -p "$d/one_$k"
            "$FICSHC" $fl --gpu=amd:$t --gpu-watchdog=1000000 $lb --gpu-emit-only \
                --gpu-emit-dir="$d/one_$k" "$WORK/one_$k.fsc" 2> /dev/null > /dev/null || fail "one_$k.fsc ($v, $t)"
        done
        cmp -s "$d/one_def/c_def.hsaco" "$d/one_32/c_def.hsaco" ||
            fail "$v $t: a subgroup_size = 32 kernel's code object differs from the same kernel's without it"
        for k in $W64K; do
            grep -q "^\[gpu-be\] fn $k arch=$t .* wave=64" "$d/err.txt" || fail "$v $t: the report does not show $k as wave=64"
        done
    done
done
python3 -I - "$ROOT/tests/gpu" "$WORK" "$RDNA" "$W64K" << 'PY'
import struct, sys
lib, work, rdna, w64k = sys.argv[1], sys.argv[2], sys.argv[3].split(), sys.argv[4].split()
sys.path.insert(0, lib)
import g5_kernarg_lib as K

def kprops(data):
    """{kernel: kernel_code_properties} from the .kd symbols"""
    secs = K._elf_sections(data)
    out = {}
    for s in secs:
        if s["type"] != 11:
            continue
        strtab = secs[s["link"]]
        for k in range(0, s["size"], s["ent"] or 24):
            st_name, _i, _o, _shndx, val, size = struct.unpack_from("<IBBHQQ", data, s["off"] + k)
            nm = K._cstr(data, strtab["off"] + st_name)
            if nm.endswith(".kd") and size == 64:
                sec = next(x for x in secs if x["type"] != 8 and x["addr"] <= val < x["addr"] + x["size"])
                out[nm[:-3]] = struct.unpack_from("<H", data, sec["off"] + val - sec["addr"] + 56)[0]
    return out

def waves(path):
    data = open(path, "rb").read()
    kp, md = kprops(data), K.kernel_metadata(data)
    assert set(kp) == set(md), f"{path}: descriptors {sorted(kp)} != metadata {sorted(md)}"
    out = {}
    for k in kp:
        w = 32 if kp[k] & 0x400 else 64
        assert md[k][".wavefront_size"] == w, f"{path}: {k}: .wavefront_size {md[k]['.wavefront_size']} != descriptor wave{w}"
        out[k] = w
    return out

for v in ("O0", "O2", "lbr"):
    for t in rdna + ["gfx942"]:
        got = waves(f"{work}/{v}/{t}/w64_ops.hsaco")
        assert got == {k: 64 for k in w64k}, f"{v} {t}: k2_wave64 kernels are {got}, want all wave64"
        got = waves(f"{work}/{v}/{t}/ctl/c_def.hsaco")
        want = {"c_def": 64, "c_64": 64} if t == "gfx942" else {"c_def": 32, "c_32": 32, "c_64": 64}
        assert got == want, f"{v} {t}: control kernels are {got}, want {want}"
print(f"  ok: every subgroup_size = 64 kernel is wave64 in its descriptor and metadata on {' '.join(rdna)} gfx942 "
      f"(-O0, -O2, long branches); RDNA kernels without it stay wave32 (the same code object as subgroup_size = 32)")
PY

if gpu_tool llvm "K2 verify_amd_hsaco / check 9 / simulator"; then
    # 2. verifier
    for v in O0 O2 lbr; do
        for t in $RDNA gfx942; do
            for o in "$WORK/$v/$t/w64_ops.hsaco:$WORK/$v/$t/err.txt" "$WORK/$v/$t/ctl/c_def.hsaco:$WORK/$v/$t/ctl/err.txt"; do
                python3 -I "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog --listing "${o#*:}" "${o%%:*}" \
                    > "$WORK/verify.txt" 2>&1 || fail "$v $t: verify_amd_hsaco ${o%%:*}: $(tail -n 6 "$WORK/verify.txt")"
            done
        done
    done
    echo "  ok: verify_amd_hsaco --listing --require-watchdog passes every code object (wave64 and wave32)"

    # 4. both gfx11 wave64 rules are reached, and the port pads no more than they need
    EXPECT=""
    for t in gfx1100 gfx1101 gfx1150; do EXPECT="$EXPECT,$t:valu-partial-forwarding,$t:valu-mask-write"; done
    python3 -I "$ROOT/tests/gpu/g6a_hazard_lib.py" mutate "$ROOT/tools" "${EXPECT#,}" \
        "$WORK"/O2/gfx11*/w64_ops.hsaco "$WORK"/O0/gfx11*/w64_ops.hsaco

    # 5. simulator
    python3 -I - "$ROOT/tools" "$FICSHC" "$WORK/sim" "$RDNA" << 'PY'
import os, sys
tools, ficshc, tmp, targets = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4].split()
sys.path.insert(0, tools)
import run_gpu_isa_sim as R
os.makedirs(tmp, exist_ok=True)
for t in targets:
    for fl, tag in (([], "o2"), (["-O0"], "o0"), (["--debug-gpu=long-branch"], "lbr")):
        try:
            R.test_wave64(ficshc, "amd", t, tmp, fl, tag)
        except AssertionError as e:
            sys.exit(f"FAIL: simulator {t} {' '.join(fl) or '-O2'}: {e}")
print(f"  ok: simulator: {', '.join(R.W64_KERNELS)} exact on {' '.join(targets)} (-O0, -O2, long branches)")
PY
fi

# 3. long branches (from the listing)
python3 -I - "$WORK" << 'PY'
import re, sys
work = sys.argv[1]
n = 0
for t in ("gfx1100", "gfx1101", "gfx1150"):
    for path, w64 in ((f"{work}/lbr/{t}/w64_div.amd-{t}.s", True), (f"{work}/lbr/{t}/ctl/c_def.amd-{t}.s", False)):
        ins = [l.split("//")[0].split() for l in open(path) if l.startswith("    ")]
        seen = 0
        for k, x in enumerate(ins):
            if x and x[0] == "s_getpc_b64":
                seen += 1
                seq = [y[0] for y in ins[k:k + (6 if w64 else 4)]]
                want = (["s_getpc_b64", "s_waitcnt_depctr", "s_add_u32", "s_addc_u32", "s_waitcnt_depctr", "s_setpc_b64"]
                        if w64 else ["s_getpc_b64", "s_add_u32", "s_addc_u32", "s_setpc_b64"])
                assert seq == want, f"{path}: long branch {seen} is {seq}, want {want}"
                if w64:
                    assert ins[k + 1][1] == "0xff9e" and ins[k + 4][1] == "0xff9e", f"{path}: long branch {seen}: wrong depctr"
        assert seen > 0, f"{path}: no long branch"
        n += seen
print(f"  ok: {n} gfx11 long branches: wave64 ones wait depctr_sa_sdst(0) after s_getpc_b64 and before s_setpc_b64, "
      f"wave32 ones do not")
PY

# 6. live
have_amd=0
if gpu_has amd "K2 live ROCr gfx1101 wave64"; then have_amd=1; fi
if [ "$have_amd" = 1 ] || [ "${GPU_HAVE_VULKAN:-0}" = 1 ] || [ "${GPU_HAVE_LAVAPIPE:-0}" = 1 ]; then
    "$FICSHC" -O2 --gpu=amd:gfx1101,vulkan:1.2,vulkan:1.3,vulkan:1.4 "$SRC" -o "$WORK/k2w" 2> "$WORK/build.err" ||
        fail "k2_wave64 live build: $(head -n 3 "$WORK/build.err")"
fi
live() { # live <name> <expected stdout line> <env...>
    local what="$1" want="$2"
    shift 2
    set +e
    env "$@" timeout 120 "$WORK/k2w" > "$WORK/live.out" 2> "$WORK/live.err"
    local rc=$?
    set -e
    [ "$rc" = 0 ] || fail "$what exited $rc: $(head -c 600 "$WORK/live.out" "$WORK/live.err")"
    grep -qx "$want" "$WORK/live.out" || fail "$what: $(head -c 600 "$WORK/live.out" "$WORK/live.err")"
}
if [ "$have_amd" = 1 ]; then
    live "k2_wave64 on amd" "PASS k2_wave64 backend=amd ran=6 refused=0" FICSH_GPU_BACKEND=amd
    echo "  ok: live gfx1101 (ROCr): all 6 kernels run wave64 and match the host"
fi
if gpu_has vulkan "K2 live RADV subgroup_size = 64 with validation" validate; then
    for vk in 1.2 1.3 1.4; do
        live "k2_wave64 on vulkan $vk" "PASS k2_wave64 backend=vulkan ran=6 refused=0" \
            FICSH_GPU_BACKEND=vulkan FICSH_GPU_VK_VERSION=$vk FICSH_GPU_VK_VALIDATE=1
        gpu_vk_val_clean "k2_wave64 on vulkan $vk" "$WORK/live.out" "$WORK/live.err" || exit 1
    done
    echo "  ok: live Vulkan 1.2/1.3/1.4: all 6 kernels run with 64 lanes and match the host; validation clean"
    if gpu_vk_hide_layer "$WORK/layer"; then
        "$FICSHC" -O2 --gpu=vulkan:1.1,vulkan:1.2,vulkan:1.3,vulkan:1.4 "$ROOT/tests/gpu/p2b_vk_caps.fsc" -o "$WORK/p2b" \
            2> "$WORK/build.err" || fail "p2b_vk_caps build: $(head -n 3 "$WORK/build.err")"
        for vk in 1.2 1.4; do
            live "k2_wave64 on vulkan $vk without subgroup size control" "PASS k2_wave64 backend=vulkan ran=6 refused=0" \
                $GPU_VK_HIDE_ENV FICSH_TEST_VK_HIDE=sgctrl FICSH_GPU_BACKEND=vulkan FICSH_GPU_VK_VERSION=$vk FICSH_GPU_VK_VALIDATE=1
            gpu_vk_val_clean "k2_wave64 on vulkan $vk without subgroup size control" "$WORK/live.out" "$WORK/live.err" || exit 1
            set +e
            env $GPU_VK_HIDE_ENV FICSH_TEST_VK_HIDE=sgctrl FICSH_GPU_BACKEND=vulkan FICSH_GPU_VK_VERSION=$vk FICSH_GPU_VK_VALIDATE=1 \
                timeout 120 "$WORK/p2b" > "$WORK/p2b.out" 2> "$WORK/p2b.err"
            rc=$?
            set -e
            [ "$rc" = 0 ] && grep -q "PASS p2b_vk_caps backend=vulkan" "$WORK/p2b.out" ||
                fail "p2b_vk_caps on vulkan $vk without subgroup size control: rc=$rc $(head -c 600 "$WORK/p2b.out" "$WORK/p2b.err")"
            grep -q "kernel 'k_sg_rotate_dot' requires @kernel(subgroup_size = 32), but this Vulkan device runs 64-lane subgroups and has no subgroup size control; returning GPU_ERR_UNSUPPORTED" \
                "$WORK/p2b.err" || fail "p2b_vk_caps on vulkan $vk without subgroup size control: no GPU_ERR_UNSUPPORTED message: $(head -c 600 "$WORK/p2b.err")"
            gpu_vk_val_clean "p2b_vk_caps on vulkan $vk without subgroup size control" "$WORK/p2b.out" "$WORK/p2b.err" || exit 1
        done
        echo "  ok: live Vulkan with subgroup size control hidden: the 64-lane kernels run at RADV's fixed default, the" \
             "32-lane one returns GPU_ERR_UNSUPPORTED with a message; validation clean"
    else
        exit 1
    fi
fi
if gpu_has lavapipe "K2 live lavapipe (8-lane subgroups) refuses subgroup_size = 64"; then
    live "k2_wave64 on lavapipe" "PASS k2_wave64 backend=lavapipe ran=0 refused=6" FICSH_GPU_BACKEND=lavapipe
    [ "$(grep -c "requires @kernel(subgroup_size = 64), but this Vulkan device runs 8-lane subgroups and can be asked for 8..8; returning GPU_ERR_UNSUPPORTED" "$WORK/live.err")" = 6 ] ||
        fail "lavapipe: expected one GPU_ERR_UNSUPPORTED message per kernel: $(head -c 600 "$WORK/live.err")"
    echo "  ok: live lavapipe: every 64-lane kernel returns GPU_ERR_UNSUPPORTED with a message"
fi

gpu_summary
echo "PASS: test_k2_wave64.sh (K2)"
