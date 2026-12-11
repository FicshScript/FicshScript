#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G5b Part B: f32, f64 and f16 subnormals on Vulkan.
#
# Without an OpExecutionMode DenormPreserve the denormal handling of a Vulkan shader is up to the implementation; RADV
# flushes f32 subnormals (inputs and results) to zero, so the same kernel gave different f32 results on Vulkan than on
# AMD, NVIDIA and the hosts, which keep them (G5). Every module now asks for DenormPreserve on each float width it
# declares (capability DenormPreserve, plus SPV_KHR_float_controls before SPIR-V 1.4), also with --fast-math. The
# runtime reads shaderDenormPreserveFloat16/32/64 (VK_KHR_shader_float_controls on Vulkan 1.0/1.1, core from 1.2) and
# drops a width the device cannot keep from the module, printing one note per device, so no device refuses a kernel.
#
#   1. The exact reference (tests/gpu/g5b_denorm_lib.py: rational arithmetic rounded once) agrees with host IEEE.
#   2. g5b_dn (f32/f64 add, sub, mul, conversions and compares on subnormals) and g5b_h16 (f32 <-> f16 conversions)
#      compile for Vulkan 1.0-1.4 at -O0, -O2 and -O2 --fast-math and pass spirv-val; each module asks DenormPreserve
#      for exactly the float widths it declares, declares SPV_KHR_float_controls only on 1.0/1.1, and an integer-only
#      kernel asks for nothing.
#   3. Live hardware Vulkan and lavapipe on 1.0-1.4 (-O0, -O2, -O2 --fast-math) with the validation layer (no message
#      on either stream): where the device keeps the widths the kernels use (FICSH_GPU_DEBUG "subnormals kept in
#      kernels"), every result is exact and no note is printed; where it cannot (lavapipe keeps none), the runtime
#      prints the note once, the kernels still run, and every result is the exact one or the one a device that flushes
#      subnormals gives.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

# 1. reference, sources and live input
python3 -I - "$ROOT/tests/gpu" "$WORK" << 'PY' || fail "g5b_denorm_lib self check"
import sys
sys.path.insert(0, sys.argv[1])
import g5b_denorm_lib as L
w = sys.argv[2]
L.self_check()
assert L.count_subnormal_results() >= 200, L.count_subnormal_results()
open(f"{w}/dn.fsc", "w").write(L.program(live=False))
open(f"{w}/dn_live.fsc", "w").write(L.program(live=True))
open(f"{w}/in.bin", "wb").write(L.live_input())
PY
cat > "$WORK/int.fsc" << 'EOF'
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn g5b_int(o: []global u32, a: []const global u32) {
    let i = @global_id_x()
    o[i] = a[i] * 3u32 + (i ^ 5u32)
}

fn main() -> i32 { return 0i32 }
EOF
echo "  ok: exact reference agrees with host IEEE arithmetic"

# 2. offline: DenormPreserve per declared width, the capability, SPV_KHR_float_controls before SPIR-V 1.4
VKS="1.0 1.1 1.2 1.3 1.4"
gpus="$(for v in $VKS; do printf 'vulkan:%s,' "$v"; done)"
CFGS="O0 O2 O2f"
cflags() { case "$1" in O0) echo "-O0" ;; O2) echo "-O2" ;; O2f) echo "-O2 --fast-math" ;; esac; }
for c in $CFGS; do
    d="$WORK/spv_$c"
    mkdir -p "$d"
    # shellcheck disable=SC2046
    "$FICSHC" $(cflags "$c") -I "$ROOT" --gpu="${gpus%,}" --gpu-emit-only --gpu-emit-dir="$d" "$WORK/dn.fsc" 2> "$d/err.txt" ||
        fail "$c: g5b_dn/g5b_h16 did not compile for Vulkan 1.0-1.4: $(head -n 3 "$d/err.txt")"
    # shellcheck disable=SC2046
    "$FICSHC" $(cflags "$c") -I "$ROOT" --gpu="${gpus%,}" --gpu-emit-only --gpu-emit-dir="$d" "$WORK/int.fsc" 2> "$d/err_int.txt" ||
        fail "$c: g5b_int did not compile for Vulkan 1.0-1.4: $(head -n 3 "$d/err_int.txt")"
done
if gpu_tool spirv "G5b spirv-val of DenormPreserve"; then
    modes() { # modes <spvasm>: the DenormPreserve widths, sorted, space separated
        { grep -oE 'OpExecutionMode %[A-Za-z0-9_]+ DenormPreserve [0-9]+' "$1" || true; } | awk '{print $4}' | sort -n |
            tr '\n' ' ' | sed 's/ $//'
    }
    for c in $CFGS; do
        d="$WORK/spv_$c"
        for v in $VKS; do
            for k in g5b_dn g5b_h16 g5b_int; do
                s="$d/$k.vk${v/./}.spv"
                [ -f "$s" ] || fail "$c: no Vulkan $v module for $k ($(ls "$d" | tr '\n' ' '))"
                spirv-val --target-env "vulkan$v" "$s" > "$d/val.txt" 2>&1 ||
                    fail "$c vulkan:$v $k: spirv-val: $(head -n 3 "$d/val.txt")"
                a="$d/$k.vk${v/./}.spvasm"
                spirv-dis "$s" > "$a" 2>&1 || fail "$c vulkan:$v $k: spirv-dis"
                case "$k:$v" in
                    g5b_dn:*) want="32 64" ;;
                    g5b_h16:1.0 | g5b_h16:1.1) want="32" ;;  # PackHalf2x16 / UnpackHalf2x16: no f16 type
                    g5b_h16:*) want="16 32" ;;
                    g5b_int:*) want="" ;;
                esac
                got="$(modes "$a")"
                [ "$got" = "$want" ] || fail "$c vulkan:$v $k: DenormPreserve widths '$got', expected '$want'"
                ncap=0; next=0
                grep -q 'OpCapability DenormPreserve$' "$a" && ncap=1
                grep -q 'OpExtension "SPV_KHR_float_controls"$' "$a" && next=1
                if [ -z "$want" ]; then
                    [ "$ncap$next" = 00 ] || fail "$c vulkan:$v $k: no float type, but capability/extension = $ncap/$next"
                else
                    [ "$ncap" = 1 ] || fail "$c vulkan:$v $k: DenormPreserve without its capability"
                    case "$v" in 1.0 | 1.1) [ "$next" = 1 ] ;; *) [ "$next" = 0 ] ;; esac ||
                        fail "$c vulkan:$v $k: SPV_KHR_float_controls declared = $next (needed before SPIR-V 1.4 only)"
                fi
            done
        done
    done
    echo "  ok: spirv-val for Vulkan 1.0-1.4 (-O0/-O2/-O2 --fast-math); DenormPreserve for each declared float width, SPV_KHR_float_controls on 1.0/1.1, none for an integer-only kernel"
fi

# 3. live, validation layer on: exact where the device keeps the widths, else the note and a flushing device's results
vk_live() { # vk_live <backend> <validate 0|1>
    local be="$1" val="$2" c v out rc kept need notes nnote exact_runs=0 flush_runs=0 flushed=""
    for c in $CFGS; do
        # shellcheck disable=SC2046
        [ -x "$WORK/dn_$c" ] || "$FICSHC" $(cflags "$c") -I "$ROOT" --gpu="${gpus%,}" "$WORK/dn_live.fsc" -o "$WORK/dn_$c" ||
            fail "build dn_$c"
        for v in $VKS; do
            [ "$c" = O2f ] && [ "$v" != 1.0 ] && [ "$v" != 1.2 ] && [ "$v" != 1.4 ] && continue
            out="$WORK/${be}_${c}_$v"
            set +e
            FICSH_GPU_BACKEND=$be FICSH_GPU_VK_VERSION=$v FICSH_GPU_VK_VALIDATE=$val FICSH_GPU_DEBUG=1 timeout 120 \
                "$WORK/dn_$c" < "$WORK/in.bin" > "$out.out" 2> "$out.err"
            rc=$?
            set -e
            gpu_vk_val_clean "$c $be Vulkan $v" "$out.out" "$out.err" || exit 1
            [ "$rc" = 0 ] || fail "$c $be Vulkan $v: exited $rc: $(head -c 600 "$out.err")"
            kept="$(sed -n 's/^\[ficsh-gpu vulkan\] subnormals kept in kernels: //p' "$out.err")"
            [ -n "$kept" ] || fail "$c $be Vulkan $v: no 'subnormals kept in kernels' debug line: $(head -c 600 "$out.err")"
            case "$v" in 1.0 | 1.1) need="f32 f64"; checkh=0 ;; *) need="f16 f32 f64"; checkh=1 ;; esac
            local missing=""
            for w in $need; do case ", $kept, " in *", $w, "*) ;; *) missing="$missing $w" ;; esac; done
            nnote="$(grep -c "^\[ficsh-gpu\] note: Vulkan device '.*' cannot keep .* subnormals in kernels; kernel 'g5b_dn' and later ones run with the device's own subnormal handling, which may flush them to zero$" "$out.err" || true)"
            if [ -z "$missing" ]; then
                [ "$nnote" = 0 ] || fail "$c $be Vulkan $v: keeps $kept, but printed the note: $(grep 'note' "$out.err" | head -n 2)"
                python3 -I - "$ROOT/tests/gpu" "$out.out" "$checkh" "$c $be Vulkan $v" << 'PY' || fail "$c $be Vulkan $v: subnormal results are not exact"
import sys
sys.path.insert(0, sys.argv[1])
import g5b_denorm_lib as L
bad = L.mismatches(L.parse_live_output(open(sys.argv[2], "rb").read()), check_h=sys.argv[3] == "1")
for b in bad[:12]:
    print(f"  {sys.argv[4]}: {b}", file=sys.stderr)
sys.exit(1 if bad else 0)
PY
                exact_runs=$((exact_runs + 1))
            else
                [ "$nnote" = 1 ] || fail "$c $be Vulkan $v: keeps '$kept' (not$missing) but printed the note $nnote times: $(head -c 600 "$out.err")"
                for w in $missing; do
                    grep -q "^\[ficsh-gpu\] note: .*cannot keep .*$w" "$out.err" || fail "$c $be Vulkan $v: the note does not name $w"
                done
                n="$(python3 -I - "$ROOT/tests/gpu" "$out.out" "$checkh" "$c $be Vulkan $v" << 'PY'
import sys
sys.path.insert(0, sys.argv[1])
import g5b_denorm_lib as L
out = L.parse_live_output(open(sys.argv[2], "rb").read())
bad = L.mismatches(out, check_h=sys.argv[3] == "1", allow_flush=True)
for b in bad[:12]:
    print(f"  {sys.argv[4]}: {b}", file=sys.stderr)
print(L.count_flushed(out))
sys.exit(1 if bad else 0)
PY
)" || fail "$c $be Vulkan $v: results that neither keep nor flush subnormals"
                flushed="$n"
                flush_runs=$((flush_runs + 1))
            fi
        done
    done
    local vtxt="without the validation layer"
    [ "$val" = 1 ] && vtxt="validation layer on, no message on stdout or stderr"
    [ "$exact_runs" -gt 0 ] && echo "  ok: live $be: f32/f64 subnormal arithmetic exact on Vulkan 1.0-1.4, f16 conversions on 1.2+ ($exact_runs runs, -O0/-O2/-O2 --fast-math; $vtxt)"
    [ "$flush_runs" -gt 0 ] && echo "  ok: live $be: subnormals kept: $kept; one note, kernels run, results exact or flushed ($flushed of them flushed) on Vulkan 1.0-1.4 ($flush_runs runs; $vtxt)"
    return 0
}
if gpu_has vulkan "G5b live subnormals (hardware Vulkan)"; then
    VAL=0
    gpu_has vulkan "G5b Vulkan validation layer" validate && VAL=1
    vk_live vulkan "$VAL"
fi
if gpu_has lavapipe "G5b live subnormals (lavapipe)"; then
    VAL=0
    gpu_has lavapipe "G5b Vulkan validation layer (lavapipe)" validate && VAL=1
    vk_live lavapipe "$VAL"
fi

gpu_summary
echo "PASS: test_g5b_vk_denorm.sh (G5b Part B)"
