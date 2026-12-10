#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# AMD-P1 regression test: scratch offsets > 4095 (gfx9/11) or > 2047 (gfx10) must use
# a VGPR vaddr instead of wrapping the signed immediate field.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

SRC="$WORK/big_scratch.fsc"
cat > "$SRC" << 'EOF'
import std.gpu

@kernel(workgroup = [32, 1, 1])
fn big_scratch_k(out: []global u32, inp: []const global u32, n: u32) {
    let i = @global_id_x()
    var arr: [1200]u32
    var k: u32 = 0u32
    while k < 1200u32 {
        arr[k] = (k * 7u32) ^ (i + 1u32)
        k += 1u32
    }
    if i < n {
        let base = inp[i]
        let a = arr[10u32] + base
        let b = arr[600u32] + a * 3u32
        let c = arr[1150u32] + b * 5u32
        let d = arr[1199u32] + c
        out[i] = a + b + c + d
    }
}

@kernel(workgroup = [32, 1, 1])
fn big_spill_scratch_k(out: []global u32, inp: []const global u32, n: u32) {
    let i = @global_id_x()
    var arr: [1100]u32
    var k: u32 = 0u32
    while k < 1100u32 {
        arr[k] = (k * 13u32) ^ (i + 5u32)
        k += 1u32
    }
    if i < n {
        let base = inp[i]
        let v00 = base + 1u32; let v01 = base * 3u32 + 2u32; let v02 = base * 5u32 + 3u32; let v03 = base * 7u32 + 4u32
        let v04 = v00 ^ v01; let v05 = v01 ^ v02; let v06 = v02 ^ v03; let v07 = v03 ^ v00
        let v08 = v04 + 11u32; let v09 = v05 + 13u32; let v10 = v06 + 17u32; let v11 = v07 + 19u32
        let v12 = v08 * 3u32; let v13 = v09 * 5u32; let v14 = v10 * 7u32; let v15 = v11 * 11u32
        let v16 = v12 ^ v00; let v17 = v13 ^ v01; let v18 = v14 ^ v02; let v19 = v15 ^ v03
        let v20 = v16 + v04; let v21 = v17 + v05; let v22 = v18 + v06; let v23 = v19 + v07
        let v24 = v20 ^ 23u32; let v25 = v21 ^ 29u32; let v26 = v22 ^ 31u32; let v27 = v23 ^ 37u32
        let v28 = v24 + v08; let v29 = v25 + v09; let v30 = v26 + v10; let v31 = v27 + v11
        let v32 = v28 * 13u32; let v33 = v29 * 17u32; let v34 = v30 * 19u32; let v35 = v31 * 23u32
        let v36 = v32 ^ v12; let v37 = v33 ^ v13; let v38 = v34 ^ v14; let v39 = v35 ^ v15
        let v40 = v36 + v16; let v41 = v37 + v17; let v42 = v38 + v18; let v43 = v39 + v19
        let v44 = v40 ^ 41u32; let v45 = v41 ^ 43u32; let v46 = v42 ^ 47u32; let v47 = v43 ^ 53u32
        let v48 = v44 + v20; let v49 = v45 + v21; let v50 = v46 + v22; let v51 = v47 + v23
        let v52 = v48 * 29u32; let v53 = v49 * 31u32; let v54 = v50 * 37u32; let v55 = v51 * 41u32
        let v56 = v52 ^ v24; let v57 = v53 ^ v25; let v58 = v54 ^ v26; let v59 = v55 ^ v27
        let v60 = v56 + v28; let v61 = v57 + v29; let v62 = v58 + v30; let v63 = v59 + v31
        let v64 = v60 ^ 59u32; let v65 = v61 ^ 61u32; let v66 = v62 ^ 67u32; let v67 = v63 ^ 71u32
        let v68 = v64 + v32; let v69 = v65 + v33; let v70 = v66 + v34; let v71 = v67 + v35
        let v72 = v68 * 43u32; let v73 = v69 * 47u32; let v74 = v70 * 53u32; let v75 = v71 * 59u32
        let v76 = v72 ^ v36; let v77 = v73 ^ v37; let v78 = v74 ^ v38; let v79 = v75 ^ v39
        let v80 = v76 + v40; let v81 = v77 + v41; let v82 = v78 + v42; let v83 = v79 + v43
        arr[1099u32] = v00 ^ v80
        let mid = arr[550u32] + arr[1099u32]
        let sum_a = v00 + v01 + v02 + v03 + v04 + v05 + v06 + v07 + v08 + v09 + v10 + v11 + v12 + v13 + v14 + v15
        let sum_b = v16 + v17 + v18 + v19 + v20 + v21 + v22 + v23 + v24 + v25 + v26 + v27 + v28 + v29 + v30 + v31
        let sum_c = v32 + v33 + v34 + v35 + v36 + v37 + v38 + v39 + v40 + v41 + v42 + v43 + v44 + v45 + v46 + v47
        let sum_d = v48 + v49 + v50 + v51 + v52 + v53 + v54 + v55 + v56 + v57 + v58 + v59 + v60 + v61 + v62 + v63
        let sum_e = v64 + v65 + v66 + v67 + v68 + v69 + v70 + v71 + v72 + v73 + v74 + v75 + v76 + v77 + v78 + v79
        let sum_f = v80 + v81 + v82 + v83
        out[i] = mid + sum_a + sum_b + sum_c + sum_d + sum_e + sum_f
    }
}

fn main() -> i64 { return 0 }
EOF

for t in gfx908 gfx942 gfx1030 gfx1101 gfx1200; do
    d="$WORK/$t"
    mkdir -p "$d"
    "$FICSHC" -O2 --gpu=amd:$t --gpu-watchdog=1000000 --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$SRC" 2> "$d/asm.txt"
    if grep -q "offset:-" "$d/asm.txt"; then
        echo "FAIL: $t --debug-gpu=asm has wrapped negative scratch offset" >&2
        grep "offset:-" "$d/asm.txt" | head -n 5 >&2
        exit 1
    fi
    if [ "${GPU_TOOL_LLVM:-0}" = "1" ]; then
        python3 -I "$ROOT/tools/verify_amd_hsaco.py" --mcpu "$t" "$d"/*.hsaco >/dev/null
        if "$LLVM_OBJDUMP" -d --mcpu="$t" "$d"/*.hsaco | grep -q "offset:-"; then
            echo "FAIL: $t llvm-objdump has wrapped negative scratch offset" >&2
            exit 1
        fi
    fi
done
echo "  ok: big_scratch_k has 0 wrapped negative scratch offsets across gfx908/942/1030/1101/1200"

python3 -I - "$ROOT/tools" "$WORK" << 'PY'
import glob, os, struct, sys
tools, work = sys.argv[1:3]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R
import sim_amd_hsaco as S

for t in ("gfx908", "gfx942", "gfx1030", "gfx1101", "gfx1200"):
    h = sorted(glob.glob(os.path.join(work, t, "*.hsaco")))[0]
    _cpu, ks = S.parse_hsaco(h)
    sc = ks["big_scratch_k"]["scratch_bytes"]
    assert sc >= 4800, f"{t} expected scratch_bytes >= 4800, got {sc}"
    mem = S.SimMemory()
    n = 32
    inp = [(i * 11 + 3) & 0xFFFF for i in range(n)]
    p_out = mem.alloc(n * 4, tag="out")
    p_in = mem.alloc(n * 4, struct.pack(f"<{n}I", *inp), tag="in")
    p_trap = mem.alloc(64, tag="trap")
    args = R.pack_slice(p_out, n) + R.pack_slice(p_in, n) + struct.pack("<I", n)
    R.run_bin("amd", h, "big_scratch_k", (1, 1, 1), (32, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
    got = struct.unpack(f"<{n}I", mem.read_bytes(p_out, n * 4))
    for i in range(n):
        def av(k): return ((k * 7) ^ (i + 1)) & 0xFFFFFFFF
        a = (av(10) + inp[i]) & 0xFFFFFFFF
        b = (av(600) + a * 3) & 0xFFFFFFFF
        c = (av(1150) + b * 5) & 0xFFFFFFFF
        d = (av(1199) + c) & 0xFFFFFFFF
        exp = (a + b + c + d) & 0xFFFFFFFF
        assert got[i] == exp, f"{t} out[{i}]={got[i]} != {exp}"
print("  ok: big_scratch_k simulated accurately on gfx908, gfx942, gfx1030, gfx1101, gfx1200")

for t in ("gfx908", "gfx942", "gfx1030", "gfx1101", "gfx1200"):
    h = sorted(glob.glob(os.path.join(work, t, "*.hsaco")))[0]
    _cpu, ks = S.parse_hsaco(h)
    sc = ks["big_spill_scratch_k"]["scratch_bytes"]
    assert sc >= 4400, f"{t} expected big_spill_scratch_k scratch_bytes >= 4400, got {sc}"
    mem = S.SimMemory()
    n = 32
    inp = [(i * 17 + 9) & 0xFFFF for i in range(n)]
    p_out = mem.alloc(n * 4, tag="out2")
    p_in = mem.alloc(n * 4, struct.pack(f"<{n}I", *inp), tag="in2")
    p_trap = mem.alloc(64, tag="trap2")
    args = R.pack_slice(p_out, n) + R.pack_slice(p_in, n) + struct.pack("<I", n)
    R.run_bin("amd", h, "big_spill_scratch_k", (1, 1, 1), (32, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
    got = struct.unpack(f"<{n}I", mem.read_bytes(p_out, n * 4))
    M = 0xFFFFFFFF
    for i in range(n):
        b = inp[i] & M
        v = [0] * 84
        v[0] = (b + 1) & M; v[1] = (b * 3 + 2) & M; v[2] = (b * 5 + 3) & M; v[3] = (b * 7 + 4) & M
        v[4] = v[0] ^ v[1]; v[5] = v[1] ^ v[2]; v[6] = v[2] ^ v[3]; v[7] = v[3] ^ v[0]
        v[8] = (v[4] + 11) & M; v[9] = (v[5] + 13) & M; v[10] = (v[6] + 17) & M; v[11] = (v[7] + 19) & M
        v[12] = (v[8] * 3) & M; v[13] = (v[9] * 5) & M; v[14] = (v[10] * 7) & M; v[15] = (v[11] * 11) & M
        v[16] = v[12] ^ v[0]; v[17] = v[13] ^ v[1]; v[18] = v[14] ^ v[2]; v[19] = v[15] ^ v[3]
        v[20] = (v[16] + v[4]) & M; v[21] = (v[17] + v[5]) & M; v[22] = (v[18] + v[6]) & M; v[23] = (v[19] + v[7]) & M
        v[24] = v[20] ^ 23; v[25] = v[21] ^ 29; v[26] = v[22] ^ 31; v[27] = v[23] ^ 37
        v[28] = (v[24] + v[8]) & M; v[29] = (v[25] + v[9]) & M; v[30] = (v[26] + v[10]) & M; v[31] = (v[27] + v[11]) & M
        v[32] = (v[28] * 13) & M; v[33] = (v[29] * 17) & M; v[34] = (v[30] * 19) & M; v[35] = (v[31] * 23) & M
        v[36] = v[32] ^ v[12]; v[37] = v[33] ^ v[13]; v[38] = v[34] ^ v[14]; v[39] = v[35] ^ v[15]
        v[40] = (v[36] + v[16]) & M; v[41] = (v[37] + v[17]) & M; v[42] = (v[38] + v[18]) & M; v[43] = (v[39] + v[19]) & M
        v[44] = v[40] ^ 41; v[45] = v[41] ^ 43; v[46] = v[42] ^ 47; v[47] = v[43] ^ 53
        v[48] = (v[44] + v[20]) & M; v[49] = (v[45] + v[21]) & M; v[50] = (v[46] + v[22]) & M; v[51] = (v[47] + v[23]) & M
        v[52] = (v[48] * 29) & M; v[53] = (v[49] * 31) & M; v[54] = (v[50] * 37) & M; v[55] = (v[51] * 41) & M
        v[56] = v[52] ^ v[24]; v[57] = v[53] ^ v[25]; v[58] = v[54] ^ v[26]; v[59] = v[55] ^ v[27]
        v[60] = (v[56] + v[28]) & M; v[61] = (v[57] + v[29]) & M; v[62] = (v[58] + v[30]) & M; v[63] = (v[59] + v[31]) & M
        v[64] = v[60] ^ 59; v[65] = v[61] ^ 61; v[66] = v[62] ^ 67; v[67] = v[63] ^ 71
        v[68] = (v[64] + v[32]) & M; v[69] = (v[65] + v[33]) & M; v[70] = (v[66] + v[34]) & M; v[71] = (v[67] + v[35]) & M
        v[72] = (v[68] * 43) & M; v[73] = (v[69] * 47) & M; v[74] = (v[70] * 53) & M; v[75] = (v[71] * 59) & M
        v[76] = v[72] ^ v[36]; v[77] = v[73] ^ v[37]; v[78] = v[74] ^ v[38]; v[79] = v[75] ^ v[39]
        v[80] = (v[76] + v[40]) & M; v[81] = (v[77] + v[41]) & M; v[82] = (v[78] + v[42]) & M; v[83] = (v[79] + v[43]) & M
        arr550 = ((550 * 13) ^ (i + 5)) & M
        arr1099 = v[0] ^ v[80]
        mid = (arr550 + arr1099) & M
        exp = (mid + sum(v)) & M
        assert got[i] == exp, f"{t} big_spill out[{i}]={got[i]} != {exp}"
print("  ok: big_spill_scratch_k simulated accurately on gfx908, gfx942, gfx1030, gfx1101, gfx1200")
PY

if [ "${GPU_TOOL_LLVM:-0}" != "1" ]; then
    gpu_skip tools "verify_amd_hsaco/llvm-objdump scratch check" "LLVM 20+ tools missing" || true
fi
gpu_summary
