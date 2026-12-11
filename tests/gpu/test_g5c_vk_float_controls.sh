#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G5c Part C: Vulkan 1.2+ float controls on devices that do not honour them.
#
# Without --fast-math a Vulkan 1.2/1.3 module asks for SignedZeroInfNanPreserve and RoundingModeRTE on each float
# width it uses, and a Vulkan 1.4 module for FPFastMathDefault with no flags (which preserves signed zeros, infinities
# and NaNs). The runtime created such modules without reading VkPhysicalDeviceFloatControlsProperties, so a device
# without shaderSignedZeroInfNanPreserveFloat32/64 or shaderRoundingModeRTEFloat32/64 got an invalid module
# (VUID-RuntimeSpirv-shaderSignedZeroInfNanPreserveFloat32-06294, -shaderRoundingModeRTEFloat32-06303, -09561 on 1.4).
# Each mode is now checked at pipeline creation, like DenormPreserve (G5b):
#   RoundingModeRTE: the kernel is refused (one line, then GPU_ERR_UNSUPPORTED): without it the device may round any
#     result either way.
#   SignedZeroInfNanPreserve (1.4: FPFastMathDefault without NotNaN | NotInf | NSZ): dropped (1.4: the flags gain
#     NotNaN | NotInf | NSZ) with one note per device: only signed-zero, infinite and NaN values may change.
# tests/gpu/vk_layer/vk_hide_layer.fsc hides the properties below the validation layer.
#
#   1. The reference (tests/gpu/g5c_fc_lib.py) is exact.
#   2. Offline, a host tool runs the runtime's module scan and rewrite (std/gpu.fsc gpu_spv_fc_scan /
#      gpu_spv_rewrite_fc) on Vulkan 1.2-1.4 modules (f32, f64, both, integers only; -O2 and -O2 --fast-math) for devices
#      that keep every width or none of their subnormals and every width, f32, f64 or no width of signed zeros,
#      infinities and NaNs: spirv-val passes and the module asks for exactly the kept modes (with their capabilities),
#      FPFastMathDefault getting NotNaN | NotInf | NSZ for the widths not kept.
#   3. Live RADV and lavapipe on Vulkan 1.2 and 1.4 (-O2 and -O2 --fast-math), validation layer on, nothing hidden
#      and with sz32, sz64, both, rte32, rte64 or both hidden: no validation message; a kernel asking for a hidden
#      RoundingModeRTE (1.2 without --fast-math) is refused with one line naming exactly the hidden widths; a hidden
#      SignedZeroInfNanPreserve gives one note naming exactly the hidden widths (none with --fast-math, which asks for
#      none); every kernel that runs gives exact results (signed zeros, infinities and NaNs checked where the kernel
#      keeps asking for them); the integer-only kernel always runs. On Vulkan 1.1 (no such mode) nothing is refused.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

python3 -I - "$ROOT/tests/gpu" "$WORK" << 'PY' || fail "g5c_fc_lib self check"
import sys
sys.path.insert(0, sys.argv[1])
import g5c_fc_lib as L
L.self_check()
open(sys.argv[2] + "/fc.fsc", "w").write(L.program())
open(sys.argv[2] + "/in.bin", "wb").write(L.live_input())
_r32, _f32, _r64, _f64, _ints, sp32, sp64 = L.expected()
print(f"  ok: exact reference; {len(sp32)} f32 and {len(sp64)} f64 lanes with signed zeros, infinities or NaNs, "
      f"{L.N - len(sp32)} and {L.N - len(sp64)} ordinary ones")
PY

# 2. offline: the module the runtime creates on a device that keeps given widths (gpu_spv_fc_scan / gpu_spv_rewrite_fc,
#    run by a host tool on the emitted modules) passes spirv-val and asks for exactly the modes the device honours
if gpu_tool spirv "G5c float-controls module rewrite"; then
    cat > "$WORK/rw.fsc" << 'EOF'
import std.os
import std.mem
import std.gpu

// stdin: u32 dn_keep, u32 sz_keep (width bits a device keeps), then a SPIR-V module; stdout: u32 rte, dn, sz, fmd (the
// width bits the module asks for) and the module as gpu_vk_get_pipeline creates it on that device
fn main() -> i64 {
    let cap: i64 = 1 << 22
    let buf = heap_alloc(cap); defer heap_free(buf)
    var n: i64 = 0
    while n < cap {
        let got = os_read(OS_STDIN, &buf[n], cap - n)
        if got <= 0 { break }
        n += got
    }
    if n < 28 { return 2 }
    let dn_keep = (buf as *u32)[0]
    let sz_keep = ((buf + 4) as *u32)[0]
    let code = buf + 8
    let len = n - 8
    var fc: GpuSpvFc
    gpu_spv_fc_scan(code, len, &fc)
    let ob = heap_alloc(len + 64); defer heap_free(ob)
    let hdr = ob as *u32
    hdr[0] = fc.rte; hdr[1] = fc.dn; hdr[2] = fc.sz; hdr[3] = fc.fmd
    let out = ob + 16
    let dn_drop = fc.dn & ~dn_keep
    let sz_drop = fc.sz & ~sz_keep
    let fmd_fix = fc.fmd & ~sz_keep
    var olen = len
    if (dn_drop | sz_drop | fmd_fix) != 0u32 {
        olen = gpu_spv_rewrite_fc(out, code, len, &fc, dn_drop, sz_drop, fmd_fix)
    } else {
        for i in 0..len { out[i] = code[i] }
    }
    var off: i64 = 0
    while off < olen + 16 {
        let put = os_write(OS_STDOUT, &ob[off], olen + 16 - off)
        if put <= 0 { return 3 }
        off += put
    }
    return 0
}
EOF
    cat > "$WORK/mix.fsc" << 'EOF'
@kernel(workgroup = [64, 1, 1])
fn g5c_mix(r: []global f64, x: []const global f32) {
    let i = @global_id_x()
    r[i] = ((x[i] * 3.0f32) as f64) + 0.5f64
}
fn main() -> i32 { return 0i32 }
EOF
    "$FICSHC" -O2 -I "$ROOT" "$WORK/rw.fsc" -o "$WORK/rw" 2> "$WORK/rw.err" || fail "build rw: $(head -n 3 "$WORK/rw.err")"
    for c in O2 O2f; do
        fl="-O2"
        [ "$c" = O2f ] && fl="-O2 --fast-math"
        mkdir -p "$WORK/spv_$c"
        for s in fc mix; do
            # shellcheck disable=SC2086
            "$FICSHC" $fl -I "$ROOT" --gpu=vulkan:1.2,vulkan:1.3,vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$WORK/spv_$c" \
                "$WORK/$s.fsc" 2> "$WORK/spv_$c/err.txt" || fail "$c: --gpu-emit-only $s.fsc: $(head -n 3 "$WORK/spv_$c/err.txt")"
        done
    done
    python3 -I - "$WORK" << 'PY' || fail "float-controls module rewrite"
import os, re, struct, subprocess, sys
work = sys.argv[1]
W = {"16": 1, "32": 2, "64": 4}
bad, n = [], 0
for c in ("O2", "O2f"):
    for k, used in (("g5c_f32", 2), ("g5c_f64", 4), ("g5c_int", 0), ("g5c_mix", 6)):
        for v in ("12", "13", "14"):
            path = f"{work}/spv_{c}/{k}.vk{v}.spv"
            code = open(path, "rb").read()
            fast = c == "O2f"
            want_rte = used if v in ("12", "13") and not fast else 0
            want_sz = used if v in ("12", "13") and not fast else 0
            want_fmd = used if v == "14" and not fast else 0
            for dn_keep in (7, 0):
                for sz_keep in (7, 2, 4, 0):
                    what = f"{c} {k} vk{v} device keeps dn={dn_keep} sz={sz_keep}"
                    r = subprocess.run([f"{work}/rw"], input=struct.pack("<II", dn_keep, sz_keep) + code, capture_output=True)
                    if r.returncode != 0:
                        bad.append(f"{what}: rw exited {r.returncode}"); continue
                    rte, dn, sz, fmd = struct.unpack_from("<4I", r.stdout, 0)
                    if (rte, dn, sz, fmd) != (want_rte, used, want_sz, want_fmd):
                        bad.append(f"{what}: asks rte/dn/sz/fmd {(rte, dn, sz, fmd)}, want {(want_rte, used, want_sz, want_fmd)}")
                    out = f"{work}/o.spv"
                    open(out, "wb").write(r.stdout[16:])
                    val = subprocess.run(["spirv-val", "--target-env", "vulkan1." + v[1], out], capture_output=True, text=True)
                    if val.returncode != 0:
                        bad.append(f"{what}: spirv-val: {(val.stdout + val.stderr).strip()[:300]}"); continue
                    dis = subprocess.run(["spirv-dis", "--raw-id", out], capture_output=True, text=True).stdout
                    fw = {m[0]: W.get(m[1], 0) for m in re.findall(r"(%\d+) = OpTypeFloat (\d+)", dis)}
                    cv = {m[0]: int(m[1]) for m in re.findall(r"(%\d+) = OpConstant %\d+ (\d+)\s*$", dis, re.M)}
                    got = {"dn": 0, "sz": 0, "rte": 0}
                    for mode, w in re.findall(r"OpExecutionMode %\d+ (DenormPreserve|SignedZeroInfNanPreserve|RoundingModeRTE) (\d+)", dis):
                        got[{"DenormPreserve": "dn", "SignedZeroInfNanPreserve": "sz", "RoundingModeRTE": "rte"}[mode]] |= W[w]
                    fmd_fl = {}
                    for t, f in re.findall(r"OpExecutionModeId %\d+ FPFastMathDefault (%\d+) (%\d+)", dis):
                        fmd_fl[fw.get(t, 0)] = cv.get(f, -1)
                    want = {"dn": used & dn_keep, "sz": want_sz & sz_keep, "rte": want_rte}
                    if got != want:
                        bad.append(f"{what}: modes {got}, want {want}")
                    want_fl = {w: (0 if (w & sz_keep) else 7) for w in (2, 4) if want_fmd & w}
                    if fmd_fl != want_fl:
                        bad.append(f"{what}: FPFastMathDefault flags by width {fmd_fl}, want {want_fl}")
                    caps = set(re.findall(r"OpCapability (\w+)", dis))
                    if ("DenormPreserve" in caps) != (want["dn"] != 0):
                        bad.append(f"{what}: capability DenormPreserve declared = {'DenormPreserve' in caps}")
                    if ("SignedZeroInfNanPreserve" in caps) != (want["sz"] != 0):
                        bad.append(f"{what}: capability SignedZeroInfNanPreserve declared = {'SignedZeroInfNanPreserve' in caps}")
                    if ("RoundingModeRTE" in caps) != (want_rte != 0):
                        bad.append(f"{what}: capability RoundingModeRTE declared = {'RoundingModeRTE' in caps}")
                    n += 1
for b in bad[:16]:
    print("  " + b, file=sys.stderr)
if bad:
    sys.exit(1)
print(f"  ok: {n} modules as the runtime creates them for devices keeping dn in {{all, none}} x sz in {{all, f32, f64, none}} "
      "(Vulkan 1.2-1.4, -O2 and -O2 --fast-math): spirv-val passes; exactly the kept DenormPreserve / SignedZeroInfNanPreserve "
      "modes and their capabilities; FPFastMathDefault flags NotNaN|NotInf|NSZ only for widths not kept")
PY
fi

# widths_txt <"f32" | "f64" | "f32 f64">: the note's wording
widths_txt() {
    case "$1" in "f32 f64") echo "f32 or f64" ;; *) echo "$1" ;; esac
}
# run_one <backend> <cfg> <vk> <hide|none>
run_one() {
    local be="$1" c="$2" v="$3" hide="$4" what out rc sz_h="" rte_h="" w nnote nrej k kw
    what="$c $be Vulkan $v hide=$hide"
    out="$WORK/${be}_${c}_${v}_${hide//,/_}"
    for w in ${hide//,/ }; do
        case "$w" in sz32) sz_h="$sz_h f32" ;; sz64) sz_h="$sz_h f64" ;; rte32) rte_h="$rte_h f32" ;; rte64) rte_h="$rte_h f64" ;; esac
    done
    sz_h="${sz_h# }"; rte_h="${rte_h# }"
    set +e
    if [ "$hide" = none ]; then
        FICSH_GPU_BACKEND=$be FICSH_GPU_VK_VERSION=$v FICSH_GPU_VK_VALIDATE=1 FICSH_GPU_DEBUG=1 timeout 60 \
            "$WORK/fc_$c" < "$WORK/in.bin" > "$out.out" 2> "$out.err"
    else
        env $GPU_VK_HIDE_ENV FICSH_TEST_VK_HIDE=$hide FICSH_TEST_VK_HIDE_LOG=1 FICSH_GPU_BACKEND=$be \
            FICSH_GPU_VK_VERSION=$v FICSH_GPU_VK_VALIDATE=1 FICSH_GPU_DEBUG=1 timeout 60 \
            "$WORK/fc_$c" < "$WORK/in.bin" > "$out.out" 2> "$out.err"
    fi
    rc=$?
    set -e
    gpu_vk_val_clean "$what" "$out.out" "$out.err" || exit 1
    [ "$rc" = 0 ] || fail "$what: exited $rc: $(head -c 600 "$out.err")"
    if [ "$hide" != none ]; then
        grep -qE '^\[vk-hide\] VkPhysicalDevice(FloatControlsProperties|Vulkan12Properties)' "$out.err" ||
            fail "$what: the test layer did not see a float-controls query (not loaded?): $(head -c 400 "$out.err")"
    fi
    # what the runtime saw: the hidden widths are gone from its debug line
    local fcl
    fcl="$(sed -n 's/^\[ficsh-gpu vulkan\] signed zeros, infinities and NaNs preserved in kernels: //p' "$out.err")"
    [ -n "$fcl" ] || fail "$what: no float-controls debug line: $(head -c 600 "$out.err")"
    for w in $sz_h; do case "${fcl%%;*}" in *"$w"*) fail "$what: $w still preserved: $fcl" ;; esac; done
    for w in $rte_h; do case "${fcl#*;}" in *"$w"*) fail "$what: $w still rounds to nearest even: $fcl" ;; esac; done
    # which modes the modules ask for: 1.2 without --fast-math SZ + RTE, 1.4 without --fast-math FPFastMathDefault
    local asks_sz=0 asks_rte=0
    if [ "$c" != O2f ]; then
        case "$v" in 1.2 | 1.3) asks_sz=1; asks_rte=1 ;; 1.4) asks_sz=1 ;; esac
    fi
    # signed zeros, infinities and NaNs are checked where the kernel asks to preserve them
    local sp32=$asks_sz sp64=$asks_sz
    local st
    st="$(python3 -I - "$out.out" << 'PY'
import struct, sys
d = open(sys.argv[1], "rb").read()
print(" ".join(str(x) for x in struct.unpack_from("<3I", d, 0)) if len(d) >= 12 else "short")
PY
)"
    set -- $st
    [ "$#" = 3 ] || fail "$what: no launch status: $st"
    [ "$3" = 0 ] || fail "$what: the integer-only kernel did not run (status $3)"
    # RoundingModeRTE refused
    for k in 32 64; do
        local s want_rej=0
        [ "$k" = 32 ] && s="$1" || s="$2"
        case " $rte_h " in *" f$k "*) [ "$asks_rte" = 1 ] && want_rej=1 ;; esac
        nrej="$(grep -c "@gpu_launch rejected: kernel 'g5c_f$k' " "$out.err" || true)"
        if [ "$want_rej" = 1 ]; then
            [ "$s" = 4 ] || fail "$what: g5c_f$k ran (status $s) without round to nearest even in f$k"
            [ "$nrej" = 1 ] || fail "$what: g5c_f$k: want one rejection line over two launches, got $nrej"
            grep -q "@gpu_launch rejected: kernel 'g5c_f$k' requires capability rounding_mode_rte_f$k not supported by this Vulkan device (api=1\.[0-9]); returning GPU_ERR_UNSUPPORTED$" "$out.err" ||
                fail "$what: g5c_f$k rejection line: $(grep "kernel 'g5c_f$k'" "$out.err" | head -n 1)"
        else
            [ "$s" = 0 ] || fail "$what: g5c_f$k did not run (status $s): $(grep "g5c_f$k" "$out.err" | head -n 2)"
            [ "$nrej" = 0 ] || fail "$what: g5c_f$k ran but has a rejection line"
        fi
    done
    # SignedZeroInfNanPreserve dropped: one note naming exactly the hidden widths the kernels that ran ask for
    local noted=""
    if [ "$asks_sz" = 1 ]; then
        for w in $sz_h; do
            case "$w" in f32) [ "$1" = 0 ] && noted="$noted f32" && sp32=0 ;; f64) [ "$2" = 0 ] && noted="$noted f64" && sp64=0 ;; esac
        done
    fi
    noted="${noted# }"
    nnote="$(grep -c "^\[ficsh-gpu\] note: Vulkan device '.*' cannot preserve signed zeros, infinities and NaNs in .* kernel arithmetic; kernel 'g5c_f[0-9]*' and later ones run with the device's own handling of them, which may ignore the sign of zero and assume no infinities or NaNs$" "$out.err" || true)"
    if [ -n "$noted" ]; then
        [ "$nnote" = 1 ] || fail "$what: want one signed-zero note, got $nnote: $(grep note "$out.err" | head -n 3)"
        kw="$(widths_txt "$sz_h")"
        grep -q "cannot preserve signed zeros, infinities and NaNs in $kw kernel arithmetic" "$out.err" ||
            fail "$what: the note does not name exactly $kw: $(grep 'cannot preserve' "$out.err")"
    else
        [ "$nnote" = 0 ] || fail "$what: a signed-zero note, but no kernel dropped SignedZeroInfNanPreserve: $(grep note "$out.err" | head -n 2)"
    fi
    python3 -I - "$ROOT/tests/gpu" "$out.out" "$sp32" "$sp64" "$what" << 'PY' || fail "$what: results differ"
import sys
sys.path.insert(0, sys.argv[1])
import g5c_fc_lib as L
bad = L.check(L.parse(open(sys.argv[2], "rb").read()), sys.argv[3] == "1", sys.argv[4] == "1")
for b in bad[:12]:
    print(f"  {sys.argv[5]}: {b}", file=sys.stderr)
sys.exit(1 if bad else 0)
PY
}

vk_live() { # vk_live <backend>
    local be="$1" c v hide n=0
    gpu_vk_hide_layer "$WORK/layer" || exit 1
    for c in O2 O2f; do
        local fl="-O2"
        [ "$c" = O2f ] && fl="-O2 --fast-math"
        # shellcheck disable=SC2086
        [ -x "$WORK/fc_$c" ] || "$FICSHC" $fl -I "$ROOT" --gpu=vulkan:1.1,vulkan:1.2,vulkan:1.4 "$WORK/fc.fsc" \
            -o "$WORK/fc_$c" 2> "$WORK/fc_$c.err" || fail "build fc_$c: $(head -n 3 "$WORK/fc_$c.err")"
        for v in 1.2 1.4; do
            for hide in none sz32 sz64 sz32,sz64 rte32 rte64 rte32,rte64; do
                run_one "$be" "$c" "$v" "$hide"
                n=$((n + 1))
            done
        done
        run_one "$be" "$c" 1.1 sz32,sz64,rte32,rte64
        n=$((n + 1))
    done
    echo "  ok: live $be: Vulkan 1.2/1.4 with nothing, sz32, sz64, both, rte32, rte64 or both hidden and 1.1 with all hidden ($n runs, -O2 and -O2 --fast-math; validation layer on, no message): RoundingModeRTE refused, SignedZeroInfNanPreserve dropped with one note, results exact"
}
if gpu_has vulkan "G5c live float controls (hardware Vulkan)" validate; then
    vk_live vulkan
fi
if gpu_has lavapipe "G5c live float controls (lavapipe)" validate; then
    vk_live lavapipe
fi

gpu_summary
echo "PASS: test_g5c_vk_float_controls.sh (G5c Part C)"
