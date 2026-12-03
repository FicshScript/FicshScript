#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Render a 4-panel technical benchmark figure from raw JSON results."""

import argparse
import json
import math
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[1]


def get_rec(wl: dict, cid: str):
    for r in wl["results"]:
        if r["id"] == cid:
            return r
    return None


def gmean(vals: list[float]) -> float:
    vals = [v for v in vals if v > 0]
    return math.exp(sum(math.log(v) for v in vals) / len(vals))


def main():
    ap = argparse.ArgumentParser(description="Plot FicshScript cross-version benchmark figure")
    ap.add_argument("--input", default=str(ROOT / "benchmarks" / "results" / "26.1.2.0_ryzen7700x.json"))
    ap.add_argument("--output", default=str(ROOT / "assets" / "benchmark_26_1_2_0.png"))
    args = ap.parse_args()

    data = json.load(open(args.input))
    wls = data["workloads"]
    wl_shorts = [w["short"] for w in wls]
    wl_xlabels = [
        s.replace(" (", "\n(").replace(" + ", " +\n")
        for s in wl_shorts
    ]
    src_wls = [w for w in wls if w["id"] != "bench_matmul_v3"]

    gm_vs_11 = gmean([get_rec(w, "fs_26.1.1.0_O2_strict")["runtime"]["median_ms"] / get_rec(w, "fs_26.1.2.0_O2_strict")["runtime"]["median_ms"] for w in wls])
    gm_vs_ga = gmean([get_rec(w, "gcc_O2_asan")["runtime"]["median_ms"] / get_rec(w, "fs_26.1.2.0_O2_strict")["runtime"]["median_ms"] for w in wls])
    gm_vs_ca = gmean([get_rec(w, "clang_O2_asan")["runtime"]["median_ms"] / get_rec(w, "fs_26.1.2.0_O2_strict")["runtime"]["median_ms"] for w in wls])
    gm_vs_g3 = gmean([get_rec(w, "fs_26.1.2.0_O2_strict")["runtime"]["median_ms"] / get_rec(w, "gcc_O3")["runtime"]["median_ms"] for w in wls])
    gm_vs_c3 = gmean([get_rec(w, "fs_26.1.2.0_O2_strict")["runtime"]["median_ms"] / get_rec(w, "clang_O3")["runtime"]["median_ms"] for w in wls])

    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "axes.edgecolor": "#cbd5e1",
        "axes.linewidth": 0.9,
    })

    # Clean, high-contrast neutral palette legible on both GitHub light & dark pages
    BG       = "#ffffff"
    PANEL_BG = "#f8fafc"
    GRID     = "#e2e8f0"
    FG       = "#0f172a"
    MUTED    = "#475569"

    C_FS_20  = "#0284c7"   # Blue: FicshScript 26.1.2.0 strict
    C_FS_OFF = "#38bdf8"   # Light Blue: FicshScript 26.1.2.0 off
    C_FS_PRV = "#7c3aed"   # Violet: FicshScript 26.1.2.0 provenance
    C_FS_11  = "#d97706"   # Amber: FicshScript 26.1.1.0 strict
    C_FS_10  = "#be123c"   # Crimson: FicshScript 26.1.0.1 strict
    C_GCC2   = "#0f766e"   # Dark Teal: GCC -O2
    C_GCC3   = "#10b981"   # Green: GCC -O3
    C_GCC_A  = "#ea580c"   # Orange: GCC ASan
    C_CLG2   = "#4338ca"   # Indigo: Clang -O2
    C_CLG3   = "#818cf8"   # Periwinkle: Clang -O3
    C_CLG_A  = "#dc2626"   # Red: Clang ASan

    fig = plt.figure(figsize=(20, 13.5), dpi=160, facecolor=BG)
    gs = fig.add_gridspec(2, 2, left=0.105, right=0.975, top=0.865, bottom=0.070, wspace=0.20, hspace=0.31)

    fig.text(0.035, 0.955, "FicshScript 26.1.2.0 Benchmarks — Cross-Version & Native C Comparison (x86-64)",
             color=FG, fontsize=19, fontweight="bold")
    fig.text(0.035, 0.928,
             f"Host: {data['system']['cpu']} (performance governor)  |  Linux 7.3.6  |  GCC 16.2.1 & Clang 23.1.5  |  Interleaved medians (n=7 compute, n=15 alloc/scan)",
             color=MUTED, fontsize=10.5)
    fig.text(0.035, 0.902,
             f"7-workload geometric means (-O2 strict): {gm_vs_11:.2f}x vs 26.1.1.0 strict  |  {gm_vs_ga:.2f}x vs GCC ASan  |  {gm_vs_ca:.2f}x vs Clang ASan  |  {gm_vs_g3:.2f}x of GCC -O3  |  {gm_vs_c3:.2f}x of Clang -O3",
             color=FG, fontsize=10.2, fontweight="bold")

    # Panel A: Strict Speedup 26.1.1.0 -> 26.1.2.0
    ax1 = fig.add_subplot(gs[0, 0], facecolor=PANEL_BG)
    speedups_11 = []
    ms_pairs = []
    for w in wls:
        t11 = get_rec(w, "fs_26.1.1.0_O2_strict")["runtime"]["median_ms"]
        t20 = get_rec(w, "fs_26.1.2.0_O2_strict")["runtime"]["median_ms"]
        speedups_11.append(t11 / t20)
        ms_pairs.append((t11, t20))

    order_a = sorted(range(len(wls)), key=lambda i: speedups_11[i])
    y_pos = np.arange(len(order_a))
    ax1.barh(y_pos, [speedups_11[i] for i in order_a], height=0.58,
             color=[C_FS_20 if speedups_11[i] >= 5 else "#64748b" for i in order_a],
             edgecolor="#ffffff", linewidth=0.6, zorder=3)
    ax1.set_xscale("log")
    ax1.set_xlim(0.85, 310)
    ax1.axvline(1.0, color=MUTED, linestyle="--", linewidth=1.0, alpha=0.7, zorder=2)
    ax1.set_yticks(y_pos)
    ax1.set_yticklabels([wl_shorts[i] for i in order_a], color=FG, fontsize=9.8, fontweight="bold")
    ax1.set_xlabel("Speedup vs FicshScript 26.1.1.0 --memory=strict (log scale, higher is faster)", color=MUTED, fontsize=9.2)
    ax1.set_title("A. --memory=strict Runtime Change: 26.1.1.0 -> 26.1.2.0 (-O2)", color=FG, fontsize=12, fontweight="bold", loc="left", pad=10)
    ax1.grid(axis="x", color=GRID, linestyle="-", linewidth=0.8, zorder=0)
    ax1.tick_params(axis="x", colors=MUTED, labelsize=9)
    for spine in ["top", "right"]:
        ax1.spines[spine].set_visible(False)

    for idx_bar, i in enumerate(order_a):
        sp = speedups_11[i]
        t_old, t_new = ms_pairs[i]
        f_old = f"{t_old:.1f}" if t_old >= 10 else f"{t_old:.2f}"
        f_new = f"{t_new:.1f}" if t_new >= 10 else f"{t_new:.2f}"
        ax1.text(sp * 1.10, idx_bar, f"{sp:.2f}x  ({f_old} -> {f_new} ms)",
                 va="center", ha="left", color=FG, fontsize=9.0, fontweight="bold")

    # Panel B: Memory-Safe Runtime Overhead (normalized to 26.1.2.0 --memory=off = 1.0x)
    ax2 = fig.add_subplot(gs[0, 1], facecolor=PANEL_BG)
    x = np.arange(len(wls))
    series_b = [
        ("fs_26.1.2.0_O2_strict",     "FS 26.1.2.0 strict",     C_FS_20),
        ("fs_26.1.2.0_O2_provenance", "FS 26.1.2.0 provenance", C_FS_PRV),
        ("fs_26.1.1.0_O2_strict",     "FS 26.1.1.0 strict",     C_FS_11),
        ("gcc_O2_asan",               "GCC 16.2 ASan",          C_GCC_A),
        ("clang_O2_asan",             "Clang 23.1 ASan",        C_CLG_A),
    ]
    bw = 0.155
    for s_idx, (cid, lbl, col) in enumerate(series_b):
        ratios = [get_rec(w, cid)["runtime"]["median_ms"] / get_rec(w, "fs_26.1.2.0_O2_off")["runtime"]["median_ms"] for w in wls]
        offs = x + (s_idx - 2) * bw
        ax2.bar(offs, ratios, width=bw * 0.90, label=lbl, color=col, edgecolor="#ffffff", linewidth=0.5, zorder=3)
        if cid == "fs_26.1.2.0_O2_strict":
            for xi, rv in zip(offs, ratios):
                ax2.text(xi, max(rv, 1.02) * 1.14, f"{rv:.2f}x", ha="center", va="bottom",
                         color=C_FS_20, fontsize=7.8, fontweight="bold", rotation=90)

    ax2.set_yscale("log")
    ax2.set_ylim(0.72, 165)
    ax2.axhline(1.0, color="#334155", linestyle="--", linewidth=1.0, alpha=0.8, zorder=2)
    ax2.set_xticks(x)
    ax2.set_xticklabels(wl_xlabels, color=FG, fontsize=8.8)
    ax2.set_ylabel("Relative Time vs Unchecked 26.1.2.0 off (log, lower = faster)", color=MUTED, fontsize=9.0)
    ax2.set_title("B. Checked Runtime Overhead: 26.1.2.0 vs 26.1.1.0 & ASan (-O2)", color=FG, fontsize=12, fontweight="bold", loc="left", pad=10)
    ax2.grid(axis="y", color=GRID, linestyle="-", linewidth=0.8, zorder=0)
    ax2.tick_params(axis="y", colors=MUTED, labelsize=9)
    h2, l2 = ax2.get_legend_handles_labels()
    h2.append(Line2D([0], [0], color="#334155", linestyle="--", linewidth=1.0))
    l2.append("1.0x (26.1.2.0 off)")
    ax2.legend(h2, l2, loc="upper left", frameon=True, facecolor="#ffffff", edgecolor="#cbd5e1", labelcolor=FG, fontsize=8.0, ncol=3)
    for spine in ["top", "right"]:
        ax2.spines[spine].set_visible(False)

    # Panel C: Native Speed vs Unchecked GCC & Clang (normalized to Clang -O3 = 1.0x)
    ax3 = fig.add_subplot(gs[1, 0], facecolor=PANEL_BG)
    series_c = [
        ("fs_26.1.2.0_O2_strict", "FS 26.1.2.0 -O2 strict", C_FS_20),
        ("fs_26.1.2.0_O2_off",    "FS 26.1.2.0 -O2 off",    C_FS_OFF),
        ("gcc_O2",                "GCC 16.2 -O2",           C_GCC2),
        ("gcc_O3",                "GCC 16.2 -O3",           C_GCC3),
        ("clang_O2",              "Clang 23.1 -O2",         C_CLG2),
        ("clang_O3",              "Clang 23.1 -O3",         C_CLG3),
    ]
    bw3 = 0.132
    for s_idx, (cid, lbl, col) in enumerate(series_c):
        ratios = [get_rec(w, cid)["runtime"]["median_ms"] / get_rec(w, "clang_O3")["runtime"]["median_ms"] for w in wls]
        offs = x + (s_idx - 2.5) * bw3
        clipped = [min(r, 2.05) for r in ratios]
        ax3.bar(offs, clipped, width=bw3 * 0.88, label=lbl, color=col, edgecolor="#ffffff", linewidth=0.5, zorder=3)
        for xi, rv, cv in zip(offs, ratios, clipped):
            if rv > 2.05:
                ax3.text(xi, cv - 0.05, f"{rv:.1f}x*", ha="center", va="top", color="#ffffff",
                         fontsize=7.6, fontweight="bold", rotation=90)
            elif cid == "fs_26.1.2.0_O2_strict":
                y_lbl = max(rv, 1.02) + 0.05
                ax3.text(xi, y_lbl, f"{rv:.2f}x", ha="center", va="bottom", color=C_FS_20,
                         fontsize=7.8, fontweight="bold", rotation=90,
                         bbox=dict(facecolor=PANEL_BG, edgecolor="none", pad=0.6, alpha=0.85))

    ax3.axhline(1.0, color="#334155", linestyle="--", linewidth=1.0, alpha=0.8, zorder=2)
    ax3.set_ylim(0, 2.52)
    ax3.set_xticks(x)
    ax3.set_xticklabels(wl_xlabels, color=FG, fontsize=8.8)
    ax3.set_ylabel("Relative Time vs Clang -O3 (lower = faster)", color=MUTED, fontsize=9.0)
    ax3.set_title("C. Native Performance: 26.1.2.0 vs Unchecked GCC & Clang", color=FG, fontsize=12, fontweight="bold", loc="left", pad=10)
    ax3.grid(axis="y", color=GRID, linestyle="-", linewidth=0.8, zorder=0)
    ax3.tick_params(axis="y", colors=MUTED, labelsize=9)
    ax3.legend(loc="upper left", frameon=True, facecolor="#ffffff", edgecolor="#cbd5e1", labelcolor=FG, fontsize=8.0, ncol=3)
    for spine in ["top", "right"]:
        ax3.spines[spine].set_visible(False)

    # Panel D: Compile Speed & Binary Size
    ax4 = fig.add_subplot(gs[1, 1], facecolor=PANEL_BG)
    d_cfgs = [
        ("fs_26.1.0.1_O2_fast",   "FS 26.1.0.1\nfast",   C_FS_10),
        ("fs_26.1.1.0_O2_fast",   "FS 26.1.1.0\nfast",   C_FS_11),
        ("fs_26.1.2.0_O2_off",    "FS 26.1.2.0\noff",    C_FS_OFF),
        ("fs_26.1.2.0_O2_fast",   "FS 26.1.2.0\nfast",   "#0ea5e9"),
        ("fs_26.1.2.0_O2_strict", "FS 26.1.2.0\nstrict", C_FS_20),
        ("gcc_O2",                "GCC 16.2\n-O2",       C_GCC3),
        ("clang_O2",              "Clang 23.1\n-O2",     C_CLG3),
        ("gcc_O2_asan",           "GCC 16.2\nASan",      C_GCC_A),
        ("clang_O2_asan",         "Clang 23.1\nASan",    C_CLG_A),
    ]
    xd = np.arange(len(d_cfgs))
    comp_means = [np.mean([get_rec(w, cid)["compile"]["median_ms"] for w in src_wls]) for cid, _, _ in d_cfgs]
    size_means = [np.mean([get_rec(w, cid)["binary_bytes"] / 1024.0 for w in src_wls]) for cid, _, _ in d_cfgs]
    cols_d     = [c for _, _, c in d_cfgs]

    ax4.bar(xd, comp_means, width=0.58, color=cols_d, edgecolor="#ffffff", linewidth=0.6, zorder=3)
    ax4.set_ylim(0, max(comp_means) * 1.25)
    ax4.set_xticks(xd)
    ax4.set_xticklabels([lbl for _, lbl, _ in d_cfgs], color=FG, fontsize=8.4)
    ax4.set_ylabel("Mean Compile Time Across 6 Sources (ms, lower = faster)", color=MUTED, fontsize=9.0)
    ax4.set_title("D. Mean Compile Time & Executable Size (6 Sources, -O2)", color=FG, fontsize=12, fontweight="bold", loc="left", pad=10)
    ax4.grid(axis="y", color=GRID, linestyle="-", linewidth=0.8, zorder=0)
    ax4.tick_params(axis="y", colors=MUTED, labelsize=9)
    for spine in ["top", "right"]:
        ax4.spines[spine].set_visible(False)

    for xi, cm, sz in zip(xd, comp_means, size_means):
        sz_str = f"{sz/1024:.1f} MB" if sz >= 1000 else f"{sz:.0f} KB"
        ax4.text(xi, cm + 2.5, f"{cm:.1f} ms\n({sz_str})", ha="center", va="bottom", color=FG, fontsize=8.0, fontweight="bold")

    fig.text(0.035, 0.015,
             "*GCC -O2 does not auto-vectorize MatMul (3.5x base / 6.1x v3 vs Clang -O3; enabled at -O3). GCC ASan dynamically links libasan (17 KB); Clang ASan statically links it (3.3 MB); ficshc emits ELF64 directly. Full caveats and raw samples: docs/benchmark_methodology.md & benchmarks/results/.",
             color=MUTED, fontsize=8.5)

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(out_path, dpi=160, facecolor=BG)
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
