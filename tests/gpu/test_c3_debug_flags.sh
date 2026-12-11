#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Tests for C3: --debug-gpu=asm, verify, no-assume, .s output in --gpu-emit-dir,
# --memory=full verify, and table completeness. Runs completely offline (oracles optional).

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC")" && pwd)/$(basename "$FICSHC")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

SAXPY="$WORK/saxpy.fsc"
cat > "$SAXPY" << 'EOF'
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn saxpy(y: []global f32, x: []const global f32, a: f32, n: u32) {
    let i = @global_id_x()
    if i < n {
        y[i] = a * x[i] + y[i]
    }
}

fn main() -> i64 { return 0 }
EOF

EXPECT_FSC="$WORK/expect.fsc"
cat > "$EXPECT_FSC" << 'EOF'
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn kexp(y: []global u32, n: u32) {
    let i = @global_id_x()
    if @expect(i < n, true) {
        y[i] = i * 2u32
    }
}

fn main() -> i64 { return 0 }
EOF

HOST_ONLY="$WORK/host_only.fsc"
cat > "$HOST_ONLY" << 'EOF'
fn main() -> i64 { return 42 }
EOF

# 1. Table completeness (SPV_OP_* vs spv_asm_op_info)
python3 -I "$ROOT/tools/gen_spv_asm_tab.py" --check \
    --defs "$ROOT/compiler/spirv/spv_defs.fsc" \
    --asm "$ROOT/compiler/spirv/spv_asm.fsc"
echo "  ok: spv_asm_op_info covers all SPV_OP_* constants"

# 2. AMD listing cross-check across CDNA, RDNA, and generic targets
AMD_OD=""
if [ "${GPU_TOOL_LLVM:-0}" = "1" ] && [ -n "${LLVM_OBJDUMP:-}" ]; then
    AMD_OD="$LLVM_OBJDUMP"
fi
AMD_DIR="$WORK/amd"
mkdir -p "$AMD_DIR"
AMD_TGTS="amd:gfx908,amd:gfx90a,amd:gfx942,amd:gfx950,amd:gfx1030,amd:gfx1101,amd:gfx1201,amd:gfx10-1-generic,amd:gfx11-generic,amd:gfx12-generic"
for src in "$SAXPY" "$ROOT/tests/gpu/p1a4_triple_oracle.fsc" "$ROOT/tests/gpu/p1b_scan_hist.fsc" "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc" "$ROOT/tests/gpu/p2c_opt_suite.fsc"; do
    b="$(basename "$src" .fsc)"
    d="$AMD_DIR/$b"
    mkdir -p "$d"
    "$FICSHC" -O2 --gpu="$AMD_TGTS" --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$src" 2> "$d/asm.txt"
    if grep -qE "Op#|<unknown>" "$d/asm.txt"; then
        echo "FAIL: unknown op in AMD listing for $b" >&2
        exit 1
    fi
    python3 -I "$ROOT/tests/tools/gpu_asm_xcheck.py" amd --listing "$d/asm.txt" ${AMD_OD:+--objdump "$AMD_OD"} "$d"/*.hsaco
done
echo "  ok: AMD --debug-gpu=asm listing cross-check passed across 10 targets (${AMD_OD:-elf-.text})"

# 3. NVIDIA listing cross-check across sm_61..sm_120
NV_DIR="$WORK/nv"
NV_TGTS="nvidia:sm_61,nvidia:sm_70,nvidia:sm_75,nvidia:sm_80,nvidia:sm_89,nvidia:sm_90,nvidia:sm_100,nvidia:sm_120"
for src in "$SAXPY" "$ROOT/tests/gpu/p1a4_triple_oracle.fsc" "$ROOT/tests/gpu/p1b_scan_hist.fsc" "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc" "$ROOT/tests/gpu/p2c_opt_suite.fsc"; do
    b="$(basename "$src" .fsc)"
    d="$NV_DIR/$b"
    mkdir -p "$d"
    "$FICSHC" -O2 --gpu="$NV_TGTS" --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$src" 2> "$d/asm.txt"
    if grep -qE "Op#|<unknown>" "$d/asm.txt"; then
        echo "FAIL: unknown op in NVIDIA listing for $b" >&2
        exit 1
    fi
    python3 -I "$ROOT/tests/tools/gpu_asm_xcheck.py" nv --root "$ROOT" --listing "$d/asm.txt" "$d"/*.cubin
done
echo "  ok: NVIDIA --debug-gpu=asm listing cross-check passed across 8 SM targets"

# 4. SPIR-V listing cross-check for vulkan 1.0, 1.2, 1.4
SPV_DIS=""
if [ "${GPU_TOOL_SPIRV:-0}" = "1" ] && command -v spirv-dis >/dev/null 2>&1; then
    SPV_DIS="$(command -v spirv-dis)"
fi
SPV_DIR="$WORK/spv"
for src in "$SAXPY" "$ROOT/tests/gpu/p2b_vk10_base.fsc" "$ROOT/tests/gpu/p1b_sgemm_tiled.fsc" "$ROOT/tests/gpu/p2c_opt_suite.fsc"; do
    b="$(basename "$src" .fsc)"
    d="$SPV_DIR/$b"
    mkdir -p "$d"
    "$FICSHC" -O2 --gpu=vulkan:1.0,vulkan:1.2,vulkan:1.4 --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$src" 2> "$d/asm.txt"
    if grep -qE "Op#|<unknown>" "$d/asm.txt"; then
        echo "FAIL: unknown op in SPIR-V listing for $b" >&2
        exit 1
    fi
    python3 -I "$ROOT/tests/tools/gpu_asm_xcheck.py" spv --listing "$d/asm.txt" ${SPV_DIS:+--spirv-dis "$SPV_DIS"} "$d"/*.spv
done
mkdir -p "$SPV_DIR/p1a4_triple_oracle"
"$FICSHC" -O2 --gpu=vulkan:1.2,vulkan:1.4 --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$SPV_DIR/p1a4_triple_oracle" "$ROOT/tests/gpu/p1a4_triple_oracle.fsc" 2> "$SPV_DIR/p1a4_triple_oracle/asm.txt"
if grep -qE "Op#|<unknown>" "$SPV_DIR/p1a4_triple_oracle/asm.txt"; then
    echo "FAIL: unknown op in SPIR-V listing for p1a4_triple_oracle" >&2
    exit 1
fi
python3 -I "$ROOT/tests/tools/gpu_asm_xcheck.py" spv --listing "$SPV_DIR/p1a4_triple_oracle/asm.txt" ${SPV_DIS:+--spirv-dis "$SPV_DIS"} "$SPV_DIR/p1a4_triple_oracle"/*.spv
mkdir -p "$SPV_DIR/p2b_vk_caps"
"$FICSHC" -O2 --gpu=vulkan:1.4 --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$SPV_DIR/p2b_vk_caps" "$ROOT/tests/gpu/p2b_vk_caps.fsc" 2> "$SPV_DIR/p2b_vk_caps/asm.txt"
if grep -qE "Op#|<unknown>" "$SPV_DIR/p2b_vk_caps/asm.txt"; then
    echo "FAIL: unknown op in SPIR-V listing for p2b_vk_caps" >&2
    exit 1
fi
python3 -I "$ROOT/tests/tools/gpu_asm_xcheck.py" spv --listing "$SPV_DIR/p2b_vk_caps/asm.txt" ${SPV_DIS:+--spirv-dis "$SPV_DIS"} "$SPV_DIR/p2b_vk_caps"/*.spv
echo "  ok: SPIR-V --debug-gpu=asm listing cross-check passed (${SPV_DIS:-word-walk})"

# 5. PTX listing equals emitted .ptx
PTX_DIR="$WORK/ptx"
mkdir -p "$PTX_DIR"
"$FICSHC" -O2 --gpu=nvidia-ptx:sm_89 --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$PTX_DIR" "$SAXPY" 2> "$PTX_DIR/asm.txt"
sed -n '/^\/\/ FicshScript PTX/,$p' "$PTX_DIR/asm.txt" > "$PTX_DIR/stripped.ptx"
cmp "$PTX_DIR/stripped.ptx" "$PTX_DIR/saxpy.ptx"
echo "  ok: PTX listing matches emitted .ptx"

# 6. .s files written to --gpu-emit-dir for AMD, NVIDIA, SPIR-V, and PTX
S_DIR="$WORK/s_out"
mkdir -p "$S_DIR"
"$FICSHC" -O2 --gpu=amd:gfx1101,nvidia:sm_89,nvidia-ptx:sm_89,vulkan:1.4 --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$S_DIR" "$SAXPY" 2> "$S_DIR/stderr.txt"
for sfile in "$S_DIR/saxpy.amd-gfx1101.s" "$S_DIR/saxpy.nvidia-sm_89.s" "$S_DIR/saxpy.vulkan-1.4.s" "$S_DIR/saxpy.nvidia-ptx-sm_89.s"; do
    test -s "$sfile" || { echo "FAIL: missing or empty $sfile" >&2; exit 1; }
done
grep -q "=== GPU ASM: saxpy \[amd gfx1101\]" "$S_DIR/saxpy.amd-gfx1101.s"
grep -q "=== GPU ASM: saxpy \[nvidia sm_89\]" "$S_DIR/saxpy.nvidia-sm_89.s"
grep -q "=== GPU ASM: saxpy \[vulkan 1.4\]" "$S_DIR/saxpy.vulkan-1.4.s"
grep -q "=== GPU ASM: \[nvidia-ptx sm_89\]" "$S_DIR/saxpy.nvidia-ptx-sm_89.s"
echo "  ok: .s listing files written to --gpu-emit-dir for all 4 backends"

# 7. Byte identity with/without --debug-gpu=asm,verify,report,ir at -O0 and -O2 (the reference side runs the compiler
# itself: FICSHC adds --debug-gpu=verify to NVIDIA compiles, gpu_nv_verify_install in gpu_env.sh)
FC_PLAIN="${FICSHC_REAL:-$FICSHC}"
for opt in -O0 -O2; do
    D_REF="$WORK/cmp_ref_$opt"
    D_DBG="$WORK/cmp_dbg_$opt"
    mkdir -p "$D_REF" "$D_DBG"
    "$FC_PLAIN" "$opt" --gpu=amd:gfx1101,nvidia:sm_89,nvidia-ptx:sm_89,vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$D_REF" "$SAXPY"
    "$FICSHC" "$opt" --gpu=amd:gfx1101,nvidia:sm_89,nvidia-ptx:sm_89,vulkan:1.4 --debug-gpu=asm,verify,report,ir --gpu-emit-only --gpu-emit-dir="$D_DBG" "$SAXPY" 2>/dev/null
    for f in "$D_REF"/*.hsaco "$D_REF"/*.cubin "$D_REF"/*.ptx "$D_REF"/*.spv; do
        bn="$(basename "$f")"
        cmp "$f" "$D_DBG/$bn"
    done
    "$FC_PLAIN" "$opt" --gpu=amd:gfx1101,nvidia:sm_89,vulkan:1.4 "$SAXPY" -o "$D_REF/bin"
    "$FICSHC" "$opt" --gpu=amd:gfx1101,nvidia:sm_89,vulkan:1.4 --debug-gpu=asm,verify,report,ir "$SAXPY" -o "$D_DBG/bin" 2>/dev/null
    cmp "$D_REF/bin" "$D_DBG/bin"
done
echo "  ok: byte identity preserved across -O0 and -O2 with --debug-gpu=asm,verify,report,ir"

# 8. --check --debug-gpu=asm and host-only program
"$FICSHC" --check --debug-gpu=asm "$SAXPY" 2> "$WORK/chk_asm.err"
grep -q "check generates none" "$WORK/chk_asm.err"
"$FICSHC" --debug-gpu=asm "$HOST_ONLY" -o "$WORK/host_only_bin" 2> "$WORK/host_asm.err"
test ! -s "$WORK/host_asm.err"
echo "  ok: --check --debug-gpu=asm note and empty host-only output"

# 9. verify positive and --memory=full silent verify
"$FICSHC" -O2 --gpu=amd:gfx1101,nvidia:sm_89,vulkan:1.4 --debug-gpu=verify "$SAXPY" -o "$WORK/v_ok" 2> "$WORK/v_ok.err"
grep -q "\[gpu-verify\] fn saxpy: GPU IR ok" "$WORK/v_ok.err"
grep -q "\[gpu-verify\] fn saxpy amd:gfx1101: MIR ok" "$WORK/v_ok.err"
grep -q "\[gpu-verify\] fn saxpy nvidia:sm_89: MIR ok" "$WORK/v_ok.err"
"$FICSHC" -O2 --memory=full --gpu=vulkan:1.4 "$SAXPY" -o "$WORK/v_full_ok" 2> "$WORK/v_full_ok.err"
if grep -q "\[gpu-verify\]" "$WORK/v_full_ok.err"; then
    echo "FAIL: --memory=full should verify silently without --debug-gpu=verify" >&2
    exit 1
fi
echo "  ok: --debug-gpu=verify prints ok lines and --memory=full verifies silently"

# 10. verify negative via fault injection (remove gpu_structurize_fn(fi))
FI_DIR="$WORK/fi_verify"
mkdir -p "$FI_DIR"
cp -r "$ROOT/compiler" "$FI_DIR/compiler"
python3 - "$FI_DIR/compiler/gpu_opt/driver.fsc" << 'PY'
import sys
p = sys.argv[1]
s = open(p).read()
assert s.count("gpu_structurize_fn(fi)") == 1
open(p, "w").write(s.replace("gpu_structurize_fn(fi)", "// injected: skipped gpu_structurize_fn(fi)"))
PY
( cd "$FI_DIR" && "$FICSHC" -O2 --target=x86_64-linux --cpu=baseline --memory=fast compiler/ficshc.fsc -o fi_ficshc )
"$FI_DIR/fi_ficshc" -O2 -I "$ROOT" --gpu=vulkan:1.4 "$SAXPY" -o "$FI_DIR/no_verify_bin"
rc_v=0
"$FI_DIR/fi_ficshc" -O2 -I "$ROOT" --gpu=vulkan:1.4 --debug-gpu=verify "$SAXPY" -o "$FI_DIR/v_fail_bin" 2> "$FI_DIR/v_fail.err" || rc_v=$?
if [ "$rc_v" -ne 70 ] || ! grep -q "kernel control flow was not converted to structured form" "$FI_DIR/v_fail.err"; then
    echo "FAIL: fault-injected --debug-gpu=verify expected exit 70, got $rc_v" >&2
    cat "$FI_DIR/v_fail.err" >&2
    exit 1
fi
rc_f=0
"$FI_DIR/fi_ficshc" -O2 -I "$ROOT" --memory=full --gpu=vulkan:1.4 "$SAXPY" -o "$FI_DIR/f_fail_bin" 2> "$FI_DIR/f_fail.err" || rc_f=$?
if [ "$rc_f" -ne 70 ] || ! grep -q "kernel control flow was not converted to structured form" "$FI_DIR/f_fail.err"; then
    echo "FAIL: fault-injected --memory=full expected exit 70, got $rc_f" >&2
    cat "$FI_DIR/f_fail.err" >&2
    exit 1
fi
echo "  ok: fault-injected broken CFG caught with exit 70 under --debug-gpu=verify and --memory=full"

# 11. no-assume behavior and warning
NA_DIR="$WORK/no_assume"
mkdir -p "$NA_DIR/on" "$NA_DIR/off" "$NA_DIR/vk13_on" "$NA_DIR/vk13_off" "$NA_DIR/amd_on" "$NA_DIR/amd_off"
"$FICSHC" -O2 --gpu=vulkan:1.4 --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$NA_DIR/off" "$EXPECT_FSC" 2> "$NA_DIR/off.err"
"$FICSHC" -O2 --gpu=vulkan:1.4 --debug-gpu=asm,no-assume --gpu-emit-only --gpu-emit-dir="$NA_DIR/on" "$EXPECT_FSC" 2> "$NA_DIR/on.err"
grep -q "OpExpectKHR" "$NA_DIR/off.err"
grep -q "OpCapability ExpectAssumeKHR" "$NA_DIR/off.err"
grep -q 'OpExtension "SPV_KHR_expect_assume"' "$NA_DIR/off.err"
if grep -qE "OpExpectKHR|ExpectAssumeKHR|SPV_KHR_expect_assume" "$NA_DIR/on.err"; then
    echo "FAIL: --debug-gpu=no-assume left expect/assume artifacts on vulkan:1.4" >&2
    exit 1
fi
grep -q "OpCopyObject" "$NA_DIR/on.err"
if grep -q "only affects vulkan:1.4" "$NA_DIR/on.err"; then
    echo "FAIL: unexpected no-assume warning when vulkan:1.4 was requested" >&2
    exit 1
fi
if [ "${GPU_TOOL_SPIRV:-0}" = "1" ]; then
    spirv-val --target-env vulkan1.4 "$NA_DIR/off"/*.spv
    spirv-val --target-env vulkan1.4 "$NA_DIR/on"/*.spv
fi
"$FICSHC" -O2 --gpu=vulkan:1.3 --gpu-emit-only --gpu-emit-dir="$NA_DIR/vk13_off" "$EXPECT_FSC" 2> "$NA_DIR/vk13_off.err"
"$FICSHC" -O2 --gpu=vulkan:1.3 --debug-gpu=no-assume --gpu-emit-only --gpu-emit-dir="$NA_DIR/vk13_on" "$EXPECT_FSC" 2> "$NA_DIR/vk13_on.err"
cmp "$NA_DIR/vk13_off/kexp.spv" "$NA_DIR/vk13_on/kexp.spv"
grep -q "only affects vulkan:1.4" "$NA_DIR/vk13_on.err"
"$FICSHC" -O2 --gpu=amd:gfx1101 --gpu-emit-only --gpu-emit-dir="$NA_DIR/amd_off" "$EXPECT_FSC" 2> "$NA_DIR/amd_off.err"
"$FICSHC" -O2 --gpu=amd:gfx1101 --debug-gpu=no-assume --gpu-emit-only --gpu-emit-dir="$NA_DIR/amd_on" "$EXPECT_FSC" 2> "$NA_DIR/amd_on.err"
cmp "$NA_DIR/amd_off/kexp.hsaco" "$NA_DIR/amd_on/kexp.hsaco"
grep -q "only affects vulkan:1.4" "$NA_DIR/amd_on.err"
echo "  ok: --debug-gpu=no-assume verified on vulkan:1.4 and warning emitted on vulkan:1.3/amd"

gpu_summary
