#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# G7 (K6): @coop_mma is collective across the workgroup. Every work-item calls it with the same arguments and D is
# visible to the whole workgroup after @barrier_workgroup(), whatever the workgroup size. On AMD the matrix-unit targets
# (gfx90a/942/950 MFMA, gfx11/gfx12 WMMA in wave32 and wave64) ran the instruction in every wave with the lanes that had
# a work-item: a workgroup smaller than the wave fed garbage fragment lanes and lost rows of D, and several waves
# raced on an in-place accumulator (c == d), each adding A * B again. Subgroup 0 now runs it alone, with EXEC = all
# lanes (a whole-wave region); the other waves skip it. NVIDIA (SASS and PTX) had the same race and ran HMMA /
# mma.sync with partial warps; warp 0 now runs it, and a workgroup without a full warp uses the per-element loop. On
# Vulkan 1.4 subgroup 0 runs the cooperative-matrix ops, and the runtime launches such a module only with a workgroup X
# that is a multiple of the subgroup size.
#
#   1. tests/gpu/k6_coop_wg.fsc and its wave64 form (every kernel subgroup_size = 64) compile for
#      gfx908/90a/942/950/1030/1101/1200 at -O0 and -O2, with and without --gpu-watchdog; verify_amd_hsaco --listing
#      passes every code object (check 9: no hazard left).
#   2. In every listing of a matrix-unit target, each v_mfma/v_wmma sits inside a whole-wave region (after
#      `s_mov exec, -1`), and its VGPRs are never written by per-lane code of the same kernel.
#   3. Simulator: every kernel exact (D and every invocation's copy of it) on each target, wave32 and wave64, -O0/-O2.
#      Before (7e8596e), -O2 wave32: 8 of the 9 kernels wrong on gfx90a/942/950 (all but cw64) and on gfx1101/1200
#      (all but cw32), e.g. cw16 all 1024 elements NaN, cw128 A * B added more than once. BASE (26.3.1.0) does not
#      compile the file (its post-RA check rejects cw16: "use of potentially uninitialized physical SGPR").
#   4. Simulator: a lane of subgroup 0 that trapped before the call (Strategy B): the launch reports the trap.
#   5. Live gfx1101 via ROCr (wave32 and wave64, -O0 and -O2): every kernel matches the host. Before (7e8596e) the
#      wave32 build got cw16 and cw4x4 wrong (512 elements each), the wave64 build cw16, cw32, cw48 and cw4x4.
#   6. NVIDIA SASS simulator (sm_61/70/75/80/89/90/100/120, -O0/-O2): every kernel exact. HMMA (sm_75+) runs in warp 0;
#      cw16 and cw4x4 (under 32 work-items) use the per-element loop; cwdyn chooses by its launch size. Before
#      (7e8596e), -O2: 8 of the 9 kernels wrong on sm_75/80/90/120 (all but cw32).
#   7. PTX (sm_70/75/80/90): mma.sync only in kernels with a full warp 0, and tools/sim_nv_ptx.py (a PTX interpreter;
#      there is no ptxas here) gets every kernel exact. Before (7e8596e), sm_80: a partial warp reaches mma.sync in
#      cw16, cw48, cw4x4 and cwdyn (undefined on hardware), and cw64/96/128/16x6 are wrong (warps race on c == d).
#   8. SPIR-V: the vulkan1.3 and vulkan1.4 modules pass spirv-val; in each Vulkan 1.4 module the one cooperative-matrix
#      multiply sits in the block entered on SubgroupId == 0; the 1.3 modules use no cooperative matrix.
#   9. Live Vulkan with the validation layer (hardware, then lavapipe). A Vulkan 1.4 cooperative-matrix module needs a
#      workgroup X that is a multiple of the subgroup size (VUID-VkPipelineShaderStageCreateInfo-module-08987); for an X
#      that is not, the runtime (1) asks for a subgroup size that divides X, else (2) runs the bundle's Vulkan 1.3
#      module, else (3) returns GPU_ERR_CONFIG (-6) with a message; FICSH_GPU_DEBUG=1 notes (1) and (2). The path each
#      kernel must take follows from the device's subgroup sizes (the "k6 caps" line); checked for vulkan:1.3,1.4 and
#      vulkan:1.4-only builds, with @kernel(subgroup_size = 32), with subgroup size control hidden
#      (FICSH_TEST_VK_HIDE=sgctrl) and at Vulkan 1.3; validation clean. Before (7e8596e), RADV 1.4: 08987 for 7 kernels
#      and cw16, cw48 and cw4x4 wrong.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

SRC="$ROOT/tests/gpu/k6_coop_wg.fsc"
TARGETS="gfx908 gfx90a gfx942 gfx950 gfx1030 gfx1101 gfx1200"
MMA_TARGETS="gfx90a gfx942 gfx950 gfx1101 gfx1200"
python3 -I - "$ROOT/tools" "$WORK" << 'PY'
import sys
sys.path.insert(0, sys.argv[1])
import run_gpu_isa_sim as R
R.coop_wg_wave64_src(sys.argv[2], "w64")
PY
SRC64="$WORK/k6_coop_wg_w64.fsc"

cat > "$WORK/cw_trap.fsc" << 'FSC'
import std.gpu

@kernel(workgroup = [32, 1, 1])
fn cw_trap(a: *const global u16, b: *const global u16, c: *const global f32, d: *global f32, probe: []global u32, bad: u32) {
    let l = @local_id_x()
    var idx = l
    if l == 5u32 { idx = l + bad }
    probe[idx] = l
    @barrier_workgroup()
    @coop_mma_16x16x16_f16_f32(a, b, c, d, 16u32)
}

fn main() -> i32 { return 0i32 }
FSC

# 1. compile
for t in $TARGETS; do
    for w in w32 w64; do
        src="$SRC"
        [ "$w" = w64 ] && src="$SRC64"
        [ "$w" = w64 ] && [ "${t#gfx9}" != "$t" ] && continue  # CDNA is wave64 already
        for o in O0 O2; do
            for g in wd nowd; do
                d="$WORK/$w-$o-$g/$t"
                mkdir -p "$d"
                wd=""
                [ "$g" = wd ] && wd="--gpu-watchdog=1000000"
                "$FICSHC" -$o -I "$ROOT" --gpu=amd:$t $wd --debug-gpu=asm --gpu-emit-only --gpu-emit-dir="$d" "$src" \
                    2> "$d/err.txt" > /dev/null ||
                    fail "k6_coop_wg.fsc ($w) does not compile (-$o $g, $t): $(grep -v '^===\|^BB\|^    ' "$d/err.txt" | head -n 3)"
            done
        done
    done
done
echo "  ok: k6_coop_wg.fsc compiles for $TARGETS (wave32 and wave64 on RDNA; -O0, -O2, with and without --gpu-watchdog)"

# 2. the matrix instruction runs in a whole-wave region whose VGPRs no per-lane code writes
python3 -I - "$WORK" "$MMA_TARGETS" << 'PY'
import os, re, sys
work, targets = sys.argv[1], sys.argv[2].split()
VREG = re.compile(r"^v(\d+)$|^v\[(\d+):(\d+)\]$")

def vregs(op):
    m = VREG.match(op)
    if not m:
        return set()
    if m.group(1) is not None:
        return {int(m.group(1))}
    return set(range(int(m.group(2)), int(m.group(3)) + 1))

def kernels(path):
    """{kernel: [whole-wave VGPR writes, per-lane VGPR writes, matrix ops in a whole-wave region, matrix ops outside]}"""
    out, name = {}, None
    for line in open(path, encoding="utf-8", errors="replace"):
        m = re.match(r"=== GPU ASM: (\w+) \[amd ", line)
        if m:
            name = m.group(1)
            out[name] = [set(), set(), 0, 0]
            mode, first_exec, bb = "lane", True, -1
            continue
        if name is None:
            continue
        m = re.match(r"BB(\d+):", line)
        if m:
            bb, mode = int(m.group(1)), "lane"
            continue
        if not line.startswith("    "):
            continue
        parts = line.split("//")[0].split(None, 1)
        if not parts:
            continue
        mn = parts[0]
        ops = [x.strip() for x in parts[1].split(",")] if len(parts) > 1 else []
        if (ops and ops[0] in ("exec", "exec_lo")) or "saveexec" in mn:
            if mn.startswith("s_mov") and ops[1] == "-1":
                mode = "lane" if (first_exec and bb == 0) else "wwm"  # the entry block's lane id is not one
            elif mn.startswith("s_mov") and ops[1] == "1":
                mode = "lane0"  # SGPR spill or the watchdog trip: lane 0 only
            else:
                mode = "lane"
            first_exec = False
            continue
        if mn.startswith("v_mfma") or mn.startswith("v_wmma"):
            out[name][2 if mode == "wwm" else 3] += 1
        writes = (mn.startswith("v_") or (mn.startswith("ds_") and "store" not in mn) or
                  ("_load" in mn and not mn.startswith("s_")))
        if not writes or not ops or mode == "lane0":
            continue
        out[name][0 if mode == "wwm" else 1].update(vregs(ops[0]))
    return out

n = 0
for t in targets:
    for b in sorted(os.listdir(work)):
        p = os.path.join(work, b, t, "err.txt")
        if not os.path.isfile(p):
            continue
        ks = kernels(p)
        assert len(ks) == 9, f"{b} {t}: {sorted(ks)}"
        for k, (ww, pl, mma_in, mma_out) in ks.items():
            assert mma_in == 1 and mma_out == 0, f"{b} {t} {k}: {mma_in} matrix op(s) in a whole-wave region, {mma_out} outside"
            both = sorted(ww & pl)
            assert not both, f"{b} {t} {k}: v{both} written both with EXEC = all lanes and by per-lane code"
            n += 1
print(f"  ok: {n} kernel listings: the matrix op runs with EXEC = all lanes, in VGPRs no per-lane code writes")
PY

if gpu_tool llvm "G7 verify_amd_hsaco / simulator"; then
    # 1b. verifier
    for d in "$WORK"/w*-*/gfx*; do
        req=""
        case "$d" in *-wd/*) req="--require-watchdog" ;; esac
        python3 -I "$ROOT/tools/verify_amd_hsaco.py" $req --listing "$d/err.txt" "$d"/*.hsaco > "$WORK/verify.txt" 2>&1 ||
            fail "$d: verify_amd_hsaco: $(tail -n 6 "$WORK/verify.txt")"
    done
    echo "  ok: verify_amd_hsaco --listing passes every code object"

    # 3./4. simulator
    python3 -I - "$ROOT/tools" "$FICSHC" "$WORK/sim" "$TARGETS" "$SRC64" "$WORK/cw_trap.fsc" << 'PY'
import os, struct, sys
tools, ficshc, tmp, targets, src64, trap_src = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4].split(), sys.argv[5], sys.argv[6]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R
import sim_amd_hsaco
os.makedirs(tmp, exist_ok=True)
runs = 0
for t in targets:
    for w in ("w32", "w64"):
        if w == "w64" and t.startswith("gfx9"):
            continue
        for fl in (["-O0"], ["-O2"]):
            try:
                R.test_coop_wg(ficshc, "amd", t, tmp, fl + ["-I", os.path.dirname(tools)], f"cw{w}{fl[0]}",
                               src=src64 if w == "w64" else None)
            except AssertionError as e:
                sys.exit(f"FAIL: simulator {t} {w} {fl[0]}: {e}")
            runs += 1
print(f"  ok: simulator: {len(R.COOP_WG_KERNELS)} kernels exact in {runs} builds ({' '.join(targets)}; wave32 and wave64; -O0/-O2)")

# a lane of subgroup 0 that trapped before the call
af = [((r * 2 + c) % 5) * 0.5 - 0.5 for r in range(16) for c in range(16)]
bf = [((c + r * 3) % 4) * 0.5 for r in range(16) for c in range(16)]
hc = [(r * 3 + c) * 0.125 for r in range(16) for c in range(16)]
want = [hc[r * 16 + c] + sum(af[r * 16 + k] * bf[k * 16 + c] for k in range(16)) for r in range(16) for c in range(16)]
for t in targets:
    bpath = R.compile_gpu(ficshc, f"amd:{t}", trap_src, os.path.join(tmp, f"trap_{t}"), watchdog=False)
    for bad in (0, 1000):
        mem = R.make_mem("amd")
        pa = mem.alloc(512, struct.pack("<256H", *[R.f32_to_f16_simple(v) for v in af]))
        pb = mem.alloc(512, struct.pack("<256H", *[R.f32_to_f16_simple(v) for v in bf]))
        pc = mem.alloc(1024, struct.pack("<256f", *hc))
        pd = mem.alloc(1024, struct.pack("<256f", *([-1.0] * 256)))
        pp = mem.alloc(32 * 4)
        pt = mem.alloc(64)
        R.run_bin("amd", bpath, "cw_trap", (1, 1, 1), (32, 1, 1), mem,
                  struct.pack("<QQQQ", pa, pb, pc, pd) + R.pack_slice(pp, 32) + struct.pack("<I", bad), trap_addr=pt, has_traps=True)
        got = struct.unpack("<256f", mem.read_bytes(pd, 1024))
        if bad:
            assert mem.read_u(pt, 4) != 0, f"{t} cw_trap: the out-of-bounds store did not trap"
        else:
            assert mem.read_u(pt, 4) == 0, f"{t} cw_trap: unexpected trap"
            assert list(got) == want, f"{t} cw_trap: wrong D without a trap"
print(f"  ok: simulator: a trap in subgroup 0 before the call is reported; without it D is exact ({' '.join(targets)})")
PY
fi

# 5. live
live() { # live <what> <binary> <env...>
    local what="$1" bin="$2"
    shift 2
    set +e
    env "$@" timeout 120 "$bin" > "$WORK/live.out" 2> "$WORK/live.err"
    local rc=$?
    set -e
    [ "$rc" = 0 ] || fail "$what exited $rc: $(head -c 900 "$WORK/live.out" "$WORK/live.err")"
    grep -q "^PASS k6_coop_wg backend=" "$WORK/live.out" || fail "$what: $(head -c 900 "$WORK/live.out" "$WORK/live.err")"
}
if gpu_has amd "G7 live ROCr gfx1101"; then
    for w in w32 w64; do
        src="$SRC"
        [ "$w" = w64 ] && src="$SRC64"
        for o in O0 O2; do
            "$FICSHC" -$o -I "$ROOT" --gpu=amd:gfx1101 "$src" -o "$WORK/cw_amd_$w$o" 2> "$WORK/build.err" ||
                fail "k6_coop_wg live build ($w -$o): $(head -n 3 "$WORK/build.err")"
            live "k6_coop_wg on amd ($w -$o)" "$WORK/cw_amd_$w$o" FICSH_GPU_BACKEND=amd
        done
    done
    echo "  ok: live gfx1101 (ROCr; wave32 and wave64; -O0 and -O2): all 9 kernels match the host"
fi

# 6. NVIDIA SASS simulator
python3 -I - "$ROOT/tools" "$FICSHC" "$WORK/nv" << 'PY'
import os, sys
tools, ficshc, tmp = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R
os.makedirs(tmp, exist_ok=True)
sms = ["sm_61", "sm_70", "sm_75", "sm_80", "sm_89", "sm_90", "sm_100", "sm_120"]
for sm in sms:
    for fl in ("-O0", "-O2"):
        try:
            R.test_coop_wg(ficshc, "nvidia", sm, tmp, [fl, "-I", os.path.dirname(tools)], f"cw{fl}")
        except AssertionError as e:
            sys.exit(f"FAIL: NVIDIA simulator {sm} {fl}: {e}")
print(f"  ok: NVIDIA simulator: {len(R.COOP_WG_KERNELS)} kernels exact on {' '.join(sms)} (-O0/-O2)")
PY

# 7. PTX: the mma.sync sits in warp 0 only, and the interpreter gets the exact D
for sm in 70 75 80 90; do
    d="$WORK/ptx$sm"
    mkdir -p "$d"
    "$FICSHC" -O2 -I "$ROOT" --gpu=nvidia-ptx:sm_$sm --gpu-emit-only --gpu-emit-dir="$d" "$SRC" 2> "$d/err.txt" > /dev/null ||
        fail "k6_coop_wg.fsc does not compile for nvidia-ptx:sm_$sm: $(head -n 3 "$d/err.txt")"
done
python3 -I - "$ROOT/tools" "$WORK" << 'PY'
import glob, os, re, struct, sys
tools, work = sys.argv[1], sys.argv[2]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R
import sim_nv_ptx as P
nt, ld = 2, 32
nn = ld * ld
av = [((r * 2 + c) % 5) * 0.5 - 0.5 for r in range(ld) for c in range(ld)]
bv = [((c + r * 3) % 4) * 0.5 for r in range(ld) for c in range(ld)]
cv = [(i % 17) * 0.125 for i in range(nn)]
ref = [cv[r * ld + c] + sum(av[r * ld + p] * bv[p * ld + c] for p in range(ld)) for r in range(ld) for c in range(ld)]
for sm in (70, 75, 80, 90):
    files = glob.glob(os.path.join(work, f"ptx{sm}", "*.ptx"))
    assert len(files) == 1, f"sm_{sm}: {files}"
    text = open(files[0], encoding="utf-8").read()
    ks = P.parse_ptx(text)
    # Exercise both dynamic paths with nonzero Y and Z thread indices.
    shapes = [(kn, wx, wy, 1) for kn, wx, wy in R.COOP_WG_KERNELS]
    shapes.extend([("cwdyn", 4, 2, 2), ("cwdyn", 4, 4, 4)])
    for kn, wx, wy, wz in shapes:
        body = text.split(f".entry {kn}(", 1)[1].split(".entry ", 1)[0]
        n_mma = len(re.findall(r"\bmma\.sync\.aligned\.", body))
        # sm_70 has no mma.sync for f16 -> f32 at this shape; a workgroup of under 32 work-items has no full warp
        want = 0 if sm < 75 or (kn != "cwdyn" and wx * wy * wz < 32) else (4 if sm == 75 else 2)
        assert n_mma == want, f"sm_{sm} {kn}: {n_mma} mma.sync, want {want}"
        k = ks[kn]
        mem = R.make_mem("nvidia")
        pt = mem.alloc(64)
        pa = mem.alloc(nn * 2, struct.pack(f"<{nn}H", *[R.f32_to_f16_simple(v) for v in av]))
        pb = mem.alloc(nn * 2, struct.pack(f"<{nn}H", *[R.f32_to_f16_simple(v) for v in bv]))
        pc = mem.alloc(nn * 4, struct.pack(f"<{nn}f", *cv))
        pd = mem.alloc(nn * 4, struct.pack(f"<{nn}f", *([-12345.0] * nn)))
        po = mem.alloc(nn * 4, struct.pack(f"<{nn}f", *([-777.0] * nn)))
        user = struct.pack("<QQQQQI", pa, pb, pc, pd, po, nt)
        buf = bytearray(k.param_size)
        for name, off, sz in k.params:
            if name.startswith("__fp"):
                uoff = int(name[4:]) * 8
                buf[off:off + sz] = user[uoff:uoff + sz]
            elif name == "__ficsh_trap":
                struct.pack_into("<Q", buf, off, pt)
            elif name == "__ficsh_impl":
                struct.pack_into("<6I", buf, off, wx, wy, wz, nt, nt, 1)
        try:
            P.run_kernel(text, kn, (nt, nt, 1), (wx, wy, wz), mem, bytes(buf))
        except P.PtxError as e:
            sys.exit(f"FAIL: PTX sm_{sm} {kn}: {e}")
        assert mem.read_u(pt, 4) == 0, f"sm_{sm} {kn}: unexpected trap"
        gd = struct.unpack(f"<{nn}f", mem.read_bytes(pd, nn * 4))
        go = struct.unpack(f"<{nn}f", mem.read_bytes(po, nn * 4))
        bad = [i for i in range(nn) if gd[i] != ref[i] or go[i] != ref[i]]
        assert not bad, f"PTX sm_{sm} {kn} ({wx}x{wy}x{wz}): {len(bad)} wrong, e.g. [{bad[0]}] d {gd[bad[0]]} out {go[bad[0]]} != {ref[bad[0]]}"
print(f"  ok: PTX sm_70/75/80/90: mma.sync only where a full warp 0 exists; {len(shapes)} launches exact in tools/sim_nv_ptx.py")
PY

# 8. SPIR-V: valid; on Vulkan 1.4 the cooperative-matrix multiply runs under SubgroupId == 0
if gpu_tool spirv "G7 spirv-val / spirv-dis"; then
    for v in 1.3 1.4; do
        d="$WORK/spv$v"
        mkdir -p "$d"
        "$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:$v --gpu-emit-only --gpu-emit-dir="$d" "$SRC" 2> "$d/err.txt" > /dev/null ||
            fail "k6_coop_wg.fsc does not compile for vulkan:$v: $(head -n 3 "$d/err.txt")"
        for f in "$d"/*.spv; do
            spirv-val --target-env vulkan$v "$f" > "$d/val.txt" 2>&1 || fail "spirv-val vulkan$v $(basename "$f"): $(head -c 600 "$d/val.txt")"
            spirv-dis "$f" -o "${f%.spv}.dis"
        done
    done
    python3 -I - "$WORK" << 'PY'
import glob, os, re, sys
work = sys.argv[1]
n = 0
for f in sorted(glob.glob(os.path.join(work, "spv1.3", "*.dis"))):
    module = open(f).read()
    assert "OpCooperativeMatrix" not in module, f"{f}: Vulkan 1.3 module uses cooperative matrices"
    # A batch shares one B operand across independent output rows. An
    # irregular or dynamic group still needs a per-element tail check.
    name = os.path.basename(f).split(".")[0]
    rows = {"cw16": 4, "cw4x4": 4, "cw32": 4, "cw64": 4, "cw128": 2}.get(name, 1)
    fmas = [line.split()[-3:] for line in module.splitlines() if " Fma " in line]
    assert len(fmas) == rows and len({b for a, b, c in fmas}) == 1, (name, fmas)
    assert len({a for a, b, c in fmas}) == len({c for a, b, c in fmas}) == rows, (name, fmas)
for f in sorted(glob.glob(os.path.join(work, "spv1.4", "*.dis"))):
    lines = [l.strip() for l in open(f)]
    m = [re.match(r"OpDecorate (%\S+) BuiltIn SubgroupId$", l) for l in lines]
    sg_var = next(x.group(1) for x in m if x)
    loads = {l.split()[0] for l in lines if re.match(rf"%\S+ = OpLoad %\S+ {re.escape(sg_var)}$", l)}
    is0 = {l.split()[0] for l in lines
           if re.match(r"%\S+ = OpIEqual %\S+ (%\S+) %uint_0$", l) and l.split()[4] in loads}
    mul = [i for i, l in enumerate(lines) if "OpCooperativeMatrixMulAddKHR" in l]
    assert len(mul) == 1, f"{f}: {len(mul)} cooperative-matrix multiplies"
    lab = next(lines[j].split()[0] for j in range(mul[0], -1, -1) if lines[j].endswith("= OpLabel"))
    br = [l for l in lines if l.startswith("OpBranchConditional ") and l.split()[2] == lab]
    assert len(br) == 1 and br[0].split()[1] in is0, f"{f}: the multiply's block {lab} is not entered on SubgroupId == 0: {br}"
    for j in range(mul[0], len(lines)):  # the block ends without leaving subgroup 0's branch early
        if lines[j].startswith(("OpBranch ", "OpReturn", "OpKill", "OpUnreachable", "OpBranchConditional")):
            assert lines[j].startswith("OpBranch "), f"{f}: {lines[j]}"
            break
    n += 1
print(f"  ok: spirv-val (vulkan1.3, vulkan1.4); {n} Vulkan 1.4 kernels multiply only under SubgroupId == 0")
PY
fi

# 9. live Vulkan: the subgroup size, Vulkan 1.3 fallback and GPU_ERR_CONFIG order for workgroups whose X is not a
#    multiple of the subgroup size, with the validation layer on (and with subgroup size control hidden)
python3 -I - "$SRC" "$WORK/k6_sg32.fsc" << 'PY'
import sys
s = open(sys.argv[1]).read()
n1, n2 = s.count("])\nfn cw"), s.count("@kernel\nfn cwdyn")
assert n1 == 8 and n2 == 1, (n1, n2)
s = s.replace("])\nfn cw", "], subgroup_size = 32)\nfn cw").replace("@kernel\nfn cwdyn", "@kernel(subgroup_size = 32)\nfn cwdyn")
open(sys.argv[2], "w").write(s)
PY
vk_check() { # vk_check <what> <out> <err> <has 1.3 module: 0|1> <required subgroup size: 0 or N>
    python3 -I - "$@" << 'PY'
import re, sys
what, out, err, has13, req = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4] == "1", int(sys.argv[5])
o = open(out, errors="replace").read()
e = open(err, errors="replace").read()
X = {"cw16": 16, "cw32": 32, "cw48": 48, "cw64": 64, "cw96": 96, "cw128": 128, "cw16x6": 16, "cw4x4": 4, "cwdyn": 80}
m = re.search(r"^k6 caps api=1\.(\d+) sg=(\d+) min=(\d+) max=(\d+) sgctrl=(\d) coop=(\d)$", o, re.M)
assert m, f"{what}: no caps line: {o[:400]}"
api, sg, mn, mx, ctrl, coop = (int(x) for x in m.groups())
res = {k: (int(rc), int(bad)) for k, rc, bad in re.findall(r"^k6 (\w+) wg=\S+ rc=(-?\d+) bad=(\d+)", o, re.M)}
assert set(res) == set(X), f"{what}: kernels {sorted(res)}"
size_note = dict(re.findall(r"note: kernel '(\w+)' workgroup X \d+ .*running it with (\d+)-lane subgroups", e))
old_note = set(re.findall(r"note: kernel '(\w+)' workgroup X \d+ .*running its Vulkan 1\.3 module", e))
rejected = set(re.findall(r"@gpu_launch rejected: kernel '(\w+)' workgroup \S+ grid \S+: workgroup X \d+ is not a multiple", e))

def plan(x):
    """What the runtime must do with a Vulkan 1.4 cooperative-matrix module (std/gpu.fsc gpu_vk_coop_x_fit)."""
    if req:
        if not ((ctrl and mn <= req <= mx) or mn == req == mx):
            return ("unsupported", 0)
        eff = req
    else:
        eff = mx if ctrl and mx > sg else sg
    if x % eff == 0:
        return ("direct", 0)
    if not req and ctrl:
        s = mx
        while s >= mn and s > 0:
            if x % s == 0:
                return ("size", s)
            s //= 2
    return ("older", 0)

seen = {}
for k, x in X.items():
    rc, bad = res[k]
    p, s = plan(x) if (coop and api >= 4) else ("older" if has13 else "none", 0)
    tag = {"direct": "cooperative matrices", "size": "another subgroup size", "older": "Vulkan 1.3 module",
           "unsupported": "GPU_ERR_UNSUPPORTED", "none": "GPU_ERR_UNSUPPORTED"}[p]
    if p == "older" and not has13:
        tag = "GPU_ERR_CONFIG"
    seen[tag] = seen.get(tag, 0) + 1
    if p == "unsupported" or p == "none":
        assert rc == -4, f"{what} {k}: rc {rc}, want GPU_ERR_UNSUPPORTED"
        continue
    if p == "older" and not has13:
        assert rc == -6 and k in rejected, f"{what} {k} (X {x}): rc {rc}, want GPU_ERR_CONFIG with its message"
        continue
    assert rc == 0 and bad == 0, f"{what} {k} (X {x}, {p}): rc {rc} bad {bad}"
    assert k not in rejected
    if p == "size":
        assert size_note.get(k) == str(s), f"{what} {k}: want the {s}-lane note, got {size_note.get(k)}"
    else:
        assert k not in size_note, f"{what} {k}: unexpected size note"
    if p == "older" and coop and api >= 4:
        assert k in old_note, f"{what} {k}: no Vulkan 1.3 module note"
    else:
        assert k not in old_note, f"{what} {k}: unexpected Vulkan 1.3 module note"
print(f"  ok: {what}: subgroup {sg} ({mn}..{mx}, size control {ctrl}, cooperative matrix {coop}): " +
      ", ".join(f"{v} {k}" for k, v in sorted(seen.items())))
PY
}
vk_run() { # vk_run <what> <binary> <has13> <req> <env...>
    local what="$1" bin="$2" has13="$3" req="$4"
    shift 4
    set +e
    env "$@" FICSH_GPU_VK_VALIDATE=1 FICSH_GPU_DEBUG=1 timeout 120 "$bin" > "$WORK/vk.out" 2> "$WORK/vk.err"
    set -e
    gpu_vk_val_clean "$what" "$WORK/vk.out" "$WORK/vk.err" || exit 1
    vk_check "$what" "$WORK/vk.out" "$WORK/vk.err" "$has13" "$req" || fail "$what: $(head -c 900 "$WORK/vk.out")"
}
if gpu_has vulkan "G7 live hardware Vulkan with validation" validate; then
    for s in k6:"$SRC":0 k6_sg32:"$WORK/k6_sg32.fsc":32; do
        n="${s%%:*}"; r="${s##*:}"; f="${s#*:}"; f="${f%:*}"
        "$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:1.3,vulkan:1.4 "$f" -o "$WORK/${n}_b" 2> "$WORK/build.err" ||
            fail "$n vulkan:1.3,vulkan:1.4 build: $(head -n 3 "$WORK/build.err")"
        "$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:1.4 "$f" -o "$WORK/${n}_a" 2> "$WORK/build.err" ||
            fail "$n vulkan:1.4 build: $(head -n 3 "$WORK/build.err")"
        vk_run "$n vulkan:1.3+1.4 on Vulkan 1.4" "$WORK/${n}_b" 1 "$r" FICSH_GPU_BACKEND=vulkan FICSH_GPU_VK_VERSION=1.4
        vk_run "$n vulkan:1.4 only on Vulkan 1.4" "$WORK/${n}_a" 0 "$r" FICSH_GPU_BACKEND=vulkan FICSH_GPU_VK_VERSION=1.4
    done
    gpu_vk_hide_layer "$WORK/layer" || exit 1
    vk_run "k6 vulkan:1.3+1.4, size control hidden" "$WORK/k6_b" 1 0 $GPU_VK_HIDE_ENV FICSH_TEST_VK_HIDE=sgctrl \
        FICSH_GPU_BACKEND=vulkan FICSH_GPU_VK_VERSION=1.4
    vk_run "k6 vulkan:1.4 only, size control hidden" "$WORK/k6_a" 0 0 $GPU_VK_HIDE_ENV FICSH_TEST_VK_HIDE=sgctrl \
        FICSH_GPU_BACKEND=vulkan FICSH_GPU_VK_VERSION=1.4
    vk_run "k6 vulkan:1.3+1.4 on Vulkan 1.3" "$WORK/k6_b" 1 0 FICSH_GPU_BACKEND=vulkan FICSH_GPU_VK_VERSION=1.3
fi
if gpu_has lavapipe "G7 live lavapipe with validation" validate; then
    [ -x "$WORK/k6_b" ] || "$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:1.3,vulkan:1.4 "$SRC" -o "$WORK/k6_b"
    vk_run "k6 vulkan:1.3+1.4 on lavapipe" "$WORK/k6_b" 1 0 FICSH_GPU_BACKEND=lavapipe FICSH_GPU_VK_VERSION=1.4
fi

gpu_summary
echo "PASS: test_g7_coop_collective.sh (G7)"
