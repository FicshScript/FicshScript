#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""FicshScript Extended Toolchain, Scaling, Size Frontier, TSan, Ablation & Startup Benchmark Suite."""

import argparse
import json
import math
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITE_DIR = ROOT / "benchmarks" / "suite"

COMPILER_SRCS_X64_LINUX = ["compiler/ficshc.fsc"]
INACTIVE_HOST_SHIMS = {"os_linux_arm64.fsc", "os_win64.fsc", "os_macos.fsc", "cpu_arm64.fsc"}


def detect_sysinfo():
    cpu = "unknown"
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    except Exception:
        pass
    phys = []
    seen = set()
    try:
        out = subprocess.check_output(["lscpu", "-p=CPU,CORE"], text=True)
        for line in out.splitlines():
            if line.startswith("#") or not line.strip():
                continue
            c, core = line.strip().split(",")[:2]
            if core not in seen:
                seen.add(core)
                phys.append(c)
    except Exception:
        phys = ["0"]
    gov = "unknown"
    try:
        gov = Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor").read_text().strip()
    except Exception:
        pass
    return {
        "cpu": cpu,
        "physical_cores": len(phys),
        "logical_cpus": os.cpu_count() or 1,
        "pin_single": phys[0] if phys else "0",
        "pin_mt": ",".join(phys) if phys else "0",
        "governor": gov,
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
    }


def gmean(vals):
    vals = [v for v in vals if v is not None and v > 0]
    if not vals:
        return None
    return math.exp(sum(math.log(v) for v in vals) / len(vals))


def time_cmd(cmd, cwd=None, reps=3, env=None, capture_stderr=False):
    full_env = os.environ.copy()
    if env:
        full_env.update(env)
    times = []
    last_stderr = ""
    for _ in range(reps):
        t0 = time.perf_counter_ns()
        p = subprocess.run(cmd, cwd=cwd or str(ROOT), env=full_env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        t1 = time.perf_counter_ns()
        if p.returncode != 0:
            return None, f"rc={p.returncode}: {(p.stderr or p.stdout).strip()[:300]}"
        times.append((t1 - t0) / 1e6)
        if capture_stderr:
            last_stderr = p.stderr
    return {
        "median_ms": round(statistics.median(times), 3),
        "min_ms": round(min(times), 3),
        "max_ms": round(max(times), 3),
        "samples_ms": [round(x, 3) for x in times],
        "stderr": last_stderr if capture_stderr else "",
    }, None


def ensure_fsprof(ficshc: str, workdir: Path):
    fsprof_bin = workdir / "fsprof"
    fsprof_src = ROOT / "benchmarks" / "fsprof.fsc"
    if fsprof_src.is_file():
        p = subprocess.run(
            [ficshc, "-O2", "--memory=off", str(fsprof_src), "-o", str(fsprof_bin)],
            cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        if p.returncode == 0 and fsprof_bin.is_file():
            return str(fsprof_bin)
    return None


def run_wl_binary(bin_path: Path, pin: str, trials: int = 3, fsprof_path: str = None, timeout_s: int = 120):
    has_taskset = shutil.which("taskset") is not None
    inner = [fsprof_path, str(bin_path)] if fsprof_path else [str(bin_path)]
    cmd = (["taskset", "-c", pin] + inner) if has_taskset else inner

    def one():
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            _, status, ru = os.wait4(p.pid, 0)
        except Exception as exc:
            p.kill()
            return None, str(exc)
        out = p.stdout.read().decode("utf-8", errors="replace")
        err = p.stderr.read().decode("utf-8", errors="replace")
        p.stdout.close()
        p.stderr.close()
        if os.WIFSIGNALED(status):
            return None, f"signal {os.WTERMSIG(status)}: {err.strip()[:200]}"
        rc = os.WEXITSTATUS(status)
        if rc != 0:
            return None, f"rc={rc}: {(err or out).strip()[:200]}"
        kv = {m.group(1): m.group(2) for m in re.finditer(r"([a-zA-Z0-9_]+)=([^\s]+)", out)}
        if "time_ms" not in kv or "checksum" not in kv:
            return None, f"bad output: {out.strip()[:200]}"
        rss_kb = int(kv["rss_kb"]) if "rss_kb" in kv else int(ru.ru_maxrss)
        return {
            "time_ms": float(kv["time_ms"]),
            "checksum": int(kv["checksum"]),
            "rss_kb": rss_kb,
        }, None

    # Warmup
    w, err = one()
    if err:
        return None, err
    ts, rsss = [], []
    for _ in range(trials):
        r, err = one()
        if err:
            return None, err
        ts.append(r["time_ms"])
        rsss.append(r["rss_kb"])
    return {
        "median_ms": round(statistics.median(ts), 3),
        "min_ms": round(min(ts), 3),
        "max_ms": round(max(ts), 3),
        "median_rss_kb": int(statistics.median(rsss)),
        "checksum": w["checksum"],
    }, None


# ---------------------------------------------------------------------------
# 1. Self-Hosting Compiler Throughput (Modular compiler/**/*.fsc via ficshc.fsc)
# ---------------------------------------------------------------------------
def bench_self_host(ficshc: str, workdir: Path, reps: int):
    srcs = [str(ROOT / s) for s in COMPILER_SRCS_X64_LINUX]
    active_files = sorted(
        p for p in (ROOT / "compiler").rglob("*.fsc")
        if p.name not in INACTIVE_HOST_SHIMS
    )
    total_loc = sum(len(p.read_text().splitlines()) for p in active_files)
    total_bytes = sum(p.stat().st_size for p in active_files)
    print(f"\n=== [1] Self-Hosting Compiler Throughput ({len(active_files)} compiler/**/*.fsc files) ===", flush=True)
    print(f"  Compiler corpus: {len(active_files)} files, {total_loc:,} LOC, {total_bytes / 1024:.1f} KB", flush=True)

    configs = [
        ("check", ["--check"]),
        ("O0_fast", ["-O0", "--memory=fast"]),
        ("O1_fast", ["-O1", "--memory=fast"]),
        ("O2_off", ["-O2", "--memory=off"]),
        ("O2_fast", ["-O2", "--memory=fast"]),
        ("O2_verified", ["-O2", "--memory=verified"]),
        ("O2_strict", ["-O2", "--memory=strict"]),
        ("O2_prov", ["-O2", "--memory=provenance"]),
        ("O3_fast", ["-O3", "--memory=fast"]),
        ("Os_fast", ["-Os", "--memory=fast"]),
        ("Oz_fast", ["-Oz", "--memory=fast"]),
    ]

    rows = []
    pass_reports = {}
    out_dir = workdir / "self_host"
    out_dir.mkdir(parents=True, exist_ok=True)

    for cid, flags in configs:
        out_bin = out_dir / f"ficshc_{cid}"
        if "--check" in flags:
            cmd = [ficshc] + flags + srcs
        else:
            cmd = [ficshc] + flags + srcs + ["-o", str(out_bin)]
        res, err = time_cmd(cmd, reps=reps)
        if err:
            print(f"  [FAIL] {cid:12s}: {err}", flush=True)
            rows.append({"id": cid, "flags": " ".join(flags), "error": err})
            continue
        loc_per_s = int(total_loc / (res["median_ms"] / 1000.0))
        bin_bytes = out_bin.stat().st_size if ("--check" not in flags and out_bin.exists()) else 0
        print(f"  {cid:12s} | {res['median_ms']:7.1f} ms | {loc_per_s:9,d} LOC/s | bin={bin_bytes / 1024:7.1f} KB", flush=True)
        rows.append({
            "id": cid,
            "flags": " ".join(flags),
            "median_ms": res["median_ms"],
            "min_ms": res["min_ms"],
            "max_ms": res["max_ms"],
            "loc_per_sec": loc_per_s,
            "binary_bytes": bin_bytes,
        })

    # Capture --time-passes breakdown for O2_fast and O2_strict
    for cid, mem in [("O2_fast", "fast"), ("O2_strict", "strict")]:
        out_bin = out_dir / f"ficshc_{cid}_tp"
        res, err = time_cmd([ficshc, "-O2", f"--memory={mem}", "--time-passes"] + srcs + ["-o", str(out_bin)],
                            reps=1, capture_stderr=True)
        if not err and res:
            pass_reports[cid] = res["stderr"].strip()

    return {
        "files": len(active_files),
        "total_loc": total_loc,
        "total_bytes": total_bytes,
        "rows": rows,
        "pass_timings": pass_reports,
    }


# ---------------------------------------------------------------------------
# 2. Synthetic Multi-Module + Heavy-Generics Scaling Curve
# ---------------------------------------------------------------------------
def generate_synthetic_project(proj_dir: Path, n_modules: int, fns_per_mod: int):
    proj_dir.mkdir(parents=True, exist_ok=True)
    total_loc = 0

    # Shared generic helpers module
    gen_lines = [
        "import std.mem",
        "struct Pair[A, B] { first: A, second: B }",
        "fn mix_generic[T](x: T, y: T) -> T { return x }",
        "fn box_sum[T](a: *const T, n: i64) -> i64 { return n * sizeof(T) }",
    ]
    gen_src = "\n".join(gen_lines) + "\n"
    (proj_dir / "gen_common.fsc").write_text(gen_src)
    total_loc += len(gen_lines)

    for m in range(n_modules):
        lines = [
            "import std.mem",
            "import gen_common as gc",
            f"struct Rec_{m} {{ a: i64, b: i64, c: u64, d: f64 }}",
        ]
        for f in range(fns_per_mod):
            lines.extend([
                f"fn work_{m}_{f}(x: i64, n: i64) -> i64 {{",
                f"    var acc: i64 = x + {m * 31 + f * 7 + 1}",
                f"    var r = Rec_{m} {{ a: acc, b: n, c: (x as u64) ^ ({f + 1} as u64), d: (x as f64) * 0.25 }}",
                f"    var p = gc.Pair[i64, u64] {{ first: r.a, second: r.c }}",
                "    var i: i64 = 0",
                "    while i < n {",
                "        match (i & 3) {",
                f"            0 => {{ acc = acc + r.a + i }}",
                f"            1 => {{ acc = acc ^ ((p.second as i64) + i * 3) }}",
                f"            2 => {{ acc = acc - (i >> 1) + {f + 1} }}",
                "            _ => { acc = acc + gc.mix_generic[i64](i, acc) }",
                "        }",
                "        i += 1",
                "    }",
                "    if (acc & 1) == 0 {",
                "        let buf = heap_alloc(64)",
                "        if buf != null {",
                "            defer heap_free(buf)",
                "            buf[0] = (acc & 255) as u8",
                "            acc += (buf[0] as i64)",
                "        }",
                "    }",
                "    return acc",
                "}",
            ])
        mod_src = "\n".join(lines) + "\n"
        (proj_dir / f"mod_{m}.fsc").write_text(mod_src)
        total_loc += len(lines)

    main_lines = ["import std.io"]
    for m in range(n_modules):
        main_lines.append(f"import mod_{m} as m{m}")
    main_lines.append("fn main() -> i64 {")
    main_lines.append("    var total: i64 = 0")
    for m in range(n_modules):
        main_lines.append(f"    total += m{m}.work_{m}_0(total & 15, 4)")
        if fns_per_mod > 1:
            main_lines.append(f"    total += m{m}.work_{m}_{fns_per_mod - 1}(total & 15, 4)")
    main_lines.append("    if total == -999999999 { io_print_i64(total) }")
    main_lines.append("    return 0")
    main_lines.append("}")
    main_src = "\n".join(main_lines) + "\n"
    main_path = proj_dir / "main.fsc"
    main_path.write_text(main_src)
    total_loc += len(main_lines)
    return main_path, total_loc


def bench_scaling(ficshc: str, workdir: Path, reps: int):
    print("\n=== [2] Multi-Module & Generics Compile-Time Scaling Curve ===", flush=True)
    tiers = [
        ("2K_LOC", 4, 20),
        ("8K_LOC", 8, 40),
        ("20K_LOC", 16, 50),
        ("40K_LOC", 25, 64),
    ]
    modes = [
        ("check", ["--check"]),
        ("O0_fast", ["-O0", "--memory=fast"]),
        ("O2_fast", ["-O2", "--memory=fast"]),
        ("O2_strict", ["-O2", "--memory=strict"]),
    ]

    results = []
    base_dir = workdir / "scaling"
    for label, n_mod, fns in tiers:
        pdir = base_dir / label
        main_path, loc = generate_synthetic_project(pdir, n_mod, fns)
        entry = {"tier": label, "modules": n_mod + 2, "loc": loc, "modes": {}}
        row_str = f"  {label:8s} ({loc:6,d} LOC, {n_mod + 2:2d} files):"
        for mid, flags in modes:
            out_bin = pdir / f"bin_{mid}"
            if "--check" in flags:
                cmd = [ficshc, "-I", str(pdir)] + flags + [str(main_path)]
            else:
                cmd = [ficshc, "-I", str(pdir)] + flags + [str(main_path), "-o", str(out_bin)]
            res, err = time_cmd(cmd, reps=reps)
            if err:
                entry["modes"][mid] = {"error": err}
                row_str += f"  {mid}=FAIL"
            else:
                lps = int(loc / (res["median_ms"] / 1000.0))
                entry["modes"][mid] = {"median_ms": res["median_ms"], "loc_per_sec": lps}
                row_str += f"  {mid}={res['median_ms']:6.1f}ms ({lps // 1000}k/s)"
        print(row_str, flush=True)
        results.append(entry)

    # Compute empirical scaling exponent log(t_max/t_min)/log(loc_max/loc_min)
    exponents = {}
    if len(results) >= 2:
        lo_r, hi_r = results[0], results[-1]
        for mid, _ in modes:
            t0 = lo_r["modes"].get(mid, {}).get("median_ms")
            t1 = hi_r["modes"].get(mid, {}).get("median_ms")
            if t0 and t1 and t0 > 0 and t1 > 0:
                exp = math.log(t1 / t0) / math.log(hi_r["loc"] / lo_r["loc"])
                exponents[mid] = round(exp, 3)
        print(f"  Empirical scaling exponents (1.00 = ideal linear O(N)): {exponents}", flush=True)

    return {"tiers": results, "scaling_exponents": exponents}


# ---------------------------------------------------------------------------
# 3. Optimization & Code-Size Frontier (-O0, -O1, -O2, -O3, -Os, -Oz)
# ---------------------------------------------------------------------------
def bench_opt_size_frontier(ficshc: str, workdir: Path, sys_info: dict, trials: int, comp_reps: int, prev_sf: dict = None, ficsh_only: bool = False):
    print("\n=== [3] Optimization & Code-Size Frontier (-O0/-O1/-O2/-O3/-Os/-Oz) ===", flush=True)
    wls = [
        "06_bytecode_vm",
        "07_lz77_codec",
        "12_json_lex_parse",
        "19_chacha20_stream",
        "20_bvh_raytracer",
        "21_arena_ast_eval",
    ]
    cfgs = [
        ("fs_O0_fast", "ficsh", lambda s, o: [ficshc, "-O0", "--memory=fast", str(s), "-o", str(o)]),
        ("fs_O1_fast", "ficsh", lambda s, o: [ficshc, "-O1", "--memory=fast", str(s), "-o", str(o)]),
        ("fs_O2_fast", "ficsh", lambda s, o: [ficshc, "-O2", "--memory=fast", str(s), "-o", str(o)]),
        ("fs_O3_fast", "ficsh", lambda s, o: [ficshc, "-O3", "--memory=fast", str(s), "-o", str(o)]),
        ("fs_Os_fast", "ficsh", lambda s, o: [ficshc, "-Os", "--memory=fast", str(s), "-o", str(o)]),
        ("fs_Oz_fast", "ficsh", lambda s, o: [ficshc, "-Oz", "--memory=fast", str(s), "-o", str(o)]),
        ("fs_Oz_off",  "ficsh", lambda s, o: [ficshc, "-Oz", "--memory=off",  str(s), "-o", str(o)]),
        ("gcc_O0",     "c",     lambda s, o: ["gcc", "-O0", "-march=x86-64", str(s), "-lm", "-o", str(o)]),
        ("gcc_O2",     "c",     lambda s, o: ["gcc", "-O2", "-march=x86-64", str(s), "-lm", "-o", str(o)]),
        ("gcc_Os",     "c",     lambda s, o: ["gcc", "-Os", "-march=x86-64", str(s), "-lm", "-o", str(o)]),
        ("gcc_Oz",     "c",     lambda s, o: ["gcc", "-Oz", "-march=x86-64", str(s), "-lm", "-o", str(o)]),
        ("clang_O0",   "c",     lambda s, o: ["clang", "-O0", "-march=x86-64", str(s), "-lm", "-o", str(o)]),
        ("clang_O2",   "c",     lambda s, o: ["clang", "-O2", "-march=x86-64", str(s), "-lm", "-o", str(o)]),
        ("clang_Os",   "c",     lambda s, o: ["clang", "-Os", "-march=x86-64", str(s), "-lm", "-o", str(o)]),
        ("clang_Oz",   "c",     lambda s, o: ["clang", "-Oz", "-march=x86-64", str(s), "-lm", "-o", str(o)]),
        ("rust_Os",    "rust",  lambda s, o: ["rustc", "--edition", "2021", "-C", "opt-level=s", "-C", "panic=abort", "-C", "target-cpu=x86-64", str(s), "-o", str(o)]),
        ("rust_Oz",    "rust",  lambda s, o: ["rustc", "--edition", "2021", "-C", "opt-level=z", "-C", "panic=abort", "-C", "target-cpu=x86-64", str(s), "-o", str(o)]),
    ]
    ext_map = {"ficsh": "fsc", "c": "c", "rust": "rs"}
    out_dir = workdir / "size_frontier"
    out_dir.mkdir(parents=True, exist_ok=True)
    prev_pw = (prev_sf or {}).get("per_workload", {})

    per_wl = {}
    for wid in wls:
        per_wl[wid] = {}
        for cid, lang, cmd_fn in cfgs:
            if ficsh_only and lang != "ficsh" and cid in prev_pw.get(wid, {}):
                per_wl[wid][cid] = prev_pw[wid][cid]
                continue
            src = SUITE_DIR / wid / f"bench.{ext_map[lang]}"
            ob = out_dir / f"{wid}_{cid}"
            cres, cerr = time_cmd(cmd_fn(src, ob), reps=comp_reps)
            if cerr:
                per_wl[wid][cid] = {"error": cerr}
                continue
            rres, rerr = run_wl_binary(ob, sys_info["pin_single"], trials=trials)
            if rerr:
                per_wl[wid][cid] = {"error": rerr}
                continue
            per_wl[wid][cid] = {
                "compile_ms": cres["median_ms"],
                "binary_bytes": ob.stat().st_size,
                "runtime_ms": rres["median_ms"],
            }

    summary = []
    for cid, _, _ in cfgs:
        ratios, sizes_kb, comps = [], [], []
        for wid in wls:
            rec = per_wl[wid].get(cid, {})
            ref = per_wl[wid].get("clang_O2", {})
            if "runtime_ms" in rec and "runtime_ms" in ref and ref["runtime_ms"] > 0:
                ratios.append(rec["runtime_ms"] / ref["runtime_ms"])
                sizes_kb.append(rec["binary_bytes"] / 1024.0)
                comps.append(rec["compile_ms"])
        gm = gmean(ratios)
        msz = statistics.mean(sizes_kb) if sizes_kb else 0.0
        mc = statistics.mean(comps) if comps else 0.0
        print(f"  {cid:12s} | geomean vs Clang -O2 = {gm:5.2f}x | mean bin = {msz:7.1f} KB | mean compile = {mc:6.1f} ms", flush=True)
        summary.append({
            "id": cid,
            "geomean_vs_clang_o2": round(gm, 4) if gm else None,
            "mean_binary_kb": round(msz, 2),
            "mean_compile_ms": round(mc, 2),
        })
    return {"workloads": wls, "summary": summary, "per_workload": per_wl}


# ---------------------------------------------------------------------------
# 4. Data-Race Detection Comparison (--memory=tsan/full vs GCC/Clang TSan)
# ---------------------------------------------------------------------------
def bench_tsan(ficshc: str, workdir: Path, sys_info: dict, trials: int, comp_reps: int, fsprof_path: str = None, prev_ts: dict = None, ficsh_only: bool = False):
    print("\n=== [4] Data-Race Detection: --memory=tsan / full vs GCC & Clang TSan ===", flush=True)
    wls = [
        "17_mt_parallel_compute",
        "18_mt_channel_pipeline",
        "23_mt_rwlock_atomic",
        "24_tcp_echo_latency",
    ]
    cfgs = [
        ("fs_fast",    "ficsh", lambda s, o: [ficshc, "-O2", "--memory=fast", str(s), "-o", str(o)]),
        ("fs_tsan",    "ficsh", lambda s, o: [ficshc, "-O2", "--memory=tsan", str(s), "-o", str(o)]),
        ("fs_full",    "ficsh", lambda s, o: [ficshc, "-O2", "--memory=full", str(s), "-o", str(o)]),
        ("gcc_tsan",   "c",     lambda s, o: ["gcc", "-O2", "-march=x86-64", "-fsanitize=thread", str(s), "-lm", "-pthread", "-o", str(o)]),
        ("clang_tsan", "c",     lambda s, o: ["clang", "-O2", "-march=x86-64", "-fsanitize=thread", str(s), "-lm", "-pthread", "-o", str(o)]),
    ]
    out_dir = workdir / "tsan"
    out_dir.mkdir(parents=True, exist_ok=True)
    results = {}
    prev_res = (prev_ts or {}).get("results", {})

    for wid in wls:
        print(f"  -- {wid} --", flush=True)
        results[wid] = {}
        base_ms = None
        for cid, lang, cmd_fn in cfgs:
            if ficsh_only and lang != "ficsh" and cid in prev_res.get(wid, {}):
                rec = dict(prev_res[wid][cid])
                if base_ms and "runtime_ms" in rec:
                    rec["ratio_vs_fs_fast"] = round(rec["runtime_ms"] / base_ms, 3)
                results[wid][cid] = rec
                if "runtime_ms" in rec:
                    print(f"    {cid:12s} | {rec['runtime_ms']:8.2f} ms ({rec['ratio_vs_fs_fast']:5.2f}x fs_fast) | rss={rec['median_rss_kb'] / 1024:6.1f} MB | (cached)", flush=True)
                continue
            src = SUITE_DIR / wid / ("bench.fsc" if lang == "ficsh" else "bench.c")
            ob = out_dir / f"{wid}_{cid}"
            cres, cerr = time_cmd(cmd_fn(src, ob), reps=comp_reps)
            if cerr:
                print(f"    {cid:12s}: COMPILE FAIL ({cerr})", flush=True)
                results[wid][cid] = {"error": cerr}
                continue
            rres, rerr = run_wl_binary(ob, sys_info["pin_mt"], trials=trials, fsprof_path=fsprof_path)
            if rerr:
                print(f"    {cid:12s}: RUN FAIL ({rerr})", flush=True)
                results[wid][cid] = {"error": rerr}
                continue
            if cid == "fs_fast":
                base_ms = rres["median_ms"]
            ratio = (rres["median_ms"] / base_ms) if base_ms else 1.0
            print(f"    {cid:12s} | {rres['median_ms']:8.2f} ms ({ratio:5.2f}x fs_fast) | rss={rres['median_rss_kb'] / 1024:6.1f} MB | compile={cres['median_ms']:5.1f} ms", flush=True)
            results[wid][cid] = {
                "runtime_ms": rres["median_ms"],
                "ratio_vs_fs_fast": round(ratio, 3),
                "median_rss_kb": rres["median_rss_kb"],
                "compile_ms": cres["median_ms"],
                "binary_bytes": ob.stat().st_size,
                "checksum": rres["checksum"],
            }
    return {"workloads": wls, "results": results}


# ---------------------------------------------------------------------------
# 5. Ablations: --single-threaded, --no-proof-elision, and --cpu=* tiers
# ---------------------------------------------------------------------------
def bench_ablations(ficshc: str, workdir: Path, sys_info: dict, trials: int):
    print("\n=== [5] Compiler & Verifier Ablations ===", flush=True)
    out_dir = workdir / "ablations"
    out_dir.mkdir(parents=True, exist_ok=True)
    pin = sys_info["pin_single"]

    # 5a. --single-threaded lock omission
    print("  [5a] --single-threaded Lock Omission (Alloc-Heavy Single-Threaded Workloads):", flush=True)
    st_wls = ["08_binary_trees", "15_alloc_mixed_churn", "21_arena_ast_eval", "22_realloc_large_churn"]
    st_res = {}
    for wid in st_wls:
        src = SUITE_DIR / wid / "bench.fsc"
        st_res[wid] = {}
        for tag, flags in [
            ("fast_mt", ["--memory=fast"]),
            ("fast_st", ["--memory=fast", "--single-threaded"]),
            ("strict_mt", ["--memory=strict"]),
            ("strict_st", ["--memory=strict", "--single-threaded"]),
        ]:
            ob = out_dir / f"st_{wid}_{tag}"
            _, err = time_cmd([ficshc, "-O2"] + flags + [str(src), "-o", str(ob)], reps=1)
            if err:
                st_res[wid][tag] = {"error": err}
                continue
            rr, rerr = run_wl_binary(ob, pin, trials=trials)
            st_res[wid][tag] = rr if not rerr else {"error": rerr}
        fm = st_res[wid].get("fast_mt", {}).get("median_ms")
        fs = st_res[wid].get("fast_st", {}).get("median_ms")
        sm = st_res[wid].get("strict_mt", {}).get("median_ms")
        ss = st_res[wid].get("strict_st", {}).get("median_ms")
        f_sp = f"{fm / fs:.2f}x" if (fm and fs) else "-"
        s_sp = f"{sm / ss:.2f}x" if (sm and ss) else "-"
        print(f"    {wid:24s} | fast: {fm:7.2f} -> {fs:7.2f} ms ({f_sp}) | strict: {sm:8.2f} -> {ss:8.2f} ms ({s_sp})", flush=True)

    # 5b. Static proof elision (--no-proof-elision)
    print("  [5b] Static Proof Elision Impact (default vs --no-proof-elision):", flush=True)
    pe_wls = ["03_matmul_f32", "05_sieve_qsort", "09_graph_dijkstra", "11_ecs_pool", "14_hash_crc32", "20_bvh_raytracer"]
    pe_res = {}
    for wid in pe_wls:
        src = SUITE_DIR / wid / "bench.fsc"
        pe_res[wid] = {}
        for mem in ["fast", "strict", "provenance"]:
            for suffix, extra in [("elided", []), ("no_elide", ["--no-proof-elision"])]:
                key = f"{mem}_{suffix}"
                ob = out_dir / f"pe_{wid}_{key}"
                _, err = time_cmd([ficshc, "-O2", f"--memory={mem}"] + extra + [str(src), "-o", str(ob)], reps=1)
                if err:
                    pe_res[wid][key] = {"error": err}
                    continue
                rr, rerr = run_wl_binary(ob, pin, trials=trials)
                pe_res[wid][key] = rr if not rerr else {"error": rerr}
        f_e = pe_res[wid]["fast_elided"]["median_ms"]
        f_n = pe_res[wid]["fast_no_elide"]["median_ms"]
        s_e = pe_res[wid]["strict_elided"]["median_ms"]
        s_n = pe_res[wid]["strict_no_elide"]["median_ms"]
        p_e = pe_res[wid]["provenance_elided"]["median_ms"]
        p_n = pe_res[wid]["provenance_no_elide"]["median_ms"]
        print(f"    {wid:20s} | fast {f_n:6.2f}->{f_e:6.2f} ({f_n / f_e:.2f}x) | strict {s_n:7.2f}->{s_e:7.2f} ({s_n / s_e:.2f}x) | prov {p_n:7.2f}->{p_e:7.2f} ({p_n / p_e:.2f}x)", flush=True)

    # 5c. CPU tier progression & --fast-math
    print("  [5c] x86-64 CPU Profile Progression & --fast-math:", flush=True)
    cpu_wls = ["01_simd_f32x4", "03_matmul_f32", "04_nbody_f64", "19_chacha20_stream", "20_bvh_raytracer"]
    cpu_tiers = [
        ("baseline", ["--cpu=baseline"]),
        ("v2", ["--cpu=x86-64-v2"]),
        ("v3", ["--cpu=x86-64-v3"]),
        ("v3_fastmath", ["--cpu=x86-64-v3", "--fast-math"]),
        ("native_fastmath", ["--cpu=native", "--fast-math"]),
    ]
    cpu_res = {}
    for wid in cpu_wls:
        src = SUITE_DIR / wid / "bench.fsc"
        cpu_res[wid] = {}
        parts = []
        for tid, flags in cpu_tiers:
            ob = out_dir / f"cpu_{wid}_{tid}"
            _, err = time_cmd([ficshc, "-O2", "--memory=fast"] + flags + [str(src), "-o", str(ob)], reps=1)
            if err:
                cpu_res[wid][tid] = {"error": err}
                parts.append(f"{tid}=ERR")
                continue
            rr, rerr = run_wl_binary(ob, pin, trials=trials)
            cpu_res[wid][tid] = rr if not rerr else {"error": rerr}
            if not rerr:
                parts.append(f"{tid}={rr['median_ms']:.2f}ms")
        print(f"    {wid:20s} | " + " | ".join(parts), flush=True)

    return {"single_threaded": st_res, "proof_elision": pe_res, "cpu_tiers": cpu_res}


# ---------------------------------------------------------------------------
# 6. Cold Process Startup Latency (200 sequential spawns pinned to core 0)
# ---------------------------------------------------------------------------
def bench_cold_startup(ficshc: str, workdir: Path, sys_info: dict, spawns: int = 200, prev_cs: dict = None, ficsh_only: bool = False):
    print(f"\n=== [6] Cold Process Startup Latency ({spawns} sequential spawns, pinned core {sys_info['pin_single']}) ===", flush=True)
    sdir = workdir / "startup"
    sdir.mkdir(parents=True, exist_ok=True)

    (sdir / "hello.fsc").write_text('import std.io\nfn main() -> i64 { io_println("ok"); return 0 }\n')
    (sdir / "hello.c").write_text('#include <stdio.h>\nint main(void) { puts("ok"); return 0; }\n')
    (sdir / "hello.rs").write_text('fn main() { println!("ok"); }\n')
    (sdir / "go.mod").write_text('module startup\n\ngo 1.21\n')
    (sdir / "hello.go").write_text('package main\nimport "fmt"\nfunc main() { fmt.Println("ok") }\n')
    (sdir / "hello.v").write_text("module main\nfn main() { println('ok') }\n")

    targets = [
        ("fs_Oz_off",      [ficshc, "-Oz", "--memory=off",      str(sdir / "hello.fsc"), "-o", str(sdir / "bin_fs_oz_off")],    sdir / "bin_fs_oz_off", None),
        ("fs_O2_off",      [ficshc, "-O2", "--memory=off",      str(sdir / "hello.fsc"), "-o", str(sdir / "bin_fs_off")],       sdir / "bin_fs_off", None),
        ("fs_O2_fast",     [ficshc, "-O2", "--memory=fast",     str(sdir / "hello.fsc"), "-o", str(sdir / "bin_fs_fast")],      sdir / "bin_fs_fast", None),
        ("fs_O2_verified", [ficshc, "-O2", "--memory=verified", str(sdir / "hello.fsc"), "-o", str(sdir / "bin_fs_verified")],  sdir / "bin_fs_verified", None),
        ("fs_O2_strict",   [ficshc, "-O2", "--memory=strict",   str(sdir / "hello.fsc"), "-o", str(sdir / "bin_fs_strict")],    sdir / "bin_fs_strict", None),
        ("gcc_O2",         ["gcc", "-O2", str(sdir / "hello.c"), "-o", str(sdir / "bin_gcc")],                                  sdir / "bin_gcc", None),
        ("clang_O2",       ["clang", "-O2", str(sdir / "hello.c"), "-o", str(sdir / "bin_clang")],                              sdir / "bin_clang", None),
        ("rust_O3",        ["rustc", "--edition", "2021", "-C", "opt-level=3", "-C", "panic=abort", str(sdir / "hello.rs"), "-o", str(sdir / "bin_rust")], sdir / "bin_rust", None),
        ("go",             ["go", "build", "-o", str(sdir / "bin_go"), str(sdir / "hello.go")],                                 sdir / "bin_go", str(sdir)),
        ("v_prod",         ["v", "-prod", "-cc", "gcc", "-o", str(sdir / "bin_v"), str(sdir / "hello.v")],                      sdir / "bin_v", None),
    ]
    prev_rows = {r["id"]: r for r in (prev_cs or {}).get("rows", [])}

    # Pin this driver process briefly via taskset for spawns? Better: invoke binary directly via os.posix_spawn or subprocess pinned!
    # Pinning the subprocess call itself adds taskset exec overhead; instead set affinity on the child via preexec or pin current python process to pin_single during the startup loop!
    orig_aff = None
    try:
        orig_aff = os.sched_getaffinity(0)
        os.sched_setaffinity(0, {int(sys_info["pin_single"])})
    except Exception:
        pass

    rows = []
    try:
        for cid, cmd, bp, cwd in targets:
            if ficsh_only and not cid.startswith("fs_") and cid in prev_rows:
                r = prev_rows[cid]
                print(f"  {cid:14s} | median={r['median_us']:7.1f} us | p95={r['p95_us']:7.1f} us | bin={r['binary_bytes'] / 1024:7.1f} KB (cached)", flush=True)
                rows.append(r)
                continue
            _, err = time_cmd(cmd, cwd=cwd, reps=1)
            if err:
                print(f"  [FAIL] {cid:14s}: {err}", flush=True)
                rows.append({"id": cid, "error": err})
                continue
            # Warmup 10 spawns
            for _ in range(10):
                subprocess.run([str(bp)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            samples_us = []
            for _ in range(spawns):
                t0 = time.perf_counter_ns()
                subprocess.run([str(bp)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
                t1 = time.perf_counter_ns()
                samples_us.append((t1 - t0) / 1000.0)
            samples_us.sort()
            med = statistics.median(samples_us)
            p95 = samples_us[int(spawns * 0.95)]
            mean = statistics.mean(samples_us)
            sz_kb = bp.stat().st_size / 1024.0
            print(f"  {cid:14s} | median={med:7.1f} us ({med / 1000:.3f} ms) | p95={p95:7.1f} us | bin={sz_kb:7.1f} KB", flush=True)
            rows.append({
                "id": cid,
                "median_us": round(med, 1),
                "p95_us": round(p95, 1),
                "mean_us": round(mean, 1),
                "binary_bytes": bp.stat().st_size,
            })
    finally:
        if orig_aff is not None:
            try:
                os.sched_setaffinity(0, orig_aff)
            except Exception:
                pass
    return {"spawns": spawns, "rows": rows}


def write_markdown_report(data: dict, out_md: Path):
    lines = []
    sys_info = data["system"]
    lines.append("# FicshScript Extended Toolchain, Scaling, Size & Sanitizer Benchmark Report")
    lines.append("")
    lines.append(f"- **Timestamp (UTC)**: `{data['timestamp_utc']}`")
    lines.append(f"- **Host**: `{sys_info['cpu']}` ({sys_info['physical_cores']}P / {sys_info['logical_cpus']}L, governor=`{sys_info['governor']}`, `{sys_info['os']}`)")
    lines.append("")

    # 1. Self-Hosting
    sh = data["self_host"]
    lines.append(f"## 1. Self-Hosting Compiler Throughput ({sh['files']} files, {sh['total_loc']:,} LOC)")
    lines.append("")
    lines.append("| Build Configuration | Flags | Median Compile (ms) | Throughput (LOC/s) | Output Binary (KB) |")
    lines.append("|---|---|---:|---:|---:|")
    for r in sh["rows"]:
        if "error" in r:
            lines.append(f"| `{r['id']}` | `{r['flags']}` | FAIL | - | - |")
        else:
            sz = f"{r['binary_bytes'] / 1024:.1f}" if r["binary_bytes"] else "-"
            lines.append(f"| `{r['id']}` | `{r['flags']}` | {r['median_ms']:.1f} | {r['loc_per_sec']:,} | {sz} |")
    lines.append("")

    # 2. Scaling Curve
    sc = data["scaling"]
    lines.append("## 2. Multi-Module & Generics Compile-Time Scaling Curve")
    lines.append("")
    lines.append("| Tier | Files | LOC | `--check` (ms) | `-O0 fast` (ms) | `-O2 fast` (ms) | `-O2 strict` (ms) | `-O2 fast` LOC/s |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for t in sc["tiers"]:
        m = t["modes"]
        def gm(k):
            v = m.get(k, {}).get("median_ms")
            return f"{v:.1f}" if v is not None else "FAIL"
        lps = m.get("O2_fast", {}).get("loc_per_sec")
        lps_s = f"{lps:,}" if lps else "-"
        lines.append(f"| `{t['tier']}` | {t['modules']} | {t['loc']:,} | {gm('check')} | {gm('O0_fast')} | {gm('O2_fast')} | {gm('O2_strict')} | {lps_s} |")
    lines.append("")
    exps = ", ".join(f"`{k}` = **{v:.2f}**" for k, v in sc["scaling_exponents"].items())
    lines.append(f"Empirical scaling exponents (`1.00` = ideal linear $O(N)$): {exps}")
    lines.append("")

    # 3. Opt/Size Frontier
    sf = data["opt_size_frontier"]
    lines.append(f"## 3. Optimization & Code-Size Frontier ({len(sf['workloads'])} Workloads)")
    lines.append("")
    lines.append("| Configuration | Runtime Geomean vs Clang -O2 | Mean Binary Size (KB) | Mean Compile Time (ms) |")
    lines.append("|---|---:|---:|---:|")
    for s in sf["summary"]:
        gm = f"{s['geomean_vs_clang_o2']:.2f}x" if s["geomean_vs_clang_o2"] else "-"
        lines.append(f"| `{s['id']}` | {gm} | {s['mean_binary_kb']:.1f} | {s['mean_compile_ms']:.1f} |")
    lines.append("")

    # 4. TSan
    ts = data["tsan"]
    lines.append("## 4. Data-Race Detection: `--memory=tsan` / `full` vs GCC & Clang `-fsanitize=thread`")
    lines.append("")
    lines.append("| Workload | `fs_fast` (ms) | `fs_tsan` (ms / x) | `fs_full` (ms / x) | `gcc_tsan` (ms / x) | `clang_tsan` (ms / x) | Peak RSS `fs_tsan` vs `clang_tsan` (MB) |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for wid in ts["workloads"]:
        r = ts["results"][wid]
        def cell(k):
            v = r.get(k, {})
            if "runtime_ms" not in v:
                return "FAIL"
            return f"{v['runtime_ms']:.1f} ({v['ratio_vs_fs_fast']:.2f}x)"
        fbase = r.get("fs_fast", {}).get("runtime_ms")
        fb_s = f"{fbase:.1f}" if fbase else "FAIL"
        rss_fs = r.get("fs_tsan", {}).get("median_rss_kb", 0) / 1024.0
        rss_cl = r.get("clang_tsan", {}).get("median_rss_kb", 0) / 1024.0
        lines.append(f"| `{wid}` | {fb_s} | {cell('fs_tsan')} | {cell('fs_full')} | {cell('gcc_tsan')} | {cell('clang_tsan')} | {rss_fs:.1f} vs {rss_cl:.1f} |")
    lines.append("")

    # 5. Ablations
    ab = data["ablations"]
    lines.append("## 5. Compiler & Verifier Ablations")
    lines.append("")
    lines.append("### 5a. `--single-threaded` Lock Omission")
    lines.append("")
    lines.append("| Workload | `fast` MT -> ST (ms) | Speedup | `strict` MT -> ST (ms) | Speedup |")
    lines.append("|---|---:|---:|---:|---:|")
    for wid, rec in ab["single_threaded"].items():
        fm, fs = rec["fast_mt"]["median_ms"], rec["fast_st"]["median_ms"]
        sm, ss = rec["strict_mt"]["median_ms"], rec["strict_st"]["median_ms"]
        lines.append(f"| `{wid}` | {fm:.2f} -> {fs:.2f} | {fm / fs:.2f}x | {sm:.2f} -> {ss:.2f} | {sm / ss:.2f}x |")
    lines.append("")

    lines.append("### 5b. Static Proof Elision Impact (`--no-proof-elision` vs Default)")
    lines.append("")
    lines.append("| Workload | `fast` No-Elide -> Elided | Speedup | `strict` No-Elide -> Elided | Speedup | `prov` No-Elide -> Elided | Speedup |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for wid, rec in ab["proof_elision"].items():
        fe, fn = rec["fast_elided"]["median_ms"], rec["fast_no_elide"]["median_ms"]
        se, sn = rec["strict_elided"]["median_ms"], rec["strict_no_elide"]["median_ms"]
        pe, pn = rec["provenance_elided"]["median_ms"], rec["provenance_no_elide"]["median_ms"]
        lines.append(
            f"| `{wid}` | {fn:.2f} -> {fe:.2f} | {fn / fe:.2f}x | {sn:.2f} -> {se:.2f} | {sn / se:.2f}x | "
            f"{pn:.2f} -> {pe:.2f} | {pn / pe:.2f}x |"
        )
    lines.append("")

    lines.append("### 5c. x86-64 CPU Profile Progression & `--fast-math` (`-O2 --memory=fast`, ms)")
    lines.append("")
    lines.append("| Workload | `baseline` | `x86-64-v2` | `x86-64-v3` | `v3 --fast-math` | `native --fast-math` |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for wid, rec in ab["cpu_tiers"].items():
        def gv(k):
            v = rec.get(k, {}).get("median_ms")
            return f"{v:.2f}" if v is not None else "ERR"
        lines.append(f"| `{wid}` | {gv('baseline')} | {gv('v2')} | {gv('v3')} | {gv('v3_fastmath')} | {gv('native_fastmath')} |")
    lines.append("")

    # 6. Cold Startup
    cs = data["cold_startup"]
    lines.append(f"## 6. Cold Process Startup Latency ({cs['spawns']} Sequential Spawns)")
    lines.append("")
    lines.append("| Toolchain / Config | Median Spawn-to-Exit (µs) | p95 (µs) | Binary Size (KB) |")
    lines.append("|---|---:|---:|---:|")
    for r in cs["rows"]:
        if "error" in r:
            lines.append(f"| `{r['id']}` | FAIL | - | - |")
        else:
            lines.append(f"| `{r['id']}` | {r['median_us']:.1f} ({r['median_us'] / 1000:.3f} ms) | {r['p95_us']:.1f} | {r['binary_bytes'] / 1024:.1f} |")
    lines.append("")

    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines) + "\n")
    print(f"\nWrote Markdown report: {out_md}", flush=True)


def main():
    ap = argparse.ArgumentParser(description="Run FicshScript extended toolchain, scaling, size, TSan, ablation, and startup benchmarks")
    ap.add_argument("--ficshc", default=str(ROOT / "build" / "ficshc"))
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--compile-reps", type=int, default=3)
    ap.add_argument("--spawns", type=int, default=200)
    ap.add_argument("--merge-from", default="", help="Reuse non-FicshScript reference rows from a prior toolchain JSON")
    ap.add_argument("--ficsh-only", action="store_true", help="Only run FicshScript configurations (requires --merge-from)")
    ap.add_argument("--out-prefix", default=str(ROOT / "benchmarks" / "results" / "26.2.1.3_ryzen7700x_toolchain"))
    args = ap.parse_args()

    prev_data = json.loads(Path(args.merge_from).read_text()) if args.merge_from else {}
    sys_info = detect_sysinfo()
    workdir = ROOT / "build" / "toolchain_bench"
    workdir.mkdir(parents=True, exist_ok=True)
    fsprof_path = ensure_fsprof(args.ficshc, workdir)

    print(f"FicshScript Extended Toolchain Suite | CPU: {sys_info['cpu']} ({sys_info['physical_cores']}P/{sys_info['logical_cpus']}L, gov={sys_info['governor']}) | fsprof={'yes' if fsprof_path else 'no'} | ficsh_only={args.ficsh_only}", flush=True)

    payload = {
        "schema_version": 1,
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "system": sys_info,
        "self_host": bench_self_host(args.ficshc, workdir, args.compile_reps),
        "scaling": bench_scaling(args.ficshc, workdir, args.compile_reps),
        "opt_size_frontier": bench_opt_size_frontier(args.ficshc, workdir, sys_info, args.trials, args.compile_reps, prev_data.get("opt_size_frontier"), args.ficsh_only),
        "tsan": bench_tsan(args.ficshc, workdir, sys_info, args.trials, args.compile_reps, fsprof_path, prev_data.get("tsan"), args.ficsh_only),
        "ablations": bench_ablations(args.ficshc, workdir, sys_info, args.trials),
        "cold_startup": bench_cold_startup(args.ficshc, workdir, sys_info, args.spawns, prev_data.get("cold_startup"), args.ficsh_only),
    }

    out_prefix = Path(args.out_prefix)
    out_prefix.parent.mkdir(parents=True, exist_ok=True)
    json_path = Path(f"{out_prefix}.json")
    md_path = Path(f"{out_prefix}_report.md")
    json_path.write_text(json.dumps(payload, indent=2))
    print(f"Wrote JSON: {json_path}", flush=True)
    write_markdown_report(payload, md_path)


if __name__ == "__main__":
    main()
