#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Cross-module name-resolution matrix: generates one small multi-module program per case, compiles and runs it,
prints one line per case, and checks every case against an independent model of the resolution rule
(own module > direct imports; two candidates at one level is an error; a name declared only in a loaded module the file
does not import is an error that names the module to import).

usage: gen_matrix.py <ficshc> <repo_root> <mode> [workdir]
  mode call   `zq(-5)`            own module's declaration of every kind vs an imported module's
       value  `let v = zq`        (as i64, and as a function pointer)
       qual   `m1.zq(-5)`         qualified access reaches exactly module m1, whatever main declares
       type   `sizeof(TQ)`, `sizeof(TQ[i64])`, `var x: TQ`, `TQ.A` for every type kind
       tier   one name declared in every subset (<= 2) of {own, import 1, import 2, loaded-only 1,
              loaded-only 2}, for fn / const / struct / enum / generic struct / generic fn, plus generic bodies

Derived from the 170-case matrix of the 2026-12 semantics audit (research/repros/semantics/tools/gen_nr.py).
The output is deterministic (the libc functions used for `extern` probes are pure) and is compared with
tests/name_resolution/expected/<mode>.txt by run_name_resolution.sh. Exit status 1 = a case disagrees with the model.
"""
import itertools
import os
import re
import subprocess
import sys
import tempfile

C, REPO, MODE = sys.argv[1], sys.argv[2], sys.argv[3]
WORK = sys.argv[4] if len(sys.argv) > 4 else tempfile.mkdtemp(prefix="nrmatrix_")
os.makedirs(WORK, exist_ok=True)
SHIM = 'import std.io\nfn pr(x: i64) { io_print_i64(x); io_println("") }\n'
BAD = []


def run(case, files):
    d = os.path.join(WORK, case)
    os.makedirs(d, exist_ok=True)
    for name, txt in files.items():
        with open(os.path.join(d, name), "w") as f:
            f.write(txt)
    exe = os.path.join(d, "a.out")
    if os.path.exists(exe):
        os.remove(exe)
    r = subprocess.run([C, "-O0", "-I", REPO, os.path.join(d, "main.fsc"), "-o", exe],
                       cwd=d, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        msg = (r.stderr + r.stdout).strip().splitlines()
        msg = msg[0] if msg else "?"
        msg = msg.replace(d + "/", "").replace("ficshc error ", "")
        msg = re.sub(r"^\[main\.fsc:\d+:\d+\]: ", "[main] ", msg)
        return ("ERR", msg)
    p = subprocess.run([exe], capture_output=True, text=True, timeout=10)
    return ("OK", p.stdout.strip() if p.returncode == 0 else "rc=%d" % p.returncode)


def show(res):
    return res[1] if res[0] == "OK" else "ERR: " + res[1]


def check(case, res, want):
    """want: an int (the program must print it), 'ERR' (any compile error), or ('ERR', substring)."""
    if isinstance(want, int):
        ok = res == ("OK", str(want))
    elif want == "ERR":
        ok = res[0] == "ERR"
    else:
        ok = res[0] == "ERR" and want[1] in res[1]
    if not ok:
        BAD.append("MISMATCH %s: got %s, rule says %s" % (case, show(res), want))
    return "ok" if ok else "MISMATCH(%s)" % (want,)


# ---------------------------------------------------------------------------------------------------------
# Declarations. who: 'own' (main.fsc) or 'oth' (m1.fsc, imported by main). The value each probe returns tells
# which declaration was reached: own fn 1, other fn 2; generic 3/4; const 6/7; var 8/9; extern labs() 5 vs
# toascii() 123 for the argument -5.
# ---------------------------------------------------------------------------------------------------------
VAL = {"fn": (1, 2), "gen": (3, 4), "const": (6, 7), "varint": (8, 9), "varfp": (8, 9), "ext": (5, 123)}


def decl(kind, who, X):
    i = 0 if who == "own" else 1
    fnv, genv, cv, varv = VAL["fn"][i], VAL["gen"][i], VAL["const"][i], VAL["varint"][i]
    if kind == "fn":
        return "fn %s(a: i64) -> i64 { return %d }\n" % (X, fnv), ""
    if kind == "ext":
        sym = "labs" if who == "own" else "toascii"
        return '@link_name("%s") extern "libc.so.6" fn %s(a: i64) -> i64\n' % (sym, X), ""
    if kind == "gen":
        return "fn %s[T](a: T) -> T { return %d }\n" % (X, genv), ""
    if kind == "const":
        return "const %s: i64 = %d\n" % (X, cv), ""
    if kind == "varfp":
        return ("fn %s_h_%s(a: i64) -> i64 { return %d }\nvar %s: fn(i64) -> i64\n"
                "fn %s_init_%s() { %s = %s_h_%s }\n" % (X, who, varv, X, X, who, X, X, who),
                "%s_init_%s()" % (X, who))
    if kind == "varint":
        return "var %s: i64 = %d\n" % (X, varv), ""
    raise Exception(kind)


KINDS_CALL = ["fn", "ext", "gen", "const", "varfp"]
KINDS_VAL = ["fn", "ext", "gen", "const", "varint", "varfp"]
rows = []


def subject(own, oth):
    return ("own", own) if own != "none" else ("oth", oth)


def model_call(own, oth):
    who, kind = subject(own, oth)
    i = 0 if who == "own" else 1
    if kind == "const":
        return ("ERR", "non-function")
    return VAL[kind][i]


def model_value(own, oth, variant):
    who, kind = subject(own, oth)
    i = 0 if who == "own" else 1
    if variant == "i64":
        if kind in ("const", "varint"):
            return VAL[kind][i]
        if kind in ("ext", "gen"):
            return "ERR"
        return "ERR"
    if kind in ("fn", "varfp"):
        return VAL[kind][i]
    return "ERR"


if MODE in ("call", "value"):
    kinds = KINDS_CALL if MODE == "call" else KINDS_VAL
    for own in ["none"] + kinds:
        for oth in ["none"] + kinds:
            if own == "none" and oth == "none":
                continue
            X = "zq"
            mtxt, inits, otxt = "import io_shim\nimport m1\n", [], ""
            if own != "none":
                t, i = decl(own, "own", X)
                mtxt += t
                inits.append(i)
            if oth != "none":
                t, i = decl(oth, "oth", X)
                otxt += t
                inits.append(i)
            body = "\n    ".join(x for x in inits if x)
            variants = [("", "let r = %s(-5)\n    pr(r as i64)" % X)] if MODE == "call" else [
                ("i64", "let v: i64 = %s\n    pr(v)" % X),
                ("fp", "let v: fn(i64) -> i64 = %s\n    pr(v(-5))" % X)]
            res = []
            for tag, u in variants:
                main = mtxt + "fn main() -> i64 {\n    %s\n    %s\n    return 0\n}\n" % (body, u)
                r = run("%s_%s_%s_%s" % (MODE, own, oth, tag), {"main.fsc": main, "m1.fsc": otxt or "const M1_DUMMY: i64 = 0\n", "io_shim.fsc": SHIM})
                want = model_call(own, oth) if MODE == "call" else model_value(own, oth, tag)
                v = check("%s %s/%s %s" % (MODE, own, oth, tag), r, want)
                res.append((tag + ":" if tag else "") + show(r) + " [" + v + "]")
            rows.append("%-7s %-7s %s" % (own, oth, " | ".join(res)))

elif MODE == "qual":
    for own in ["none"] + KINDS_VAL:
        for oth in ["fn", "const", "varint", "varfp", "gen", "ext"]:
            X = "zq"
            mtxt, inits = "import io_shim\nimport m1\n", []
            if own != "none":
                t, i = decl(own, "own", X)
                mtxt += t
                inits.append(i)
            t, i = decl(oth, "oth", X)
            otxt = t
            if i:
                inits.append("m1." + i)
            body = "\n    ".join(x for x in inits if x)
            if oth in ("fn", "ext", "gen", "varfp"):
                u = "let r = m1.%s(-5)\n    pr(r as i64)" % X
            else:
                u = "let v: i64 = m1.%s\n    pr(v)" % X
            main = mtxt + "fn main() -> i64 {\n    %s\n    %s\n    return 0\n}\n" % (body, u)
            r = run("qual_%s_%s" % (own, oth), {"main.fsc": main, "m1.fsc": otxt, "io_shim.fsc": SHIM})
            # Qualified access always reaches m1; a call through a global function-pointer variable is not
            # supported syntax (an existing limitation, unrelated to resolution).
            want = ("ERR", "undefined function in imported module") if oth == "varfp" else VAL[oth if oth != "varint" else "varint"][1]
            rows.append("%-7s %-7s %s [%s]" % (own, oth, show(r), check("qual %s/%s" % (own, oth), r, want)))

elif MODE == "type":
    def tdecl(kind, who):
        if who == "own":
            return {"struct": "struct TQ { a: i32 }\n", "alias": "type TQ = i16\n", "enum": "enum TQ { A = 1 }\n",
                    "gstruct": "struct TQ[T] { a: T }\n", "union": "union TQ { a: i16, b: u8 }\n"}[kind]
        return {"struct": "struct TQ { a: i64, b: i64, c: i64 }\n", "alias": "type TQ = [5]u8\n", "enum": "enum TQ { A = 2, B = 3 }\n",
                "gstruct": "struct TQ[T] { a: T, b: T, c: [9]u8 }\n", "union": "union TQ { a: [7]u8, b: u8 }\n"}[kind]

    SIZE = {"struct": (4, 24), "alias": (2, 5), "enum": (8, 8), "union": (2, 7)}

    def model_type(own, oth, tag):
        who, kind = subject(own, oth)
        i = 0 if who == "own" else 1
        if tag == "sz":
            return "ERR" if kind == "gstruct" else SIZE[kind][i]
        if tag == "szg":
            return (8, 32)[i] if kind == "gstruct" else "ERR"
        if tag == "var":
            return "ERR" if kind == "gstruct" else 8
        if tag == "ev":
            return (1, 2)[i] if kind == "enum" else "ERR"

    TK = ["struct", "alias", "enum", "union", "gstruct"]
    for own in ["none"] + TK:
        for oth in ["none"] + TK:
            if own == "none" and oth == "none":
                continue
            mtxt = "import io_shim\nimport m1\n" + (tdecl(own, "own") if own != "none" else "")
            otxt = tdecl(oth, "oth") if oth != "none" else "const M1_DUMMY: i64 = 0\n"
            res = []
            for tag, u in [("sz", "pr(sizeof(TQ))"), ("szg", "pr(sizeof(TQ[i64]))"),
                           ("var", "var x: TQ\n    pr(sizeof(i64))"), ("ev", "pr(TQ.A)")]:
                main = mtxt + "fn main() -> i64 {\n    %s\n    return 0\n}\n" % u
                r = run("type_%s_%s_%s" % (own, oth, tag), {"main.fsc": main, "m1.fsc": otxt, "io_shim.fsc": SHIM})
                v = check("type %s/%s %s" % (own, oth, tag), r, model_type(own, oth, tag))
                res.append("%s:%s [%s]" % (tag, show(r)[:70], v))
            rows.append("%-7s %-7s %s" % (own, oth, " | ".join(res)))

elif MODE == "tier":
    # main.fsc imports ti1, ti2 and mid; mid imports to1, to2. So ti1/ti2 are direct imports of main, and to1/to2
    # are loaded but not imported by main: a name that only they declare is an error naming the module(s).
    # Every subset of size <= 2 of {own, ti1, ti2, to1, to2} declares `zq`; the model picks the closest level,
    # rejects a tie between imports, and rejects a name no closer level provides.
    PLACES = ["own", "ti1", "ti2", "to1", "to2"]
    LEVEL = {"own": 1, "ti1": 2, "ti2": 2, "to1": 3, "to2": 3}   # 3 = loaded but not imported: an error
    FILE = {"own": "main", "ti1": "ti1", "ti2": "ti2", "to1": "to1", "to2": "to2"}
    NUM = {"own": 1, "ti1": 2, "ti2": 3, "to1": 4, "to2": 5}

    def tdecl(kind, place):
        n = NUM[place]
        if kind == "fn":
            return "fn zq() -> i64 { return %d }\n" % n
        if kind == "const":
            return "const zq: i64 = %d\n" % n
        if kind == "struct":
            return "struct zq { a: [%d]u8 }\n" % n
        if kind == "enum":
            return "enum zq { A = %d }\n" % n
        if kind == "gstruct":
            return "struct zq[T] { a: [%d]u8 }\n" % n
        if kind == "gfn":
            return "fn zq[T](a: T) -> i64 { return %d }\n" % n
        raise Exception(kind)

    USE = {"fn": "zq()", "const": "zq", "struct": "sizeof(zq)", "enum": "zq.A", "gstruct": "sizeof(zq[i64])", "gfn": "zq(0)"}
    SAME = lambda a, b: True
    for kind in ["fn", "const", "struct", "enum", "gstruct", "gfn"]:
        for n in (1, 2):
            for subset in itertools.combinations(PLACES, n):
                files = {"io_shim.fsc": SHIM, "mid.fsc": "import to1\nimport to2\nfn mid_f() -> i64 { return 0 }\n"}
                for pl in PLACES:
                    files[FILE[pl] + ".fsc"] = ""
                files["main.fsc"] = "import io_shim\nimport ti1\nimport ti2\nimport mid\n"
                files["ti1.fsc"] = files["ti2.fsc"] = files["to1.fsc"] = files["to2.fsc"] = ""
                for pl in subset:
                    if pl == "own":
                        files["main.fsc"] += tdecl(kind, pl)
                    else:
                        files[FILE[pl] + ".fsc"] += tdecl(kind, pl)
                for pl in PLACES:
                    if pl != "own" and not files[FILE[pl] + ".fsc"]:
                        files[FILE[pl] + ".fsc"] = "const DUMMY_%s: i64 = 0\n" % pl
                # struct sizes: [n]u8 => n; sizeof(zq[i64]) = n (u8 array only); enum/const/fn: the number
                files["main.fsc"] += "fn main() -> i64 {\n    pr(%s)\n    return 0\n}\n" % USE[kind]
                case = "tier_%s_%s" % (kind, "_".join(subset))
                r = run(case, files)
                best = min(LEVEL[p] for p in subset)
                at_best = [p for p in subset if LEVEL[p] == best]
                if best == 3 and len(at_best) >= 2:
                    want = ("ERR", "'zq' is declared in more than one module, none of which this file imports")
                elif best == 3:
                    want = ("ERR", "'zq' is declared in module '%s', which this file does not import; add 'import %s'" % (FILE[at_best[0]], FILE[at_best[0]]))
                elif len(at_best) >= 2:
                    want = ("ERR", "ambiguous name 'zq': declared by more than one imported module")
                else:
                    want = NUM[at_best[0]]
                v = check("tier %s %s" % (kind, "+".join(subset)), r, want)
                rows.append("%-8s %-12s %s [%s]" % (kind, "+".join(subset), show(r), v))

    # A generic body is resolved where its template is written: lib.fsc's `uses_helper[T]` calls `helper`
    # (declared in lib_dep); main declares its own `helper` too, and imports lib. When lib does not import lib_dep
    # the template's name has no declaration lib can see, whatever main declares or imports.
    for variant, main_decl, lib_imports_dep, want in [
            ("main_has_helper_lib_imports_dep", True, True, 11),
            ("main_has_helper_lib_no_import", True, False, ("ERR", "'helper' is declared in more than one module, none of which this file imports")),
            ("main_no_helper_lib_imports_dep", False, True, 11),
            ("main_no_helper_lib_no_import", False, False, ("ERR", "'helper' is declared in module 'lib_dep', which this file does not import; add 'import lib_dep'"))]:
        files = {"io_shim.fsc": SHIM,
                 "lib_dep.fsc": "fn helper() -> i64 { return 11 }\n",
                 "lib.fsc": ("import lib_dep\n" if lib_imports_dep else "") +
                            "fn uses_helper[T](a: T) -> i64 { return helper() }\n"}
        main = "import io_shim\nimport lib\n"
        if not lib_imports_dep:
            main += "import lib_dep\n"   # loaded (main imports it), but not an import of lib
        if main_decl:
            main += "fn helper() -> i64 { return 22 }\n"
        main += "fn main() -> i64 {\n    pr(uses_helper(0))\n    return 0\n}\n"
        files["main.fsc"] = main
        r = run("generic_" + variant, files)
        v = check("generic " + variant, r, want)
        rows.append("%-8s %-40s %s [%s]" % ("generic", variant, show(r), v))
else:
    sys.exit("unknown mode " + MODE)

print("\n".join(rows))
for b in BAD:
    print(b, file=sys.stderr)
sys.exit(1 if BAD else 0)
