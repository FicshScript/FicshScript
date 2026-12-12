# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""Check ATOMG integer types on either side of the Hopper encoding change."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import sim_nv_cubin as sass
import verify_nv_cubin as verify

SOURCE = """
@kernel(workgroup = [1, 1, 1])
fn extrema(s: []global i64, u: []global u64) {
    let _ = @atomic_fetch_min(&s[0], -4294967295i64, relaxed)
    let _ = @atomic_fetch_max(&s[1], 4294967297i64, relaxed)
    let _ = @atomic_fetch_min(&u[0], 0x8000000000000001u64, relaxed)
    let _ = @atomic_fetch_max(&u[1], 0x8000000000000001u64, relaxed)
}
fn main() -> i64 { return 0 }
"""


def check(obj, sm):
    _, kernels = sass.parse_cubin(str(obj))
    words = [i["word"] for i in kernels["extrema"]["insts"] if i["mnem"] == "ATOMG"]
    # Raw type bits from ptxas integer MIN and MAX, independent of simulator semantics.
    types = sorted(((w >> 87) & 15, (w >> 73) & (15 if sm >= 90 else 7)) for w in words)
    signed = 3 if sm >= 90 else 5
    assert types == [(1, 2), (1, signed), (2, 2), (2, signed)], (sm, types)

    mem = sass.SimMemory()
    s = mem.alloc(16, struct.pack("<qq", 0, -1))
    u = mem.alloc(16, struct.pack("<QQ", 7, 7))
    trap = mem.alloc(64)
    args = struct.pack("<5Q", s, 2, u, 2, trap)
    launch = (str(obj), "extrema", (1, 1, 1), (1, 1, 1), mem, args)
    sass.run_kernel(*launch)
    assert mem.read_u(trap, 4) == 0
    assert [mem.read_u(a, 8) for a in (s, s + 8, u, u + 8)] == [
        0xffffffff00000001, 0x100000001, 7, 0x8000000000000001], sm

    if sm >= 90:
        # Restore the old S64 encoding in one instruction. Both tools must reject it.
        word = next(w for w in words if (w >> 73) & 15 == 3)
        bad = word ^ (6 << 73)
        obj.write_bytes(obj.read_bytes().replace(word.to_bytes(16, "little"), bad.to_bytes(16, "little"), 1))
        errors = verify.verify_cubin(str(obj), sm, None, False, False)
        assert any("invalid ATOMG type 5" in e for e in errors), errors
        try:
            sass.run_kernel(*launch)
        except sass.SimError as e:
            assert "invalid ATOMG type 5" in str(e), e
        else:
            raise AssertionError(f"sm_{sm} simulated stale ATOMG type 5")


with tempfile.TemporaryDirectory() as d:
    src = Path(d) / "extrema.fsc"
    src.write_text(SOURCE)
    for sm in (90, 89, 100, 103, 110, 120, 121):
        obj = src.with_suffix(".cubin")
        subprocess.run([sys.argv[1], "-O2", "--debug-gpu=verify", f"--gpu=nvidia:sm_{sm}",
                        "--gpu-emit-only", str(src), "-o", str(obj)], check=True)
        check(obj, sm)
print("NV11: signed and unsigned 64-bit ATOMG MIN/MAX on Ada, Hopper and Blackwell")
