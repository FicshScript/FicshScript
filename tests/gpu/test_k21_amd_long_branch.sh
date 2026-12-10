#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# K21: AMD long branches. A SOPP branch reaches +-32768 dwords (128 KiB); a kernel whose branches go further
# used to fail with "AMDGPU branch target out of 16-bit SOPP range". Such branches are now relaxed to
# s_getpc_b64 / s_add_u32 / s_addc_u32 / s_setpc_b64 (conditional ones behind an inverted short s_cbranch).
#
#   1. lb_big (> 128 KiB loop body, if/else arms and trap paths) compiles for gfx908/90a/942/950/1030/1101/1200,
#      reports long branches, passes verify_amd_hsaco (which resolves every s_setpc_b64 to an instruction of the
#      kernel), matches llvm-objdump instruction by instruction, and simulates exactly (in-bounds and trapping).
#   2. --debug-gpu=long-branch relaxes every branch of lb_small: forward/backward, taken across the simulator's
#      4 GiB code-address split. lb_sgpr (60 live u64 uniforms) spills SGPRs, so its spill temps occupy the top
#      of the SGPR file and no free pair is left: it is recompiled with the top pair of the register allocator's
#      pool kept free (s[92:93] on gfx9, s[96:97] on gfx10+) and simulated on every generation.
#   3. Live on gfx1101 via ROCr (skipped without a device).

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

NA=420; NB=400; NC=400
python3 -I - "$WORK" "$NA" "$NB" "$NC" << 'PY'
import os, sys
work = sys.argv[1]
na, nb, nc = (int(x) for x in sys.argv[2:5])

def chain(cnt, mul0, ind, use_r):
    r = " + r" if use_r else ""
    return "\n".join(f"{ind}acc = acc * {mul0 + 2 * k}u32 + data[(i{r} + {k}u32) & 1023u32] ^ (acc >> 3u32)"
                     for k in range(cnt))

def chain_kernel(name, a, b, c):
    ind = " " * 12
    return f"""@kernel(workgroup = [64, 1, 1])
fn {name}(out: []global u32, data: []const global u32, n: u32, reps: u32) {{
    let i = @global_id_x()
    var acc: u32 = i + 1u32
    if i < n {{
        var r: u32 = 0u32
        while r < reps {{
{chain(a, 3, ind, True)}
            r += 1u32
        }}
        if (acc & 1u32) == 0u32 {{
{chain(b, 5, ind, False)}
        }} else {{
{chain(c, 7, ind, False)}
        }}
    }}
    out[i] = acc
}}
"""

NS = 60  # 60 live u64 uniform values: more SGPRs than gfx9 has
def sgpr_kernel():
    defs = "\n".join(f"    let a{k} = (n as u64) * {2 * k + 3}u64 + {7 * k + 1}u64" for k in range(NS))
    x = " ^ ".join(f"a{k}" for k in range(NS))
    return f"""@kernel(workgroup = [64, 1, 1])
fn lb_sgpr(out: []global u32, data: []const global u32, n: u32, reps: u32) {{
    let i = @global_id_x()
{defs}
    var acc: u32 = i
    var r: u32 = 0u32
    while r < reps {{
        acc = acc * 3u32 + data[(i + r) & 1023u32]
        r += 1u32
    }}
    out[i] = acc + (({x}) & 0xFFFFFFFFu64) as u32
}}
"""

HOST_COMMON = """
fn ref_chain(i: u32, n: u32, reps: u32, data: []u32, a: u32, b: u32, c: u32) -> u32 {
    var acc: u32 = i + 1u32
    if i < n {
        var r: u32 = 0u32
        while r < reps {
            var k: u32 = 0u32
            while k < a {
                acc = acc * (3u32 + 2u32 * k) + data[((i + r + k) & 1023u32) as i64] ^ (acc >> 3u32)
                k += 1u32
            }
            r += 1u32
        }
        var m0: u32 = 5u32
        var cnt: u32 = b
        if (acc & 1u32) != 0u32 { m0 = 7u32; cnt = c }
        var k: u32 = 0u32
        while k < cnt {
            acc = acc * (m0 + 2u32 * k) + data[((i + k) & 1023u32) as i64] ^ (acc >> 3u32)
            k += 1u32
        }
    }
    return acc
}

fn check(name: *const u8, got: []u32, want: []u32) -> i64 {
    var bad: i64 = 0
    for k in 0..128 { if got[k] != want[k] { bad += 1 } }
    if bad != 0 { io_print("BAD "); io_print(name); io_print(" mismatches="); io_print_i64(bad); io_println("") }
    return bad
}
"""

MAIN_HEAD = """
fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { io_eprintln("SKIP: no GPU device"); return 77 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    let n = 40u32
    let reps = 2u32
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 2u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    let pd = heap_alloc(1024 * 4); defer heap_free(pd)
    let po = heap_alloc(128 * 4); defer heap_free(po)
    let pw = heap_alloc(128 * 4); defer heap_free(pw)
    let hd = (pd as *u32)[0..1024]
    let ho = (po as *u32)[0..128]
    let hw = (pw as *u32)[0..128]
    for k in 0..1024 { hd[k] = (k as u32) * 2654435761u32 + 12345u32 }
    var dd = gpu_alloc[u32](&dev, 1024); defer gpu_free(&dev, &dd)
    var dout = gpu_alloc[u32](&dev, 128); defer gpu_free(&dev, &dout)
    if gpu_upload(&q, &dd, hd) != GPU_OK { return 2 }
    var bad: i64 = 0
"""

def launch(kname, ref_call):
    return f"""    for k in 0..128 {{ ho[k] = 0xEEEEEEEEu32; hw[k] = {ref_call} }}
    if gpu_upload(&q, &dout, ho) != GPU_OK {{ return 2 }}
    let rc_{kname} = @gpu_launch(&q, cfg, {kname}, gpu_slice(&dout), gpu_slice(&dd), n, reps)
    if rc_{kname} != GPU_OK {{ io_print("launch rc="); io_print_i64(rc_{kname}); io_println(""); return 3 }}
    if gpu_download(&q, ho, &dout) != GPU_OK {{ return 4 }}
    bad += check("{kname}", ho, hw)
"""

MAIN_TAIL = """    if bad != 0 { return 1 }
    io_println("ok")
    return 0
}
"""

HDR = "import std.io\nimport std.mem\nimport std.gpu\n\n"
with open(os.path.join(work, "big.fsc"), "w") as f:
    f.write(HDR + chain_kernel("lb_big", na, nb, nc) + HOST_COMMON + MAIN_HEAD +
            launch("lb_big", f"ref_chain(k as u32, n, reps, hd, {na}u32, {nb}u32, {nc}u32)") + MAIN_TAIL)
with open(os.path.join(work, "small.fsc"), "w") as f:
    f.write(HDR + chain_kernel("lb_small", 3, 2, 2) + HOST_COMMON + MAIN_HEAD +
            launch("lb_small", "ref_chain(k as u32, n, reps, hd, 3u32, 2u32, 2u32)") + MAIN_TAIL)
with open(os.path.join(work, "sgpr.fsc"), "w") as f:
    f.write("import std.gpu\n\n" + sgpr_kernel() + "\nfn main() -> i64 { return 0 }\n")
PY

TARGETS="gfx908 gfx90a gfx942 gfx950 gfx1030 gfx1101 gfx1200"
SIM_TARGETS="gfx908 gfx942 gfx1030 gfx1101 gfx1200"

# 1. lb_big: the branches out of SOPP range are relaxed on every generation
for t in $TARGETS; do
    d="$WORK/big/$t"; mkdir -p "$d"
    "$FICSHC" -O2 --gpu=amd:$t --debug-gpu=asm,report --gpu-emit-only --gpu-emit-dir="$d" "$WORK/big.fsc" 2> "$d/err.txt" ||
        fail "$t: lb_big did not compile: $(grep -v '^===\|^BB\|^    ' "$d/err.txt" | head -n 3)"
    grep -q "fn lb_big arch=$t .* long_branches=[1-9]" "$d/err.txt" || fail "$t: lb_big reports no long branches"
    sz=$(stat -c %s "$d"/lb_big.hsaco)
    [ "$sz" -gt 262144 ] || fail "$t: lb_big.hsaco is only $sz bytes (expected > 256 KiB of code)"
done
echo "  ok: lb_big (> 128 KiB between branch and target) compiles with long branches for $TARGETS"

# watchdog build: the counter (s93 on gfx9, s97 on gfx10+) is the highest SGPR touched, so the pair above it is free
for t in gfx942 gfx1101; do
    d="$WORK/wd/$t"; mkdir -p "$d"
    "$FICSHC" -O2 --gpu=amd:$t --gpu-watchdog=1000000 --debug-gpu=report --gpu-emit-only --gpu-emit-dir="$d" "$WORK/big.fsc" 2> "$d/err.txt" ||
        fail "$t: lb_big --gpu-watchdog did not compile: $(head -n 3 "$d/err.txt")"
    grep -q "fn lb_big arch=$t .* long_branches=[1-9]" "$d/err.txt" || fail "$t: watchdog lb_big reports no long branches"
done
grep -q "long_branch_sgprs=s\[96:97\]" "$WORK/wd/gfx942/err.txt" || fail "gfx942: watchdog lb_big did not use s[96:97]: $(grep gpu-be "$WORK/wd/gfx942/err.txt")"
grep -q "long_branch_sgprs=s\[100:101\]" "$WORK/wd/gfx1101/err.txt" || fail "gfx1101: watchdog lb_big did not use s[100:101]: $(grep gpu-be "$WORK/wd/gfx1101/err.txt")"

# 2. --debug-gpu=long-branch: every branch of lb_small and lb_sgpr in the long form
for t in $SIM_TARGETS; do
    d="$WORK/small/$t"; mkdir -p "$d"
    "$FICSHC" -O2 --gpu=amd:$t --debug-gpu=asm,report,long-branch --gpu-emit-only --gpu-emit-dir="$d" "$WORK/small.fsc" 2> "$d/err.txt" ||
        fail "$t: small.fsc did not compile with --debug-gpu=long-branch: $(grep -v '^===\|^BB\|^    ' "$d/err.txt" | head -n 3)"
    grep -q "fn lb_small arch=$t .* long_branches=[1-9]" "$d/err.txt" || fail "$t: lb_small has no long branches under --debug-gpu=long-branch"
done
for t in $TARGETS; do
    d="$WORK/sgpr/$t"; mkdir -p "$d"
    "$FICSHC" -O2 --gpu=amd:$t --debug-gpu=report,long-branch --gpu-emit-only --gpu-emit-dir="$d" "$WORK/sgpr.fsc" 2> "$d/err.txt" ||
        fail "$t: sgpr.fsc did not compile with --debug-gpu=long-branch: $(head -n 3 "$d/err.txt")"
    case "$t" in
        gfx9*) pair="92:93" ;;
        *)     pair="96:97" ;;
    esac
    grep -q "fn lb_sgpr arch=$t .* long_branches=[1-9].* long_branch_sgprs=s\[$pair\] (reserved)" "$d/err.txt" ||
        fail "$t: lb_sgpr did not take the reserved pair s[$pair]: $(grep 'fn lb_sgpr' "$d/err.txt")"
done
echo "  ok: --debug-gpu=long-branch relaxes every branch; lb_sgpr recompiled with s[92:93] (gfx9) / s[96:97] (gfx10+) reserved"

if gpu_tool llvm "verify_amd_hsaco / llvm-objdump / simulator long-branch checks"; then
    for t in $TARGETS; do
        python3 -I "$ROOT/tools/verify_amd_hsaco.py" --mcpu "$t" "$WORK/big/$t/lb_big.hsaco" > /dev/null || fail "$t: verify_amd_hsaco lb_big"
        python3 -I "$ROOT/tests/tools/gpu_asm_xcheck.py" amd --objdump "$LLVM_OBJDUMP" --listing "$WORK/big/$t/err.txt" \
            "$WORK/big/$t/lb_big.hsaco" > "$WORK/big/$t/xcheck.txt" || fail "$t: lb_big listing differs from llvm-objdump: $(tail -n 3 "$WORK/big/$t/xcheck.txt")"
    done
    for t in gfx942 gfx1101; do
        python3 -I "$ROOT/tools/verify_amd_hsaco.py" --require-watchdog --mcpu "$t" "$WORK/wd/$t/lb_big.hsaco" > /dev/null ||
            fail "$t: verify_amd_hsaco --require-watchdog lb_big"
    done
    for t in $SIM_TARGETS; do
        python3 -I "$ROOT/tools/verify_amd_hsaco.py" --mcpu "$t" "$WORK/small/$t/lb_small.hsaco" > /dev/null || fail "$t: verify_amd_hsaco small"
        python3 -I "$ROOT/tests/tools/gpu_asm_xcheck.py" amd --objdump "$LLVM_OBJDUMP" --listing "$WORK/small/$t/err.txt" \
            "$WORK/small/$t/lb_small.hsaco" > "$WORK/small/$t/xcheck.txt" || fail "$t: small listing differs from llvm-objdump"
    done
    for t in $TARGETS; do
        python3 -I "$ROOT/tools/verify_amd_hsaco.py" --mcpu "$t" "$WORK/sgpr/$t/lb_sgpr.hsaco" > /dev/null || fail "$t: verify_amd_hsaco lb_sgpr"
    done
    echo "  ok: verify_amd_hsaco resolves every s_setpc_b64; --debug-gpu=asm matches llvm-objdump"

    # llvm-objdump: each long branch is exactly LLVM's sequence and lands on an instruction of the kernel
    python3 -I - "$WORK" "$LLVM_OBJDUMP" $TARGETS << 'PY'
import os, re, subprocess, sys
work, objdump, targets = sys.argv[1], sys.argv[2], sys.argv[3:]
INST = re.compile(r"^\s+(\S+)\s*(.*?)\s*//\s*([0-9A-Fa-f]+):((?:\s+[0-9A-Fa-f]{8})+)")
for t in targets:
    rep = open(os.path.join(work, "big", t, "err.txt")).read()
    nlong = int(re.search(r"fn lb_big arch=\S+ .* long_branches=(\d+)", rep).group(1))
    pair = int(re.search(r"long_branch_sgprs=s\[(\d+):", rep).group(1))
    out = subprocess.run([objdump, "-d", f"--mcpu={t}", os.path.join(work, "big", t, "lb_big.hsaco")],
                         capture_output=True, text=True, check=True).stdout
    ins = []
    for line in out.splitlines():
        m = INST.match(line)
        if m:
            ins.append((int(m.group(3), 16), m.group(1), m.group(2), [int(w, 16) for w in m.group(4).split()]))
    addrs = {a for a, *_ in ins}
    dep = t == "gfx1200"
    nset = 0
    for k, (a, mn, ops, words) in enumerate(ins):
        if mn.startswith("s_branch") or mn.startswith("s_cbranch"):
            simm = words[0] & 0xFFFF
            simm -= (simm & 0x8000) << 1
            assert a + 4 + 4 * simm in addrs, f"{t}: {mn} @0x{a:x} lands between instructions"
        if mn != "s_getpc_b64":
            continue
        seq = [x[1] for x in ins[k:k + (6 if dep else 4)]]
        want = (["s_getpc_b64", "s_wait_alu", "s_add_co_u32", "s_add_co_ci_u32", "s_wait_alu", "s_setpc_b64"] if dep else
                ["s_getpc_b64", "s_add_u32", "s_addc_u32", "s_setpc_b64"])
        assert seq == want, f"{t}: long branch @0x{a:x} is {seq}, expected {want}"
        g = ins[k]
        add = ins[k + (2 if dep else 1)]
        addc = ins[k + (3 if dep else 2)]
        setpc = ins[k + (5 if dep else 3)]
        p = f"s[{pair}:{pair + 1}]"
        assert g[2] == p and setpc[2] == p, f"{t}: long branch @0x{a:x} does not use {p}: {g[2]} / {setpc[2]}"
        assert add[2].startswith(f"s{pair}, s{pair}, ") and addc[2].startswith(f"s{pair + 1}, s{pair + 1}, "), \
            f"{t}: long branch @0x{a:x} adds to the wrong SGPRs: {add[2]} / {addc[2]}"
        off = add[3][1] | (addc[3][1] << 32)
        off -= (off & (1 << 63)) << 1
        tgt = a + 4 + off
        assert tgt in addrs, f"{t}: long branch @0x{a:x} targets 0x{tgt:x}, not an instruction"
        assert abs(tgt - a) > 4 * 32768 - 64 or abs(off) > 0, f"{t}: bogus offset"
        if dep:
            assert ins[k + 1][2] == "depctr_sa_sdst(0)" and ins[k + 4][2] == "depctr_sa_sdst(0)", f"{t}: wrong s_wait_alu in long branch @0x{a:x}"
        nset += 1
    assert nset == nlong, f"{t}: llvm-objdump shows {nset} long branches, report says {nlong}"
    far = [1 for (a, mn, ops, w) in ins if mn == "s_setpc_b64"]
    assert len(far) == nlong
print(f"  ok: llvm-objdump shows LLVM's long-branch sequence (s_wait_alu on gfx12) with in-kernel targets on {' '.join(targets)}")
PY

    # simulator: exact results; the code is loaded so that the kernel's middle sits on a 4 GiB boundary
    python3 -I - "$ROOT/tools" "$WORK" "$NA" "$NB" "$NC" $SIM_TARGETS << 'PY'
import os, struct, sys
tools, work = sys.argv[1:3]
na, nb, nc = (int(x) for x in sys.argv[3:6])
targets = sys.argv[6:]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R
import sim_amd_hsaco as S
M = 0xFFFFFFFF
data = [(k * 2654435761 + 12345) & M for k in range(1024)]
hits = {}
step = S.step_wave
def counting_step(w, mem, km):
    ins = km["insts"][w.pc]
    if ins["mnem"] == "s_setpc_b64":
        hits[ins["addr"]] = hits.get(ins["addr"], 0) + 1
    return step(w, mem, km)
S.step_wave = counting_step
parsed = {}
parse = S.parse_hsaco
def parse_once(path):  # run_bin and run_kernel each disassemble the code object; do it once per file
    if path not in parsed:
        parsed[path] = parse(path)
    return parsed[path]
S.parse_hsaco = parse_once

def ref_chain(i, n, reps, a, b, c):
    acc = (i + 1) & M
    if i < n:
        for r in range(reps):
            for k in range(a):
                acc = ((acc * (3 + 2 * k) + data[(i + r + k) & 1023]) & M) ^ (acc >> 3)
        m0, cnt = (5, b) if acc & 1 == 0 else (7, c)
        for k in range(cnt):
            acc = ((acc * (m0 + 2 * k) + data[(i + k) & 1023]) & M) ^ (acc >> 3)
    return acc

def ref_sgpr(i, n, reps):
    x = 0
    for k in range(60):
        x ^= (n * (2 * k + 3) + 7 * k + 1) & 0xFFFFFFFFFFFFFFFF
    acc = i
    for r in range(reps):
        acc = (acc * 3 + data[(i + r) & 1023]) & M
    return (acc + (x & M)) & M

def run(h, kname, ref, out_len):
    mem = S.SimMemory()
    n, reps = 40, 2
    p_out = mem.alloc(128 * 4, b"\xee" * 512, tag="out")
    p_d = mem.alloc(1024 * 4, struct.pack("<1024I", *data), tag="data")
    p_trap = mem.alloc(64, b"\0" * 64, tag="trap")
    args = R.pack_slice(p_out, out_len) + R.pack_slice(p_d, 1024) + struct.pack("<II", n, reps)
    R.run_bin("amd", h, kname, (2, 1, 1), (64, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
    got = struct.unpack("<128I", mem.read_bytes(p_out, 512))
    for i in range(out_len):
        want = ref(i, n, reps)
        assert got[i] == want, f"{h} {kname}: out[{i}]=0x{got[i]:x}, expected 0x{want:x}"
    trap = struct.unpack("<8I", mem.read_bytes(p_trap, 32))
    if out_len < 128:
        assert trap[0] != 0, f"{h} {kname}: the out-of-bounds store did not trap ({trap})"
    else:
        assert trap[0] == 0, f"{h} {kname}: unexpected trap ({trap})"

for t in targets:
    big = os.path.join(work, "big", t, "lb_big.hsaco")
    hits.clear()
    run(big, "lb_big", lambda i, n, reps: ref_chain(i, n, reps, na, nb, nc), 128)
    run(big, "lb_big", lambda i, n, reps: ref_chain(i, n, reps, na, nb, nc), 100)
    assert len(hits) >= 4, f"{t}: only {len(hits)} long branches of lb_big executed"
    small = os.path.join(work, "small", t, "lb_small.hsaco")
    hits.clear()
    run(small, "lb_small", lambda i, n, reps: ref_chain(i, n, reps, 3, 2, 2), 128)
    run(small, "lb_small", lambda i, n, reps: ref_chain(i, n, reps, 3, 2, 2), 100)
    assert len(hits) >= 6, f"{t}: only {len(hits)} long branches of lb_small executed"
print(f"  ok: lb_big and lb_small simulated exactly (in bounds and trapping) on {' '.join(targets)}")
for t in targets:
    hits.clear()
    run(os.path.join(work, "sgpr", t, "lb_sgpr.hsaco"), "lb_sgpr", ref_sgpr, 128)
    assert len(hits) >= 2, f"{t}: only {len(hits)} long branches of lb_sgpr executed"
print(f"  ok: lb_sgpr (SGPR spills, long branches through the reserved pair) simulated exactly on {' '.join(targets)}")
for t in ("gfx942", "gfx1101"):
    hits.clear()
    run(os.path.join(work, "wd", t, "lb_big.hsaco"), "lb_big", lambda i, n, reps: ref_chain(i, n, reps, na, nb, nc), 128)
print("  ok: watchdog lb_big (long branches through s[96:97] on gfx942, s[100:101] on gfx1101) simulated exactly")
PY
fi

# 3. live gfx1101 via ROCr
if gpu_has amd "K21 live AMD long branches"; then
    "$FICSHC" -O2 -I "$ROOT" --gpu=amd:gfx1101 "$WORK/big.fsc" -o "$WORK/big_live" || fail "build big_live"
    "$FICSHC" -O2 -I "$ROOT" --gpu=amd:gfx1101 --debug-gpu=long-branch "$WORK/small.fsc" -o "$WORK/small_live" || fail "build small_live"
    for b in big_live small_live; do
        set +e
        FICSH_GPU_BACKEND=amd "$WORK/$b" > "$WORK/$b.out" 2>&1
        rc=$?
        set -e
        [ "$rc" = 0 ] || fail "$b on amd exited $rc: $(cat "$WORK/$b.out")"
        grep -qx "ok" "$WORK/$b.out" || fail "$b on amd: $(cat "$WORK/$b.out")"
    done
    echo "  ok: live gfx1101 (ROCr): lb_big and --debug-gpu=long-branch lb_small match the host reference"
fi

gpu_summary
echo "PASS: test_k21_amd_long_branch.sh (K21)"
