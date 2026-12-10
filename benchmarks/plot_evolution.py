#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Render an O(1)-density FicshScript evolution & multi-language infographic (AMOLED dark by default)."""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import statistics
import subprocess
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]

FONT_SANS = "'Open Sans', 'Noto Sans', 'DejaVu Sans', sans-serif"
FONT_MONO = "'Hack', 'DejaVu Sans Mono', monospace"


THEMES: dict[str, dict] = {
    "amoled": {
        "bg": "#000000",
        "card": "#090B10",
        "plot_bg": "#04060A",
        "border": "#1B2230",
        "grid": "#141A24",
        "row_divider": "#1E293B",
        "baseline": "#64748B",
        "baseline_txt": "#CBD5E1",
        "fg": "#F8FAFC",
        "muted": "#94A3B8",
        "subtle": "#64748B",
        "marker_edge": "#04060A",
        "header_pill_bg": "#082F49",
        "header_pill_fg": "#7DD3FC",
        "header_pill_bd": "#0284C7",
        "kpi_pills": {
            "fast": ("#042F2E", "#5EEAD4", "#14B8A6"),
            "strict": ("#0C1E3D", "#93C5FD", "#3B82F6"),
            "prov": ("#23113D", "#D8B4FE", "#8B5CF6"),
            "build": ("#082F49", "#7DD3FC", "#0EA5E9"),
        },
        "callout_bg": "#090B10",
        "dumbbell_track": "#0F2E2C",
        "dumbbell_track_bd": "#134E4A",
        "spark_base": "#334155",
        "spark_line": "#38BDF8",
        "spark_dot": "#2DD4BF",
        "spark_fill": "#0284C7",
        "spark_gm_line": "#2DD4BF",
        "spark_gm_dot": "#5EEAD4",
        "spark_gm_fill": "#14B8A6",
        "row_default_bg": "#042422",
        "row_default_bd": "#14B8A6",
        "row_default_rt": "#5EEAD4",
        "row_stripe": "#05070B",
        "na_bg": "#0D111A",
        "na_fg": "#475569",
        "series": {
            "fast": "#2DD4BF",
            "o3_fast": "#14B8A6",
            "off": "#38BDF8",
            "verified": "#0EA5E9",
            "strict": "#60A5FA",
            "prov": "#C084FC",
            "clang": "#94A3B8",
            "gcc": "#34D399",
            "rust": "#FBBF24",
            "go": "#22D3EE",
            "v": "#64748B",
            "gcc_asan": "#FB923C",
            "clang_asan": "#F87171",
            "v_first": "#64748B",
        },
        "fast_grad_top": 0.24,
        "fast_grad_bot": 0.02,
    },
    "light": {
        "bg": "#F8FAFC",
        "card": "#FFFFFF",
        "plot_bg": "#F8FAFC",
        "border": "#E2E8F0",
        "grid": "#E2E8F0",
        "row_divider": "#CBD5E1",
        "baseline": "#334155",
        "baseline_txt": "#334155",
        "fg": "#0F172A",
        "muted": "#475569",
        "subtle": "#64748B",
        "marker_edge": "#FFFFFF",
        "header_pill_bg": "#EFF6FF",
        "header_pill_fg": "#0369A1",
        "header_pill_bd": "#BAE6FD",
        "kpi_pills": {
            "fast": ("#CCFBF1", "#0F766E", None),
            "strict": ("#DBEAFE", "#1E40AF", None),
            "prov": ("#EDE9FE", "#5B21B6", None),
            "build": ("#E0F2FE", "#0369A1", None),
        },
        "callout_bg": "#FFFFFF",
        "dumbbell_track": "#CCFBF1",
        "dumbbell_track_bd": None,
        "spark_base": "#CBD5E1",
        "spark_line": "#0284C7",
        "spark_dot": "#0D9488",
        "spark_fill": "#38BDF8",
        "spark_gm_line": "#0D9488",
        "spark_gm_dot": "#0F766E",
        "spark_gm_fill": "#14B8A6",
        "row_default_bg": "#F0FDFA",
        "row_default_bd": "#5EEAD4",
        "row_default_rt": "#0F172A",
        "row_stripe": "#F8FAFC",
        "na_bg": "#F1F5F9",
        "na_fg": "#94A3B8",
        "series": {
            "fast": "#0D9488",
            "o3_fast": "#0F766E",
            "off": "#0EA5E9",
            "verified": "#0284C7",
            "strict": "#1D4ED8",
            "prov": "#7C3AED",
            "clang": "#475569",
            "gcc": "#10B981",
            "rust": "#D97706",
            "go": "#06B6D4",
            "v": "#64748B",
            "gcc_asan": "#EA580C",
            "clang_asan": "#DC2626",
            "v_first": "#94A3B8",
        },
        "fast_grad_top": 0.18,
        "fast_grad_bot": 0.01,
    },
}


def ver_slug(v: str) -> str:
    return "fs_" + v.replace(".", "_")


def fmt_ratio(r: float | None, err: str = "") -> str:
    if r is None or math.isnan(r):
        return ">20s" if ("timeout" in err or not err) else "N/A"
    if r >= 100.0:
        return f"{r:.0f}x"
    if r >= 10.0:
        return f"{r:.1f}x"
    return f"{r:.2f}x"


def fmt_speedup(s: float) -> str:
    if s >= 10.0:
        return f"{s:.1f}×"
    return f"{s:.2f}×"


def fmt_ms(ms: float) -> str:
    if ms >= 1000.0:
        return f"{ms / 1000.0:.2f} s"
    if ms >= 100.0:
        return f"{ms:.0f} ms"
    return f"{ms:.1f} ms"


def fmt_size_kb(kb: float) -> str:
    if kb >= 1024.0:
        return f"{kb / 1024.0:.1f} MB"
    if kb >= 10.0:
        return f"{kb:.0f} KB"
    return f"{kb:.1f} KB"


def get_any_rec(wl: dict, cid: str) -> dict | None:
    for r in wl.get("results", []):
        if r.get("id") == cid:
            return r
    return None


def get_rec(wl: dict, cid: str) -> dict | None:
    r = get_any_rec(wl, cid)
    if r and "runtime" in r:
        return r
    return None


def parse_compiler_labels(compilers: dict) -> dict[str, str]:
    out: dict[str, str] = {}
    patterns = {
        "gcc": (r"(\d+\.\d+)", "GCC"),
        "clang": (r"(\d+\.\d+)", "Clang"),
        "rustc": (r"(\d+\.\d+)", "Rust"),
        "go": (r"go(\d+\.\d+)", "Go"),
        "v": (r"V\s+(\d+\.\d+\.\d+)", "V"),
    }
    for key, (pat, prefix) in patterns.items():
        raw = compilers.get(key, {}).get("version", "")
        m = re.search(pat, raw)
        out[key] = f"{prefix} {m.group(1)}" if m else prefix
    return out


def extract_summary(data: dict) -> dict:
    versions = data["versions"]
    v_first = versions[0]
    v_prev = versions[-2] if len(versions) >= 2 else v_first
    v_last = versions[-1]
    s_first, s_prev, s_last = ver_slug(v_first), ver_slug(v_prev), ver_slug(v_last)

    wls = data["workloads"]
    cats = data["categories"]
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
        if r["id"].startswith(s_last + "_") and "runtime" in r and r["runtime"]["median_ms"] > 0
    ]
    med_iqr_all = statistics.median(iqrs) if iqrs else 0.0
    med_iqr_last = statistics.median(iqrs_last) if iqrs_last else 0.0

    c_fast = data.get("grand_common_fast_vs_clang_o3", grand_gms)
    c_off = data.get("grand_common_off_vs_clang_o3", grand_gms)
    c_strict = data.get("grand_common_strict_vs_clang_o3", grand_gms)
    c_prov = data.get("grand_common_prov_vs_clang_o3", grand_gms)

    sp_fast = c_fast[f"{s_first}_fast"] / c_fast[f"{s_last}_fast"]
    sp_off = c_off[f"{s_first}_off"] / c_off[f"{s_last}_off"]
    sp_strict = c_strict[f"{s_first}_strict"] / c_strict[f"{s_last}_strict"]
    sp_prov = c_prov[f"{s_first}_prov"] / c_prov[f"{s_last}_prov"]

    clabels = parse_compiler_labels(data.get("compilers", {}))
    cat_order = {c["id"]: i for i, c in enumerate(cats)}
    ordered_wls = sorted(wls, key=lambda w: cat_order.get(w["category"], 999))

    return {
        "versions": versions,
        "v_first": v_first,
        "v_prev": v_prev,
        "v_last": v_last,
        "s_first": s_first,
        "s_prev": s_prev,
        "s_last": s_last,
        "sys": data["system"],
        "trials": data["trials"],
        "cats": cats,
        "ordered_wls": ordered_wls,
        "n_wls": len(wls),
        "cat_gms": cat_gms,
        "grand_gms": grand_gms,
        "cfg_stats": cfg_stats,
        "med_iqr_all": med_iqr_all,
        "med_iqr_last": med_iqr_last,
        "sp_fast": sp_fast,
        "sp_off": sp_off,
        "sp_strict": sp_strict,
        "sp_prov": sp_prov,
        "n_cf": len(data.get("common_fast_workloads", wls)),
        "n_co": len(data.get("common_off_workloads", wls)),
        "n_cs": len(data.get("common_strict_workloads", [])),
        "n_cp": len(data.get("common_prov_workloads", [])),
        "clabels": clabels,
    }


def select_x_ticks(versions: list[str], max_labels: int = 8) -> set[int]:
    n = len(versions)
    if n <= max_labels:
        return set(range(n))
    min_step = max(2, math.ceil((n - 1) / (max_labels - 1)))
    keep = {0, n - 1}
    last_kept = 0
    for i in range(1, n - 1):
        if i - last_kept >= min_step and (n - 1 - i) >= min_step:
            keep.add(i)
            last_kept = i
    return keep


def resolve_label_y(items: list[dict], min_gap: float, y_min: float, y_max: float) -> list[dict]:
    sorted_items = sorted(items, key=lambda d: d["raw_y"])
    ys = [max(y_min, min(y_max, d["raw_y"])) for d in sorted_items]
    for i in range(1, len(ys)):
        if ys[i] - ys[i - 1] < min_gap:
            ys[i] = ys[i - 1] + min_gap
    if ys and ys[-1] > y_max:
        ys[-1] = y_max
        for i in range(len(ys) - 2, -1, -1):
            if ys[i + 1] - ys[i] < min_gap:
                ys[i] = ys[i + 1] - min_gap
    if ys and ys[0] < y_min:
        ys[0] = y_min
        for i in range(1, len(ys)):
            if ys[i] - ys[i - 1] < min_gap:
                ys[i] = min(y_max, ys[i - 1] + min_gap)
    out = []
    for d, yy in zip(sorted_items, ys):
        nd = dict(d)
        nd["label_y"] = yy
        out.append(nd)
    return out


def render_logo(x: float, y: float, size: float) -> str:
    s = size / 512.0
    return (
        f'<g transform="translate({x:.2f},{y:.2f}) scale({s:.6f})">'
        f'<polygon points="40,152 112,152 176,256 112,360 40,360 104,256" fill="#06B6D4"/>'
        f'<polygon points="192,256 194,255 470,255 472,256 292,400" fill="#0284C7"/>'
        f'<path fill="#38BDF8" fill-rule="evenodd" '
        f'd="M192 256 L292 112 L472 256 Z M352 202 L376 224 L352 246 L328 224 Z"/>'
        f'</g>'
    )


def svg_text(
    x: float,
    y: float,
    text: str,
    size: float = 14,
    fill: str = "#F8FAFC",
    weight: str | int = "normal",
    anchor: str = "start",
    font: str = FONT_SANS,
    dy: str = "0.35em",
    opacity: float | None = None,
    letter_spacing: str | None = None,
) -> str:
    attrs = [
        f'x="{x:.2f}"',
        f'y="{y:.2f}"',
        f'fill="{fill}"',
        f'font-family="{font}"',
        f'font-size="{size}"',
        f'font-weight="{weight}"',
        f'text-anchor="{anchor}"',
    ]
    if dy:
        attrs.append(f'dy="{dy}"')
    if opacity is not None:
        attrs.append(f'opacity="{opacity:.2f}"')
    if letter_spacing:
        attrs.append(f'letter-spacing="{letter_spacing}"')
    return f'<text {" ".join(attrs)}>{escape(text)}</text>'


def svg_pill(
    x: float,
    y: float,
    w: float,
    h: float,
    text: str,
    bg: str,
    fg: str,
    border: str | None = None,
    size: float = 12,
    weight: str | int = "600",
    font: str = FONT_SANS,
    rx: float | None = None,
) -> str:
    r = h / 2.0 if rx is None else rx
    b = f' stroke="{border}" stroke-width="1"' if border else ""
    return (
        f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" rx="{r:.2f}" fill="{bg}"{b}/>'
        + svg_text(x + w / 2.0, y + h / 2.0, text, size=size, fill=fg, weight=weight, anchor="middle", font=font)
    )


def render_sparkline(
    x: float,
    y: float,
    w: float,
    h: float,
    vals: list[float | None],
    stroke: str,
    baseline_col: str,
    end_dot_col: str | None = None,
    fill_area: str | None = None,
) -> str:
    valid = [v for v in vals if v is not None and v > 0]
    if len(valid) < 2:
        return ""
    logs = [math.log10(v) if (v is not None and v > 0) else None for v in vals]
    vlogs = [lv for lv in logs if lv is not None]
    lo = min(min(vlogs), 0.0) - 0.08
    hi = max(max(vlogs), 0.0) + 0.08
    if hi - lo < 0.25:
        mid = (hi + lo) / 2.0
        lo, hi = mid - 0.15, mid + 0.15

    n = len(vals)
    pts = []
    for i, lv in enumerate(logs):
        if lv is None:
            continue
        px = x + (i / max(1, n - 1)) * w
        t = (lv - lo) / (hi - lo)
        py = y + h - t * h
        pts.append((px, py))

    t0 = (0.0 - lo) / (hi - lo)
    y_1x = y + h - t0 * h
    out = [
        f'<line x1="{x:.1f}" y1="{y_1x:.1f}" x2="{x + w:.1f}" y2="{y_1x:.1f}" '
        f'stroke="{baseline_col}" stroke-width="1" stroke-dasharray="2,2"/>'
    ]
    if fill_area and len(pts) >= 2:
        area_pts = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
        area_pts += f" {pts[-1][0]:.1f},{y + h:.1f} {pts[0][0]:.1f},{y + h:.1f}"
        out.append(f'<polygon points="{area_pts}" fill="{fill_area}" opacity="0.24"/>')

    poly = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
    out.append(
        f'<polyline points="{poly}" fill="none" stroke="{stroke}" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round"/>'
    )
    if end_dot_col and pts:
        lx, ly = pts[-1]
        out.append(f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="2.8" fill="{end_dot_col}"/>')
    return "".join(out)


def cell_colors_amoled(val: float | None, th: dict, err: str = "") -> tuple[str, str]:
    if val is None or math.isnan(val):
        if "timeout" in err or not err:
            return "#7F1D1D", "#FEE2E2"
        return th["na_bg"], th["na_fg"]
    if val <= 0.45:
        return "#0D4A44", "#99F6E4"
    if val <= 0.72:
        return "#07332F", "#5EEAD4"
    if val <= 0.94:
        return "#062422", "#2DD4BF"
    if val <= 1.07:
        return "#111622", "#CBD5E1"
    if val <= 1.35:
        return "#2A1F0A", "#FDE68A"
    if val <= 2.20:
        return "#3A1E0A", "#FDBA74"
    if val <= 5.00:
        return "#451217", "#FCA5A5"
    return "#7F1D1D", "#FEE2E2"


def cell_colors_light(val: float | None, th: dict, err: str = "") -> tuple[str, str]:
    if val is None or math.isnan(val):
        if "timeout" in err or not err:
            return "#FEE2E2", "#991B1B"
        return th["na_bg"], th["na_fg"]
    if val <= 0.45:
        return "#0F766E", "#FFFFFF"
    if val <= 0.72:
        return "#99F6E4", "#0F172A"
    if val <= 0.94:
        return "#CCFBF1", "#0F172A"
    if val <= 1.07:
        return "#F1F5F9", "#0F172A"
    if val <= 1.35:
        return "#FEF3C7", "#78350F"
    if val <= 2.20:
        return "#FED7AA", "#7C2D12"
    if val <= 5.00:
        return "#FCA5A5", "#7F1D1D"
    return "#DC2626", "#FFFFFF"


def showdown_rows(s: dict, pal: dict[str, str]) -> list[dict]:
    sl, sf = s["s_last"], s["s_first"]
    vl, vf = s["v_last"], s["v_first"]
    cl = s["clabels"]
    grand = s["grand_gms"]
    stats = s["cfg_stats"]

    specs = [
        (f"{sl}_o3_fast",  f"FS v{vl} -O3 fast",             pal["o3_fast"],    True),
        (f"{sl}_fast",     f"FS v{vl} -O2 fast (def)",       pal["fast"],       True),
        (f"{sl}_off",      f"FS v{vl} -O2 off",              pal["off"],        True),
        (f"{sl}_verified", f"FS v{vl} -O2 verified",         pal["verified"],   True),
        (f"{sl}_strict",   f"FS v{vl} -O2 strict",           pal["strict"],     True),
        (f"{sl}_prov",     f"FS v{vl} -O2 provenance",       pal["prov"],       True),
        ("clang_o3",       f"{cl['clang']} -O3 (unchecked)", pal["clang"],      False),
        ("gcc_o3",         f"{cl['gcc']} -O3 (unchecked)",   pal["gcc"],        False),
        ("rust_o3",        f"{cl['rustc']} -O3 (safe)",      pal["rust"],       False),
        ("go",             f"{cl['go']} (GC + bounds)",      pal["go"],         False),
        ("v_prod",         f"{cl['v']} -prod (Boehm GC)",    pal["v"],          False),
        ("gcc_asan",       f"{cl['gcc']} -O2 (ASan+UBSan)",  pal["gcc_asan"],   False),
        ("clang_asan",     f"{cl['clang']} -O2 (ASan+UBSan)",pal["clang_asan"], False),
        (f"{sf}_fast",     f"FS v{vf} -O2 fast (1st)",       pal["v_first"],    False),
    ]
    rows = []
    for cid, label, col, is_latest in specs:
        if cid not in grand or cid not in stats:
            continue
        st = stats[cid]
        rows.append({
            "id": cid,
            "label": label,
            "color": col,
            "is_latest": is_latest,
            "is_default": cid == f"{sl}_fast",
            "is_partial": st["completed"] < st["total"],
            "gm": grand[cid],
            "compile_ms": st["mean_compile_ms"],
            "med_rss_kb": st["median_rss_kb"],
            "peak_rss_kb": st["peak_rss_kb"],
        })
    rows.sort(key=lambda r: r["gm"])
    return rows


def render_infographic(s: dict, theme_name: str = "amoled") -> str:
    th = THEMES[theme_name]
    pal = th["series"]
    is_dark = (theme_name == "amoled")
    cell_fn = cell_colors_amoled if is_dark else cell_colors_light

    n_wls = s["n_wls"]
    has_panel_e = (n_wls > 26)
    row_h_c = 26.5 if has_panel_e else 29.5
    by = 776
    if has_panel_e:
        bh = round(76 + 40 + (n_wls + 1) * row_h_c + (len(s["cats"]) - 1) * 4 + 28)
    else:
        bh = 916
    W = 2400
    H = by + bh + 86

    BG = th["bg"]
    CARD = th["card"]
    PLOT_BG = th["plot_bg"]
    BORDER = th["border"]
    GRID = th["grid"]
    FG = th["fg"]
    MUTED = th["muted"]
    SUBTLE = th["subtle"]

    versions = s["versions"]
    n_vers = len(versions)
    sl, sf, sp = s["s_last"], s["s_first"], s["s_prev"]
    vl, vf, vp = s["v_last"], s["v_first"], s["v_prev"]
    grand = s["grand_gms"]
    stats = s["cfg_stats"]
    cl = s["clabels"]
    sys_info = s["sys"]

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
        "<defs>",
        '<linearGradient id="brandBar" x1="0" y1="0" x2="1" y2="0">'
        '<stop offset="0%" stop-color="#06B6D4"/>'
        '<stop offset="50%" stop-color="#0284C7"/>'
        '<stop offset="100%" stop-color="#38BDF8"/>'
        "</linearGradient>",
        f'<linearGradient id="fastGrad" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0%" stop-color="{pal["fast"]}" stop-opacity="{th["fast_grad_top"]}"/>'
        f'<stop offset="100%" stop-color="{pal["fast"]}" stop-opacity="{th["fast_grad_bot"]}"/>'
        "</linearGradient>",
        "</defs>",
        f'<rect width="{W}" height="{H}" fill="{BG}"/>',
        f'<rect x="0" y="0" width="{W}" height="5" fill="url(#brandBar)"/>',
    ]

    # ---- Header ----
    parts.append(render_logo(48, 34, 72))
    parts.append(svg_text(138, 56, "FicshScript Compiler Benchmarks", size=34, fill=FG, weight="800"))
    sub = (
        f"Host: {sys_info['cpu']} ({sys_info['physical_cores']}P/{sys_info['logical_cpus']}L, {sys_info['governor']} gov)  ·  "
        f"{n_wls} Workloads × {s['trials']} interleaved trials (median IQR {s['med_iqr_all']:.2f}%, "
        f"v{vl} {s['med_iqr_last']:.2f}%)  ·  Baseline: {cl['clang']} -O3 = 1.00x"
    )
    parts.append(svg_text(138, 95, sub, size=14.5, fill=MUTED, weight="500"))
    parts.append(svg_pill(
        W - 410, 44, 362, 42,
        f"v{vf} → v{vl}  ·  {n_vers} Releases",
        bg=th["header_pill_bg"], fg=th["header_pill_fg"], border=th["header_pill_bd"],
        size=15, weight="700", rx=21,
    ))

    # ---- KPI Strip ----
    kp = th["kpi_pills"]
    fast_sub = f"{fmt_speedup(s['sp_fast'])} faster ({s['n_cf']}/{n_wls} common)" if s["n_cf"] < n_wls else f"{fmt_speedup(s['sp_fast'])} faster vs v{vf}"
    kpis = [
        ("DEFAULT MODE (-O2 FAST)", fmt_ratio(grand[f"{sl}_fast"]),   f"vs {cl['clang']} -O3", fast_sub, pal["fast"], *kp["fast"]),
        ("STRICT MEMORY SAFETY",    fmt_ratio(grand[f"{sl}_strict"]), f"vs {cl['clang']} -O3", f"{fmt_speedup(s['sp_strict'])} faster ({s['n_cs']}/{n_wls} common)", pal["strict"], *kp["strict"]),
        ("PROVENANCE VERIFIER",     fmt_ratio(grand[f"{sl}_prov"]),   f"vs {cl['clang']} -O3", f"{fmt_speedup(s['sp_prov'])} faster ({s['n_cp']}/{n_wls} common)", pal["prov"], *kp["prov"]),
        ("COMPILE & FOOTPRINT",     fmt_ms(stats[f"{sl}_fast"]["mean_compile_ms"]), "mean compile (fast)",
         f"RSS {fmt_size_kb(stats[f'{sl}_fast']['median_rss_kb'])} (peak {fmt_size_kb(stats[f'{sl}_fast']['peak_rss_kb'])})", pal["off"], *kp["build"]),
    ]
    kw = (W - 96 - 3 * 24) / 4.0
    for idx, (ktitle, kval, kunit, kpill, kacc, kpbg, kpfg, kpbd) in enumerate(kpis):
        kx = 48 + idx * (kw + 24)
        ky, kh = 136, 108
        parts.append(f'<rect x="{kx:.1f}" y="{ky}" width="{kw:.1f}" height="{kh}" rx="12" fill="{CARD}" stroke="{BORDER}" stroke-width="1.2"/>')
        parts.append(f'<rect x="{kx:.1f}" y="{ky}" width="6" height="{kh}" rx="3" fill="{kacc}"/>')
        parts.append(svg_text(kx + 22, ky + 24, ktitle, size=12, fill=SUBTLE, weight="700", letter_spacing="0.8"))
        parts.append(svg_text(kx + 22, ky + 68, kval, size=32, fill=FG, weight="800", font=FONT_MONO))
        parts.append(svg_text(kx + 195, ky + 72, kunit, size=12.5, fill=MUTED, weight="500"))
        parts.append(svg_pill(kx + kw - 234, ky + 14, 218, 28, kpill, bg=kpbg, fg=kpfg, border=kpbd, size=11.5, weight="700", rx=14))

    # ---- Middle Row: Panel A + Panel B ----
    py, ph = 266, 488
    pw1 = 1268
    pw2 = W - 96 - 24 - pw1
    px1, px2 = 48, 48 + pw1 + 24

    # Panel A
    parts.append(f'<rect x="{px1}" y="{py}" width="{pw1}" height="{ph}" rx="14" fill="{CARD}" stroke="{BORDER}" stroke-width="1.2"/>')
    parts.append(svg_text(px1 + 24, py + 28, f"A. Release Trajectory Across Memory Modes ({n_wls} Workloads)", size=18, fill=FG, weight="700"))
    parts.append(svg_text(px1 + 24, py + 52, f"Grand geomean vs {cl['clang']} -O3 (log scale, lower = faster). Asterisk (*) indicates subset before feature support.", size=12.5, fill=MUTED))

    modes_a = [
        ("prov",   "Provenance",     pal["prov"],   "diamond", 2.6, ""),
        ("strict", "Strict",         pal["strict"], "square",  2.6, ""),
        ("fast",   "Fast (Default)", pal["fast"],   "circle",  3.8, ""),
        ("off",    "Off",            pal["off"],    "tri",     2.2, "6,4"),
    ]
    lx0 = px1 + pw1 - 455
    for mi, (_, mlbl, mcol, _, lw, dash) in enumerate(modes_a):
        mx = lx0 + mi * 110
        my = py + 28
        da = f' stroke-dasharray="{dash}"' if dash else ""
        parts.append(f'<line x1="{mx}" y1="{my}" x2="{mx + 20}" y2="{my}" stroke="{mcol}" stroke-width="{lw}"{da}/>')
        parts.append(svg_text(mx + 26, my, mlbl, size=12, fill=FG, weight="600"))

    ax_x, ax_y, ax_w, ax_h = px1 + 82, py + 78, pw1 - 248, ph - 134
    parts.append(f'<rect x="{ax_x}" y="{ax_y}" width="{ax_w}" height="{ax_h}" rx="8" fill="{PLOT_BG}"/>')

    y_lo, y_hi = math.log10(0.48), math.log10(30.0)

    def y_map_a(val: float) -> float:
        t = (math.log10(max(0.48, min(30.0, val))) - y_lo) / (y_hi - y_lo)
        return ax_y + ax_h - t * ax_h

    def x_map_a(i: int) -> float:
        if n_vers <= 1:
            return ax_x + ax_w / 2.0
        return ax_x + 28 + (i / (n_vers - 1)) * (ax_w - 56)

    if is_dark:
        y_one_a = y_map_a(1.0)
        parts.append(f'<rect x="{ax_x}" y="{y_one_a:.1f}" width="{ax_w}" height="{ax_y + ax_h - y_one_a:.1f}" fill="#042F2E" opacity="0.22"/>')

    for tick in [0.5, 0.75, 1.0, 2.0, 5.0, 10.0, 20.0]:
        ty = y_map_a(tick)
        is_one = (tick == 1.0)
        parts.append(
            f'<line x1="{ax_x}" y1="{ty:.1f}" x2="{ax_x + ax_w}" y2="{ty:.1f}" '
            f'stroke="{th["baseline"] if is_one else GRID}" stroke-width="{"1.5" if is_one else "1"}" '
            f'{"stroke-dasharray=\"5,4\"" if is_one else ""}/>'
        )
        parts.append(svg_text(ax_x - 10, ty, "1.00x" if is_one else f"{tick:g}x", size=11.5, fill=FG if is_one else SUBTLE, weight="700" if is_one else "500", anchor="end", font=FONT_MONO))

    refs_a = [
        ("gcc_asan", f"{cl['gcc']} ASan ({grand['gcc_asan']:.2f}x)", pal["gcc_asan"], 0.85, "end"),
        ("go",       f"{cl['go']} ({grand['go']:.2f}x)",             pal["go"],       0.85, "end"),
        ("rust_o3",  f"{cl['rustc']} safe ({grand['rust_o3']:.2f}x)",pal["rust"],     0.88, "start"),
    ]
    for rcid, rlbl, rcol, ralpha, ranc in refs_a:
        ry = y_map_a(grand[rcid])
        parts.append(f'<line x1="{ax_x}" y1="{ry:.1f}" x2="{ax_x + ax_w}" y2="{ry:.1f}" stroke="{rcol}" stroke-width="1.3" stroke-dasharray="3,4" opacity="{ralpha}"/>')
        rx = (ax_x + ax_w - 14) if ranc == "end" else (ax_x + 12)
        parts.append(svg_text(rx, ry - 9, rlbl, size=11, fill=rcol, weight="700", anchor=ranc))
    parts.append(svg_text(ax_x + 12, y_map_a(1.0) + 12, f"{cl['clang']} -O3 baseline (1.00x)", size=11, fill=th["baseline_txt"], weight="700"))

    keep_x = select_x_ticks(versions, max_labels=9)
    for i, v in enumerate(versions):
        xi = x_map_a(i)
        parts.append(f'<line x1="{xi:.1f}" y1="{ax_y}" x2="{xi:.1f}" y2="{ax_y + ax_h}" stroke="{GRID}" stroke-width="0.8" stroke-dasharray="2,3"/>')
        if i in keep_x:
            parts.append(svg_text(xi, ax_y + ax_h + 18, f"v{v}", size=11.5, fill=FG if i == n_vers - 1 else MUTED, weight="700" if i == n_vers - 1 else "600", anchor="middle", font=FONT_MONO))

    fast_pts = [(x_map_a(i), y_map_a(grand[f"{ver_slug(v)}_fast"])) for i, v in enumerate(versions)]
    area_d = "M " + " L ".join(f"{px:.1f} {pyy:.1f}" for px, pyy in fast_pts)
    area_d += f" L {fast_pts[-1][0]:.1f} {ax_y + ax_h:.1f} L {fast_pts[0][0]:.1f} {ax_y + ax_h:.1f} Z"
    parts.append(f'<path d="{area_d}" fill="url(#fastGrad)"/>')

    end_callouts = []
    start_callouts = []
    me = th["marker_edge"]
    for mid, mlbl, mcol, mk, lw, dash in modes_a:
        pts = [(x_map_a(i), y_map_a(grand[f"{ver_slug(v)}_{mid}"]), grand[f"{ver_slug(v)}_{mid}"], v) for i, v in enumerate(versions)]
        d_str = "M " + " L ".join(f"{px:.1f} {pyy:.1f}" for px, pyy, _, _ in pts)
        da = f' stroke-dasharray="{dash}"' if dash else ""
        parts.append(f'<path d="{d_str}" fill="none" stroke="{mcol}" stroke-width="{lw}" stroke-linecap="round" stroke-linejoin="round"{da}/>')
        for idx_p, (px, pyy, _, _) in enumerate(pts):
            r = 5.5 if (idx_p in (0, n_vers - 1) or mid == "fast") else 3.8
            if mk == "diamond":
                parts.append(f'<polygon points="{px:.1f},{pyy-r:.1f} {px+r:.1f},{pyy:.1f} {px:.1f},{pyy+r:.1f} {px-r:.1f},{pyy:.1f}" fill="{mcol}" stroke="{me}" stroke-width="1.3"/>')
            elif mk == "square":
                parts.append(f'<rect x="{px-r:.1f}" y="{pyy-r:.1f}" width="{2*r:.1f}" height="{2*r:.1f}" fill="{mcol}" stroke="{me}" stroke-width="1.3"/>')
            elif mk == "tri":
                parts.append(f'<polygon points="{px:.1f},{pyy-r:.1f} {px+r:.1f},{pyy+r:.1f} {px-r:.1f},{pyy+r:.1f}" fill="{mcol}" stroke="{me}" stroke-width="1.3"/>')
            else:
                parts.append(f'<circle cx="{px:.1f}" cy="{pyy:.1f}" r="{r:.1f}" fill="{mcol}" stroke="{me}" stroke-width="1.5"/>')

        v0_val = pts[0][2]
        st0 = stats[f"{sf}_{mid}"]
        star0 = "*" if st0["completed"] < st0["total"] else ""
        start_callouts.append({"raw_y": pts[0][1], "text": f"{fmt_ratio(v0_val)}{star0}", "color": mcol, "x": pts[0][0]})

        vl_val = pts[-1][2]
        end_callouts.append({"raw_y": pts[-1][1], "text": f"{mlbl.split()[0]} {fmt_ratio(vl_val)}", "color": mcol, "x": pts[-1][0]})

    for sc in resolve_label_y(start_callouts, min_gap=20, y_min=ax_y + 14, y_max=ax_y + ax_h - 14):
        sx, sy = sc["x"] + 11, sc["label_y"]
        parts.append(f'<line x1="{sc["x"] + 4:.1f}" y1="{sc["raw_y"]:.1f}" x2="{sx:.1f}" y2="{sy:.1f}" stroke="{sc["color"]}" stroke-width="1" opacity="0.75"/>')
        parts.append(svg_text(sx + 3, sy, sc["text"], size=11, fill=sc["color"], weight="700", font=FONT_MONO))

    end_x_box = ax_x + ax_w + 16
    for ec in resolve_label_y(end_callouts, min_gap=28, y_min=ax_y + 20, y_max=ax_y + ax_h - 16):
        parts.append(
            f'<path d="M {ec["x"] + 5:.1f} {ec["raw_y"]:.1f} L {end_x_box - 6:.1f} {ec["label_y"]:.1f}" '
            f'fill="none" stroke="{ec["color"]}" stroke-width="1.3" opacity="0.85"/>'
        )
        parts.append(svg_pill(
            end_x_box, ec["label_y"] - 12, 138, 24,
            ec["text"], bg=th["callout_bg"], fg=ec["color"], border=ec["color"], size=11.5, weight="700", font=FONT_MONO, rx=6,
        ))

    # Panel B: Per-Domain Dumbbell Progress
    parts.append(f'<rect x="{px2}" y="{py}" width="{pw2}" height="{ph}" rx="14" fill="{CARD}" stroke="{BORDER}" stroke-width="1.2"/>')
    parts.append(svg_text(px2 + 24, py + 28, "B. Per-Domain Progress (O(1) Dumbbell View)", size=18, fill=FG, weight="700"))
    parts.append(svg_text(px2 + 24, py + 52, f"v{vf} (slate) → v{vl} fast (teal) vs {cl['gcc']}, {cl['rustc']}, and {cl['go']}.", size=12.5, fill=MUTED))

    b_leg = [
        (f"v{vf}",      pal["v_first"], "circle",  0),
        (f"v{vl} fast", pal["fast"],    "circle",  92),
        ("GCC",         pal["gcc"],     "diamond", 206),
        ("Rust",        pal["rust"],    "tri",     272),
        ("Go",          pal["go"],      "square",  340),
    ]
    blx = px2 + pw2 - 414
    for blbl, bcol, bshape, boff in b_leg:
        bx = blx + boff
        by_l = py + 28
        if bshape == "circle":
            parts.append(f'<circle cx="{bx}" cy="{by_l}" r="5" fill="{bcol}"/>')
        elif bshape == "diamond":
            parts.append(f'<polygon points="{bx},{by_l-5} {bx+5},{by_l} {bx},{by_l+5} {bx-5},{by_l}" fill="{bcol}"/>')
        elif bshape == "tri":
            parts.append(f'<polygon points="{bx},{by_l-5} {bx+5},{by_l+4} {bx-5},{by_l+4}" fill="{bcol}"/>')
        else:
            parts.append(f'<rect x="{bx-4.5}" y="{by_l-4.5}" width="9" height="9" fill="{bcol}"/>')
        parts.append(svg_text(bx + 10, by_l, blbl, size=11.5, fill=FG, weight="600"))

    bx_x, bx_y, bx_w, bx_h = px2 + 160, py + 82, pw2 - 285, ph - 134
    parts.append(f'<rect x="{bx_x}" y="{bx_y}" width="{bx_w}" height="{bx_h}" rx="8" fill="{PLOT_BG}"/>')
    b_lo, b_hi = math.log10(0.40), math.log10(9.0)

    def x_map_b(val: float) -> float:
        t = (math.log10(max(0.40, min(9.0, val))) - b_lo) / (b_hi - b_lo)
        return bx_x + t * bx_w

    for tick in [0.5, 1.0, 2.0, 4.0, 8.0]:
        tx = x_map_b(tick)
        is_one = (tick == 1.0)
        parts.append(
            f'<line x1="{tx:.1f}" y1="{bx_y}" x2="{tx:.1f}" y2="{bx_y + bx_h}" '
            f'stroke="{th["baseline"] if is_one else GRID}" stroke-width="{"1.6" if is_one else "1"}" '
            f'{"stroke-dasharray=\"5,4\"" if is_one else ""}/>'
        )
        parts.append(svg_text(tx, bx_y + bx_h + 18, "1.00x" if is_one else f"{tick:g}x", size=11.5, fill=FG if is_one else SUBTLE, weight="700" if is_one else "500", anchor="middle", font=FONT_MONO))
    parts.append(svg_text(bx_x + bx_w / 2.0, bx_y + bx_h + 38, f"Category Geomean vs {cl['clang']} -O3 (log scale, left = faster)", size=11.5, fill=MUTED, anchor="middle"))

    cat_short = {
        "numeric": "Numeric & SIMD",
        "int_ctrl": "Int & Control",
        "data_struct": "Data Structs",
        "strings_mem": "Strings & Mem",
        "alloc_safety": "Alloc & Dispatch",
        "mt": "MT, Sync & Net",
    }
    row_h_b = bx_h / len(s["cats"])
    track_bd = f' stroke="{th["dumbbell_track_bd"]}" stroke-width="0.8"' if th["dumbbell_track_bd"] else ""
    for ci, cat in enumerate(s["cats"]):
        cid = cat["id"]
        cg = s["cat_gms"][cid]
        cy = bx_y + (ci + 0.5) * row_h_b
        if ci > 0:
            parts.append(f'<line x1="{bx_x}" y1="{bx_y + ci * row_h_b:.1f}" x2="{bx_x + bx_w}" y2="{bx_y + ci * row_h_b:.1f}" stroke="{GRID}" stroke-width="0.9"/>')
        parts.append(svg_text(bx_x - 14, cy, cat_short.get(cid, cat["title"]), size=13, fill=FG, weight="700", anchor="end"))

        v_f = cg[f"{sf}_fast"]
        v_l = cg[f"{sl}_fast"]
        x_f, x_l = x_map_b(v_f), x_map_b(v_l)
        rx0, rx1 = min(x_f, x_l), max(x_f, x_l)
        parts.append(f'<rect x="{rx0:.1f}" y="{cy - 5:.1f}" width="{max(2.0, rx1 - rx0):.1f}" height="10" rx="5" fill="{th["dumbbell_track"]}"{track_bd}/>')
        parts.append(f'<line x1="{x_f:.1f}" y1="{cy:.1f}" x2="{x_l:.1f}" y2="{cy:.1f}" stroke="{pal["fast"]}" stroke-width="2.6"/>')

        xgcc = x_map_b(cg["gcc_o3"])
        xrust = x_map_b(cg["rust_o3"])
        xgo = x_map_b(cg["go"])
        parts.append(f'<polygon points="{xgcc:.1f},{cy-6:.1f} {xgcc+6:.1f},{cy:.1f} {xgcc:.1f},{cy+6:.1f} {xgcc-6:.1f},{cy:.1f}" fill="{pal["gcc"]}" stroke="{me}" stroke-width="1"/>')
        parts.append(f'<polygon points="{xrust:.1f},{cy-6:.1f} {xrust+6:.1f},{cy+5:.1f} {xrust-6:.1f},{cy+5:.1f}" fill="{pal["rust"]}" stroke="{me}" stroke-width="1"/>')
        parts.append(f'<rect x="{xgo-5:.1f}" y="{cy-5:.1f}" width="10" height="10" fill="{pal["go"]}" stroke="{me}" stroke-width="1"/>')

        parts.append(f'<circle cx="{x_f:.1f}" cy="{cy:.1f}" r="6.5" fill="{pal["v_first"]}" stroke="{me}" stroke-width="1.5"/>')
        parts.append(f'<circle cx="{x_l:.1f}" cy="{cy:.1f}" r="7.5" fill="{pal["fast"]}" stroke="{me}" stroke-width="1.8"/>')

        sp_c = v_f / v_l
        parts.append(svg_text(bx_x + bx_w + 14, cy - 8, fmt_ratio(v_l), size=13.5, fill=pal["fast"] if is_dark else "#0F766E", weight="800", font=FONT_MONO))
        parts.append(svg_text(bx_x + bx_w + 14, cy + 10, f"{sp_c:.1f}× gain", size=11, fill=MUTED, weight="600"))

    # ---- Bottom Row: Panel C + Panel D (+ Panel E if >26 workloads) ----
    bw1 = 1244
    bw2 = W - 96 - 24 - bw1
    bx1, bx2 = 48, 48 + bw1 + 24

    parts.append(f'<rect x="{bx1}" y="{by}" width="{bw1}" height="{bh}" rx="14" fill="{CARD}" stroke="{BORDER}" stroke-width="1.2"/>')
    parts.append(svg_text(bx1 + 24, by + 28, f"C. All {n_wls} Workloads: Trajectory Sparkline & Multi-Language Matrix", size=18, fill=FG, weight="700"))
    parts.append(svg_text(bx1 + 24, by + 51, f"All ratios vs {cl['clang']} -O3 = 1.00x (teal = faster). Sparkline plots v{vf}..v{vl} (--memory=fast); N/A = pre-feature.", size=12.5, fill=MUTED))

    go_ver = cl["go"].split()[-1] if " " in cl["go"] else ""
    v_ver = cl["v"].split()[-1] if " " in cl["v"] else "-prod"
    cols_c = [
        ("spark",  f"v{vf}→v{vl}", 104),
        (f"{sf}_fast",   f"v{vf}\nfast",  72),
        (f"{sp}_fast",   f"v{vp}\nfast",  72),
        (f"{sl}_fast",   f"v{vl}\nfast",  78),
        (f"{sl}_strict", f"v{vl}\nstrict",78),
        ("gcc_o3",       "GCC\n-O3",      70),
        ("rust_o3",      "Rust\nsafe",    70),
        ("go",           f"Go\n{go_ver}".strip(), 66),
        ("v_prod",       f"V\n{v_ver}",   66),
    ]
    name_col_w = 212
    tbl_x = bx1 + 24
    tbl_y = by + 76
    hdr_h = 40

    cx_cur = tbl_x + name_col_w
    parts.append(svg_text(tbl_x + 4, tbl_y + hdr_h / 2.0, "Workload", size=12, fill=MUTED, weight="700"))
    for cid, clbl, cw in cols_c:
        lines = clbl.split("\n")
        is_latest_col = (cid == f"{sl}_fast")
        if len(lines) == 1:
            parts.append(svg_text(cx_cur + cw / 2.0, tbl_y + hdr_h / 2.0, lines[0], size=11.5, fill=MUTED, weight="700", anchor="middle"))
        else:
            parts.append(svg_text(cx_cur + cw / 2.0, tbl_y + 13, lines[0], size=11, fill=pal["fast"] if is_latest_col else MUTED, weight="700", anchor="middle"))
            parts.append(svg_text(cx_cur + cw / 2.0, tbl_y + 29, lines[1], size=10.5, fill=pal["fast"] if is_latest_col else MUTED, weight="700", anchor="middle"))
        cx_cur += cw

    prev_cat = None
    ry_cur = tbl_y + hdr_h + 2
    for w in s["ordered_wls"]:
        if prev_cat is not None and w["category"] != prev_cat:
            parts.append(f'<line x1="{tbl_x}" y1="{ry_cur:.1f}" x2="{tbl_x + bw1 - 48:.1f}" y2="{ry_cur:.1f}" stroke="{th["row_divider"]}" stroke-width="1.2"/>')
            ry_cur += 4
        prev_cat = w["category"]

        ref_rec = get_rec(w, "clang_o3")
        ref_ms = ref_rec["runtime"]["median_ms"] if ref_rec else 1.0
        parts.append(svg_text(tbl_x + 4, ry_cur + row_h_c / 2.0, w["short"], size=11.8 if has_panel_e else 12, fill=FG, weight="600"))

        cx_cur = tbl_x + name_col_w
        for cid, _, cw in cols_c:
            if cid == "spark":
                sp_vals = []
                for v in versions:
                    r = get_rec(w, f"{ver_slug(v)}_fast")
                    sp_vals.append((r["runtime"]["median_ms"] / ref_ms) if r else None)
                parts.append(render_sparkline(
                    cx_cur + 8, ry_cur + 4, cw - 16, row_h_c - 8,
                    sp_vals, th["spark_line"], th["spark_base"], th["spark_dot"], th["spark_fill"],
                ))
            else:
                any_r = get_any_rec(w, cid)
                r = any_r if (any_r and "runtime" in any_r) else None
                err_s = any_r.get("error", "") if any_r else "missing"
                val = (r["runtime"]["median_ms"] / ref_ms) if r else None
                cbg, cfg = cell_fn(val, th, err_s)
                parts.append(f'<rect x="{cx_cur + 2:.1f}" y="{ry_cur + 2:.1f}" width="{cw - 4:.1f}" height="{row_h_c - 4:.1f}" rx="4" fill="{cbg}"/>')
                is_bold = cid in (f"{sl}_fast", f"{sl}_strict")
                parts.append(svg_text(cx_cur + cw / 2.0, ry_cur + row_h_c / 2.0, fmt_ratio(val, err_s), size=11.2 if has_panel_e else 11.5, fill=cfg, weight="800" if is_bold else "600", anchor="middle", font=FONT_MONO))
            cx_cur += cw
        ry_cur += row_h_c

    ry_cur += 4
    parts.append(f'<line x1="{tbl_x}" y1="{ry_cur:.1f}" x2="{tbl_x + bw1 - 48:.1f}" y2="{ry_cur:.1f}" stroke="{th["baseline"]}" stroke-width="1.8"/>')
    ry_cur += 4
    parts.append(svg_text(tbl_x + 4, ry_cur + row_h_c / 2.0, "GRAND GEOMEAN", size=12, fill=FG, weight="800"))
    cx_cur = tbl_x + name_col_w
    for cid, _, cw in cols_c:
        if cid == "spark":
            sp_vals = [grand[f"{ver_slug(v)}_fast"] for v in versions]
            parts.append(render_sparkline(
                cx_cur + 8, ry_cur + 4, cw - 16, row_h_c - 8,
                sp_vals, th["spark_gm_line"], th["spark_base"], th["spark_gm_dot"], th["spark_gm_fill"],
            ))
        else:
            val = grand.get(cid)
            cbg, cfg = cell_fn(val, th)
            parts.append(f'<rect x="{cx_cur + 2:.1f}" y="{ry_cur + 2:.1f}" width="{cw - 4:.1f}" height="{row_h_c - 4:.1f}" rx="4" fill="{cbg}" stroke="{BORDER}" stroke-width="0.8"/>')
            parts.append(svg_text(cx_cur + cw / 2.0, ry_cur + row_h_c / 2.0, fmt_ratio(val), size=11.5, fill=cfg, weight="800", anchor="middle", font=FONT_MONO))
        cx_cur += cw

    # Panel D: Overall Showdown
    d_h = 682 if has_panel_e else bh
    parts.append(f'<rect x="{bx2}" y="{by}" width="{bw2}" height="{d_h}" rx="14" fill="{CARD}" stroke="{BORDER}" stroke-width="1.2"/>')
    parts.append(svg_text(bx2 + 24, by + 28, f"D. Overall Showdown ({n_wls} Workloads)", size=18, fill=FG, weight="700"))
    parts.append(svg_text(bx2 + 24, by + 51, "Sorted fastest-first. Fixed O(1) rows: latest FicshScript tiers + v1st anchor* + references.", size=12.5, fill=MUTED))

    srows = showdown_rows(s, pal)
    dx_lbl = bx2 + 24
    dx_bar = bx2 + 245
    dx_bar_w = 435
    dx_rt = dx_bar + dx_bar_w + 18
    dx_cmp = dx_rt + 78
    dx_rss = dx_cmp + 96
    dy_hdr = by + 90

    parts.append(svg_text(dx_lbl, dy_hdr, "Toolchain / Mode", size=11.5, fill=MUTED, weight="700"))
    parts.append(svg_text(dx_rt + 54, dy_hdr, "Runtime", size=11.5, fill=MUTED, weight="700", anchor="end"))
    parts.append(svg_text(dx_cmp + 76, dy_hdr, "Compile", size=11.5, fill=MUTED, weight="700", anchor="end"))
    parts.append(svg_text(dx_rss + 82, dy_hdr, "Med RSS", size=11.5, fill=MUTED, weight="700", anchor="end"))
    parts.append(f'<line x1="{dx_lbl}" y1="{dy_hdr + 14}" x2="{bx2 + bw2 - 24}" y2="{dy_hdr + 14}" stroke="{BORDER}" stroke-width="1"/>')

    max_gm = max(r["gm"] for r in srows) * 1.06
    x_one_d = dx_bar + (1.0 / max_gm) * dx_bar_w
    dy_start = dy_hdr + 24
    d_row_h = (d_h - 150) / len(srows)

    parts.append(f'<line x1="{x_one_d:.1f}" y1="{dy_start - 6:.1f}" x2="{x_one_d:.1f}" y2="{dy_start + len(srows) * d_row_h:.1f}" stroke="{th["baseline"]}" stroke-width="1.3" stroke-dasharray="4,3" opacity="0.8"/>')
    parts.append(svg_text(x_one_d, dy_start + len(srows) * d_row_h + 14, f"1.00x {cl['clang']} -O3", size=11, fill=th["baseline_txt"], weight="700", anchor="middle"))

    for ri, r in enumerate(srows):
        ry = dy_start + ri * d_row_h
        cy = ry + d_row_h / 2.0
        if r["is_default"]:
            parts.append(f'<rect x="{dx_lbl - 8}" y="{ry + 2:.1f}" width="{bw2 - 32}" height="{d_row_h - 4:.1f}" rx="8" fill="{th["row_default_bg"]}" stroke="{th["row_default_bd"]}" stroke-width="1.2"/>')
        elif ri % 2 == 1:
            parts.append(f'<rect x="{dx_lbl - 8}" y="{ry + 2:.1f}" width="{bw2 - 32}" height="{d_row_h - 4:.1f}" rx="6" fill="{th["row_stripe"]}"/>')

        lbl_fill = FG if (r["is_latest"] or not is_dark) else MUTED
        lbl_str = r["label"] + ("*" if r["is_partial"] else "")
        parts.append(svg_text(dx_lbl, cy, lbl_str, size=12.5, fill=lbl_fill, weight="800" if r["is_latest"] else "600"))
        bar_w = max(4.0, (r["gm"] / max_gm) * dx_bar_w)
        parts.append(f'<rect x="{dx_bar}" y="{cy - 9:.1f}" width="{bar_w:.1f}" height="18" rx="5" fill="{r["color"]}"/>')
        rt_fill = th["row_default_rt"] if r["is_default"] else FG
        parts.append(svg_text(dx_rt + 54, cy, fmt_ratio(r["gm"]), size=12.5, fill=rt_fill, weight="800" if r["is_latest"] else "600", anchor="end", font=FONT_MONO))
        parts.append(svg_text(dx_cmp + 76, cy, fmt_ms(r["compile_ms"]), size=12, fill=MUTED, weight="600", anchor="end", font=FONT_MONO))
        parts.append(svg_text(dx_rss + 82, cy, fmt_size_kb(r["med_rss_kb"]), size=12, fill=MUTED, weight="600", anchor="end", font=FONT_MONO))

    # Panel E: Per-Domain Multi-Toolchain Geomean Matrix (when >26 workloads)
    if has_panel_e:
        ey = by + d_h + 24
        eh = bh - d_h - 24
        parts.append(f'<rect x="{bx2}" y="{ey}" width="{bw2}" height="{eh}" rx="14" fill="{CARD}" stroke="{BORDER}" stroke-width="1.2"/>')
        parts.append(svg_text(bx2 + 24, ey + 28, "E. Per-Domain Geomean Summary Across Toolchains", size=18, fill=FG, weight="700"))
        parts.append(svg_text(bx2 + 24, ey + 51, f"Category geomean vs {cl['clang']} -O3 = 1.00x (all 6 domains <= 1.00x in v{vl} -O2 fast).", size=12.5, fill=MUTED))

        e_cols = [
            (f"{sf}_fast",   f"v{vf}\nfast*", 88),
            (f"{sp}_fast",   f"v{vp}\nfast",  88),
            (f"{sl}_fast",   f"v{vl}\nfast",  92),
            (f"{sl}_strict", f"v{vl}\nstrict",92),
            ("gcc_o3",       "GCC\n-O3",      84),
            ("rust_o3",      "Rust\nsafe",    84),
            ("go",           f"Go\n{go_ver}".strip(), 82),
            ("v_prod",       f"V\n{v_ver}",   82),
        ]
        e_name_w = bw2 - 48 - sum(cw for _, _, cw in e_cols)
        ex0 = bx2 + 24
        ey_hdr = ey + 78
        e_hdr_h = 40
        e_row_h = (eh - 134) / (len(s["cats"]) + 1)

        cx_e = ex0 + e_name_w
        parts.append(svg_text(ex0 + 4, ey_hdr + e_hdr_h / 2.0, "Domain", size=12, fill=MUTED, weight="700"))
        for cid, clbl, cw in e_cols:
            lines = clbl.split("\n")
            is_lc = (cid == f"{sl}_fast")
            parts.append(svg_text(cx_e + cw / 2.0, ey_hdr + 13, lines[0], size=11, fill=pal["fast"] if is_lc else MUTED, weight="700", anchor="middle"))
            parts.append(svg_text(cx_e + cw / 2.0, ey_hdr + 29, lines[1], size=10.5, fill=pal["fast"] if is_lc else MUTED, weight="700", anchor="middle"))
            cx_e += cw

        ry_e = ey_hdr + e_hdr_h + 4
        for cat in s["cats"]:
            cid = cat["id"]
            cg = s["cat_gms"][cid]
            parts.append(svg_text(ex0 + 4, ry_e + e_row_h / 2.0, cat_short.get(cid, cat["title"]), size=12.5, fill=FG, weight="700"))
            cx_e = ex0 + e_name_w
            for col_id, _, cw in e_cols:
                val = cg.get(col_id)
                cbg, cfg = cell_fn(val, th)
                parts.append(f'<rect x="{cx_e + 3:.1f}" y="{ry_e + 3:.1f}" width="{cw - 6:.1f}" height="{e_row_h - 6:.1f}" rx="5" fill="{cbg}"/>')
                is_b = col_id in (f"{sl}_fast", f"{sl}_strict")
                parts.append(svg_text(cx_e + cw / 2.0, ry_e + e_row_h / 2.0, fmt_ratio(val), size=12, fill=cfg, weight="800" if is_b else "600", anchor="middle", font=FONT_MONO))
                cx_e += cw
            ry_e += e_row_h

        parts.append(f'<line x1="{ex0}" y1="{ry_e + 1:.1f}" x2="{ex0 + bw2 - 48:.1f}" y2="{ry_e + 1:.1f}" stroke="{th["baseline"]}" stroke-width="1.5"/>')
        ry_e += 4
        parts.append(svg_text(ex0 + 4, ry_e + e_row_h / 2.0, "GRAND GEOMEAN", size=12.5, fill=FG, weight="800"))
        cx_e = ex0 + e_name_w
        for col_id, _, cw in e_cols:
            val = grand.get(col_id)
            cbg, cfg = cell_fn(val, th)
            parts.append(f'<rect x="{cx_e + 3:.1f}" y="{ry_e + 3:.1f}" width="{cw - 6:.1f}" height="{e_row_h - 6:.1f}" rx="5" fill="{cbg}" stroke="{BORDER}" stroke-width="0.9"/>')
            parts.append(svg_text(cx_e + cw / 2.0, ry_e + e_row_h / 2.0, fmt_ratio(val), size=12.5, fill=cfg, weight="800", anchor="middle", font=FONT_MONO))
            cx_e += cw

    # ---- Footer ----
    foot_1 = (
        f"* Notes: Equal category weight across all 6 domains ({n_wls} workloads). Every FicshScript release compiles with its own bundled std/. "
        f"Earlier releases lacked syntax/features for select newer workloads (N/A) or timed out (>20s);"
    )
    foot_2 = (
        f"  apples-to-apples common-subset speedups (v{vf} → v{vl}) are {fmt_speedup(s['sp_fast'])} ({s['n_cf']}/{n_wls} fast), "
        f"{fmt_speedup(s['sp_off'])} ({s['n_co']}/{n_wls} off), {fmt_speedup(s['sp_strict'])} ({s['n_cs']}/{n_wls} strict), "
        f"and {fmt_speedup(s['sp_prov'])} ({s['n_cp']}/{n_wls} prov). {cl['go']}/{cl['v']} run scalar loops on SIMD 01/02."
    )
    parts.append(svg_text(48, H - 52, foot_1, size=11.5, fill=SUBTLE))
    parts.append(svg_text(48, H - 31, foot_2, size=11.5, fill=SUBTLE))
    parts.append("</svg>")
    return "\n".join(parts)


def rasterize_svg(svg_path: Path, png_path: Path, width: int) -> str:
    if shutil.which("rsvg-convert"):
        subprocess.run(["rsvg-convert", "-w", str(width), str(svg_path), "-o", str(png_path)], check=True)
        return "rsvg-convert"
    if shutil.which("resvg"):
        subprocess.run(["resvg", "-w", str(width), str(svg_path), str(png_path)], check=True)
        return "resvg"
    if shutil.which("inkscape"):
        subprocess.run(["inkscape", str(svg_path), f"--export-filename={png_path}", f"--export-width={width}"], check=True)
        return "inkscape"
    try:
        import cairosvg  # type: ignore
        cairosvg.svg2png(url=str(svg_path), write_to=str(png_path), output_width=width)
        return "cairosvg"
    except ImportError:
        pass
    for magick_bin in ("magick", "convert"):
        if shutil.which(magick_bin):
            subprocess.run([magick_bin, "-background", "none", str(svg_path), "-resize", f"{width}x", str(png_path)], check=True)
            return magick_bin
    raise RuntimeError("No SVG rasterizer found. Install rsvg-convert (librsvg), resvg, inkscape, cairosvg, or ImageMagick.")


def main() -> None:
    ap = argparse.ArgumentParser(description="Plot FicshScript cross-version evolution & 6-language infographic")
    ap.add_argument("--input", default=str(ROOT / "benchmarks" / "results" / "26.3.1.0_ryzen7700x_evolution.json"))
    ap.add_argument("--output", default=str(ROOT / "assets" / "benchmark_26_3_1_0_evolution.png"))
    ap.add_argument("--theme", choices=("amoled", "light"), default="amoled")
    ap.add_argument("--width", type=int, default=2400)
    ap.add_argument("--svg-output", default=None, help="Optional path to also write the intermediate SVG")
    args = ap.parse_args()

    data = json.loads(Path(args.input).read_text(encoding="utf-8"))
    summary = extract_summary(data)
    svg_out = render_infographic(summary, theme_name=args.theme)

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if args.svg_output:
        svg_dest = Path(args.svg_output)
        svg_dest.parent.mkdir(parents=True, exist_ok=True)
        svg_dest.write_text(svg_out, encoding="utf-8")

    if out_path.suffix.lower() == ".svg":
        out_path.write_text(svg_out, encoding="utf-8")
        print(f"Wrote {out_path} ({out_path.stat().st_size:,} bytes)")
        return

    with tempfile.NamedTemporaryFile(suffix=".svg", mode="w", encoding="utf-8", delete=True) as tmp:
        tmp.write(svg_out)
        tmp.flush()
        tool = rasterize_svg(Path(tmp.name), out_path, args.width)
    print(f"Wrote {out_path} via {tool} ({out_path.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
