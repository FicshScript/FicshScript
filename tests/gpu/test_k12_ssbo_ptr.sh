#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
#
# Stage F1 (K12 / R9 / K19 / priv6 / K20) regression suite:
#   1. Offline SPIR-V checks (-O0 and -O2 across vulkan:1.0, 1.1, 1.2, 1.4):
#      - spirv-val cleanly passes on R9, K12 P2 OpSwitch/OpPhi, K19, priv6, K20
#      - All-8-byte Memcpy / struct copy emits zero OpCapability Int8
#      - Multi-SSBO kernels decorate user storage buffers with Aliased
#   2. Offline AMD (gfx1101, gfx942) + NVIDIA (sm_89) verify + ISA simulation
#      at -O0 and -O2 for k12c (K19), priv6, and K20 padded local structs.
#   3. Live Vulkan (RADV + lavapipe at 1.0, 1.1, 1.4 with VK_LAYER_KHRONOS_validation=1)
#      and AMD ROCr at -O0 and -O2:
#      - R9 interior pointers/slices, *(p - 1), aliased buffer params, null buffer
#        parity, struct pointer/slice params
#      - K12 P2 runtime dispatch (2-buf load/store/atomic, loop switch, helper
#        selection, *(&r) = q, 3-buffer alias select)
#      - K19 2D/3D private arrays, priv6, K20 tail+interior padding
#      - K12+R6 (>512 buffers w/ interior tagged pointers), K12+K13 (35 params)
#      - OOB trap through interior slice (exit 134, kind=1 idx=8 len=8)

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
# shellcheck source=tests/gpu/gpu_env.sh
source "$ROOT/tests/gpu/gpu_env.sh"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

fail() {
    echo "FAIL: $*" >&2
    exit 1
}

# =========================================================================
# 1. Offline SPIR-V checks (K12/R9/K19/priv6/K20, Int8 fix, Aliased dec)
# =========================================================================
echo "=== F1 offline SPIR-V checks ==="

cat > "$TMP/spv_all.fsc" << 'EOF'
import std.gpu

struct PtrArgs {
    dst: *global u32,
    src: *const global u32,
    n: u32,
}

struct SArgs {
    dst: []global u32,
    src: []const global u32,
}

struct TailPad {
    a: u64,
    b: u32,
}

struct IntPad32 {
    tag: u32,
    val: u64,
}

struct IntPad {
    tag: u8,
    val: u64,
}

@device
fn pick_buf(sel: u32, a: *global u32, b: *global u32) -> *global u32 {
    if (sel & 1u32) == 0u32 { return a }
    return b
}

@kernel(workgroup = [64, 1, 1])
fn k_r9_p2(
    a: *global u32,
    b: *global u32,
    c: *global u32,
    pa: PtrArgs,
    sa: SArgs,
    sel: u32
) {
    let i = @global_id_x()
    if i >= pa.n { return }

    // P2 select load/store/atomic
    var p_ls = b
    if (sel & 1u32) == 0u32 { p_ls = a }
    let v = p_ls[i]
    p_ls[i] = v + 1u32
    let _old = @atomic_fetch_add(&p_ls[i], 3u32, relaxed)

    // P2 via loop switch + pointer variable address taken
    var r = a
    var step: u32 = 0u32
    while step < 2u32 {
        if ((sel + step) & 1u32) == 0u32 { r = a } else { r = c }
        step += 1u32
    }
    *(&r) = pick_buf(sel, b, c)
    r[i] = r[i] + *(pa.src + i)
    pa.dst[i] = sa.src[i] + sa.dst[i]

    // K19 2D + 3D private arrays
    var m2: [4][4]u32
    m2[i & 3u32][(i + 1u32) & 3u32] = i + 5u32
    var m3: [2][2][2]u32
    m3[i & 1u32][(i >> 1u32) & 1u32][1u32] = m2[i & 3u32][(i + 1u32) & 3u32]

    // priv6 local pointer join across branch
    var pt = &m2[0][0]
    if (i & 1u32) != 0u32 {
        pt = &m3[1][0][1]
    }
    a[i] = *pt + a[i]

    // K20 padded local struct literals + local-to-global copy
    let tp = TailPad { a: (i as u64) * 10u64, b: i }
    let ip = IntPad { tag: (i & 255u32) as u8, val: (i as u64) + 99u64 }
    var tp_arr: [2]TailPad
    tp_arr[0] = tp
    let dst_tp = (b + 16u32) as *global TailPad
    dst_tp[i] = tp_arr[0]
    let dst_ip = (c + 16u32) as *global IntPad
    dst_ip[i] = ip
}

fn main() -> i32 { return 0i32 }
EOF

# Pure 8-byte aligned Memcpy kernel to verify zero OpCapability Int8
cat > "$TMP/spv_memcpy_qword.fsc" << 'EOF'
import std.gpu

struct Pair64 {
    x: u64,
    y: u64,
}

@kernel(workgroup = [32, 1, 1])
fn k_copy64(dst: []global Pair64, src: []const global Pair64, n: u32) {
    let i = @global_id_x()
    if i < n {
        let tmp = src[i]
        dst[i] = tmp
    }
}

fn main() -> i32 { return 0i32 }
EOF

if gpu_tool spirv "SPIR-V validator/disassembler (Stage F1 offline checks)"; then
    for opt in -O0 -O2; do
        for vkver in 1.0 1.1 1.2 1.4; do
            odir="$TMP/spv_${opt#-O}_${vkver}"
            mkdir -p "$odir"
            "$FICSHC" "$opt" -I "$ROOT" --gpu="vulkan:${vkver}" --debug-gpu=verify --gpu-emit-only --gpu-emit-dir="$odir" "$TMP/spv_all.fsc"
            found_spv=0
            for spv in "$odir"/*.spv; do
                [ -e "$spv" ] || continue
                found_spv=1
                spirv-val --target-env "vulkan${vkver}" "$spv" || fail "spirv-val failed on $spv (vulkan${vkver}, $opt)"
                if [ "$vkver" = "1.0" ] || [ "$vkver" = "1.1" ]; then
                    spirv-dis --no-color "$spv" > "$spv.dis"
                    if ! grep -q "OpDecorate .* Aliased" "$spv.dis"; then
                        fail "missing Aliased decoration in $spv.dis ($opt, vulkan:${vkver})"
                    fi
                fi
            done
            [ "$found_spv" = "1" ] || fail "no .spv emitted for vulkan:${vkver} $opt"
        done

        # Check all-8-byte Memcpy emits NO OpCapability Int8 (without || true)
        for qver in 1.1 1.4; do
            mdir="$TMP/spv_qword_${opt#-O}_${qver}"
            mkdir -p "$mdir"
            "$FICSHC" "$opt" -I "$ROOT" --gpu="vulkan:${qver}" --debug-gpu=verify --gpu-emit-only --gpu-emit-dir="$mdir" "$TMP/spv_memcpy_qword.fsc"
            for spv in "$mdir"/*.spv; do
                [ -e "$spv" ] || continue
                spirv-val --target-env "vulkan${qver}" "$spv" || fail "spirv-val failed on $spv (vulkan${qver}, $opt)"
                spirv-dis --no-color "$spv" > "$spv.dis"
                if grep -qE "OpCapability Int8\b" "$spv.dis"; then
                    cat "$spv.dis" >&2
                    fail "unexpected OpCapability Int8 in all-8-byte memcpy SPIR-V: $spv ($opt)"
                fi
            done
        done
    done
    echo "  ok: spirv-val (vulkan1.0,1.1,1.2,1.4 x -O0,-O2), Aliased decoration, and zero OpCapability Int8 passed"
fi

# =========================================================================
# 2. Offline multi-backend checks + ISA simulation for K19, priv6, K20
# =========================================================================
echo "=== F1 offline K19 / priv6 / K20 cross-backend + ISA sim checks ==="

cat > "$TMP/sim_k19_priv6_k20.fsc" << 'EOF'
import std.gpu

struct TailPad {
    a: u64,
    b: u32,
}

struct IntPad32 {
    tag: u32,
    val: u64,
}

struct IntPad {
    tag: u8,
    val: u64,
}

@kernel(workgroup = [32, 1, 1])
fn k_k19(out: []global u32, idx: u32) {
    let gid = @global_id_x()
    var m: [4][4]u32
    var r: u32 = 0u32
    while r < 4u32 {
        var c: u32 = 0u32
        while c < 4u32 {
            m[r][c] = (gid * 100u32) + (r * 10u32) + c
            c += 1u32
        }
        r += 1u32
    }
    let rr = (gid + idx) & 3u32
    let cc = (idx * 3u32 + 1u32) & 3u32
    out[gid] = m[rr][cc]
}

@kernel(workgroup = [32, 1, 1])
fn k_priv6(out: []global u32, mode: u32) {
    let gid = @global_id_x()
    var t: [4]u32
    var u: [4]u32
    t[0] = 10u32 + gid; t[1] = 20u32 + gid; t[2] = 30u32 + gid; t[3] = 40u32 + gid
    u[0] = 100u32 + gid; u[1] = 200u32 + gid; u[2] = 300u32 + gid; u[3] = 400u32 + gid
    var q = &t[1]
    var k: u32 = 0u32
    while k < 3u32 {
        if ((gid + mode + k) & 1u32) != 0u32 {
            q = &u[2]
        } else {
            q = &t[3]
        }
        k += 1u32
    }
    out[gid] = *q
}

@kernel(workgroup = [32, 1, 1])
fn k_k20(out_tp: []global TailPad, out_ip: []global IntPad) {
    let gid = @global_id_x()
    let tp = TailPad { a: (gid as u64) * 1000u64 + 7u64, b: gid + 11u32 }
    let ip = IntPad { tag: ((gid + 5u32) & 255u32) as u8, val: (gid as u64) * 2000u64 + 13u64 }
    out_tp[gid] = tp
    out_ip[gid] = ip
}

fn main() -> i32 { return 0i32 }
EOF

for opt in -O0 -O2; do
    if gpu_tool spirv "SPIR-V verify for K19/priv6/K20 ($opt)"; then
        for vkver in 1.0 1.1 1.4; do
            sdir="$TMP/sim_spv_${opt#-O}_${vkver}"
            mkdir -p "$sdir"
            "$FICSHC" "$opt" -I "$ROOT" --gpu="vulkan:${vkver}" --debug-gpu=verify --gpu-emit-only --gpu-emit-dir="$sdir" "$TMP/sim_k19_priv6_k20.fsc"
            for spv in "$sdir"/*.spv; do
                spirv-val --target-env "vulkan${vkver}" "$spv" || fail "spirv-val failed on $spv ($opt)"
            done
        done
    fi

    for tgt in amd:gfx1101 amd:gfx942 nvidia:sm_89; do
        be="${tgt%%:*}"
        arch="${tgt#*:}"
        bdir="$TMP/sim_${be}_${arch}_${opt#-O}"
        mkdir -p "$bdir"
        "$FICSHC" "$opt" -I "$ROOT" --gpu="$tgt" --gpu-watchdog=1000000 --debug-gpu=verify --gpu-emit-only --gpu-emit-dir="$bdir" "$TMP/sim_k19_priv6_k20.fsc"
        if [ "$be" = amd ]; then
            if gpu_tool llvm "AMD HSACO verifier/sim ($arch $opt)"; then
                for hs in "$bdir"/*.hsaco; do
                    python3 "$ROOT/tools/verify_amd_hsaco.py" "$hs"
                done
            fi
        else
            for cb in "$bdir"/*.cubin; do
                python3 "$ROOT/tools/verify_nv_cubin.py" "$cb"
            done
        fi
    done
done

# Run functional ISA simulation on AMD (if LLVM objdump available) and NVIDIA (always) at -O0 and -O2
SIM_AMD_FLAG="${GPU_TOOL_LLVM:-0}"
python3 - "$ROOT" "$TMP" "$SIM_AMD_FLAG" << 'PY'
import glob, os, struct, sys
ROOT, TMP, SIM_AMD = sys.argv[1], sys.argv[2], int(sys.argv[3])
sys.path.insert(0, os.path.join(ROOT, "tools"))
import sim_amd_hsaco, sim_nv_cubin, run_gpu_isa_sim as runner

targets = [("nvidia", "sm_89")]
if SIM_AMD:
    targets += [("amd", "gfx1101"), ("amd", "gfx942")]

for opt in ["0", "2"]:
    for be, arch in targets:
        bdir = os.path.join(TMP, f"sim_{be}_{arch}_{opt}")
        ext = "*.hsaco" if be == "amd" else "*.cubin"
        bins = sorted(glob.glob(os.path.join(bdir, ext)))
        assert bins, f"missing {ext} in {bdir}"
        bpath = bins[0]

        # 1. k_k19
        mem = runner.make_mem(be)
        p_out = mem.alloc(32 * 4, tag="out")
        p_trap = mem.alloc(64, tag="trap")
        idx = 2
        args = runner.pack_slice(p_out, 32) + struct.pack("<I", idx)
        runner.run_bin(be, bpath, "k_k19", (1, 1, 1), (32, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
        assert mem.read_u(p_trap, 4) == 0, f"k_k19 trap on {be}:{arch} -O{opt}"
        got = struct.unpack("<32I", mem.read_bytes(p_out, 32 * 4))
        for g in range(32):
            rr = (g + idx) & 3
            cc = (idx * 3 + 1) & 3
            exp = g * 100 + rr * 10 + cc
            assert got[g] == exp, f"{be}:{arch} -O{opt} k_k19[{g}]={got[g]} != {exp}"

        # 2. k_priv6
        mem = runner.make_mem(be)
        p_out = mem.alloc(32 * 4, tag="out")
        p_trap = mem.alloc(64, tag="trap")
        mode = 1
        args = runner.pack_slice(p_out, 32) + struct.pack("<I", mode)
        runner.run_bin(be, bpath, "k_priv6", (1, 1, 1), (32, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
        assert mem.read_u(p_trap, 4) == 0, f"k_priv6 trap on {be}:{arch} -O{opt}"
        got = struct.unpack("<32I", mem.read_bytes(p_out, 32 * 4))
        for g in range(32):
            # k=2 is the last iteration: (g + mode + 2) & 1 != 0 -> u[2]=300+g else t[3]=40+g
            exp = (300 + g) if ((g + mode + 2) & 1) != 0 else (40 + g)
            assert got[g] == exp, f"{be}:{arch} -O{opt} k_priv6[{g}]={got[g]} != {exp}"

        # 3. k_k20 (TailPad: 16B = <QII, IntPad: 16B = <B7xQ)
        mem = runner.make_mem(be)
        p_tp = mem.alloc(32 * 16, tag="tp")
        p_ip = mem.alloc(32 * 16, tag="ip")
        p_trap = mem.alloc(64, tag="trap")
        args = runner.pack_slice(p_tp, 32) + runner.pack_slice(p_ip, 32)
        runner.run_bin(be, bpath, "k_k20", (1, 1, 1), (32, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
        assert mem.read_u(p_trap, 4) == 0, f"k_k20 trap on {be}:{arch} -O{opt}"
        tp_bytes = mem.read_bytes(p_tp, 32 * 16)
        ip_bytes = mem.read_bytes(p_ip, 32 * 16)
        for g in range(32):
            a_v, b_v, _pad = struct.unpack_from("<QII", tp_bytes, g * 16)
            assert a_v == g * 1000 + 7 and b_v == g + 11, f"{be}:{arch} -O{opt} TailPad[{g}]=({a_v},{b_v})"
            tag_v, val_v = struct.unpack_from("<B7xQ", ip_bytes, g * 16)
            assert tag_v == ((g + 5) & 255) and val_v == g * 2000 + 13, f"{be}:{arch} -O{opt} IntPad[{g}]=({tag_v},{val_v})"

        print(f"  ok: ISA sim PASS {be}:{arch} -O{opt} (k_k19, k_priv6, k_k20)")
PY

# =========================================================================
# 3. Live execution suite (R9, K12 P2, null parity, K19, priv6, K20, R6, K13)
# =========================================================================
echo "=== F1 live Vulkan / lavapipe / AMD suite ==="

cat > "$TMP/live_f1.fsc" << 'EOF'
import std.os
import std.io
import std.gpu

struct PtrArgs {
    dst: *global u32,
    src: *const global u32,
    n: u32,
}

struct SArgs {
    dst: []global u32,
    src: []const global u32,
}

struct TailPad {
    a: u64,
    b: u32,
}

struct IntPad32 {
    tag: u32,
    val: u64,
}

struct IntPad {
    tag: u8,
    val: u64,
}

@device
fn choose_buf(sel: u32, a: *global u32, b: *global u32) -> *global u32 {
    if (sel & 1u32) != 0u32 { return b }
    return a
}

// 1. R9: interior pointer/slice, *(p - 1), two params aliasing one VkBuffer
@kernel(workgroup = [64, 1, 1])
fn k_r9_interior(out: *global u32, p_int: *global u32, s_int: []global u32, alias_b: *const global u32, n: u32) {
    let i = @global_id_x()
    if i >= n { return }
    let q = p_int + 2u32
    let r = q - 1u32
    let s = r - 1u32
    out[i] = *s + p_int[i] + s_int[i] + alias_b[i]
}

// 2. Null buffer parity (null ptr, empty slice, comparisons, conditional assign)
@kernel(workgroup = [64, 1, 1])
fn k_null_parity(
    out: []global u32,
    p_null: *global u32,
    p_valid: *global u32,
    s_null: []global u32,
    cond: u32
) {
    let i = @global_id_x()
    if i >= 16u32 { return }
    var bits: u32 = 0u32
    if p_null == null { bits |= 1u32 }
    if p_valid != null { bits |= 2u32 }
    if p_null != p_valid { bits |= 4u32 }
    if s_null.len == 0 { bits |= 8u32 }
    var r: *global u32 = p_null
    if (cond & 1u32) != 0u32 {
        r = p_valid
    }
    if r != null {
        bits |= 16u32
        bits += r[i]
    }
    out[i] = bits
}

// 3. Struct params with pointer and slice fields
@kernel(workgroup = [64, 1, 1])
fn k_struct_params(pa: PtrArgs, sa: SArgs) {
    let i = @global_id_x()
    if i < pa.n {
        pa.dst[i] = pa.src[i] * 3u32 + sa.src[i]
        sa.dst[i] = pa.src[i] + 77u32
    }
}

// 4. K12 P2 runtime dispatch: 2-buf select load/store/atomic, loop-switch, helper, *(&r)=q, 3-buf alias
@kernel(workgroup = [64, 1, 1])
fn k_p2_dispatch(
    a: *global u32,
    b: *global u32,
    c: *global u32,
    out: []global u32,
    sel: u32,
    n: u32
) {
    let i = @global_id_x()
    if i >= n { return }

    // 2-buffer select load/store/atomic
    var p_ls = b
    if (sel & 1u32) == 0u32 { p_ls = a }
    let v0 = p_ls[i]
    p_ls[i] = v0 + 10u32
    let old = @atomic_fetch_add(&p_ls[i], 5u32, relaxed)

    // Loop-switched buffers
    var r = a
    var step: u32 = 0u32
    while step < 2u32 {
        if ((sel + step) & 1u32) == 0u32 { r = b } else { r = c }
        step += 1u32
    }
    let from_loop = r[i]

    // Helper selection + *(&r) = q + 3-buffer alias select
    *(&r) = choose_buf(sel, a, b)
    let from_helper = r[i]

    var p3 = c
    if sel == 0u32 { p3 = a } else if sel == 1u32 { p3 = b }
    let from_3 = p3[i]

    out[i] = old * 1000u32 + from_loop * 100u32 + from_helper + from_3
}

// 5. K19 (2D + 3D private arrays) + priv6 + K20 (tail + interior padding, local->global)
@kernel(workgroup = [64, 1, 1])
fn k_priv_k20(
    out_priv: []global u32,
    out_tp: []global TailPad,
    out_ip: []global IntPad32,
    mode: u32
) {
    let i = @global_id_x()
    if i >= 32u32 { return }

    var m2: [4][4]u32
    var m3: [2][2][2]u32
    var r: u32 = 0u32
    while r < 4u32 {
        var c: u32 = 0u32
        while c < 4u32 {
            m2[r][c] = i * 100u32 + r * 10u32 + c
            c += 1u32
        }
        r += 1u32
    }
    m3[i & 1u32][(i >> 1u32) & 1u32][0u32] = 500u32 + i
    m3[i & 1u32][(i >> 1u32) & 1u32][1u32] = 700u32 + i

    var p = &m2[2][1]
    var k: u32 = 0u32
    while k < 2u32 {
        if ((i + mode + k) & 1u32) != 0u32 {
            p = &m3[i & 1u32][(i >> 1u32) & 1u32][1u32]
        } else {
            p = &m2[i & 3u32][(i + 1u32) & 3u32]
        }
        k += 1u32
    }
    out_priv[i] = *p + m3[i & 1u32][(i >> 1u32) & 1u32][0u32]

    var tp_loc: [2]TailPad
    tp_loc[0] = TailPad { a: (i as u64) * 100u64 + 3u64, b: i + 7u32 }
    tp_loc[1] = TailPad { a: (i as u64) * 200u64 + 9u64, b: i + 17u32 }
    out_tp[i] = tp_loc[i & 1u32]
    out_ip[i] = IntPad32 { tag: i + 9u32, val: (i as u64) * 300u64 + 19u64 }
}

@kernel(workgroup = [64, 1, 1])
fn k_k20_u8(out_ip: []global IntPad) {
    let i = @global_id_x()
    if i < 32u32 {
        out_ip[i] = IntPad { tag: ((i + 9u32) & 255u32) as u8, val: (i as u64) * 300u64 + 19u64 }
    }
}

// 6. K12 + R6 (>512 live buffers with interior tagged pointer)
@kernel(workgroup = [32, 1, 1])
fn k_r6_interior(out: *global u32, src: *const global u32, tag_val: u32) {
    let i = @global_id_x()
    if i < 4u32 {
        out[i] = src[i] + tag_val
    }
}

// 7. K12 + K13 (35 total params: 2 buffer params + 33 u16 scalars <= 128B)
@kernel(workgroup = [32, 1, 1])
fn k_params35(
    dst: *global u32, src: *const global u32,
    s0: u16, s1: u16, s2: u16, s3: u16, s4: u16, s5: u16, s6: u16, s7: u16,
    s8: u16, s9: u16, s10: u16, s11: u16, s12: u16, s13: u16, s14: u16, s15: u16,
    s16: u16, s17: u16, s18: u16, s19: u16, s20: u16, s21: u16, s22: u16, s23: u16,
    s24: u16, s25: u16, s26: u16, s27: u16, s28: u16, s29: u16, s30: u16, s31: u16,
    s32: u16
) {
    let i = @global_id_x()
    if i < 4u32 {
        let sum: u32 = (s0 as u32) + (s1 as u32) + (s2 as u32) + (s3 as u32) +
                       (s4 as u32) + (s5 as u32) + (s6 as u32) + (s7 as u32) +
                       (s8 as u32) + (s9 as u32) + (s10 as u32) + (s11 as u32) +
                       (s12 as u32) + (s13 as u32) + (s14 as u32) + (s15 as u32) +
                       (s16 as u32) + (s17 as u32) + (s18 as u32) + (s19 as u32) +
                       (s20 as u32) + (s21 as u32) + (s22 as u32) + (s23 as u32) +
                       (s24 as u32) + (s25 as u32) + (s26 as u32) + (s27 as u32) +
                       (s28 as u32) + (s29 as u32) + (s30 as u32) + (s31 as u32) +
                       (s32 as u32)
        dst[i] = src[i] + sum
    }
}

fn die(msg: *const u8) -> i32 {
    var l: i64 = 0
    while msg[l] != 0u8 { l += 1 }
    os_write(OS_STDERR, msg, l)
    os_write(OS_STDERR, "\n", 1)
    return 1i32
}

fn main() -> i32 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return die("gpu_init failed") }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)

    let cfg32 = GpuLaunchCfg {
        grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 32u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    let cfg64 = GpuLaunchCfg {
        grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }

    // --- Test 1: R9 interior & alias ---
    var b_in = gpu_alloc[u32](&dev, 32)
    var b_out = gpu_alloc[u32](&dev, 16)
    defer gpu_free(&dev, &b_in)
    defer gpu_free(&dev, &b_out)
    var h_in: [32]u32
    var h_out: [16]u32
    var i: i64 = 0
    while i < 32 { h_in[i] = (i as u32) * 10u32 + 1u32; i += 1 }
    if gpu_upload(&q, &b_in, h_in[0..32]) != GPU_OK { return die("upload b_in") }
    if @gpu_launch(&q, cfg64, k_r9_interior, gpu_ptr(&b_out), gpu_ptr(&b_in) + 8u32, gpu_slice(&b_in)[8..16], gpu_const_ptr(&b_in) + 4u32, 8u32) != GPU_OK {
        return die("launch k_r9_interior")
    }
    if gpu_download(&q, h_out[0..16], &b_out) != GPU_OK { return die("dl k_r9_interior") }
    i = 0
    while i < 8 {
        // *s = *(p_int + 2 - 1 - 1) = b_in[8]; p_int[i] = b_in[8+i]; s_int[i] = b_in[8+i]; alias_b[i] = b_in[4+i]
        let exp = h_in[8] + h_in[8 + i] + h_in[8 + i] + h_in[4 + i]
        if h_out[i] != exp { return die("mismatch k_r9_interior") }
        i += 1
    }

    // --- Test 2: Null buffer parity ---
    var p_null: *global u32
    var empty_slice: []global u32
    if @gpu_launch(&q, cfg64, k_null_parity, gpu_slice(&b_out), p_null, gpu_ptr(&b_in), empty_slice, 0u32) != GPU_OK {
        return die("launch k_null_parity cond=0")
    }
    if gpu_download(&q, h_out[0..16], &b_out) != GPU_OK { return die("dl k_null_parity cond=0") }
    i = 0
    while i < 16 {
        if h_out[i] != 15u32 { return die("mismatch k_null_parity cond=0") }
        i += 1
    }
    if @gpu_launch(&q, cfg64, k_null_parity, gpu_slice(&b_out), p_null, gpu_ptr(&b_in), empty_slice, 1u32) != GPU_OK {
        return die("launch k_null_parity cond=1")
    }
    if gpu_download(&q, h_out[0..16], &b_out) != GPU_OK { return die("dl k_null_parity cond=1") }
    i = 0
    while i < 16 {
        if h_out[i] != 31u32 + h_in[i] { return die("mismatch k_null_parity cond=1") }
        i += 1
    }

    // --- Test 3: Struct params with ptr/slice fields ---
    var b_dst2 = gpu_alloc[u32](&dev, 16)
    defer gpu_free(&dev, &b_dst2)
    let pa = PtrArgs { dst: gpu_ptr(&b_out), src: gpu_const_ptr(&b_in) + 2u32, n: 8u32 }
    let sa = SArgs { dst: gpu_slice(&b_dst2), src: gpu_const_slice(&b_in)[4..20] }
    if @gpu_launch(&q, cfg64, k_struct_params, pa, sa) != GPU_OK { return die("launch k_struct_params") }
    if gpu_download(&q, h_out[0..16], &b_out) != GPU_OK { return die("dl k_struct_params out") }
    var h_dst2: [16]u32
    if gpu_download(&q, h_dst2[0..16], &b_dst2) != GPU_OK { return die("dl k_struct_params dst2") }
    i = 0
    while i < 8 {
        if h_out[i] != h_in[2 + i] * 3u32 + h_in[4 + i] { return die("mismatch k_struct_params out") }
        if h_dst2[i] != h_in[2 + i] + 77u32 { return die("mismatch k_struct_params dst2") }
        i += 1
    }

    // --- Test 4: K12 P2 dispatch (non-aliased & aliased 3-buffer) ---
    var ba = gpu_alloc[u32](&dev, 16)
    var bb = gpu_alloc[u32](&dev, 16)
    var bc = gpu_alloc[u32](&dev, 16)
    defer gpu_free(&dev, &ba)
    defer gpu_free(&dev, &bb)
    defer gpu_free(&dev, &bc)
    var ha: [16]u32
    var hb: [16]u32
    var hc: [16]u32
    i = 0
    while i < 16 { ha[i] = 10u32 + (i as u32); hb[i] = 200u32 + (i as u32); hc[i] = 4000u32 + (i as u32); i += 1 }
    gpu_upload(&q, &ba, ha[0..16])
    gpu_upload(&q, &bb, hb[0..16])
    gpu_upload(&q, &bc, hc[0..16])
    // Case sel=0: p_ls=ba (+15 total), r_loop step=1 -> sel+1=1 -> bc, helper(0)=ba, p3(0)=ba
    if @gpu_launch(&q, cfg64, k_p2_dispatch, gpu_ptr(&ba), gpu_ptr(&bb), gpu_ptr(&bc), gpu_slice(&b_out), 0u32, 8u32) != GPU_OK {
        return die("launch k_p2_dispatch sel=0")
    }
    gpu_download(&q, h_out[0..16], &b_out)
    gpu_download(&q, ha[0..16], &ba)
    i = 0
    while i < 8 {
        let orig_a = 10u32 + (i as u32)
        let old_v = orig_a + 10u32
        let new_a = old_v + 5u32
        let exp = old_v * 1000u32 + hc[i] * 100u32 + new_a + new_a
        if ha[i] != new_a || h_out[i] != exp { return die("mismatch k_p2_dispatch sel=0") }
        i += 1
    }
    // Case sel=2 with ba aliased to both a and c (tests deduplicated tag across non-adjacent params!)
    if @gpu_launch(&q, cfg64, k_p2_dispatch, gpu_ptr(&ba), gpu_ptr(&bb), gpu_ptr(&ba) + 4u32, gpu_slice(&b_out), 2u32, 4u32) != GPU_OK {
        return die("launch k_p2_dispatch sel=2 alias")
    }
    gpu_download(&q, h_out[0..16], &b_out)
    gpu_download(&q, ha[0..16], &ba)
    i = 0
    while i < 4 {
        let orig_a = (10u32 + (i as u32)) + 15u32
        let old_v = orig_a + 10u32
        let new_a = old_v + 5u32
        // c points to &ba[4]; ba[4..7] received +15 during the sel=0 (n=8) launch above
        let c_val = 10u32 + 4u32 + 15u32 + (i as u32)
        let exp = old_v * 1000u32 + c_val * 100u32 + new_a + c_val
        if h_out[i] != exp { return die("mismatch k_p2_dispatch sel=2 alias") }
        i += 1
    }

    // --- Test 5: K19 + priv6 + K20 ---
    var b_priv = gpu_alloc[u32](&dev, 32)
    var b_tp = gpu_alloc[TailPad](&dev, 32)
    var b_ip = gpu_alloc[IntPad32](&dev, 32)
    var b_ip8 = gpu_alloc[IntPad](&dev, 32)
    defer gpu_free(&dev, &b_priv)
    defer gpu_free(&dev, &b_tp)
    defer gpu_free(&dev, &b_ip)
    defer gpu_free(&dev, &b_ip8)
    if @gpu_launch(&q, cfg64, k_priv_k20, gpu_slice(&b_priv), gpu_slice(&b_tp), gpu_slice(&b_ip), 1u32) != GPU_OK {
        return die("launch k_priv_k20")
    }
    var h_priv: [32]u32
    var h_tp: [32]TailPad
    var h_ip: [32]IntPad32
    var h_ip8: [32]IntPad
    gpu_download(&q, h_priv[0..32], &b_priv)
    gpu_download(&q, h_tp[0..32], &b_tp)
    gpu_download(&q, h_ip[0..32], &b_ip)
    i = 0
    while i < 32 {
        let iu = i as u32
        // mode=1, k=1 -> (i + 2) & 1 != 0 when i is odd -> m3[..][1] = 700 + i else m2[i&3][(i+1)&3]
        var pval = iu * 100u32 + (iu & 3u32) * 10u32 + ((iu + 1u32) & 3u32)
        if (iu & 1u32) != 0u32 { pval = 700u32 + iu }
        if h_priv[i] != pval + 500u32 + iu { return die("mismatch k_priv_k20 priv") }
        var exp_a = (i as u64) * 200u64 + 9u64
        var exp_b = iu + 17u32
        if (iu & 1u32) == 0u32 {
            exp_a = (i as u64) * 100u64 + 3u64
            exp_b = iu + 7u32
        }
        if h_tp[i].a != exp_a || h_tp[i].b != exp_b { return die("mismatch k_priv_k20 TailPad") }
        if h_ip[i].tag != iu + 9u32 || h_ip[i].val != (i as u64) * 300u64 + 19u64 {
            return die("mismatch k_priv_k20 IntPad32")
        }
        i += 1
    }
    let rc_u8 = @gpu_launch(&q, cfg64, k_k20_u8, gpu_slice(&b_ip8))
    if rc_u8 == GPU_OK {
        gpu_download(&q, h_ip8[0..32], &b_ip8)
        i = 0
        while i < 32 {
            let iu = i as u32
            if h_ip8[i].tag != (((iu + 9u32) & 255u32) as u8) || h_ip8[i].val != (i as u64) * 300u64 + 19u64 {
                return die("mismatch k_k20_u8 IntPad")
            }
            i += 1
        }
    } else if rc_u8 != GPU_ERR_UNSUPPORTED {
        return die("launch k_k20_u8 unexpected error")
    }

    // --- Test 6: K12 + R6 (>512 live buffers with interior tagged pointer) ---
    var many: [600]GpuBuf[u32]
    var k: i64 = 0
    while k < 600 {
        many[k] = gpu_alloc[u32](&dev, 8)
        k += 1
    }
    var h_m: [8]u32
    k = 0
    while k < 8 { h_m[k] = 1000u32 + (k as u32); k += 1 }
    gpu_upload(&q, &many[580], h_m[0..8])
    if @gpu_launch(&q, cfg32, k_r6_interior, gpu_ptr(&many[590]), gpu_const_ptr(&many[580]) + 3u32, 77u32) != GPU_OK {
        return die("launch k_r6_interior")
    }
    gpu_download(&q, h_m[0..8], &many[590])
    k = 0
    while k < 4 {
        if h_m[k] != (1000u32 + (k as u32) + 3u32) + 77u32 { return die("mismatch k_r6_interior") }
        k += 1
    }
    k = 0
    while k < 600 {
        gpu_free(&dev, &many[k])
        k += 1
    }

    // --- Test 7: K12 + K13 (35 params: 2 buffers + 33 u16 scalars <= 128B push constants on Vulkan) ---
    let bname = gpu_backend_name(&dev)
    if bname[0] != ('a' as u8) {
        if @gpu_launch(&q, cfg32, k_params35, gpu_ptr(&b_out), gpu_const_ptr(&b_in),
                       1u16, 2u16, 3u16, 4u16, 5u16, 6u16, 7u16, 8u16,
                       9u16, 10u16, 11u16, 12u16, 13u16, 14u16, 15u16, 16u16,
                       17u16, 18u16, 19u16, 20u16, 21u16, 22u16, 23u16, 24u16,
                       25u16, 26u16, 27u16, 28u16, 29u16, 30u16, 31u16, 32u16,
                       33u16) != GPU_OK {
            return die("launch k_params35")
        }
        gpu_download(&q, h_out[0..16], &b_out)
        // sum(1..33) = 33 * 34 / 2 = 561
        i = 0
        while i < 4 {
            if h_out[i] != h_in[i] + 561u32 { return die("mismatch k_params35") }
            i += 1
        }
    }

    return 0i32
}
EOF

# Separate OOB interior slice trap test (exit 134, stderr kind=1 idx=8 len=8)
cat > "$TMP/live_trap.fsc" << 'EOF'
import std.gpu

@kernel(workgroup = [32, 1, 1])
fn k_oob_interior(s: []global u32) {
    let i = @global_id_x()
    if i == 0u32 {
        // s has len=8, accessing s[8] must trap with kind=1 idx=8 len=8
        s[8u32] = 123u32
    }
}

fn main() -> i32 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 2i32 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var b = gpu_alloc[u32](&dev, 32)
    defer gpu_free(&dev, &b)
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 32u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    let _ = @gpu_launch(&q, cfg, k_oob_interior, gpu_slice(&b)[8..16])
    return 0i32
}
EOF

for opt in -O0 -O2; do
    "$FICSHC" "$opt" -I "$ROOT" --gpu=amd:gfx1101,vulkan:1.0,vulkan:1.1,vulkan:1.4 "$TMP/live_f1.fsc" -o "$TMP/live_f1_${opt#-O}"
    "$FICSHC" "$opt" -I "$ROOT" --gpu=amd:gfx1101,vulkan:1.0,vulkan:1.1,vulkan:1.4 "$TMP/live_trap.fsc" -o "$TMP/live_trap_${opt#-O}"
done

run_live_vk() {
    local be="$1" ver="$2" opt="$3"
    local bin="$TMP/live_f1_${opt}"
    local trap_bin="$TMP/live_trap_${opt}"
    if ! FICSH_GPU_BACKEND="$be" FICSH_GPU_VK_VERSION="$ver" FICSH_GPU_VK_VALIDATE=1 "$bin" >"$TMP/out.txt" 2>"$TMP/err.txt"; then
        cat "$TMP/out.txt" "$TMP/err.txt" >&2
        fail "live_f1 failed on $be vk=$ver -O$opt"
    fi
    if grep -qiE "validation error|VUID-" "$TMP/err.txt"; then
        cat "$TMP/err.txt" >&2
        fail "Vulkan validation error on $be vk=$ver -O$opt"
    fi
    set +e
    FICSH_GPU_BACKEND="$be" FICSH_GPU_VK_VERSION="$ver" FICSH_GPU_VK_VALIDATE=1 "$trap_bin" >"$TMP/tout.txt" 2>"$TMP/terr.txt"
    rc=$?
    set -e
    [ "$rc" = "134" ] || fail "expected trap exit 134 on $be vk=$ver -O$opt, got $rc: $(cat "$TMP/terr.txt")"
    grep -qF "kind=1 " "$TMP/terr.txt" || fail "missing 'kind=1' on $be vk=$ver -O$opt: $(cat "$TMP/terr.txt")"
    grep -qF "idx=8 len=8" "$TMP/terr.txt" || fail "missing 'idx=8 len=8' on $be vk=$ver -O$opt: $(cat "$TMP/terr.txt")"
    if grep -qiE "validation error|VUID-" "$TMP/terr.txt"; then
        cat "$TMP/terr.txt" >&2
        fail "Vulkan validation error on trap binary $be vk=$ver -O$opt"
    fi
}

for be in lavapipe vulkan; do
    if gpu_has "$be" "Stage F1 live Vulkan suite ($be)" validate; then
        for opt in 0 2; do
            for ver in 1.0 1.1 1.4; do
                run_live_vk "$be" "$ver" "$opt"
            done
        done
        echo "  ok: live $be (1.0, 1.1, 1.4 x -O0,-O2) + interior OOB trap passed (0 validation errors)"
    fi
done

if gpu_has amd "Stage F1 live AMD ROCr suite"; then
    for opt in 0 2; do
        FICSH_GPU_BACKEND=amd "$TMP/live_f1_${opt}" || fail "live_f1 failed on amd -O$opt"
        set +e
        FICSH_GPU_BACKEND=amd "$TMP/live_trap_${opt}" >"$TMP/aout.txt" 2>"$TMP/aerr.txt"
        rc=$?
        set -e
        [ "$rc" = "134" ] || fail "expected trap exit 134 on amd -O$opt, got $rc: $(cat "$TMP/aerr.txt")"
        grep -qF "kind=1 " "$TMP/aerr.txt" || fail "missing 'kind=1' on amd -O$opt: $(cat "$TMP/aerr.txt")"
        grep -qF "idx=8 len=8" "$TMP/aerr.txt" || fail "missing 'idx=8 len=8' on amd -O$opt: $(cat "$TMP/aerr.txt")"
    done
    echo "  ok: live AMD ROCr (-O0,-O2) + interior OOB trap passed"
fi

gpu_summary
echo "PASS: test_k12_ssbo_ptr.sh (K12/R9/K19/priv6/K20)"
