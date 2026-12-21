#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""AVX2 differential, negative, machine code, memory and C ABI checks."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FC = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "build/ficshc").resolve()
CODECS = ROOT / "tests/test_avx2_codecs.fsc"
ABI = ROOT / "tests/abi_codegen/avx2_calls"
V3 = "--cpu=x86-64-v3"
WIN = "--target=x86_64-windows"
MODES = "off fast verified strict provenance tsan full".split()


def run(*cmd, status=0, **kwargs):
    result = subprocess.run(cmd, cwd=ROOT, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=90, **kwargs)
    if result.returncode != status:
        raise RuntimeError(f"{cmd}: exit {result.returncode}, expected {status}\n{result.stdout[:1500]}")
    return result.stdout


def run_wine(exe):
    # Wine services can inherit a pipe and keep it open after the program exits.
    with tempfile.TemporaryFile(mode="w+") as log:
        result = subprocess.run(["wine", exe], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                env=dict(os.environ, WINEDEBUG="-all"), timeout=90)
        log.seek(0)
        output = log.read()
    if result.returncode:
        raise RuntimeError(f"{exe}: Wine exit {result.returncode}\n{output[:1500]}")
    return output


def reject(work):
    src = work / "bad.fsc"
    count = 0

    def check(body, message, flags=(V3,)):
        nonlocal count
        src.write_text(body + "\n")
        out = run(FC, "--check", *flags, src, status=1)
        assert message in out, (body, out)
        count += 1

    for cpu in ("--cpu=baseline", "--cpu=x86-64-v2", "--target=aarch64-linux"):
        for t in ("i32x8", "f32x8", "f64x4"):
            check(f"fn f(v: {t}) {{}}", "AVX2", (cpu,))
            check(f"fn f() {{ let v = {t}.splat(0) }}", "AVX2", (cpu,))
        for method in ("pack_u16(v,v)", "cmpgt_i16(v,v)", "add_i16(v,v)", "sub_i16(v,v)",
                       "cvtepu16(v)", "permute64_imm(v,0)", "permute32(v,v)"):
            check(f"fn f(v: i32x4) {{ let a = i32x8.{method} }}", "AVX2", (cpu,))
        for t in ("f32x4", "f64x2"):
            for method in ("fnmadd", "fmsub"):
                check(f"fn f(v: {t}) {{ let a = {t}.{method}(v,v,v) }}", "AVX2", (cpu,))
        for expr in ("u8x16.pack_u8(i,i)", "u8x16.blendv(v,v,v)", "u8x16.movemask(v)",
                     "u8x16.unpacklo(v,v)", "u8x16.unpackhi(v,v)", "f32x4.to_f64(x)", "f64x4.to_f32(x)"):
            check(f"fn f(i: i32x4, v: u8x16, x: f32x4) {{ let a = {expr} }}", "AVX2", (cpu,))
        check("fn f(v: u8x16) { let a = u8x16.pshufb(v,v) }", "AVX2", (cpu,))
        check("fn f(v: u8x16) { let a = u8x16.shr_bytes_imm(v,8) }", "AVX2", (cpu,))
        check("fn f(v: u8x16) { let a = i32x8.cvtepu8(v) }", "AVX2", (cpu,))
    for expr, message in [
        ("u8x16.pack_u8(v,v)", "argument type"),
        ("u8x16.blendv(u8x16.splat(0),u8x16.splat(1),v)", "argument type"),
        ("f32x4.to_f64(d)", "argument type"),
        ("f64x4.to_f32(v)", "argument type"),
        ("i32x8.permute64_imm(v,n)", "constant"),
        ("i32x8.permute64_imm(v,256)", "immediate"),
        ("i32x8.permute64_imm(v,-1)", "immediate"),
        ("i32x8.cvtepu16(v)", "argument type"),
        ("i32x8.cvtepu8(v)", "argument type"),
        ("i32x8.cvtepu8(d)", "argument type"),
        ("i32x8.permute32(v,d)", "argument type"),
        ("i32x8.shl_imm(v,n)", "constant"),
        ("i32x8.shl_imm(v,true)", "immediate"),
        ("f64x4.splat(v)", "numeric"),
        ("f64x4(0,0,p,1)", "numeric"),
        ("i32x8.sar_imm(v,-1)", "immediate"),
        ("i32x8.blend_imm(v,v,256)", "immediate"),
        ("i32x8.shr64_imm(v,1.5)", "immediate"),
        ("i32x8.gather_i32(p,v,n)", "constant"),
        ("i32x8.gather_i32(p,v,3)", "scale"),
        ("i32x8.gather_i32(p as *u8,v,4)", "argument type"),
        ("i32x8.gather_i32(p,d,4)", "argument type"),
        ("i32x8.insert128(v,i32x8.lo128(v),2)", "lane"),
        ("i32x8.blendv(v,v,d)", "argument type"),
        ("f64x4.fmsub(d,d,v)", "argument type"),
        ("f64x4.load(p)", "element type"),
        ("f64x4.store(p as *const f64,d)", "mutable"),
        ("f64x4.hadd(v)", "vector type"),
        ("f64x4.sqrt(v)", "vector type"),
        ("d[true]", "out of range"), ("d[1.0]", "out of range"),
        ("d[4]", "out of range"), ("d[-1]", "out of range"), ("d[n]", "constant"),
    ]:
        check(f"fn f(p: *i32, v: i32x8, d: f64x4, n: i64) {{ let x = {expr} }}", message)
    check("@kernel(workgroup = [1,1,1]) fn k() { let a = f64x4.splat(1.0) }", "host AVX2")
    print(f"AVX2 compile-time diagnostics: {count} passed")


def instructions(binary):
    asm = run("objdump", "-d", "-Mintel", "-w", binary)
    required = """vpgatherdd vpmuludq vpmulhuw vpslld vpsrld vpsrad vpsllq vpsrlq
        vpsllvd vpsrlvd vpsravd vpsllvq vpsrlvq vpblendvb vpblendd vpcmpeqd vpcmpgtd
        vmovmskps vpminsd vpmaxsd vpmovsxbd vpmovzxbd vpunpckldq vpunpckhdq vpshufb vpackssdw
        vinsertf128 vextractf128 vminps vmaxps vminpd vmaxpd vaddpd vsubpd vmulpd
        vdivpd vsqrtpd vfmadd231pd vfnmadd231ps vfnmadd231pd vfmsub231ps vfmsub231pd
        vpackusdw vpcmpgtw vpaddw vpsubw vpmovzxwd vpermq vpermd
        vcvtps2dq vcvttps2dq vcvtdq2ps vcvtps2pd vcvtpd2ps""".split()
    for mnemonic in required:
        assert re.search(rf"\bc[45] .*\b{mnemonic}\b.*ymm", asm), mnemonic
    for mnemonic in ("vfnmadd231ps", "vfnmadd231pd", "vfmsub231ps", "vfmsub231pd",
                     "vpshufb", "vpsrldq", "vpackuswb", "vpblendvb", "vpunpcklbw", "vpunpckhbw"):
        assert re.search(rf"\b{mnemonic}\s+xmm", asm), mnemonic
    assert re.search(r"\bvpcmpgtw\s+ymm\d+,ymm\d+,YMMWORD PTR ", asm)
    assert re.search(r"\bvpsubw\s+ymm\d+,ymm\d+,YMMWORD PTR \[r8\+r9\*4\]", asm)
    assert re.search(r"\bvpmovmskb\s+\w+,xmm", asm)
    assert "vzeroupper" in asm
    lines = asm.splitlines()
    gathers = 0
    for i, line in enumerate(lines):
        if "vpgatherdd" in line:
            regs = re.findall(r"ymm\d+", line)
            assert len(set(regs)) == 3, line
            assert "vpcmpeqd" in lines[i-1] and re.findall(r"ymm\d+", lines[i-1]) == [regs[2]]*3
            gathers += 1
    assert gathers >= 17
    print(f"AVX2 disassembly: {len(required)} YMM forms, 11 XMM forms, {gathers} gathers checked")


def extraction_pressure(work):
    # Keep 20 independent loads live across a write. Each lane is consumed
    # separately, including negative dwords widened to signed i64.
    src, exe = work / "lanes.fsc", work / "lanes"
    checks = []
    for t, width in (("i32", 8), ("f32", 8), ("f64", 4)):
        vec = f"{t}x{width}"
        lines = ["@inline(never)", f"fn lanes(p: *{t}, alias: *{t}) -> i64 {{"]
        for j in range(20):
            lines.append(f"    let x{j} = {vec}.load(p + {width*j})")
        lines.append(f"    for j in 0..{20*width} {{ alias[j] = 0 as {t} }}")
        for j in range(20):
            for k in range(width):
                lines.append(f"    if (x{j}[{k}] as i64) != {width*j+k-100} {{ return 1 }}")
        lines += ["    return 0", "}", "fn main() -> i64 {", f"    var a: [{20*width}]{t}",
                  f"    for j in 0..{20*width} {{ a[j] = (j - 100) as {t} }}",
                  "    return lanes(&a[0], &a[0])", "}"]
        src.write_text("\n".join(lines) + "\n")
        for opt, mode in (("-O0", "off"), ("-O2", "fast"), ("-O3", "strict")):
            run(FC, V3, opt, "--memory=" + mode, src, "-o", exe)
            run(exe)
            checks.append((vec, opt, mode))
    print(f"AVX2 extraction under register pressure: {len(checks)} passed")


def memory(work):
    src, exe = work / "read.fsc", work / "read"
    prefix = """import std.mem
@inline(never)
fn read(p: *i32, n: i32) -> i32 {
    return i32x8.gather_i32(p,i32x8(0,0,0,0,0,0,0,n),1)[0]
}
fn main() -> i64 {
"""
    heap = """    let a = heap_alloc_zeroed(64)
    if a == null { return 2 }
    defer heap_free(a)
"""
    # The final lane lands entirely inside a different, live allocation.
    two = heap + """    let b = heap_alloc_zeroed(64)
    if b == null { return 2 }
    defer heap_free(b)
    let gap = (b as i64) - (a as i64)
    if gap != ((gap as i32) as i64) { return 3 }
"""
    checks = 0
    for mode in ("verified", "strict", "provenance", "full"):
        for setup, addr, last in [(heap, "a as *i32", n) for n in (-1, 61, 64)] + [
                ("    var a: [16]i32\n", "&a", 62), (two, "a as *i32", "gap as i32")]:
            src.write_text(prefix + setup + f"    return read({addr},{last}) as i64\n}}\n")
            run(FC, V3, "-O2", "--memory="+mode, src, "-o", exe)
            out = run(exe, status=134)
            assert "overflow" in out or "out-of-bounds" in out, out
            checks += 1
        # A folded m256 read still checks all 32 bytes even if only lane zero is used.
        contiguous = prefix.replace("i32x8.gather_i32(p,i32x8(0,0,0,0,0,0,0,n),1)",
                                    "i32x8.sub_i16(i32x8.splat(0),i32x8.load(p + n))")
        src.write_text(contiguous + heap + "    return read(a as *i32,9) as i64\n}\n")
        run(FC, V3, "-O2", "--memory="+mode, src, "-o", exe)
        out = run(exe, status=134)
        assert "overflow" in out or "out-of-bounds" in out, out
        checks += 1
    src.write_text(prefix + "    return read(null,0) as i64\n}\n")
    run(FC, V3, "--memory=fast", "--no-mem-audit", src, "-o", exe)
    assert "null" in run(exe, status=134).lower()
    checks += 1
    # Only the final lane is uninitialized and the result uses just lane zero.
    src.write_text(prefix + heap.replace("heap_alloc_zeroed", "heap_alloc") +
                   "    (a as *i32)[0] = 42\n    return read(a as *i32,12) as i64\n}\n")
    run(FC, V3, "--memory=strict", src, "-o", exe)
    assert "uninitialized" in run(exe, status=134)
    src.write_text(prefix + heap.replace("defer ", "") +
                   "    return i32x8.gather_i32(a as *i32,i32x8.splat(0),4)[3] as i64\n}\n")
    assert "mem_uaf" in run(FC, V3, "--check", src, status=1)
    run(FC, V3, "--memory=strict", "--no-mem-audit", src, "-o", exe)
    assert "free" in run(exe, status=134)
    print(f"AVX2 invalid memory accesses: {checks + 3} passed")


def race(work):
    # Only the last gather lane races with the writer. Its address is far
    # outside a contiguous 32-byte load, and only lane zero is consumed.
    src, exe = work / "race.fsc", work / "race"
    program = """import std.sync
@align(64) var data: [128]i32
@align(64) var flag: i64 = 0
fn write(p: *i64) {
    data[123] = 34
    @atomic_store(&flag,1,relaxed)
}
fn main() -> i64 {
    var d: i64
    var t = thread_spawn[i64](write, &d)
    while @atomic_load(&flag,relaxed) == 0 { sync_pause() }
    let v = i32x8.gather_i32(&data,i32x8(0,1,2,3,4,5,6,123),4)
    let _ = thread_join(&t)
    return v[0] as i64
}
"""
    src.write_text(program)
    assert "mem_race" in run(FC, V3, "--check", "--memory=tsan", src, status=1)
    for mode in ("tsan", "full"):
        for lane in (123, 100):
            src.write_text(program.replace(",6,123)", f",6,{lane})"))
            run(FC, V3, "-O2", "--memory="+mode, "--no-mem-audit", src, "-o", exe)
            if lane == 123:
                assert "data race" in run(exe, status=134)
            else:
                run(exe)
    print("AVX2 race checks: static rejection, 2 traps and 2 disjoint controls passed")


def blend_masks(work):
    src, exe = work / "blends.fsc", work / "blends"
    src.write_text("fn main() -> i64 { let a = i32x8.splat(0); let b = i32x8.splat(-1)\n" +
                   "".join(f"if i32x8.movemask(i32x8.blend_imm(a,b,{m})) != {m} {{ return 1 }}\n"
                           for m in range(256)) + "return 0 }\n")
    run(FC, V3, "-O2", src, "-o", exe)
    run(exe)
    print("AVX2 immediate blend masks: 256 passed")
    lines = ["fn main() -> i64 { let v = i32x8(1,2,3,4,5,6,7,8)"]
    for m in range(256):
        expected = ",".join(str(1 + 2 * ((m >> (j & 6)) & 3) + j % 2) for j in range(8))
        lines.append(f"if i32x8.movemask(i32x8.cmpeq(i32x8.permute64_imm(v,{m}),"
                     f"i32x8({expected}))) != 255 {{ return 1 }}")
    src.write_text("\n".join(lines + ["return 0 }", ""]))
    run(FC, V3, "-O2", src, "-o", exe)
    run(exe)
    print("AVX2 immediate qword permutations: 256 passed")


def coff(work, live):
    obj = work / "calls.obj"
    run(FC, V3, WIN, "--emit=obj", "-O2", CODECS, "-o", obj)
    if shutil.which("llvm-readobj"):
        records = run("llvm-readobj", "--sections", "--unwind", "--relocations", obj)
        assert "COFF-x86-64" in records and ".pdata" in records and ".xdata" in records
        assert "IMAGE_REL_AMD64_ADDR32NB" in records
        info = records.split("StartAddress: gather_pressure ", 1)[1].split("RuntimeFunction", 1)[0]
        frame = int(re.search(r"ALLOC_\w+ size=(\d+)", info)[1])
        asm = run("objdump", "-d", "-w", "-Mintel", obj)
        start = int(re.search(r"([0-9a-f]+) <gather_pressure>:", asm)[1], 16)
        for reg in range(6, 16):
            entry = re.search(rf"0x(\w+): SAVE_XMM128 reg=XMM{reg}, offset=0x(\w+)", info)
            offset, slot = (int(x, 16) for x in entry.groups())
            # The unwind code points immediately after the actual RBP-relative save.
            assert re.search(rf"movups\s+XMMWORD PTR \[rbp-0x{frame-slot:x}\],xmm{reg}\n\s*{start+offset:x}:", asm)
            assert re.search(rf"movups\s+xmm{reg},XMMWORD PTR \[rbp-0x{frame-slot:x}\]", asm)
        print("COFF64 .pdata/.xdata and XMM6..15 saves/restores verified")
    else:
        print("SKIP unwind decoding: missing llvm-readobj")
    if not live or not shutil.which("wine"):
        print("SKIP Win64 execution: requires AVX2/FMA and Wine")
        return
    exe = work / "codecs.exe"
    for mode in MODES:
        run(FC, V3, WIN, "-O2", "--memory=" + mode, CODECS, "-o", exe)
        result = run_wine(exe)
        assert "failed: 0" in result, result
    print(f"Win64 AVX2 differential under Wine: {len(MODES)} modes. {result.strip()}")
    if win_tools():
        build_win_abi(work, work / "calls.exe")
        run_wine(work / "calls.exe")
        print("Win64 C interoperability, live virtual unwind and register preservation under Wine passed")
    else:
        print("SKIP Win64 C interoperability: requires clang, lld-link and llvm-dlltool")


def win_tools():
    return all(shutil.which(t) for t in ("clang", "lld-link", "llvm-dlltool"))


def build_win_abi(work, exe):
    # A freestanding C host avoids any Windows SDK/CRT dependency.
    obj = work / "calls.obj"
    run(FC, V3, WIN, "--emit=obj", "-O2", "--memory=off", ABI.with_suffix(".fsc"), CODECS, "-o", obj)
    asm = run("objdump", "-d", "-w", "-Mintel", obj)
    frame = asm.split("<vector_frame>:", 1)[1].split("\n\n", 1)[0]
    before, after = re.split(r"\bcall\s+", frame)
    assert "vzeroupper" in before and "vzeroupper" not in after, frame
    run("clang", "--target=x86_64-pc-windows-msvc", "-O2", "-mavx2", "-ffreestanding", "-funwind-tables",
        "-c", ABI.with_suffix(".c"), "-o", work / "c.obj")
    (work / "ntdll.def").write_text("LIBRARY ntdll.dll\nEXPORTS\n"
                                    "RtlLookupFunctionEntry\nRtlVirtualUnwind\nRtlCaptureContext\n")
    run("llvm-dlltool", "-m", "i386:x86-64", "-d", work / "ntdll.def", "-l", work / "ntdll.lib")
    run("lld-link", "/entry:main", "/subsystem:console", "/nodefaultlib", obj,
        work / "c.obj", work / "ntdll.lib", "/out:" + str(exe))


def main(work):
    cpu = Path("/proc/cpuinfo").read_text().split()
    live = "avx2" in cpu and "fma" in cpu
    reject(work)
    exe = work / "codecs"
    run(FC, V3, "-O2", CODECS, "-o", exe)
    instructions(exe)
    coff(work, live)
    if not live:
        print("SKIP AVX2 runtime checks: CPU lacks AVX2/FMA")
        return
    runs = 0
    for mode in MODES:
        for opt in ("-O0", "-O1", "-O2", "-O3", "-Os", "-Oz"):
            run(FC, opt, V3, "--memory=" + mode, CODECS, "-o", exe)
            result = run(exe)
            assert "failed: 0" in result
            runs += 1
    run(FC, "-O2", "--cpu=native", CODECS, "-o", exe)
    print(f"AVX2 differential: {runs} v3 configurations plus native. {run(exe).strip()}")
    memory(work)
    race(work)
    blend_masks(work)
    extraction_pressure(work)
    for opt in ("-O0", "-O2", "-O3"):
        lib = work / "calls.so"
        run(FC, opt, V3, "--shared", "--memory=off", ABI.with_suffix(".fsc"), CODECS, "-o", lib)
        run("gcc", "-O2", "-mavx2", ABI.with_suffix(".c"), lib, "-o", exe)
        run(exe, env=dict(os.environ, LD_LIBRARY_PATH=str(work)))
    print("SysV C interoperability and MXCSR modes: 3 passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ficsh-avx2-") as tmp:
        if len(sys.argv) == 4 and sys.argv[2] == "--win-bundle":
            build_win_abi(Path(tmp), Path(sys.argv[3]).resolve())
        else:
            main(Path(tmp))
