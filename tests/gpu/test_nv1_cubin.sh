#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Validate the native loader metadata without an installed CUDA toolkit.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

cat > "$WORK/entries.fsc" <<'FSC'
@kernel(workgroup = [32, 1, 1])
fn first(dst: []global u32) { dst[@global_id_x()] = 1u32 }

@kernel(workgroup = [32, 1, 1])
fn second(dst: []global u32, v: u32) { dst[@global_id_x()] = v }

fn main() -> i64 { return 0 }
FSC

python3 -I - "$ROOT" "$FICSHC" "$WORK" <<'PY'
from pathlib import Path
import struct
import subprocess
import sys

root, cc, work = sys.argv[1:]
sys.path.insert(0, root + "/tools")
import verify_nv_cubin as verifier

work = Path(work)
path = work / "entries.cubin"
bad = work / "bad.cubin"
version = subprocess.check_output([cc, "--version"], stderr=subprocess.STDOUT).split()[1]


def sections(data):
    shoff, = struct.unpack_from("<Q", data, 40)
    count, strings = struct.unpack_from("<HH", data, 60)
    names, = struct.unpack_from("<Q", data, shoff + 64 * strings + 24)
    for i in range(count):
        pos = shoff + 64 * i
        name, _, _, _, off, size = struct.unpack_from("<IIQQQQ", data, pos)
        start = names + name
        yield data[start:data.index(0, start)].decode(), (i, pos, off, data[off:off+size])


def check_bad(changed, reason):
    bad.write_bytes(changed)
    errors = verifier.verify_cubin(str(bad), None, None, False, False)
    assert any(reason in message for message in errors), (target, reason, errors)


def reject(pos, reason):
    changed = bytearray(data)
    changed[pos] ^= 1
    check_bad(changed, reason)


for sm in (60, 61, 62, 70, 72, 75, 80, 86, 87, 89, 90, 100, 103, 110, 120, 121):
    for suffix in (("", "a", "f") if sm >= 100 else ("", "a") if sm == 90 else ("",)):
        target = f"sm_{sm}{suffix}"
        arg = "--gpu=nvidia:" + target
        subprocess.run([cc, "-O2", arg, "--gpu-emit-only", work / "entries.fsc", "-o", path], check=True)
        data = path.read_bytes()
        sec = dict(sections(data))
        api = 120 if sm < 100 else 128 if target in ("sm_100", "sm_100a", "sm_120", "sm_120a") else 131
        _, _, module, attrs = sec[".nv.info"]
        assert b"\x04\x37" not in attrs, (target, "module EIATTR_CUDA_API_VERSION")
        header = struct.pack("<BBHI", 4, 0x37, 4, api)
        for kernel in ("first", "second"):
            _, _, off, attrs = sec[".nv.info." + kernel]
            assert attrs.startswith(header) and attrs.count(header) == 1, (target, kernel)
        errors = verifier.verify_cubin(str(path), sm, suffix or "base", False, False)
        assert not errors, (target, errors)
        if sm < 100:
            assert not sec.keys() & {".nv.compat", ".note.nv.tkinfo", ".note.nv.cuver", ".note.nv.cuinfo"}
        else:
            tool, _, tool_off, tk = sec[".note.nv.tkinfo"]
            comp, _, comp_off, compat = sec[".nv.compat"]
            name = ".note.nv.cuver" if api == 128 else ".note.nv.cuinfo"
            _, pos, cu_off, cu = sec[name]
            assert struct.unpack_from("<II", data, pos+40) == (tool, comp)
            assert tk[48:].split(b"\0")[1:5] == [b"ficshc", version, b"FicshScript native SASS", arg.encode()]
            if api == 128:
                assert struct.unpack("<HHII", cu[24:]) == (1, sm, 1, 1)
                assert compat == bytes.fromhex("02020100 02050500 02030000 02060100")
            else:
                assert struct.unpack("<HHI", cu[24:]) == (2, sm, api)
                mask = {"sm_100f": 9, "sm_120f": 80}.get(target, 0)
                assert struct.unpack("<5IQ", compat) == (
                    0x10902 if suffix == "a" else 0x902, 0x10202, 0x1010703, 0x302, 0x80b04, mask)
            if target in ("sm_100", "sm_103a", "sm_120f"):
                reject(pos, "missing " + name)
                reject(pos+40, name)
                reject(pos+44, name)
                reject(cu_off+26, name)
                reject(tool_off+32, ".note.nv.tkinfo")
                reject(comp_off+2, ".nv.compat")
        if sm == 70:
            reject(off+1, "second: expected one EIATTR_CUDA_API_VERSION")
            reject(off+4, "second: expected one EIATTR_CUDA_API_VERSION")
            # Duplicate the API record in place of the entry's CRS_STACK_SIZE.
            changed = bytearray(data)
            crs = off + attrs.index(bytes((4, 0x1e, 4, 0)))
            changed[crs:crs+8] = header
            check_bad(changed, "second: expected one EIATTR_CUDA_API_VERSION")
            # A correct entry must never excuse a second copy in module scope.
            changed = bytearray(data)
            changed[module+12:module+24] = header + bytes((3, 0x1b, 0xff, 0))
            check_bad(changed, ".nv.info: EIATTR_CUDA_API_VERSION")
print("  ok: 54 entry API records, 15 Blackwell note sets, malformed metadata rejected")
PY
