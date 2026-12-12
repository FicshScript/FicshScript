#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
cat > "$WORK/test.fsc" <<\EOF
@kernel(workgroup = [64, 1, 1])
fn products(low: []global u32, wide: []global u64, a: []const global u64, b: []const global u64) {
    let i = @global_id_x()
    low[i] = (a[i] as u32) * (b[i] as u32) + i
    wide[i] = a[i] * b[i]
    wide[i + 128u32] = a[i] << (i as u64)
    wide[i + 256u32] = a[i] >> (i as u64)
    wide[i + 384u32] = ((a[i] as i64) >> (i as i64)) as u64
}
fn main() -> i64 { return 0 }
EOF
python3 -I - "$ROOT" "$FICSHC" "$WORK" <<\PYTHON
import random
import struct
import sys
from pathlib import Path

root, cc, work = sys.argv[1:]
sys.path.insert(0, root + "/tools")
import run_gpu_isa_sim as R
import sim_nv_cubin as N
import verify_nv_cubin as V

rng = random.Random(7)
edge = [0, 1, 0xffff, 0x10000, 0x80000000, 0xffffffff, 0x100000001, 0xffffffffffffffff]
pairs = [(a, b) for a in edge for b in edge] + [(rng.getrandbits(64), rng.getrandbits(64)) for _ in range(64)]
n = len(pairs)
for sm in (60, 61, 62):
    path = R.compile_gpu(cc, f"nvidia:sm_{sm}", work + "/test.fsc", work + f"/{sm}", watchdog=False)
    for legacy in (0x5a00, 0x5c38, 0x5bfd):
        bad = struct.pack("<QQQQ", 0x001fd806fec007f6, legacy << 48, 0x50b0000000070f00, 0x50b0000000070f00)
        errors = []
        V.decode_sm6x_text(bad, sm, errors)
        assert any("unrecognized" in e for e in errors), errors
        try:
            N.decode_cubin_insts(bad, sm)
        except N.SimError as e:
            assert "unrecognized" in str(e), e
        else:
            raise AssertionError(f"simulator accepted 0x{legacy:04x}")
    _, kernels = N.parse_cubin(path)
    insts = kernels["products"]["insts"]
    # The slot's control word delays the following instruction. Inspect
    # every transfer, then restore the broken BRA and ISETP controls.
    binary = Path(path).read_bytes()
    shoff, = struct.unpack_from("<Q", binary, 40)
    count, = struct.unpack_from("<H", binary, 60)
    sections = [struct.unpack_from("<IIQQQQ", binary, shoff + 64*i) for i in range(count)]
    (off, size), = [(off, size) for _, typ, flags, _, off, size in sections if typ == 1 and flags & 4]
    code = bytearray(binary[off:off + size])
    errors = []
    decoded = V.decode_sm6x_text(code, sm, errors)
    assert not errors, errors
    assert all(i["stall"] >= 13 for i in decoded if i["mnem"] in ("BRA", "SYNC", "EXIT"))
    for mnem, control, reason in (("BRA", 1, "insufficient Pascal BRA stall"),
                                  ("ISETP", 29, "unsafe Pascal ISETP predicate control")):
        pc = next(i["pc"] for i in decoded if i["mnem"] == mnem)
        shift = ((pc % 32) // 8 - 1) * 21
        pos = pc & ~31
        word, = struct.unpack_from("<Q", code, pos)
        bad = bytearray(code)
        struct.pack_into("<Q", bad, pos, (word & ~(31 << shift)) | (control << shift))
        errors = []
        V.decode_sm6x_text(bad, sm, errors)
        assert any(reason in e for e in errors), errors
    # Compare opcode and half selectors to the SM60 encodings independent
    # of the simulator. SHF.W uses the direction to select the output word.
    ops = {(i["w"] >> 48, (i["w"] >> 35) & 15) for i in insts}
    assert {(0x5b00, 0), (0x5b20, 2), (0x5b00, 3), (0x5b28, 0), (0x5cc0, 4)} <= ops
    assert {(0x5bfc, 0), (0x5cfc, 0)} <= ops
    mem = R.make_mem("nvidia")
    low = mem.alloc(n * 4, bytes(n * 4), tag="low")
    wide = mem.alloc(n * 32, bytes(n * 32), tag="wide")
    a, b = (mem.alloc(n * 8, struct.pack(f"<{n}Q", *col), tag=tag) for col, tag in zip(zip(*pairs), ("a","b")))
    trap = mem.alloc(64, bytes(64), tag="trap")
    args = R.pack_slice(low, n) + R.pack_slice(wide, 4*n) + R.pack_slice(a, n) + R.pack_slice(b, n)
    R.run_bin("nvidia", path, "products", (2,1,1), (64,1,1), mem, args, trap_addr=trap, has_traps=True)
    assert mem.read_bytes(trap, 64) == bytes(64)
    lo = struct.unpack(f"<{n}I", mem.read_bytes(low, 4*n))
    values = struct.unpack(f"<{4*n}Q", mem.read_bytes(wide, 32*n))
    for i, (x,y) in enumerate(pairs):
        assert lo[i] == (x*y+i) & 0xffffffff, (sm, i, x, y, lo[i])
        mask = 0xffffffffffffffff
        signed = x - (1 << 64) if x >> 63 else x
        assert values[i] == (x*y) & mask, (sm, i, x, y, values[i])
        assert values[n+i] == (x << (i & 63)) & mask, (sm, i, x)
        assert values[2*n+i] == x >> (i & 63), (sm, i, x)
        assert values[3*n+i] == (signed >> (i & 63)) & mask, (sm, i, x)
    print(f"  ok: sm_{sm} {n} low and wide products, shifts, two blocks and legacy opcode rejection")
PYTHON
