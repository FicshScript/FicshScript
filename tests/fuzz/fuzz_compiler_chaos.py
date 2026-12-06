#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Self-Instrumented Compiler Crash, Strict-Trap, Hang & JSON Chaos Fuzzer (Pillar 5).

Builds `ficshc_strict` (--memory=strict -O2 --mem-warnings-as-errors) — and in
--nightly mode also `ficshc_prov` — and bombards the compiler with:
  1. 60+ updated 26.2 targeted compiler bombs (with explicit XFAIL tracking for
     confirmed live bugs so CI alerts XPASS the instant each bug is fixed).
  2. Parallel structure-aware + byte-level mutations seeded from tests/**/*.fsc
     and std/*.fsc across the full flag space (all 6 targets, CPU tiers, opt levels,
     memory modes, --shared, --check, --diagnostics=json, --dump-ir/asm/opt-report).
  3. Strict JSONL schema verification whenever --diagnostics=json is active.
  4. Stage-2 execution sanity check for mutated host programs that compile cleanly.

Oracle: ficshc_strict MUST exit cleanly with 0 or 1 within timeout (never 134 strict
trap, 136 SIGFPE, 139 SIGSEGV, 137 OOM, or 124 hang).
"""

import argparse
import concurrent.futures
import glob
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))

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

# Tuple: (name, flags, code, xfail_id)
# xfail_id == "" means MUST exit 0 or 1 cleanly today (no crash/trap/hang).
# xfail_id != "" tracks a confirmed live compiler crash/OOB/hang bug (alerts XPASS when fixed!).
TARGETED_PROBES = [
    # --- Confirmed live compiler crash/OOB/hang bombs (tracked via XFAIL) ---
    ("c01_import_pbuf_overflow_600", ["-O2"], "import " + ".".join(["abcd"] * 120) + "\nfn main() -> i64 { return 0 }\n", "C-01"),
    ("c02_offsetof_array_oob", ["-O2"], "fn main() -> i64 { return offsetof([999999]u8, missing) }\n", "C-02"),
    ("c04_infinite_gen_struct", ["-O2"], "struct Bad[T] { x: Bad[*T] }\nfn main() -> i64 { var b: Bad[i64]; return 0 }\n", "C-04"),
    ("c04_infinite_gen_fn", ["-O2"], "fn boom[T]() { boom[*T]() }\nfn main() -> i64 { boom[i64](); return 0 }\n", "C-04"),

    # --- Hardened 26.2 probes that MUST exit 0 or 1 cleanly under ficshc_strict ---
    ("align_huge_clean_fail", ["-O2"], "var g0: i64 = 1\n@align(4611686018427387904)\nvar g1: i64 = 2\nfn main() -> i64 { return g0 + g1 }\n", ""),
    ("const_fold_i64_min_div_m1", ["-O2"], "const A = (-9223372036854775807 - 1) / (-1)\nfn main() -> i64 { return A }\n", ""),
    ("ir_opt_i64_min_div_m1", ["-O2"], "fn f() -> i64 { let a: i64 = -9223372036854775807 - 1; let b: i64 = -1; return a / b }\nfn main() -> i64 { return f() }\n", ""),
    ("ir_opt_i64_min_rem_m1", ["-O2"], "fn f() -> i64 { let a: i64 = -9223372036854775807 - 1; let b: i64 = -1; return a % b }\nfn main() -> i64 { return f() }\n", ""),
    ("ir_opt_i32_min_div_m1", ["-O2"], "fn f() -> i64 { let a: i32 = -2147483648i32; let b: i32 = -1i32; return (a / b) as i64 }\nfn main() -> i64 { return f() }\n", ""),
    ("ir_opt_shift_64", ["-O2"], "fn f() -> i64 { let a: i64 = 1; let b: i64 = 64; return (a << b) + (a >> b) }\nfn main() -> i64 { return f() }\n", ""),
    ("ir_opt_shift_neg", ["-O2"], "fn f() -> i64 { let a: i64 = 1; let b: i64 = -3; return a << b }\nfn main() -> i64 { return f() }\n", ""),
    ("param_cast_def_idx_m1", ["-O2"], "fn f(a: u8, b: bool, p: *noalias i64) -> i64 { if b { return (a as i64) + p[0] }; return 0 }\nfn main() -> i64 { var x: i64 = 1; return f(3u8, true, &x) }\n", ""),
    ("param_bounds_def_idx_m1", ["-O2"], "fn f(i: u8, s: []i64) -> i64 { return s[i as i64] }\nfn main() -> i64 { var a: [4]i64; return f(1u8, a[0..4]) }\n", ""),
    ("gen_0_params_struct", ["-O2"], "struct S0[] { a: i64 }\nfn main() -> i64 { return 0 }\n", ""),
    ("gen_5_args_struct", ["-O2"], "struct S[A, B, C, D] { a: A }\nfn main() -> i64 { var x: S[i64, i64, i64, i64, i64]; return 0 }\n", ""),
    ("gen_9_param_struct", ["-O2"], "struct S9[A, B, C, D, E, F, G, H, I] { a: A }\nfn main() -> i64 { return 0 }\n", ""),
    ("gen_9_param_fn", ["-O2"], "fn f9[A, B, C, D, E, F, G, H, I](x: A) -> A { return x }\nfn main() -> i64 { return 0 }\n", ""),
    ("gen_9_args_call", ["-O2"], "fn g[A](x: A) -> A { return x }\nfn main() -> i64 { return g[i64, i64, i64, i64, i64, i64, i64, i64, i64](1) }\n", ""),
    ("gen_dup_params", ["-O2"], "struct D[T, T] { a: T }\nfn main() -> i64 { var d: D[i64, f64]; return 0 }\n", ""),
    ("deep_parens_200", ["-O2"], "fn main() -> i64 { return " + ("(" * 200) + "1" + (")" * 200) + " }\n", ""),
    ("deep_blocks_100", ["-O2"], "fn main() -> i64 { " + ("if true { " * 100) + "return 0" + (" }" * 100) + " return 1 }\n", ""),
    ("deep_ptr_types_100", ["-O2"], "fn main() -> i64 { var p: " + ("*" * 100) + "i64 = null; return (p != null) as i64 }\n", ""),
    ("deep_when_64", ["-O2"], ("when os == \"linux\" { " * 64) + "fn main() -> i64 { return 0 }" + (" }" * 64) + "\n", ""),
    ("bad_asm_raw_empty", ["-O2"], "fn main() -> i64 { asm { }; return 0 }\n", ""),
    ("bad_asm_raw_unclosed", ["-O2"], "fn main() -> i64 { asm { db 0x90 \n", ""),
    ("bad_asm_dw_on_x64", ["-O2"], "fn main() -> i64 { asm { dw 0xD503201F }; return 0 }\n", ""),
    ("bad_asm_db_on_arm64", ["-O2", "--target=aarch64-linux"], "fn main() -> i64 { asm { db 0x90 }; return 0 }\n", ""),
    ("bad_align_zero", ["-O2"], "@align(0)\nstruct Z { a: i64 }\nfn main() -> i64 { var z: Z; return 0 }\n", ""),
    ("bad_align_nonpow2", ["-O2"], "@align(3)\nstruct N { a: i64 }\nfn main() -> i64 { var n: N; return 0 }\n", ""),
    ("bad_inline_contract_param", ["-O2"], 'extern "libc.so.6" fn f(@writes(nope) p: *u8, n: i64)\nfn main() -> i64 { return 0 }\n', ""),
    ("bad_inline_contract_conflict", ["-O2"], 'extern "libc.so.6" fn r(@free p: *u8, n: i64) -> @realloc(p, n) *u8\nfn main() -> i64 { return 0 }\n', ""),
    ("too_many_param_contracts_35", ["-O2"], 'extern "libc.so.6" fn f(' + ", ".join(f"@nonnull p{i}: *u8" for i in range(35)) + ")\nfn main() -> i64 { return 0 }\n", ""),
    ("match_braced_on_struct", ["-O2"], "struct S { a: i64 }\nfn main() -> i64 { var s: S; match s { 0 => { return 1 } _ => { return 0 } }; return 0 }\n", ""),
    ("match_braced_on_float", ["-O2"], "fn main() -> i64 { var f: f64 = 1.0; match f { 1 => { return 1 } _ => { return 0 } }; return 0 }\n", ""),
    ("match_65_pats_arm", ["-O2"], "fn main() -> i64 { var x: i64 = 0; match x { " + ", ".join(str(i) for i in range(65)) + " => { return 1 } _ => { return 0 } }; return 0 }\n", ""),
    ("match_520_arms", ["-O2"], "fn main() -> i64 { var x: i64 = 519; match x { " + " ".join(f"{i} => {{ return {i % 2} }}" for i in range(520)) + " _ => { return 0 } }; return 0 }\n", ""),
    ("break_outside_loop", ["-O2"], "fn main() -> i64 { break; return 0 }\n", ""),
    ("continue_outside_loop", ["-O2"], "fn main() -> i64 { continue; return 0 }\n", ""),
    ("bad_offsetof_field", ["-O2"], "struct S { a: i64 }\nfn main() -> i64 { return offsetof(S, missing) }\n", ""),
    ("long_ident_4096", ["-O2"], "fn " + ("a" * 4096) + "() -> i64 { return 0 }\nfn main() -> i64 { return 0 }\n", ""),
    ("long_string_8192", ["-O2"], 'fn main() -> i64 { let s = "' + ("x" * 8192) + '"; return s[0] as i64 }\n', ""),
    ("float_many_zeros_exp", ["-O2"], "fn main() -> i64 { let x = 0." + ("0" * 5000) + "1e5001; return (x > 0.0) as i64 }\n", ""),
    ("float_malformed_exp", ["-O2"], "fn main() -> i64 { let x = 1e+; return (x > 0.0) as i64 }\n", ""),
    ("unterm_block_comment", ["-O2"], "fn main() -> i64 { return 0 } /* unterminated", ""),
    ("raw_nul_bytes", ["-O2"], "fn main() -> i64 {\x00\x00 return 0 }\n", ""),
    ("utf8_bom_json", ["--check", "--diagnostics=json"], "\xef\xbb\xbf fn main() -> i64 { return 0 }\n", ""),
    ("bad_atomic_all_orderings", ["-O2"], "fn main() -> i64 { var x: i64 = 0; var e: i64 = 0; let _ = @atomic_cas(&x, &e, 1, acq_rel, seq_cst); return 0 }\n", ""),
    ("dangling_attr_eof", ["-O2"], "fn main() -> i64 { return 0 }\n@export\n", ""),
    ("unclosed_when_untaken", ["-O2"], 'when os == "windows" { fn dead() { \nfn main() -> i64 { return 0 }\n', ""),
    ("nested_defer_chaos", ["-O2"], "fn f() {}\nfn main() -> i64 { defer { defer f() }; return 0 }\n", ""),
    ("bare_defer_semi", ["-O2"], "fn main() -> i64 { var x: i64 = 0; defer ; x += 1; return x }\n", ""),
    ("cyc_const", ["-O2"], "const A = B + 1\nconst B = A + 1\nfn main() -> i64 { return A }\n", ""),
    ("cyc_type", ["-O2"], "type A = B\ntype B = A\nfn main() -> i64 { var x: A; return 0 }\n", ""),
    ("cyc_struct", ["-O2"], "struct A { b: B }\nstruct B { a: A }\nfn main() -> i64 { var a: A; return 0 }\n", ""),
    ("json_escape_quotes_bs", ["--check", "--diagnostics=json"], 'fn main() -> i64 { let x = nope_"\\"\\\\; return 0 }\n', ""),
    ("json_ctrl_chars", ["--check", "--diagnostics=json"], 'fn main() -> i64 { let s = "a\x7fb"; return unknown_sym }\n', ""),
    ("syscall_8_args", ["-O2"], "fn main() -> i64 { return @syscall(1,2,3,4,5,6,7,8) }\n", ""),
    ("syscall_0_args", ["-O2"], "fn main() -> i64 { return @syscall() }\n", ""),
    ("atomic_bool_fetch", ["-O2"], "fn main() -> i64 { var b: bool = false; let _ = @atomic_fetch_add(&b, true, seq_cst); return 0 }\n", ""),
    ("for_by_zero", ["-O2"], "fn main() -> i64 { for i in 0..10 by 0 { }; return 0 }\n", ""),
    ("for_ref_range", ["-O2"], "fn main() -> i64 { for &i in 0..10 { }; return 0 }\n", ""),
    ("shared_win64_probe", ["-O2", "--target=x86_64-windows", "--shared"], "@export\nfn f(x: i64) -> i64 { return x + 1 }\n", ""),
]

TOKENS_26_2 = [
    "{", "}", "(", ")", "[", "]", "->", "=>", "..", ",", ";",
    "fn", "let", "var", "const", "struct", "union", "enum", "type",
    "if", "else", "while", "loop", "for", "in", "by", "rev", "break", "continue",
    "return", "defer", "match", "when", "asm", "extern", "import", "noalias",
    "null", "true", "false", "as", "sizeof", "alignof", "offsetof",
    "*u8", "*const u8", "*void", "*const void", "[]i64", "fn(i64) -> i64", "extern fn()",
    "i8", "u8", "i16", "u16", "i32", "u32", "i64", "u64", "f32", "f64",
    "f32x4", "f64x2", "i32x4", "u8x16", "f32x8",
    "0", "-1", "255u8", "-128i8", "-9223372036854775808i64", "18446744073709551615u64", "1e+",
    "@alloc", "@free", "@consume", "@realloc", "@nonnull", "@reads(n)", "@writes(n)",
    "@acquire(\"mutex\")", "@release(\"mutex\")", "@export", "@packed", "@align(64)",
    "@hot", "@cold", "@no_bounds_check", "@allow(mem_all)",
    "@atomic_load", "@atomic_store", "@atomic_cas", "@atomic_fetch_add", "@atomic_fence",
    "relaxed", "acquire", "release", "acq_rel", "seq_cst",
    "@rdtsc()", "@bswap64(0u64)", "@popcnt(0u64)", "@sqrt(1.0)", "@syscall(39)",
]

FLAG_POOL = [
    ["-O0"], ["-O1"], ["-O2"], ["-O3"], ["-Os"], ["-Oz"],
    ["-O2", "--memory=off"], ["-O2", "--memory=strict"], ["-O2", "--memory=provenance"],
    ["-O2", "--memory=tsan"], ["-O2", "--memory=full"],
    ["-O2", "--single-threaded"], ["-O3", "--fast-math"],
    ["-O2", "--mem-warnings-as-errors"], ["-O2", "--mem-strict-static"],
    ["-O2", "--no-proof-elision"], ["-O2", "-Wmem-unchecked-alloc"],
    ["--check"], ["--check", "--diagnostics=json"], ["-O2", "--diagnostics=json"],
    ["-O2", "--dump-ir=all"], ["-O2", "--dump-asm"], ["-O2", "--opt-report"],
    ["-O2", "--shared"],
    ["-O2", "--cpu=x86-64-v2"], ["-O2", "--cpu=x86-64-v3"],
    ["-O2", "--target=aarch64-linux"], ["-O2", "--target=aarch64-linux", "--cpu=lse"],
    ["-O2", "--target=aarch64-android", "-Oz"], ["-O2", "--target=aarch64-android", "--shared"],
    ["-O2", "--target=x86_64-windows"],
    ["-O2", "--target=aarch64-macos", "--cpu=apple-m1"],
    ["-O2", "--target=x86_64-macos", "--shared"],
]


def mutate_text(rng: random.Random, txt: str, corpus: list) -> str:
    mode = rng.randint(0, 6)
    if mode == 0 and len(txt) > 8:
        cut = rng.randint(1, len(txt) - 1)
        return txt[:cut]
    elif mode == 1:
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
        toks = txt.split()
        if not toks:
            return txt
        for _ in range(rng.randint(1, 10)):
            pos = rng.randint(0, len(toks))
            toks.insert(pos, rng.choice(TOKENS_26_2))
        return " ".join(toks) + "\n"
    elif mode == 3 and len(txt) > 4:
        b = bytearray(txt.encode("utf-8", errors="ignore"))
        for _ in range(rng.randint(1, 8)):
            idx = rng.randint(0, len(b) - 1)
            b[idx] = rng.randint(0, 255)
        return b.decode("latin1")
    elif mode == 4:
        # Cross-file splice
        other = rng.choice(corpus)
        m1 = len(txt) // 2
        m2 = len(other) // 2
        return txt[:m1] + "\n" + other[m2:]
    elif mode == 5:
        # Delimiter / nesting stress
        d = rng.choice(["(", "[", "{"])
        c = {"(": ")", "[": "]", "{": "}"}[d]
        pos = rng.randint(0, len(txt))
        k = rng.randint(5, 40)
        return txt[:pos] + (d * k) + " 0 " + (c * k) + txt[pos:]
    else:
        mid = len(txt) // 2
        return txt[mid:] + "\n" + txt[:mid]


def check_json_lines(stdout_txt: str):
    for i, ln in enumerate(stdout_txt.splitlines(), 1):
        if not ln.strip():
            continue
        try:
            obj = json.loads(ln)
        except Exception as e:
            return f"invalid JSON line {i}: {e}: {ln[:120]}"
        if not isinstance(obj, dict) or "severity" not in obj or "message" not in obj:
            return f"missing required JSON fields on line {i}: {ln[:120]}"
    return ""


def build_hardened_compiler(host_ficshc: str, mode: str, out_path: str):
    cmd = [host_ficshc, "-O2", f"--memory={mode}", "--mem-warnings-as-errors"] + [os.path.join(ROOT, s) for s in COMPILER_SRCS] + ["-o", out_path]
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=90)
    return p.returncode == 0, (p.stderr + p.stdout)[:400]


def run_probe(compiler: str, work: str, name: str, flags: list, code: str, xfail: str):
    src = os.path.join(work, f"probe_{name}.fsc")
    outb = os.path.join(work, f"probe_{name}.out")
    with open(src, "wb") as f:
        f.write(code.encode("latin1"))
    cmd = [compiler, "-I", ROOT] + flags + [src]
    if "--check" not in flags:
        cmd.extend(["-o", outb])
    try:
        rp = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=6)
        ok = rp.returncode in (0, 1)
        detail = f"rc={rp.returncode} stderr={rp.stderr.decode('utf-8', 'replace').strip()[:200]}"
        if ok and "--diagnostics=json" in flags:
            jerr = check_json_lines(rp.stdout.decode("utf-8", "replace"))
            if jerr:
                ok = False
                detail = jerr
    except subprocess.TimeoutExpired:
        ok = False
        detail = "TIMEOUT (>6s hang)"
    finally:
        if os.path.exists(outb):
            os.remove(outb)

    if xfail:
        if ok:
            return ("XPASS", name, xfail, "known crash/OOB/hang bug now exits cleanly! Remove XFAIL.")
        return ("XFAIL", name, xfail, detail)
    return ("PASS" if ok else "FAIL", name, "", detail)


def run_mut_batch(compiler: str, corpus: list, indices: list, base_seed: int, work_root: str, check_exec: bool):
    work = tempfile.mkdtemp(prefix="mutb_", dir=work_root)
    passes = 0
    fails = []
    try:
        for i in indices:
            rng = random.Random(base_seed + i * 7919)
            base = rng.choice(corpus)
            mut = mutate_text(rng, base, corpus)
            flags = rng.choice(FLAG_POOL)
            src = os.path.join(work, f"m_{i}.fsc")
            outb = os.path.join(work, f"m_{i}.out")
            with open(src, "wb") as f:
                f.write(mut.encode("latin1", errors="ignore"))
            cmd = [compiler, "-I", ROOT] + flags + [src]
            if "--check" not in flags:
                cmd.extend(["-o", outb])
            try:
                rp = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=6)
                if rp.returncode not in (0, 1):
                    fails.append(f"FAIL [CRASH-MUT #{i} flags={' '.join(flags)}]: rc={rp.returncode} | {rp.stderr.decode('utf-8', 'replace').strip()[:220]}")
                    continue
                if "--diagnostics=json" in flags:
                    jerr = check_json_lines(rp.stdout.decode("utf-8", "replace"))
                    if jerr:
                        fails.append(f"FAIL [JSON-MUT #{i} flags={' '.join(flags)}]: {jerr}")
                        continue
                # Stage-2 execution check for host Linux executables that compile cleanly
                is_host_exe = (
                    check_exec
                    and rp.returncode == 0
                    and "--check" not in flags
                    and "--shared" not in flags
                    and not any(f.startswith("--target=") for f in flags)
                    and not any(f.startswith("--cpu=x86-64-v") for f in flags)
                    and os.path.isfile(outb)
                )
                if is_host_exe:
                    try:
                        er = subprocess.run([outb], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5)
                        # Mutated valid programs may hit intentional traps (134) or SIGFPE (136) on div/0,
                        # but must NEVER emit illegal instructions (SIGILL = 132).
                        if er.returncode == 132:
                            fails.append(f"FAIL [SIGILL-MUT #{i} flags={' '.join(flags)}]: compiled binary raised SIGILL")
                            continue
                    except subprocess.TimeoutExpired:
                        pass
                passes += 1
            except subprocess.TimeoutExpired:
                fails.append(f"FAIL [HANG-MUT #{i} flags={' '.join(flags)}]: TIMEOUT (>6s)")
            finally:
                if os.path.exists(outb):
                    os.remove(outb)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return passes, fails


def main() -> int:
    ap = argparse.ArgumentParser(description="Hardened ficshc_strict/prov Crash & JSON Chaos Fuzzer")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("--strict-ficshc", default="", help="Pre-built ficshc_strict binary to reuse")
    ap.add_argument("--mutations", type=int, default=300)
    ap.add_argument("--seed", type=int, default=20261205)
    ap.add_argument("--jobs", type=int, default=max(1, os.cpu_count() or 4))
    ap.add_argument("--nightly", action="store_true", help="Also verify targeted probes under ficshc_prov")
    args = ap.parse_args()

    if not os.path.isfile(args.ficshc):
        print(f"error: ficshc not found at {args.ficshc}", file=sys.stderr)
        return 1

    work = tempfile.mkdtemp(prefix="ficsh_chaos_")
    try:
        if args.strict_ficshc and os.path.isfile(args.strict_ficshc):
            strict_bin = args.strict_ficshc
        else:
            strict_bin = os.path.join(work, "ficshc_strict")
            ok, err = build_hardened_compiler(args.ficshc, "strict", strict_bin)
            if not ok:
                print(f"FAIL [BUILD ficshc_strict]: {err}", file=sys.stderr)
                return 1

        compilers = [("strict", strict_bin)]
        if args.nightly:
            prov_bin = os.path.join(work, "ficshc_prov")
            ok, err = build_hardened_compiler(args.ficshc, "provenance", prov_bin)
            if not ok:
                print(f"FAIL [BUILD ficshc_prov]: {err}", file=sys.stderr)
                return 1
            compilers.append(("provenance", prov_bin))

        counts = {"PASS": 0, "FAIL": 0, "XFAIL": 0, "XPASS": 0}
        # 1. Targeted probes across hardened compiler build(s)
        for cname, cbin in compilers:
            pwork = tempfile.mkdtemp(prefix=f"probes_{cname}_", dir=work)
            with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as ex:
                futs = [
                    ex.submit(run_probe, cbin, pwork, name, flags, code, xfail)
                    for name, flags, code, xfail in TARGETED_PROBES
                ]
                for fut in concurrent.futures.as_completed(futs):
                    st, name, xid, det = fut.result()
                    counts[st] += 1
                    if st in ("FAIL", "XPASS"):
                        print(f"{st} [{cname}-probe {name} {xid}]: {det}")

        # 2. Seed corpus from tests/**/*.fsc and std/*.fsc
        corpus = []
        for pat in (os.path.join(ROOT, "tests", "*.fsc"), os.path.join(ROOT, "tests", "*", "*.fsc"), os.path.join(ROOT, "std", "*.fsc")):
            for fpath in sorted(glob.glob(pat)):
                if os.path.isfile(fpath) and 32 < os.path.getsize(fpath) < 25000:
                    try:
                        with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                            corpus.append(f.read())
                    except OSError:
                        pass

        # 3. Parallel mutation batches against ficshc_strict
        n_workers = min(args.jobs, max(1, args.mutations))
        buckets = [list(range(w, args.mutations, n_workers)) for w in range(n_workers)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=n_workers) as ex:
            futs = [ex.submit(run_mut_batch, strict_bin, corpus, b, args.seed, work, True) for b in buckets if b]
            for fut in concurrent.futures.as_completed(futs):
                p, fl = fut.result()
                counts["PASS"] += p
                for msg in fl:
                    print(msg)
                    counts["FAIL"] += 1

        print(
            f"=== ficshc_strict Chaos Fuzz Summary: {counts['PASS']} PASS, "
            f"{counts['FAIL']} FAIL, {counts['XPASS']} XPASS, {counts['XFAIL']} XFAIL ==="
        )
        return 1 if (counts["FAIL"] > 0 or counts["XPASS"] > 0) else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
