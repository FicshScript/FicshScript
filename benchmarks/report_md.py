#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Generate a comprehensive Markdown report from full-suite JSON benchmark results."""

import argparse
import json
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def get_rec(wl: dict, cid: str):
    for r in wl["results"]:
        if r["id"] == cid and "runtime" in r:
            return r
    return None


def fmt_ms(v):
    if v is None:
        return "-"
    if v >= 100:
        return f"{v:.1f}"
    if v >= 10:
        return f"{v:.2f}"
    return f"{v:.3f}"


def fmt_ratio(v):
    if v is None:
        return "-"
    return f"{v:.2f}x"


def main():
    ap = argparse.ArgumentParser(description="Generate Markdown report from benchmark JSON")
    ap.add_argument("--input", default=str(ROOT / "benchmarks" / "results" / "26.2.1.3_ryzen7700x_full.json"))
    ap.add_argument("--output", default=str(ROOT / "benchmarks" / "results" / "26.2.1.3_ryzen7700x_report.md"))
    args = ap.parse_args()

    data = json.loads(Path(args.input).read_text())
    sys_info = data["system"]
    comp_info = data["compilers"]
    cats = data["categories"]
    wls = data["workloads"]
    cat_gms = data["category_geomean_vs_clang_o3"]
    grand_gms = data["grand_geomean_vs_clang_o3"]

    lines = []
    lines.append("# FicshScript Comprehensive Multi-Language Benchmark Report")
    lines.append("")
    lines.append(f"- **Timestamp (UTC)**: `{data['timestamp_utc']}`")
    lines.append(f"- **Host**: `{sys_info['cpu']}` ({sys_info['physical_cores']}P / {sys_info['logical_cpus']}L, governor=`{sys_info['governor']}`, `{sys_info['os']}`)")
    lines.append(f"- **Pinning**: Single-threaded `taskset -c {sys_info['pin_single']}`, Multithreaded `taskset -c {sys_info['pin_mt']}`")
    lines.append(f"- **Trials**: Interleaved alternating round-robin, `n = {data['trials']}` timed rounds after warmup")
    lines.append("- **Toolchains**:")
    for k, v in comp_info.items():
        lines.append(f"  - `{k}`: `{v['version']}`")
    lines.append("")

    # 1. Category & Grand Geometric Means
    key_cfgs = [
        ("fs_fast", "FS -O2 fast"),
        ("fs_o3_fast", "FS -O3 fast"),
        ("fs_strict", "FS -O2 strict"),
        ("fs_prov", "FS -O2 prov"),
        ("fs_off", "FS -O2 off"),
        ("gcc_o3", "GCC -O3"),
        ("clang_o3", "Clang -O3"),
        ("rust_o3", "Rust -O3 (safe)"),
        ("go", "Go 1.27"),
        ("v_prod", "V -prod"),
        ("gcc_asan", "GCC ASan+UBSan"),
        ("clang_asan", "Clang ASan+UBSan"),
    ]
    lines.append("## 1. Category & Grand Geometric Means (Relative to Clang -O3 = 1.00x, Lower Is Faster)")
    lines.append("")
    hdr = "| Category | " + " | ".join(lbl for _, lbl in key_cfgs) + " |"
    sep = "|---|" + "|".join("---:" for _ in key_cfgs) + "|"
    lines.append(hdr)
    lines.append(sep)
    for c in cats:
        row = [c["title"]]
        for cid, _ in key_cfgs:
            row.append(fmt_ratio(cat_gms[c["id"]].get(cid)))
        lines.append("| " + " | ".join(row) + " |")
    grand_row = ["**Grand Geomean (Equal Cat Weight)**"]
    for cid, _ in key_cfgs:
        v = grand_gms.get(cid)
        grand_row.append(f"**{fmt_ratio(v)}**" if v is not None else "-")
    lines.append("| " + " | ".join(grand_row) + " |")
    lines.append("")

    # 2. Full N-Workload Runtime Table (ms)
    n_wls = len(wls)
    lines.append(f"## 2. Full {n_wls}-Workload Runtime Matrix (Median ms — Lower Is Faster)")
    lines.append("")
    rt_cfgs = [
        ("fs_fast", "FS fast"),
        ("fs_strict", "FS strict"),
        ("fs_prov", "FS prov"),
        ("fs_off", "FS off"),
        ("gcc_o3", "GCC -O3"),
        ("clang_o3", "Clang -O3"),
        ("rust_o3", "Rust -O3"),
        ("go", "Go"),
        ("v_prod", "V -prod"),
        ("gcc_asan", "GCC ASan"),
        ("clang_asan", "Clang ASan"),
    ]
    lines.append("| Workload | " + " | ".join(lbl for _, lbl in rt_cfgs) + " |")
    lines.append("|---|" + "|".join("---:" for _ in rt_cfgs) + "|")
    for w in wls:
        row = [f"`{w['short']}`"]
        for cid, _ in rt_cfgs:
            rec = get_rec(w, cid)
            row.append(fmt_ms(rec["runtime"]["median_ms"]) if rec else "FAIL")
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")

    # 3. Relative Ratio vs Safe Rust
    lines.append("## 3. FicshScript vs Safe Rust & C (Ratio vs Clang -O3 = 1.00x)")
    lines.append("")
    lines.append("| Workload | FS -O2 fast | FS -O2 strict | FS -O2 off | Rust -O3 (safe) | Go 1.27 | V -prod | GCC -O3 |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for w in wls:
        ref = get_rec(w, "clang_o3")
        ref_ms = ref["runtime"]["median_ms"] if ref else None
        row = [f"`{w['short']}`"]
        for cid in ["fs_fast", "fs_strict", "fs_off", "rust_o3", "go", "v_prod", "gcc_o3"]:
            rec = get_rec(w, cid)
            if rec and ref_ms:
                row.append(fmt_ratio(rec["runtime"]["median_ms"] / ref_ms))
            else:
                row.append("-")
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")

    # 4. DX: Compile Speed, Binary Size, Peak RSS
    lines.append(f"## 4. Developer Experience & Footprint (Mean Across All {n_wls} Workloads)")
    lines.append("")
    lines.append("| Configuration | Mean Compile (ms) | Median Compile (ms) | Mean Binary (KB) | Median Peak RSS (MB) | Max Peak RSS (MB) |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    all_cfgs = [
        ("fs_off", "FicshScript -O2 (off)"),
        ("fs_fast", "FicshScript -O2 (fast)"),
        ("fs_o3_fast", "FicshScript -O3 (fast)"),
        ("fs_strict", "FicshScript -O2 (strict)"),
        ("fs_prov", "FicshScript -O2 (provenance)"),
        ("gcc_o2", "GCC 16.2 -O2"),
        ("gcc_o3", "GCC 16.2 -O3"),
        ("gcc_asan", "GCC 16.2 -O2 ASan+UBSan"),
        ("clang_o2", "Clang 23.1 -O2"),
        ("clang_o3", "Clang 23.1 -O3"),
        ("clang_asan", "Clang 23.1 -O2 ASan+UBSan"),
        ("rust_o3", "Rust 1.100 -O3 (safe)"),
        ("go", "Go 1.27"),
        ("v_prod", "V 0.5.2 -prod"),
    ]
    for cid, lbl in all_cfgs:
        comp_vals, sz_vals, rss_vals = [], [], []
        for w in wls:
            rec = get_rec(w, cid)
            if rec:
                comp_vals.append(rec["compile"]["median_ms"])
                sz_vals.append(rec["binary_bytes"] / 1024.0)
                rss_vals.append(rec["runtime"]["median_rss_kb"] / 1024.0)
        if comp_vals:
            med_rss = np.median(rss_vals)
            med_s = "<0.25" if med_rss == 0 else f"{med_rss:.1f}"
            lines.append(
                f"| {lbl} | {np.mean(comp_vals):.1f} | {np.median(comp_vals):.1f} | "
                f"{np.mean(sz_vals):.1f} | {med_s} | {np.max(rss_vals):.1f} |"
            )
    lines.append("")
    lines.append("> **Note on Peak RSS (`<0.25 MB`)**: Measured via `fsprof` (`wait4` `ru_maxrss`). On Linux with `SPLIT_RSS_COUNTING`, static zero-libc binaries that fault fewer than 64 pages (`256 KB`) before exiting report `ru_maxrss = 0`.")
    lines.append("")

    # Optional Tail Latency Table (for workloads reporting p50/p99/p999_us)
    lat_wls = [w for w in wls if any("median_p50_us" in r.get("runtime", {}) for r in w["results"])]
    sec_idx = 5
    if lat_wls:
        lines.append(f"## {sec_idx}. Tail Latency Percentiles (µs, Lower Is Better)")
        lines.append("")
        for lw in lat_wls:
            lines.append(f"### `{lw['id']}` — {lw['title']}")
            lines.append("")
            lines.append("| Configuration | Median Total (ms) | p50 (µs) | p99 (µs) | p99.9 (µs) |")
            lines.append("|---|---:|---:|---:|---:|")
            for cid, lbl in all_cfgs:
                rec = get_rec(lw, cid)
                if rec and "median_p50_us" in rec["runtime"]:
                    rt = rec["runtime"]
                    lines.append(
                        f"| {lbl} | {fmt_ms(rt['median_ms'])} | {rt['median_p50_us']:.2f} | "
                        f"{rt.get('median_p99_us', 0.0):.2f} | {rt.get('median_p999_us', 0.0):.2f} |"
                    )
            lines.append("")
        sec_idx += 1

    lines.append(f"## {sec_idx}. Methodology Notes & Caveats")
    lines.append("")
    for w in wls:
        lines.append(f"- **`{w['id']}`**: {w['notes']}")
    lines.append("")

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n")
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
