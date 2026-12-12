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
cat > "$WORK/deps.fsc" <<'EOF'
@kernel(workgroup = [32, 1, 1])
fn chain(out: []global f32, a: []const global f32, b: []const global f32) {
    let i = @global_id_x()
    let x = a[i]
    let y = b[i]
    let f = x + y
    let t = y * y
    let z = t + y
    let w = z * x
    let g = f * x
    let h = g + x
    let m = h * y
    out[i] = m + w
}
@kernel(workgroup = [32, 1, 1])
fn saxpy(out: []global f64, inbuf: []const global f64, scale: f64) {
    let i = @global_id_x()
    let x = inbuf[i]
    let y = out[i]
    let z = x * scale + y
    out[i] = @subgroup_add(@fma(z, scale, x))
}
@kernel(workgroup = [32, 1, 1])
fn checks(out: *global u32, a: *global u32) {
    let x = a[0]
    let y = a[1]
    let v = @subgroup_ballot(x < y)
    if y < x { out[2] = x | (v as u32) } else { out[2] = y ^ (v as u32) }
}
@kernel(workgroup = [32, 1, 1])
fn readers(out: *global u32, a: *global u32, b: *global u32) {
    let x = a[0]
    out[0] = x
    b[0] = x
    out[1] = a[1] ^ a[2] ^ b[1]
}
@kernel(workgroup = [32, 1, 1])
fn cas(out: *global u32, a: *global u32) {
    let x = a[0]
    let y = a[1]
    let r = @atomic_cas_val(out, x, y, relaxed, relaxed)
    let s = @atomic_cas_val(out, y, x, relaxed, relaxed)
    out[2] = r ^ s
}
@kernel(workgroup = [32, 1, 1])
fn product(out: *global u64, a: *global u64) {
    let x = a[0]
    let y = a[1]
    out[2] = x * y
}
@kernel(workgroup = [32, 1, 1])
fn doubles(buf: []global f64) {
    let i = @local_id_x()
    let a = buf[i]
    let b = buf[32u32 + i]
    let x = a + b
    let y = x * b
    let z = @fma(y, b, a)
    buf[i] = @subgroup_add(z + y)
}
fn main() -> i64 { return 0 }
EOF

# Read the schedule from the emitted bytes. The simulator is functional only.
python3 -I - "$ROOT" "$FICSHC" "$WORK" <<'PYTHON'
import struct
import subprocess
import sys
from pathlib import Path

root, cc, work = sys.argv[1:]
sys.path.insert(0, root + "/tools")
from sim_nv_cubin import decode_cubin_insts
from verify_nv_cubin import decode_sm6x_text


def kernels(data):
    shoff, = struct.unpack_from("<Q", data, 40)
    count, strings = struct.unpack_from("<HH", data, 60)
    names, = struct.unpack_from("<Q", data, shoff + 64 * strings + 24)
    for i in range(count):
        name, _, _, _, off, size = struct.unpack_from("<IIQQQQ", data, shoff + 64 * i)
        start = names + name
        key = data[start:data.index(0, start)].decode()
        if key.startswith(".text."):
            yield key[6:], data[off:off + size]


def decode(code, sm):
    insts = decode_cubin_insts(code, sm)
    for i, ins in enumerate(insts):
        offset, shift = (i // 3 * 32, 21 * (i % 3)) if sm < 70 else (16 * i + 8, 41)
        control = struct.unpack_from("<Q", code, offset)[0] >> shift
        ins.update(offset=offset, shift=shift, stall=control & 15, wait=control >> 11 & 63,
                   wr=control >> 5 & 7, rd=control >> 8 & 7)
    return insts


def mutate(code, ins, mask, replacement=0):
    bad = bytearray(code)
    word, = struct.unpack_from("<Q", bad, ins["offset"])
    changed = (word & ~(mask << ins["shift"])) | (replacement << ins["shift"])
    struct.pack_into("<Q", bad, ins["offset"], changed)
    return bad


def check_fp64(code, sm, mode):
    from verify_nv_cubin import decode_sm70_text
    # V100 consumed stale FP64 data both in SAXPY and in MOV after
    # a shuffle-pair DADD. Read the emitted controls, then restore the
    # old six-cycle delay to ensure the verifier rejects it.
    errors = []
    decode_sm70_text(code, sm, errors)
    assert not errors, errors
    expected = {"DMUL", "DADD", "DFMA"}
    seen = set()
    for ins in decode(code, sm):
        op = ins["mnem"]
        if op not in expected:
            continue
        assert ins["stall"] >= (15 if mode == "serial" else 10), (sm, op, ins)
        assert ins["wr"] < 6, (sm, op, ins)
        if op not in seen:
            errors = []
            decode_sm70_text(mutate(code, ins, 31, 0x16), sm, errors)
            assert any(f"insufficient FP64 {op} stall" in e for e in errors), errors
            seen.add(op)
    assert seen == expected, (sm, seen)


for sm in (70, 72, 80, 90, 100):
    for mode in ("safe", "tuned", "serial"):
        path = Path(work) / "fp64.cubin"
        subprocess.run([cc, "-O2", "--gpu-emit-only", "--gpu-trap=off", f"--gpu=nvidia:sm_{sm}",
                        f"--gpu-sched={mode}", work + "/deps.fsc", "-o", str(path)], check=True)
        check_fp64(dict(kernels(path.read_bytes()))["saxpy"], sm, mode)
print("  ok: FP64 arithmetic and subgroup stalls on SM70/72/80/90/100")


def gaps(insts, sm):
    # Accumulate the stalls starting at the definition, excluding the use.
    cycle = 0
    ready = {}
    for index, ins in enumerate(insts):
        m = ins["mnem"]
        if m in ("FMUL", "FADD"):
            for r in {ins["s0"], ins["s1"]}:
                if r in ready:
                    start, idx = ready[r]
                    yield m, idx, cycle - start, 6
            ready[ins["dst"]] = cycle, index
        elif m == "ISETP":
            dst = ins["w"] >> 3 if sm < 70 else ins["word"] >> 81
            ready["p", dst & 7] = cycle, index
        elif m in ("SEL", "VOTE", "BRA"):
            p = ins["w"] >> 39 if sm < 70 else ins["word"] >> 87
            if m == "BRA":
                p = ins["pred"]
            if p & 7 != 7:
                start, idx = ready["p", p & 7]
                yield m, idx, cycle - start, 13
        elif m not in ("NOP", "STG", "STL"):
            ready.pop(ins["dst"], None)
        cycle += ins["stall"]


def check_gaps(code, sm, expected):
    ins = decode(code, sm)
    seen = set()
    for op, idx, gap, minimum in gaps(ins, sm):
        if op not in expected:
            continue
        assert gap >= minimum, (sm, op, hex(ins[idx]["pc"]), gap, minimum)
        if op not in seen and ins[idx]["stall"] > 1:
            bad = mutate(code, ins[idx], 15, 1)
            if any(m == op and d < n for m, _, d, n in gaps(decode(bad, sm), sm)):
                seen.add(op)
    assert expected <= seen, (sm, expected, seen)


def readers(insts, sm):
    # The two stores read the same data register. Neither read can be lost
    # when the register is reused by the immediate move that follows.
    pending = {}
    for ins in insts:
        for r in pending:
            pending[r] &= ~ins["wait"]
        if ins["mnem"] == "STG":
            data = ins["dst"] if sm < 70 else ins["s1"]
            assert ins["rd"] < 6
            pending[data] = pending.get(data, 0) | (1 << ins["rd"])
        elif ins["mnem"] in ("MOV", "MOV32I") and ins["dst"] in pending:
            return ins, pending[ins["dst"]]
    raise AssertionError("missing reused store operand")


def pascal_hazards(insts):
    # These two kernels consume global loads in expanded instructions.
    # Follow each barrier through its wait, including the scratch words
    # read asynchronously by CAS until its read barrier completes.
    writes = {}
    reads = {}
    for ins in insts:
        for pending in (reads, writes):
            for r in pending:
                pending[r] &= ~ins["wait"]
        op = ins["mnem"]
        if op == "LDG":
            assert ins["wr"] < 6
            writes[ins["dst"]] = 1 << ins["wr"]
        elif op == "MOV":
            if writes.get(ins["s1"]):
                yield "CAS input", ins["pc"]
            if reads.get(ins["dst"]):
                yield "CAS scratch", ins["pc"]
        elif op == "XMAD":
            if writes.get(ins["s0"]) or writes.get(ins["s1"]):
                yield "XMAD input", ins["pc"]
        elif "CAS" in op:
            assert ins["rd"] < 6 and ins["wr"] < 6
            for r in (ins["s1"], ins["s1"] + 1):
                reads[r] = 1 << ins["rd"]


def check_pascal(code, sm, expected):
    insts = decode(code, sm)
    hazards = list(pascal_hazards(insts))
    assert not hazards, (sm, hazards)
    if expected:
        seen = set()
        for ins in insts:
            if ins["wait"] and ins["mnem"] in ("MOV", "XMAD"):
                bad = mutate(code, ins, 63 << 11)
                seen.update(kind for kind, _ in pascal_hazards(decode(bad, sm)))
        assert expected <= seen, (sm, expected, seen)


def check_gp100(code, serial):
    # The P100 read stale sums at the MOV following a shuffle-pair DADD.
    # Check the arithmetic chain too, preserving the write scoreboards.
    expected = {"DADD", "DMUL", "DFMA"}
    seen = set()
    for ins in decode(code, 60):
        op = ins["mnem"]
        if op not in expected:
            continue
        assert ins["stall"] >= (15 if serial else 14), (op, hex(ins["pc"]), ins["stall"])
        assert ins["wr"] < 6, (op, ins["wr"])
        if op not in seen:
            for control in (0x16, 0x1e):
                errors = []
                decode_sm6x_text(mutate(code, ins, 31, control), 60, errors)
                assert any(f"unsafe GP100 {op} control" in e for e in errors), errors
            seen.add(op)
    assert seen == expected, seen
    errors = []
    decode_sm6x_text(code, 60, errors)
    assert not errors, errors


for sm in (60, 61, 89, 70, 75, 80, 90, 100, 120):
    for serial in (False, True):
        path = Path(work) / "deps.cubin"
        cmd = [cc, "-O2", "--gpu-emit-only", "--gpu-trap=off", f"--gpu=nvidia:sm_{sm}"]
        if serial:
            cmd.append("--gpu-sched=serial")
        subprocess.run(cmd + [work + "/deps.fsc", "-o", str(path)], check=True)
        text = dict(kernels(path.read_bytes()))
        if sm == 60:
            check_gp100(text["doubles"], serial)
        if sm < 70:
            check_pascal(text["cas"], sm, set() if serial else {"CAS input", "CAS scratch"})
            check_pascal(text["product"], sm, set() if serial else {"XMAD input"})
        check_gaps(text["chain"], sm, {"FADD", "FMUL"})
        check_gaps(text["checks"], sm, {"VOTE", "BRA", "SEL"})
        if not serial:
            code = text["readers"]
            ins, pending = readers(decode(code, sm), sm)
            assert pending == 0, (sm, hex(ins["pc"]), hex(pending))
            bad = mutate(code, ins, 63 << 11)
            _, missing = readers(decode(bad, sm), sm)
            assert bin(missing).count("1") == 2, (sm, hex(missing))
print("  ok: Pascal CAS and XMAD expansion waits and mutations")
print("  ok: 9 SMs, serial and default issue gaps, predicate users, overlapping readers and mutations")
PYTHON
