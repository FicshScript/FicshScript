#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""The details under an error: source line, types, declarations, help and the edit in 'fix'.

Each case is a small wrong program and what its first error must say. An error with a 'fix' is also repaired with it:
the program must then compile, so a suggested edit is never wrong.

Usage: tests/test_explain.py [ficshc]
"""

import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FICSHC = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "build", "ficshc"))

DECLS = """struct P { x: i64, yy: i32 }
enum Col { Red, Green }
enum R { Ok(i64), Err(i32) }
fn add(a: i64, b: i32) -> i64 { return a }
fn same[T](a: T, b: T) -> T { return a }
fn count_of[T](v: *T, n: i64) -> i64 { return n }
fn len_of(s: []const u8) -> i64 { return s.len }
fn p_scale(p: *P, k: i64) { p.x = k }
fn r() -> R { return R.Ok(3) }
"""
IMPORTS = "import std.collections\nimport std.mem\nimport std.fmt\nimport std.io\n"

# (statement in a function with the parameters below, what the details must contain, has a fix)
PARAMS = "n: i32, a: i64, f: f64, s: []const u8, pp: *P, pv: P, vv: Vec[i64]"
BODY = [
    # types
    ("let v: i64 = n", ["expected=i64", "found=i32", "write 'n as i64'"], True),
    ("let v: i32 = a", ["expected=i32", "found=i64", "write 'a as i32'", "keeps only the low bits"], False),
    ("let v: f64 = 3", ["write '3.0'"], True),
    ("let v: i32 = 1.5", ["write '1.5 as i32' to drop the fraction"], False),
    ("let v: bool = n", ["write 'n != 0'"], False),
    ("let v: i64 = r()", ["the value is in the Ok of this result"], False),
    ("let v: *P = pv", ["write '&pv'"], False),
    ("let v: P = pp", ["write '*pp'"], False),
    ("let v: *i64 = heap_alloc(8)", ["write 'heap_alloc(8) as *i64'"], False),
    ("let v: []const i64 = [1, 2]", ["write '[1, 2][..]'"], True),
    ('let v: []const u8 = "abc"', ["write '\"abc\"[..]'"], True),
    ("var v: i64 = 0; v = n + 1", ["write '(n + 1) as i64'"], True),
    ("var v: i64 = 0; v += n", ["write 'n as i64'"], True),
    ("let v = n + a", ["expected=i32", "found=i64", "write 'n as i64'"], True),
    ("let v = a == n", ["write 'n as i64'"], True),
    ("let v = a * 2 < n", ["write 'n as i64'"], True),
    ("let v = n & a", ["write 'n as i64'"], True),
    ('let v = "a" + "b"', ["strbuf_push_cstr"], False),
    ("let v: u8 = 300", ["'u8' holds 0 to 255"], False),
    ("let v: i8 = 200", ["'i8' holds -128 to 127"], False),
    ("let v: Col = 1", ["expected=Col", "write 'Col.Green'"], True),
    ("let v: Col = a", ["write 'a as Col'; a value that is no variant stops the program"], False),
    ("let v: Col = Col.Red | Col.Green", ["for flags end the list of variants with '_'"], False),
    ("for i in 0..n { }", ["expected=i64", "write 'n as i64'"], True),
    ("for i in n..a { }", ["write 'n as i64'"], True),
    ("for i in 0..a by n { }", ["write 'n as i64'"], True),
    # calls
    ("add(1)", ["expected 2 arguments, found 1", "'add' is declared at", "fn add(a: i64, b: i32) -> i64"], False),
    ("add(n, 1)", ["expected=i64", "write 'n as i64'", "'add' is declared at"], True),
    ("len_of(\"abc\")", ["write '\"abc\"[..]'"], True),
    ("count_of(&n)", ["expected 2 arguments, found 1", "'count_of' is declared at"], False),
    ("count_of(&n, n)", ["write 'n as i64'", "'count_of' is declared at"], True),
    ("same(n, a)", ["an earlier argument makes it 'i32', this one 'i64'"], False),
    ("let g = add; g(1)", ["expected 2 arguments, found 1"], False),
    ("vec_push(vv, 3)", ["write '&vv'", "std/collections.fsc:"], False),
    # names
    ("let countr = 1; let v = counter", ["did you mean 'countr'?"], False),
    ("let v: Colr = Col.Red", ["did you mean 'Col'?"], False),
    ("let v = pv.xx", ["fields of 'P': x, yy"], False),
    ("let v = P { x: 1, yz: 2 }", ["fields of 'P': x, yy"], False),
    ("let v = Col.Rad", ["variants: Red, Green", "did you mean 'Red'?"], False),
    ("let v = R.Okk(1)", ["variants: Ok, Err", "did you mean 'Ok'?"], False),
    ("let v = Ok(1)", ["write the enum's name too: 'R.Ok'"], False),
    ("match r() { Ok(v) => {} _ => {} }", ["write the enum's name too: 'R.Ok'"], False),
    ("let v = R::Ok(1)", ["write '.' instead of '::'"], False),
    ("let v = 1; v = 2", ["declare 'v' with 'var' to change it"], False),
    # values without methods
    ("vv.push(3)", ["a struct has no methods; write 'vec_push(&vv, ...)'"], False),
    ("vv.pop()", ["write 'vec_pop(&vv)'"], False),
    ("pp.scale(3)", ["write 'p_scale(pp, ...)'"], False),
    ("let v = s.len()", ["'len' is a field; write it without '()'"], False),
    ("let v = s.length", ["write '.len'"], False),
    ("let v = [1, 2]; let w = v.len", ["the length of this array is 2"], False),
    ("let v = vv[0]", ["'vv.data[i]'"], False),
    ("for v in vv { }", ["'vv.data[0..vv.len]'"], False),
    ("for v in n { }", ["write '0..n'"], False),
    ("let v = pp->x", ["write '.' instead of '->'"], False),
    ("let v: i64 = pp->x", ["write '.' instead of '->'"], False),
    # habits from other languages
    ("let mut v = 1", ["write 'var' instead of 'let mut'"], False),
    ("v := 1", ["write 'let v = ...', or 'var' if it changes"], False),
    ("a++", ["write 'i += 1'"], False),
    ("if a = 1 { }", ["compare with '=='"], False),
    ("if a == 1 return", ["a body is always in braces"], False),
    ("if true and true { }", ["write '&&'"], False),
    ("if not true { }", ["write '!'"], False),
    ("let v = if a > 0 { 1 } else { 2 }", ["'if' and 'match' give no value"], False),
    ("let v = a > 0 ? 1 : 2", ["there is no '?'"], False),
    ("let v: [i64; 3] = [1, 2, 3]", ["the length of an array type comes first: '[3]i64'"], False),
    ("let v: i64[3] = [1, 2, 3]", ["the length of an array type comes first: '[3]i64'"], False),
    ("let v: [2]i64 = {1, 2}", ["an array is written '[1, 2]'"], False),
    ("let v = i32(5)", ["convert a value with 'as', as in 'x as i32'"], False),
    ("let v = nullptr", ["write 'null'"], False),
    ("let v: usize = 1", ["write 'u64'"], False),
    ("switch a { }", ["write 'match x {"], False),
    ("match a { 1 -> {} _ -> {} }", ["write '=>'"], False),
    ("for (var i = 0; i < 3; i += 1) { }", ["write 'for i in 0..n { }'"], False),
    ("print(\"a\")", ["use io_println from std.io"], False),
    ("let v = 'ab'", ["one character is written 'a'"], False),
    ("add(try r(), 1)", ["give it its own line first: 'let v = try f()'"], False),
    ("let v = r().unwrap()", ["'let v = try f()' takes the value of an Ok"], False),
]

# (whole program, what the details must contain, has a fix)
FILES = [
    ("fn main() -> i64 { io_println(\"a\"); return 0 }\n", ["'io_println' is in the standard library; add 'import std.io'"], True),
    ("import std.mem\nfn main() -> i64 { var v: Vec[i64]; return v.len }\n", ["add 'import std.collections'"], True),
    ("// a comment\n\nfn main() -> i64 { return str_len(\"abc\") - 3 }\n", ["add 'import std.mem'"], True),
    ("import io\nfn main() -> i64 { return 0 }\n", ["write 'import std.io'"], False),
    ("import \"std/io\"\nfn main() -> i64 { return 0 }\n", ["write the path without quotes"], False),
    ("func main() -> i64 { return 0 }\n", ["write 'fn'"], False),
    ("pub fn main() -> i64 { return 0 }\n", ["remove 'pub'"], False),
    ("int main() { return 0; }\n", ["write 'i64', or 'i32' for the int of C"], False),
    ("fn main() i64 { return 0 }\n", ["write '->' before the return type"], False),
    ("fn main(): i64 { return 0 }\n", ["the return type follows '->'"], False),
    ("struct S { x: i64; y: i64 }\nfn main() -> i64 { return 0 }\n", ["fields are separated by ','"], False),
    ("struct S { x: i64 }\nimpl S { }\nfn main() -> i64 { return 0 }\n", ["a struct has no methods"], False),
    ("@status(ok: 0)\nfn f() -> i32 { return 0i32 }\nfn main() -> i64 { return 0 }\n", ["'@status' goes before the return type"], False),
    ("@inlin\nfn f() { }\nfn main() -> i64 { return 0 }\n", ["did you mean 'inline'?"], False),
    ("#include <stdio.h>\nfn main() -> i64 { return 0 }\n", ["comments start with '//'"], False),
    ("let x = 3\nfn main() -> i64 { return 0 }\n", ["at the top level write 'const'"], False),
    ("var g: u8 = 300\nfn main() -> i64 { return g as i64 }\n", ["'u8' holds 0 to 255"], False),
    ("var g: i64 = 1.5\nfn main() -> i64 { return g }\n", ["expected=i64", "found=f64"], False),
]

# Every place that declares a name; KW stands for the reserved word.
NAMES = ["fn KW(a: i64) { }", "fn KW[T](a: T) { }", 'extern "c" fn KW(a: i64) -> i64', "fn t(KW: i64) { }", "fn t[KW](a: i64) { }", "fn t[const KW: i64](a: i64) { }", "struct S[const KW: i64] { x: i64 }",
         "fn t() { let KW = 1 }", "fn t() { var KW: i64 }", "fn t() { for KW in 0..3 { } }", "fn t(a: []i64) { for &KW in a { } }", "const KW: i64 = 1", "var KW: i64 = 1",
         "struct KW { x: i64 }", "struct S { KW: i64 }", "enum KW { A, B }", "enum E { KW, B }", "enum E { KW(i64), B }", "type KW = i64",
         "import std.io as KW"]

errors = []
counts = {"cases": 0, "fixes": 0}


def run(*args, cwd):
    return subprocess.run([FICSHC, "-I", ROOT, "--check", *args], cwd=cwd, capture_output=True, text=True, timeout=60)


def apply_fix(text, fix):
    lines = text.split("\n")
    a, b = fix["line"] - 1, fix["endLine"] - 1
    # Columns count bytes; the cases are ASCII.
    head, tail = lines[a][:fix["col"] - 1], lines[b][fix["endCol"] - 1:]
    return "\n".join(lines[:a] + [head + fix["text"] + tail] + lines[b + 1:])


def check(tmp, name, text, wants, has_fix):
    counts["cases"] += 1
    path = os.path.join(tmp, "t.fsc")
    with open(path, "w") as f:
        f.write(text)
    r = run("--diagnostics=json", path, cwd=tmp)
    diags = [json.loads(x) for x in r.stdout.splitlines()]
    diags = [d for d in diags if d["severity"] == "error"]
    if r.returncode != 1 or not diags:
        errors.append(f"{name}: expected an error, exit {r.returncode}: {r.stdout}{r.stderr}")
        return
    d = diags[0]
    said = "\n".join([f"{k}={d[k]}" for k in ("expected", "found", "note", "help") if k in d])
    for w in wants:
        if w not in said:
            errors.append(f"{name}: '{w}' is not in:\n{d['message']}\n{said}")
    t = run(path, cwd=tmp).stderr
    src = text.split("\n")[d["line"] - 1]
    if f"{d['line']:5} | {src}\n" not in t or not re.search(r"^ {5} \| +\^~*$", t, re.M):
        errors.append(f"{name}: the text has no marked source line:\n{t}")
    for w in wants:
        w = re.sub(r"^(expected|found)=(.*)$", r"'\2'", w)
        if w not in t:
            errors.append(f"{name}: '{w}' is not in the text:\n{t}")
    if ("fix" in d) != has_fix:
        errors.append(f"{name}: fix is {d.get('fix')}")
        return
    if has_fix:
        counts["fixes"] += 1
        with open(path, "w") as f:
            f.write(apply_fix(text, d["fix"]))
        r = run(path, cwd=tmp)
        if r.returncode != 0:
            errors.append(f"{name}: the suggested edit does not compile:\n{open(path).read()}{r.stderr}")


def check_reserved(tmp):
    """A reserved word is rejected where it is declared, not where it is used."""
    path = os.path.join(tmp, "r.fsc")
    for kw in ("try", "errdefer", "match", "null"):
        for decl in NAMES:
            with open(path, "w") as f:
                f.write(decl.replace("KW", kw) + "\nfn main() -> i64 { return 0 }\n")
            r = run("--diagnostics=json", path, cwd=tmp)
            d = json.loads((r.stdout.splitlines() or ["{}"])[0])
            if r.returncode != 1 or d.get("code") != "reserved_word" or d["near"] != kw or d["line"] != 1 or \
               d.get("help") != f"'{kw}' is a reserved word; choose another name":
                errors.append(f"reserved word: {decl.replace('KW', kw)}: exit {r.returncode}: {d}")


def check_words(tmp):
    """Every std name and construct that a help line of the compiler recommends exists."""
    src = open(os.path.join(ROOT, "compiler", "frontend", "explain.fsc")).read()
    named = re.findall(r"([a-zA-Z_]\w+) from std\.(\w+)", src)
    if len(named) < 10:
        errors.append(f"check_words: found only {named}")
    for name, mod in named:
        std = open(os.path.join(ROOT, "std", mod + ".fsc")).read()
        if not re.search(rf"^(fn|struct) {name}\b", std, re.M):
            errors.append(f"help names {name} from std.{mod}, which does not exist")
    attrs = re.search(r"fn ex_unknown_attr.*?let names = \[(.*?)\]", src, re.S).group(1)
    known = open(os.path.join(ROOT, "compiler", "frontend", "attrs_types.fsc")).read()
    for a in re.findall(r'"(\w+)"', attrs):
        if f'"{a}"' not in known:
            errors.append(f"help suggests the attribute @{a}, which does not exist")


def check_audit(tmp):
    """The memory checker shows the line of the problem and the line it refers to."""
    path = os.path.join(tmp, "a.fsc")
    with open(path, "w") as f:
        f.write("import std.mem\nfn main() -> i64 {\n    let p = heap_alloc(8)\n    if p == null { return 1 }\n"
                "    heap_free(p)\n    p[0] = 1u8\n    return 0\n}\n")
    t = run(path, cwd=tmp).stderr
    want = f"  at {path}:6\n    5 |     heap_free(p)    <- allocation/free\n    6 |     p[0] = 1u8\n"
    if want not in t:
        errors.append(f"audit: expected\n{want}in\n{t}")


def check_modules(tmp):
    """A name declared in a module the file does not import: the edit adds the import."""
    with open(os.path.join(tmp, "a.fsc"), "w") as f:
        f.write("fn helper() -> i64 { return 0 }\n")
    with open(os.path.join(tmp, "b.fsc"), "w") as f:
        f.write("fn other() -> i64 { return helper() }\n")
    path = os.path.join(tmp, "m.fsc")
    with open(path, "w") as f:
        f.write("import a\nimport b\nfn main() -> i64 { return helper() + other() }\n")
    r = run("--diagnostics=json", path, cwd=tmp)
    d = json.loads(r.stdout.splitlines()[0])
    if d["code"] != "unimported" or d.get("fix", {}).get("text") != "import a\n":
        errors.append(f"unimported: {d}")
        return
    with open(d["file"] if os.path.isabs(d["file"]) else os.path.join(tmp, d["file"])) as f:
        text = f.read()
    with open(os.path.join(tmp, "b.fsc"), "w") as f:
        f.write(apply_fix(text, d["fix"]))
    r = run(path, cwd=tmp)
    if r.returncode != 0:
        errors.append(f"unimported: the edit does not compile: {r.stderr}")


with tempfile.TemporaryDirectory() as tmp:
    for stmt, wants, has_fix in BODY:
        text = f"{IMPORTS}{DECLS}fn t({PARAMS}) {{\n    {stmt}\n}}\nfn main() -> i64 {{ return 0 }}\n"
        check(tmp, stmt, text, wants, has_fix)
    for text, wants, has_fix in FILES:
        check(tmp, text.split("\n")[0], text, wants, has_fix)
    check_reserved(tmp)
    check_words(tmp)
    check_audit(tmp)
    check_modules(tmp)

if errors:
    print("\n\n".join(errors))
    print(f"FAIL [explain]: {len(errors)} of {counts['cases']} cases")
    sys.exit(1)
print(f"  ok: error details in {counts['cases']} programs (types, declarations, names, reserved words, habits from other languages); "
      f"{counts['fixes']} suggested edits compile")
