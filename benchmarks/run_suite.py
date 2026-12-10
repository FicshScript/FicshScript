#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Unified multi-workload, 6-toolchain benchmark harness for FicshScript."""

import argparse
import csv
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
MANIFEST_PATH = SUITE_DIR / "manifest.json"


def detect_cpu_info():
    cpu_model = "unknown"
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                cpu_model = line.split(":", 1)[1].strip()
                break
    except Exception:
        pass
    phys_cpus = []
    seen_cores = set()
    try:
        out = subprocess.check_output(["lscpu", "-p=CPU,CORE"], text=True)
        for line in out.splitlines():
            if line.startswith("#") or not line.strip():
                continue
            cpu_s, core_s = line.strip().split(",")[:2]
            if core_s not in seen_cores:
                seen_cores.add(core_s)
                phys_cpus.append(cpu_s)
    except Exception:
        phys_cpus = ["0"]
    gov = "unknown"
    try:
        gov = Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor").read_text().strip()
    except Exception:
        pass
    return {
        "cpu": cpu_model,
        "physical_cores": len(phys_cpus),
        "logical_cpus": os.cpu_count() or 1,
        "pin_single": phys_cpus[0] if phys_cpus else "0",
        "pin_mt": ",".join(phys_cpus) if phys_cpus else "0",
        "governor": gov,
        "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
    }


def detect_compilers(ficshc_path: Path):
    def ver(cmd):
        try:
            p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=10)
            return p.stdout.strip().splitlines()[0] if p.stdout.strip() else "unknown"
        except Exception:
            return "missing"

    return {
        "ficshc": {"path": str(ficshc_path), "version": ver([str(ficshc_path), "--version"])},
        "gcc": {"path": shutil.which("gcc"), "version": ver(["gcc", "--version"])},
        "clang": {"path": shutil.which("clang"), "version": ver(["clang", "--version"])},
        "rustc": {"path": shutil.which("rustc"), "version": ver(["rustc", "--version"])},
        "go": {"path": shutil.which("go"), "version": ver(["go", "version"])},
        "v": {"path": shutil.which("v"), "version": ver(["v", "--version"])},
    }


def build_configs(arch: str):
    fs_cpu = "--cpu=x86-64-v3" if arch == "v3" else "--cpu=baseline"
    c_march = "-march=x86-64-v3" if arch == "v3" else "-march=x86-64"
    rust_cpu = "x86-64-v3" if arch == "v3" else "x86-64"
    go_amd64 = "v3" if arch == "v3" else "v1"

    return [
        {"id": "fs_fast", "lang": "ficsh", "label": "FicshScript -O2 (fast)", "safety": "fast",
         "cmd_fn": lambda f, s, o: [f, "-O2", fs_cpu, "--memory=fast", str(s), "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "fs_o3_fast", "lang": "ficsh", "label": "FicshScript -O3 (fast)", "safety": "fast",
         "cmd_fn": lambda f, s, o: [f, "-O3", fs_cpu, "--memory=fast", str(s), "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "fs_strict", "lang": "ficsh", "label": "FicshScript -O2 (strict)", "safety": "strict",
         "cmd_fn": lambda f, s, o: [f, "-O2", fs_cpu, "--memory=strict", str(s), "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "fs_prov", "lang": "ficsh", "label": "FicshScript -O2 (provenance)", "safety": "provenance",
         "cmd_fn": lambda f, s, o: [f, "-O2", fs_cpu, "--memory=provenance", str(s), "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "fs_off", "lang": "ficsh", "label": "FicshScript -O2 (off)", "safety": "unchecked",
         "cmd_fn": lambda f, s, o: [f, "-O2", fs_cpu, "--memory=off", str(s), "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "gcc_o2", "lang": "c", "label": "GCC 16.2 -O2", "safety": "unchecked",
         "cmd_fn": lambda f, s, o: ["gcc", "-O2", c_march, str(s), "-lm", "-pthread", "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "gcc_o3", "lang": "c", "label": "GCC 16.2 -O3", "safety": "unchecked",
         "cmd_fn": lambda f, s, o: ["gcc", "-O3", c_march, str(s), "-lm", "-pthread", "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "gcc_asan", "lang": "c", "label": "GCC 16.2 -O2 ASan+UBSan", "safety": "asan_ubsan",
         "cmd_fn": lambda f, s, o: ["gcc", "-O2", c_march, "-fsanitize=address,undefined", str(s), "-lm", "-pthread", "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "clang_o2", "lang": "c", "label": "Clang 23.1 -O2", "safety": "unchecked",
         "cmd_fn": lambda f, s, o: ["clang", "-O2", c_march, str(s), "-lm", "-pthread", "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "clang_o3", "lang": "c", "label": "Clang 23.1 -O3", "safety": "unchecked",
         "cmd_fn": lambda f, s, o: ["clang", "-O3", c_march, str(s), "-lm", "-pthread", "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "clang_asan", "lang": "c", "label": "Clang 23.1 -O2 ASan+UBSan", "safety": "asan_ubsan",
         "cmd_fn": lambda f, s, o: ["clang", "-O2", c_march, "-fsanitize=address,undefined", str(s), "-lm", "-pthread", "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "rust_o3", "lang": "rust", "label": "Rust 1.100 -O3 (safe)", "safety": "rust_safe",
         "cmd_fn": lambda f, s, o: ["rustc", "--edition", "2021", "-C", "opt-level=3", "-C", "panic=abort", "-C", f"target-cpu={rust_cpu}", str(s), "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "go", "lang": "go", "label": "Go 1.27", "safety": "gc_safe",
         "cmd_fn": lambda f, s, o: ["go", "build", "-o", str(o), str(s)], "cwd_src": True, "env": {"GOAMD64": go_amd64}},
        {"id": "v_prod", "lang": "v", "label": "V 0.5.2 -prod", "safety": "gc_safe",
         "cmd_fn": lambda f, s, o: ["v", "-prod", "-cc", "gcc", "-cflags", c_march, "-o", str(o), str(s)], "cwd": str(ROOT), "env": None},
    ]


def src_for_lang(wl_dir: Path, lang: str) -> Path:
    ext = {"ficsh": "fsc", "c": "c", "rust": "rs", "go": "go", "v": "v"}[lang]
    return wl_dir / f"bench.{ext}"


def measure_compile(cmd, cwd, extra_env, reps):
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    times = []
    for _ in range(reps):
        t0 = time.perf_counter_ns()
        try:
            p = subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            return None, "compile timed out (>60s)"
        t1 = time.perf_counter_ns()
        if p.returncode != 0:
            return None, f"compile failed (rc={p.returncode}): {p.stderr.strip() or p.stdout.strip()}"
        times.append((t1 - t0) / 1e6)
    return {
        "median_ms": statistics.median(times),
        "min_ms": min(times),
        "max_ms": max(times),
        "samples_ms": times,
    }, None


def ensure_fsprof(ficshc_path: str, build_root: Path):
    fsprof_bin = build_root / "fsprof"
    fsprof_src = ROOT / "benchmarks" / "fsprof.fsc"
    if fsprof_src.is_file():
        p = subprocess.run(
            [ficshc_path, "-O2", "--memory=off", str(fsprof_src), "-o", str(fsprof_bin)],
            cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        if p.returncode == 0 and fsprof_bin.is_file():
            return str(fsprof_bin)
    return None


def run_binary(bin_path: Path, pin_cpus: str, fsprof_path: str = None, timeout_s: int = 120):
    has_taskset = shutil.which("taskset") is not None
    inner = [fsprof_path, str(bin_path)] if fsprof_path else [str(bin_path)]
    cmd = (["taskset", "-c", pin_cpus] + inner) if has_taskset else inner
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    t0 = time.perf_counter_ns()
    try:
        _, status, rusage = os.wait4(p.pid, 0)
    except Exception as exc:
        p.kill()
        return None, f"wait4 error: {exc}"
    t1 = time.perf_counter_ns()
    stdout = p.stdout.read().decode("utf-8", errors="replace")
    stderr = p.stderr.read().decode("utf-8", errors="replace")
    p.stdout.close()
    p.stderr.close()

    if os.WIFSIGNALED(status):
        return None, f"killed by signal {os.WTERMSIG(status)}: {stderr.strip()}"
    rc = os.WEXITSTATUS(status)
    if rc != 0:
        return None, f"rc={rc}: {stderr.strip() or stdout.strip()}"

    kv = {m.group(1): m.group(2) for m in re.finditer(r"([a-zA-Z0-9_]+)=([^\s]+)", stdout)}
    if "time_ms" not in kv or "checksum" not in kv:
        return None, f"bad output format: {stdout.strip()}"

    rss_kb = int(kv["rss_kb"]) if "rss_kb" in kv else int(rusage.ru_maxrss)
    ipc = float(kv["ipc"]) if "ipc" in kv else None
    p50_us = float(kv["p50_us"]) if "p50_us" in kv else None
    p99_us = float(kv["p99_us"]) if "p99_us" in kv else None
    p999_us = float(kv["p999_us"]) if "p999_us" in kv else None

    return {
        "time_ms": float(kv["time_ms"]),
        "wall_ms": (t1 - t0) / 1e6,
        "checksum": int(kv["checksum"]),
        "rss_kb": rss_kb,
        "ipc": ipc,
        "p50_us": p50_us,
        "p99_us": p99_us,
        "p999_us": p999_us,
        "stdout": stdout.strip(),
    }, None


def summarize_samples(samples_ms, samples_rss, samples_ipc, samples_p50=None, samples_p99=None, samples_p999=None):
    s = sorted(samples_ms)
    n = len(s)
    q1 = s[n // 4] if n >= 4 else s[0]
    q3 = s[(3 * n) // 4] if n >= 4 else s[-1]
    ipcs = [x for x in samples_ipc if x is not None]
    out = {
        "median_ms": statistics.median(s),
        "mean_ms": statistics.mean(s),
        "min_ms": min(s),
        "max_ms": max(s),
        "stddev_ms": statistics.stdev(s) if n > 1 else 0.0,
        "iqr_ms": q3 - q1,
        "samples_ms": samples_ms,
        "median_rss_kb": int(statistics.median(samples_rss)),
        "max_rss_kb": max(samples_rss),
        "median_ipc": round(statistics.median(ipcs), 2) if ipcs else None,
    }
    p50s = [x for x in (samples_p50 or []) if x is not None]
    p99s = [x for x in (samples_p99 or []) if x is not None]
    p999s = [x for x in (samples_p999 or []) if x is not None]
    if p50s:
        out["median_p50_us"] = round(statistics.median(p50s), 2)
    if p99s:
        out["median_p99_us"] = round(statistics.median(p99s), 2)
    if p999s:
        out["median_p999_us"] = round(statistics.median(p999s), 2)
    return out


def gmean(vals):
    vals = [v for v in vals if v is not None and v > 0]
    if not vals:
        return None
    return math.exp(sum(math.log(v) for v in vals) / len(vals))


def main():
    ap = argparse.ArgumentParser(description="Run FicshScript comprehensive 6-language benchmark suite")
    ap.add_argument("--ficshc", default=str(ROOT / "build" / "ficshc"))
    ap.add_argument("--workloads", default="", help="Comma-separated workload IDs (default: all)")
    ap.add_argument("--configs", default="", help="Comma-separated config IDs (default: all)")
    ap.add_argument("--trials", type=int, default=5, help="Number of timed interleaved rounds")
    ap.add_argument("--compile-reps", type=int, default=3, help="Compile timing repetitions")
    ap.add_argument("--smoke", action="store_true", help="Compile + validate checksums only (1 trial)")
    ap.add_argument("--out-prefix", default=str(ROOT / "benchmarks" / "results" / "26.3.0.0_ryzen7700x_full"))
    args = ap.parse_args()

    manifest = json.loads(MANIFEST_PATH.read_text())
    sys_info = detect_cpu_info()
    comp_info = detect_compilers(Path(args.ficshc))

    wl_filter = set(args.workloads.split(",")) if args.workloads else None
    cfg_filter = set(args.configs.split(",")) if args.configs else None
    trials = 1 if args.smoke else args.trials
    comp_reps = 1 if args.smoke else args.compile_reps

    workloads = [w for w in manifest["workloads"] if not wl_filter or w["id"] in wl_filter]
    build_root = ROOT / "build" / "suite"
    build_root.mkdir(parents=True, exist_ok=True)
    fsprof_path = ensure_fsprof(args.ficshc, build_root)

    print(f"FicshScript Comprehensive Suite | CPU: {sys_info['cpu']} ({sys_info['physical_cores']}P/{sys_info['logical_cpus']}L, gov={sys_info['governor']})")
    print(f"Pinning: ST=[{sys_info['pin_single']}], MT=[{sys_info['pin_mt']}] | trials={trials}, compile_reps={comp_reps} | fsprof={'yes' if fsprof_path else 'no'}")
    print("-" * 100)

    results_wls = []
    any_error = False

    for wl in workloads:
        wid = wl["id"]
        wl_dir = SUITE_DIR / wid
        out_dir = build_root / wid
        out_dir.mkdir(parents=True, exist_ok=True)
        pin = sys_info["pin_mt"] if wl["mt"] else sys_info["pin_single"]

        cfgs = [c for c in build_configs(wl["arch"]) if not cfg_filter or c["id"] in cfg_filter]
        print(f"\n=== [{wl['category']}] {wid}: {wl['title']} (pin={pin}) ===", flush=True)

        compiled = []
        cfg_records = {}
        ref_chk = None

        for cfg in cfgs:
            cid = cfg["id"]
            src = src_for_lang(wl_dir, cfg["lang"])
            bin_path = out_dir / cid
            cmd = cfg["cmd_fn"](args.ficshc, src, bin_path)
            cwd = str(wl_dir) if cfg.get("cwd_src") else cfg["cwd"]
            if wl.get("multi_module", False):
                if cfg["lang"] == "c":
                    c_srcs = ["-I", str(wl_dir), str(wl_dir / "bench.c")] + sorted(
                        str(p) for p in (wl_dir / "c_mods").glob("*.c")
                    )
                    idx = cmd.index(str(src))
                    cmd = cmd[:idx] + c_srcs + cmd[idx + 1:]
                elif cfg["lang"] == "go":
                    cmd = ["go", "build", "-o", str(bin_path), "./go_app"]
                    cwd = str(wl_dir)
                elif cfg["lang"] == "v":
                    idx = cmd.index(str(src))
                    cmd = cmd[:idx] + [str(wl_dir / "v_app")] + cmd[idx + 1:]

            comp_stats, err = measure_compile(cmd, cwd, cfg["env"], comp_reps)
            if err:
                print(f"  [FAIL compile] {cid:12s}: {err}", flush=True)
                any_error = True
                cfg_records[cid] = {"id": cid, "label": cfg["label"], "lang": cfg["lang"], "safety": cfg["safety"], "error": err}
                continue

            bin_bytes = bin_path.stat().st_size
            # Warmup + checksum validation
            wres, werr = run_binary(bin_path, pin, fsprof_path)
            if werr:
                print(f"  [FAIL run]     {cid:12s}: {werr}", flush=True)
                any_error = True
                cfg_records[cid] = {"id": cid, "label": cfg["label"], "lang": cfg["lang"], "safety": cfg["safety"], "error": werr}
                continue

            if cid == "clang_o3" or ref_chk is None:
                if cid == "clang_o3" or not any(c["id"] == "clang_o3" for c in cfgs):
                    ref_chk = wres["checksum"]

            compiled.append((cfg, bin_path, comp_stats, bin_bytes, wres))

        # Prefer clang_o3 checksum as reference if compiled
        for cfg, _, _, _, wres in compiled:
            if cfg["id"] == "clang_o3":
                ref_chk = wres["checksum"]
                break

        valid_runs = []
        for cfg, bin_path, comp_stats, bin_bytes, wres in compiled:
            cid = cfg["id"]
            diff = abs(wres["checksum"] - ref_chk) if ref_chk is not None else 0
            if diff > wl["float_tol"]:
                msg = f"checksum mismatch: got {wres['checksum']} vs ref {ref_chk} (tol={wl['float_tol']})"
                print(f"  [FAIL chk]     {cid:12s}: {msg}", flush=True)
                any_error = True
                cfg_records[cid] = {"id": cid, "label": cfg["label"], "lang": cfg["lang"], "safety": cfg["safety"], "error": msg}
                continue
            valid_runs.append((cfg, bin_path, comp_stats, bin_bytes, wres["checksum"]))

        # Timed interleaved alternating rounds
        time_samples = {cfg["id"]: [] for cfg, _, _, _, _ in valid_runs}
        rss_samples = {cfg["id"]: [] for cfg, _, _, _, _ in valid_runs}
        ipc_samples = {cfg["id"]: [] for cfg, _, _, _, _ in valid_runs}
        p50_samples = {cfg["id"]: [] for cfg, _, _, _, _ in valid_runs}
        p99_samples = {cfg["id"]: [] for cfg, _, _, _, _ in valid_runs}
        p999_samples = {cfg["id"]: [] for cfg, _, _, _, _ in valid_runs}

        for r in range(trials):
            order = valid_runs if (r % 2 == 0) else list(reversed(valid_runs))
            for cfg, bin_path, _, _, chk in order:
                cid = cfg["id"]
                tres, terr = run_binary(bin_path, pin, fsprof_path)
                if terr:
                    print(f"  [FAIL trial]   {cid:12s}: {terr}", flush=True)
                    any_error = True
                    continue
                time_samples[cid].append(tres["time_ms"])
                rss_samples[cid].append(tres["rss_kb"])
                ipc_samples[cid].append(tres["ipc"])
                p50_samples[cid].append(tres["p50_us"])
                p99_samples[cid].append(tres["p99_us"])
                p999_samples[cid].append(tres["p999_us"])

        for cfg, bin_path, comp_stats, bin_bytes, chk in valid_runs:
            cid = cfg["id"]
            rt = summarize_samples(
                time_samples[cid], rss_samples[cid], ipc_samples[cid],
                p50_samples[cid], p99_samples[cid], p999_samples[cid],
            )
            cfg_records[cid] = {
                "id": cid,
                "label": cfg["label"],
                "lang": cfg["lang"],
                "safety": cfg["safety"],
                "checksum": chk,
                "binary_bytes": bin_bytes,
                "compile": comp_stats,
                "runtime": rt,
            }

        clang_med = cfg_records.get("clang_o3", {}).get("runtime", {}).get("median_ms")
        for cfg in cfgs:
            rec = cfg_records.get(cfg["id"], {})
            if "error" in rec:
                continue
            med = rec["runtime"]["median_ms"]
            ratio_s = f"{med / clang_med:.2f}x" if clang_med else "-"
            print(
                f"  {cfg['id']:12s} | {med:8.3f} ms ({ratio_s:>6s}) | compile={rec['compile']['median_ms']:6.1f} ms | "
                f"bin={rec['binary_bytes']:8d} B | rss={rec['runtime']['median_rss_kb']:6d} KB | chk={rec['checksum']}",
                flush=True,
            )

        results_wls.append({
            "id": wid,
            "category": wl["category"],
            "title": wl["title"],
            "short": wl["short"],
            "arch": wl["arch"],
            "mt": wl["mt"],
            "notes": wl["notes"],
            "results": [cfg_records[c["id"]] for c in cfgs if c["id"] in cfg_records],
        })

    # Compute category and grand geometric means relative to clang_o3
    all_cfg_ids = [c["id"] for c in build_configs("baseline")]
    cat_summary = {}
    for cat in manifest["categories"]:
        cid_cat = cat["id"]
        cat_wls = [w for w in results_wls if w["category"] == cid_cat]
        cat_summary[cid_cat] = {}
        for cfg_id in all_cfg_ids:
            ratios = []
            for w in cat_wls:
                rec = next((r for r in w["results"] if r["id"] == cfg_id and "runtime" in r), None)
                ref = next((r for r in w["results"] if r["id"] == "clang_o3" and "runtime" in r), None)
                if rec and ref and ref["runtime"]["median_ms"] > 0:
                    ratios.append(rec["runtime"]["median_ms"] / ref["runtime"]["median_ms"])
            cat_summary[cid_cat][cfg_id] = gmean(ratios)

    grand_summary = {}
    for cfg_id in all_cfg_ids:
        cat_gms = [cat_summary[cat["id"]].get(cfg_id) for cat in manifest["categories"]]
        grand_summary[cfg_id] = gmean(cat_gms)

    out_prefix = Path(args.out_prefix)
    out_prefix.parent.mkdir(parents=True, exist_ok=True)
    json_path = Path(f"{out_prefix}.json")
    csv_path = Path(f"{out_prefix}.csv")

    payload = {
        "schema_version": 1,
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "system": sys_info,
        "compilers": comp_info,
        "trials": trials,
        "compile_reps": comp_reps,
        "categories": manifest["categories"],
        "workloads": results_wls,
        "category_geomean_vs_clang_o3": cat_summary,
        "grand_geomean_vs_clang_o3": grand_summary,
    }
    json_path.write_text(json.dumps(payload, indent=2))

    with csv_path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow([
            "workload", "category", "arch", "mt", "config_id", "lang", "safety",
            "median_ms", "min_ms", "max_ms", "stddev_ms", "iqr_ms",
            "compile_median_ms", "binary_bytes", "median_rss_kb", "checksum", "error",
        ])
        for wl in results_wls:
            for r in wl["results"]:
                if "error" in r:
                    w.writerow([wl["id"], wl["category"], wl["arch"], wl["mt"], r["id"], r["lang"], r["safety"],
                                "", "", "", "", "", "", "", "", "", r["error"]])
                else:
                    rt = r["runtime"]
                    w.writerow([
                        wl["id"], wl["category"], wl["arch"], wl["mt"], r["id"], r["lang"], r["safety"],
                        f"{rt['median_ms']:.4f}", f"{rt['min_ms']:.4f}", f"{rt['max_ms']:.4f}",
                        f"{rt['stddev_ms']:.4f}", f"{rt['iqr_ms']:.4f}",
                        f"{r['compile']['median_ms']:.3f}", r["binary_bytes"],
                        rt["median_rss_kb"], r["checksum"], "",
                    ])

    print("\n" + "=" * 100)
    print(f"Wrote {json_path} and {csv_path}")
    print("Grand Geomean vs Clang -O3 (equal-weighted across categories):")
    for cfg_id in all_cfg_ids:
        gm = grand_summary.get(cfg_id)
        if gm is not None:
            print(f"  {cfg_id:12s}: {gm:.3f}x")

    if any_error:
        sys.exit(2)


if __name__ == "__main__":
    main()
