#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Verify compiled RDNA HSACOs against LLVM, ficshc listings and pinned AMD GPUOpen XML."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import rdna_xml
from gen_amd_isa import llvm_mc_path
from rdna_targets import rdna_targets
import verify_amd_hsaco as verifier

FIXTURES = ("k2_wave64", "k6_coop_wg", "g8_litmus", "p1b_scan_hist", "p1b_sgemm_tiled",
            "p1b_strategy_b_trap", "p2b_vk_caps", "g6b_wwm", "k8_atomics64", "h4_params",
            "rdna_differential")


def identity(header):
    # ELF OS ABI, ABI version and complete e_flags. ET_REL vs ET_DYN intentionally differs.
    if len(header) < 64 or header[:6] != b"\x7fELF\x02\x01":
        raise ValueError("expected little-endian ELF64")
    return header[7], header[8], struct.unpack_from("<I", header, 48)[0]


def reference_identity(cpu):
    # Assemble independently. An overlay defect used to make the emitter, verifier
    # and simulator agree that gfx1034/35/36 had the IDs of gfx602/705/805.
    version = 6 if cpu.endswith("-generic") else 5
    proc = subprocess.run([llvm_mc_path(), "-triple=amdgcn-amd-amdhsa", f"-mcpu={cpu}",
                           "-filetype=obj", f"--amdhsa-code-object-version={version}", "-o", "-"],
                          input=b"s_endpgm\n", capture_output=True)
    if proc.returncode or proc.stderr.strip():
        raise ValueError(f"{cpu}: llvm-mc exit {proc.returncode}: {proc.stderr.decode(errors='replace')}")
    return identity(proc.stdout)


def check_fixture(compiler, target, source, tables, reference):
    cpu = target["name"]
    with tempfile.TemporaryDirectory(prefix="rdna-obj-") as tmp:
        listing = Path(tmp) / "listing"
        command = [compiler, "-O2", "--memory=fast", "--gpu-watchdog=1000000", "--debug-gpu=asm",
                   f"--gpu=amd:{cpu}", "--gpu-emit-only", f"--gpu-emit-dir={tmp}",
                   ROOT / "tests/gpu" / (source + ".fsc")]
        with listing.open("wb") as fp:
            proc = subprocess.run(command, cwd=ROOT, stderr=fp)
        if proc.returncode:
            raise ValueError(f"compiler exit {proc.returncode}: {listing.read_text(errors='replace')[-1000:]}")
        objects = list(Path(tmp).glob("*.hsaco"))
        if len(objects) != 1:
            raise ValueError(f"expected one HSACO, found {len(objects)}")
        with objects[0].open("rb") as fp:
            actual = identity(fp.read(64))
        if actual != reference:
            raise ValueError(f"ELF (OS ABI, ABI version, e_flags) {actual!r} differs from LLVM {reference!r}")
        opts = argparse.Namespace(hsaco=str(objects[0]), listing=str(listing), mcpu=None, verbose=False,
                                  require_watchdog=True, require_wmma=False, require_mfma=False)
        mach, decoded, listed = verifier.verify_hsaco(opts)
        if mach != int(target["mach_id"], 0) or verifier.MACH_TO_CPU.get(mach) != cpu:
            raise ValueError(f"wrong ELF machine ID {mach:#x}")
        if not listed or listed.keys() != decoded.keys():
            raise ValueError("listing and decoded kernel sets disagree")
        count = sum(rdna_xml.check_kernel(tables, name, insns, listed[name]) for name, insns in decoded.items())
        # Negative controls use an actual terminator. Reject a changed opcode, a
        # different format width and a wrong mnemonic even with intact words.
        end = next(ins["words"] for insns in decoded.values() for ins in insns if ins["mnem"] == "s_endpgm")
        for table in tables.values():
            if (not rdna_xml.matches(table, "s_endpgm", end)
                    or rdna_xml.matches(table, "s_endpgm", [end[0] ^ (1 << 16)])
                    or rdna_xml.matches(table, "s_endpgm", end + [0])
                    or rdna_xml.matches(table, "s_nop", end)):
                raise ValueError("XML opcode or width control failed")
        return len(decoded), count


def check_target(job):
    compiler, archive, target = job
    cpu = target["name"]
    tables = {v: rdna_xml.opcode_table(archive, v) for v in rdna_xml.families(cpu)}
    reference = reference_identity(cpu)
    kernels = instructions = 0
    for source in FIXTURES:
        try:
            n, m = check_fixture(compiler, target, source, tables, reference)
        except (Exception, SystemExit) as exc:
            raise ValueError(f"{cpu} {source}: {exc}") from exc
        kernels += n
        instructions += m
    return cpu, len(FIXTURES), kernels, instructions


def main():
    targets = rdna_targets()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ficshc", type=Path, default=ROOT / "build/ficshc")
    ap.add_argument("--isa-zip", type=Path, default=os.environ.get("AMD_ISA_XML_ZIP"),
                    help=f"local copy of {rdna_xml.URL} (or set AMD_ISA_XML_ZIP)")
    ap.add_argument("--target", choices=[t["name"] for t in targets])
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args()
    if args.jobs < 1:
        ap.error("--jobs must be positive")
    if not args.isa_zip or not args.isa_zip.is_file():
        ap.error(f"provide --isa-zip with a local copy of {rdna_xml.URL}")
    rdna_xml.check_archive(args.isa_zip)
    jobs = [(args.ficshc.resolve(), args.isa_zip, t) for t in targets
            if not args.target or t["name"] == args.target]
    objects = kernels = instructions = 0
    with ProcessPoolExecutor(max_workers=min(args.jobs, len(jobs))) as pool:
        for cpu, n, k, m in pool.map(check_target, jobs):
            print(f"{cpu} PASS {n} HSACOs, {k} kernels, {m} instructions", flush=True)
            objects += n
            kernels += k
            instructions += m
    print(f"RDNA objects PASS {len(jobs)} targets, {objects} HSACOs, {kernels} kernels, "
          f"{instructions} instructions (LLVM ELF, listing, watchdog, hazards, memory model, AMD XML)")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(f"RDNA objects FAIL: {exc}")
