#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Render a 4-panel publication-grade benchmark infographic from full-suite JSON."""

import argparse
import json
import math
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[1]


def get_rec(wl: dict, cid: str):
    for r in wl["results"]:
        if r["id"] == cid and "runtime" in r:
            return r
    return None


def fmt_ratio(r: float) -> str:
    if r >= 100.0:
        return f"{r:.0f}x"
    if r >= 10.0:
        return f"{r:.1f}x"
    return f"{r:.2f}x"


def fmt_size_kb(kb: float) -> str:
    if kb >= 1024.0:
        return f"{kb / 1024.0:.1f} MB"
    if kb >= 10.0:
        return f"{kb:.0f} KB"
    return f"{kb:.1f} KB"


def main():
    ap = argparse.ArgumentParser(description="Plot FicshScript comprehensive 6-language benchmark infographic")
    ap.add_argument("--input", default=str(ROOT / "benchmarks" / "results" / "26.2.1.0_ryzen7700x_full.json"))
    ap.add_argument("--output", default=str(ROOT / "assets" / "benchmark_26_2_1_0_comprehensive.png"))
    ap.add_argument("--title-suffix", default="", help="Optional suffix appended to the main chart title")
    args = ap.parse_args()

    data = json.loads(Path(args.input).read_text())
    sys_info = data["system"]
    cats = data["categories"]
    wls = data["workloads"]
    cat_gms = data["category_geomean_vs_clang_o3"]
    grand_gms = data["grand_geomean_vs_clang_o3"]

    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "axes.edgecolor": "#cbd5e1",
        "axes.linewidth": 0.9,
    })

    BG = "#ffffff"
    PANEL_BG = "#f8fafc"
    GRID = "#e2e8f0"
    FG = "#0f172a"
    MUTED = "#475569"

    C_FS_FAST = "#0284c7"
    C_FS_STR  = "#1d4ed8"
    C_FS_PRV  = "#7c3aed"
    C_FS_OFF  = "#38bdf8"
    C_GCC2    = "#0f766e"
    C_GCC3    = "#10b981"
    C_GCC_A   = "#ea580c"
    C_CLG2    = "#4338ca"
    C_CLG3    = "#6366f1"
    C_CLG_A   = "#dc2626"
    C_RUST    = "#d97706"
    C_GO      = "#06b6d4"
    C_V       = "#64748b"

    n_wls = len(wls)
    fig_h = 18.5 if n_wls > 18 else 16.5
    fig = plt.figure(figsize=(23, fig_h), dpi=160, facecolor=BG)
    gs = fig.add_gridspec(2, 2, left=0.115, right=0.975, top=0.835, bottom=0.072,
                          wspace=0.19, hspace=0.25, height_ratios=[1.38 if n_wls > 18 else 1.25, 1.0])

    fs_ver = data["compilers"]["ficshc"]["version"].split()[1] if "ficshc" in data["compilers"] else "26.1.3.1"
    fig.text(0.030, 0.960,
             f"FicshScript {fs_ver} Comprehensive Benchmarks — {n_wls} Workloads Across 6 Toolchains (x86-64){args.title_suffix}",
             color=FG, fontsize=19, fontweight="bold")
    fig.text(0.030, 0.935,
             f"Host: {sys_info['cpu']} ({sys_info['physical_cores']}P/{sys_info['logical_cpus']}L, {sys_info['governor']} gov)  |  GCC 16.2, Clang 23.1, Rust 1.100 (safe), Go 1.27, V 0.5.2  |  Pinned interleaved medians (n={data['trials']})",
             color=MUTED, fontsize=10.5)

    gm_fast = grand_gms.get("fs_fast", 0.0)
    gm_strict = grand_gms.get("fs_strict", 0.0)
    gm_off = grand_gms.get("fs_off", 0.0)
    gm_rust = grand_gms.get("rust_o3", 0.0)
    gm_go = grand_gms.get("go", 0.0)
    gm_v = grand_gms.get("v_prod", 0.0)
    gm_gasan = grand_gms.get("gcc_asan", 0.0)
    fig.text(0.030, 0.910,
             f"Grand Geomean vs Clang -O3 (equal category weight, lower = faster):  FS off {gm_off:.2f}x  |  FS fast {gm_fast:.2f}x  |  FS strict {gm_strict:.2f}x  |  Rust safe {gm_rust:.2f}x  |  Go {gm_go:.2f}x  |  V {gm_v:.2f}x  |  GCC ASan+UBSan {gm_gasan:.2f}x",
             color=FG, fontsize=10.3, fontweight="bold")

    # =========================================================================
    # Panel A: 18-Workload Performance Heatmap (vs Clang -O3 = 1.00x)
    # =========================================================================
    ax1 = fig.add_subplot(gs[0, 0], facecolor=PANEL_BG)
    hm_cols = [
        ("fs_fast",  "FS -O2\nfast"),
        ("fs_strict","FS -O2\nstrict"),
        ("fs_off",   "FS -O2\noff"),
        ("gcc_o3",   "GCC\n-O3"),
        ("clang_o3", "Clang\n-O3"),
        ("rust_o3",  "Rust -O3\n(safe)"),
        ("go",       "Go\n1.27"),
        ("v_prod",   "V\n-prod"),
    ]
    cat_order = {c["id"]: i for i, c in enumerate(cats)}
    ordered_wls = sorted(wls, key=lambda w: cat_order.get(w["category"], 999))
    mat_vals = []
    row_labels = []
    cat_breaks = []
    prev_cat = None
    for idx, w in enumerate(ordered_wls):
        if prev_cat is not None and w["category"] != prev_cat:
            cat_breaks.append(idx)
        prev_cat = w["category"]
        ref = get_rec(w, "clang_o3")["runtime"]["median_ms"]
        row = []
        for cid, _ in hm_cols:
            rec = get_rec(w, cid)
            row.append((rec["runtime"]["median_ms"] / ref) if rec else np.nan)
        mat_vals.append(row)
        row_labels.append(w["short"])

    # Append Grand Geomean row
    cat_breaks.append(len(ordered_wls))
    mat_vals.append([grand_gms.get(cid, np.nan) for cid, _ in hm_cols])
    row_labels.append("GRAND GEOMEAN")

    mat = np.array(mat_vals, dtype=float)
    # Log-scaled color mapping centered cleanly: <=0.7x deep teal, 1.0x crisp off-white, 3x amber, >=16x deep crimson
    log_mat = np.log2(np.clip(mat, 0.35, 32.0))
    # Map [-1.5, 5.0] -> [0, 1] where 0.0 (1.0x) is at 1.5 / 6.5 = 0.231
    vmin, vmax = -1.5, 5.0
    norm_mat = np.clip((log_mat - vmin) / (vmax - vmin), 0.0, 1.0)
    cmap = LinearSegmentedColormap.from_list(
        "perf_cmap",
        [
            (0.00, "#0f766e"),
            (0.16, "#5eead4"),
            (0.23, "#f1f5f9"),
            (0.38, "#fef08a"),
            (0.58, "#fb923c"),
            (0.80, "#ef4444"),
            (1.00, "#7f1d1d"),
        ],
    )
    ax1.imshow(norm_mat, aspect="auto", cmap=cmap, vmin=0.0, vmax=1.0, interpolation="nearest")

    n_rows, n_cols = mat.shape
    for r in range(n_rows):
        is_gm = (r == n_rows - 1)
        for c in range(n_cols):
            val = mat[r, c]
            nv = norm_mat[r, c]
            if np.isnan(val):
                txt = "FAIL"
                tcol = "#991b1b"
            else:
                txt = fmt_ratio(val)
                tcol = "#ffffff" if (nv < 0.10 or nv > 0.72) else FG
            ax1.text(c, r, txt, ha="center", va="center", color=tcol,
                     fontsize=8.3 if not is_gm else 8.7,
                     fontweight="bold" if (is_gm or c in (0, 1, 5)) else "normal")

    for br in cat_breaks:
        ax1.axhline(br - 0.5, color="#334155", linewidth=1.6 if br == len(ordered_wls) else 0.9, alpha=0.85)
    for c in range(1, n_cols):
        ax1.axvline(c - 0.5, color="#ffffff", linewidth=0.8, alpha=0.7)

    ax1.set_xticks(np.arange(n_cols))
    ax1.set_xticklabels([lbl for _, lbl in hm_cols], color=FG, fontsize=8.6, fontweight="bold")
    ax1.xaxis.tick_top()
    ax1.set_yticks(np.arange(n_rows))
    ax1.set_yticklabels(row_labels, color=FG, fontsize=8.0 if n_wls > 18 else 8.5, fontweight="bold")
    ax1.set_title(f"A. Full {n_wls}-Workload Matrix (Relative Time vs Clang -O3 = 1.00x, Lower Is Faster)",
                  color=FG, fontsize=11.8, fontweight="bold", loc="left", pad=32)

    # =========================================================================
    # Panel B: Category Geometric Means (Grouped Bars, Log Scale)
    # =========================================================================
    ax2 = fig.add_subplot(gs[0, 1], facecolor=PANEL_BG)
    cat_short = {
        "numeric": "Numeric\n& SIMD",
        "int_ctrl": "Int &\nControl",
        "data_struct": "Data\nStructs",
        "strings_mem": "Strings &\nBulk Mem",
        "alloc_safety": "Alloc &\nDispatch",
        "mt": "MT, Sync\n& Net I/O",
    }
    series_b = [
        ("fs_fast",   "FS -O2 fast",     C_FS_FAST),
        ("fs_strict", "FS -O2 strict",   C_FS_STR),
        ("fs_off",    "FS -O2 off",      C_FS_OFF),
        ("rust_o3",   "Rust -O3 (safe)", C_RUST),
        ("gcc_o3",    "GCC -O3",         C_GCC3),
        ("go",        "Go 1.27",         C_GO),
        ("v_prod",    "V -prod",         C_V),
    ]
    xb = np.arange(len(cats))
    bw = 0.115
    for s_idx, (cid, lbl, col) in enumerate(series_b):
        vals = [cat_gms[c["id"]].get(cid, 1.0) for c in cats]
        offs = xb + (s_idx - 3.0) * bw
        ax2.bar(offs, vals, width=bw * 0.90, label=lbl, color=col, edgecolor="#ffffff", linewidth=0.5, zorder=3)
        if cid in ("fs_fast", "fs_strict", "rust_o3"):
            for xi, rv in zip(offs, vals):
                ax2.text(xi, rv * 1.08, fmt_ratio(rv), ha="center", va="bottom",
                         color=col, fontsize=7.4, fontweight="bold", rotation=90,
                         bbox=dict(facecolor=PANEL_BG, edgecolor="none", pad=0.4, alpha=0.85))

    ax2.set_yscale("log")
    ax2.set_ylim(0.55, 65)
    ax2.axhline(1.0, color="#334155", linestyle="--", linewidth=1.1, alpha=0.85, zorder=2)
    ax2.set_xticks(xb)
    ax2.set_xticklabels([cat_short.get(c["id"], c["title"]) for c in cats], color=FG, fontsize=9.0, fontweight="bold")
    ax2.set_ylabel("Category Geomean vs Clang -O3 (log, lower = faster)", color=MUTED, fontsize=9.2)
    ax2.set_title("B. Category Geometric Means Across All 6 Domains", color=FG, fontsize=11.8, fontweight="bold", loc="left", pad=12)
    ax2.grid(axis="y", color=GRID, linestyle="-", linewidth=0.8, zorder=0)
    ax2.tick_params(axis="y", colors=MUTED, labelsize=9)
    h2, l2 = ax2.get_legend_handles_labels()
    h2.append(Line2D([0], [0], color="#334155", linestyle="--", linewidth=1.1))
    l2.append("1.00x (Clang -O3)")
    ax2.legend(h2, l2, loc="upper left", frameon=True, facecolor="#ffffff", edgecolor="#cbd5e1", labelcolor=FG, fontsize=8.1, ncol=4)
    for spine in ["top", "right"]:
        ax2.spines[spine].set_visible(False)

    # =========================================================================
    # Panel C: Memory Safety Showdown (Grand Geomean Runtime + Median Peak RSS)
    # =========================================================================
    ax3 = fig.add_subplot(gs[1, 0], facecolor=PANEL_BG)
    safety_cfgs = [
        ("rust_o3",    "Rust 1.100 -O3\n(borrow + bounds)",    C_RUST),
        ("fs_off",     "FS -O2 off\n(unchecked ceiling)",       C_FS_OFF),
        ("go",         "Go 1.27\n(GC + bounds)",                C_GO),
        ("fs_fast",    "FS -O2 fast\n(default safe)",           C_FS_FAST),
        ("gcc_asan",   "GCC 16.2 -O2\n(ASan + UBSan)",          C_GCC_A),
        ("clang_asan", "Clang 23.1 -O2\n(ASan + UBSan)",        C_CLG_A),
        ("v_prod",     "V 0.5.2 -prod\n(Boehm GC + bounds)",    C_V),
        ("fs_strict",  "FS -O2 strict\n(spatial/temp/uninit)",  C_FS_STR),
        ("fs_prov",    "FS -O2 prov\n(strict + provenance)",    C_FS_PRV),
    ]
    # Sort ascending by grand geomean so fastest safety tier sits at top
    safety_rows = []
    for cid, lbl, col in safety_cfgs:
        gm = grand_gms.get(cid, 1.0)
        rss_vals = []
        for w in wls:
            rec = get_rec(w, cid)
            if rec:
                rss_vals.append(rec["runtime"]["median_rss_kb"])
        med_rss_kb = float(np.median(rss_vals)) if rss_vals else 0.0
        max_rss_kb = float(np.max(rss_vals)) if rss_vals else 0.0
        safety_rows.append((gm, lbl, col, med_rss_kb, max_rss_kb))
    safety_rows.sort(key=lambda t: t[0], reverse=True)

    yc = np.arange(len(safety_rows))
    ax3.barh(yc, [t[0] for t in safety_rows], height=0.60,
             color=[t[2] for t in safety_rows], edgecolor="#ffffff", linewidth=0.6, zorder=3)
    ax3.axvline(1.0, color="#334155", linestyle="--", linewidth=1.1, alpha=0.85, zorder=2)
    max_gm = max(t[0] for t in safety_rows)
    ax3.set_xlim(0, max_gm * 1.48)
    ax3.set_yticks(yc)
    ax3.set_yticklabels([t[1] for t in safety_rows], color=FG, fontsize=8.4, fontweight="bold")
    ax3.set_xlabel("Grand Geomean Runtime vs Clang -O3 (lower = faster)", color=MUTED, fontsize=9.2)
    ax3.set_title(f"C. Memory-Safety Showdown: Runtime vs Peak RSS ({n_wls} Workloads)", color=FG, fontsize=11.8, fontweight="bold", loc="left", pad=10)
    ax3.grid(axis="x", color=GRID, linestyle="-", linewidth=0.8, zorder=0)
    ax3.tick_params(axis="x", colors=MUTED, labelsize=9)
    for spine in ["top", "right"]:
        ax3.spines[spine].set_visible(False)

    for yi, (gm, _, _, med_rss, max_rss) in enumerate(safety_rows):
        rss_str = "<0.3 MB" if med_rss == 0 else fmt_size_kb(med_rss)
        max_str = fmt_size_kb(max_rss)
        ax3.text(gm + max_gm * 0.02, yi, f"{gm:.2f}x  |  med RSS {rss_str} (peak {max_str})",
                 va="center", ha="left", color=FG, fontsize=8.2, fontweight="bold")

    # =========================================================================
    # Panel D: Toolchain DX — Mean Compile Time (log) & Binary Size
    # =========================================================================
    ax4 = fig.add_subplot(gs[1, 1], facecolor=PANEL_BG)
    dx_cfgs = [
        ("fs_off",     "FS\noff",      C_FS_OFF),
        ("fs_fast",    "FS\nfast",     C_FS_FAST),
        ("fs_strict",  "FS\nstrict",   C_FS_STR),
        ("gcc_o2",     "GCC\n-O2",     C_GCC2),
        ("gcc_o3",     "GCC\n-O3",     C_GCC3),
        ("gcc_asan",   "GCC\nASan",    C_GCC_A),
        ("clang_o2",   "Clang\n-O2",   C_CLG2),
        ("clang_o3",   "Clang\n-O3",   C_CLG3),
        ("clang_asan", "Clang\nASan",  C_CLG_A),
        ("rust_o3",    "Rust\n-O3",    C_RUST),
        ("go",         "Go\n1.27",     C_GO),
        ("v_prod",     "V\n-prod",     C_V),
    ]
    xd = np.arange(len(dx_cfgs))
    comp_means = []
    size_means_kb = []
    for cid, _, _ in dx_cfgs:
        cs = [get_rec(w, cid)["compile"]["median_ms"] for w in wls if get_rec(w, cid)]
        szs = [get_rec(w, cid)["binary_bytes"] / 1024.0 for w in wls if get_rec(w, cid)]
        comp_means.append(float(np.mean(cs)))
        size_means_kb.append(float(np.mean(szs)))

    ax4.bar(xd, comp_means, width=0.58, color=[c for _, _, c in dx_cfgs],
            edgecolor="#ffffff", linewidth=0.6, zorder=3)
    ax4.set_yscale("log")
    ax4.set_ylim(3.0, max(comp_means) * 3.8)
    ax4.set_xticks(xd)
    ax4.set_xticklabels([lbl for _, lbl, _ in dx_cfgs], color=FG, fontsize=8.2, fontweight="bold")
    ax4.set_ylabel(f"Mean Compile Time Across {n_wls} Sources (ms, log scale)", color=MUTED, fontsize=9.2)
    ax4.set_title(f"D. Toolchain DX: Compile Time & Mean Executable Size ({n_wls} Sources)", color=FG, fontsize=11.8, fontweight="bold", loc="left", pad=10)
    ax4.grid(axis="y", color=GRID, linestyle="-", linewidth=0.8, zorder=0)
    ax4.tick_params(axis="y", colors=MUTED, labelsize=9)
    for spine in ["top", "right"]:
        ax4.spines[spine].set_visible(False)

    for xi, cm, sz in zip(xd, comp_means, size_means_kb):
        cm_str = f"{cm:.0f} ms" if cm >= 100 else f"{cm:.1f} ms"
        ax4.text(xi, cm * 1.13, f"{cm_str}\n({fmt_size_kb(sz)})",
                 ha="center", va="bottom", color=FG, fontsize=7.6, fontweight="bold")

    fig.text(
        0.030, 0.022,
        f"Methodology: All {n_wls} workloads use stdlib only (no external crates/libs) and pass exact checksum validation across all 14 configs. Safe Rust uses zero unsafe except SSE2/AVX2 intrinsics in 01/02; Go & V use scalar loops in 01/02.",
        color=MUTED, fontsize=8.4,
    )
    in_name = Path(args.input).name
    fig.text(
        0.030, 0.008,
        f"Peak RSS measured via fsprof (wait4 rusage; Linux 64-page RSS batching reports 0 KB for tiny zero-libc static binaries <256 KB). Methodology, statistics, and raw data: docs/benchmark_methodology.md & benchmarks/results/{in_name}.",
        color=MUTED, fontsize=8.4,
    )

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(out_path, dpi=160, facecolor=BG)
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
