#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Regression checks for optional frontend metadata and native source debugging."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CC = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "build/ficshc"


def run(*args, fail=False):
    p = subprocess.run(args, text=True, capture_output=True, timeout=45)
    assert p.returncode == int(fail), (args, p.returncode, p.stderr, p.stdout[-500:])
    return p


def tool(*args, **kwargs):
    return run(sys.executable, ROOT / "tools/ficsh.py", "--compiler", CC, *args, **kwargs)


def records(*args):
    return [json.loads(line) for line in tool(*args).stdout.splitlines()]


def frontend():
    src = Path("errors.fsc")
    src.write_text("""fn bad() -> i64 {
    let a = unknown_a
    let b = unknown_b
    return a
}
fn next() -> i64 { return unknown_c }
""")
    for cap, names in [(1, ["unknown_a"]), (2, ["unknown_a", "unknown_b"]),
                       (0, ["unknown_a", "unknown_b", "unknown_c"])]:
        p = run(CC, "--check", "--diagnostics=json", f"--max-errors={cap}", src, fail=True)
        assert [d["near"] for d in map(json.loads, p.stdout.splitlines()) if d["severity"] == "error"] == names
    src.write_text("fn sizes[T]() { var a: [8 - sizeof(T)]u8 }\nfn main() { sizes[i64]() }\n")
    assert "positive integer" in run(CC, "--check", src, fail=True).stderr
    src.write_text("""var g: i64
fn save(n: i64) { g = n }
fn f(n: i64) -> i64 {
    var v = n
    defer save(v)
    if n == 1 { v += 1; return n }
    v += 2
    return n
}
fn main() -> i64 {
    f(1)
    if g != 2 { return 1 }
    f(2)
    return g - 4
}
""")
    for mode in ("off", "fast", "verified", "strict", "provenance", "full", "tsan"):
        run(CC, "-O2", "--memory=" + mode, src, "-o", "test")
        run("./test")
    src.write_text("""var g: i64
fn f(n: i64) -> i64 {
    defer { g += 1 }
    if n == 0 { return 1 }
    return 2
}
fn main() -> i64 { return f(4) + g - 3 }
""")
    p = run(CC, "--memory=off", "--dump-ir=pre", src, "-o", "test")
    assert len(re.findall(r"\bstore ", p.stderr + p.stdout)) == 2
    run("./test")


def queries():
    root = Path("main.fsc")
    lib = Path("lib.fsc")
    root.write_text("""import lib
fn main() -> i64 {
    let p = lib.Pair { n: 7 }
    return lib.bump(p.n) - 52
}
""")
    lib.write_text("""struct Pair { n: i64 }
fn bump(a: i64) -> i64 {
    let b = a * 7
    return b + 3
}
""")
    assert records("definition", root, "4:23")[0]["file"] == "lib.fsc"
    assert records("hover", root, "4:21")[0]["type"] == "Pair"
    assert records("hover", root, "4:17")[0]["type"] == "fn(i64) -> i64"
    assert len(records("references", root, "4:23")) == 3
    assert records("callers", root, "lib.fsc:2:4")[0]["owner"] == "main"
    assert "p" in {r["name"] for r in records("completion", root, "4:9")}
    old = root.read_bytes()
    diff = tool("rename", root, "4:17", "--name", "bump_it").stdout
    assert "+fn bump_it" in diff and "lib.bump_it" in diff and root.read_bytes() == old
    tool("rename", root, "4:17", "--name", "bump_it", "--apply")
    assert "lib.bump_it" in root.read_text() and "fn bump_it" in lib.read_text()
    shadow = Path("shadow.fsc")
    text = """fn main() -> i64 {
    let x = 3
    if x > 0 {
        let y = 1
        return x - y
    }
    return 0
}
"""
    shadow.write_text(text)
    p = tool("rename", shadow, "4:13", "--name", "x", "--apply", fail=True)
    assert "bindings" in p.stderr and shadow.read_text() == text
    assert "y" not in {r["name"] for r in records("completion", shadow, "7:5")}


def repair():
    Path("fix").mkdir()
    os.chdir("fix")
    Path("lib.fsc").write_text("// try\nfn g(try: i64) -> i64 { return try }\nfn try_() { }\n")
    main = """import lib
fn f[T](x: T) -> i64 { return 1 }
fn show(a: []const u8, w: u64) -> i64 { return a.len + (w as i64) }
fn main() -> i64 {
    let a: i32 = 3
    let b = show("try", 7u32)
    io_println("hi")
    heap_free(heap_alloc(3))
    return g(a) + b + f(a) - 14
}
"""
    Path("main.fsc").write_text(main)
    lib = Path("lib.fsc").read_text()
    p = tool("fix", "main.fsc")
    assert "7 edits found" in p.stderr and "No errors left" in p.stderr and "+import std.io" in p.stdout, p.stderr
    assert Path("main.fsc").read_text() == main and Path("lib.fsc").read_text() == lib
    assert tool("fix", "main.fsc", "--apply").stdout == p.stdout
    assert Path("lib.fsc").read_text() == "// try\nfn g(try__: i64) -> i64 { return try__ }\nfn try_() { }\n"
    text = Path("main.fsc").read_text()
    assert text.startswith("import lib\nimport std.io\nimport std.mem\n") and 'show("try"[..], 7u32 as u64)' in text and "g(a as i64)" in text
    run(CC, "main.fsc", "-o", "out")
    run("./out")
    assert "nothing to edit" in tool("fix", "main.fsc").stderr

    # Left alone, and still reported: (program, part of the message)
    for text, want in [
        # The cast widens for this T only.
        ("fn f[T](x: T) -> i64 { return x }\nfn main() -> i64 { return f(1i32) }", "write 'x as i64'"),
        ("fn f(x: i64) -> i32 { return x }\nfn main() -> i64 { return 0 }", "write 'x as i32'"),
        ("import std.sync\nimport std.os\nfn main() -> i64 { os_write(1, \"a\", 1); return 0 }", "@must_use"),
        ("enum R { Ok(i64), Err(i64) }\nfn r() -> R { return R.Ok(1) }\nfn try() -> R { let a = try r()\n return R.Ok(a) }\n"
         "fn main() -> i64 { return 0 }", "main.fsc:3: 'try' may be the keyword here"),
        ('extern "c" fn try(a: i64) -> i64\nfn main() -> i64 { return 0 }', "main.fsc:1: other libraries know this function as 'try'"),
        ("@export @inline(never) fn try(a: i64) -> i64 { return a }\nfn main() -> i64 { return 0 }", "main.fsc:1: other libraries know"),
        ("fn t(loop: i64) { }\nfn main() -> i64 { return 0 }", "'loop' is a reserved word"),
    ]:
        Path("main.fsc").write_text(text)
        p = tool("fix", "main.fsc", "--apply", fail=True)
        assert want in p.stderr and "nothing to edit. 1 error left" in p.stderr, (text, p.stderr)
        assert Path("main.fsc").read_text() == text and not p.stdout

    # A partial repair says what is left.
    Path("main.fsc").write_text('fn main() -> i64 { io_println("a"); return nope }\n')
    p = tool("fix", "main.fsc", fail=True)
    assert "1 edit found" in p.stderr and "1 error left after them" in p.stderr and "main.fsc:2:44: undefined identifier" in p.stderr, p.stderr
    os.rename("main.fsc", "real.fsc")
    os.symlink("real.fsc", "main.fsc")
    assert "linked file" in tool("fix", "main.fsc", "--apply", fail=True).stderr
    os.chdir("..")


def cache():
    root = Path("cache.fsc")
    Path("inc").mkdir()
    lib = Path("inc/item.fsc")
    lib.write_text("fn value() -> i64 { return 0 }\n")
    root.write_text("import item\nfn main() -> i64 { return item.value() }\n")
    args = ["build", root, "-o", "out", "--cache-dir", "cache", "--tokens", "--", "-I", "inc"]
    assert "cache miss" in tool(*args).stderr
    expected = Path("out").read_bytes()
    Path("out").unlink()
    assert "cache hit" in tool(*args).stderr and Path("out").read_bytes() == expected
    Path("item.fsc").write_text("fn value() -> i64 { return 1 }\n")
    assert "cache miss" in tool(*args).stderr
    run("./out", fail=True)
    Path("item.fsc").unlink()
    args = [CC, "--token-cache", "tokens", "-I", "inc", "--time-passes", root, "-o", "fresh"]
    run(*args)
    assert re.search(r"token hits\s*: 2", run(*args).stderr)
    root.write_text("const padding = 42\n" + root.read_text())
    assert re.search(r"token hits\s*: 1", run(*args).stderr)
    run(CC, "-I", "inc", root, "-o", "plain")
    assert Path("plain").read_bytes() == Path("fresh").read_bytes()
    for entry in Path("tokens").glob("t3-*"):
        entry.write_bytes(b"truncated")
    assert re.search(r"token hits\s*: 0", run(*args).stderr)
    run(CC, "-I", "inc", root, "-o", "plain")
    assert Path("plain").read_bytes() == Path("fresh").read_bytes()
    root.write_text('const blob = @embed_bytes("blob.bin")\nfn main() -> i64 { return blob.len - 1 }\n')
    Path("blob.bin").write_bytes(b"a")
    args = ["build", root, "--cache-dir", "cache", "-o", "out"]
    tool(*args)
    assert "cache hit" in tool(*args).stderr
    old_bytes = Path("out").read_bytes()
    Path("blob.bin").write_bytes(b"b")
    assert "cache miss" in tool(*args).stderr
    assert old_bytes != Path("out").read_bytes()
    assert "cache miss" in tool(*args, "--", "--memory=off").stderr
    for entry in Path("cache").glob("*.data"):
        entry.write_bytes(b"broken")
    assert "cache miss" in tool(*args).stderr


def debug():
    verify = shutil.which("llvm-dwarfdump")
    for target in ("x86_64-linux", "aarch64-linux", "aarch64-android", "x86_64-windows",
                   "x86_64-macos", "aarch64-macos"):
        for level, opt in [("-g", "-O0"), ("-g1", "-O2")]:
            run(CC, "--target=" + target, level, opt, "main.fsc", "-o", "dbg")
            data = Path("dbg").read_bytes()
            assert b"debug_line" in data and b"debug_info" in data and b"debug_abbrev" in data
            if verify:
                run(verify, "--verify", "dbg")
                assert "lib.fsc" in run(verify, "--debug-line", "dbg").stdout
                info = run(verify, "--debug-info", "dbg").stdout
                assert ("DW_TAG_formal_parameter" in info) == (level == "-g")
            if target == "x86_64-linux":
                run("./dbg")
    if not verify:
        print("  skip: llvm-dwarfdump not installed")
        return

    # Keep a runtime input so constant folding cannot erase the inline site.
    Path("lib.fsc").write_text("""@inline(always) fn add(a: i64) -> i64 {
    return a * 7 + 3
}
""")
    Path("caller.fsc").write_text("""import lib
var count: i64 = 1
@inline(never) fn work(n: i64) -> i64 {
    return lib.add(n) * 3
}
fn main() -> i64 { return work(count) - 30 }
""")
    run(CC, "-O2", "-g", "caller.fsc", "-o", "inline")
    run(verify, "--verify", "inline")
    info = run(verify, "--debug-info", "inline").stdout
    assert "DW_TAG_inlined_subroutine" in info and "DW_AT_call_line" in info
    run("./inline")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        os.chdir(temp)
        frontend()
        queries()
        repair()
        cache()
        debug()
    print("  ok: recovery, generic bounds, cleanup replay, queries, rename, repairs, cache invalidation and DWARF")
