#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Offline Metal backend tests: compile -> verify MSL -> simulate -> verify bundle.

Runs without Apple hardware or the Metal toolchain. Usage:
    python3 tests/gpu/test_metal_offline.py [FICSHC]
"""

from __future__ import annotations

import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "gpu" / "metal"
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))

from metal_msl import parse_msl  # noqa: E402
from sim_metal_msl import MetalSim, Sampler2D, Texture2D  # noqa: E402
from verify_metal_msl import verify_bundle_bytes  # noqa: E402

FICSHC = str(Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "build" / "ficshc").resolve())
WORK = Path(tempfile.mkdtemp(prefix="ficsh-metal-offline-"))


def ok(msg: str) -> None:
    print(f"  ok: {msg}")


def fail(msg: str) -> None:
    print(f"  FAIL: {msg}", file=sys.stderr)
    raise SystemExit(1)


def run(args: list[str], expect_ok: bool = True) -> subprocess.CompletedProcess:
    p = subprocess.run(args, capture_output=True, text=True, timeout=120)
    if expect_ok and p.returncode != 0:
        fail(f"command failed ({p.returncode}): {' '.join(args)}\n{p.stdout}\n{p.stderr}")
    return p


def compile_msl(name: str, target: str = "metal:3.2") -> tuple[Path, str]:
    d = WORK / f"{name}_{target.replace(':', '_')}"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    run([FICSHC, f"--gpu={target}", "--gpu-emit-only", f"--gpu-emit-dir={d}", str(FIX / f"{name}.fsc")])
    metals = sorted(d.glob("*.metal"))
    if not metals:
        fail(f"{name} produced no .metal artifact")
    for m in metals:
        run([sys.executable, str(TOOLS / "verify_metal_msl.py"), str(m)])
    return metals[0], metals[0].read_text(encoding="utf-8")


def sim(name: str, kernel: str, args: bytes, wg: tuple[int, int, int], groups=(1, 1, 1)):
    path, text = compile_msl(name)
    mod = parse_msl(text)
    s = MetalSim(mod)
    trap = s.launch(kernel, args, wg=wg, groups=groups)
    return s, trap


def test_msl_fixtures() -> None:
    for name in ["saxpy", "histogram", "shared_reverse", "subgroup", "trap_barrier",
                 "vector_u8x16", "loop_cond", "bundle_launch"]:
        compile_msl(name)
    ok("compile + MSL verifier for compute fixtures")


def test_simulator() -> None:
    # SAXPY
    s = MetalSim(parse_msl(compile_msl("saxpy")[1]))
    x = s.alloc_global(struct.pack("<4f", 1, 2, 3, 4))
    y = s.alloc_global(struct.pack("<4f", 10, 20, 30, 40))
    trap = s.launch("ficsh_k_saxpy", struct.pack("<QQQQfI", x, 4, y, 4, 2.0, 4), wg=(8, 1, 1))
    got = struct.unpack("<4f", s.read_bytes(y, 16))
    if got != (12.0, 24.0, 36.0, 48.0) or struct.unpack_from("<I", trap, 0)[0] != 0:
        fail(f"saxpy simulation wrong: {got}")
    ok("simulate saxpy")

    # Histogram (global atomic fetch_add)
    s = MetalSim(parse_msl(compile_msl("histogram")[1]))
    out = s.alloc_global(bytearray(12))
    a = s.alloc_global(bytes([0, 1, 2, 1]))
    trap = s.launch("ficsh_k_khist", struct.pack("<QQQQI", out, 3, a, 4, 4), wg=(8, 1, 1))
    got = struct.unpack("<3I", s.read_bytes(out, 12))
    if got != (1, 2, 1) or struct.unpack_from("<I", trap, 0)[0] != 0:
        fail(f"histogram simulation wrong: {got}")
    ok("simulate histogram atomics")

    # Shared memory + workgroup barrier
    s = MetalSim(parse_msl(compile_msl("shared_reverse")[1]))
    out = s.alloc_global(bytearray(128))
    trap = s.launch("ficsh_k_kshared", struct.pack("<QQ", out, 32), wg=(32, 1, 1))
    got = struct.unpack("<32I", s.read_bytes(out, 128))
    want = tuple(range(32, 0, -1))
    if got != want:
        fail(f"shared_reverse simulation wrong: {got}")
    ok("simulate shared memory + barrier")

    # SIMD-group reduce + ballot + broadcast
    s = MetalSim(parse_msl(compile_msl("subgroup")[1]))
    out = s.alloc_global(bytearray(12))
    trap = s.launch("ficsh_k_ksg", struct.pack("<QQI", out, 3, 32), wg=(32, 1, 1))
    got = struct.unpack("<3I", s.read_bytes(out, 12))
    if got != (496, 0, 0xFFFFFFFF):
        fail(f"subgroup simulation wrong: {got}")
    ok("simulate SIMD-group reduce/ballot/broadcast")

    # Bounds trap with workgroup barrier: poisoned lanes must reach the barrier and first trap wins.
    s = MetalSim(parse_msl(compile_msl("trap_barrier")[1]))
    out = s.alloc_global(struct.pack("<16I", *range(16)))
    trap = s.launch("ficsh_k_ktrapbar", struct.pack("<QQI", out, 16, 16), wg=(32, 1, 1))
    state, kind = struct.unpack_from("<II", trap, 0)
    bad, exp = struct.unpack_from("<QQ", trap, 32)
    got = struct.unpack("<16I", s.read_bytes(out, 64))
    if state != 2 or kind != 1 or bad != 16 or exp != 16 or got != (0,) * 16:
        fail(f"trap_barrier simulation wrong: state={state} kind={kind} bad={bad} exp={exp} out={got}")
    ok("simulate trap poison + barrier + trap record")

    # u8x16 packed-byte vector arithmetic and hadd
    s = MetalSim(parse_msl(compile_msl("vector_u8x16")[1]))
    a = s.alloc_global(bytes(range(1, 17)))
    out = s.alloc_global(bytearray(4))
    trap = s.launch("ficsh_k_k_scalar", struct.pack("<QQI4xQQ", a, 1, 10, out, 1), wg=(1, 1, 1))
    got = struct.unpack("<I", s.read_bytes(out, 4))[0]
    if got != 10264:
        fail(f"u8x16 simulation wrong: {got}")
    ok("simulate u8x16 vector add/extract/hadd")

    # Short-circuit loop conditions and break
    s = MetalSim(parse_msl(compile_msl("loop_cond")[1]))
    m = s.alloc_global(struct.pack("<4I", 5, 1, 9, 13))
    out = s.alloc_global(bytearray(16))
    trap = s.launch("ficsh_k_k_or", struct.pack("<QQQQ", m, 4, out, 4), wg=(4, 1, 1))
    got = struct.unpack("<4I", s.read_bytes(out, 16))
    if got != (302, 1, 306, 1):
        fail(f"loop_cond simulation wrong: {got}")
    ok("simulate control flow / loop conditions")


def test_bundles_and_gates() -> None:
    # Full bundle emitted into a host binary; verify metadata + embedded MSL against emit-only source.
    d = WORK / "bundle"
    d.mkdir()
    exe = d / "bundle_bin"
    run([FICSHC, "--gpu=metal:3.2", str(FIX / "bundle_launch.fsc"), "-o", str(exe)])
    run([FICSHC, "--gpu=metal:3.2", "--gpu-emit-only", f"--gpu-emit-dir={d}", str(FIX / "bundle_launch.fsc")])
    msl = next(d.glob("*.metal"))
    run([sys.executable, str(TOOLS / "verify_metal_msl.py"), str(msl), "--bundle", str(exe)])
    raw = exe.read_bytes()
    errs = verify_bundle_bytes(raw, parse_msl(msl.read_text()))
    if errs:
        fail("bundle verification: " + "; ".join(errs))
    ok("verify FICSHGPU bundle metadata + MSL blob")

    # Skips: fp64 kernel has a Metal skip record while the 32-bit kernel emits code.
    d2 = WORK / "skip"
    d2.mkdir()
    exe2 = d2 / "skip_bin"
    run([FICSHC, "--gpu=metal:3.2,vulkan:1.4", str(FIX / "skip_fp64.fsc"), "-o", str(exe2)])
    run([FICSHC, "--gpu=metal:3.2,vulkan:1.4", "--gpu-emit-only", f"--gpu-emit-dir={d2}", str(FIX / "skip_fp64.fsc")])
    msl2 = next(d2.glob("*.metal"))
    run([sys.executable, str(TOOLS / "verify_metal_msl.py"), str(msl2), "--bundle", str(exe2)])
    raw2 = exe2.read_bytes()
    pos = raw2.find(b"FICSHGPU")
    magic, ver, kcnt, bcnt, mcnt, total = struct.unpack_from("<8sIIIIQ", raw2, pos)
    skips = 0
    metal = 0
    for mi in range(mcnt):
        o = pos + 32 + kcnt * 24 + mi * 88
        be = struct.unpack_from("<I", raw2, o + 4)[0]
        if be == 6:
            metal += 1
        elif be == 5 and struct.unpack_from("<I", raw2, o + 16)[0] == 6:
            skips += 1
    if metal != 1 or skips != 1:
        fail(f"expected one Metal meta and one Metal skip record, got metal={metal} skips={skips}")
    ok("Metal skip record for fp64-required kernel")

    # Multiple MSL target versions emit separately.
    d3 = WORK / "multiver"
    d3.mkdir()
    run([FICSHC, "--gpu=metal:3.2,metal:4.1", "--gpu-emit-only", f"--gpu-emit-dir={d3}", str(FIX / "saxpy.fsc")])
    ms = sorted(d3.glob("*.metal"))
    if len(ms) != 2:
        fail(f"expected two MSL version artifacts, got {[m.name for m in ms]}")
    for m in ms:
        if "msl32" not in m.name and "msl41" not in m.name:
            fail(f"unexpected multi-version artifact name {m.name}")
        run([sys.executable, str(TOOLS / "verify_metal_msl.py"), str(m)])
    ok("component --gpu=metal:3.2,metal:4.1 emits two modules")

    # Ordered atomics require MSL 4.1.
    p = run([FICSHC, "--gpu=metal:3.2", "--gpu-emit-only", f"--gpu-emit-dir={WORK}", str(FIX / "ordered.fsc")], expect_ok=False)
    if p.returncode == 0 or "ordered atomics require MSL 4.1" not in p.stderr:
        fail(f"metal:3.2 ordered atomics should fail with an MSL 4.1 diagnostic, got: {p.stderr}")
    d4 = WORK / "ordered41"
    d4.mkdir()
    run([FICSHC, "--gpu=metal:4.1", "--gpu-emit-only", f"--gpu-emit-dir={d4}", str(FIX / "ordered.fsc")])
    m4 = next(d4.glob("*.metal"))
    run([sys.executable, str(TOOLS / "verify_metal_msl.py"), str(m4)])
    ok("ordered atomics gated to MSL 4.1")

    # Hard unsupported language features must fail loudly rather than emit invalid MSL.
    bad_f64 = WORK / "bad_f64.fsc"
    bad_f64.write_text("""import std.gpu
@kernel(workgroup = [32, 1, 1])
fn kf(out: []global f64, n: u32) { out[@global_id_x()] = out[@global_id_x()] + 1.0f64 }
fn main() -> i32 { return 0 }
""")
    p = run([FICSHC, "--gpu=metal", "--gpu-emit-only", f"--gpu-emit-dir={WORK}", str(bad_f64)], expect_ok=False)
    if p.returncode == 0 or "no double type" not in p.stderr:
        fail(f"f64 kernel should fail for Metal, got: {p.stderr}")
    bad_i64 = WORK / "bad_i64_atomic.fsc"
    bad_i64.write_text("""import std.gpu
@kernel(workgroup = [32, 1, 1])
fn ka(out: []global u64) { let _ = @atomic_fetch_add(&out[0], 1u64, relaxed) }
fn main() -> i32 { return 0 }
""")
    p = run([FICSHC, "--gpu=metal", "--gpu-emit-only", f"--gpu-emit-dir={WORK}", str(bad_i64)], expect_ok=False)
    if p.returncode == 0 or "64-bit atomics cannot target Metal" not in p.stderr:
        fail(f"i64 atomic kernel should fail for Metal, got: {p.stderr}")
    ok("unsupported f64 / 64-bit atomics fail loudly")


def test_graphics() -> None:
    # 1. Compile and verify graphics-only and mixed compute+graphics modules.
    _, tri_msl = compile_msl("triangle")
    tri_mod = parse_msl(tri_msl)
    tri_sim = MetalSim(tri_mod)

    # Triangle verts: instance 0 = CCW front-facing triangle, instance 1 = CW back-facing triangle.
    verts_data = struct.pack(
        "<24f",
        # instance 0 (CCW in NDC): lower-left, lower-right, top
        -0.8, -0.8, 0.25, 1.0,
         0.8, -0.8, 0.25, 1.0,
         0.0,  0.8, 0.25, 1.0,
        # instance 1 (CW in NDC): reversed winding
        -0.8, -0.8, 0.5, 1.0,
         0.0,  0.8, 0.5, 1.0,
         0.8, -0.8, 0.5, 1.0,
    )
    vbuf = tri_sim.alloc_global(verts_data)
    w, h = 16, 16
    vs_args = struct.pack("<QQf", vbuf, 6, 0.0)
    fs_args = struct.pack("<4ff", 1.0, 0.5, 0.25, 1.0, float(w))

    # Front-facing CCW rasterization + frag_coord gradient check.
    col, depth, trap = tri_sim.render_triangles(
        "ficsh_k_vs_tri", "ficsh_k_fs_tri", vs_args, fs_args,
        width=w, height=h, vertex_count=3, instance_count=1,
        clear_color=(0.0, 0.0, 0.0, 0.0),
    )
    if struct.unpack_from("<I", trap, 0)[0] != 0:
        fail(f"triangle render trapped: {trap[:16].hex()}")
    # Center pixel (8, 8) is inside the triangle; corner (0, 0) is outside.
    cx, cy = 8, 8
    got_c = col[cy * w + cx]
    want_r = (cx + 0.5) / w
    if (abs(got_c[0] - want_r) > 1e-4 or abs(got_c[1] - 0.5) > 1e-4 or
            abs(got_c[2] - 0.25) > 1e-4 or abs(got_c[3] - 1.0) > 1e-4):
        fail(f"triangle center pixel wrong: got={got_c} want=({want_r}, 0.5, 0.25, 1.0)")
    if col[0] != (0.0, 0.0, 0.0, 0.0):
        fail(f"triangle corner pixel should be clear color, got={col[0]}")
    if abs(depth[cy * w + cx] - 0.25) > 1e-4:
        fail(f"triangle center depth wrong: {depth[cy * w + cx]}")
    ok("rasterize CCW triangle + frag_coord/front_facing")

    # Back-facing CW triangle: magenta when uncull, clear when cull_back=True.
    vs_args_i1 = struct.pack("<QQf", vbuf + 3 * 16, 3, 0.0)
    col_back, _, _ = tri_sim.render_triangles(
        "ficsh_k_vs_tri", "ficsh_k_fs_tri", vs_args_i1, fs_args,
        width=w, height=h, vertex_count=3, instance_count=1,
        clear_color=(0.0, 0.0, 0.0, 0.0), cull_back=False,
    )
    if col_back[cy * w + cx] != (1.0, 0.0, 1.0, 1.0):
        fail(f"back-facing triangle should hit magenta branch, got={col_back[cy * w + cx]}")
    col_culled, _, _ = tri_sim.render_triangles(
        "ficsh_k_vs_tri", "ficsh_k_fs_tri", vs_args_i1, fs_args,
        width=w, height=h, vertex_count=3, instance_count=1,
        clear_color=(0.0, 0.0, 0.0, 0.0), cull_back=True,
    )
    if col_culled[cy * w + cx] != (0.0, 0.0, 0.0, 0.0):
        fail(f"culled back-facing triangle should remain clear, got={col_culled[cy * w + cx]}")
    ok("vertex instance/x_off + front_facing/backface cull")

    # 2. Check vertex_id + instance_id + x_off directly.
    pos_i1, trap_v = tri_sim.run_vertex(
        "ficsh_k_vs_tri", struct.pack("<QQf", vbuf, 6, 0.25), vertex_id=1, instance_id=1
    )
    if struct.unpack_from("<I", trap_v, 0)[0] != 0 or abs(pos_i1[0] - 0.25) > 1e-4 or abs(pos_i1[1] - 0.8) > 1e-4:
        fail(f"vs_tri instance_id/x_off wrong: {pos_i1}")

    # 3. Mixed compute + vertex + fragment module + depth test.
    _, mix_msl = compile_msl("gfx_depth_mixed")
    mix_sim = MetalSim(parse_msl(mix_msl))
    out_buf = mix_sim.alloc_global(bytearray(16))
    trap_k = mix_sim.launch("ficsh_k_k_fill", struct.pack("<QQfI", out_buf, 4, 3.5, 4), wg=(32, 1, 1))
    if struct.unpack_from("<I", trap_k, 0)[0] != 0 or struct.unpack("<4f", mix_sim.read_bytes(out_buf, 16)) != (3.5,) * 4:
        fail("mixed module compute kernel k_fill failed")
    quad_verts = struct.pack(
        "<24f",
        # Far triangle (z=0.75, covers whole screen)
        -1.0, -1.0, 0.75, 1.0,
         3.0, -1.0, 0.75, 1.0,
        -1.0,  3.0, 0.75, 1.0,
        # Near triangle (z=0.25, covers center-ish region)
        -0.5, -0.5, 0.25, 1.0,
         0.5, -0.5, 0.25, 1.0,
         0.0,  0.5, 0.25, 1.0,
    )
    qv = mix_sim.alloc_global(quad_verts)
    cb = mix_sim.alloc_global(struct.pack("<8f", 0.0, 1.0, 0.0, 1.0, 1.0, 0.0, 0.0, 1.0))
    col_d, _, trap_d = mix_sim.render_triangles(
        "ficsh_k_vs_quad", "ficsh_k_fs_depth",
        struct.pack("<QQ", qv, 6), struct.pack("<QQ", cb, 2),
        width=16, height=16, vertex_count=6,
        clear_color=(0.0, 0.0, 0.0, 1.0), depth_test=True,
    )
    if struct.unpack_from("<I", trap_d, 0)[0] != 0:
        fail(f"depth render trapped: {trap_d[:16].hex()}")
    if col_d[8 * 16 + 8] != (0.0, 1.0, 0.0, 1.0):
        fail(f"near green triangle should occlude far red triangle at center, got={col_d[8 * 16 + 8]}")
    if col_d[0] != (1.0, 0.0, 0.0, 1.0):
        fail(f"far red triangle should be visible at corner, got={col_d[0]}")
    ok("mixed compute+vertex+fragment module + depth occlusion")

    # 4. Embedded FICSHGPU bundles for graphics-only and mixed binaries.
    for fix_name, want_stages in [("triangle", {2, 3}), ("gfx_depth_mixed", {0, 2, 3})]:
        bd = WORK / f"gfx_bundle_{fix_name}"
        shutil.rmtree(bd, ignore_errors=True)
        bd.mkdir()
        exe = bd / f"{fix_name}_bin"
        run([FICSHC, "--gpu=metal:3.2", str(FIX / f"{fix_name}.fsc"), "-o", str(exe)])
        run([FICSHC, "--gpu=metal:3.2", "--gpu-emit-only", f"--gpu-emit-dir={bd}", str(FIX / f"{fix_name}.fsc")])
        msls = sorted(bd.glob("*.metal"))
        if not msls:
            fail(f"{fix_name} emitted no .metal file (check lead kernel naming)")
        run([sys.executable, str(TOOLS / "verify_metal_msl.py"), str(msls[0]), "--bundle", str(exe)])
        raw = exe.read_bytes()
        pos = raw.find(b"FICSHGPU")
        if pos < 0:
            fail(f"{fix_name} binary missing FICSHGPU bundle")
        _, _, kcnt, _, mcnt, _ = struct.unpack_from("<8sIIIIQ", raw, pos)
        got_stages = set()
        for mi in range(mcnt):
            o = pos + 32 + kcnt * 24 + mi * 88
            be = struct.unpack_from("<I", raw, o + 4)[0]
            if be == 6:
                got_stages.add(struct.unpack_from("<I", raw, o + 76)[0])
        if got_stages != want_stages:
            fail(f"{fix_name} bundle stages {got_stages} != {want_stages}")
    ok("graphics-only and mixed FICSHGPU bundles with stage metadata")

    # 5. Multi-version Metal graphics emit.
    md = WORK / "gfx_multiver"
    shutil.rmtree(md, ignore_errors=True)
    md.mkdir()
    run([FICSHC, "--gpu=metal:3.2,metal:4.1", "--gpu-emit-only", f"--gpu-emit-dir={md}", str(FIX / "triangle.fsc")])
    mms = sorted(md.glob("*.metal"))
    if len(mms) != 2:
        fail(f"expected two graphics MSL version artifacts, got {[m.name for m in mms]}")
    for m in mms:
        run([sys.executable, str(TOOLS / "verify_metal_msl.py"), str(m)])
    ok("multi-version metal:3.2,metal:4.1 graphics emit")

    # 6. Negative frontend and target gates for graphics stages.
    neg_cases = [
        ("bad_vs_ret.fsc", "--gpu=metal", "import std.gpu\n@vertex\nfn v() -> f32 { return 1.0f32 }\nfn main() -> i32 { return 0 }\n", "must return f32x4"),
        ("bad_fs_vid.fsc", "--gpu=metal", "import std.gpu\n@fragment\nfn f() -> f32x4 { let _ = @vertex_id(); return f32x4(0.0f32, 0.0f32, 0.0f32, 1.0f32) }\nfn main() -> i32 { return 0 }\n", "only valid in @vertex"),
        ("bad_vs_fc.fsc", "--gpu=metal", "import std.gpu\n@vertex\nfn v() -> f32x4 { return @frag_coord() }\nfn main() -> i32 { return 0 }\n", "only valid in @fragment"),
        ("bad_k_vid.fsc", "--gpu=metal", "import std.gpu\n@kernel(workgroup = [32, 1, 1])\nfn k(out: []global u32) { out[0] = @vertex_id() }\nfn main() -> i32 { return 0 }\n", "only valid in @vertex"),
        ("bad_vs_bar.fsc", "--gpu=metal", "import std.gpu\n@vertex\nfn v() -> f32x4 { @barrier_workgroup(); return f32x4(0.0f32, 0.0f32, 0.0f32, 1.0f32) }\nfn main() -> i32 { return 0 }\n", "barrier intrinsics are not available"),
        ("bad_vs_sg.fsc", "--gpu=metal", "import std.gpu\n@vertex\nfn v() -> f32x4 { let _ = @subgroup_size(); return f32x4(0.0f32, 0.0f32, 0.0f32, 1.0f32) }\nfn main() -> i32 { return 0 }\n", "subgroup intrinsics are not available"),
        ("bad_vs_vk.fsc", "--gpu=vulkan:1.4", "import std.gpu\n@vertex\nfn v() -> f32x4 { return f32x4(0.0f32, 0.0f32, 0.0f32, 1.0f32) }\nfn main() -> i32 { return 0 }\n", "Metal-only"),
    ]
    for fname, tgt, src, needle in neg_cases:
        fp = WORK / fname
        fp.write_text(src)
        p = run([FICSHC, tgt, "--gpu-emit-only", f"--gpu-emit-dir={WORK}", str(fp)], expect_ok=False)
        if p.returncode == 0 or needle not in p.stderr:
            fail(f"negative case {fname} should fail with {needle!r}, got rc={p.returncode}: {p.stderr}")
    ok("graphics frontend and target gating diagnostics")

    # 7. Negative verifier checks on tampered graphics MSL.
    tampered_cases = [
        ("missing_pos_attr", tri_msl.replace("float4 position [[position]];", "float4 position;"), "must carry [[position]]"),
        ("wrong_stage_meta", tri_msl.replace("stage=2", "stage=3", 1), "does not match [[vertex]]"),
        ("fs_barrier", tri_msl.replace("[[fragment]] __ficsh_fs_out ficsh_k_fs_tri(", "[[fragment]] __ficsh_fs_out ficsh_k_fs_tri(").replace(
            "case 1u: {", "case 1u: { threadgroup_barrier(mem_flags::mem_threadgroup);", 1
        ), "not available in [[fragment]]"),
    ]
    # Inject barrier into fragment body specifically, not vertex body.
    frag_idx = tri_msl.find("[[fragment]]")
    frag_case = tri_msl.find("case 1u: {", frag_idx)
    tampered_cases[2] = (
        "fs_barrier",
        tri_msl[:frag_case + len("case 1u: {")] + " threadgroup_barrier(mem_flags::mem_threadgroup);" + tri_msl[frag_case + len("case 1u: {"):],
        "not available in [[fragment]]",
    )
    for tname, tsrc, needle in tampered_cases:
        tp = WORK / f"{tname}.metal"
        tp.write_text(tsrc)
        p = run([sys.executable, str(TOOLS / "verify_metal_msl.py"), str(tp)], expect_ok=False)
        if p.returncode == 0 or needle not in p.stderr:
            fail(f"verifier tamper case {tname} should fail with {needle!r}, got rc={p.returncode}: {p.stderr}")
    ok("negative MSL verifier checks for graphics stages")


def test_graphics_advanced() -> None:
    # 1. Textured quad with perspective-correct varyings, flat provoking tint, discard, MRT, frag_depth.
    _, tv_msl = compile_msl("textured_vary")
    tv_sim = MetalSim(parse_msl(tv_msl))

    # 2x2 RGBA texture: top-left opaque red, top-right transparent (alpha=0 -> discard),
    # bottom-left opaque blue, bottom-right opaque white.
    albedo = Texture2D(2, 2, [
        (1.0, 0.0, 0.0, 1.0), (0.0, 1.0, 0.0, 0.0),
        (0.0, 0.0, 1.0, 1.0), (1.0, 1.0, 1.0, 1.0),
    ])
    tv_sim.bind_texture(0, albedo)
    tv_sim.bind_sampler(0, Sampler2D(filt="nearest", address="clamp"))

    # Full-screen triangle covering the viewport with non-uniform w (1.0, 2.0, 1.0) to test perspective correction.
    # Use a simple 2-triangle quad covering [-1,1]^2 for clear UV mapping.
    verts = struct.pack(
        "<24f",
        -1.0, -1.0, 0.8, 1.0,
         1.0, -1.0, 0.8, 1.0,
        -1.0,  1.0, 0.8, 1.0,
         1.0, -1.0, 0.8, 1.0,
         1.0,  1.0, 0.8, 1.0,
        -1.0,  1.0, 0.8, 1.0,
    )
    uvs = struct.pack(
        "<24f",
        0.0, 1.0, 0.0, 0.0,
        1.0, 1.0, 0.0, 0.0,
        0.0, 0.0, 0.0, 0.0,
        1.0, 1.0, 0.0, 0.0,
        1.0, 0.0, 0.0, 0.0,
        0.0, 0.0, 0.0, 0.0,
    )
    # Vertex 0 of triangle 0 has tint (0.5, 1.0, 0.5, 1.0); vertices 1,2 differ (flat must keep vertex 0).
    tints = struct.pack(
        "<24f",
        0.5, 1.0, 0.5, 1.0,
        9.0, 9.0, 9.0, 1.0,
        8.0, 8.0, 8.0, 1.0,
        1.0, 0.5, 1.0, 1.0,
        9.0, 9.0, 9.0, 1.0,
        8.0, 8.0, 8.0, 1.0,
    )
    vb = tv_sim.alloc_global(verts)
    ub = tv_sim.alloc_global(uvs)
    tb = tv_sim.alloc_global(tints)
    w, h = 8, 8
    clear = (0.1, 0.2, 0.3, 0.0)
    mrt, depth, trap = tv_sim.render_triangles_mrt(
        "ficsh_k_vs_tex", "ficsh_k_fs_tex",
        struct.pack("<QQQQQQ", vb, 6, ub, 6, tb, 6),
        struct.pack("<f", 0.35),
        width=w, height=h, vertex_count=6, clear_color=clear,
    )
    if struct.unpack_from("<I", trap, 0)[0] != 0:
        fail(f"textured_vary trapped: {trap[:16].hex()}")
    # Bottom-left pixel (1, 6): uv ~ (0.1875, 0.8125) -> blue texel * tri0 flat tint (0.5, 1.0, 0.5)
    c_bl = mrt[0][6 * w + 1]
    if abs(c_bl[0]) > 1e-4 or abs(c_bl[1]) > 1e-4 or abs(c_bl[2] - 0.5) > 1e-4 or abs(c_bl[3] - 1.0) > 1e-4:
        fail(f"textured_vary bottom-left wrong: {c_bl}")
    if abs(depth[6 * w + 1] - 0.35) > 1e-4:
        fail(f"frag_depth override failed: got={depth[6 * w + 1]}")
    # MRT color1 stores interpolated UV
    uv_bl = mrt[1][6 * w + 1]
    if abs(uv_bl[0] - 1.5 / w) > 1e-3 or abs(uv_bl[1] - 6.5 / h) > 1e-3:
        fail(f"MRT color1 interpolated UV wrong: {uv_bl}")
    # Top-right pixel (6, 1): alpha=0 texel -> discarded -> retains clear color and depth 1.0!
    c_tr = mrt[0][1 * w + 6]
    if c_tr != clear or depth[1 * w + 6] != 1.0:
        fail(f"discard_fragment failed at top-right: color={c_tr} depth={depth[1 * w + 6]}")
    # Verify perspective-correct interpolation with unequal vertex w.
    pv = struct.pack(
        "<12f",
        -1.0, -1.0, 0.5, 1.0,
         2.0, -2.0, 0.5, 2.0,
        -1.0,  1.0, 0.5, 1.0,
    )
    pu = struct.pack(
        "<12f",
        0.0, 0.0, 0.0, 0.0,
        1.0, 0.0, 0.0, 0.0,
        0.0, 1.0, 0.0, 0.0,
    )
    pt = struct.pack("<12f", 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0)
    pvb, pub, ptb = tv_sim.alloc_global(pv), tv_sim.alloc_global(pu), tv_sim.alloc_global(pt)
    pmrt, _, _ = tv_sim.render_triangles_mrt(
        "ficsh_k_vs_tex", "ficsh_k_fs_tex",
        struct.pack("<QQQQQQ", pvb, 3, pub, 3, ptb, 3),
        struct.pack("<f", 0.5),
        width=8, height=8, vertex_count=3, clear_color=clear,
    )
    # At pixel (3, 7) (cy=7.5, near bottom edge), screen b1 ~ 3.5/8 = 0.4375.
    # Perspective-correct u = (b1*1/2) / (b0*1 + b1*0.5 + b2*1) < affine b1.
    u_got = pmrt[1][7 * 8 + 3][0]
    b1_aff = 3.5 / 8.0
    if not (0.0 < u_got < b1_aff - 0.05):
        fail(f"varying interpolation does not appear perspective-correct: u={u_got}, affine={b1_aff}")
    ok("perspective-correct varyings, flat tint, texture sample, discard, MRT, frag_depth")

    # 2. Compute-to-texture write/read/LOD + shadow depth_sample + gather + derivatives.
    _, ts_msl = compile_msl("tex_compute_shadow")
    ts_sim = MetalSim(parse_msl(ts_msl))

    gen_tex = Texture2D(4, 4)
    ts_sim.bind_texture(0, gen_tex)
    ts_sim.launch("ficsh_k_k_gen_tex", struct.pack("<f", 2.0), wg=(4, 4, 1))
    px21 = gen_tex.read(2, 1)
    if abs(px21[0] - 1.0) > 1e-4 or abs(px21[1] - 0.5) > 1e-4 or abs(px21[2] - 1.0) > 1e-4:
        fail(f"k_gen_tex @tex_write_2d wrong: {px21}")

    read_tex = Texture2D(4, 1, [(0.1, 0.2, 0.3, 1.0), (0.4, 0.5, 0.6, 1.0), (0.7, 0.8, 0.9, 1.0), (1.0, 0.0, 0.0, 1.0)])
    mip_tex = Texture2D(
        2, 2, [(0.0, 0.0, 0.0, 1.0)] * 4,
        mips=[(1, 1, [(10.0, 20.0, 30.0, 1.0)])],
    )
    ts_sim.bind_texture(1, read_tex)
    ts_sim.bind_texture(2, mip_tex)
    ts_sim.bind_sampler(0, Sampler2D(filt="nearest", address="clamp", compare="lequal"))
    out_f4 = ts_sim.alloc_global(bytearray(4 * 16))
    ts_sim.launch("ficsh_k_k_read_lod", struct.pack("<QQ", out_f4, 4), wg=(4, 1, 1))
    got_f4 = struct.unpack("<4f", ts_sim.read_bytes(out_f4 + 16, 16))
    if abs(got_f4[0] - 10.4) > 1e-4 or abs(got_f4[1] - 20.5) > 1e-4 or abs(got_f4[2] - 30.6) > 1e-4:
        fail(f"k_read_lod @tex_read_2d/@tex_sample_lod_2d wrong: {got_f4}")
    ok("compute @tex_size_2d / @tex_write_2d / @tex_read_2d / @tex_sample_lod_2d")

    # Shadow depth map + gather + dfdx/dfdy/fwidth
    dtex = Texture2D(2, 2, [(0.2, 0.0, 0.0, 1.0), (0.8, 0.0, 0.0, 1.0), (0.2, 0.0, 0.0, 1.0), (0.8, 0.0, 0.0, 1.0)], is_depth=True)
    gtex = Texture2D(2, 2, [(0.25, 0.0, 0.0, 1.0), (0.5, 0.0, 0.0, 1.0), (0.75, 0.0, 0.0, 1.0), (1.0, 0.0, 0.0, 1.0)])
    ts_sim.bind_texture(0, dtex)
    ts_sim.bind_texture(1, gtex)
    ts_sim.bind_sampler(0, Sampler2D(filt="nearest", address="clamp", compare="lequal"))
    qverts = struct.pack(
        "<24f",
        -1.0, -1.0, 0.5, 1.0,
         1.0, -1.0, 0.5, 1.0,
        -1.0,  1.0, 0.5, 1.0,
         1.0, -1.0, 0.5, 1.0,
         1.0,  1.0, 0.5, 1.0,
        -1.0,  1.0, 0.5, 1.0,
    )
    qvb = ts_sim.alloc_global(qverts)
    sh_col, _, sh_trap = ts_sim.render_triangles(
        "ficsh_k_vs_shadow", "ficsh_k_fs_shadow",
        struct.pack("<QQ", qvb, 6), struct.pack("<f", 0.5),
        width=8, height=8, vertex_count=6,
    )
    if struct.unpack_from("<I", sh_trap, 0)[0] != 0:
        fail(f"shadow render trapped: {sh_trap[:16].hex()}")
    # Left side (x=1, y=4): d=0.2, cmp=0.5 -> 0.5 <= 0.2 is false (shadowed = 0.0)
    # Right side (x=6, y=4): d=0.8, cmp=0.5 -> 0.5 <= 0.8 is true (lit = 1.0)
    # Screen-space derivatives: u goes 0->1 over 8 pixels -> du/dx = 1/8 = 0.125; v goes 0->1 -> dv/dy = 0.125
    left = sh_col[4 * 8 + 1]
    right = sh_col[4 * 8 + 6]
    if left[0] != 0.0 or right[0] != 1.0:
        fail(f"depth_sample_2d shadow compare wrong: left={left} right={right}")
    if abs(left[2] - 0.25) > 1e-3 or abs(left[3] - 0.125) > 1e-3:
        fail(f"dfdx/dfdy/fwidth wrong: dx+dy={left[2]} fw={left[3]} (want 0.25, 0.125)")
    if left[1] not in (0.25, 0.5, 0.75, 1.0):
        fail(f"tex_gather_2d returned unexpected value: {left[1]}")
    ok("depth_sample_2d shadow compare, tex_gather_2d, dfdx/dfdy/fwidth")

    # 3. Negative compiler & verifier gates for Slices A-C.
    adv_neg = [
        ("bad_disc_vs.fsc", "import std.gpu\n@vertex\nfn v() -> f32x4 { @discard_fragment(); return f32x4(0.0f32, 0.0f32, 0.0f32, 1.0f32) }\nfn main() -> i32 { return 0 }\n", "only valid inside @fragment"),
        ("bad_vary_out_fs.fsc", "import std.gpu\n@fragment\nfn f() -> f32x4 { @vary_out(0, f32x4(0.0f32, 0.0f32, 0.0f32, 1.0f32)); return f32x4(0.0f32, 0.0f32, 0.0f32, 1.0f32) }\nfn main() -> i32 { return 0 }\n", "only valid inside @vertex"),
        ("bad_vary_in_vs.fsc", "import std.gpu\n@vertex\nfn v() -> f32x4 { return @vary_in(0) }\nfn main() -> i32 { return 0 }\n", "only valid inside @fragment"),
        ("bad_samp_vs.fsc", "import std.gpu\n@vertex\nfn v() -> f32x4 { return @tex_sample_2d(0, 0, f32x4(0.5f32, 0.5f32, 0.0f32, 0.0f32)) }\nfn main() -> i32 { return 0 }\n", "implicit derivatives"),
        ("bad_dfdx_k.fsc", "import std.gpu\n@kernel(workgroup = [32, 1, 1])\nfn k(out: []global f32) { out[0] = @dfdx(1.0f32) }\nfn main() -> i32 { return 0 }\n", "only valid inside @fragment"),
        ("bad_vary_slot.fsc", "import std.gpu\n@vertex\nfn v() -> f32x4 { @vary_out(8, f32x4(0.0f32, 0.0f32, 0.0f32, 1.0f32)); return f32x4(0.0f32, 0.0f32, 0.0f32, 1.0f32) }\nfn main() -> i32 { return 0 }\n", "0..7"),
        ("bad_tex_conflict.fsc", "import std.gpu\n@kernel(workgroup = [4, 1, 1])\nfn k(out: []global f32x4) { let a = @tex_read_2d(0, 0u32, 0u32); @tex_write_2d(0, 0u32, 0u32, a); out[0] = a }\nfn main() -> i32 { return 0 }\n", "conflicting texture access modes"),
    ]
    for fname, src, needle in adv_neg:
        fp = WORK / fname
        fp.write_text(src)
        p = run([FICSHC, "--gpu=metal", "--gpu-emit-only", f"--gpu-emit-dir={WORK}", str(fp)], expect_ok=False)
        if p.returncode == 0 or needle not in p.stderr:
            fail(f"negative case {fname} should fail with {needle!r}, got rc={p.returncode}: {p.stderr}")

    tamper_adv = [
        ("mismatch_flat", tv_msl.replace("float4 v1 [[user(loc1), flat]];", "float4 v1 [[user(loc1)]];", 1), "interpolation qualifier mismatch"),
        ("missing_vary", tv_msl.replace("    float4 v0 [[user(loc0)]];\n", "", 1), "has no matching output"),
        ("vs_discard", tv_msl[:tv_msl.find("case 1u: {", tv_msl.find("[[vertex]]")) + len("case 1u: {")] + " discard_fragment();" + tv_msl[tv_msl.find("case 1u: {", tv_msl.find("[[vertex]]")) + len("case 1u: {"):], "discard_fragment() is only valid in [[fragment]]"),
    ]
    for tname, tsrc, needle in tamper_adv:
        tp = WORK / f"{tname}.metal"
        tp.write_text(tsrc)
        p = run([sys.executable, str(TOOLS / "verify_metal_msl.py"), str(tp)], expect_ok=False)
        if p.returncode == 0 or needle not in p.stderr:
            fail(f"verifier tamper case {tname} should fail with {needle!r}, got rc={p.returncode}: {p.stderr}")
    ok("negative compiler & verifier gates for varyings/textures/discard/derivatives")


def test_mesh_object() -> None:
    _, mo_msl = compile_msl("mesh_object")
    mo_sim = MetalSim(parse_msl(mo_msl))
    verts = struct.pack(
        "<12f",
        -0.8, -0.8, 0.3, 1.0,
         0.8, -0.8, 0.3, 1.0,
         0.0,  0.8, 0.3, 1.0,
    )
    cols = struct.pack(
        "<12f",
        1.0, 0.0, 0.0, 1.0,
        0.0, 1.0, 0.0, 1.0,
        0.0, 0.0, 1.0, 1.0,
    )
    vb, cb = mo_sim.alloc_global(verts), mo_sim.alloc_global(cols)
    col, depth, grid, trap = mo_sim.render_mesh(
        "ficsh_k_obj_main", "ficsh_k_mesh_tri", "ficsh_k_fs_mesh",
        struct.pack("<II", 1, 0),
        struct.pack("<QQQQ", vb, 3, cb, 3),
        b"",
        width=16, height=16, wg=(32, 1, 1),
        clear_color=(0.0, 0.0, 0.0, 0.0),
    )
    if struct.unpack_from("<I", trap, 0)[0] != 0:
        fail(f"mesh_object trapped: {trap[:16].hex()}")
    if grid != (1, 1, 1):
        fail(f"object shader dispatched wrong mesh grid: {grid}")
    # Center pixel (8, 8) should be interpolated RGB (non-zero in all channels, alpha=1).
    cc = col[8 * 16 + 8]
    if cc[0] <= 0.1 or cc[1] <= 0.1 or cc[2] <= 0.1 or abs(cc[3] - 1.0) > 1e-4:
        fail(f"mesh_object center pixel wrong: {cc}")
    if col[0] != (0.0, 0.0, 0.0, 0.0) or abs(depth[8 * 16 + 8] - 0.3) > 1e-4:
        fail(f"mesh_object corner/depth wrong: corner={col[0]} depth={depth[8 * 16 + 8]}")

    # Check bundle embeds stages {3, 4, 5}.
    bd = WORK / "mesh_bundle"
    shutil.rmtree(bd, ignore_errors=True)
    bd.mkdir()
    exe = bd / "mesh_bin"
    run([FICSHC, "--gpu=metal:3.2", str(FIX / "mesh_object.fsc"), "-o", str(exe)])
    run([FICSHC, "--gpu=metal:3.2", "--gpu-emit-only", f"--gpu-emit-dir={bd}", str(FIX / "mesh_object.fsc")])
    msl = next(bd.glob("*.metal"))
    run([sys.executable, str(TOOLS / "verify_metal_msl.py"), str(msl), "--bundle", str(exe)])
    raw = exe.read_bytes()
    pos = raw.find(b"FICSHGPU")
    _, _, kcnt, _, mcnt, _ = struct.unpack_from("<8sIIIIQ", raw, pos)
    got_stages = {
        struct.unpack_from("<I", raw, pos + 32 + kcnt * 24 + mi * 88 + 76)[0]
        for mi in range(mcnt)
        if struct.unpack_from("<I", raw, pos + 32 + kcnt * 24 + mi * 88 + 4)[0] == 6
    }
    if got_stages != {3, 4, 5}:
        fail(f"mesh_object bundle stages {got_stages} != {{3, 4, 5}}")

    # Negative stage gates.
    for fname, src, needle in [
        ("bad_mesh_v.fsc", "import std.gpu\n@vertex\nfn v() -> f32x4 { @mesh_set_prim_count(1u32); return f32x4(0.0f32, 0.0f32, 0.0f32, 1.0f32) }\nfn main() -> i32 { return 0 }\n", "only valid inside @mesh"),
        ("bad_obj_m.fsc", "import std.gpu\n@mesh\nfn m() { @object_dispatch_mesh(1u32, 1u32, 1u32) }\nfn main() -> i32 { return 0 }\n", "only valid inside @object"),
        ("bad_mesh_vk.fsc", "import std.gpu\n@mesh\nfn m() { @mesh_set_prim_count(0u32) }\nfn main() -> i32 { return 0 }\n", "Metal-only"),
    ]:
        fp = WORK / fname
        fp.write_text(src)
        tgt = "--gpu=vulkan:1.4" if "vk" in fname else "--gpu=metal"
        p = run([FICSHC, tgt, "--gpu-emit-only", f"--gpu-emit-dir={WORK}", str(fp)], expect_ok=False)
        if p.returncode == 0 or needle not in p.stderr:
            fail(f"negative case {fname} should fail with {needle!r}, got rc={p.returncode}: {p.stderr}")
    ok("object -> mesh -> fragment pipeline, payload, bundle stages {3,4,5}, and stage gates")


def test_closed_gaps() -> None:
    # 1. 64-bit unsigned and signed SIMD-group collectives.
    _, sgw_msl = compile_msl("subgroup_wide")
    sgw_sim = MetalSim(parse_msl(sgw_msl))
    out64 = sgw_sim.alloc_global(bytearray(7 * 8))
    outs64 = sgw_sim.alloc_global(bytearray(2 * 8))
    trap = sgw_sim.launch("ficsh_k_ksg_wide", struct.pack("<QQQQ", out64, 7, outs64, 2), wg=(32, 1, 1))
    if struct.unpack_from("<I", trap, 0)[0] != 0:
        fail(f"subgroup_wide trapped: {trap[:16].hex()}")
    g64 = struct.unpack("<7Q", sgw_sim.read_bytes(out64, 56))
    gs64 = struct.unpack("<2q", sgw_sim.read_bytes(outs64, 16))
    want64 = (
        0x100000005,   # broadcast lane 5
        0x100000001,   # shuffle_xor 1 from lane 0
        496,           # sum 0..31
        0x100000000,   # min
        0x10000001F,   # max
        10,            # inclusive scan at lane 4: 0+1+2+3+4
        6,             # exclusive scan at lane 4: 0+1+2+3
    )
    wants64 = (-10, 21)
    if g64 != want64 or gs64 != wants64:
        fail(f"subgroup_wide mismatch: g64={g64} want64={want64} gs64={gs64} wants64={wants64}")
    ok("64-bit signed/unsigned SIMD-group broadcast/xor/reduce/scan")

    # 2. @coop_mma_16x16x16_f16_f32 (separate C/D and in-place C == D with stride=20).
    _, mma_msl = compile_msl("coop_mma")
    mma_sim = MetalSim(parse_msl(mma_msl))
    stride = 20
    a_f = [[(i + k) * 0.25 if k < 16 else 0.0 for k in range(stride)] for i in range(16)]
    b_f = [[(k - j) * 0.125 if j < 16 else 0.0 for j in range(stride)] for k in range(16)]
    c_f = [[(i * 16 + j) * 0.5 if j < 16 else 0.0 for j in range(stride)] for i in range(16)]
    a_bytes = struct.pack(f"<{16 * stride}e", *(x for row in a_f for x in row))
    b_bytes = struct.pack(f"<{16 * stride}e", *(x for row in b_f for x in row))
    c_bytes = struct.pack(f"<{16 * stride}f", *(x for row in c_f for x in row))
    ab = mma_sim.alloc_global(a_bytes)
    bb = mma_sim.alloc_global(b_bytes)
    cb = mma_sim.alloc_global(c_bytes)
    db = mma_sim.alloc_global(bytearray(len(c_bytes)))
    # Expected oracle
    want = []
    for i in range(16):
        for j in range(16):
            s = c_f[i][j]
            for k in range(16):
                ah = struct.unpack("<e", struct.pack("<e", a_f[i][k]))[0]
                bh = struct.unpack("<e", struct.pack("<e", b_f[k][j]))[0]
                s += ah * bh
            want.append(s)
    # Out-of-place
    trap = mma_sim.launch("ficsh_k_k_mma", struct.pack("<QQQQI", ab, bb, cb, db, stride), wg=(32, 1, 1))
    if struct.unpack_from("<I", trap, 0)[0] != 0:
        fail(f"coop_mma trapped: {trap[:16].hex()}")
    got = []
    for i in range(16):
        got.extend(struct.unpack("<16f", mma_sim.read_bytes(db + i * stride * 4, 64)))
    max_err = max(abs(x - y) for x, y in zip(got, want))
    if max_err > 1e-2:
        fail(f"coop_mma out-of-place max_err={max_err}")
    # In-place (c == d)
    trap2 = mma_sim.launch("ficsh_k_k_mma", struct.pack("<QQQQI", ab, bb, cb, cb, stride), wg=(32, 1, 1))
    if struct.unpack_from("<I", trap2, 0)[0] != 0:
        fail(f"coop_mma in-place trapped: {trap2[:16].hex()}")
    got2 = []
    for i in range(16):
        got2.extend(struct.unpack("<16f", mma_sim.read_bytes(cb + i * stride * 4, 64)))
    max_err2 = max(abs(x - y) for x, y in zip(got2, want))
    if max_err2 > 1e-2:
        fail(f"coop_mma in-place max_err={max_err2}")
    ok("coop_mma_16x16x16_f16_f32 (strided + in-place C==D)")

    # 3. Object -> Mesh payload offset test (base_v = 3 selects second triangle/palette).
    _, mo_msl = compile_msl("mesh_object")
    mo_sim = MetalSim(parse_msl(mo_msl))
    verts = struct.pack(
        "<24f",
        -0.8, -0.8, 0.3, 1.0,  0.8, -0.8, 0.3, 1.0,  0.0,  0.8, 0.3, 1.0,
        -0.8, -0.8, 0.6, 1.0,  0.8, -0.8, 0.6, 1.0,  0.0,  0.8, 0.6, 1.0,
    )
    cols = struct.pack(
        "<24f",
        1.0, 0.0, 0.0, 1.0,  1.0, 0.0, 0.0, 1.0,  1.0, 0.0, 0.0, 1.0,
        0.0, 1.0, 0.0, 1.0,  0.0, 1.0, 0.0, 1.0,  0.0, 1.0, 0.0, 1.0,
    )
    vb, cb2 = mo_sim.alloc_global(verts), mo_sim.alloc_global(cols)
    col, depth, grid, trap = mo_sim.render_mesh(
        "ficsh_k_obj_main", "ficsh_k_mesh_tri", "ficsh_k_fs_mesh",
        struct.pack("<II", 1, 3),
        struct.pack("<QQQQ", vb, 6, cb2, 6),
        b"",
        width=16, height=16, wg=(32, 1, 1),
        clear_color=(0.0, 0.0, 0.0, 0.0),
    )
    if struct.unpack_from("<I", trap, 0)[0] != 0 or grid != (1, 1, 1):
        fail(f"mesh payload render failed: grid={grid}")
    if col[8 * 16 + 8] != (0.0, 1.0, 0.0, 1.0) or abs(depth[8 * 16 + 8] - 0.6) > 1e-4:
        fail(f"mesh payload base_v=3 did not select green/z=0.6 triangle: {col[8 * 16 + 8]} z={depth[8 * 16 + 8]}")
    ok("object -> mesh [[payload]] data transfer")


def main() -> int:
    try:
        test_msl_fixtures()
        test_simulator()
        test_bundles_and_gates()
        test_graphics()
        test_graphics_advanced()
        test_mesh_object()
        test_closed_gaps()
    finally:
        shutil.rmtree(WORK, ignore_errors=True)
    print("metal offline tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
