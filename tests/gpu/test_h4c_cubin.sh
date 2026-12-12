#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Inspect the fields independently of the compiler and mutate them to test
# the offline verifier. Running these tests does not require the CUDA SDK.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

cat > "$WORK/fields.fsc" <<'EOF'
@kernel(workgroup = [32, 1, 1])
fn ballot(out: []global u32, a: []const global u32) {
    let i = @global_id_x()
    let x = a[i]
    out[i] = x ^ (@subgroup_ballot((x & 1u32) != 0u32) as u32)
}
@kernel(workgroup = [32, 1, 1])
fn guarded(out: []global u32, a: []const global u32) {
    let i = @global_id_x()
    let x = a[i]
    @barrier_workgroup()
    out[i] = x
}
fn main() -> i64 { return 0 }
EOF

python3 -I - "$ROOT" "$FICSHC" "$WORK" <<'PYTHON'
from pathlib import Path
import struct
import subprocess
import sys

root, cc, temp = sys.argv[1:]
sys.path.insert(0, root + "/tools")
import run_gpu_isa_sim as sim
import verify_nv_cubin as verify

work = Path(temp)
sms = (60, 61, 62, 70, 72, 75, 80, 86, 87, 89, 90, 100, 103, 110, 120, 121)


def sections(data):
    shoff, = struct.unpack_from("<Q", data, 40)
    count, strings = struct.unpack_from("<HH", data, 60)
    names, = struct.unpack_from("<Q", data, shoff + 64 * strings + 24)
    result = {}
    for index in range(count):
        pos = shoff + 64 * index
        name, _, _, _, off, size = struct.unpack_from("<IIQQQQ", data, pos)
        start = names + name
        result[data[start:data.index(0, start)].decode()] = (pos, off, size)
    return result


def build(target, serial=False):
    path = str(work / "test.cubin")
    cmd = [cc, "-O2", f"--gpu=nvidia:sm_{target}", "--gpu-emit-only"]
    if serial:
        cmd.append("--gpu-sched=serial")
    subprocess.run(cmd + [str(work / "fields.fsc"), "-o", path], check=True)
    return path, Path(path).read_bytes()


def reject(bad, reason):
    path = work / "bad.cubin"
    path.write_bytes(bad)
    errors = verify.verify_cubin(str(path), None, None, False, False)
    assert any(reason in e for e in errors), (reason, errors)


for sm in sms:
    _, data = build(sm)
    hdrs = sections(data)
    _, syms, sym_size = hdrs[".symtab"]
    for kernel, count in (("guarded", 1), ("ballot", 0)):
        head, _, _ = hdrs[".text." + kernel]
        flags, = struct.unpack_from("<Q", data, head + 8)
        info, = struct.unpack_from("<I", data, head + 44)
        assert flags == 6 | ((count << 20) if sm < 100 else 0), (sm, kernel, hex(flags))
        sym = info & 0xffffff
        assert 0 < sym < sym_size // 24, (sm, kernel, hex(info))
        assert data[syms + sym * 24 + 4] == 0x12
        assert (info >> 24 > 0) == (sm < 90)
        bad = bytearray(data)
        bad[head + 44] ^= 1
        reject(bad, ".text sh_info")
        bad = bytearray(data)
        if sm >= 100 and count:
            _, off, size = hdrs[".nv.info." + kernel]
            pos = data.index(bytes((2, 0x4c, 1, 0)), off, off + size)
            bad[pos + 2] = 2
            reject(bad, "EIATTR_NUM_BARRIERS")
        else:
            bad[head + 10] ^= 16
            reject(bad, "SHF_BARRIERS")
print("  ok: kernel symbol indices, CTA barriers and register metadata")

for sm in reversed(sms):
    suffixes = ("", "a", "f") if sm >= 100 else ("", "a") if sm == 90 else ("",)
    for suffix in suffixes:
        path, data = build(f"{sm}{suffix}")
        # Golden bytes from CUDA 12.8 ptxas. Keep the older ABI for sm_90a.
        if sm < 100:
            abi = bytes((0x33, 7))
            flags = bytes((sm, 0x0d if suffix else 5, sm, 0))
        else:
            abi = bytes((0x41, 8))
            flags = bytes((10 if suffix == "a" else 2, sm, 0, 6))
        assert data[7:9] == abi and data[48:52] == flags, (sm, suffix, data[7:9], data[48:52])
        assert (".note.nv.family" in sections(data)) == (suffix == "f")
        errors = verify.verify_cubin(path, sm, suffix or "base", False, False)
        assert not errors, (sm, suffix, errors)
        if sm >= 100:
            bad = bytearray(data)
            bad[50] = sm
            reject(bad, "invalid CUDA v2 flags")
            if suffix == "f":
                _, off, _ = sections(data)[".note.nv.family"]
                bad = bytearray(data)
                bad[off + 20] ^= 1
                reject(bad, "malformed .note.nv.family")
print("  ok: CUDA ELF identities for 16 architectures and 11 qualified targets")

for sm in sms:
    if sm < 75:
        continue
    _, data = build(sm)
    bad = bytearray(data)
    for kernel in ("ballot", "guarded"):
        _, off, size = sections(data)[".text." + kernel]
        loads = []
        for i in range(off, off + size, 16):
            word = int.from_bytes(data[i:i+16], "little")
            if word & 0xfff == 0x981:
                assert word >> 64 & 7 == 0, (sm, kernel, hex(word))
                loads.append(word >> 12 & 15)
                bad[i + 8] |= 7
        assert loads and any((p == 7) == (kernel == "ballot") for p in loads), (sm, kernel, loads)
    reject(bad, "unexpected predicate operand")
print("  ok: LDG has no extra predicate on ordinary or guarded loads")

for serial in (False, True):
    for sm in sms:
        path, data = build(sm, serial)
        _, off, size = sections(data)[".text.ballot"]
        bad = bytearray(data)
        if sm >= 70:
            controls = [data[i + 13] >> 1 & 31 for i in range(off, off + size, 16)]
            assert all(1 <= c <= 15 or 17 <= c <= 27 for c in controls), (sm, serial, controls)
            if serial:
                assert 15 in controls, (sm, controls)
            bad[off + 13] |= 31 << 1
            reject(bad, "reserved scheduling control")
        else:
            votes = 0
            for i in range(off, off + size, 32):
                sched, *words = struct.unpack_from("<4Q", data, i)
                for slot, word in enumerate(words):
                    if word >> 50 == 0x50d8 >> 2:
                        ctrl = sched >> (21 * slot)
                        assert ctrl >> 5 & 63 == 63 and ctrl & 15 == 15, (sm, hex(ctrl))
                        sched &= ~(7 << (21 * slot + 5))
                        struct.pack_into("<Q", bad, i, sched)
                        votes += 1
            assert votes, sm
            reject(bad, "Pascal VOTE cannot set a scoreboard")
            mem = sim.make_mem("nvidia")
            out = mem.alloc(128, tag="out")
            src = mem.alloc(128, struct.pack("<32I", *range(32)), tag="src")
            sim.run_bin("nvidia", path, "ballot", (1, 1, 1), (32, 1, 1), mem,
                        sim.pack_slice(out, 32) + sim.pack_slice(src, 32),
                        trap_addr=mem.alloc(64, tag="trap"), has_traps=True)
            assert struct.unpack("<32I", mem.read_bytes(out, 128)) == tuple(i ^ 0xaaaaaaaa for i in range(32))
        errors = verify.verify_cubin(path, sm, "base", serial, False)
        assert not errors, (sm, errors)
print("  ok: default and serial controls on 16 SMs, mixed-lane Pascal ballots")
PYTHON
