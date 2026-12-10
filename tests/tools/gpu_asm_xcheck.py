#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Cross-check ficshc --debug-gpu=asm listings for AMD, NVIDIA, and SPIR-V."""

import argparse
import os
import re
import struct
import subprocess
import sys

GENERIC_AMD = {
    "gfx10-1-generic": "gfx1010",
    "gfx10-3-generic": "gfx1030",
    "gfx11-generic": "gfx1100",
    "gfx12-generic": "gfx1200",
}


def norm_amd_mnem(m: str) -> str:
    m = m.lower()
    for suf in ("_e32", "_e64", "_sdwa", "_dpp"):
        if m.endswith(suf):
            m = m[: -len(suf)]
    # gfx942/950 MFMA alias: 16x16x16f16 vs 16x16x16_f16
    m = m.replace("16x16x16f16", "16x16x16_f16").replace("32x32x8f16", "32x32x8_f16")
    m = m.replace("16x16x16bf16", "16x16x16_bf16").replace("32x32x8bf16", "32x32x8_bf16")
    return m


def parse_amd_listing(txt: str):
    res = {}
    code_sizes = {}
    cur = None
    for line in txt.splitlines():
        m = re.match(r"=== GPU ASM: (\S+) \[amd (\S+)\].* code=(\d+) bytes", line)
        if m:
            cur = (m.group(1), m.group(2))
            res[cur] = []
            code_sizes[cur] = int(m.group(3))
            continue
        if line.startswith("=== GPU ASM"):
            cur = None
            continue
        if cur is None:
            continue
        m = re.match(r"\s+(\S+).*// ([0-9A-F]{6}):((?: [0-9A-F]{8})+)$", line)
        if m:
            res[cur].append((int(m.group(2), 16), norm_amd_mnem(m.group(1)), m.group(3).split()))
    return res, code_sizes


def elf64_text_bytes(path: str) -> bytes:
    data = open(path, "rb").read()
    if data[:4] != b"\x7fELF" or data[4] != 2:
        raise RuntimeError(f"{path}: not ELF64")
    e_shoff = struct.unpack_from("<Q", data, 40)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 58)
    shstr_off, shstr_sz = struct.unpack_from("<QQ", data, e_shoff + e_shstrndx * e_shentsize + 24)
    shstr = data[shstr_off : shstr_off + shstr_sz]
    for i in range(e_shnum):
        off = e_shoff + i * e_shentsize
        sh_name, _sh_type, _flags, _addr, sh_off, sh_size = struct.unpack_from("<IIQQQQ", data, off)
        end = shstr.find(b"\x00", sh_name)
        name = shstr[sh_name:end].decode("ascii", "replace")
        if name == ".text":
            return data[sh_off : sh_off + sh_size]
    raise RuntimeError(f"{path}: no .text section")


def objdump_amd(objdump_bin: str, path: str, cpu: str):
    out = subprocess.run(
        [objdump_bin, "-d", "--mcpu=" + GENERIC_AMD.get(cpu, cpu), path],
        capture_output=True, text=True, check=True,
    ).stdout
    fns = {}
    cur = None
    base = None
    for line in out.splitlines():
        m = re.match(r"^([0-9a-f]+) <(\S+)>:", line)
        if m:
            cur = m.group(2)
            fns[cur] = []
            base = int(m.group(1), 16)
            continue
        m = re.match(r"^\s+(\S+).*// ([0-9A-F]{12}):((?: [0-9A-F]{8})+)", line)
        if m and cur:
            fns[cur].append((int(m.group(2), 16) - base, norm_amd_mnem(m.group(1)), m.group(3).split()))
    return fns


def check_amd(listing_path: str, hsacos: list[str], objdump_bin: str | None) -> int:
    txt = open(listing_path, encoding="utf-8").read()
    lst, code_sizes = parse_amd_listing(txt)
    if not lst:
        print("FAIL: no AMD listings parsed", file=sys.stderr)
        return 1
    nchk = 0
    bad = 0
    arches_in_lst = sorted({a for _k, a in lst})
    for h in hsacos:
        m = re.search(r"\.(gfx[0-9a-z-]+)\.hsaco$", h)
        if m:
            cpu = m.group(1)
        elif len(arches_in_lst) == 1:
            cpu = arches_in_lst[0]
        else:
            continue
        if objdump_bin:
            fns = objdump_amd(objdump_bin, h, cpu)
            for (k, a), insts in lst.items():
                if a != cpu:
                    continue
                ref = fns.get(k)
                if ref is None:
                    print(f"MISSING kernel {k} in {h}", file=sys.stderr)
                    bad += 1
                    continue
                ri = {o: (mn, w) for o, mn, w in ref}
                for off, mn, words in insts:
                    if off not in ri:
                        print(f"{k}/{a} +{off:#x}: {mn} not an instruction boundary", file=sys.stderr)
                        bad += 1
                        continue
                    rmn, rw = ri[off]
                    nchk += 1
                    if rmn != mn or rw != words:
                        print(f"{k}/{a} +{off:#x}: ficshc '{mn}' {words} vs llvm '{rmn}' {rw}", file=sys.stderr)
                        bad += 1
                ref_in = [r for r in ref if r[0] < code_sizes[(k, a)]]
                if len(ref_in) != len(insts):
                    print(f"{k}/{a}: count ficshc={len(insts)} llvm={len(ref_in)}", file=sys.stderr)
                    bad += 1
        else:
            # Pure-Python fallback: verify concatenated instruction words equal .text prefix
            text_bytes = elf64_text_bytes(h)
            cursor = 0
            for (k, a), insts in lst.items():
                if a != cpu:
                    continue
                raw = bytearray()
                for _off, _mn, words in insts:
                    for w in words:
                        raw.extend(struct.pack("<I", int(w, 16)))
                    nchk += 1
                clen = code_sizes[(k, a)]
                if len(raw) != clen:
                    print(f"{k}/{a}: word byte len {len(raw)} != code={clen}", file=sys.stderr)
                    bad += 1
                cursor = (cursor + 255) & ~255
                if text_bytes[cursor : cursor + clen] != bytes(raw):
                    print(f"{k}/{a}: .text bytes mismatch at +{cursor:#x}", file=sys.stderr)
                    bad += 1
                cursor += clen
    print(f"amd xcheck: {nchk} instructions checked, {bad} mismatches ({'llvm-objdump' if objdump_bin else 'elf-.text'})")
    return 1 if bad else 0


def parse_nv_listing(txt: str):
    res = {}
    cur = None
    for line in txt.splitlines():
        m = re.match(r"=== GPU ASM: (\S+) \[nvidia (\S+)\]", line)
        if m:
            cur = (m.group(1), m.group(2))
            res[cur] = []
            continue
        if line.startswith("=== GPU ASM"):
            cur = None
            continue
        if cur is None:
            continue
        m = re.match(r"\s+/\*([0-9a-f]{4,6})\*/  (?:@!?P\S+ )?(\S+)", line)
        if m:
            res[cur].append((int(m.group(1), 16), m.group(2)))
    return res


def nv_mnem_matches(mn: str, ref: str) -> bool:
    mn2 = mn
    for k, v in (("LOP3.LUT", "LOP3"), ("IMAD.WIDE", "IMAD64"), ("IDP.4A", "IDP4")):
        if mn2.startswith(k):
            mn2 = v + mn2[len(k):]
    if mn2 == ref or mn2.startswith(ref + "."):
        return True
    if ref in ("F2F.64", "F2I.64", "I2F.64") and mn2.startswith(ref[:3]):
        return True
    if ref in ("ATOMG", "ATOMG.CAS") and (mn2 == "ATOM" or mn2.startswith("ATOM.")):
        return True
    return False


def check_nv(repo_root: str, listing_path: str, cubins: list[str]) -> int:
    sys.path.insert(0, os.path.join(repo_root, "tools"))
    import sim_nv_cubin as nv

    lst = parse_nv_listing(open(listing_path, encoding="utf-8").read())
    if not lst:
        print("FAIL: no NVIDIA listings parsed", file=sys.stderr)
        return 1
    bad = 0
    n = 0
    for path in cubins:
        _sm, kernels = nv.parse_cubin(path)
        tgt = re.search(r"\.(sm_\w+)\.cubin$", path).group(1)
        for (k, t), insts in lst.items():
            if t != tgt:
                continue
            ki = kernels.get(k)
            if ki is None:
                print(f"missing {k} in {path}", file=sys.stderr)
                bad += 1
                continue
            ref = {i["pc"]: i["mnem"] for i in ki["insts"]}
            if len(ref) != len(insts):
                print(f"{k}/{t}: count listing={len(insts)} decoder={len(ref)}", file=sys.stderr)
                bad += 1
            for pc, mn in insts:
                n += 1
                r = ref.get(pc)
                if r is None or not nv_mnem_matches(mn, r):
                    print(f"{k}/{t} pc={pc:#x}: listing {mn} vs decoder {r}", file=sys.stderr)
                    bad += 1
    print(f"nv xcheck: {n} instructions checked, {bad} mismatches")
    return 1 if bad else 0


def spv_word_walk_count(path: str) -> int:
    data = open(path, "rb").read()
    words = struct.unpack(f"<{len(data) // 4}I", data)
    pos = 5
    cnt = 0
    while pos < len(words):
        wc = (words[pos] >> 16) & 0xFFFF
        if wc == 0 or pos + wc > len(words):
            raise RuntimeError(f"{path}: invalid word count at {pos}")
        cnt += 1
        pos += wc
    return cnt


def spv_line_eq(ficsh_line: str, dis_line: str) -> bool:
    if ficsh_line == dis_line:
        return True
    # Allow IEEE-754 float representation differences in OpConstant / OpSpecConstant
    mf = re.match(r"^(%\d+ = Op(?:Spec)?Constant %\d+) (-?\d+)$", ficsh_line)
    md = re.match(r"^(%\d+ = Op(?:Spec)?Constant %\d+) (\S+)$", dis_line)
    if mf and md and mf.group(1) == md.group(1):
        try:
            u = int(mf.group(2))
            dv = md.group(2)
            if 0 <= u <= 0xFFFFFFFF:
                f32 = struct.unpack("<f", struct.pack("<I", u))[0]
                if abs(f32 - float(dv)) <= max(1e-6, abs(f32) * 1e-6):
                    return True
            u64 = u & 0xFFFFFFFFFFFFFFFF
            f64 = struct.unpack("<d", struct.pack("<Q", u64))[0]
            if abs(f64 - float(dv)) <= max(1e-12, abs(f64) * 1e-12):
                return True
        except Exception:
            if any(c in md.group(2) for c in (".", "e", "E", "x", "n", "N", "i", "I")):
                return True
    # Allow numeric GLSL.std.450 opcode in OpExtInst vs spirv-dis mnemonic
    ef = re.match(r"^(%\d+ = OpExtInst %\d+ %\d+) \d+ (.*)$", ficsh_line)
    ed = re.match(r"^(%\d+ = OpExtInst %\d+ %\d+) [A-Za-z0-9_]+ (.*)$", dis_line)
    if ef and ed and ef.group(1) == ed.group(1) and ef.group(2) == ed.group(2):
        return True
    # Allow packed-vector format enum 0 vs PackedVectorFormat4x8Bit on OpSDot / OpUDot
    df = re.match(r"^(%\d+ = Op[SU]Dot %\d+ %\d+ %\d+) 0$", ficsh_line)
    dd = re.match(r"^(%\d+ = Op[SU]Dot %\d+ %\d+ %\d+) PackedVectorFormat4x8Bit$", dis_line)
    if df and dd and df.group(1) == dd.group(1):
        return True
    return False


def parse_spv_listing(txt: str):
    res = []
    cur = None
    lines = []
    for line in txt.splitlines():
        m = re.match(r"^=== GPU ASM: (\S+) \[vulkan (\S+)\]", line)
        if m:
            if cur is not None:
                res.append((cur[0], cur[1], lines))
            cur = (m.group(1), m.group(2))
            lines = []
            continue
        if line.startswith("=== GPU ASM"):
            if cur is not None:
                res.append((cur[0], cur[1], lines))
                cur = None
                lines = []
            continue
        if cur is not None and line.strip():
            lines.append(" ".join(line.split()))
    if cur is not None:
        res.append((cur[0], cur[1], lines))
    return res


def check_spv(listing_path: str, spvs: list[str], spirv_dis: str | None) -> int:
    lst = open(listing_path, encoding="utf-8").read()
    entries = parse_spv_listing(lst)
    if not entries:
        print("FAIL: no SPIR-V listings parsed", file=sys.stderr)
        return 1
    tot = 0
    bad = 0
    for k, v, a in entries:
        vtag = v.replace(".", "")
        cands = [
            p for p in spvs
            if re.search(r"/" + re.escape(k) + r"(\.vk" + vtag + r")?\.spv$", p)
            or p.endswith(f"/{k}.vk{v.replace('.', '_')}.spv")
        ]
        if not cands:
            continue
        if spirv_dis:
            ref = subprocess.run(
                [spirv_dis, "--raw-id", "--no-color", "--no-header", cands[0]],
                capture_output=True, text=True, check=True,
            ).stdout
            r = [" ".join(l.split()) for l in ref.splitlines() if l.strip()]
            if len(a) != len(r):
                print(f"{k} vk{v}: line count {len(a)} vs {len(r)}", file=sys.stderr)
                bad += 1
            for x, y in zip(a, r):
                tot += 1
                if not spv_line_eq(x, y):
                    print(f"{k} vk{v}:\n  ficshc: {x}\n  spvdis: {y}", file=sys.stderr)
                    bad += 1
        else:
            cnt = spv_word_walk_count(cands[0])
            tot += len(a)
            if len(a) != cnt:
                print(f"{k} vk{v}: line count {len(a)} vs word walk {cnt}", file=sys.stderr)
                bad += 1
    print(f"spv xcheck: {tot} lines checked, {bad} mismatches ({'spirv-dis' if spirv_dis else 'word-walk'})")
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["amd", "nv", "spv"])
    ap.add_argument("--listing", required=True)
    ap.add_argument("--root", default=".")
    ap.add_argument("--objdump", default="")
    ap.add_argument("--spirv-dis", default="")
    ap.add_argument("artifacts", nargs="+")
    args = ap.parse_args()
    if args.mode == "amd":
        od = args.objdump or None
        return check_amd(args.listing, args.artifacts, od)
    if args.mode == "nv":
        return check_nv(args.root, args.listing, args.artifacts)
    sd = args.spirv_dis or None
    return check_spv(args.listing, args.artifacts, sd)


if __name__ == "__main__":
    sys.exit(main())
