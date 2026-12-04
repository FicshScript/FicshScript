#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Reproducible cross-version and C-compiler benchmark harness.

Downloads SHA-256-verified historical FicshScript releases from GitHub
(default: 26.1.0.1 and 26.1.1.0) into build/bench_cross/, compiles all
workloads across each FicshScript version (off/fast/strict/provenance at -O2/-O3)
and system GCC/Clang (-O2, -O3, -O2 -fsanitize=address), runs interleaved
alternating-order trials, verifies checksums, and writes raw JSON/CSV results.
"""

import argparse
import csv
import hashlib
import json
import os
import platform
import re
import statistics
import subprocess
import tarfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

WORKLOADS = [
    {
        "id": "bench_simd",
        "title": "SIMD f32x4 Vector Transform (SSE2, 204.8M ops)",
        "short": "SIMD f32x4 (SSE2)",
        "fs_src": ROOT / "benchmarks" / "bench_simd.fsc",
        "c_src": ROOT / "benchmarks" / "bench_simd.c",
        "arch": "baseline",
        "configs": "standard",
    },
    {
        "id": "bench_simd_avx2",
        "title": "SIMD f32x8 Vector Transform (AVX2+FMA, 204.8M ops)",
        "short": "SIMD f32x8 (AVX2)",
        "fs_src": ROOT / "benchmarks" / "bench_simd_avx2.fsc",
        "c_src": ROOT / "benchmarks" / "bench_simd_avx2.c",
        "arch": "v3",
        "configs": "v3",
    },
    {
        "id": "bench_int",
        "title": "Sieve (2M) + Quicksort (200K i64)",
        "short": "Sieve + Quicksort",
        "fs_src": ROOT / "benchmarks" / "bench_int.fsc",
        "c_src": ROOT / "benchmarks" / "bench_int.c",
        "arch": "baseline",
        "configs": "standard",
    },
    {
        "id": "bench_matmul_base",
        "title": "512x512 f32 MatMul (Baseline x86-64, 268.4M FLOPs)",
        "short": "MatMul 512 (Base)",
        "fs_src": ROOT / "benchmarks" / "bench_matmul.fsc",
        "c_src": ROOT / "benchmarks" / "bench_matmul.c",
        "arch": "baseline",
        "configs": "standard",
    },
    {
        "id": "bench_matmul_v3",
        "title": "512x512 f32 MatMul (AVX2 x86-64-v3, 268.4M FLOPs)",
        "short": "MatMul 512 (AVX2)",
        "fs_src": ROOT / "benchmarks" / "bench_matmul.fsc",
        "c_src": ROOT / "benchmarks" / "bench_matmul.c",
        "arch": "v3",
        "configs": "matmul_v3",
    },
    {
        "id": "bench_hash",
        "title": "FNV-1a + IEEE CRC32 (128 MB)",
        "short": "FNV-1a + CRC32",
        "fs_src": ROOT / "benchmarks" / "bench_hash.fsc",
        "c_src": ROOT / "benchmarks" / "bench_hash.c",
        "arch": "baseline",
        "configs": "standard",
    },
    {
        "id": "bench_mem_modes",
        "title": "Memory Allocator + 4M Vec Scan (20K alloc/free)",
        "short": "Alloc + Vec Scan",
        "fs_src": ROOT / "benchmarks" / "bench_mem_modes.fsc",
        "c_src": ROOT / "benchmarks" / "bench_mem_modes.c",
        "arch": "baseline",
        "configs": "standard",
    },
]


def fetch_release(ver: str, rel_dir: Path) -> Path:
    dest_dir = rel_dir / f"ficshscript-{ver}-linux-x86_64"
    exe = dest_dir / "ficshc"
    if exe.is_file() and os.access(exe, os.X_OK):
        return dest_dir
    rel_dir.mkdir(parents=True, exist_ok=True)
    base = f"https://github.com/FicshScript/FicshScript/releases/download/v{ver}"
    arc_name = f"ficshscript-{ver}-linux-x86_64.tar.gz"
    arc_path = rel_dir / arc_name
    sums_path = rel_dir / f"SHA256SUMS-{ver}.txt"
    print(f"Fetching verified release v{ver} from GitHub...", flush=True)
    urllib.request.urlretrieve(f"{base}/{arc_name}", arc_path)
    urllib.request.urlretrieve(f"{base}/SHA256SUMS.txt", sums_path)
    expected = None
    for line in sums_path.read_text().splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[1] == arc_name:
            expected = parts[0]
            break
    if not expected:
        raise RuntimeError(f"SHA-256 entry for {arc_name} not found in SHA256SUMS.txt")
    actual = hashlib.sha256(arc_path.read_bytes()).hexdigest()
    if actual != expected:
        raise RuntimeError(f"SHA-256 mismatch for {arc_name}: {actual} != {expected}")
    with tarfile.open(arc_path, "r:gz") as tf:
        tf.extractall(rel_dir, filter="data")
    exe.chmod(0o755)
    return dest_dir


def build_config_list(cfg_kind: str, fs_keys: list[str], compilers: dict) -> list[dict]:
    cfgs = []
    if cfg_kind == "standard":
        for ver in fs_keys:
            for mode in ["off", "fast", "strict", "provenance"]:
                cfgs.append({
                    "id": f"{ver}_O2_{mode}",
                    "compiler": ver,
                    "opt": "-O2",
                    "mem_mode": mode,
                    "extra_flags": ["--cpu=baseline"],
                    "label": f"{compilers[ver]['label']} -O2 ({mode})",
                })
            for mode in ["off", "fast", "strict"]:
                cfgs.append({
                    "id": f"{ver}_O3_{mode}",
                    "compiler": ver,
                    "opt": "-O3",
                    "mem_mode": mode,
                    "extra_flags": ["--cpu=baseline"],
                    "label": f"{compilers[ver]['label']} -O3 ({mode})",
                })
        for cc in ["gcc", "clang"]:
            if cc not in compilers:
                continue
            cfgs.append({
                "id": f"{cc}_O2", "compiler": cc, "opt": "-O2", "mem_mode": "off",
                "extra_flags": ["-march=x86-64"], "label": f"{compilers[cc]['label']} -O2",
            })
            cfgs.append({
                "id": f"{cc}_O3", "compiler": cc, "opt": "-O3", "mem_mode": "off",
                "extra_flags": ["-march=x86-64"], "label": f"{compilers[cc]['label']} -O3",
            })
            cfgs.append({
                "id": f"{cc}_O2_asan", "compiler": cc, "opt": "-O2", "mem_mode": "asan",
                "extra_flags": ["-march=x86-64", "-fsanitize=address"],
                "label": f"{compilers[cc]['label']} -O2 ASan",
            })
    elif cfg_kind == "v3":
        for ver in fs_keys:
            for mode in ["off", "fast", "strict", "provenance"]:
                cfgs.append({
                    "id": f"{ver}_O2_{mode}", "compiler": ver, "opt": "-O2", "mem_mode": mode,
                    "extra_flags": ["--cpu=x86-64-v3"], "label": f"{compilers[ver]['label']} -O2 v3 ({mode})",
                })
            for mode in ["off", "fast", "strict"]:
                cfgs.append({
                    "id": f"{ver}_O3_{mode}", "compiler": ver, "opt": "-O3", "mem_mode": mode,
                    "extra_flags": ["--cpu=x86-64-v3"], "label": f"{compilers[ver]['label']} -O3 v3 ({mode})",
                })
        for cc in ["gcc", "clang"]:
            if cc not in compilers:
                continue
            cfgs.append({
                "id": f"{cc}_O2", "compiler": cc, "opt": "-O2", "mem_mode": "off",
                "extra_flags": ["-march=x86-64-v3"], "label": f"{compilers[cc]['label']} -O2 v3",
            })
            cfgs.append({
                "id": f"{cc}_O3", "compiler": cc, "opt": "-O3", "mem_mode": "off",
                "extra_flags": ["-march=x86-64-v3"], "label": f"{compilers[cc]['label']} -O3 v3",
            })
            cfgs.append({
                "id": f"{cc}_O2_asan", "compiler": cc, "opt": "-O2", "mem_mode": "asan",
                "extra_flags": ["-march=x86-64-v3", "-fsanitize=address"],
                "label": f"{compilers[cc]['label']} -O2 v3 ASan",
            })
    elif cfg_kind == "matmul_v3":
        for ver in fs_keys:
            for mode in ["off", "fast", "strict", "provenance"]:
                cfgs.append({
                    "id": f"{ver}_O2_{mode}", "compiler": ver, "opt": "-O2", "mem_mode": mode,
                    "extra_flags": ["--cpu=x86-64-v3"], "label": f"{compilers[ver]['label']} -O2 v3 ({mode})",
                })
            for mode in ["off", "fast", "strict"]:
                cfgs.append({
                    "id": f"{ver}_O3_fm_{mode}", "compiler": ver, "opt": "-O3", "mem_mode": mode,
                    "extra_flags": ["--cpu=x86-64-v3", "--fast-math"],
                    "label": f"{compilers[ver]['label']} -O3 v3 fast-math ({mode})",
                })
        for cc in ["gcc", "clang"]:
            if cc not in compilers:
                continue
            cfgs.append({
                "id": f"{cc}_O2", "compiler": cc, "opt": "-O2", "mem_mode": "off",
                "extra_flags": ["-march=x86-64-v3"], "label": f"{compilers[cc]['label']} -O2 v3",
            })
            cfgs.append({
                "id": f"{cc}_O3", "compiler": cc, "opt": "-O3", "mem_mode": "off",
                "extra_flags": ["-march=x86-64-v3"], "label": f"{compilers[cc]['label']} -O3 v3",
            })
            cfgs.append({
                "id": f"{cc}_O3_fm", "compiler": cc, "opt": "-O3", "mem_mode": "off",
                "extra_flags": ["-march=x86-64-v3", "-ffast-math"],
                "label": f"{compilers[cc]['label']} -O3 v3 fast-math",
            })
            cfgs.append({
                "id": f"{cc}_O2_asan", "compiler": cc, "opt": "-O2", "mem_mode": "asan",
                "extra_flags": ["-march=x86-64-v3", "-fsanitize=address"],
                "label": f"{compilers[cc]['label']} -O2 v3 ASan",
            })
    return cfgs


def parse_output(text: str):
    res = {m.group(1): m.group(2) for m in re.finditer(r"([a-zA-Z_]+)=([^\s]+)", text)}
    ms = float(res["time_ms"]) if "time_ms" in res else (float(res["total_ms"]) if "total_ms" in res else None)
    chk = res.get("checksum") or res.get("digest") or ""
    return ms, chk, res


def measure_compile(cmd: list[str], cwd: str, reps: int = 5):
    times = []
    for _ in range(reps):
        t0 = time.perf_counter_ns()
        p = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        t1 = time.perf_counter_ns()
        if p.returncode != 0:
            return None, f"rc={p.returncode}: {p.stderr.strip()}"
        times.append((t1 - t0) / 1e6)
    return {
        "samples_ms": [round(x, 3) for x in times],
        "median_ms": round(statistics.median(times), 3),
        "min_ms": round(min(times), 3),
        "max_ms": round(max(times), 3),
    }, None


def run_binary(bin_path: Path, timeout: int = 90):
    t0 = time.perf_counter_ns()
    p = subprocess.run([str(bin_path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout)
    t1 = time.perf_counter_ns()
    wall_ms = (t1 - t0) / 1e6
    if p.returncode != 0:
        return None, None, None, wall_ms, f"rc={p.returncode}: {p.stderr.strip()}"
    ms, chk, parsed = parse_output(p.stdout)
    return ms, chk, parsed, wall_ms, None


def summarize(samples: list[float]) -> dict:
    s = sorted(samples)
    return {
        "n": len(s),
        "median_ms": round(statistics.median(s), 4),
        "mean_ms": round(statistics.mean(s), 4),
        "min_ms": round(s[0], 4),
        "max_ms": round(s[-1], 4),
        "stddev_ms": round(statistics.stdev(s) if len(s) > 1 else 0.0, 4),
        "samples_ms": [round(x, 4) for x in samples],
    }


def detect_sysinfo(compilers: dict) -> dict:
    cpu = "unknown"
    try:
        for line in subprocess.check_output(["lscpu"], text=True).splitlines():
            if "Model name:" in line:
                cpu = line.split(":", 1)[1].strip()
                break
    except Exception:
        pass
    gov = "unknown"
    gov_p = Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
    if gov_p.is_file():
        gov = gov_p.read_text().strip()
    versions = {}
    for k, v in compilers.items():
        try:
            out = subprocess.check_output([v["exe"], "--version"], cwd=v["cwd"], stderr=subprocess.STDOUT, text=True)
            versions[k] = out.splitlines()[0].strip()
        except Exception as e:
            versions[k] = f"error: {e}"
    return {
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "os": platform.platform(),
        "cpu": cpu,
        "cpu_count": os.cpu_count(),
        "governor": gov,
        "compiler_versions": versions,
    }


def main():
    ap = argparse.ArgumentParser(description="FicshScript cross-version & C-compiler benchmark runner")
    ap.add_argument("--prev-versions", nargs="*", default=["26.1.0.1", "26.1.1.0"],
                    help="Historical GitHub release versions to fetch and compare")
    ap.add_argument("--current", default=str(ROOT / "build" / "ficshc"),
                    help="Path to current ficshc binary")
    ap.add_argument("--current-ver", default="26.1.2.0",
                    help="Version label for current ficshc binary")
    ap.add_argument("--out-prefix", default=str(ROOT / "build" / "bench_cross" / "results"),
                    help="Output path prefix (writes <prefix>.json and <prefix>.csv)")
    args = ap.parse_args()

    work = ROOT / "build" / "bench_cross"
    rel_dir = work / "releases"
    bins_dir = work / "bins"
    bins_dir.mkdir(parents=True, exist_ok=True)

    compilers = {}
    fs_keys = []
    for ver in args.prev_versions:
        d = fetch_release(ver, rel_dir)
        key = f"fs_{ver}"
        fs_keys.append(key)
        compilers[key] = {
            "label": f"FicshScript {ver}",
            "kind": "ficshc",
            "exe": str(d / "ficshc"),
            "cwd": str(d),
        }

    cur_key = f"fs_{args.current_ver}"
    fs_keys.append(cur_key)
    compilers[cur_key] = {
        "label": f"FicshScript {args.current_ver}",
        "kind": "ficshc",
        "exe": str(Path(args.current).resolve()),
        "cwd": str(ROOT),
    }

    for cc, name in [("gcc", "GCC"), ("clang", "Clang")]:
        try:
            v_line = subprocess.check_output([cc, "--version"], text=True).splitlines()[0]
            m = re.search(r"(\d+\.\d+\.\d+)", v_line)
            ver_s = m.group(1) if m else ""
            compilers[cc] = {"label": f"{name} {ver_s}".strip(), "kind": "cc", "exe": cc, "cwd": str(ROOT)}
        except Exception:
            pass

    sys_info = detect_sysinfo(compilers)
    results = {"system": sys_info, "workloads": []}
    csv_rows = []

    for wl in WORKLOADS:
        wid = wl["id"]
        print(f"\n>>> {wid}: {wl['title']}", flush=True)
        cfgs = build_config_list(wl["configs"], fs_keys, compilers)
        compiled = []
        for cfg in cfgs:
            bin_path = bins_dir / f"{wid}__{cfg['id']}"
            comp = compilers[cfg["compiler"]]
            if comp["kind"] == "ficshc":
                cmd = [comp["exe"], cfg["opt"], *cfg["extra_flags"], f"--memory={cfg['mem_mode']}", str(wl["fs_src"]), "-o", str(bin_path)]
            else:
                cmd = [comp["exe"], cfg["opt"], *cfg["extra_flags"], str(wl["c_src"]), "-o", str(bin_path)]
            c_reps = 5 if (cfg["opt"] == "-O2" and wid != "bench_matmul_v3") else 1
            comp_stats, err = measure_compile(cmd, comp["cwd"], reps=c_reps)
            if err:
                compiled.append({**cfg, "build_ok": False, "build_error": err})
                continue
            compiled.append({
                **cfg, "bin_path": bin_path, "build_ok": True,
                "binary_bytes": bin_path.stat().st_size, "compile": comp_stats,
            })

        valid = []
        ref_chk = None
        for e in compiled:
            if not e["build_ok"]:
                continue
            ms, chk, _, _, err = run_binary(e["bin_path"])
            if err or ms is None:
                e["run_ok"] = False
                e["run_error"] = err or "parse error"
                continue
            e["run_ok"] = True
            e["checksum"] = chk
            if ref_chk is None:
                ref_chk = chk
            e["checksum_match"] = (chk == ref_chk)
            e["target_rounds"] = 15 if (wid == "bench_mem_modes" and ms < 5.0) else (7 if ms < 250.0 else (5 if ms < 1200.0 else 3))
            e["samples"], e["churn_samples"], e["scan_samples"], e["wall_samples"] = [], [], [], []
            valid.append(e)

        for bucket in ([e for e in valid if e["target_rounds"] >= 7], [e for e in valid if e["target_rounds"] < 7]):
            max_r = max((e["target_rounds"] for e in bucket), default=0)
            for r in range(max_r):
                order = bucket if (r % 2 == 0) else list(reversed(bucket))
                for e in order:
                    if len(e["samples"]) >= e["target_rounds"]:
                        continue
                    ms, _, parsed, wall_ms, err = run_binary(e["bin_path"])
                    if err is None and ms is not None:
                        e["samples"].append(ms)
                        e["wall_samples"].append(wall_ms)
                        if "churn_ms" in parsed:
                            e["churn_samples"].append(float(parsed["churn_ms"]))
                        if "scan_ms" in parsed:
                            e["scan_samples"].append(float(parsed["scan_ms"]))

        wl_records = []
        for e in compiled:
            rec = {
                "id": e["id"], "compiler": e["compiler"],
                "compiler_label": compilers[e["compiler"]]["label"],
                "opt": e["opt"], "mem_mode": e["mem_mode"],
                "extra_flags": e["extra_flags"], "label": e["label"],
                "build_ok": e["build_ok"],
            }
            if e["build_ok"]:
                rec["binary_bytes"] = e["binary_bytes"]
                rec["compile"] = e["compile"]
            if e.get("run_ok") and e.get("samples"):
                rec["run_ok"] = True
                rec["checksum"] = e["checksum"]
                rec["checksum_match"] = e["checksum_match"]
                rec["runtime"] = summarize(e["samples"])
                rec["wall_median_ms"] = round(statistics.median(e["wall_samples"]), 4)
                if e["churn_samples"]:
                    rec["churn_median_ms"] = round(statistics.median(e["churn_samples"]), 4)
                    rec["scan_median_ms"] = round(statistics.median(e["scan_samples"]), 4)
                print(f"  {rec['id']:28s} | {rec['runtime']['median_ms']:9.3f} ms (sd={rec['runtime']['stddev_ms']:6.3f}, n={rec['runtime']['n']:2d})", flush=True)
                csv_rows.append({
                    "workload": wid, "workload_short": wl["short"], "config_id": rec["id"],
                    "compiler": rec["compiler"], "compiler_label": rec["compiler_label"],
                    "opt": rec["opt"], "mem_mode": rec["mem_mode"], "flags": " ".join(rec["extra_flags"]),
                    "median_ms": rec["runtime"]["median_ms"], "mean_ms": rec["runtime"]["mean_ms"],
                    "min_ms": rec["runtime"]["min_ms"], "max_ms": rec["runtime"]["max_ms"],
                    "stddev_ms": rec["runtime"]["stddev_ms"], "samples_n": rec["runtime"]["n"],
                    "churn_median_ms": rec.get("churn_median_ms", ""),
                    "scan_median_ms": rec.get("scan_median_ms", ""),
                    "compile_median_ms": rec["compile"]["median_ms"],
                    "binary_bytes": rec["binary_bytes"],
                    "checksum": rec["checksum"], "checksum_match": rec["checksum_match"],
                })
            else:
                rec["run_ok"] = False
                rec["run_error"] = e.get("run_error", e.get("build_error"))
            wl_records.append(rec)

        results["workloads"].append({
            "id": wid, "title": wl["title"], "short": wl["short"],
            "arch": wl["arch"], "ref_checksum": ref_chk, "results": wl_records,
        })

    out_prefix = Path(args.out_prefix)
    out_prefix.parent.mkdir(parents=True, exist_ok=True)
    json_path = out_prefix.with_suffix(".json")
    csv_path = out_prefix.with_suffix(".csv")
    json_path.write_text(json.dumps(results, indent=2) + "\n")
    if csv_rows:
        with open(csv_path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(csv_rows[0].keys()))
            w.writeheader()
            w.writerows(csv_rows)
    print(f"\nWrote {json_path} and {csv_path}")


if __name__ == "__main__":
    main()
