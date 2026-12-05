#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Generate a comprehensive Markdown report from cross-version evolution & 6-language benchmark JSON."""

import argparse
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def get_rec(wl: dict, cid: str):
    for r in wl["results"]:
        if r["id"] == cid and "runtime" in r:
            return r
    return None


def fmt_ms(v):
    if v is None:
        return ">20s"
    if v >= 1000:
        return f"{v:.0f}"
    if v >= 100:
        return f"{v:.1f}"
    if v >= 10:
        return f"{v:.2f}"
    return f"{v:.3f}"


def fmt_ratio(v):
    if v is None:
        return "-"
    return f"{v:.2f}x"


def fmt_kb_mb(kb):
    if kb is None:
        return "-"
    return f"{kb / 1024.0:.1f}"


def ver_slug(v: str) -> str:
    return "fs_" + v.replace(".", "_")


def main():
    ap = argparse.ArgumentParser(description="Generate Markdown report from evolution benchmark JSON")
    ap.add_argument("--input", default=str(ROOT / "benchmarks" / "results" / "26.2.0.0_ryzen7700x_evolution.json"))
    ap.add_argument("--output", default=str(ROOT / "benchmarks" / "results" / "26.2.0.0_ryzen7700x_report.md"))
    args = ap.parse_args()

    data = json.loads(Path(args.input).read_text())
    versions = data["versions"]
    sys_info = data["system"]
    comp_info = data["compilers"]
    cats = data["categories"]
    wls = data["workloads"]
    cat_gms = data["category_geomean_vs_clang_o3"]
    grand_gms = data["grand_geomean_vs_clang_o3"]
    cfg_stats = data["config_stats"]
    c22 = data.get("grand_common_strict_vs_clang_o3", {})
    c23 = data.get("grand_common_prov_vs_clang_o3", {})

    iqrs = [
        r["runtime"]["iqr_ms"] / r["runtime"]["median_ms"] * 100.0
        for w in wls for r in w["results"]
        if "runtime" in r and r["runtime"]["median_ms"] > 0
    ]

    lines = []
    lines.append("# FicshScript Cross-Version Evolution & Multi-Language Benchmark Report (`26.2.0.0`)")
    lines.append("")
    lines.append(f"- **Timestamp (UTC)**: `{data['timestamp_utc']}`")
    lines.append(f"- **FicshScript Releases**: {', '.join(f'`v{v}`' for v in versions)}")
    lines.append(f"- **Host**: `{sys_info['cpu']}` ({sys_info['physical_cores']}P / {sys_info['logical_cpus']}L, governor=`{sys_info['governor']}`, `{sys_info['os']}`)")
    lines.append(f"- **Pinning**: Single-threaded `taskset -c {sys_info['pin_single']}`, Multithreaded `taskset -c {sys_info['pin_mt']}`")
    lines.append(f"- **Protocol**: Separate compile phase (`{data['compile_reps']}` reps) followed by interleaved alternating round-robin execution (`n = {data['trials']}` timed rounds after warmup; median IQR/median = `{statistics.median(iqrs):.2f}%` across `{len(iqrs)}` timed cells)")
    lines.append("- **Toolchains**:")
    for k, v in comp_info.items():
        lines.append(f"  - `{k}`: `{v['version']}`")
    lines.append("")

    # 1. Unified Summary Table (all 4 FicshScript versions + all 5 reference languages)
    lines.append("## 1. Unified Summary: FicshScript Evolution & Reference Languages (24 Workloads)")
    lines.append("")
    lines.append("Grand geometric mean across all 6 domains (equal category weight, `Clang 23.1 -O3 = 1.00x`, lower is faster):")
    lines.append("")

    summary_rows = [
        ("fs_26_1_0_1_off",    "FicshScript `26.1.0.1` `-O2 --memory=off`"),
        ("fs_26_1_0_1_fast",   "FicshScript `26.1.0.1` `-O2 --memory=fast`"),
        ("fs_26_1_0_1_strict", "FicshScript `26.1.0.1` `-O2 --memory=strict` *(22/24)*"),
        ("fs_26_1_0_1_prov",   "FicshScript `26.1.0.1` `-O2 --memory=provenance` *(23/24)*"),
        ("fs_26_1_2_2_off",    "FicshScript `26.1.2.2` `-O2 --memory=off`"),
        ("fs_26_1_2_2_fast",   "FicshScript `26.1.2.2` `-O2 --memory=fast`"),
        ("fs_26_1_2_2_strict", "FicshScript `26.1.2.2` `-O2 --memory=strict` *(23/24)*"),
        ("fs_26_1_2_2_prov",   "FicshScript `26.1.2.2` `-O2 --memory=provenance`"),
        ("fs_26_1_3_2_off",    "FicshScript `26.1.3.2` `-O2 --memory=off`"),
        ("fs_26_1_3_2_fast",   "FicshScript `26.1.3.2` `-O2 --memory=fast`"),
        ("fs_26_1_3_2_strict", "FicshScript `26.1.3.2` `-O2 --memory=strict`"),
        ("fs_26_1_3_2_prov",   "FicshScript `26.1.3.2` `-O2 --memory=provenance`"),
        ("fs_26_2_0_0_off",    "**FicshScript `26.2.0.0` `-O2 --memory=off`**"),
        ("fs_26_2_0_0_o3_fast","**FicshScript `26.2.0.0` `-O3 --memory=fast`**"),
        ("fs_26_2_0_0_fast",   "**FicshScript `26.2.0.0` `-O2 --memory=fast` (default)**"),
        ("fs_26_2_0_0_strict", "**FicshScript `26.2.0.0` `-O2 --memory=strict`**"),
        ("fs_26_2_0_0_prov",   "**FicshScript `26.2.0.0` `-O2 --memory=provenance`**"),
        ("clang_o3",           "Clang `23.1` `-O3`"),
        ("clang_o2",           "Clang `23.1` `-O2`"),
        ("gcc_o3",             "GCC `16.2` `-O3`"),
        ("gcc_o2",             "GCC `16.2` `-O2`"),
        ("rust_o3",            "Rust `1.100` `-O3` (safe)"),
        ("go",                 "Go `1.27`"),
        ("v_prod",             "V `0.5.2` `-prod`"),
        ("gcc_asan",           "GCC `16.2` `-O2` ASan+UBSan"),
        ("clang_asan",         "Clang `23.1` `-O2` ASan+UBSan"),
    ]
    cat_cols = [c["id"] for c in cats]
    cat_hdr = " | ".join(c["title"].split(",")[0].split("&")[0].strip() for c in cats)
    lines.append(f"| Toolchain / Configuration | Grand Geomean | {cat_hdr} | Mean Compile | Med / Peak RSS |")
    lines.append("|---|---:|" + "|".join("---:" for _ in cats) + "|---:|---:|")
    for cid, lbl in summary_rows:
        st = cfg_stats[cid]
        gm = grand_gms[cid]
        cvals = " | ".join(fmt_ratio(cat_gms[c].get(cid)) for c in cat_cols)
        comp = f"{st['mean_compile_ms']:.1f} ms"
        rss = f"{fmt_kb_mb(st['median_rss_kb'])} / {fmt_kb_mb(st['peak_rss_kb'])} MB"
        gm_s = f"**{fmt_ratio(gm)}**" if cid.startswith("fs_26_2_0_0") else fmt_ratio(gm)
        lines.append(f"| {lbl} | {gm_s} | {cvals} | {comp} | {rss} |")
    lines.append("")

    # Common-subset apples-to-apples note
    lines.append("### Apples-to-Apples Strict & Provenance Common-Subset Geomeans")
    lines.append("")
    lines.append(
        f"- **22-workload common `--memory=strict` subset** (excluding `08_binary_trees` and `11_ecs_pool` where pre-BiBOP verifiers exceeded 20s): "
        f"`26.1.0.1` **{c22['fs_26_1_0_1_strict']:.2f}x** → `26.1.2.2` **{c22['fs_26_1_2_2_strict']:.2f}x** → "
        f"`26.1.3.2` **{c22['fs_26_1_3_2_strict']:.2f}x** → `26.2.0.0` **{c22['fs_26_2_0_0_strict']:.2f}x** "
        f"(**{c22['fs_26_1_0_1_strict'] / c22['fs_26_2_0_0_strict']:.2f}× speedup**)."
    )
    lines.append(
        f"- **23-workload common `--memory=provenance` subset** (excluding `11_ecs_pool` where `26.1.0.1` exceeded 20s): "
        f"`26.1.0.1` **{c23['fs_26_1_0_1_prov']:.2f}x** → `26.1.2.2` **{c23['fs_26_1_2_2_prov']:.2f}x** → "
        f"`26.1.3.2` **{c23['fs_26_1_3_2_prov']:.2f}x** → `26.2.0.0` **{c23['fs_26_2_0_0_prov']:.2f}x** "
        f"(**{c23['fs_26_1_0_1_prov'] / c23['fs_26_2_0_0_prov']:.2f}× speedup**)."
    )
    lines.append("")

    # 2. Full 24-Workload Runtime Matrix (ms)
    lines.append("## 2. Full 24-Workload Runtime Matrix (Median ms — Lower Is Faster)")
    lines.append("")
    rt_cols = [
        ("fs_26_1_0_1_fast",   "26.1.0.1 fast"),
        ("fs_26_1_2_2_fast",   "26.1.2.2 fast"),
        ("fs_26_1_3_2_fast",   "26.1.3.2 fast"),
        ("fs_26_2_0_0_fast",   "26.2.0.0 fast"),
        ("fs_26_2_0_0_off",    "26.2.0.0 off"),
        ("fs_26_2_0_0_strict", "26.2.0.0 strict"),
        ("gcc_o3",             "GCC -O3"),
        ("clang_o3",           "Clang -O3"),
        ("rust_o3",            "Rust -O3"),
        ("go",                 "Go 1.27"),
        ("v_prod",             "V -prod"),
        ("gcc_asan",           "GCC ASan"),
    ]
    lines.append("| Workload | " + " | ".join(lbl for _, lbl in rt_cols) + " |")
    lines.append("|---|" + "|".join("---:" for _ in rt_cols) + "|")
    for w in wls:
        row = [f"`{w['id']}`"]
        for cid, _ in rt_cols:
            rec = get_rec(w, cid)
            row.append(fmt_ms(rec["runtime"]["median_ms"] if rec else None))
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")

    # 3. Full 24-Workload Strict & Provenance Evolution Table (ms)
    lines.append("## 3. Memory-Verifier Evolution Across Releases (`--memory=strict` & `--memory=provenance`, Median ms)")
    lines.append("")
    ver_cols = [
        ("fs_26_1_0_1_strict", "26.1.0.1 strict"),
        ("fs_26_1_2_2_strict", "26.1.2.2 strict"),
        ("fs_26_1_3_2_strict", "26.1.3.2 strict"),
        ("fs_26_2_0_0_strict", "26.2.0.0 strict"),
        ("fs_26_1_0_1_prov",   "26.1.0.1 prov"),
        ("fs_26_1_2_2_prov",   "26.1.2.2 prov"),
        ("fs_26_1_3_2_prov",   "26.1.3.2 prov"),
        ("fs_26_2_0_0_prov",   "26.2.0.0 prov"),
    ]
    lines.append("| Workload | " + " | ".join(lbl for _, lbl in ver_cols) + " |")
    lines.append("|---|" + "|".join("---:" for _ in ver_cols) + "|")
    for w in wls:
        row = [f"`{w['id']}`"]
        for cid, _ in ver_cols:
            rec = get_rec(w, cid)
            row.append(fmt_ms(rec["runtime"]["median_ms"] if rec else None))
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")

    # 4. Tail Latency on 24_tcp_echo_latency
    tcp_wl = next((w for w in wls if w["id"] == "24_tcp_echo_latency"), None)
    if tcp_wl:
        lines.append("## 4. Loopback TCP Echo Tail Latency (`24_tcp_echo_latency`, 8,192 RTTs, µs)")
        lines.append("")
        lines.append("| Configuration | Total (ms) | p50 (µs) | p99 (µs) | p99.9 (µs) |")
        lines.append("|---|---:|---:|---:|---:|")
        for cid, lbl in [
            ("fs_26_1_0_1_fast", "FicshScript 26.1.0.1 fast"),
            ("fs_26_1_2_2_fast", "FicshScript 26.1.2.2 fast"),
            ("fs_26_1_3_2_fast", "FicshScript 26.1.3.2 fast"),
            ("fs_26_2_0_0_fast", "FicshScript 26.2.0.0 fast"),
            ("fs_26_2_0_0_strict", "FicshScript 26.2.0.0 strict"),
            ("gcc_o3", "GCC 16.2 -O3"),
            ("clang_o3", "Clang 23.1 -O3"),
            ("rust_o3", "Rust 1.100 -O3"),
            ("go", "Go 1.27"),
            ("v_prod", "V 0.5.2 -prod"),
        ]:
            rec = get_rec(tcp_wl, cid)
            if rec:
                rt = rec["runtime"]
                lines.append(
                    f"| {lbl} | {fmt_ms(rt['median_ms'])} | {rt.get('median_p50_us', '-')} | "
                    f"{rt.get('median_p99_us', '-')} | {rt.get('median_p999_us', '-')} |"
                )
        lines.append("")

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n")
    print(f"Wrote {out_path} ({len(lines)} lines)")


if __name__ == "__main__":
    main()
