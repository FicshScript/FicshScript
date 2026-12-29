#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Profile-Guided Equivalence Modulo Inputs (EMI) Metamorphic Fuzzer (Pillar 2B).

Generates FicshScript programs with multiple executed & unexecuted branches,
profiles execution to identify dead vs live blocks, and applies rich
semantics-preserving metamorphic transformations:
  - Dead-block chaos (dead alloc/free, dead loops, dead match arms, dead defer, dead calls)
  - Live-block ConstI interleaving before branches/switches (hunting ConstI-skip bugs)
  - Opaque-true guard wrapping (`if opaque_one() != 0 { ... }`)
  - Attribute perturbation (@inline(always) <-> @inline(never) <-> @hot <-> @cold)
  - Top-level declaration reordering

Verifies bit-for-bit identical stdout across -O0, -O2, -O3, -Os, -Oz and
fast/strict/provenance memory modes.
"""

import argparse
import concurrent.futures
import os
import random
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_FICSHC = os.environ.get("FICSHC", os.path.join(ROOT, "build", "ficshc"))


def run_cmd(cmd, timeout=20):
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except subprocess.TimeoutExpired:
        return 124, "", "TIMEOUT"


class EmiGen:
    def __init__(self, seed: int):
        self.seed = seed
        self.rng = random.Random(seed * 6364136223846793005 + 1442695040888963407)

    def _dead_payload(self, mrng: random.Random, uid: int, indent: str) -> list:
        kind = mrng.choice(["heap", "loop", "match", "defer", "arith"])
        if kind == "heap":
            sz = mrng.choice([16, 32, 64, 128])
            return [
                f"{indent}let dp_{uid} = heap_alloc_zeroed({sz})",
                f"{indent}if dp_{uid} != null {{ dp_{uid}[0] = 7u8; dp_{uid}[{sz - 1}] = 9u8; heap_free(dp_{uid}) }}",
                f"{indent}chk = mix_chk(chk, {mrng.randint(1, 9999)}u64)",
            ]
        if kind == "loop":
            return [
                f"{indent}for di_{uid} in 0..{mrng.randint(2, 9)} rev {{",
                f"{indent}    acc = acc + di_{uid} * {mrng.randint(1, 7)}",
                f"{indent}}}",
            ]
        if kind == "match":
            return [
                f"{indent}match acc & 7 {{",
                f"{indent}    0 => {{ acc += 11 }}",
                f"{indent}    1 => {{ acc -= 13 }}",
                f"{indent}    2 => {{ acc ^= 29 }}",
                f"{indent}    3 => {{ acc += 37 }}",
                f"{indent}    4 => {{ acc -= 41 }}",
                f"{indent}    _ => {{ acc ^= 53 }}",
                f"{indent}}}",
            ]
        if kind == "defer":
            return [
                f"{indent}{{",
                f"{indent}    let dd_{uid} = heap_alloc_zeroed(32)",
                f"{indent}    if dd_{uid} != null {{ defer heap_free(dd_{uid}); dd_{uid}[0] = 3u8; acc += dd_{uid}[0] as i64 }}",
                f"{indent}}}",
            ]
        return [
            f"{indent}acc = (acc * {mrng.randint(3, 19)} + {mrng.randint(1, 99)}) ^ (acc >> 3)",
        ]

    def build_program(self, profile_hits=None, mut_seed: int = 0) -> str:
        """
        If profile_hits is None: emits profiling version that prints block hit bitmask + checksum.
        If profile_hits is a dict {blk_id: bool}: emits EMI-mutated version using live/dead info.
        """
        r = random.Random(self.seed * 1315423911 + 7)
        mr = random.Random(self.seed * 999983 + mut_seed * 31337 + 17)
        profiling = profile_hits is None and mut_seed == 0
        mutating = profile_hits is not None

        header = [
            f"// EMI program seed={self.seed} mut={mut_seed}",
            "import std.io",
            "import std.mem",
            "",
            "@inline(never)",
            "fn opaque_zero() -> i64 { return 0 }",
            "@inline(never)",
            "fn opaque_one() -> i64 { return 1 }",
            "@inline(always)",
            "fn mix_chk(h: u64, v: u64) -> u64 {",
            "    let x = (h ^ v) * 1099511628211u64",
            "    return x ^ (x >> 13u64)",
            "}",
        ]
        if profiling:
            header.append("var g_hits: u64 = 0u64")

        # Create 4 helper functions with mix of taken and untaken branches (total 16 profiled blocks)
        fn_blocks = []
        blk_counter = 0
        for fi in range(4):
            orig_attr = r.choice(["@inline(never)", "@inline(always)", ""])
            if mutating:
                attr = mr.choice(["@inline(never)", "@inline(always)", "@hot", "@cold", ""])
            else:
                attr = orig_attr
            fl = []
            if attr:
                fl.append(attr)
            fl.append(f"fn emi_fn_{fi}(x0: i64, y0: i64) -> i64 {{")
            fl.append("    var acc: i64 = x0")
            fl.append("    var b: i64 = y0")
            fl.append("    var chk: u64 = 14695981039346656037u64")

            for bi in range(4):
                bid = blk_counter
                blk_counter += 1
                # Deterministic branch condition (some always-false, some input-dependent)
                thresh = r.choice([-1000000, 0, 5, 50, 1000000])
                cond = f"((acc ^ b) > {thresh})"
                delta = r.randint(1, 50)

                if mutating:
                    # Live-block ConstI interleaving right before branch
                    if mr.random() < 0.6:
                        fl.append(f"    let ci_{bid} = {mr.randint(10, 500)}")
                        fl.append(f"    if opaque_zero() != 0 {{ acc += ci_{bid} }}")

                fl.append(f"    if {cond} {{")
                if profiling:
                    fl.append(f"        g_hits = g_hits | (1u64 << {bid}u64)")
                if mutating and not profile_hits.get(bid, True):
                    # Unexecuted block -> inject heavy dead chaos!
                    fl.extend(self._dead_payload(mr, bid * 10 + 1, "        "))
                    fl.extend(self._dead_payload(mr, bid * 10 + 2, "        "))
                elif mutating and mr.random() < 0.5:
                    fl.append("        if opaque_one() != 0 {")
                    fl.append(f"            acc = acc + {delta}")
                    fl.append("        }")
                else:
                    fl.append(f"        acc = acc + {delta}")
                fl.append("    } else {")
                else_bid = bid + 32
                if profiling:
                    fl.append(f"        g_hits = g_hits | (1u64 << {else_bid}u64)")
                if mutating and not profile_hits.get(else_bid, True):
                    fl.extend(self._dead_payload(mr, bid * 10 + 3, "        "))
                else:
                    fl.append(f"        b = b ^ {delta + 3}")
                fl.append("    }")
                fl.append("    chk = mix_chk(chk, (acc as u64) ^ (b as u64))")

            # Add a dense switch block so ConstI/jump-table EMI is stressed
            fl.extend([
                "    var sw_side: i64 = 0",
                "    match acc & 7 {",
                "        0 => { sw_side = 11 }",
                "        1 => { sw_side = 22 }",
                "        2 => { sw_side = 33 }",
                "        3 => { sw_side = 44 }",
                "        4 => { sw_side = 55 }",
                "        5 => { sw_side = 66 }",
                "        6 => { sw_side = 77 }",
                "        _ => { sw_side = 88 }",
                "    }",
                "    chk = mix_chk(chk, sw_side as u64)",
                "    return (chk & 2147483647u64) as i64",
                "}",
            ])
            fn_blocks.append("\n".join(fl))

        if mutating:
            mr.shuffle(fn_blocks)

        main_lines = [
            "fn main() -> i64 {",
            f"    var chk: u64 = {(self.seed * 2654435761) & 0xFFFFFFFF}u64",
            "    var acc: i64 = 7",
        ]
        for fi in range(4):
            main_lines.append(f"    let r{fi} = emi_fn_{fi}({self.seed + fi * 13}, {self.seed * 5 - fi * 3})")
            main_lines.append(f"    chk = mix_chk(chk, r{fi} as u64)")
            main_lines.append(f"    acc = acc ^ r{fi}")
        if mutating:
            main_lines.append("    if opaque_zero() != 0 {")
            main_lines.extend(self._dead_payload(mr, 999, "        "))
            main_lines.append("    }")
        if profiling:
            main_lines.extend([
                "    io_print_hex(g_hits)",
                '    io_print(" ")',
            ])
        main_lines.extend([
            "    io_print_hex(chk)",
            '    io_print("\\n")',
            "    return 0",
            "}",
        ])
        return "\n\n".join(["\n".join(header)] + fn_blocks + ["\n".join(main_lines)]) + "\n"


def run_one_seed(seed: int, args):
    work = tempfile.mkdtemp(prefix=f"ficsh_emi_{seed}_")
    passes = 0
    fails = []
    try:
        gen = EmiGen(seed)
        # 1. Profile run at -O0 to record exact executed blocks & reference checksum
        prof_src = os.path.join(work, "prof.fsc")
        prof_bin = os.path.join(work, "prof.bin")
        with open(prof_src, "w", encoding="utf-8") as f:
            f.write(gen.build_program(profile_hits=None, mut_seed=0))
        rc, _, err = run_cmd([args.ficshc, "-I", ROOT, "-O0", "--memory=fast", prof_src, "-o", prof_bin])
        if rc != 0:
            return 0, [f"FAIL [EMI-PROF-COMPILE] seed={seed}: {err[:220]}"]
        rc, out, err = run_cmd([prof_bin])
        if rc != 0:
            return 0, [f"FAIL [EMI-PROF-RUN] seed={seed}: rc={rc} {err[:200]}"]
        parts = out.strip().split()
        if len(parts) != 2:
            return 0, [f"FAIL [EMI-PROF-OUT] seed={seed}: unexpected '{out}'"]
        hit_mask = int(parts[0], 16)
        ref_chk = parts[1].lower()
        hits = {b: bool((hit_mask >> b) & 1) for b in range(64)}
        passes += 1

        # 2. Generate 2 distinct EMI variants and verify across opts x modes
        n_muts = 3 if args.nightly else 2
        configs = [
            ("-O0", "fast"),
            ("-O2", "fast"),
            ("-O3", "fast"),
            ("-Oz", "fast"),
            ("-O2", "verified"),
            ("-O2", "strict"),
            ("-O2", "provenance"),
        ]
        if args.nightly:
            configs.extend([("-O1", "fast"), ("-Os", "fast"), ("-O3", "strict"), ("-O2", "full")])

        for ms in range(1, n_muts + 1):
            esrc = os.path.join(work, f"emi_{ms}.fsc")
            with open(esrc, "w", encoding="utf-8") as f:
                f.write(gen.build_program(profile_hits=hits, mut_seed=ms))
            for opt, mode in configs:
                ebin = os.path.join(work, f"emi_{ms}_{opt}_{mode}")
                rc, _, err = run_cmd(
                    [args.ficshc, "-I", ROOT, opt, f"--memory={mode}", "--mem-warnings-as-errors", esrc, "-o", ebin]
                )
                if rc != 0:
                    fails.append(f"FAIL [EMI-COMPILE] seed={seed} mut={ms} {opt} {mode}: {err[:220]}")
                    continue
                rc, eout, err = run_cmd([ebin])
                if os.path.exists(ebin):
                    os.remove(ebin)
                if rc != 0 or eout.strip().lower() != ref_chk:
                    fails.append(
                        f"FAIL [EMI-DIFF] seed={seed} mut={ms} {opt} {mode}: rc={rc} got='{eout.strip()}' != ref='{ref_chk}' {err[:140]}"
                    )
                else:
                    passes += 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return passes, fails


def main() -> int:
    ap = argparse.ArgumentParser(description="Profile-Guided EMI Metamorphic Fuzzer")
    ap.add_argument("--ficshc", default=DEFAULT_FICSHC)
    ap.add_argument("--seeds", type=int, default=12)
    ap.add_argument("--seed-offset", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=max(1, os.cpu_count() or 4))
    ap.add_argument("--nightly", action="store_true")
    args = ap.parse_args()

    if not os.path.isfile(args.ficshc):
        print(f"error: ficshc not found at {args.ficshc}", file=sys.stderr)
        return 1

    total_pass = 0
    all_fails = []
    seeds = range(args.seed_offset + 1, args.seed_offset + args.seeds + 1)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as ex:
        futs = [ex.submit(run_one_seed, s, args) for s in seeds]
        for fut in concurrent.futures.as_completed(futs):
            p, fl = fut.result()
            total_pass += p
            for msg in fl:
                print(msg)
                all_fails.append(msg)

    print(f"=== Profile-Guided EMI Summary ({args.seeds} seeds): {total_pass} passed, {len(all_fails)} failed ===")
    return 1 if all_fails else 0


if __name__ == "__main__":
    sys.exit(main())
