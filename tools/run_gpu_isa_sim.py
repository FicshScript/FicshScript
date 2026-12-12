#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Cross-architecture functional ISA simulation runner for FicshScript GPU backends.

Compiles real FicshScript GPU kernels into native AMDGPU (.hsaco) and NVIDIA (.cubin)
binaries using ficshc, then executes them functionally on CPU across 22 representative
architectures (13 AMD CDNA/RDNA/COv6 + 9 NVIDIA Pascal..Blackwell) by default and checks exact
numerical equivalence against CPU references.
"""

import argparse
import concurrent.futures
import glob
import os
import platform
import struct
import subprocess
import sys
import tempfile
from functools import partial

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rdna_targets import rdna_targets
import sim_amd_hsaco
import sim_nv_cubin

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
FICSHC = os.path.join(ROOT, "build", "ficshc")

AMD_TARGETS = [
    "gfx908", "gfx90a", "gfx942", "gfx950",
    "gfx1010", "gfx1030", "gfx1101", "gfx1150", "gfx1200",
    "gfx10-1-generic", "gfx10-3-generic", "gfx11-generic", "gfx12-generic",
]

NVIDIA_TARGETS = [
    "sm_61", "sm_70", "sm_75", "sm_80", "sm_89", "sm_90", "sm_100", "sm_120", "sm_121",
]

ALU_MEM_FSC = """// Copyright (c) 2026 Gavin
// This file is part of the FicshScript compiler and toolchain (FSPL-1.0).
import std.gpu

@kernel(workgroup = [32, 1, 1])
fn alu_mem_k(
    out_f: []global f32,
    out_d: []global f64,
    out_i: []global i32,
    in_f:  []const global f32,
    in_u:  []const global u32,
    n: u32
) {
    let gid = @global_id_x()
    if gid < n {
        let a = in_f[gid]
        let b = ((in_u[gid] % 7u32) + 1u32) as f32
        var r = (a * 1.5f32 + b) / (b + 0.5f32)
        if (gid & 1u32) == 0u32 {
            var k: u32 = 0u32
            while k < 3u32 {
                r = r + 0.25f32
                k += 1u32
            }
        } else {
            r = r - 0.125f32
        }
        out_f[gid] = r
        let da = a as f64
        let db = (b as f64) + 1.0f64
        out_d[gid] = (da * 2.5f64 + 1.0f64) / db
        let iu = in_u[gid] as i32
        let dv = ((gid as i32) % 5) + 1
        out_i[gid] = (iu / dv) + ((iu % dv) * 3) + (@workgroup_id_x() as i32) * 10
    }
}

fn main() -> i32 { return 0i32 }
"""


FMA_SCALAR_FSC = """// Copyright (c) 2026 Gavin (FSPL-1.0)
import std.gpu

@device
fn madd[T](a: T, b: T, c: T) -> T { return @fma(a, b, c) }

@kernel(workgroup = [32, 1, 1])
fn fma_k(
    out_f: []global f32,
    out_d: []global f64,
    in_f:  []const global f32,
    in_d:  []const global f64,
    n: u32
) {
    let gid = @global_id_x()
    if gid < n {
        var af = @fma(in_f[0], in_f[0], in_f[1])
        var ad = @fma(in_d[0], in_d[0], in_d[1])
        var k: u32 = 0u32
        while k < 4u32 {
            af = @fma(af, 1.0f32, (k as f32) * 0.0f32)
            k += 1u32
        }
        if (gid & 1u32) == 0u32 {
            out_f[gid] = madd[f32](af, 1.0f32, 0.0f32)
            out_d[gid] = madd[f64](ad, 1.0, 0.0)
        } else {
            out_f[gid] = af
            out_d[gid] = @fma(ad, 1.0, 0.0)
        }
    }
}

fn main() -> i32 { return 0i32 }
"""


def build_spill_fsc() -> str:
    lines = [
        "// Copyright (c) 2026 Gavin (FSPL-1.0)",
        "import std.gpu",
        "@kernel(workgroup = [32, 1, 1])",
        "fn spill_k(out: []global f32, inp: []const global f32, n: u32) {",
        "    let i = @global_id_x()",
        "    if i < n {",
        "        let base = inp[i]",
    ]
    n_vars = 270
    for k in range(n_vars):
        if k == 0:
            lines.append("        let x0 = base + 1.0f32")
        else:
            c = ((k % 4) + 1) * 0.25
            lines.append(f"        let x{k} = x{k - 1} * 0.5f32 + {c}f32 * base")
    lines.append("        var acc: f32 = 0.0f32")
    for k in range(n_vars - 1, -1, -1):
        lines.append(f"        acc = acc * 0.75f32 + x{k}")
    lines.append("        out[i] = acc")
    lines.append("    }")
    lines.append("}")
    lines.append("fn main() -> i32 { return 0i32 }")
    return "\n".join(lines) + "\n"


def pack_slice(ptr: int, length: int) -> bytes:
    return struct.pack("<QQ", ptr, length)


def pack_kernargs(user_bytes: bytes, total_size: int, trap_addr: int,
                  grid: tuple[int, int, int], wg: tuple[int, int, int],
                  has_traps: bool, backend: str = "nvidia") -> bytes:
    buf = bytearray(max(total_size, len(user_bytes) + 64))
    buf[:len(user_bytes)] = user_bytes
    u_end = len(user_bytes)
    pos = (u_end + 7) & ~7
    if has_traps and trap_addr:
        struct.pack_into("<Q", buf, pos, trap_addr)
        pos += 8
    d0, d1, d2, d3, d4, d5 = (
        (grid[0], grid[1], grid[2], wg[0], wg[1], wg[2]) if backend == "amd"
        else (wg[0], wg[1], wg[2], grid[0], grid[1], grid[2])
    )
    rem = total_size - pos
    if rem >= 24:
        pos4 = (pos + 3) & ~3
        struct.pack_into("<6I", buf, pos4, d0, d1, d2, d3, d4, d5)
    elif (not has_traps) and (total_size - ((u_end + 3) & ~3)) >= 24:
        pos4 = (u_end + 3) & ~3
        struct.pack_into("<6I", buf, pos4, d0, d1, d2, d3, d4, d5)
    return bytes(buf[:total_size])


def compile_gpu(ficshc: str, target_spec: str, src_path: str, out_dir: str, extra_flags=None, watchdog=True) -> str:
    os.makedirs(out_dir, exist_ok=True)
    cmd = [ficshc, "-O2", f"--gpu={target_spec}"]
    if watchdog:
        cmd.append("--gpu-watchdog=1000000")
    if target_spec.startswith("nvidia:"):
        cmd.append("--debug-gpu=verify")
    if extra_flags:
        cmd.extend(extra_flags)
    cmd.extend(["--gpu-emit-only", f"--gpu-emit-dir={out_dir}", src_path])
    cp = subprocess.run(cmd, capture_output=True, text=True)
    if cp.returncode != 0:
        raise RuntimeError(f"compile failed ({target_spec}, {src_path}):\n{cp.stderr}\n{cp.stdout}")
    ext = "*.hsaco" if target_spec.startswith("amd:") else "*.cubin"
    files = sorted(glob.glob(os.path.join(out_dir, ext)))
    if not files:
        raise RuntimeError(f"no {ext} emitted for {target_spec} / {src_path}")
    return files[0]


def run_bin(backend: str, bin_path: str, kname: str, grid, wg, mem, user_bytes: bytes,
            trap_addr: int = 0, has_traps: bool = False, exit_releases_barrier: bool = False, max_steps: int = 0, *,
            check_waits: bool = False, expected_cpu: str | None = None):
    """max_steps: the step limit per AMD wave / NVIDIA warp (0: the simulator's default)."""
    lim = {"max_steps_per_wave" if backend == "amd" else "max_steps_per_warp": max_steps} if max_steps else {}
    if backend == "amd":
        cpu, ks = sim_amd_hsaco.parse_hsaco(bin_path)
        if expected_cpu is not None and cpu != expected_cpu:
            raise RuntimeError(f"requested AMD CPU {expected_cpu}, but {bin_path} targets {cpu}")
        km = ks[kname]
        ka = pack_kernargs(user_bytes, km["kernarg_size"], trap_addr, grid, wg, has_traps, backend="amd")
        return sim_amd_hsaco.run_kernel(bin_path, kname, grid, wg, mem, ka, exit_releases_barrier=exit_releases_barrier,
                                        check_waits=check_waits, **lim)
    else:
        _sm, ks = sim_nv_cubin.parse_cubin(bin_path)
        km = ks[kname]
        ka = pack_kernargs(user_bytes, km["param_size"], trap_addr, grid, wg, has_traps, backend="nvidia")
        return sim_nv_cubin.run_kernel(bin_path, kname, grid, wg, mem, ka, trap_addr=trap_addr,
                                       exit_releases_barrier=exit_releases_barrier, **lim)


def f32_to_f16_simple(x: float) -> int:
    return struct.unpack("<H", struct.pack("<e", float(x)))[0]


def f16_to_f32_simple(h: int) -> float:
    return struct.unpack("<e", struct.pack("<H", h & 0xFFFF))[0]


def f32_to_bf16_u16(x: float) -> int:
    u = struct.unpack("<I", struct.pack("<f", float(x)))[0]
    return (u >> 16) & 0xFFFF


def bf16_u16_to_f32(b: int) -> float:
    return struct.unpack("<f", struct.pack("<I", (b & 0xFFFF) << 16))[0]


def sbyte(v: int, sh: int) -> int:
    b = (v >> sh) & 0xFF
    return b - 256 if b >= 128 else b


def make_mem(backend: str) -> sim_amd_hsaco.SimMemory:
    return sim_amd_hsaco.SimMemory(high_addr=True)


def test_alu_mem(ficshc, backend, tgt, alu_src, tmp, *, simulate=run_bin):
    bpath = compile_gpu(ficshc, f"{backend}:{tgt}", alu_src, os.path.join(tmp, f"alu_{tgt}"))
    mem = make_mem(backend)
    n = 64
    in_f_vals = [((i % 13) - 5) * 0.5 for i in range(n)]
    in_u_vals = [i * 3 + 7 for i in range(n)]
    p_of = mem.alloc(n * 4, tag="out_f")
    p_od = mem.alloc(n * 8, tag="out_d")
    p_oi = mem.alloc(n * 4, tag="out_i")
    p_if = mem.alloc(n * 4, struct.pack(f"<{n}f", *in_f_vals), tag="in_f")
    p_iu = mem.alloc(n * 4, struct.pack(f"<{n}I", *in_u_vals), tag="in_u")
    args = pack_slice(p_of, n) + pack_slice(p_od, n) + pack_slice(p_oi, n) + pack_slice(p_if, n) + pack_slice(p_iu, n) + struct.pack("<I", n)
    simulate(backend, bpath, "alu_mem_k", (2, 1, 1), (32, 1, 1), mem, args, has_traps=True,
            trap_addr=mem.alloc(64, tag="trap"))

    got_f = struct.unpack(f"<{n}f", mem.read_bytes(p_of, n * 4))
    got_d = struct.unpack(f"<{n}d", mem.read_bytes(p_od, n * 8))
    got_i = struct.unpack(f"<{n}i", mem.read_bytes(p_oi, n * 4))
    for gid in range(n):
        a = in_f_vals[gid]
        b = float((in_u_vals[gid] % 7) + 1)
        r = (a * 1.5 + b) / (b + 0.5)
        r = (r + 0.75) if (gid & 1) == 0 else (r - 0.125)
        exp_d = (a * 2.5 + 1.0) / (b + 1.0)
        iu = in_u_vals[gid]
        dv = (gid % 5) + 1
        exp_i = (iu // dv) + ((iu % dv) * 3) + (gid // 32) * 10
        assert abs(got_f[gid] - r) < 1e-4, f"{tgt} alu_mem f32[{gid}] {got_f[gid]} != {r}"
        assert abs(got_d[gid] - exp_d) < 1e-9, f"{tgt} alu_mem f64[{gid}] {got_d[gid]} != {exp_d}"
        assert got_i[gid] == exp_i, f"{tgt} alu_mem i32[{gid}] {got_i[gid]} != {exp_i}"


def test_sgemm_tiled(ficshc, backend, tgt, tmp, *, simulate=run_bin):
    bpath = compile_gpu(ficshc, f"{backend}:{tgt}", os.path.join(ROOT, "tests/gpu/p1b_sgemm_tiled.fsc"),
                        os.path.join(tmp, f"sgemm_{tgt}"))
    mem = make_mem(backend)
    M = N = K = 32
    A = [((r * 3 + c) % 7) * 0.25 - 0.5 for r in range(M) for c in range(K)]
    B = [((c * 5 + r) % 9) * 0.25 - 0.75 for r in range(K) for c in range(N)]
    pc = mem.alloc(M * N * 4, tag="C")
    pa = mem.alloc(M * K * 4, struct.pack(f"<{M*K}f", *A), tag="A")
    pb = mem.alloc(K * N * 4, struct.pack(f"<{K*N}f", *B), tag="B")
    p_trap = mem.alloc(64, tag="trap")
    args = pack_slice(pc, M * N) + pack_slice(pa, M * K) + pack_slice(pb, K * N) + struct.pack("<III", M, N, K)
    simulate(backend, bpath, "sgemm_tiled_16x16", (2, 2, 1), (16, 16, 1), mem, args, trap_addr=p_trap, has_traps=True)
    assert mem.read_u(p_trap, 4) == 0, f"{tgt} unexpected trap in sgemm_tiled"
    got = struct.unpack(f"<{M*N}f", mem.read_bytes(pc, M * N * 4))
    for r in range(M):
        for c in range(N):
            exp = sum(A[r * K + k] * B[k * N + c] for k in range(K))
            assert abs(got[r * N + c] - exp) < 1e-3, f"{tgt} sgemm[{r},{c}] {got[r*N+c]} != {exp}"


def test_scan_hist(ficshc, backend, tgt, tmp, *, simulate=run_bin):
    bpath = compile_gpu(ficshc, f"{backend}:{tgt}", os.path.join(ROOT, "tests/gpu/p1b_scan_hist.fsc"),
                        os.path.join(tmp, f"scanhist_{tgt}"))
    mem = make_mem(backend)
    p_trap = mem.alloc(64, tag="trap")

    # 1. hist256_u32
    N = 512
    data = [(i * 37 + 11) & 255 for i in range(N)]
    ph = mem.alloc(256 * 4, tag="hist")
    pd = mem.alloc(N * 4, struct.pack(f"<{N}I", *data), tag="data")
    args_h = pack_slice(ph, 256) + pack_slice(pd, N) + struct.pack("<I", N)
    simulate(backend, bpath, "hist256_u32", (2, 1, 1), (256, 1, 1), mem, args_h, trap_addr=p_trap, has_traps=True)
    got_h = struct.unpack("<256I", mem.read_bytes(ph, 1024))
    exp_h = [0] * 256
    for v in data: exp_h[v] += 1
    assert list(got_h) == exp_h, f"{tgt} hist256 mismatch"

    # 2. subgroup_ops (N=64, 1 workgroup of 64 threads)
    M = 64
    p_oi = mem.alloc(M * 16 * 4, tag="out_i")
    p_ou = mem.alloc(M * 4 * 8, tag="out_u64")
    p_mt = mem.alloc(16, tag="meta")
    args_s = pack_slice(p_oi, M * 16) + pack_slice(p_ou, M * 4) + pack_slice(p_mt, 4) + struct.pack("<I", M)
    simulate(backend, bpath, "subgroup_ops", (1, 1, 1), (64, 1, 1), mem, args_s, trap_addr=p_trap, has_traps=True)
    sgsz = mem.read_u(p_mt, 4)
    got_i = struct.unpack(f"<{M*16}i", mem.read_bytes(p_oi, M * 16 * 4))
    got_u = struct.unpack(f"<{M*4}Q", mem.read_bytes(p_ou, M * 4 * 8))
    for sg_base in range(0, M, sgsz):
        vals = [(l * 3 - 50 + (sg_base // sgsz) * 5) for l in range(sgsz)]
        uvals = [(v + 100) + 0x100000000 for v in vals]
        tot = sum(vals); mn = min(vals); mx = max(vals)
        odd_min = min(vals[l] for l in range(1, sgsz, 2))
        utot = sum(uvals); umn = min(uvals); umx = max(uvals)
        pref = 0
        upref = 0
        for l in range(sgsz):
            g = sg_base + l
            b = g * 16
            assert got_i[b + 0] == (1 if l == 0 else 0), f"{tgt} elect[{g}]"
            assert got_i[b + 1] == 1, f"{tgt} all[{g}]"
            assert got_i[b + 2] == 1, f"{tgt} any[{g}]"
            assert (got_i[b + 3] & 0xFFFFFFFF) == 0x55555555, f"{tgt} ballot[{g}] 0x{got_i[b+3]:x}"
            assert got_i[b + 4] == vals[0], f"{tgt} bcast[{g}]"
            assert got_i[b + 5] == vals[(l + 1) % sgsz], f"{tgt} shfl[{g}]"
            assert got_i[b + 6] == vals[l ^ 1], f"{tgt} shfl_xor[{g}]"
            assert got_i[b + 7] == vals[l - 2 if l >= 2 else l], f"{tgt} shfl_up[{g}]"
            assert got_i[b + 8] == vals[l + 3 if l + 3 < sgsz else l], f"{tgt} shfl_down[{g}]"
            assert got_i[b + 9] == tot, f"{tgt} reduce_add[{g}] {got_i[b+9]} != {tot}"
            assert got_i[b + 10] == mn, f"{tgt} reduce_min[{g}]"
            assert got_i[b + 11] == mx, f"{tgt} reduce_max[{g}]"
            assert got_i[b + 12] == pref + vals[l], f"{tgt} inc_add[{g}]"
            assert got_i[b + 13] == pref, f"{tgt} exc_add[{g}]"
            exp_dm = odd_min if (l & 1) == 1 else -777
            assert got_i[b + 14] == exp_dm, f"{tgt} div_min[{g}] {got_i[b+14]} != {exp_dm}"
            assert got_u[g * 4 + 0] == utot, f"{tgt} u64_add[{g}] {got_u[g*4]} != {utot}"
            assert got_u[g * 4 + 1] == umn, f"{tgt} u64_min[{g}]"
            assert got_u[g * 4 + 2] == umx, f"{tgt} u64_max[{g}]"
            assert got_u[g * 4 + 3] == upref, f"{tgt} u64_exc[{g}] {got_u[g*4+3]} != {upref}"
            pref += vals[l]
            upref += uvals[l]


def test_vk_caps_mma(ficshc, backend, tgt, tmp, *, simulate=run_bin):
    src = os.path.join(ROOT, "tests/gpu/p2b_vk_caps.fsc")
    if backend == "amd" and tgt.startswith("gfx9"):
        # k_sg_rotate_dot requires subgroup_size = 32, which CDNA (64-lane waves only) cannot run: its build skips the
        # kernel. Simulate the kernel with the one subgroup size CDNA has.
        with open(src, encoding="utf-8") as f:
            text = f.read()
        attr = "@kernel(workgroup = [64, 1, 1], subgroup_size = 32)"
        assert text.count(attr) == 1, f"{src}: expected one '{attr}'"
        src = os.path.join(tmp, f"p2b_vk_caps_{tgt}_sg64.fsc")
        with open(src, "w", encoding="utf-8") as f:
            f.write(text.replace(attr, attr.replace("subgroup_size = 32", "subgroup_size = 64")))
    bpath = compile_gpu(ficshc, f"{backend}:{tgt}", src, os.path.join(tmp, f"p2b_{tgt}"))
    mem = make_mem(backend)
    p_trap = mem.alloc(64, tag="trap")

    # 1. k_sg_rotate_dot
    n = 64
    in_u = [(0x01020304 + i * 0x00010203) & 0xFFFFFFFF for i in range(n)]
    in_f = [(i - 30) * 0.5 for i in range(n)]
    p_rot = mem.alloc(n * 4, tag="rot")
    p_sg = mem.alloc(16, tag="sg")
    p_dot = mem.alloc(n * 4, tag="dot")
    p_of = mem.alloc(n * 2 * 4, tag="out_f")
    p_iu = mem.alloc(n * 4, struct.pack(f"<{n}I", *in_u), tag="in_u")
    p_if = mem.alloc(n * 4, struct.pack(f"<{n}f", *in_f), tag="in_f")
    args1 = (pack_slice(p_rot, n) + pack_slice(p_sg, 4) + pack_slice(p_dot, n) +
             pack_slice(p_of, n * 2) + pack_slice(p_iu, n) + pack_slice(p_if, n))
    simulate(backend, bpath, "k_sg_rotate_dot", (1, 1, 1), (64, 1, 1), mem, args1, trap_addr=p_trap, has_traps=True)
    sgsz = mem.read_u(p_sg, 4)
    got_rot = struct.unpack(f"<{n}I", mem.read_bytes(p_rot, n * 4))
    got_dot = struct.unpack(f"<{n}i", mem.read_bytes(p_dot, n * 4))
    got_f = struct.unpack(f"<{n*2}f", mem.read_bytes(p_of, n * 2 * 4))
    for i in range(n):
        sg_base = (i // sgsz) * sgsz
        lane = i % sgsz
        src_i = sg_base + ((lane + 5) % sgsz)
        exp_rot = (src_i % sgsz) * 10 + 1 + (src_i // 32)
        assert got_rot[i] == exp_rot, f"{tgt} rotate[{i}] {got_rot[i]} != {exp_rot}"
        uv = in_u[i]
        d1 = ((uv & 0xFF) + ((uv >> 8) & 0xFF) + ((uv >> 16) & 0xFF) + ((uv >> 24) & 0xFF))
        d2 = d1 + sbyte(uv, 0) + sbyte(uv, 8) + sbyte(uv, 16) + sbyte(uv, 24)
        assert got_dot[i] == d2, f"{tgt} dot[{i}] {got_dot[i]} != {d2}"
        assert abs(got_f[i * 2] - f16_to_f32_simple(f32_to_f16_simple(in_f[i]))) < 0.05, f"{tgt} f16[{i}]"
        assert abs(got_f[i * 2 + 1] - bf16_u16_to_f32(f32_to_bf16_u16(in_f[i]))) < 0.05, f"{tgt} bf16[{i}]"

    # 2. k_coop_16x16 (16x16x16 FP16*FP16 + F32 -> F32)
    af = [((r * 2 + c) % 5) * 0.5 - 0.5 for r in range(16) for c in range(16)]
    bf = [((c + r * 3) % 4) * 0.5 for r in range(16) for c in range(16)]
    ha = [f32_to_f16_simple(v) for v in af]
    hb = [f32_to_f16_simple(v) for v in bf]
    hc = [(r * 3 + c) * 0.125 for r in range(16) for c in range(16)]
    pa = mem.alloc(256 * 2, struct.pack("<256H", *ha), tag="mma_a")
    pb = mem.alloc(256 * 2, struct.pack("<256H", *hb), tag="mma_b")
    pc = mem.alloc(256 * 4, struct.pack("<256f", *hc), tag="mma_c")
    pd = mem.alloc(256 * 4, tag="mma_d")
    args2 = struct.pack("<QQQQI", pa, pb, pc, pd, 16)
    simulate(backend, bpath, "k_coop_16x16", (1, 1, 1), (64, 1, 1), mem, args2, trap_addr=p_trap, has_traps=True)
    got_d = struct.unpack("<256f", mem.read_bytes(pd, 256 * 4))
    for r in range(16):
        for c in range(16):
            exp = hc[r * 16 + c] + sum(af[r * 16 + k] * bf[k * 16 + c] for k in range(16))
            assert abs(got_d[r * 16 + c] - exp) < 0.02, f"{tgt} mma[{r},{c}] {got_d[r*16+c]} != {exp}"


def test_strategy_b_trap(ficshc, backend, tgt, tmp, *, simulate=run_bin):
    bpath = compile_gpu(ficshc, f"{backend}:{tgt}", os.path.join(ROOT, "tests/gpu/p1b_strategy_b_trap.fsc"),
                        os.path.join(tmp, f"trap_{tgt}"))
    mem = make_mem(backend)
    n = 256
    p_out = mem.alloc(n * 4, tag="out")
    p_trap = mem.alloc(64, tag="trap")
    args = pack_slice(p_out, n) + struct.pack("<I", n)
    simulate(backend, bpath, "trap_before_barrier_k", (4, 1, 1), (64, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
    trap_state = mem.read_u(p_trap, 4)
    trap_kind = mem.read_u(p_trap + 4, 4)
    # Every backend publishes a complete record as state 2 (K11)
    assert trap_state == 2 and trap_kind == 1, f"{tgt} Strategy B expected state=2, kind=1, got state={trap_state}, kind={trap_kind}"
    # Verify non-trapping lanes survived past the barrier
    assert mem.read_u(p_out, 4) == 2, f"{tgt} Strategy B expected out[0]==2, got {mem.read_u(p_out, 4)}"


def test_spill_stress(ficshc, backend, tgt, spill_src, tmp, *, simulate=run_bin):
    bpath = compile_gpu(ficshc, f"{backend}:{tgt}", spill_src, os.path.join(tmp, f"spill_{tgt}"))
    if backend == "amd":
        _c, ks = sim_amd_hsaco.parse_hsaco(bpath)
        assert ks["spill_k"]["scratch_bytes"] > 64, f"{tgt} expected scratch spills > 64, got {ks['spill_k']['scratch_bytes']}"
    else:
        _s, ks = sim_nv_cubin.parse_cubin(bpath)
        assert ks["spill_k"]["local_bytes"] > 64, f"{tgt} expected local spills > 64, got {ks['spill_k']['local_bytes']}"
    mem = make_mem(backend)
    n = 32
    inp = [(i % 9) * 0.25 + 0.5 for i in range(n)]
    p_out = mem.alloc(n * 4, tag="out")
    p_in = mem.alloc(n * 4, struct.pack(f"<{n}f", *inp), tag="in")
    p_trap = mem.alloc(64, tag="trap")
    args = pack_slice(p_out, n) + pack_slice(p_in, n) + struct.pack("<I", n)
    simulate(backend, bpath, "spill_k", (1, 1, 1), (32, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
    got = struct.unpack(f"<{n}f", mem.read_bytes(p_out, n * 4))
    def f32(v): return struct.unpack("<f", struct.pack("<f", v))[0]
    for i in range(n):
        base = f32(inp[i])
        vals = [f32(base + 1.0)]
        for k in range(1, 270):
            c = ((k % 4) + 1) * 0.25
            vals.append(f32(f32(vals[-1] * 0.5) + f32(c * base)))
        acc = 0.0
        for k in range(269, -1, -1):
            acc = f32(f32(acc * 0.75) + vals[k])
        exp = acc
        assert abs(got[i] - exp) <= max(1e-4, abs(exp) * 1e-4), f"{tgt} spill[{i}] {got[i]} != {exp}"


def test_subgroup_votes(ficshc, backend, tgt, tmp, *, simulate=run_bin):
    bpath = compile_gpu(ficshc, f"{backend}:{tgt}", os.path.join(ROOT, "tests/gpu/k5_ballot64.fsc"),
                        os.path.join(tmp, f"k5_ballot_{tgt}"))
    mem = make_mem(backend)
    p_trap = mem.alloc(64, tag="trap")
    n = 64
    p_out = mem.alloc(n * 8 * 8, tag="ballot_out")
    args = pack_slice(p_out, n * 8) + struct.pack("<I", n)
    simulate(backend, bpath, "k5_ballot_kernel", (1, 1, 1), (64, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
    got = struct.unpack(f"<{n * 8}Q", mem.read_bytes(p_out, n * 8 * 8))
    exp_sgsz = 64 if (backend == "amd" and tgt.startswith("gfx9")) else 32
    exp_b = 0
    for k in range(exp_sgsz):
        if (k & 1) == 0 or k == 40:
            exp_b |= (1 << k)
    exp_cnt = bin(exp_b).count("1")
    exp_fst = 37 if exp_sgsz > 37 else 64
    exp_lst = max(k for k in range(exp_sgsz) if (exp_b >> k) & 1)
    exp_hf = (2 if exp_sgsz > 40 else 0) | (1 if exp_sgsz > 42 else 0)
    for g in range(n):
        base = g * 8
        lane = g % exp_sgsz
        exp_rnk = bin(exp_b & ((1 << lane) - 1)).count("1")
        assert got[base + 0] == exp_sgsz, f"{tgt} sgsz[{g}]={got[base+0]} != {exp_sgsz}"
        assert got[base + 1] == lane, f"{tgt} lane[{g}]={got[base+1]} != {lane}"
        assert got[base + 2] == exp_b, f"{tgt} ballot[{g}]=0x{got[base+2]:016x} != 0x{exp_b:016x}"
        assert got[base + 3] == exp_cnt, f"{tgt} count[{g}]={got[base+3]} != {exp_cnt}"
        assert got[base + 4] == exp_rnk, f"{tgt} rank[{g}]={got[base+4]} != {exp_rnk}"
        assert got[base + 5] == exp_fst, f"{tgt} first[{g}]={got[base+5]} != {exp_fst}"
        assert got[base + 6] == exp_lst, f"{tgt} last[{g}]={got[base+6]} != {exp_lst}"
        assert got[base + 7] == exp_hf, f"{tgt} has[{g}]={got[base+7]} != {exp_hf}"


def wave64_ref_ops():
    """Expected w64_ops outputs (tests/gpu/k2_wave64.fsc): 24 i32 slots and 4 u64 slots per thread, 2 subgroups of 64."""
    want_i, want_u = [], []
    for g in range(128):
        sb, l = (g // 64) * 64, g % 64
        val = lambda k: (k % 64) * 3 - 50 + (k // 64) * 5
        vals = [val(sb + k) for k in range(64)]
        uv = [v + 100 + (1 << 32) for v in vals]
        v = vals[l]
        row = [1 if l == 0 else 0, 1, 1, 0x55555555, 0x55555555, vals[0], vals[45], vals[(l + 1) % 64],
               vals[(l + 33) % 64], vals[l ^ 1], vals[l ^ 32], vals[l - 2 if l >= 2 else l],
               vals[l + 3 if l + 3 < 64 else l], vals[l + 40 if l + 40 < 64 else l], vals[(l + 37) % 64],
               sum(vals), min(vals), max(vals), sum(vals[:l + 1]), sum(vals[:l]),
               min(vals[1::2]) if l & 1 else -777, sum(vals[32:]) if l >= 32 else -777,
               sum(vals[k] for k in range(0, l + 1, 3)) if l % 3 == 0 else -777, v]
        want_i += row
        want_u += [sum(uv), min(uv), max(uv), sum(uv[:l])]
    return want_i, want_u


def wave64_ref_div(data):
    out, c0, c1 = [], 0, 0
    for i in range(128):
        lane = i & 63
        acc = data[i & 255]
        k = 0
        while k < (lane % 7) + (lane >> 5) * 3:
            acc = (acc * 3 + k) & 0xFFFFFFFF if (acc & 1) == 0 else acc ^ (k << 4)
            if lane >= 48 and k == 2:
                break
            k += 1
        if lane >= 32:
            c0 = (c0 + (acc & 0xFF)) & 0xFFFFFFFF
            if (lane & 3) == 1:
                c1 = max(c1, acc)
        out.append((acc + 64 * 0x10000) & 0xFFFFFFFF)
    return out, [c0, c1, 64, 0xFFFFFFFF]


def wave64_ref_mask(i, n, reps, data):
    x = 0
    for k in range(60):
        x ^= (n * (2 * k + 3) + 0xF000000000000000 + (k << 40) + 7 * k + 1) & 0xFFFFFFFFFFFFFFFF
    acc = i
    for r in range(reps + (i & 3) + ((i >> 5) & 1) * 2):
        acc = (acc * 3 + data[(i + r) & 1023]) & 0xFFFFFFFF
        if (acc & 1) == 0:
            acc ^= 0x5555
    return (acc + ((x ^ (x >> 32)) & 0xFFFFFFFF)) & 0xFFFFFFFF


W64_KERNELS = ("w64_ops", "w64_ballot", "w64_div", "w64_mask", "w64_mma", "w64_mma_cap")


def test_wave64(ficshc, backend, tgt, tmp, extra_flags=None, tag="w64", *, simulate=run_bin):
    """tests/gpu/k2_wave64.fsc (@kernel(subgroup_size = 64)): AMD only (NVIDIA builds skip every kernel). RDNA runs
    the kernels wave64 (half-wave LDS permutes joined by v_permlane64_b32 on gfx11+, by an LDS exchange on gfx10)."""
    bpath = compile_gpu(ficshc, f"{backend}:{tgt}", os.path.join(ROOT, "tests/gpu/k2_wave64.fsc"),
                        os.path.join(tmp, f"{tag}_{tgt}"), extra_flags)
    _cpu, ks = sim_amd_hsaco.parse_hsaco(bpath)
    for kn in W64_KERNELS:
        assert ks[kn]["wave_size"] == 64, f"{tgt} {kn}: kernel descriptor says wave{ks[kn]['wave_size']}"
    mem = make_mem(backend)
    p_trap = mem.alloc(64, tag="trap")

    p_oi = mem.alloc(128 * 24 * 4, tag="out_i")
    p_ou = mem.alloc(128 * 4 * 8, tag="out_u")
    p_mt = mem.alloc(16, tag="meta")
    simulate(backend, bpath, "w64_ops", (1, 1, 1), (128, 1, 1), mem,
            pack_slice(p_oi, 128 * 24) + pack_slice(p_ou, 128 * 4) + pack_slice(p_mt, 4), trap_addr=p_trap, has_traps=True)
    meta = struct.unpack("<3I", mem.read_bytes(p_mt, 12))
    assert meta == (64, 2, 2), f"{tgt} w64_ops: subgroup size / counts {meta} != (64, 2, 2)"
    got_i = struct.unpack(f"<{128 * 24}i", mem.read_bytes(p_oi, 128 * 24 * 4))
    got_u = struct.unpack(f"<{128 * 4}Q", mem.read_bytes(p_ou, 128 * 4 * 8))
    want_i, want_u = wave64_ref_ops()
    for k in range(128 * 24):
        assert got_i[k] == (want_i[k] if want_i[k] < 0x80000000 else want_i[k] - (1 << 32)), \
            f"{tgt} w64_ops thread {k // 24} slot {k % 24}: {got_i[k]} != {want_i[k]}"
    for k in range(128 * 4):
        assert got_u[k] == want_u[k], f"{tgt} w64_ops thread {k // 4} u64 slot {k % 4}: {got_u[k]} != {want_u[k]}"

    p_b = mem.alloc(64 * 8 * 8, tag="ballot")
    simulate(backend, bpath, "w64_ballot", (1, 1, 1), (64, 1, 1), mem, pack_slice(p_b, 512), trap_addr=p_trap, has_traps=True)
    got_b = struct.unpack("<512Q", mem.read_bytes(p_b, 512 * 8))
    eb = sum(1 << k for k in range(64) if (k & 1) == 0 or k == 41)
    for g in range(64):
        want = [64, g, eb, 33, bin(eb & ((1 << g) - 1)).count("1"), 37, 62, 2]
        assert list(got_b[g * 8:g * 8 + 8]) == want, f"{tgt} w64_ballot thread {g}: {got_b[g * 8:g * 8 + 8]} != {want}"

    data = [(i * 2654435761) & 0xFFFFFFFF for i in range(1024)]
    p_data = mem.alloc(1024 * 4, struct.pack("<1024I", *data), tag="data")
    p_dv = mem.alloc(128 * 4, tag="div")
    p_ct = mem.alloc(16, struct.pack("<4I", 0, 0, 0, 0), tag="ctr")
    simulate(backend, bpath, "w64_div", (1, 1, 1), (128, 1, 1), mem,
            pack_slice(p_dv, 128) + pack_slice(p_ct, 4) + pack_slice(p_data, 1024), trap_addr=p_trap, has_traps=True)
    want_dv, want_ct = wave64_ref_div(data)
    assert list(struct.unpack("<128I", mem.read_bytes(p_dv, 512))) == want_dv, f"{tgt} w64_div outputs"
    assert list(struct.unpack("<4I", mem.read_bytes(p_ct, 16))) == want_ct, f"{tgt} w64_div atomics"

    p_mk = mem.alloc(64 * 4, tag="mask")
    simulate(backend, bpath, "w64_mask", (1, 1, 1), (64, 1, 1), mem,
            pack_slice(p_mk, 64) + pack_slice(p_data, 1024) + struct.pack("<II", 7, 5), trap_addr=p_trap, has_traps=True)
    got_mk = struct.unpack("<64I", mem.read_bytes(p_mk, 256))
    for i in range(64):
        assert got_mk[i] == wave64_ref_mask(i, 7, 5, data), f"{tgt} w64_mask[{i}]"

    af = [((r * 2 + c) % 5) * 0.5 - 0.5 for r in range(16) for c in range(16)]
    bf = [((c + r * 3) % 4) * 0.5 for r in range(16) for c in range(16)]
    hc = [(r * 3 + c) * 0.125 for r in range(16) for c in range(16)]
    pa = mem.alloc(512, struct.pack("<256H", *[f32_to_f16_simple(v) for v in af]), tag="mma_a")
    pb = mem.alloc(512, struct.pack("<256H", *[f32_to_f16_simple(v) for v in bf]), tag="mma_b")
    pc = mem.alloc(1024, struct.pack("<256f", *hc), tag="mma_c")
    pd = mem.alloc(1024, tag="mma_d")
    simulate(backend, bpath, "w64_mma", (1, 1, 1), (64, 1, 1), mem, struct.pack("<QQQQ", pa, pb, pc, pd),
            trap_addr=p_trap, has_traps=True)
    want_d = [hc[r * 16 + c] + sum(af[r * 16 + k] * bf[k * 16 + c] for k in range(16)) for r in range(16) for c in range(16)]
    got_d = struct.unpack("<256f", mem.read_bytes(pd, 1024))
    for k in range(256):
        assert abs(got_d[k] - want_d[k]) < 0.02, f"{tgt} w64_mma[{k // 16},{k % 16}] {got_d[k]} != {want_d[k]}"

    # w64_mma_cap: the same under max_regs = 32, with 10 live u64 values rotated around it 5 times
    m64 = 0xFFFFFFFFFFFFFFFF
    d64 = [((k * 0x9E3779B97F4A7C15) ^ (k << 17) ^ 0xDEADBEEF) & m64 for k in range(256)]
    p_d64 = mem.alloc(256 * 8, struct.pack("<256Q", *d64), tag="cap_data")
    p_x = mem.alloc(64 * 8, tag="cap_out")
    pd2 = mem.alloc(1024, tag="cap_d")
    simulate(backend, bpath, "w64_mma_cap", (1, 1, 1), (64, 1, 1), mem,
            struct.pack("<QQQQ", pa, pb, pc, pd2) + pack_slice(p_x, 64) + pack_slice(p_d64, 256) + struct.pack("<I", 5),
            trap_addr=p_trap, has_traps=True)
    got_d = struct.unpack("<256f", mem.read_bytes(pd2, 1024))
    for k in range(256):
        assert abs(got_d[k] - want_d[k]) < 0.02, f"{tgt} w64_mma_cap[{k // 16},{k % 16}] {got_d[k]} != {want_d[k]}"
    got_x = struct.unpack("<64Q", mem.read_bytes(p_x, 512))
    for i in range(64):
        x = [d64[(i + k) & 255] for k in range(10)]
        for _ in range(5):
            t = x[0]
            x = [(x[1] * 3 + x[9]) & m64, x[2], x[3] ^ x[8], x[4], (x[5] + x[7]) & m64, x[6], x[7], x[8], x[9], t ^ x[6]]
        want = (x[0] + x[1] * 3 + (x[2] ^ x[3]) + x[4] * 5 + x[5] + (x[6] ^ x[7]) + x[8] * 7 + x[9]) & m64
        assert got_x[i] == want, f"{tgt} w64_mma_cap out[{i}] 0x{got_x[i]:x} != 0x{want:x}"


G6B_KERNELS = ("ww_hdr", "ww_hdr64", "ww_body", "ww_body64", "ww_scan64", "ww_shuf64", "ww_part48")


def g6b_ref(kn, d, i):
    """Expected output of lane i of a tests/gpu/g6b_wwm.fsc kernel (the same reference as its main())."""
    m = 0xFFFFFFFF
    lv = i & 7  # the k at which lane i leaves the loop (ww_body*, ww_scan64)
    if kn in ("ww_hdr", "ww_hdr64", "ww_shuf64"):
        x, k = d[i], 0
        while k < 3 + lv:
            y = (x * 3 + k) & m
            if (((k + i) & 7) if kn == "ww_shuf64" else (y & 7)) == 5:
                return y ^ 0x55
            x, k = y, k + 1
        return x
    if kn == "ww_body":
        return (d[i] * 3 + lv) & m
    if kn == "ww_body64":
        return (d[i] * 3 + lv + 0x1234) & m
    if kn == "ww_part48":  # one 48-lane subgroup per workgroup
        g = i - i % 48
        return (sum(d[g:g + 48]) + 3 * sum(x >> 3 for x in d[g:i + 1])) & m
    c = sum(1 for j in range(i - i % 64, i + 1) if (j & 7) >= lv)  # ww_scan64
    return (d[i] * 3 + c * (lv + 1)) & m


def test_g6b_wwm(ficshc, backend, tgt, tmp, extra_flags=None, tag="g6b", watchdog=True, check=True, *, simulate=run_bin):
    """tests/gpu/g6b_wwm.fsc: subgroup reductions, scans and the gfx11+ wave64 cross-half shuffle (EXEC = all lanes)
    inside loops whose exited lanes still hold a value. AMD only. Returns {kernel: (wrong lanes, first wrong lane, got,
    want)}; with check, fails on the first kernel with a wrong lane."""
    bpath = compile_gpu(ficshc, f"{backend}:{tgt}", os.path.join(ROOT, "tests/gpu/g6b_wwm.fsc"),
                        os.path.join(tmp, f"{tag}_{tgt}"), extra_flags, watchdog)
    n = 128
    d = [(i * 2654435761 + 12345) & 0xFFFFFFFF for i in range(n)]
    out = {}
    for kn in G6B_KERNELS:
        mem = make_mem(backend)
        p_trap = mem.alloc(64, tag="trap")
        p_o = mem.alloc(n * 4, tag="out")
        p_d = mem.alloc(n * 4, struct.pack(f"<{n}I", *d), tag="data")
        wg = 48 if kn == "ww_part48" else 64
        simulate(backend, bpath, kn, (2, 1, 1), (wg, 1, 1), mem, pack_slice(p_o, n) + pack_slice(p_d, n),
                trap_addr=p_trap, has_traps=watchdog)
        got = struct.unpack(f"<{n}I", mem.read_bytes(p_o, n * 4))
        wrong = [i for i in range(2 * wg) if got[i] != g6b_ref(kn, d, i)]
        w0 = wrong[0] if wrong else -1
        out[kn] = (len(wrong), w0, got[w0] if wrong else 0, g6b_ref(kn, d, w0) if wrong else 0)
        if check:
            assert not wrong, f"{tgt} {kn}: {len(wrong)}/{2 * wg} lanes wrong, e.g. lane {w0}: {got[w0]:#x} != {g6b_ref(kn, d, w0):#x}"
    return out


# tests/gpu/k6_coop_wg.fsc: (kernel, workgroup x, workgroup y); cwdyn has no fixed workgroup and runs at 80.
COOP_WG_KERNELS = (("cw16", 16, 1), ("cw32", 32, 1), ("cw48", 48, 1), ("cw64", 64, 1), ("cw96", 96, 1),
                   ("cw128", 128, 1), ("cw16x6", 16, 6), ("cw4x4", 4, 4), ("cwdyn", 80, 1))


def coop_wg_wave64_src(tmp, tag):
    """tests/gpu/k6_coop_wg.fsc with every kernel requiring 64-lane subgroups (wave64 on RDNA)."""
    src = os.path.join(ROOT, "tests/gpu/k6_coop_wg.fsc")
    with open(src, encoding="utf-8") as f:
        text = f.read()
    n = text.count("])\nfn cw") + text.count("@kernel\nfn cwdyn")
    assert n == len(COOP_WG_KERNELS), f"{src}: {n} kernel attributes, expected {len(COOP_WG_KERNELS)}"
    text = text.replace("])\nfn cw", "], subgroup_size = 64)\nfn cw").replace("@kernel\nfn cwdyn", "@kernel(subgroup_size = 64)\nfn cwdyn")
    out = os.path.join(tmp, f"k6_coop_wg_{tag}.fsc")
    with open(out, "w", encoding="utf-8") as f:
        f.write(text)
    return out


def test_coop_wg(ficshc, backend, tgt, tmp, extra_flags=None, tag="cw", check=True, src=None, *, simulate=run_bin):
    """tests/gpu/k6_coop_wg.fsc: @coop_mma is collective across the workgroup, so workgroups smaller than a subgroup,
    not a multiple of it, or several subgroups all get the exact D = A * B + C (C == D after the first k step), and every
    invocation sees it after the barrier. Returns {kernel: (wrong elements, first wrong index, got d, got out, want)};
    with check, fails on the first kernel with a wrong element."""
    bpath = compile_gpu(ficshc, f"{backend}:{tgt}", src or os.path.join(ROOT, "tests/gpu/k6_coop_wg.fsc"),
                        os.path.join(tmp, f"{tag}_{tgt}"), extra_flags)
    nt = 2
    ld = nt * 16
    nn = ld * ld
    av = [((r * 2 + c) % 5) * 0.5 - 0.5 for r in range(ld) for c in range(ld)]
    bv = [((c + r * 3) % 4) * 0.5 for r in range(ld) for c in range(ld)]
    cv = [(i % 17) * 0.125 for i in range(nn)]
    ref = [cv[r * ld + c] + sum(av[r * ld + p] * bv[p * ld + c] for p in range(ld)) for r in range(ld) for c in range(ld)]
    out = {}
    for kn, wx, wy in COOP_WG_KERNELS:
        mem = make_mem(backend)
        p_trap = mem.alloc(64, tag="trap")
        pa = mem.alloc(nn * 2, struct.pack(f"<{nn}H", *[f32_to_f16_simple(v) for v in av]), tag="a")
        pb = mem.alloc(nn * 2, struct.pack(f"<{nn}H", *[f32_to_f16_simple(v) for v in bv]), tag="b")
        pc = mem.alloc(nn * 4, struct.pack(f"<{nn}f", *cv), tag="c")
        pd = mem.alloc(nn * 4, struct.pack(f"<{nn}f", *([-12345.0] * nn)), tag="d")
        po = mem.alloc(nn * 4, struct.pack(f"<{nn}f", *([-777.0] * nn)), tag="out")
        simulate(backend, bpath, kn, (nt, nt, 1), (wx, wy, 1), mem, struct.pack("<QQQQQI", pa, pb, pc, pd, po, nt),
                trap_addr=p_trap, has_traps=True)
        assert mem.read_u(p_trap, 4) == 0, f"{tgt} {kn}: unexpected trap"
        gd = struct.unpack(f"<{nn}f", mem.read_bytes(pd, nn * 4))
        go = struct.unpack(f"<{nn}f", mem.read_bytes(po, nn * 4))
        wrong = [i for i in range(nn) if gd[i] != ref[i] or go[i] != ref[i]]
        w0 = wrong[0] if wrong else -1
        out[kn] = (len(wrong), w0, gd[w0] if wrong else 0.0, go[w0] if wrong else 0.0, ref[w0] if wrong else 0.0)
        if check:
            assert not wrong, (f"{tgt} {kn} (workgroup {wx}x{wy}): {len(wrong)}/{nn} elements wrong, e.g. [{w0}]: "
                               f"d {gd[w0]} out {go[w0]} != {ref[w0]}")
    return out


def test_fma_scalar(ficshc, backend, tgt, fma_src, tmp, *, simulate=run_bin):
    flags = []
    bpath = compile_gpu(ficshc, f"{backend}:{tgt}", fma_src, os.path.join(tmp, f"fma_{tgt}"), extra_flags=flags)
    mem = make_mem(backend)
    n = 64
    in_f_vals = [1.0 + 2.0 ** -12, -(1.0 + 2.0 ** -11)]
    in_d_vals = [1.0 + 2.0 ** -27, -(1.0 + 2.0 ** -26)]
    p_of = mem.alloc(n * 4, tag="out_f")
    p_od = mem.alloc(n * 8, tag="out_d")
    p_if = mem.alloc(8, struct.pack("<2f", *in_f_vals), tag="in_f")
    p_id = mem.alloc(16, struct.pack("<2d", *in_d_vals), tag="in_d")
    p_trap = mem.alloc(64, tag="trap")
    args = pack_slice(p_of, n) + pack_slice(p_od, n) + pack_slice(p_if, 2) + pack_slice(p_id, 2) + struct.pack("<I", n)
    simulate(backend, bpath, "fma_k", (2, 1, 1), (32, 1, 1), mem, args, has_traps=True, trap_addr=p_trap)
    assert mem.read_u(p_trap, 4) == 0, f"{tgt} fma: unexpected trap"
    got_f = struct.unpack(f"<{n}f", mem.read_bytes(p_of, n * 4))
    got_d = struct.unpack(f"<{n}d", mem.read_bytes(p_od, n * 8))
    for i in range(n):
        assert got_f[i] == 2.0 ** -24, f"{tgt} fma f32[{i}] {got_f[i]!r} != {2.0 ** -24!r}"
        assert got_d[i] == 2.0 ** -54, f"{tgt} fma f64[{i}] {got_d[i]!r} != {2.0 ** -54!r}"


def run_target(ficshc: str, backend: str, tgt: str, alu_src: str, spill_src: str, fma_src: str, tmp: str,
               *, all_rdna: bool = False, check_waits: bool = False) -> str:
    """The nine suites for one target (eleven on AMD). Each target compiles into its own subdirectories, so targets run
    in parallel."""
    simulate = partial(run_bin, expected_cpu=tgt if all_rdna else None, check_waits=check_waits)
    test_alu_mem(ficshc, backend, tgt, alu_src, tmp, simulate=simulate)
    test_sgemm_tiled(ficshc, backend, tgt, tmp, simulate=simulate)
    test_scan_hist(ficshc, backend, tgt, tmp, simulate=simulate)
    test_vk_caps_mma(ficshc, backend, tgt, tmp, simulate=simulate)
    test_strategy_b_trap(ficshc, backend, tgt, tmp, simulate=simulate)
    test_spill_stress(ficshc, backend, tgt, spill_src, tmp, simulate=simulate)
    test_subgroup_votes(ficshc, backend, tgt, tmp, simulate=simulate)
    test_fma_scalar(ficshc, backend, tgt, fma_src, tmp, simulate=simulate)
    test_coop_wg(ficshc, backend, tgt, tmp, simulate=simulate)
    if backend == "amd":
        test_wave64(ficshc, backend, tgt, tmp, simulate=simulate)
        test_g6b_wwm(ficshc, backend, tgt, tmp, watchdog=False, simulate=simulate)
        return f"[SIM PASS] {backend}:{tgt:14s} (11/11 numerical & safety suites: 0 mismatches)"
    return f"[SIM PASS] {backend}:{tgt:14s} (9/9 numerical & safety suites: 0 mismatches)"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ficshc", default=FICSHC)
    ap.add_argument("--amd-only", action="store_true")
    ap.add_argument("--nvidia-only", action="store_true")
    ap.add_argument("--all-rdna", action="store_true",
                    help="simulate only the documented RDNA targets, including generic profiles")
    ap.add_argument("--check-waits", action="store_true",
                    help="check modeled AMD wait dependencies and barriers (requires --all-rdna)")
    ap.add_argument("--jobs", type=int, default=1, help="targets simulated in parallel (default 1)")
    args = ap.parse_args()

    if args.check_waits and not args.all_rdna:
        ap.error("--check-waits requires --all-rdna")
    amd_list = [] if args.nvidia_only else AMD_TARGETS
    nv_list = [] if args.amd_only else NVIDIA_TARGETS
    if args.all_rdna:
        if args.nvidia_only:
            ap.error("--all-rdna cannot be used with --nvidia-only")
        try:
            amd_list = [target["name"] for target in rdna_targets()]
        except (OSError, ValueError) as exc:
            ap.exit(1, f"[SIM FAIL] {exc}\n")
        nv_list = []

    with tempfile.TemporaryDirectory() as tmp:
        alu_src = os.path.join(tmp, "alu_mem.fsc")
        with open(alu_src, "w", encoding="utf-8") as f:
            f.write(ALU_MEM_FSC)
        spill_src = os.path.join(tmp, "spill_stress.fsc")
        with open(spill_src, "w", encoding="utf-8") as f:
            f.write(build_spill_fsc())
        fma_src = os.path.join(tmp, "fma_scalar.fsc")
        with open(fma_src, "w", encoding="utf-8") as f:
            f.write(FMA_SCALAR_FSC)

        work = [(b, t) for b, tl in (("amd", amd_list), ("nvidia", nv_list)) for t in tl]
        total_runs = 0
        if args.jobs <= 1:
            for backend, tgt in work:
                print(run_target(args.ficshc, backend, tgt, alu_src, spill_src, fma_src, tmp,
                                 all_rdna=args.all_rdna, check_waits=args.check_waits))
                total_runs += 11 if backend == "amd" else 9
        else:
            with concurrent.futures.ProcessPoolExecutor(max_workers=args.jobs) as ex:
                futs = [ex.submit(run_target, args.ficshc, b, t, alu_src, spill_src, fma_src, tmp,
                                  all_rdna=args.all_rdna, check_waits=args.check_waits) for b, t in work]
                for (b, t), fu in zip(work, futs):
                    try:
                        print(fu.result())
                    except Exception as e:  # report which target failed, then stop
                        print(f"[SIM FAIL] {b}:{t}: {e}", file=sys.stderr)
                        for other in futs:
                            other.cancel()
                        return 1
                    total_runs += 11 if b == "amd" else 9

    print(f"ALL_ISA_SIM_OK: {total_runs} target x suite runs passed with 0 mismatches")
    return 0


if __name__ == "__main__":
    sys.exit(main())
