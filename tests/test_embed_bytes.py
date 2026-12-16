# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Compile isolated binary assets, including ones unsafe to open as ordinary streams."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

compiler = Path(sys.argv[1] if len(sys.argv) > 1 else "build/ficshc").resolve()


def compile_case(source, *flags, error=None):
    Path("src/main.fsc").write_text(source)
    cmd = [compiler, "-I", "inc", "-I", "fallback", *flags, "src/main.fsc", "-o", "prog"]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, timeout=10)
    if error is None:
        assert result.returncode == 0, (cmd, source, result.stdout)
    else:
        assert result.returncode == 1 and error in result.stdout, (source, error, result.stdout)
    return result.stdout


def suite():
    Path("src").mkdir()
    Path("inc/pkg").mkdir(parents=True)
    Path("fallback").mkdir()
    Path("inc/pkg/data").write_bytes(bytes([0, 255, 128, 65]))
    Path("inc/data").write_bytes(b"wrong")
    Path("inc/large").write_bytes(bytes(range(256)) * 320)
    Path("fallback/large").write_bytes(b"wrong")
    Path("fallback/last").write_bytes(b"ok")
    Path("src/empty").touch()
    Path("src/raw").write_bytes(b"abcdef")
    Path("inc/pkg/table.fsc").write_text(r'''
const A: [B.len]u8 = @embed_bytes("data")
const B = @embed_bytes("\x64ata")
const C: []const u8 = B
const K = B.len
''')
    source = '''
import pkg.table as t
when arch == "x86_64" || arch == "aarch64" {
    const LAST = @embed_bytes("last")
} else {
    const LAST = @embed_bytes("absent")
}
const D = t.B
const L = t.B.len + 1
const BIG: []const u8 = @embed_bytes("large")
fn get() -> []const u8 { return D }
fn identity[T](x: T) -> T { return x }
fn use(x: []const u8) -> i64 { return x.len }
fn main() -> i64 {
    if L != 5 || t.K != 4 || D.len != 4 || D.ptr != t.C.ptr { return 1 }
    let s = t.B
    if s[0] != 0 || t.A[1] != 255 || get()[2] != 128 { return 2 }
    if use(t.B) != 4 || t.B[1..][2] != 65 || D[1..3].len != 2 { return 3 }
    if identity(D)[1] != 255 || BIG.len != 81920 || BIG[81919] != 255 { return 4 }
    if LAST[..].len != 2 || LAST.ptr[1] != 107 { return 5 }
    var sum: i64 = 0
    for b in t.B { sum += b as i64 }
    if sum != 448 { return 6 }
    return 0
}
'''
    compile_case(source, "--check", "--debug-archetype-state")
    compile_case(source, "-O0")
    subprocess.run(["./prog"], check=True)
    for mode in ("fast", "off", "verified", "strict", "provenance", "tsan", "full"):
        compile_case(source, "-O2", "--memory=" + mode)
        subprocess.run(["./prog"], check=True)
    for target in ("x86_64-linux", "aarch64-linux", "aarch64-android",
                   "x86_64-windows", "x86_64-macos", "aarch64-macos"):
        compile_case(source, "--target=" + target)
        compile_case(source, "--target=" + target, "--shared")

    empty = 'const E = @embed_bytes("empty")\n'
    compile_case(empty + "fn main() -> i64 { if E.ptr == null { return 1 } return E.len }")
    subprocess.run(["./prog"], check=True)
    compile_case(empty + "fn main() -> i64 { return E[0] as i64 }", "--check",
                 error="index out of bounds")
    raw = 'const B = @embed_bytes("raw")\n'
    ir = compile_case(raw + "fn main() -> i64 { return (B[1] as i64) + B.len }", "--dump-ir=pre")
    assert "slots=0 " in ir and "lea_rodata" in ir and "imm=6 " in ir, ir
    length = compile_case(raw + "fn main() -> i64 { return B.len }", "--dump-ir=pre")
    assert "lea_rodata" not in length and "imm=6 " in length, length
    pointer = compile_case(raw + "fn main() -> *const u8 { return B.ptr }", "--dump-ir=pre")
    assert "slots=0 " in pointer and "lea_rodata" in pointer and "const_i" not in pointer, pointer
    loop = compile_case(raw + """
fn main() -> i64 {
    var sum: i64 = 0
    for b in B { sum += b as i64 }
    return sum
}
""", "--dump-ir=pre")
    assert "lea_local" not in loop and "lea_rodata" in loop and "imm=6 " in loop, loop
    # An imported module cannot implicitly search the entry file's directory.
    Path("inc/pkg/other.fsc").write_text('const OTHER = @embed_bytes("raw")')
    compile_case("import pkg.other", "--check", error="file not found")

    # A binary object has no C-string length, even if zero padding immediately follows.
    ffi = '''
extern "libc.so.6" fn strcpy(dst: *u8, src: *const u8) -> *u8
fn main() -> i64 { var d: [2]u8; strcpy(&d[0], B.ptr); return 0 }
'''
    compile_case(raw + 'const PAD = @embed_bytes("large")\n' + ffi)
    compile_case(ffi.replace("B.ptr", '"abcdef"'), "--check", error="string write overflows")
    compile_case(raw + '''
@kernel(workgroup = [64, 1, 1])
fn k(y: []global u32) { y[0] = B[1] as u32 }
fn main() -> i64 { return 0 }
''', "--check", error="host binary constants")

    os.mkfifo("src/pipe")
    Path("inc/pipe").touch()
    Path("src/device").symlink_to("/dev/null")
    with open("src/huge", "wb") as file:
        file.truncate(268435457)
    with open("src/half", "wb") as file:
        file.truncate(134217728)
    compile_case(raw + 'const X = @embed_bytes("half")\nconst Y = @embed_bytes("half")',
                 "--check", error="256 MiB")
    for path, message in [
        ("missing", "file not found"), (".", "regular file"), ("pipe", "regular file"),
        ("device", "regular file"), ("huge", "256 MiB"), ("", "relative path"),
        (r"raw\0suffix", "relative path"), (r"\x2fetc", "relative path"),
        (r"\\root", "relative path"), ("C:drive", "relative path"),
    ]:
        compile_case(f'const B = @embed_bytes("{path}")', "--check", error=message)
    for tid in ("[]u8", "[]const global u8", "[6]i32", "*const u8", "i64"):
        compile_case(f'const B: {tid} = @embed_bytes("raw")', "--check", error="requires host")
    for bad, message in [
        ('const A: [3]u8 = @embed_bytes("raw")', "expected 3 bytes, got 6"),
        ('const A: [1]u8 = @embed_bytes("empty")', "expected 1 bytes, got 0"),
        ('var A: []const u8 = @embed_bytes("raw")', "top-level const"),
        ('fn f() { let a = @embed_bytes("raw") }', "top-level const"),
        ('const A = @embed_bytes(42)', "one string literal"),
        ('const A = @embed_bytes("raw", "raw")', "expected ')'"),
        (raw + 'const A: []u8 = B', "alias requires"),
        (raw + 'fn f() { B[0] = 0 }', "immutable"),
    ]:
        compile_case(bad, "--check", error=message)


if __name__ == "__main__":
    original = Path.cwd()
    with tempfile.TemporaryDirectory() as work:
        os.chdir(work)
        try:
            suite()
        finally:
            os.chdir(original)
    print("  ok: @embed_bytes")
