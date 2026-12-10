#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Unified cross-version (26.1.0.1 -> 26.1.2.2 -> 26.1.3.2 -> 26.2.0.0 -> 26.2.1.0 -> 26.2.1.3 -> 26.3.0.0 -> 26.3.1.0) and
6-toolchain (FicshScript, GCC, Clang, Rust, Go, V) 36-workload benchmark suite.
"""

import argparse
import csv
import hashlib
import json
import math
import os
import platform
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITE_DIR = ROOT / "benchmarks" / "suite"
MANIFEST_PATH = SUITE_DIR / "manifest.json"
LEGACY_GIT_REV = "afd68ac"

DEFAULT_VERSIONS = ["26.1.0.1", "26.1.2.2", "26.1.3.2", "26.2.0.0", "26.2.1.0", "26.2.1.3", "26.3.0.0", "26.3.1.0"]
LEGACY_VERSIONS = {"26.1.0.1", "26.1.2.2"}
PRE_26_3_VERSIONS = {"26.1.3.2", "26.2.0.0", "26.2.1.0", "26.2.1.3"}
ORIG_24_MAX = 24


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
    print(f"Fetching SHA-256-verified release v{ver}...", flush=True)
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


def ver_cmd(cmd):
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=10)
        return p.stdout.strip().splitlines()[0] if p.stdout.strip() else "unknown"
    except Exception:
        return "missing"


def detect_compilers(version_bins: dict):
    out = {}
    for ver, exe in version_bins.items():
        out[f"ficshc_{ver}"] = {"path": str(exe), "version": ver_cmd([str(exe), "--version"])}
    out["gcc"] = {"path": shutil.which("gcc"), "version": ver_cmd(["gcc", "--version"])}
    out["clang"] = {"path": shutil.which("clang"), "version": ver_cmd(["clang", "--version"])}
    out["rustc"] = {"path": shutil.which("rustc"), "version": ver_cmd(["rustc", "--version"])}
    out["go"] = {"path": shutil.which("go"), "version": ver_cmd(["go", "version"])}
    out["v"] = {"path": shutil.which("v"), "version": ver_cmd(["v", "--version"])}
    return out


def syntax_pre263(src: str) -> str:
    """Purely syntactic adaptation of 26.3+ source features for 26.1.3.2..26.2.1.3."""
    out = src.replace("[]const ", "[]")
    out = out.replace(
        "let codes: [8]i64 = [200, 200, 200, 201, 204, 400, 404, 500]",
        "var codes: [8]i64\n"
        "    codes[0] = 200; codes[1] = 200; codes[2] = 200; codes[3] = 201\n"
        "    codes[4] = 204; codes[5] = 400; codes[6] = 404; codes[7] = 500",
    )
    return out


def syntax_pre262(src: str) -> str:
    """Purely syntactic adaptation of 26.2+ typed literals for 26.1.0.1 / 26.1.2.2."""
    out = syntax_pre263(src)
    out = re.sub(r"(?<![A-Za-z0-9_])(\d+\.\d+)(f32|f64)\b", r"(\1 as \2)", out)
    out = re.sub(
        r"(?<![A-Za-z0-9_.])(0x[0-9a-fA-F]+|\d+)(u8|u16|u32|u64|i8|i16|i32|i64)\b",
        r"(\1 as \2)",
        out,
    )
    return out


def prepare_legacy_sources(manifest: dict, work_root: Path):
    leg_dir = work_root / "legacy_src"
    pre263_dir = work_root / "compat_pre263"
    leg_new_dir = work_root / "compat_legacy"
    leg_dir.mkdir(parents=True, exist_ok=True)
    pre263_dir.mkdir(parents=True, exist_ok=True)
    leg_new_dir.mkdir(parents=True, exist_ok=True)
    for wl in manifest["workloads"]:
        wid = wl["id"]
        idx_num = int(wid.split("_", 1)[0])
        if idx_num <= ORIG_24_MAX:
            p = subprocess.run(
                ["git", "show", f"{LEGACY_GIT_REV}:benchmarks/suite/{wid}/bench.fsc"],
                cwd=str(ROOT), capture_output=True, text=True, check=True,
            )
            (leg_dir / f"{wid}.fs").write_text(p.stdout)
            if wid == "23_mt_rwlock_atomic":
                # 26.1.0.1 did not yet support `as` casts inside top-level const expressions
                s01 = re.sub(r"^(const\s+\w+):\s*u64\s*=\s*(\d+)\s+as\s+u64$", r"\1 = \2", p.stdout, flags=re.M)
                (leg_dir / f"{wid}_26_1_0_1.fs").write_text(s01)
        else:
            wl_dir = SUITE_DIR / wid
            p263_w = pre263_dir / wid
            p262_w = leg_new_dir / wid
            p263_w.mkdir(parents=True, exist_ok=True)
            p262_w.mkdir(parents=True, exist_ok=True)
            src_txt = (wl_dir / "bench.fsc").read_text()
            (p263_w / "bench.fsc").write_text(syntax_pre263(src_txt))
            (p262_w / "bench.fs").write_text(syntax_pre262(src_txt))
            mods_dir = wl_dir / "mods"
            if mods_dir.is_dir():
                (p263_w / "mods").mkdir(parents=True, exist_ok=True)
                (p262_w / "mods").mkdir(parents=True, exist_ok=True)
                for mf in mods_dir.glob("*.fsc"):
                    mtxt = mf.read_text()
                    (p263_w / "mods" / mf.name).write_text(syntax_pre263(mtxt))
                    (p262_w / "mods" / (mf.stem + ".fs")).write_text(syntax_pre262(mtxt))


def ver_slug(ver: str) -> str:
    return "fs_" + ver.replace(".", "_")


def build_configs(arch: str, versions: list, version_bins: dict, work_root: Path, local_versions: set = None):
    fs_cpu = "--cpu=x86-64-v3" if arch == "v3" else "--cpu=baseline"
    c_march = "-march=x86-64-v3" if arch == "v3" else "-march=x86-64"
    rust_cpu = "x86-64-v3" if arch == "v3" else "x86-64"
    go_amd64 = "v3" if arch == "v3" else "v1"
    local_versions = local_versions or set()

    cfgs = []
    latest_ver = versions[-1]
    for ver in versions:
        slug = ver_slug(ver)
        exe = str(version_bins[ver]) if ver in version_bins else ""
        is_legacy = ver in LEGACY_VERSIONS
        extra_audit = ["--no-mem-audit"] if is_legacy else []
        if ver in local_versions:
            iso_cwd = str(ROOT)
        else:
            iso_cwd = str(work_root / f"cwd_{ver}")
            Path(iso_cwd).mkdir(parents=True, exist_ok=True)

        modes = [
            ("fast", "-O2", "fast", f"FicshScript {ver} -O2 (fast)"),
            ("strict", "-O2", "strict", f"FicshScript {ver} -O2 (strict)"),
            ("prov", "-O2", "provenance", f"FicshScript {ver} -O2 (provenance)"),
            ("off", "-O2", "unchecked", f"FicshScript {ver} -O2 (off)"),
        ]
        if ver == latest_ver:
            modes.insert(1, ("o3_fast", "-O3", "fast", f"FicshScript {ver} -O3 (fast)"))
            modes.insert(2, ("verified", "-O2", "verified", f"FicshScript {ver} -O2 (verified)"))

        for mid, opt_flag, safety, label in modes:
            mem_flag = "--memory=off" if mid == "off" else f"--memory={safety}"
            cfgs.append({
                "id": f"{slug}_{mid}",
                "lang": "ficsh",
                "fs_ver": ver,
                "mode": mid,
                "label": label,
                "safety": safety,
                "cmd_fn": lambda s, o, _e=exe, _opt=opt_flag, _cpu=fs_cpu, _m=mem_flag, _ea=extra_audit:
                    [_e, _opt, _cpu, _m, *_ea, str(s), "-o", str(o)],
                "cwd": iso_cwd,
                "env": None,
            })

    cfgs.extend([
        {"id": "gcc_o2", "lang": "c", "label": "GCC 16.2 -O2", "safety": "unchecked",
         "cmd_fn": lambda s, o: ["gcc", "-O2", c_march, str(s), "-lm", "-pthread", "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "gcc_o3", "lang": "c", "label": "GCC 16.2 -O3", "safety": "unchecked",
         "cmd_fn": lambda s, o: ["gcc", "-O3", c_march, str(s), "-lm", "-pthread", "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "gcc_asan", "lang": "c", "label": "GCC 16.2 -O2 ASan+UBSan", "safety": "asan_ubsan",
         "cmd_fn": lambda s, o: ["gcc", "-O2", c_march, "-fsanitize=address,undefined", str(s), "-lm", "-pthread", "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "clang_o2", "lang": "c", "label": "Clang 23.1 -O2", "safety": "unchecked",
         "cmd_fn": lambda s, o: ["clang", "-O2", c_march, str(s), "-lm", "-pthread", "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "clang_o3", "lang": "c", "label": "Clang 23.1 -O3", "safety": "unchecked",
         "cmd_fn": lambda s, o: ["clang", "-O3", c_march, str(s), "-lm", "-pthread", "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "clang_asan", "lang": "c", "label": "Clang 23.1 -O2 ASan+UBSan", "safety": "asan_ubsan",
         "cmd_fn": lambda s, o: ["clang", "-O2", c_march, "-fsanitize=address,undefined", str(s), "-lm", "-pthread", "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "rust_o3", "lang": "rust", "label": "Rust 1.100 -O3 (safe)", "safety": "rust_safe",
         "cmd_fn": lambda s, o: ["rustc", "--edition", "2021", "-C", "opt-level=3", "-C", "panic=abort", "-C", f"target-cpu={rust_cpu}", str(s), "-o", str(o)], "cwd": str(ROOT), "env": None},
        {"id": "go", "lang": "go", "label": "Go 1.27", "safety": "gc_safe",
         "cmd_fn": lambda s, o: ["go", "build", "-o", str(o), str(s)], "cwd_src": True, "env": {"GOAMD64": go_amd64}},
        {"id": "v_prod", "lang": "v", "label": "V 0.5.2 -prod", "safety": "gc_safe",
         "cmd_fn": lambda s, o: ["v", "-prod", "-cc", "gcc", "-cflags", c_march, "-o", str(o), str(s)], "cwd": str(ROOT), "env": None},
    ])
    return cfgs


def src_for_cfg(wl_dir: Path, wid: str, cfg: dict, work_root: Path) -> Path:
    idx_num = int(wid.split("_", 1)[0])
    if cfg["lang"] == "ficsh":
        ver = cfg["fs_ver"]
        if idx_num <= ORIG_24_MAX:
            leg_dir = work_root / "legacy_src"
            if ver == "26.1.0.1" and wid == "23_mt_rwlock_atomic":
                return leg_dir / f"{wid}_26_1_0_1.fs"
            if ver in LEGACY_VERSIONS:
                return leg_dir / f"{wid}.fs"
            return wl_dir / "bench.fsc"
        else:
            if ver in LEGACY_VERSIONS:
                return work_root / "compat_legacy" / wid / "bench.fs"
            if ver in PRE_26_3_VERSIONS:
                return work_root / "compat_pre263" / wid / "bench.fsc"
            return wl_dir / "bench.fsc"
    ext = {"c": "c", "rust": "rs", "go": "go", "v": "v"}[cfg["lang"]]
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


def run_binary(bin_path: Path, pin_cpus: str, fsprof_path: str = None, timeout_s: float = 25.0):
    has_taskset = shutil.which("taskset") is not None
    inner = [fsprof_path, str(bin_path)] if fsprof_path else [str(bin_path)]
    cmd = (["taskset", "-c", pin_cpus] + inner) if has_taskset else inner
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    timed_out = [False]

    def _kill():
        timed_out[0] = True
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass

    timer = threading.Timer(timeout_s, _kill)
    timer.start()
    t0 = time.perf_counter_ns()
    try:
        _, status, rusage = os.wait4(p.pid, 0)
    except Exception as exc:
        timer.cancel()
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except Exception:
            pass
        return None, f"wait4 error: {exc}"
    finally:
        timer.cancel()
    t1 = time.perf_counter_ns()
    if timed_out[0]:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except Exception:
            pass
        p.stdout.close()
        p.stderr.close()
        return None, f"timeout (>{timeout_s:.0f}s)"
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
    for key, arr in [("median_p50_us", samples_p50), ("median_p99_us", samples_p99), ("median_p999_us", samples_p999)]:
        vals = [x for x in (arr or []) if x is not None]
        if vals:
            out[key] = round(statistics.median(vals), 2)
    return out


def gmean(vals):
    vals = [v for v in vals if v is not None and v > 0]
    if not vals:
        return None
    return math.exp(sum(math.log(v) for v in vals) / len(vals))


def compute_geomeans(results_wls, categories, all_cfg_ids, allowed_wids=None):
    cat_summary = {}
    for cat in categories:
        cid_cat = cat["id"]
        cat_wls = [w for w in results_wls if w["category"] == cid_cat and (allowed_wids is None or w["id"] in allowed_wids)]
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
        cat_gms = [cat_summary[cat["id"]].get(cfg_id) for cat in categories]
        grand_summary[cfg_id] = gmean(cat_gms)
    return cat_summary, grand_summary


def main():
    ap = argparse.ArgumentParser(description="Run unified FicshScript evolution + 6-language 36-workload suite")
    ap.add_argument("--versions", default=",".join(DEFAULT_VERSIONS))
    ap.add_argument("--local-version", action="append", default=[],
                    help="Map a version to a local ficshc binary as VER=PATH (e.g. 26.3.1.0=./build/ficshc)")
    ap.add_argument("--merge-from", default="",
                    help="Preserve existing workload/compiler records from a prior evolution JSON")
    ap.add_argument("--only-versions", default="",
                    help="Only compile and run these FicshScript versions (requires --merge-from for other configs)")
    ap.add_argument("--trials", type=int, default=5)
    ap.add_argument("--compile-reps", type=int, default=3)
    ap.add_argument("--timeout", type=float, default=25.0)
    ap.add_argument("--workloads", default="")
    ap.add_argument("--retime-json", default="", help="Reuse already-compiled binaries and compile stats from an existing JSON")
    ap.add_argument("--out-prefix", default=str(ROOT / "benchmarks" / "results" / "26.3.1.0_ryzen7700x_evolution"))
    args = ap.parse_args()

    prev_compile_map = {}
    if args.retime_json:
        prev_data = json.loads(Path(args.retime_json).read_text())
        for pw in prev_data.get("workloads", []):
            prev_compile_map[pw["id"]] = {r["id"]: r for r in pw.get("results", [])}

    merge_data = None
    merge_map = {}
    if args.merge_from:
        merge_data = json.loads(Path(args.merge_from).read_text())
        for mw in merge_data.get("workloads", []):
            merge_map[mw["id"]] = {r["id"]: r for r in mw.get("results", [])}

    versions = [v.strip() for v in args.versions.split(",") if v.strip()]
    only_versions = {v.strip() for v in args.only_versions.split(",") if v.strip()} if args.only_versions else None
    local_map = {}
    for item in args.local_version:
        if "=" not in item:
            raise ValueError(f"Invalid --local-version {item!r}, expected VER=PATH")
        lver, lpath = item.split("=", 1)
        local_map[lver.strip()] = Path(lpath.strip()).resolve()
    local_versions = set(local_map.keys())

    manifest = json.loads(MANIFEST_PATH.read_text())
    sys_info = detect_cpu_info()

    rel_dir = ROOT / "build" / "bench_releases"
    work_root = ROOT / "build" / "bench_evolution"
    work_root.mkdir(parents=True, exist_ok=True)
    leg_dir = work_root / "legacy_src"

    active_versions = [v for v in versions if (only_versions is None or v in only_versions)]
    version_bins = {}
    for ver in active_versions:
        if ver in local_map:
            version_bins[ver] = local_map[ver]
        else:
            dest = fetch_release(ver, rel_dir)
            version_bins[ver] = dest / "ficshc"

    if any(v in LEGACY_VERSIONS or v in PRE_26_3_VERSIONS for v in active_versions):
        prepare_legacy_sources(manifest, work_root)

    if merge_data and only_versions is not None:
        comp_info = dict(merge_data.get("compilers", {}))
        for ver in active_versions:
            exe = version_bins[ver]
            vstr = ver_cmd([str(exe), "--version"])
            if ver in local_versions and f"ficshc {ver} " not in vstr:
                git_sha = ver_cmd(["git", "rev-parse", "--short", "HEAD"])
                vstr = f"ficshc {ver} (local build {git_sha}; {vstr})"
            comp_info[f"ficshc_{ver}"] = {"path": str(exe), "version": vstr}
    else:
        comp_info = detect_compilers(version_bins)

    wl_filter = set(args.workloads.split(",")) if args.workloads else None
    workloads = [w for w in manifest["workloads"] if not wl_filter or w["id"] in wl_filter]
    fsprof_bin_ver = active_versions[-1] if active_versions else versions[-1]
    fsprof_path = ensure_fsprof(str(version_bins[fsprof_bin_ver]), work_root)

    mode_desc = f"ONLY {', '.join(sorted(only_versions))} (merged from {Path(args.merge_from).name})" if only_versions else "ALL"
    print(f"FicshScript Evolution + 6-Language Suite | Versions: {', '.join(versions)} | Run: {mode_desc}")
    print(f"CPU: {sys_info['cpu']} ({sys_info['physical_cores']}P/{sys_info['logical_cpus']}L, gov={sys_info['governor']})")
    print(f"Pinning: ST=[{sys_info['pin_single']}], MT=[{sys_info['pin_mt']}] | trials={args.trials}, compile_reps={args.compile_reps} | fsprof={'yes' if fsprof_path else 'no'}")
    print("-" * 108, flush=True)

    results_wls = []
    for wl in workloads:
        wid = wl["id"]
        wl_dir = SUITE_DIR / wid
        out_dir = work_root / "bins" / wid
        out_dir.mkdir(parents=True, exist_ok=True)
        pin = sys_info["pin_mt"] if wl["mt"] else sys_info["pin_single"]

        cfgs = build_configs(wl["arch"], versions, version_bins, work_root, local_versions)
        print(f"\n=== [{wl['category']}] {wid}: {wl['title']} (pin={pin}) ===", flush=True)

        compiled = []
        cfg_records = {}
        ref_chk = None
        if wid in merge_map and "clang_o3" in merge_map[wid] and "checksum" in merge_map[wid]["clang_o3"]:
            ref_chk = merge_map[wid]["clang_o3"]["checksum"]

        for cfg in cfgs:
            cid = cfg["id"]
            if only_versions is not None and cfg.get("fs_ver") not in only_versions:
                mrec = merge_map.get(wid, {}).get(cid)
                if mrec is not None:
                    cfg_records[cid] = mrec
                else:
                    print(f"  [WARN missing] {cid:20s}: not found in --merge-from", flush=True)
                continue

            src = src_for_cfg(wl_dir, wid, cfg, work_root)
            bin_path = out_dir / cid
            prev_rec = prev_compile_map.get(wid, {}).get(cid)
            if prev_rec and "compile" in prev_rec and bin_path.is_file():
                comp_stats = prev_rec["compile"]
                err = None
            elif prev_rec and "error" in prev_rec and str(prev_rec["error"]).startswith("compile "):
                print(f"  [SKIP/COMPILE] {cid:20s}: {prev_rec['error']} (cached)", flush=True)
                cfg_records[cid] = prev_rec
                continue
            else:
                cmd = cfg["cmd_fn"](src, bin_path)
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
                comp_stats, err = measure_compile(cmd, cwd, cfg["env"], args.compile_reps)
            if err:
                print(f"  [FAIL compile] {cid:20s}: {err}", flush=True)
                cfg_records[cid] = {"id": cid, "label": cfg["label"], "lang": cfg["lang"], "safety": cfg["safety"], "error": err}
                continue

            bin_bytes = bin_path.stat().st_size
            if prev_rec and "error" in prev_rec and str(prev_rec["error"]).startswith("timeout"):
                print(f"  [SKIP/TIMEOUT] {cid:20s}: {prev_rec['error']} (cached)", flush=True)
                cfg_records[cid] = {
                    "id": cid, "label": cfg["label"], "lang": cfg["lang"], "safety": cfg["safety"],
                    "binary_bytes": bin_bytes, "compile": comp_stats, "error": prev_rec["error"],
                }
                continue
            wres, werr = run_binary(bin_path, pin, fsprof_path, timeout_s=args.timeout)
            if werr:
                print(f"  [SKIP/TIMEOUT] {cid:20s}: {werr}", flush=True)
                cfg_records[cid] = {
                    "id": cid, "label": cfg["label"], "lang": cfg["lang"], "safety": cfg["safety"],
                    "binary_bytes": bin_bytes, "compile": comp_stats, "error": werr,
                }
                continue

            if cid == "clang_o3":
                ref_chk = wres["checksum"]
            compiled.append((cfg, bin_path, comp_stats, bin_bytes, wres))

        if ref_chk is None and compiled:
            ref_chk = compiled[0][4]["checksum"]

        valid_runs = []
        for cfg, bin_path, comp_stats, bin_bytes, wres in compiled:
            cid = cfg["id"]
            diff = abs(wres["checksum"] - ref_chk) if ref_chk is not None else 0
            if diff > wl["float_tol"]:
                msg = f"checksum mismatch: got {wres['checksum']} vs ref {ref_chk} (tol={wl['float_tol']})"
                print(f"  [FAIL chk]     {cid:20s}: {msg}", flush=True)
                cfg_records[cid] = {
                    "id": cid, "label": cfg["label"], "lang": cfg["lang"], "safety": cfg["safety"],
                    "binary_bytes": bin_bytes, "compile": comp_stats, "error": msg,
                }
                continue
            valid_runs.append((cfg, bin_path, comp_stats, bin_bytes, wres["checksum"]))

        time_samples = {cfg["id"]: [] for cfg, _, _, _, _ in valid_runs}
        rss_samples = {cfg["id"]: [] for cfg, _, _, _, _ in valid_runs}
        ipc_samples = {cfg["id"]: [] for cfg, _, _, _, _ in valid_runs}
        p50_samples = {cfg["id"]: [] for cfg, _, _, _, _ in valid_runs}
        p99_samples = {cfg["id"]: [] for cfg, _, _, _, _ in valid_runs}
        p999_samples = {cfg["id"]: [] for cfg, _, _, _, _ in valid_runs}
        failed_trial = {}

        for r in range(args.trials):
            order = valid_runs if (r % 2 == 0) else list(reversed(valid_runs))
            for cfg, bin_path, _, _, _ in order:
                cid = cfg["id"]
                if cid in failed_trial:
                    continue
                tres, terr = run_binary(bin_path, pin, fsprof_path, timeout_s=args.timeout)
                if terr:
                    print(f"  [FAIL trial]   {cid:20s}: {terr}", flush=True)
                    failed_trial[cid] = terr
                    continue
                time_samples[cid].append(tres["time_ms"])
                rss_samples[cid].append(tres["rss_kb"])
                ipc_samples[cid].append(tres["ipc"])
                p50_samples[cid].append(tres["p50_us"])
                p99_samples[cid].append(tres["p99_us"])
                p999_samples[cid].append(tres["p999_us"])

        for cfg, bin_path, comp_stats, bin_bytes, chk in valid_runs:
            cid = cfg["id"]
            if cid in failed_trial or not time_samples[cid]:
                cfg_records[cid] = {
                    "id": cid, "label": cfg["label"], "lang": cfg["lang"], "safety": cfg["safety"],
                    "binary_bytes": bin_bytes, "compile": comp_stats, "error": failed_trial.get(cid, "no samples"),
                }
                continue
            rt = summarize_samples(
                time_samples[cid], rss_samples[cid], ipc_samples[cid],
                p50_samples[cid], p99_samples[cid], p999_samples[cid],
            )
            cfg_records[cid] = {
                "id": cid, "label": cfg["label"], "lang": cfg["lang"], "safety": cfg["safety"],
                "checksum": chk, "binary_bytes": bin_bytes, "compile": comp_stats, "runtime": rt,
            }

        clang_med = cfg_records.get("clang_o3", {}).get("runtime", {}).get("median_ms")
        for cfg in cfgs:
            if only_versions is not None and cfg.get("fs_ver") not in only_versions and cfg["id"] != "clang_o3":
                continue
            rec = cfg_records.get(cfg["id"], {})
            if "runtime" not in rec:
                continue
            med = rec["runtime"]["median_ms"]
            ratio_s = f"{med / clang_med:.2f}x" if clang_med else "-"
            print(
                f"  {cfg['id']:20s} | {med:8.3f} ms ({ratio_s:>6s}) | comp={rec['compile']['median_ms']:6.1f} ms | "
                f"bin={rec['binary_bytes']:8d} B | rss={rec['runtime']['median_rss_kb']:6d} KB",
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

    sample_cfgs = build_configs("baseline", versions, version_bins, work_root, local_versions)
    all_cfg_ids = [c["id"] for c in sample_cfgs]
    cfg_meta = {c["id"]: {"label": c["label"], "lang": c["lang"], "safety": c["safety"],
                          "fs_ver": c.get("fs_ver"), "mode": c.get("mode")} for c in sample_cfgs}

    cat_summary, grand_summary = compute_geomeans(results_wls, manifest["categories"], all_cfg_ids)

    # Common subsets for apples-to-apples comparisons across all versions
    common_sets = {}
    common_gms = {}
    for mode in ("fast", "off", "strict", "prov"):
        m_ids = [f"{ver_slug(v)}_{mode}" for v in versions]
        cwids = {
            w["id"] for w in results_wls
            if all(any(r["id"] == cid and "runtime" in r for r in w["results"]) for cid in m_ids)
        }
        common_sets[mode] = sorted(cwids)
        _, gm = compute_geomeans(results_wls, manifest["categories"], all_cfg_ids, cwids)
        common_gms[mode] = gm
    common_strict_wids = common_sets["strict"]
    common_prov_wids = common_sets["prov"]
    grand_common_strict = common_gms["strict"]
    grand_common_prov = common_gms["prov"]

    cfg_stats = {}
    for cid in all_cfg_ids:
        recs = [r for w in results_wls for r in w["results"] if r["id"] == cid]
        ok_recs = [r for r in recs if "runtime" in r]
        comp_vals = [r["compile"]["median_ms"] for r in recs if "compile" in r]
        bin_vals = [r["binary_bytes"] for r in recs if "binary_bytes" in r]
        rss_vals = [r["runtime"]["median_rss_kb"] for r in ok_recs]
        cfg_stats[cid] = {
            "completed": len(ok_recs),
            "total": len(results_wls),
            "mean_compile_ms": round(statistics.mean(comp_vals), 2) if comp_vals else None,
            "median_binary_bytes": int(statistics.median(bin_vals)) if bin_vals else None,
            "median_rss_kb": int(statistics.median(rss_vals)) if rss_vals else None,
            "peak_rss_kb": max(rss_vals) if rss_vals else None,
        }

    out_prefix = Path(args.out_prefix)
    out_prefix.parent.mkdir(parents=True, exist_ok=True)
    json_path = Path(f"{out_prefix}.json")
    csv_path = Path(f"{out_prefix}.csv")

    payload = {
        "schema_version": 2,
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "versions": versions,
        "legacy_git_rev": LEGACY_GIT_REV,
        "system": sys_info,
        "compilers": comp_info,
        "config_meta": cfg_meta,
        "config_stats": cfg_stats,
        "trials": args.trials,
        "compile_reps": args.compile_reps,
        "timeout_s": args.timeout,
        "categories": manifest["categories"],
        "workloads": results_wls,
        "category_geomean_vs_clang_o3": cat_summary,
        "grand_geomean_vs_clang_o3": grand_summary,
        "common_fast_workloads": common_sets["fast"],
        "grand_common_fast_vs_clang_o3": common_gms["fast"],
        "common_off_workloads": common_sets["off"],
        "grand_common_off_vs_clang_o3": common_gms["off"],
        "common_strict_workloads": sorted(common_strict_wids),
        "grand_common_strict_vs_clang_o3": grand_common_strict,
        "common_prov_workloads": sorted(common_prov_wids),
        "grand_common_prov_vs_clang_o3": grand_common_prov,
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
                if "runtime" not in r:
                    w.writerow([wl["id"], wl["category"], wl["arch"], wl["mt"], r["id"], r["lang"], r["safety"],
                                "", "", "", "", "",
                                f"{r['compile']['median_ms']:.3f}" if "compile" in r else "",
                                r.get("binary_bytes", ""), "", "", r.get("error", "")])
                else:
                    rt = r["runtime"]
                    w.writerow([
                        wl["id"], wl["category"], wl["arch"], wl["mt"], r["id"], r["lang"], r["safety"],
                        f"{rt['median_ms']:.4f}", f"{rt['min_ms']:.4f}", f"{rt['max_ms']:.4f}",
                        f"{rt['stddev_ms']:.4f}", f"{rt['iqr_ms']:.4f}",
                        f"{r['compile']['median_ms']:.3f}", r["binary_bytes"],
                        rt["median_rss_kb"], r["checksum"], "",
                    ])

    print("\n" + "=" * 108)
    print(f"Wrote {json_path} and {csv_path}")
    print("Grand Geomean vs Clang 23.1 -O3 (equal category weight, lower = faster):")
    for cid in all_cfg_ids:
        gm = grand_summary.get(cid)
        st = cfg_stats[cid]
        if gm is not None:
            print(f"  {cid:20s} ({st['completed']:2d}/{st['total']}): {gm:.3f}x  | comp={st['mean_compile_ms']} ms | med_rss={st['median_rss_kb']} KB")


if __name__ == "__main__":
    main()
