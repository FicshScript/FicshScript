#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# CUDA driver 620.70.10 fails while loading a SASS-only image tagged as
# containing a second payload. Exercise both offline readers without CUDA.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

cat > "$WORK/add.fsc" <<'FSC'
@kernel(workgroup = [64, 1, 1])
fn add(out: []global f32, a: []const global f32, b: []const global f32, n: u32) {
    let i = @global_id_x()
    if i < n { out[i] = a[i] + b[i] }
}
fn main() -> i64 { return 0 }
FSC

python3 -I - "$ROOT" "$FICSHC" "$WORK" <<'PY'
from pathlib import Path
import subprocess
import sys

root, cc, work = sys.argv[1:]
sys.path.insert(0, root + "/tools")
import sim_nv_cubin as sim
import verify_nv_cubin as verifier

work = Path(work)
path = work / "add.cubin"
for sm in (103, 120, 100, 110, 121):
    for suffix in ("", "a", "f"):
        target = f"sm_{sm}{suffix}"
        subprocess.run([cc, "-O2", "--gpu=nvidia:" + target, "--gpu-emit-only",
                        work / "add.fsc", "-o", path], check=True)
        data = bytearray(path.read_bytes())
        assert b".text.add\0" in data and b".nv.capmerc." not in data
        assert data[48] & 7 == 4, (target, "SASS-only image kind", hex(data[48] & 7))
        assert sim.parse_cubin(path)[0] == sm
        errors = verifier.verify_cubin(path, sm, suffix or "base", False, False)
        assert not errors, (target, errors)

        # Change only the image kind. Preserve the accelerator bit.
        data[48] = (data[48] & ~7) | 2
        path.write_bytes(data)
        errors = verifier.verify_cubin(path, sm, suffix or "base", False, False)
        assert any("invalid CUDA v2 flags" in e for e in errors), (target, errors)
        try:
            sim.parse_cubin(path)
        except sim.SimError as error:
            assert "invalid Blackwell architecture flags" in str(error), error
        else:
            raise AssertionError((target, "simulator accepted mixed-image flag"))
print("  ok: 15 SASS-only images and 15 mislabeled images checked by both readers")
PY
