#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
FICSHC = os.path.join(ROOT, "build", "ficshc")
VERIFY_AMD = os.path.join(ROOT, "tools", "verify_amd_hsaco.py")

BENCHMARKS = [
    {"name": "saxpy", "src": "benchmarks/gpu/bench_saxpy.fsc", "kind": "bw", "bytes_per_elem": 12},
    {"name": "sgemm", "src": "benchmarks/gpu/bench_sgemm.fsc", "kind": "flops"},
    {"name": "wmma_gemm", "src": "benchmarks/gpu/bench_wmma_gemm.fsc", "kind": "flops", "wmma": True},
    {"name": "reduce_hist", "src": "benchmarks/gpu/bench_reduce_hist.fsc", "kind": "bw", "bytes_per_elem": 4},
]

TARGETS = [
    {"label": "amd:gfx1101", "gpu_flag": "amd:gfx1101", "env_backend": "amd", "verify_amd": True},
    {"label": "vulkan:1.4", "gpu_flag": "vulkan:1.4", "env_backend": "vulkan", "verify_amd": False},
    {"label": "vulkan:1.3", "gpu_flag": "vulkan:1.3", "env_backend": "vulkan", "verify_amd": False},
]


def run_cmd(cmd, env=None):
    return subprocess.run(cmd, env=env, capture_output=True, text=True)


def parse_bench_line(out: str):
    for line in out.splitlines():
        if line.startswith("BENCH "):
            kv = {}
            for tok in line.split()[1:]:
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    kv[k] = v
            return kv
    return None


def compute_metric(spec: dict, kv: dict):
    iters = int(kv["iters"])
    elapsed_ns = int(kv["elapsed_ns"])
    sec = max(elapsed_ns / 1e9, 1e-9)
    per_iter_ms = (elapsed_ns / iters) / 1e6
    if spec["kind"] == "bw":
        n = int(kv["n"])
        total_bytes = float(n) * float(spec["bytes_per_elem"]) * float(iters)
        gb_s = (total_bytes / 1e9) / sec
        return {"elapsed_ms": elapsed_ns / 1e6, "per_iter_ms": per_iter_ms, "gb_s": round(gb_s, 3)}
    m = int(kv["m"])
    n = int(kv["n"])
    k = int(kv["k"])
    flops = 2.0 * m * n * k * iters
    gflops = (flops / 1e9) / sec
    res = {"elapsed_ms": elapsed_ns / 1e6, "per_iter_ms": per_iter_ms, "gflops": round(gflops, 3)}
    if spec.get("wmma"):
        res["tflops"] = round(gflops / 1000.0, 4)
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ficshc", default=FICSHC)
    ap.add_argument("--json-out", default=None)
    ap.add_argument("--quick", action="store_true", help="run amd:gfx1101 + vulkan:1.4 subset only")
    args = ap.parse_args()

    targets = [t for t in TARGETS if not args.quick or t["label"] in ("amd:gfx1101", "vulkan:1.4")]
    benches = [b for b in BENCHMARKS if not args.quick or b["name"] in ("saxpy", "wmma_gemm")]

    results = []
    with tempfile.TemporaryDirectory() as tmp:
        for t in targets:
            for b in benches:
                tag = f"{b['name']}_{t['label'].replace(':', '_')}"
                src_path = os.path.join(ROOT, b["src"])
                hsaco_dir = os.path.join(tmp, f"hsaco_{tag}")
                bin_path = os.path.join(tmp, tag)

                if t["verify_amd"]:
                    os.makedirs(hsaco_dir, exist_ok=True)
                    rc = run_cmd([
                        args.ficshc, "-O2", f"--gpu={t['gpu_flag']}",
                        "--gpu-watchdog=50000000", "--gpu-emit-only",
                        f"--gpu-emit-dir={hsaco_dir}", src_path,
                    ])
                    if rc.returncode != 0:
                        print(f"COMPILE_HSACO_FAIL {tag}: {rc.stderr}", file=sys.stderr)
                        return 1
                    hsacos = sorted(glob.glob(os.path.join(hsaco_dir, "*.hsaco")))
                    if not hsacos:
                        print(f"MISSING_HSACO {tag}", file=sys.stderr)
                        return 1
                    vcmd = [sys.executable, VERIFY_AMD, "--require-watchdog"]
                    if b.get("wmma"):
                        vcmd.append("--require-wmma")
                    vcmd.extend(hsacos)
                    vr = run_cmd(vcmd)
                    if vr.returncode != 0:
                        print(f"VERIFY_HSACO_FAIL {tag}: {vr.stderr}", file=sys.stderr)
                        return 1

                rc = run_cmd([
                    args.ficshc, "-O2", f"--gpu={t['gpu_flag']}",
                    "--gpu-watchdog=50000000", src_path, "-o", bin_path,
                ])
                if rc.returncode != 0:
                    print(f"COMPILE_FAIL {tag}: {rc.stderr}", file=sys.stderr)
                    return 1

                env = os.environ.copy()
                env["FICSH_GPU_BACKEND"] = t["env_backend"]
                rr = run_cmd([bin_path], env=env)
                if rr.returncode != 0:
                    print(f"RUN_FAIL {tag}: {rr.stdout}\n{rr.stderr}", file=sys.stderr)
                    return 1
                if rr.stdout.startswith("SKIP ") or "SKIP " in rr.stderr:
                    print(f"UNEXPECTED_SKIP {tag}: {rr.stdout} {rr.stderr}", file=sys.stderr)
                    return 1

                kv = parse_bench_line(rr.stdout)
                if not kv:
                    print(f"PARSE_FAIL {tag}: stdout={rr.stdout!r}", file=sys.stderr)
                    return 1

                m = compute_metric(b, kv)
                rec = {"target": t["label"], "benchmark": b["name"], "raw": kv, "metrics": m}
                results.append(rec)
                if "gb_s" in m:
                    print(f"[L4] {t['label']:12s} {b['name']:12s} iters={kv['iters']:>2s} per_iter={m['per_iter_ms']:.3f} ms  throughput={m['gb_s']:.3f} GB/s")
                elif "tflops" in m:
                    print(f"[L4] {t['label']:12s} {b['name']:12s} iters={kv['iters']:>2s} per_iter={m['per_iter_ms']:.3f} ms  compute={m['gflops']:.2f} GFLOP/s ({m['tflops']:.4f} TFLOP/s)")
                else:
                    print(f"[L4] {t['label']:12s} {b['name']:12s} iters={kv['iters']:>2s} per_iter={m['per_iter_ms']:.3f} ms  compute={m['gflops']:.2f} GFLOP/s")

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump({"results": results}, f, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
