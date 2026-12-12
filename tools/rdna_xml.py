#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Cross-check RDNA instruction lengths, encoding identifiers and opcodes against GPUOpen XML.

LLVM provides instruction boundaries and a mnemonic. AMD's XML supplies the set of
legal (width, mask, identifier) tuples for that mnemonic. The XML check covers the
opcode and format bits, not every operand restriction or encoding condition.
"""

from collections import defaultdict
from functools import lru_cache
import hashlib
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile

ARCHIVE = "AMD_GPU_MR_ISA_XML_2026_08_06.zip"
URL = "https://gpuopen.com/download/" + ARCHIVE
SHA256 = "82404f1126761b7877595b622afa7e1f311f2f41e89a3abe9aaf8ad045c082e2"


def check_archive(path):
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if digest != SHA256:
        raise ValueError(f"{path}: SHA256 {digest}, expected {SHA256} from {URL}")


def families(cpu):
    # gfx11-generic must work on both the 11.0 and 11.5 families.
    if cpu == "gfx11-generic":
        return ("3", "3_5")
    for prefix, family in (("gfx101", "1"), ("gfx10-1-", "1"), ("gfx103", "2"),
                           ("gfx10-3-", "2"), ("gfx110", "3"), ("gfx115", "3_5"), ("gfx12", "4")):
        if cpu.startswith(prefix):
            return (family,)
    raise ValueError(f"no RDNA ISA mapping for {cpu}")


@lru_cache(maxsize=5)
def opcode_table(path, family):
    with ZipFile(path) as archive:
        doc = ET.fromstring(archive.read(f"amdgpu_isa_rdna{family}.xml"))
    arch = doc.findtext("ISA/Architecture/ArchitectureName")
    if arch != "AMD RDNA " + family.replace("_", "."):
        raise ValueError(f"unexpected XML architecture {arch!r} for RDNA {family}")
    # A format may have several identifiers per OP, e.g. different segment bits.
    # Derive the OP position independently for each format, including literal forms.
    formats = {}
    for enc in doc.findall("ISA/Encodings/Encoding"):
        ranges = enc.findall(".//Field[FieldName='OP']/BitLayout/Range")
        if not ranges:
            continue  # No entry means that an emitted instruction in this format will fail.
        bits = int(enc.findtext("BitCount"))
        mask = int(enc.findtext("EncodingIdentifierMask"), 2)
        # OP can span discontiguous fields. Order 0 contains the least significant bits.
        parts = []
        for item in sorted(ranges, key=lambda r: int(r.get("Order"))):
            shift, width = int(item.findtext("BitOffset")), int(item.findtext("BitCount"))
            parts.append((shift, width))
            mask |= ((1 << width) - 1) << shift
        ids = defaultdict(set)
        for node in enc.findall("EncodingIdentifiers/EncodingIdentifier"):
            pattern = int(node.text, 2)
            opcode = 0
            for shift, width in reversed(parts):
                opcode = (opcode << width) | ((pattern >> shift) & ((1 << width) - 1))
            ids[opcode].add((bits, mask, pattern & mask))
        formats[enc.findtext("EncodingName")] = ids
    table = defaultdict(set)
    for inst in doc.findall("ISA/Instructions/Instruction"):
        name = inst.findtext("InstructionName").lower()
        for enc in inst.findall("InstructionEncodings/InstructionEncoding"):
            ids = formats.get(enc.findtext("EncodingName"))
            if ids:
                table[name].update(ids.get(int(enc.findtext("Opcode")), ()))
    return dict(table)


def base_name(mnemonic):
    return re.sub(r"_e(?:32|64)$", "", mnemonic)


def matches(table, mnemonic, words):
    word = sum(value << (32 * i) for i, value in enumerate(words))
    return any(bits == len(words) * 32 and word & mask == identifier
               for bits, mask, identifier in table.get(base_name(mnemonic), ()))


def check_kernel(tables, kernel, decoded, listing):
    """Match the compiler, LLVM and AMD at each instruction, excluding alignment padding."""
    if not decoded or not listing:
        raise ValueError(f"{kernel}: missing instructions")
    by_offset = {ins["addr"] - decoded[0]["addr"]: ins for ins in decoded}
    end = 0
    for offset, mnemonic, _, words in listing:
        ins = by_offset.get(offset)
        if offset != end or ins is None or ins["words"] != words:
            raise ValueError(f"{kernel}+{offset:#x}: gap, overlap or mismatched encoding")
        if base_name(mnemonic) != base_name(ins["mnem"]):
            raise ValueError(f"{kernel}+{offset:#x}: compiler {mnemonic}, LLVM {ins['mnem']}")
        for family, table in tables.items():
            if not matches(table, mnemonic, words):
                raw = " ".join(f"{w:08x}" for w in words)
                raise ValueError(f"{kernel}+{offset:#x}: RDNA {family} XML rejects {mnemonic} [{raw}]")
        end += 4 * len(words)
    return len(listing)
