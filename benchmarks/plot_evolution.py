#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Render a 4-panel publication-grade FicshScript evolution & multi-language infographic."""

import argparse
import json
import statistics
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


def ver_slug(v: str) -> str:
    return "fs_" + v.replace(".", "_")


VERSION_SUBTITLES = {
    "26.1.0.1": "First Release",
    "26.1.2.2": "2nd Major",
    "26.1.3.2": "Final 26.1.x",
    "26.2.0.0": "New Syntax",
    "26.2.1.0": "Opt & Runtime",
    "26.2.1.3": "Perf & Sync",
    "26.3.0.0": "Codegen & ABI",
}


def main():
    ap = argparse.ArgumentParser(description="Plot FicshScript cross-version evolution & 6-language infographic")
    ap.add_argument("--input", default=str(ROOT / "benchmarks" / "results" / "26.3.0.0_ryzen7700x_evolution.json"))
    ap.add_argument("--output", default=str(ROOT / "assets" / "benchmark_26_3_0_0_evolution.png"))
    args = ap.parse_args()

    data = json.loads(Path(args.input).read_text())
    versions = data["versions"]
    v0, v_last = versions[0], versions[-1]
    s0, sl = ver_slug(v0), ver_slug(v_last)
    sys_info = data["system"]
    cats = data["categories"]
    wls = data["workloads"]
    cat_gms = data["category_geomean_vs_clang_o3"]
    grand_gms = data["grand_geomean_vs_clang_o3"]
    cfg_stats = data["config_stats"]

    iqrs = [
        r["runtime"]["iqr_ms"] / r["runtime"]["median_ms"] * 100.0
        for w in wls for r in w["results"]
        if "runtime" in r and r["runtime"]["median_ms"] > 0
    ]
    iqrs_last = [
        r["runtime"]["iqr_ms"] / r["runtime"]["median_ms"] * 100.0
        for w in wls for r in w["results"]
        if r["id"].startswith(sl + "_") and "runtime" in r and r["runtime"]["median_ms"] > 0
    ]
    med_iqr_pct = statistics.median(iqrs) if iqrs else 0.0
    med_iqr_last = statistics.median(iqrs_last) if iqrs_last else 0.0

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

    # Progression palette (slate -> light sky -> sky -> blue -> royal blue -> indigo -> vivid teal for latest)
    C_V0 = "#94a3b8"     # 26.1.0.1
    C_V1 = "#7dd3fc"     # 26.1.2.2
    C_V2 = "#38bdf8"     # 26.1.3.2
    C_V3 = "#60a5fa"     # 26.2.0.0
    C_V4 = "#2563eb"     # 26.2.1.0
    C_V5 = "#4f46e5"     # 26.2.1.3
    C_VL = "#0d9488"     # 26.3.0.0 (vivid emerald-teal primary)

    C_MODE_OFF = "#0ea5e9"
    C_MODE_FAST = "#0d9488"
    C_MODE_VERIFIED = "#0284c7"
    C_MODE_STRICT = "#1d4ed8"
    C_MODE_PROV = "#7c3aed"

    C_GCC3 = "#10b981"
    C_GCC_A = "#ea580c"
    C_CLG3 = "#4f46e5"
    C_CLG_A = "#dc2626"
    C_RUST = "#d97706"
    C_GO = "#06b6d4"
    C_V = "#64748b"

    n_wls = len(wls)
    n_vers = len(versions)
    fig = plt.figure(figsize=(25.0, 20.6), dpi=160, facecolor=BG)
    gs_top = fig.add_gridspec(1, 2, left=0.072, right=0.982, top=0.862, bottom=0.560, wspace=0.13)
    gs_bot = fig.add_gridspec(1, 2, left=0.092, right=0.982, top=0.478, bottom=0.068, wspace=0.285, width_ratios=[1.12, 1.0])

    sp_fast = grand_gms[f"{s0}_fast"] / grand_gms[f"{sl}_fast"]
    sp_off = grand_gms[f"{s0}_off"] / grand_gms[f"{sl}_off"]
    c22 = data.get("grand_common_strict_vs_clang_o3", grand_gms)
    c23 = data.get("grand_common_prov_vs_clang_o3", grand_gms)
    sp_strict = c22[f"{s0}_strict"] / c22[f"{sl}_strict"]
    sp_prov = c23[f"{s0}_prov"] / c23[f"{sl}_prov"]

    ver_chain = "  →  ".join(f"v{v}" for v in versions)
    fig.text(
        0.026, 0.962,
        f"FicshScript Compiler Evolution: {ver_chain}  ({n_wls} Workloads, x86-64)",
        color=FG, fontsize=18.2, fontweight="bold",
    )
    fig.text(
        0.026, 0.937,
        f"Host: {sys_info['cpu']} ({sys_info['physical_cores']}P/{sys_info['logical_cpus']}L, {sys_info['governor']} gov)  |  "
        f"Reference Toolchains: GCC 16.2, Clang 23.1, Rust 1.100 (safe), Go 1.27, V 0.5.2  |  "
        f"Pinned interleaved medians (n={data['trials']}, median IQR {med_iqr_pct:.2f}%, v{v_last} {med_iqr_last:.2f}%)",
        color=MUTED, fontsize=10.1,
    )
    fig.text(
        0.026, 0.912,
        f"v{v0} → v{v_last} Progress (vs Clang 23.1 -O3 = 1.00x):   "
        f"fast (default) {grand_gms[f'{s0}_fast']:.2f}x → {grand_gms[f'{sl}_fast']:.2f}x ({sp_fast:.2f}× faster)   |   "
        f"off {grand_gms[f'{s0}_off']:.2f}x → {grand_gms[f'{sl}_off']:.2f}x ({sp_off:.2f}×)   |   "
        f"strict {grand_gms[f'{s0}_strict']:.1f}x* → {grand_gms[f'{sl}_strict']:.2f}x ({sp_strict:.1f}×)   |   "
        f"provenance {grand_gms[f'{s0}_prov']:.1f}x* → {grand_gms[f'{sl}_prov']:.2f}x ({sp_prov:.1f}×)",
        color=FG, fontsize=10.1, fontweight="bold",
    )

    # =========================================================================
    # Panel A (Top-Left): Compiler Version Progression Across All 4 Safety Modes
    # =========================================================================
    ax1 = fig.add_subplot(gs_top[0, 0], facecolor=PANEL_BG)
    xv = np.arange(n_vers)

    mode_lines = [
        ("prov",   "FicshScript -O2 (provenance)",    C_MODE_PROV,   "D", 2.4, "-"),
        ("strict", "FicshScript -O2 (strict)",        C_MODE_STRICT, "s", 2.4, "-"),
        ("fast",   "FicshScript -O2 (fast, default)", C_MODE_FAST,   "o", 3.2, "-"),
        ("off",    "FicshScript -O2 (off)",           C_MODE_OFF,    "^", 2.0, "--"),
    ]

    # Reference horizontal benchmarks
    ref_x = n_vers - 1 + 0.64
    refs = [
        ("clang_o3", "Clang 23.1 -O3 (1.00x)",                              "#334155", "--", 1.2, 0.88, "top",    0.96),
        ("rust_o3",  f"Rust 1.100 -O3 safe ({grand_gms['rust_o3']:.2f}x)",  C_RUST,    ":",  1.3, 0.90, "bottom", 1.04),
        ("go",       f"Go 1.27 ({grand_gms['go']:.2f}x)",                   C_GO,      ":",  1.3, 0.90, "center", 1.00),
        ("gcc_asan", f"GCC 16.2 ASan+UBSan ({grand_gms['gcc_asan']:.2f}x)", C_GCC_A,   "-.", 1.2, 0.85, "center", 1.00),
    ]
    for rcid, rlbl, rcol, rls, rlw, ralpha, rva, rmult in refs:
        rv = grand_gms[rcid]
        ax1.axhline(rv, color=rcol, linestyle=rls, linewidth=rlw, alpha=ralpha, zorder=1)
        ax1.text(ref_x, rv * rmult, rlbl, color=rcol, fontsize=7.9, fontweight="bold",
                 va=rva, ha="left", bbox=dict(facecolor=PANEL_BG, edgecolor="none", pad=0.4, alpha=0.88))

    # Non-overlapping placements: (dx, y_mult, use_arrow) per version index (0..6)
    label_offsets = {
        "prov":   [(0.0, 1.25, False), (0.0, 0.72, False), (0.0, 1.27, False), (0.0, 1.27, False), (-0.20, 1.68, True), (-0.06, 2.00, True), (0.12, 1.92, True)],
        "strict": [(0.0, 0.74, False), (0.0, 1.24, False), (0.24, 0.83, False), (0.18, 0.78, False), (0.08, 1.34, True),  (0.14, 1.50, True),  (0.16, 1.32, True)],
        "fast":   [(0.0, 1.25, False), (0.0, 1.25, False), (-0.02, 1.25, False), (-0.14, 1.22, False), (-0.24, 0.70, True), (-0.22, 0.66, True), (-0.12, 0.68, True)],
        "off":    [(0.0, 0.74, False), (0.0, 0.73, False), (0.0, 0.74, False), (0.0, 0.74, False), (0.22, 0.74, True),  (0.22, 0.78, True),  (0.36, 0.76, True)],
    }

    for mid, lbl, col, mk, lw, ls in mode_lines:
        ys = [grand_gms[f"{ver_slug(v)}_{mid}"] for v in versions]
        ax1.plot(xv, ys, color=col, marker=mk, markersize=8.5 if mid == "fast" else 7.2,
                 linewidth=lw, linestyle=ls, label=lbl, zorder=4, markeredgecolor="#ffffff", markeredgewidth=0.9)
        for i, (xi, yi) in enumerate(zip(xv, ys)):
            st = cfg_stats[f"{ver_slug(versions[i])}_{mid}"]
            star = "*" if st["completed"] < st["total"] else ""
            dx, mult, use_arrow = label_offsets[mid][i] if i < len(label_offsets[mid]) else (0.0, 1.20, False)
            txt = f"{fmt_ratio(yi)}{star}"
            bbox_kw = dict(facecolor="#ffffff", edgecolor=col, linewidth=0.6 if i == n_vers - 1 else 0.5,
                           boxstyle="round,pad=0.18", alpha=0.94)
            if use_arrow:
                ax1.annotate(
                    txt, xy=(xi, yi), xytext=(xi + dx, yi * mult),
                    color=col, fontsize=8.3 if mid == "fast" else 7.9, fontweight="bold",
                    ha="center", va="center", bbox=bbox_kw, zorder=6,
                    arrowprops=dict(arrowstyle="-", color=col, lw=0.8, shrinkA=2, shrinkB=4, alpha=0.85),
                )
            else:
                ax1.text(xi + dx, yi * mult, txt, color=col, fontsize=8.3 if mid == "fast" else 7.9,
                         fontweight="bold", ha="center", va="center", bbox=bbox_kw, zorder=5)

    ax1.set_yscale("log")
    ax1.set_ylim(0.48, 32.0)
    ax1.set_xlim(-0.35, n_vers - 1 + 2.30)
    ax1.set_xticks(xv)
    ax1.set_xticklabels([f"v{v}\n({VERSION_SUBTITLES.get(v, '')})" for v in versions],
                        color=FG, fontsize=8.9, fontweight="bold")
    ax1.set_yticks([0.75, 1, 2, 3, 5, 10, 20])
    ax1.set_yticklabels(["0.75x", "1x", "2x", "3x", "5x", "10x", "20x"], color=MUTED, fontsize=8.8)
    ax1.set_ylabel("Grand Geomean vs Clang 23.1 -O3 (log, lower = faster)", color=MUTED, fontsize=9.3)
    ax1.set_title(f"A. FicshScript Release Progression Across All 4 Memory Modes ({n_wls} Workloads)",
                  color=FG, fontsize=11.8, fontweight="bold", loc="left", pad=12)
    ax1.grid(axis="y", which="major", color=GRID, linestyle="-", linewidth=0.8, zorder=0)
    ax1.grid(axis="x", color=GRID, linestyle=":", linewidth=0.7, zorder=0)
    ax1.legend(loc="upper right", bbox_to_anchor=(0.99, 0.99), frameon=True, facecolor="#ffffff",
               edgecolor="#cbd5e1", labelcolor=FG, fontsize=8.3, ncol=2)
    for spine in ["top", "right"]:
        ax1.spines[spine].set_visible(False)

    # =========================================================================
    # Panel B (Top-Right): Category Geomeans Across Versions (fast) + Rust/Go
    # =========================================================================
    ax2 = fig.add_subplot(gs_top[0, 1], facecolor=PANEL_BG)
    cat_short = {
        "numeric": "Numeric\n& SIMD",
        "int_ctrl": "Int &\nControl",
        "data_struct": "Data\nStructs",
        "strings_mem": "Strings &\nBulk Mem",
        "alloc_safety": "Alloc &\nDispatch",
        "mt": "MT, Sync\n& Net I/O",
    }
    ver_colors = [C_V0, C_V1, C_V2, C_V3, C_V4, C_V5, C_VL]
    series_b = [(f"{ver_slug(v)}_fast", f"FS v{v} fast", ver_colors[min(i, len(ver_colors) - 1)])
                for i, v in enumerate(versions)]
    series_b.extend([
        ("rust_o3", "Rust 1.100 -O3 (safe)", C_RUST),
        ("go",      "Go 1.27",               C_GO),
    ])
    xb = np.arange(len(cats))
    n_sb = len(series_b)
    bw = 0.82 / n_sb
    latest_b_idx = len(versions) - 1
    rust_b_idx = len(versions)
    for s_idx, (cid, lbl, col) in enumerate(series_b):
        vals = [cat_gms[c["id"]].get(cid, 1.0) for c in cats]
        offs = xb + (s_idx - (n_sb - 1) / 2.0) * bw
        ax2.bar(offs, vals, width=bw * 0.90, label=lbl, color=col, edgecolor="#ffffff", linewidth=0.45, zorder=3)
        if s_idx in (0, latest_b_idx, rust_b_idx):
            for xi, rv in zip(offs, vals):
                ax2.text(xi, rv * 1.07, fmt_ratio(rv), ha="center", va="bottom",
                         color=col if s_idx != 0 else "#475569", fontsize=7.4, fontweight="bold", rotation=90,
                         bbox=dict(facecolor=PANEL_BG, edgecolor="none", pad=0.25, alpha=0.85))

    ax2.set_yscale("log")
    ax2.set_ylim(0.45, 16.0)
    ax2.axhline(1.0, color="#334155", linestyle="--", linewidth=1.1, alpha=0.85, zorder=2)
    ax2.set_xticks(xb)
    ax2.set_xticklabels([cat_short.get(c["id"], c["title"]) for c in cats], color=FG, fontsize=9.1, fontweight="bold")
    ax2.set_yticks([0.5, 1, 2, 4, 8])
    ax2.set_yticklabels(["0.5x", "1x", "2x", "4x", "8x"], color=MUTED, fontsize=9)
    ax2.set_ylabel("Category Geomean vs Clang -O3 (log, lower = faster)", color=MUTED, fontsize=9.3)
    ax2.set_title("B. Per-Domain Progress (--memory=fast Default) vs Rust & Go",
                  color=FG, fontsize=11.8, fontweight="bold", loc="left", pad=12)
    ax2.grid(axis="y", color=GRID, linestyle="-", linewidth=0.8, zorder=0)
    h2, l2 = ax2.get_legend_handles_labels()
    h2.append(Line2D([0], [0], color="#334155", linestyle="--", linewidth=1.1))
    l2.append("Clang -O3 (1.00x)")
    ax2.legend(h2, l2, loc="upper right", frameon=True, facecolor="#ffffff", edgecolor="#cbd5e1",
               labelcolor=FG, fontsize=7.9, ncol=2)
    for spine in ["top", "right"]:
        ax2.spines[spine].set_visible(False)

    # =========================================================================
    # Panel C (Bottom-Left): Full 24-Workload Progression Matrix Heatmap
    # =========================================================================
    ax3 = fig.add_subplot(gs_bot[0, 0], facecolor=PANEL_BG)
    hm_cols = [(f"{ver_slug(v)}_fast", f"v{v}\nfast") for v in versions]
    hm_cols.extend([
        (f"{sl}_off",    f"v{v_last}\noff"),
        (f"{sl}_strict", f"v{v_last}\nstrict"),
        ("gcc_o3",       "GCC\n-O3"),
        ("rust_o3",      "Rust -O3\n(safe)"),
        ("go",           "Go\n1.27"),
        ("v_prod",       "V\n-prod"),
    ])
    sep_col = len(versions) + 2  # boundary between FicshScript and reference toolchains
    bold_cols = {0, len(versions) - 1, len(versions) + 1}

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

    cat_breaks.append(len(ordered_wls))
    mat_vals.append([grand_gms.get(cid, np.nan) for cid, _ in hm_cols])
    row_labels.append("GRAND GEOMEAN")

    mat = np.array(mat_vals, dtype=float)
    log_mat = np.log2(np.clip(mat, 0.25, 32.0))
    vmin, vmax = -2.0, 5.0
    norm_mat = np.clip((log_mat - vmin) / (vmax - vmin), 0.0, 1.0)
    # 1.00x maps to (0 - (-2.0)) / 7.0 = 0.2857
    cmap = LinearSegmentedColormap.from_list(
        "perf_cmap",
        [
            (0.00, "#0f766e"),
            (0.18, "#5eead4"),
            (0.286, "#f1f5f9"),
            (0.42, "#fef08a"),
            (0.60, "#fb923c"),
            (0.80, "#ef4444"),
            (1.00, "#7f1d1d"),
        ],
    )
    ax3.imshow(norm_mat, aspect="auto", cmap=cmap, vmin=0.0, vmax=1.0, interpolation="nearest")

    n_rows, n_cols = mat.shape
    for r in range(n_rows):
        is_gm = (r == n_rows - 1)
        for c in range(n_cols):
            val = mat[r, c]
            nv = norm_mat[r, c]
            if np.isnan(val):
                txt, tcol = ">20s", "#991b1b"
            else:
                txt = fmt_ratio(val)
                tcol = "#ffffff" if (nv < 0.11 or nv > 0.72) else FG
            ax3.text(c, r, txt, ha="center", va="center", color=tcol,
                     fontsize=7.6 if not is_gm else 8.0,
                     fontweight="bold" if (is_gm or c in bold_cols) else "normal")

    for br in cat_breaks:
        ax3.axhline(br - 0.5, color="#334155", linewidth=1.7 if br == len(ordered_wls) else 0.9, alpha=0.85)
    for c in range(1, n_cols):
        ax3.axvline(c - 0.5, color="#334155" if c == sep_col else "#ffffff",
                    linewidth=1.5 if c == sep_col else 0.7, alpha=0.8)

    ax3.set_xticks(np.arange(n_cols))
    ax3.set_xticklabels([lbl for _, lbl in hm_cols], color=FG, fontsize=7.6, fontweight="bold")
    ax3.xaxis.tick_top()
    ax3.set_yticks(np.arange(n_rows))
    ax3.set_yticklabels(row_labels, color=FG, fontsize=8.0, fontweight="bold")
    ax3.set_title(f"C. All {n_wls} Workloads: Release Evolution & Multi-Language Matrix (vs Clang -O3 = 1.00x)",
                  color=FG, fontsize=11.8, fontweight="bold", loc="left", pad=32)

    # =========================================================================
    # Panel D (Bottom-Right): Overall Showdown — All Versions & Languages
    # =========================================================================
    ax4 = fig.add_subplot(gs_bot[0, 1], facecolor=PANEL_BG)
    showdown_cfgs = [
        ("clang_o3",          "Clang 23.1 -O3\n(unchecked)",        C_CLG3),
        ("gcc_o3",            "GCC 16.2 -O3\n(unchecked)",          C_GCC3),
        (f"{sl}_off",         f"FS v{v_last} -O2\noff",             C_MODE_OFF),
        (f"{sl}_o3_fast",     f"FS v{v_last} -O3\nfast",            "#0f766e"),
        (f"{sl}_fast",        f"FS v{v_last} -O2\nfast (default)",  C_VL),
        (f"{sl}_verified",    f"FS v{v_last} -O2\nverified",        C_MODE_VERIFIED),
        (f"{sl}_strict",      f"FS v{v_last} -O2\nstrict",          C_MODE_STRICT),
        (f"{sl}_prov",        f"FS v{v_last} -O2\nprovenance",      C_MODE_PROV),
        ("rust_o3",           "Rust 1.100 -O3\n(safe)",             C_RUST),
        ("go",                "Go 1.27\n(GC + bounds)",             C_GO),
        ("v_prod",            "V 0.5.2 -prod\n(Boehm GC)",          C_V),
        ("gcc_asan",          "GCC 16.2 -O2\n(ASan + UBSan)",       C_GCC_A),
        ("clang_asan",        "Clang 23.1 -O2\n(ASan + UBSan)",     C_CLG_A),
    ]
    # Add prior FicshScript releases (fast) for visual historical context
    for i, v in enumerate(versions[:-1]):
        sv = ver_slug(v)
        suffix = " (first)" if i == 0 else ""
        showdown_cfgs.append((f"{sv}_fast", f"FS v{v} -O2\nfast{suffix}", ver_colors[min(i, len(ver_colors) - 1)]))

    rows_d = []
    for cid, lbl, col in showdown_cfgs:
        if cid not in grand_gms or cid not in cfg_stats:
            continue
        gm = grand_gms[cid]
        st = cfg_stats[cid]
        rows_d.append((gm, lbl, col, st["mean_compile_ms"], st["median_rss_kb"], st["peak_rss_kb"]))
    rows_d.sort(key=lambda t: t[0], reverse=True)

    yd = np.arange(len(rows_d))
    ax4.barh(yd, [t[0] for t in rows_d], height=0.68,
             color=[t[2] for t in rows_d], edgecolor="#ffffff", linewidth=0.55, zorder=3)
    ax4.axvline(1.0, color="#334155", linestyle="--", linewidth=1.1, alpha=0.85, zorder=2)
    max_gm_d = max(t[0] for t in rows_d)
    ax4.set_xlim(0, max_gm_d * 1.78)
    ax4.set_yticks(yd)
    ax4.set_yticklabels([t[1] for t in rows_d], color=FG, fontsize=7.5, fontweight="bold")
    ax4.set_xlabel("Grand Geomean Runtime vs Clang 23.1 -O3 (lower = faster)", color=MUTED, fontsize=9.3)
    ax4.set_title(f"D. Full Showdown: Runtime, Compile Speed & Memory Footprint ({n_wls} Workloads)",
                  color=FG, fontsize=11.8, fontweight="bold", loc="left", pad=12)
    ax4.grid(axis="x", color=GRID, linestyle="-", linewidth=0.8, zorder=0)
    ax4.tick_params(axis="x", colors=MUTED, labelsize=9)
    for spine in ["top", "right"]:
        ax4.spines[spine].set_visible(False)

    for yi, (gm, lbl, _, comp_ms, med_rss, peak_rss) in enumerate(rows_d):
        comp_s = f"{comp_ms / 1000.0:.2f} s" if comp_ms >= 1000.0 else f"{comp_ms:.1f} ms"
        rss_s = fmt_size_kb(med_rss)
        peak_s = fmt_size_kb(peak_rss)
        is_latest = f"v{v_last}" in lbl
        ax4.text(
            gm + max_gm_d * 0.018, yi,
            f"{gm:.2f}x  |  compile {comp_s}  |  RSS {rss_s} (peak {peak_s})",
            va="center", ha="left", color=FG, fontsize=7.5,
            fontweight="bold" if is_latest else "normal",
            bbox=dict(facecolor=PANEL_BG, edgecolor="none", pad=0.6, alpha=0.88),
            zorder=5,
        )

    n_cs = len(data.get("common_strict_workloads", []))
    n_cp = len(data.get("common_prov_workloads", []))
    modern_vers = [f"v{v}" for v in versions if v not in ("26.1.0.1", "26.1.2.2")]
    modern_str = (", ".join(modern_vers[:-1]) + f", and {modern_vers[-1]}") if len(modern_vers) > 1 else modern_vers[0]
    fig.text(
        0.026, 0.012,
        f"* Notes: Equal category weight across all 6 domains ({n_wls} workloads). Every FicshScript release compiles with its own bundled std/ "
        f"(v26.1.0.1 and v26.1.2.2 use identical pre-26.2 syntax sources; {modern_str} use 26.2 .fsc sources).\n"
        f"  Pre-BiBOP strict/provenance verifiers exceeded the 20s timeout on 08_binary_trees (v26.1.0.1/v26.1.2.2 strict) and 11_ecs_pool (v26.1.0.1 strict/prov); "
        f"apples-to-apples common-subset speedups (v{v0} → v{v_last}) are {sp_strict:.2f}× ({n_cs}/{n_wls} strict) and {sp_prov:.2f}× ({n_cp}/{n_wls} prov). "
        f"Go/V run scalar loops on explicit SIMD workloads 01/02.",
        color=MUTED, fontsize=8.2, linespacing=1.35,
    )

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=160, facecolor=BG)
    plt.close(fig)
    print(f"Wrote {out_path} ({out_path.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
