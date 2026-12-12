#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# NV-P3 regression test: SM 6.x encoder temp registers (for AtomG/AtomS CAS and
# IAdd3 d==s2) must be allocated within num_regs instead of writing out-of-range R244..R248.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

SRC="$WORK/sm6x_temps.fsc"
cat > "$SRC" << 'EOF'
import std.gpu

@kernel(workgroup = [32, 1, 1])
fn cas64_g(g: []global u64, out: []global u64, expect_v: u64, new_v: u64) {
    let tid = @global_id_x()
    if tid == 0u32 && g.len > 0 && out.len > 0 {
        let old = @atomic_cas_val(&g[0], expect_v, new_v, seq_cst, seq_cst)
        out[0] = old
    }
}

@kernel(workgroup = [32, 1, 1])
fn cas32_g(g: []global u32, out: []global u32, expect_v: u32, new_v: u32) {
    let tid = @global_id_x()
    if tid == 0u32 && g.len > 0 && out.len > 0 {
        let old = @atomic_cas_val(&g[0], expect_v, new_v, seq_cst, seq_cst)
        out[0] = old
    }
}

@kernel(workgroup = [32, 1, 1])
fn cas32_s(out: []global u32, inp: []const global u32, n: u32) {
    @shared var sh: [4]u32
    let tid = @local_id_x()
    if tid == 0u32 { sh[0] = 100u32 }
    @barrier_workgroup()
    if tid == 0u32 && n > 0u32 && out.len > 0 {
        let old = @atomic_cas_val(&sh[0], 100u32, inp[0], seq_cst, seq_cst)
        out[0] = old
        out[1] = sh[0]
    }
}

@kernel(workgroup = [32, 1, 1])
fn iadd3_k(out: []global u32, a: []const global u32, b: []const global u32, n: u32) {
    let tid = @global_id_x()
    if tid < n {
        var acc = a[tid]
        acc = (acc + b[tid]) + (tid + 7u32)
        acc = (acc + a[tid]) + (b[tid] + 3u32)
        out[tid] = acc
    }
}

fn main() -> i64 { return 0 }
EOF

python3 -I - "$ROOT/tools" "$FICSHC" "$SRC" "$WORK" << 'PY'
import os, struct, sys
tools, ficshc, src, work = sys.argv[1:5]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R
import sim_nv_cubin as N
import verify_nv_cubin as V
from pathlib import Path

def read_cubin_regs(path):
    with open(path, "rb") as f:
        data = f.read()
    e_shoff, = struct.unpack_from("<Q", data, 40)
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 58)
    str_off, str_sz = struct.unpack_from("<QQ", data, e_shoff + e_shstrndx * e_shentsize + 24)
    strtab = data[str_off:str_off + str_sz]
    out = {}
    for i in range(e_shnum):
        sh_name, _, _, _, _, _, _, sh_info = struct.unpack_from("<IIQQQQII", data, e_shoff + i * e_shentsize)
        name = strtab[sh_name:strtab.find(b"\x00", sh_name)].decode("ascii", "replace")
        if name.startswith(".text."):
            out[name[6:]] = (sh_info >> 24) & 0xFF
    return out


# NV12: without traps these kernels previously put the CAS.64 tuple at
# R10 (global) and R14 (shared). Both must start on a four-word boundary.
probe = Path(work) / "tuple.fsc"
probe.write_text("""
@kernel(workgroup = [1, 1, 1])
fn gc(buf: []global u64) {
    let x = buf[0]
    let y = buf[1]
    buf[1] = @atomic_cas_val(&buf[0], x, y, relaxed, relaxed)
}

@kernel(workgroup = [1, 1, 1])
fn sc(buf: []global u64) {
    @shared var sh: [1]u64
    let x = buf[0]
    let y = buf[1]
    sh[0] = x
    buf[1] = @atomic_cas_val(&sh[0], x, y, relaxed, relaxed)
    buf[0] = sh[0]
}
fn main() -> i64 { return 0 }
""")

def check_tuple(sm, sched):
    obj = R.compile_gpu(ficshc, f"nvidia:sm_{sm}", str(probe), os.path.join(work, f"cas{sm}-{sched}"),
                        ["--gpu-trap=off", f"--gpu-sched={sched}"], watchdog=False)
    regs = read_cubin_regs(obj)
    _, kernels = N.parse_cubin(obj)
    for name, op in (("gc", 0xeef3), ("sc", 0xee50)):
        ins, = [i for i in kernels[name]["insts"] if i["mnem"] == "ATOM.CAS"]
        base = ins["s1"]
        assert ins["w"] >> 48 == op and base % 4 == 0 and base + 4 <= regs[name], (name, ins, regs)
        mem = R.make_mem("nvidia")
        x, y = 0x100000001, 0x200000003
        addr = mem.alloc(16, struct.pack("<QQ", x, y))
        R.run_bin("nvidia", obj, name, (1, 1, 1), (1, 1, 1), mem, R.pack_slice(addr, 2))
        assert mem.read_bytes(addr, 16) == struct.pack("<QQ", y, x)

        # Keep pair alignment but break quad alignment, as on the failing SM61.
        bad = Path(work) / "bad.cubin"
        word = ins["w"]
        bad.write_bytes(Path(obj).read_bytes().replace(struct.pack("<Q", word), struct.pack("<Q", word ^ (2 << 20)), 1))
        errors = V.verify_cubin(str(bad), sm, None, False, False)
        assert any("misaligned Pascal CAS" in err for err in errors), errors
        try:
            N.parse_cubin(str(bad))
        except N.SimError as err:
            assert "misaligned Pascal CAS" in str(err), err
        else:
            raise AssertionError(f"SM{sm} {name} accepted a misaligned CAS tuple")

for sm in (61, 60, 62):
    for sched in ("safe", "serial"):
        check_tuple(sm, sched)
print("  ok: Pascal global and shared CAS.64 source quads are aligned and in range")

cubin = R.compile_gpu(ficshc, "nvidia:sm_61", src, os.path.join(work, "sm_61"))
_sm, ks = N.parse_cubin(cubin)
reg_map = read_cubin_regs(cubin)

gpr_dst_ops = {"MOV", "MOV32I", "LDG", "LDS", "LDL", "LDC", "S2R", "IADD", "IADD3", "IMAD", "IMAD.WIDE",
               "LOP", "SHL", "SHR", "SEL", "POPC", "FLO", "BREV", "ATOM.CAS", "ATOMG", "ATOMS",
               "FADD", "FMUL", "FFMA", "MUFU", "DADD", "DMUL", "DFMA", "F2F", "F2I", "I2F", "VOTE", "SHFL"}
for kname, km in ks.items():
    nregs = reg_map[kname]
    max_gpr = -1
    for ins in km["insts"]:
        if ins["mnem"] in gpr_dst_ops and ins["dst"] < 255:
            max_gpr = max(max_gpr, ins["dst"])
    assert max_gpr < nregs, f"sm_61 {kname}: encoded dst GPR R{max_gpr} >= REGCOUNT {nregs}"
    if kname == "cas64_g":
        assert nregs <= 32, f"cas64_g unexpected high regs {nregs}"

# Simulate cas64_g, cas32_g, cas32_s on sm_61
mem = R.make_mem("nvidia")
p_g64 = mem.alloc(8, struct.pack("<Q", 0x1122334455667788), tag="g64")
p_o64 = mem.alloc(8, b"\x00" * 8, tag="o64")
p_trap = mem.alloc(64, b"\x00" * 64, tag="trap")
args = R.pack_slice(p_g64, 1) + R.pack_slice(p_o64, 1) + struct.pack("<QQ", 0x1122334455667788, 0x99AABBCCDDEEFF00)
R.run_bin("nvidia", cubin, "cas64_g", (1, 1, 1), (32, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
assert struct.unpack("<Q", mem.read_bytes(p_o64, 8))[0] == 0x1122334455667788
assert struct.unpack("<Q", mem.read_bytes(p_g64, 8))[0] == 0x99AABBCCDDEEFF00

p_g32 = mem.alloc(4, struct.pack("<I", 42), tag="g32")
p_o32 = mem.alloc(4, b"\x00" * 4, tag="o32")
args = R.pack_slice(p_g32, 1) + R.pack_slice(p_o32, 1) + struct.pack("<II", 42, 777)
R.run_bin("nvidia", cubin, "cas32_g", (1, 1, 1), (32, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
assert struct.unpack("<I", mem.read_bytes(p_o32, 4))[0] == 42
assert struct.unpack("<I", mem.read_bytes(p_g32, 4))[0] == 777

p_in = mem.alloc(4, struct.pack("<I", 555), tag="sin")
p_so = mem.alloc(8, b"\x00" * 8, tag="sout")
args = R.pack_slice(p_so, 2) + R.pack_slice(p_in, 1) + struct.pack("<I", 1)
R.run_bin("nvidia", cubin, "cas32_s", (1, 1, 1), (32, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
assert struct.unpack("<2I", mem.read_bytes(p_so, 8)) == (100, 555)

print("  ok: sm_61 CAS/IAdd3 encoder temps fit within REGCOUNT and simulate accurately")
PY

gpu_summary
