#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Self-Instrumented Compiler Crash & Trap Fuzzer (Suite 3B)

Compiles `ficshc_strict` (--memory=strict -O2) and feeds:
  1. Targeted edge-case compiler probes (INT64_MIN / -1 const fold, >4 generic args,
     1<<64 const shifts, deep paren/block nesting, malformed asm/attrs, float %, etc.)
  2. Random token/byte mutations seeded from tests/*.fsc across random flags & targets

Oracle: ficshc_strict MUST exit cleanly with 0 or 1 (never 134 strict trap, 136 SIGFPE,
139 SIGSEGV, or 124 timeout/hang).
"""

import argparse
import glob
import os
import random
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
HOST_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))

COMPILER_SRCS = [
    "compiler/common.fsc",
    "compiler/host_linux.fsc",
    "compiler/host_cpu_x64.fsc",
    "compiler/types.fsc",
    "compiler/lexer.fsc",
    "compiler/ir.fsc",
    "compiler/frontend_decl.fsc",
    "compiler/frontend_expr.fsc",
    "compiler/mem_audit.fsc",
    "compiler/mem_rt.fsc",
    "compiler/ir_opt.fsc",
    "compiler/ra_core.fsc",
    "compiler/enc_x64.fsc",
    "compiler/backend_x64.fsc",
    "compiler/enc_arm64.fsc",
    "compiler/backend_arm64.fsc",
    "compiler/emit_elf64.fsc",
    "compiler/emit_pe64.fsc",
    "compiler/sha256.fsc",
    "compiler/emit_macho64.fsc",
    "compiler/main.fsc",
]

TARGETED_PROBES = [
    ("const_fold_int64_min_div_m1", ["-O2"], "const A = ((-9223372036854775807) - 1) / (-1)\nfn main() -> i64 { return A }\n"),
    ("ir_opt_int64_min_div_m1", ["-O2"], "fn f() -> i64 { let a: i64 = (-9223372036854775807) - 1; let b: i64 = -1; return a / b }\nfn main() -> i64 { return f() }\n"),
    ("ir_opt_int64_min_rem_m1", ["-O2"], "fn f() -> i64 { let a: i64 = (-9223372036854775807) - 1; let b: i64 = -1; return a % b }\nfn main() -> i64 { return f() }\n"),
    ("ir_opt_shift_64", ["-O2"], "fn f() -> i64 { let a: i64 = 1; let b: i64 = 64; return (a << b) + (a >> b) }\nfn main() -> i64 { return f() }\n"),
    ("ir_opt_shift_neg", ["-O2"], "fn f() -> i64 { let a: i64 = 1; let b: i64 = -3; return a << b }\nfn main() -> i64 { return f() }\n"),
    ("generic_5_args_struct", ["-O2"], "struct S[A, B, C, D] { a: A }\nfn main() -> i64 { var x: S[i64, i64, i64, i64, i64]; return 0 }\n"),
    ("generic_8_args_fn", ["-O2"], "fn g[A](x: A) -> A { return x }\nfn main() -> i64 { return g[i64, i64, i64, i64, i64, i64, i64, i64](1) }\n"),
    ("generic_9_param_struct_decl", ["-O2"], "struct S9[A, B, C, D, E, F, G, H, I] { a: A }\nfn main() -> i64 { return 0 }\n"),
    ("generic_9_param_fn_decl", ["-O2"], "fn f9[A, B, C, D, E, F, G, H, I](x: A) -> A { return x }\nfn main() -> i64 { return 0 }\n"),
    ("generic_9_args_call", ["-O2"], "fn g[A](x: A) -> A { return x }\nfn main() -> i64 { return g[i64, i64, i64, i64, i64, i64, i64, i64, i64](1) }\n"),
    ("generic_mod_5_args", ["-O2"], "import std.collections\nfn main() -> i64 { var v: std.collections.Vec[i64, i64, i64, i64, i64]; return 0 }\n"),
    ("deep_parens_200", ["-O2"], "fn main() -> i64 { return " + ("(" * 200) + "1" + (")" * 200) + " }\n"),
    ("deep_blocks_100", ["-O2"], "fn main() -> i64 { " + ("if true { " * 100) + "return 0" + (" }" * 100) + " return 1 }\n"),
    ("bad_asm_syntax", ["-O2"], 'fn main() -> i64 { asm { "bogus_mnemonic" : "=r"(x) }; return 0 }\n'),
    ("bad_asm_unclosed", ["-O2"], 'fn main() -> i64 { asm { "nop" \n'),
    ("bad_align_zero", ["-O2"], "@align(0)\nstruct Z { a: i64 }\nfn main() -> i64 { var z: Z; return 0 }\n"),
    ("bad_align_nonpow2", ["-O2"], "@align(3)\nstruct N { a: i64 }\nfn main() -> i64 { var n: N; return 0 }\n"),
    ("bad_alloc_neg_idx", ["-O2"], '@free(-1)\nextern "libc.so.6" fn free(p: *u8)\nfn main() -> i64 { return 0 }\n'),
    ("bad_alloc_oob_idx", ["-O2"], '@free(99)\nextern "libc.so.6" fn free(p: *u8)\nfn main() -> i64 { return 0 }\n'),
    ("match_on_struct", ["-O2"], "struct S { a: i64 }\nfn main() -> i64 { var s: S; match s { 0 => return 1 _ => return 0 } }\n"),
    ("match_on_float", ["-O2"], "fn main() -> i64 { var f: f64 = 1.0; match f { 1 => return 1 _ => return 0 } }\n"),
    ("break_outside_loop", ["-O2"], "fn main() -> i64 { break; return 0 }\n"),
    ("continue_outside_loop", ["-O2"], "fn main() -> i64 { continue; return 0 }\n"),
    ("bad_offsetof_field", ["-O2"], "struct S { a: i64 }\nfn main() -> i64 { return offsetof(S, missing) }\n"),
    ("long_ident_4096", ["-O2"], "fn " + ("a" * 4096) + "() -> i64 { return 0 }\nfn main() -> i64 { return 0 }\n"),
    ("long_string_8192", ["-O2"], 'fn main() -> i64 { let s = "' + ("x" * 8192) + '"; return s[0] as i64 }\n'),
]


def mutate_text(rng: random.Random, txt: str) -> str:
    mode = rng.randint(0, 4)
    if mode == 0 and len(txt) > 8:
        # Random truncation
        cut = rng.randint(1, len(txt) - 1)
        return txt[:cut]
    elif mode == 1:
        # Token/line deletion & duplication
        lines = txt.splitlines()
        if not lines:
            return txt
        out = []
        for ln in lines:
            r = rng.random()
            if r < 0.15:
                continue
            out.append(ln)
            if r > 0.88:
                out.append(ln)
        return "\n".join(out) + "\n"
    elif mode == 2:
        # Random keyword / symbol injection
        toks = txt.split()
        if not toks:
            return txt
        inject = ["{", "}", "(", ")", "[", "]", "->", "=>", "as", "fn", "struct", "match", "defer", "null", "0", "-1", "*u8", "@alloc", "@free(99)"]
        for _ in range(rng.randint(1, 8)):
            pos = rng.randint(0, len(toks))
            toks.insert(pos, rng.choice(inject))
        return " ".join(toks) + "\n"
    elif mode == 3 and len(txt) > 4:
        # Byte/char corruption
        b = bytearray(txt.encode("utf-8", errors="ignore"))
        for _ in range(rng.randint(1, 6)):
            idx = rng.randint(0, len(b) - 1)
            b[idx] = rng.randint(1, 126)
        return b.decode("utf-8", errors="ignore")
    else:
        # Splice two snippets
        mid = len(txt) // 2
        return txt[mid:] + "\n" + txt[:mid]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mutations", type=int, default=200)
    args = ap.parse_args()

    if not os.path.isfile(HOST_FICSHC):
        print(f"error: host ficshc not found at {HOST_FICSHC}", file=sys.stderr)
        return 1

    work = tempfile.mkdtemp(prefix="ficsh_crashfuzz_")
    strict_bin = os.path.join(work, "ficshc_strict")

    try:
        cmd = [HOST_FICSHC, "-O2", "--memory=strict", "--mem-warnings-as-errors"] + [os.path.join(ROOT, s) for s in COMPILER_SRCS] + ["-o", strict_bin]
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=60)
        if p.returncode != 0:
            print(f"FAIL [BUILD ficshc_strict]: rc={p.returncode}\n{p.stderr[:400]}")
            return 1

        passes = 0
        fails = 0

        # 1. Targeted probes
        for name, flags, code in TARGETED_PROBES:
            src = os.path.join(work, f"probe_{name}.fsc")
            outb = os.path.join(work, "probe.out")
            with open(src, "w", encoding="utf-8") as f:
                f.write(code)
            try:
                rp = subprocess.run([strict_bin, "-I", ROOT] + flags + [src, "-o", outb],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5)
                if rp.returncode in (0, 1):
                    passes += 1
                else:
                    fails += 1
                    print(f"FAIL [CRASH-PROBE {name}]: abnormal exit rc={rp.returncode} | {rp.stderr.strip()[:250]}")
            except subprocess.TimeoutExpired:
                fails += 1
                print(f"FAIL [CRASH-PROBE {name}]: TIMEOUT (>5s hang)")

        # 2. Seed corpus for random mutation fuzzing
        corpus = []
        for fpath in sorted(glob.glob(os.path.join(ROOT, "tests", "*.fsc"))):
            if os.path.getsize(fpath) < 20000:
                with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                    corpus.append(f.read())

        rng = random.Random(20261204)
        flag_pool = [
            ["-O0"], ["-O2"], ["-O3"], ["-Oz"],
            ["-O2", "--memory=strict"], ["-O2", "--memory=provenance"], ["-O2", "--memory=tsan"],
            ["-O2", "--target=aarch64-linux"], ["-O2", "--target=x86_64-windows"], ["-O2", "--target=aarch64-macos"],
        ]

        for i in range(args.mutations):
            base = rng.choice(corpus)
            mut = mutate_text(rng, base)
            flags = rng.choice(flag_pool)
            src = os.path.join(work, "mut.fsc")
            outb = os.path.join(work, "mut.out")
            with open(src, "w", encoding="utf-8") as f:
                f.write(mut)
            try:
                rp = subprocess.run([strict_bin, "-I", ROOT] + flags + [src, "-o", outb],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5)
                if rp.returncode in (0, 1):
                    passes += 1
                else:
                    fails += 1
                    saved = os.path.join("/tmp", f"ficsh_crash_repro_{i}.fsc")
                    shutil.copy2(src, saved)
                    print(f"FAIL [CRASH-MUT #{i} flags={' '.join(flags)}]: rc={rp.returncode} saved={saved} | {rp.stderr.strip()[:250]}")
            except subprocess.TimeoutExpired:
                fails += 1
                saved = os.path.join("/tmp", f"ficsh_hang_repro_{i}.fsc")
                shutil.copy2(src, saved)
                print(f"FAIL [HANG-MUT #{i} flags={' '.join(flags)}]: TIMEOUT saved={saved}")

        print(f"=== ficshc_strict Crash/Trap Fuzz Summary: {passes} passed, {fails} failed ===")
        return 1 if fails > 0 else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
