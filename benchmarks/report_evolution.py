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
    ap.add_argument("--input", default=str(ROOT / "benchmarks" / "results" / "26.3.0.0_ryzen7700x_evolution.json"))
    ap.add_argument("--output", default=str(ROOT / "benchmarks" / "results" / "26.3.0.0_ryzen7700x_report.md"))
    args = ap.parse_args()

    data = json.loads(Path(args.input).read_text())
    versions = data["versions"]
    v_last = versions[-1]
    s_last = ver_slug(v_last)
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
    iqrs_last = [
        r["runtime"]["iqr_ms"] / r["runtime"]["median_ms"] * 100.0
        for w in wls for r in w["results"]
        if r["id"].startswith(s_last + "_") and "runtime" in r and r["runtime"]["median_ms"] > 0
    ]

    lines = []
    lines.append(f"# FicshScript Cross-Version Evolution & Multi-Language Benchmark Report (`{v_last}`)")
    lines.append("")
    lines.append(f"- **Timestamp (UTC)**: `{data['timestamp_utc']}`")
    lines.append(f"- **FicshScript Releases**: {', '.join(f'`v{v}`' for v in versions)}")
    lines.append(f"- **Host**: `{sys_info['cpu']}` ({sys_info['physical_cores']}P / {sys_info['logical_cpus']}L, governor=`{sys_info['governor']}`, `{sys_info['os']}`)")
    lines.append(f"- **Pinning**: Single-threaded `taskset -c {sys_info['pin_single']}`, Multithreaded `taskset -c {sys_info['pin_mt']}`")
    last_iqr_s = f"; `{v_last}` median IQR/median = `{statistics.median(iqrs_last):.2f}%` across `{len(iqrs_last)}` cells" if iqrs_last else ""
    lines.append(f"- **Protocol**: Separate compile phase (`{data['compile_reps']}` reps) followed by interleaved alternating round-robin execution (`n = {data['trials']}` timed rounds after warmup; median IQR/median = `{statistics.median(iqrs):.2f}%` across `{len(iqrs)}` timed cells{last_iqr_s})")
    lines.append("- **Toolchains**:")
    for k, v in comp_info.items():
        lines.append(f"  - `{k}`: `{v['version']}`")
    lines.append("")

    # 1. Unified Summary Table (all FicshScript versions + all 5 reference languages)
    lines.append(f"## 1. Unified Summary: FicshScript Evolution & Reference Languages ({len(wls)} Workloads)")
    lines.append("")
    lines.append("Grand geometric mean across all 6 domains (equal category weight, `Clang 23.1 -O3 = 1.00x`, lower is faster):")
    lines.append("")

    summary_rows = []
    for ver in versions:
        sv = ver_slug(ver)
        is_latest = (ver == v_last)
        b = "**" if is_latest else ""
        modes = [
            ("off",      f"{b}FicshScript `{ver}` `-O2 --memory=off`{b}"),
            ("o3_fast",  f"{b}FicshScript `{ver}` `-O3 --memory=fast`{b}"),
            ("fast",     f"{b}FicshScript `{ver}` `-O2 --memory=fast`" + (" (default)" if is_latest else "") + b),
            ("verified", f"{b}FicshScript `{ver}` `-O2 --memory=verified`{b}"),
            ("strict",   f"{b}FicshScript `{ver}` `-O2 --memory=strict`{b}"),
            ("prov",     f"{b}FicshScript `{ver}` `-O2 --memory=provenance`{b}"),
        ]
        for mid, lbl in modes:
            cid = f"{sv}_{mid}"
            if cid not in cfg_stats:
                continue
            st = cfg_stats[cid]
            if st["completed"] < st["total"]:
                lbl = f"{lbl} *({st['completed']}/{st['total']})*"
            summary_rows.append((cid, lbl))

    summary_rows.extend([
        ("clang_o3",   "Clang `23.1` `-O3`"),
        ("clang_o2",   "Clang `23.1` `-O2`"),
        ("gcc_o3",     "GCC `16.2` `-O3`"),
        ("gcc_o2",     "GCC `16.2` `-O2`"),
        ("rust_o3",    "Rust `1.100` `-O3` (safe)"),
        ("go",         "Go `1.27`"),
        ("v_prod",     "V `0.5.2` `-prod`"),
        ("gcc_asan",   "GCC `16.2` `-O2` ASan+UBSan"),
        ("clang_asan", "Clang `23.1` `-O2` ASan+UBSan"),
    ])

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
        gm_s = f"**{fmt_ratio(gm)}**" if cid.startswith(s_last + "_") else fmt_ratio(gm)
        lines.append(f"| {lbl} | {gm_s} | {cvals} | {comp} | {rss} |")
    lines.append("")

    # Common-subset apples-to-apples note
    s0 = ver_slug(versions[0])
    n_cs = len(data.get("common_strict_workloads", []))
    n_cp = len(data.get("common_prov_workloads", []))
    strict_chain = " → ".join(f"`{v}` **{c22[f'{ver_slug(v)}_strict']:.2f}x**" for v in versions)
    prov_chain = " → ".join(f"`{v}` **{c23[f'{ver_slug(v)}_prov']:.2f}x**" for v in versions)
    lines.append("### Apples-to-Apples Strict & Provenance Common-Subset Geomeans")
    lines.append("")
    lines.append(
        f"- **{n_cs}-workload common `--memory=strict` subset** (excluding `08_binary_trees` and `11_ecs_pool` where pre-BiBOP verifiers exceeded 20s): "
        f"{strict_chain} (**{c22[f'{s0}_strict'] / c22[f'{s_last}_strict']:.2f}× speedup**)."
    )
    lines.append(
        f"- **{n_cp}-workload common `--memory=provenance` subset** (excluding `11_ecs_pool` where `{versions[0]}` exceeded 20s): "
        f"{prov_chain} (**{c23[f'{s0}_prov'] / c23[f'{s_last}_prov']:.2f}× speedup**)."
    )
    lines.append("")

    # 2. Full 24-Workload Runtime Matrix (ms)
    lines.append(f"## 2. Full {len(wls)}-Workload Runtime Matrix (Median ms — Lower Is Faster)")
    lines.append("")
    rt_cols = [(f"{ver_slug(v)}_fast", f"{v} fast") for v in versions]
    rt_cols.extend([
        (f"{s_last}_off",      f"{v_last} off"),
        (f"{s_last}_verified", f"{v_last} verified"),
        (f"{s_last}_strict",   f"{v_last} strict"),
        ("gcc_o3",             "GCC -O3"),
        ("clang_o3",           "Clang -O3"),
        ("rust_o3",            "Rust -O3"),
        ("go",                 "Go 1.27"),
        ("v_prod",             "V -prod"),
        ("gcc_asan",           "GCC ASan"),
    ])
    rt_cols = [(cid, lbl) for cid, lbl in rt_cols if cid in cfg_stats]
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
    ver_cols = [(f"{ver_slug(v)}_strict", f"{v} strict") for v in versions] + \
               [(f"{ver_slug(v)}_prov", f"{v} prov") for v in versions]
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
        tcp_rows = [(f"{ver_slug(v)}_fast", f"FicshScript {v} fast") for v in versions]
        if f"{s_last}_verified" in cfg_stats:
            tcp_rows.append((f"{s_last}_verified", f"FicshScript {v_last} verified"))
        tcp_rows.extend([
            (f"{s_last}_strict", f"FicshScript {v_last} strict"),
            ("gcc_o3", "GCC 16.2 -O3"),
            ("clang_o3", "Clang 23.1 -O3"),
            ("rust_o3", "Rust 1.100 -O3"),
            ("go", "Go 1.27"),
            ("v_prod", "V 0.5.2 -prod"),
        ])
        for cid, lbl in tcp_rows:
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
