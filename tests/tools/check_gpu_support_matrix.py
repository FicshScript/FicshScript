#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Validate docs/gpu_support_matrix.json invariants & anti-fabrication rules."""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MATRIX = os.path.join(ROOT, "docs", "gpu_support_matrix.json")


def main() -> int:
    with open(MATRIX) as fh:
        data = json.load(fh)

    abi = data.get("abi_constants", {})
    if abi.get("elfosabi_cuda_v2") != "0x41":
        sys.stderr.write("error: elfosabi_cuda_v2 must be 0x41\n")
        return 1

    with open(os.path.join(ROOT, "tools", "amd_isa_overlay.json")) as fh:
        amd_ids = {"amd:" + t["name"]: t["mach_id"] for t in json.load(fh)["targets"]}

    levels = data.get("support_levels", {})
    valid_levels = set(levels.keys()) | {"L3-stale"}

    targets = data.get("targets", [])
    seen = set()
    native_results = {}
    for t in targets:
        tid = t.get("id")
        if not tid or tid in seen:
            sys.stderr.write(f"error: invalid/duplicate target id: {tid}\n")
            return 1
        seen.add(tid)
        lvl = t.get("level")
        if lvl not in valid_levels:
            sys.stderr.write(f"error: invalid support level {lvl} for {tid}\n")
            return 1
        if lvl in ("L3", "L4"):
            att = t.get("attestation")
            if not att or not os.path.isfile(os.path.join(ROOT, att)):
                sys.stderr.write(f"error: {tid} claims {lvl} without an attestation file\n")
                return 1
            if tid.startswith("nvidia:"):
                if att not in native_results:
                    with open(os.path.join(ROOT, att)) as fh:
                        native_results[att] = json.load(fh).get("targets", {})
                passes = native_results[att].get(tid, {}).get("sass_pass")
                if type(passes) is not int or passes <= 0:
                    sys.stderr.write(f"error: {att} has no native hardware result for {tid}\n")
                    return 1
        if tid.startswith("amd:") and (tid not in amd_ids or t.get("ef_amdgpu_mach") != amd_ids[tid]):
            sys.stderr.write(f"error: {tid} ef_amdgpu_mach disagrees with the AMD ISA overlay\n")
            return 1
        if tid == "amd:gfx1101" and t.get("ef_amdgpu_mach") != "0x046":
            sys.stderr.write(f"error: amd:gfx1101 ef_amdgpu_mach must be 0x046\n")
            return 1

    # An exercised compute target says nothing about graphics on that device.
    # Require hardware results for each advertised workload and API version.
    graphics = data.get("graphics", [])
    workloads = set()
    for entry in graphics:
        name = entry.get("id")
        level = entry.get("level")
        versions = entry.get("targets", [])
        if (not name or name in workloads or level not in levels or not versions
                or len(set(versions)) != len(versions)
                or any(t not in seen or not t.startswith("vulkan:") for t in versions)):
            sys.stderr.write(f"error: invalid graphics entry {entry}\n")
            return 1
        workloads.add(name)
        if level not in ("L3", "L4"):
            continue
        path = os.path.join(ROOT, entry.get("attestation", ""))
        if not os.path.isfile(path):
            sys.stderr.write(f"error: {name} claims {level} without graphics evidence\n")
            return 1
        with open(path) as fh:
            evidence = json.load(fh)
        passed = evidence.get("graphics_pass", {}).get(name, [])
        if (evidence.get("backend") != "vulkan" or not evidence.get("device")
                or not evidence.get("driver") or not evidence.get("commands")
                or not set(versions).issubset(passed)):
            sys.stderr.write(f"error: {path} lacks hardware results for {name} {versions}\n")
            return 1
        if level == "L4" and not set(versions).issubset(evidence.get("graphics_timing", {}).get(name, [])):
            sys.stderr.write(f"error: {path} lacks performance results for {name} {versions}\n")
            return 1
    if not {"spirv", "triangle", "raster", "texture", "xcb", "mesh", "patch", "indexed", "shapes", "views", "interlock", "scene",
            "streams", "formats", "heap", "ray-query", "ray-pipeline", "compute-queue", "present-fence",
            "wayland", "win32", "android", "metal-layer"} <= workloads:
        sys.stderr.write("error: missing Vulkan graphics workloads\n")
        return 1
    print(f"gpu_support_matrix OK: {len(targets)} targets and {len(workloads)} graphics workloads validated (ABI & attestation rules enforced)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
