# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Select offline RDNA targets from the support matrix and AMD ISA overlay."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def rdna_targets(overlay=None):
    """Return the matching AMD overlay entries in support-matrix order."""
    if overlay is None:
        overlay = json.loads((ROOT / "tools/amd_isa_overlay.json").read_text(encoding="utf-8"))
    matrix = json.loads((ROOT / "docs/gpu_support_matrix.json").read_text(encoding="utf-8"))
    # The matrix defines coverage. Its human-facing ELF ID column can lag compiler
    # fixes until the documentation release. Validate actual IDs against LLVM.
    documented = {}
    for entry in matrix["targets"]:
        if entry["backend"] == "amd" and entry["family"].startswith("RDNA"):
            backend, _, cpu = entry["id"].partition(":")
            if backend != "amd" or not cpu or cpu in documented:
                raise ValueError(f"invalid or duplicate RDNA matrix target {entry['id']!r}")
            documented[cpu] = None

    supported = {}
    for entry in overlay["targets"]:
        if entry["isa_gen"] >= 10:
            cpu = entry["name"]
            if cpu in supported:
                raise ValueError(f"duplicate RDNA overlay target {cpu!r}")
            supported[cpu] = entry

    if not documented or documented.keys() != supported.keys():
        missing = sorted(supported.keys() - documented.keys())
        extra = sorted(documented.keys() - supported.keys())
        raise ValueError(f"RDNA matrix and overlay disagree (missing from matrix: {missing}, missing from overlay: {extra})")
    ids = [int(entry["mach_id"], 0) for entry in supported.values()]
    if len(set(ids)) != len(ids) or any(not 0 < mach <= 255 for mach in ids):
        raise ValueError("invalid or duplicate RDNA ELF machine ID in overlay")
    return [supported[cpu] for cpu in documented]
