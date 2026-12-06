#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""
Comprehensive binary format, ISA purity, and Cortex-A53 errata auditor.

Supports:
  --x64-baseline <bin...>    Enforce strict <= SSE3 ISA (no SSSE3/SSE4/AVX/FMA/BMI/POPCNT/LZCNT/MOVBE/F16C)
  --arm64-baseline <bin...>  Enforce strict ARMv8.0-A (no unknown/udf, no x18, no LSE, errata 843419 & 835769)
  --arm64-lse <bin...>       Verify ARMv8.1-A LSE disassembly (+ optional --expect-lse / --expect-isb)
  --elf <bin>                Pure-Python ELF64 header/PHDR/DYNAMIC/section/versioning validator
  --pe <bin>                 Pure-Python PE32+ header/section/import/COFF validator
  --macho <bin>              Pure-Python Mach-O 64 + chained-fixups + exports-trie + SHA-256 CodeDirectory validator
"""

import argparse
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys

# Complete post-SSE3 forbidden mnemonic pattern for x86-64 --cpu=baseline
X64_FORBIDDEN_MNEMONICS = {
    # SSSE3
    "pshufb", "phaddw", "phaddd", "phaddsw", "pmaddubsw", "phsubw", "phsubd",
    "phsubsw", "psignb", "psignw", "psignd", "pmulhrsw", "pabsb", "pabsw",
    "pabsd", "palignr",
    # SSE4.1
    "pmulld", "pmuldq", "dppd", "dpps", "movntdqa", "blendpd", "blendps",
    "blendvpd", "blendvps", "pblendvb", "pblendw", "pminsb", "pminsd",
    "pminuw", "pminud", "pmaxsb", "pmaxsd", "pmaxuw", "pmaxud", "roundps",
    "roundpd", "roundss", "roundsd", "insertps", "extractps", "pinsrb",
    "pinsrd", "pinsrq", "pextrb", "pextrd", "pextrq", "pmovsxbw", "pmovsxbd",
    "pmovsxbq", "pmovsxwd", "pmovsxwq", "pmovsxdq", "pmovzxbw", "pmovzxbd",
    "pmovzxbq", "pmovzxwd", "pmovzxwq", "pmovzxdq", "ptest", "pcmpeqq",
    "packusdw", "phminposuw", "mpsadbw",
    # SSE4.2 + POPCNT
    "pcmpgtq", "pcmpestri", "pcmpestrm", "pcmpistri", "pcmpistrm", "crc32",
    "popcnt",
    # BMI1 / BMI2 / LZCNT / MOVBE / F16C / ADX
    "andn", "bextr", "blsi", "blsmsk", "blsr", "tzcnt", "lzcnt", "bzhi",
    "mulx", "pdep", "pext", "rorx", "sarx", "shlx", "shrx", "movbe",
    "adcx", "adox",
}

# Any VEX/EVEX AVX/AVX2/FMA/F16C instruction starts with 'v' on x86-64
# (no legacy x86-64/SSE/SSE2/SSE3 mnemonic starts with 'v' except VMX/verr/verw).
X64_ALLOWED_V = {"verr", "verw"}

# ARMv8.1-A LSE atomics (forbidden in ARMv8.0-A baseline)
ARM64_LSE_RE = re.compile(
    r"^(cas|casa|casl|casal|casb|casab|caslb|casalb|cash|casah|caslh|casalh|"
    r"casp|caspa|caspl|caspal|swp|swpa|swpl|swpal|swpb|swpab|swplb|swpalb|"
    r"swph|swpah|swplh|swpalh|"
    r"(ld|st)(add|clr|eor|set|smax|smin|umax|umin)(a|l|al)?(b|h)?)$"
)

# objdump line formats:
#   401000: 48 89 e5          mov    %rsp,%rbp
#   0000000000001000:  90 00 00 90   adrp x16, ...
DISASM_LINE_RE = re.compile(r"^\s*([0-9a-fA-F]+):\s+(?:[0-9a-fA-F]{2,8}\s+)+([a-zA-Z0-9_.<>]+)(?:\s+(.*))?$")


def find_disassembler(arch: str):
    if arch == "x64":
        for cmd in ("objdump", "llvm-objdump"):
            p = shutil.which(cmd)
            if p:
                return p
        return None
    for cmd in ("llvm-objdump", "aarch64-linux-gnu-objdump"):
        p = shutil.which(cmd)
        if p:
            return p
    return None


def disassemble(path: str, arch: str, require_tool: bool) -> str:
    tool = find_disassembler(arch)
    if not tool:
        msg = f"required disassembler for {arch} not found"
        if require_tool:
            raise RuntimeError(msg)
        print(f"SKIP: {msg} ({path})", file=sys.stderr)
        return ""
    with open(path, "rb") as f:
        magic = f.read(4)
    is_macho = magic in (b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf")
    if os.path.basename(tool).startswith("llvm-objdump") and is_macho:
        cmd = [tool, "--macho", "--disassemble", path]
    else:
        cmd = [tool, "-d", path]
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed (rc={p.returncode}): {p.stderr[:300]}")
    return p.stdout


def audit_x64_baseline(paths, require_tool: bool) -> int:
    fails = 0
    for path in paths:
        txt = disassemble(path, "x64", require_tool)
        if not txt:
            continue
        hits = []
        for line in txt.splitlines():
            m = DISASM_LINE_RE.match(line)
            if not m:
                continue
            mnem = m.group(2).lower()
            # Strip ATT size suffixes only if needed? No, SSE/AVX mnemonics have exact names.
            if mnem in X64_FORBIDDEN_MNEMONICS or (mnem.startswith("v") and mnem not in X64_ALLOWED_V):
                hits.append(line.strip())
                if len(hits) >= 10:
                    break
        if hits:
            fails += 1
            print(f"FAIL [x64-baseline] {path}: post-SSE3 instruction(s) found:", file=sys.stderr)
            for h in hits:
                print(f"  {h}", file=sys.stderr)
    return fails


def audit_arm64(paths, mode: str, expect_lse: bool, expect_isb: bool, allow_cfi_prefix: bool, require_tool: bool) -> int:
    fails = 0
    for path in paths:
        txt = disassemble(path, "arm64", require_tool)
        if not txt:
            continue
        with open(path, "rb") as f:
            is_elf = f.read(4) == b"\x7fELF"

        bad_unknown = []
        bad_x18 = []
        bad_lse = []
        bad_835769 = []
        bad_843419 = []
        lse_count = 0
        isb_count = 0

        lines = txt.splitlines()
        for idx, line in enumerate(lines):
            m = DISASM_LINE_RE.match(line)
            if not m:
                continue
            addr = int(m.group(1), 16)
            mnem = m.group(2).lower()
            ops = (m.group(3) or "").lower()

            if mnem in ("<unknown>", ".word", ".inst", "udf"):
                # In --memory=strict/provenance/full, a 4-byte CFI signature word (bit31|bit0 set)
                # sits immediately before an addr_taken function symbol header (`<sym>:`).
                is_cfi_tag = False
                if allow_cfi_prefix:
                    nxt = ""
                    for j in range(idx + 1, min(idx + 4, len(lines))):
                        if lines[j].strip():
                            nxt = lines[j].strip()
                            break
                    if nxt.endswith(">:"):
                        is_cfi_tag = True
                if not is_cfi_tag:
                    bad_unknown.append(line.strip())
            if re.search(r"\b[xw]18\b", ops):
                bad_x18.append(line.strip())
            if ARM64_LSE_RE.match(mnem):
                lse_count += 1
                if mode == "baseline":
                    bad_lse.append(line.strip())
            if mnem == "isb":
                isb_count += 1
            if mode == "baseline":
                if mnem in ("madd", "msub"):
                    bad_835769.append(line.strip())
                if mnem == "adrp" and (addr & 0xFFF) in (0xFF8, 0xFFC):
                    bad_843419.append(line.strip())

        if mode == "baseline" and is_elf:
            # Verify .text vaddr is 4096-byte aligned so code offsets match runtime page offsets for erratum 843419
            elf_errs = check_elf_text_align(path, 4096)
            if elf_errs:
                bad_843419.extend(elf_errs)

        errs = []
        if bad_unknown:
            errs.append(f"invalid/unknown insns ({len(bad_unknown)}): {bad_unknown[0]}")
        if bad_x18:
            errs.append(f"reserved x18/w18 used ({len(bad_x18)}): {bad_x18[0]}")
        if bad_lse:
            errs.append(f"LSE insn leaked in baseline ({len(bad_lse)}): {bad_lse[0]}")
        if bad_835769:
            errs.append(f"Cortex-A53 erratum 835769 madd/msub ({len(bad_835769)}): {bad_835769[0]}")
        if bad_843419:
            errs.append(f"Cortex-A53 erratum 843419 ADRP boundary ({len(bad_843419)}): {bad_843419[0]}")
        if expect_lse and lse_count == 0:
            errs.append("expected ARMv8.1-A LSE atomic instructions, found 0")
        if expect_isb and isb_count == 0:
            errs.append("expected Apple M1 `isb` instruction, found 0")

        if errs:
            fails += 1
            print(f"FAIL [arm64-{mode}] {path}:", file=sys.stderr)
            for e in errs:
                print(f"  {e}", file=sys.stderr)
    return fails


def check_elf_text_align(path: str, min_align: int):
    errs = []
    data = open(path, "rb").read()
    if len(data) < 64 or data[:4] != b"\x7fELF":
        return ["not an ELF64 file"]
    e_shoff = struct.unpack_from("<Q", data, 40)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 58)
    if e_shoff == 0 or e_shnum == 0:
        return []
    shstr_off = struct.unpack_from("<Q", data, e_shoff + e_shstrndx * e_shentsize + 24)[0]
    shstr_sz = struct.unpack_from("<Q", data, e_shoff + e_shstrndx * e_shentsize + 32)[0]
    shstr = data[shstr_off : shstr_off + shstr_sz]
    for i in range(e_shnum):
        so = e_shoff + i * e_shentsize
        sh_name, _, _, sh_addr, _, _, _, _, sh_addralign, _ = struct.unpack_from("<IIQQQQIIQQ", data, so)
        end = shstr.find(b"\0", sh_name)
        name = shstr[sh_name:end].decode("utf-8", errors="ignore")
        if name == ".text" and (sh_addr & (min_align - 1)) != 0:
            errs.append(f".text addr=0x{sh_addr:x} not aligned to {min_align}")
    return errs


def audit_elf(args) -> int:
    path = args.elf
    data = open(path, "rb").read()
    errs = []
    if len(data) < 64 or data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        errs.append("invalid ELF64 little-endian header")
    else:
        e_type, e_machine = struct.unpack_from("<HH", data, 16)
        e_phoff, e_shoff = struct.unpack_from("<QQ", data, 32)
        e_phentsize, e_phnum, e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHHHH", data, 54)

        if args.expect_arch == "x64" and e_machine != 62:
            errs.append(f"expected EM_X86_64 (62), got {e_machine}")
        if args.expect_arch == "arm64" and e_machine != 183:
            errs.append(f"expected EM_AARCH64 (183), got {e_machine}")
        if args.expect_shared and e_type != 3:
            errs.append(f"expected ET_DYN (3) for shared, got {e_type}")
        if args.expect_pie and e_type != 3:
            errs.append(f"expected ET_DYN (3) for PIE, got {e_type}")

        has_gnu_stack_rw = False
        has_phdr = False
        interp = ""
        load_aligns = []
        dyn_off = dyn_sz = 0
        for i in range(e_phnum):
            po = e_phoff + i * e_phentsize
            p_type, p_flags, p_off, p_vaddr, _, p_filesz, p_memsz, p_align = struct.unpack_from("<IIQQQQQQ", data, po)
            if p_type == 1:  # PT_LOAD
                load_aligns.append(p_align)
            elif p_type == 2:  # PT_DYNAMIC
                dyn_off, dyn_sz = p_off, p_filesz
            elif p_type == 3:  # PT_INTERP
                interp = data[p_off : p_off + p_filesz].rstrip(b"\0").decode("utf-8", errors="ignore")
            elif p_type == 6:  # PT_PHDR
                has_phdr = True
            elif p_type == 0x6474E551:  # PT_GNU_STACK
                if p_flags == 6:  # PF_R | PF_W (non-exec)
                    has_gnu_stack_rw = True
                else:
                    errs.append(f"PT_GNU_STACK flags=0x{p_flags:x}, expected RW (0x6)")

        if not has_gnu_stack_rw:
            errs.append("missing non-executable PT_GNU_STACK (RW)")
        if args.expect_align and not any(a == args.expect_align for a in load_aligns):
            errs.append(f"expected PT_LOAD p_align=0x{args.expect_align:x}, got {[hex(a) for a in load_aligns]}")
        if args.expect_interp and interp != args.expect_interp:
            errs.append(f"expected PT_INTERP '{args.expect_interp}', got '{interp}'")
        if args.expect_pie and not has_phdr:
            errs.append("PIE binary missing PT_PHDR")

        sec_names = set()
        if e_shoff and e_shnum:
            shstr_off = struct.unpack_from("<Q", data, e_shoff + e_shstrndx * e_shentsize + 24)[0]
            shstr_sz = struct.unpack_from("<Q", data, e_shoff + e_shstrndx * e_shentsize + 32)[0]
            shstr = data[shstr_off : shstr_off + shstr_sz]
            for i in range(e_shnum):
                so = e_shoff + i * e_shentsize
                sh_name = struct.unpack_from("<I", data, so)[0]
                end = shstr.find(b"\0", sh_name)
                sec_names.add(shstr[sh_name:end].decode("utf-8", errors="ignore"))
        if args.expect_sec_hdrs and e_shnum == 0:
            errs.append("expected section headers to be present (e_shnum == 0)")
        for req_sec in args.expect_section or []:
            if req_sec not in sec_names:
                errs.append(f"missing ELF section '{req_sec}' (found: {sorted(sec_names)})")

        if args.expect_soname:
            if args.expect_soname.encode() not in data:
                errs.append(f"SONAME '{args.expect_soname}' not found in binary")
        for sym in args.expect_sym or []:
            if sym.encode() not in data:
                errs.append(f"symbol '{sym}' not found in binary")
        if dyn_off and args.expect_shared and ".dynsym" not in sec_names and e_shnum > 0:
            errs.append("shared object missing .dynsym")

    if errs:
        print(f"FAIL [elf] {path}:", file=sys.stderr)
        for e in errs:
            print(f"  {e}", file=sys.stderr)
        return 1
    return 0


def audit_pe(args) -> int:
    path = args.pe
    data = open(path, "rb").read()
    errs = []
    if len(data) < 0x100 or data[:2] != b"MZ":
        errs.append("missing MZ DOS header")
    else:
        pe_off = struct.unpack_from("<I", data, 0x3C)[0]
        if pe_off + 24 > len(data) or data[pe_off : pe_off + 4] != b"PE\0\0":
            errs.append("missing PE\\0\\0 signature")
        else:
            machine, nsec, _, ptr_sym, nsym, opt_sz, chars = struct.unpack_from("<HHIIIHH", data, pe_off + 4)
            if machine != 0x8664:
                errs.append(f"expected IMAGE_FILE_MACHINE_AMD64 (0x8664), got 0x{machine:x}")
            opt_off = pe_off + 24
            magic = struct.unpack_from("<H", data, opt_off)[0]
            if magic != 0x20B:
                errs.append(f"expected PE32+ magic 0x20b, got 0x{magic:x}")
            sec_off = opt_off + opt_sz
            sec_names = []
            for i in range(nsec):
                so = sec_off + i * 40
                name = data[so : so + 8].rstrip(b"\0").decode("ascii", errors="ignore")
                vsize, vrva, rsize, rptr = struct.unpack_from("<IIII", data, so + 8)
                sec_names.append(name)
                if rsize > 0 and (rptr + rsize > len(data)):
                    errs.append(f"section {name} raw range [0x{rptr:x}+0x{rsize:x}] exceeds file size {len(data)}")
            for req in (".text", ".idata"):
                if req not in sec_names:
                    errs.append(f"missing PE section {req} (have {sec_names})")
            if args.expect_syms and nsym == 0:
                errs.append("expected COFF symbol table (nsym == 0)")
            if args.expect_no_syms and nsym != 0:
                errs.append(f"expected stripped COFF symbols (-Oz), got nsym={nsym}")
            for imp in args.expect_import or []:
                if imp.encode() not in data:
                    errs.append(f"import '{imp}' not found in PE binary")
    if errs:
        print(f"FAIL [pe] {path}:", file=sys.stderr)
        for e in errs:
            print(f"  {e}", file=sys.stderr)
        return 1
    return 0


def decode_uleb128(buf: bytes, pos: int):
    val = 0
    shift = 0
    while pos < len(buf):
        b = buf[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if (b & 0x80) == 0:
            break
        shift += 7
    return val, pos


def decode_exports_trie(trie: bytes) -> set:
    found = set()
    if not trie:
        return found

    def walk(off: int, prefix: str):
        if off >= len(trie):
            return
        term_sz, pos = decode_uleb128(trie, off)
        if term_sz > 0:
            found.add(prefix)
            pos += term_sz
        if pos >= len(trie):
            return
        n_children = trie[pos]
        pos += 1
        for _ in range(n_children):
            end = trie.find(b"\0", pos)
            if end < 0:
                return
            edge = trie[pos:end].decode("utf-8", errors="ignore")
            pos = end + 1
            child_off, pos = decode_uleb128(trie, pos)
            walk(child_off, prefix + edge)

    walk(0, "")
    return found


def audit_macho(args) -> int:
    path = args.macho
    data = open(path, "rb").read()
    errs = []
    if len(data) < 32:
        errs.append("truncated Mach-O header")
    else:
        magic, cputype, cpusub, ftype, ncmds, sizeofcmds, flags, _ = struct.unpack_from("<8I", data, 0)
        if magic != 0xFEEDFACF:
            errs.append(f"bad Mach-O 64 magic: 0x{magic:x}")
        expect_arm64 = args.expect_arch == "arm64"
        if args.expect_arch:
            want_cpu = 0x0100000C if expect_arm64 else 0x01000007
            if cputype != want_cpu:
                errs.append(f"cputype=0x{cputype:x}, expected 0x{want_cpu:x}")
        else:
            expect_arm64 = cputype == 0x0100000C

        want_ftype = 6 if args.expect_dylib else 2
        if ftype != want_ftype:
            errs.append(f"filetype={ftype}, expected {want_ftype}")

        page_sz = 0x4000 if expect_arm64 else 0x1000
        off = 32
        cs_off = cs_sz = fix_off = exp_off = exp_sz = dc_off = text_fsz = link_off = link_fsz = 0
        has_uuid = False
        id_dylib = ""

        for _ in range(ncmds):
            cmd, cmdsize = struct.unpack_from("<2I", data, off)
            if cmd == 0x19:  # LC_SEGMENT_64
                seg = data[off + 8 : off + 24].rstrip(b"\0").decode("ascii", errors="ignore")
                vm, vms, fo, fs = struct.unpack_from("<4Q", data, off + 24)
                if (vm % page_sz) != 0 or (vms % page_sz) != 0:
                    errs.append(f"segment {seg} vm=0x{vm:x} vmsz=0x{vms:x} not aligned to 0x{page_sz:x}")
                if seg == "__TEXT":
                    text_fsz = fs
                elif seg == "__DATA_CONST":
                    dc_off = fo
                elif seg == "__LINKEDIT":
                    link_off, link_fsz = fo, fs
            elif cmd == 0x1B:  # LC_UUID
                has_uuid = True
            elif cmd == 0x0D:  # LC_ID_DYLIB
                str_off = struct.unpack_from("<I", data, off + 8)[0]
                id_dylib = data[off + str_off : off + cmdsize].split(b"\0", 1)[0].decode("utf-8", errors="ignore")
            elif cmd == 0x1D:  # LC_CODE_SIGNATURE
                cs_off, cs_sz = struct.unpack_from("<2I", data, off + 8)
            elif cmd == 0x80000034:  # LC_DYLD_CHAINED_FIXUPS
                fix_off = struct.unpack_from("<I", data, off + 8)[0]
            elif cmd == 0x80000033:  # LC_DYLD_EXPORTS_TRIE
                exp_off, exp_sz = struct.unpack_from("<2I", data, off + 8)
            off += cmdsize

        if off != 32 + sizeofcmds:
            errs.append(f"load commands end at {off} != {32 + sizeofcmds}")
        if not has_uuid:
            errs.append("missing LC_UUID")
        if cs_off == 0 or cs_off + cs_sz != len(data):
            errs.append(f"LC_CODE_SIGNATURE [{cs_off}+{cs_sz}] does not terminate file ({len(data)})")
        if link_off + link_fsz != len(data):
            errs.append(f"__LINKEDIT [{link_off}+{link_fsz}] != file size {len(data)}")
        if args.expect_install_name and id_dylib != args.expect_install_name:
            errs.append(f"LC_ID_DYLIB='{id_dylib}', expected '{args.expect_install_name}'")

        # Verify SuperBlob + SHA-256 CodeDirectory slots
        if cs_off > 0 and cs_off + cs_sz == len(data):
            sb_magic, sb_len, sb_cnt, b_type, b_off = struct.unpack_from(">5I", data, cs_off)
            if sb_magic != 0xFADE0CC0 or sb_len != cs_sz or sb_cnt != 1:
                errs.append(f"bad CS_SuperBlob header: magic=0x{sb_magic:x} len={sb_len} cnt={sb_cnt}")
            else:
                cd_pos = cs_off + b_off
                (cd_magic, cd_len, cd_ver, cd_flags, hash_off, ident_off, n_spec, n_slots,
                 code_limit, hsz, htype, plat, psize_log2, spare2, scat, team, spare3,
                 cl64, exec_base, exec_limit, exec_flags) = struct.unpack_from(">9I4B4I4Q", data, cd_pos)
                if cd_magic != 0xFADE0C02 or cd_ver != 0x00020400 or cd_flags != 0x00020002:
                    errs.append(f"bad CodeDirectory header: magic=0x{cd_magic:x} ver=0x{cd_ver:x} flags=0x{cd_flags:x}")
                if psize_log2 != 12 or code_limit != cs_off or exec_limit != text_fsz:
                    errs.append(f"CodeDirectory bounds mismatch: psize={psize_log2} cl={code_limit} cs_off={cs_off}")
                ident = data[cd_pos + ident_off :].split(b"\0", 1)[0].decode("utf-8", errors="ignore")
                if args.expect_sign_id and ident != args.expect_sign_id:
                    errs.append(f"CodeDirectory sign-id='{ident}', expected '{args.expect_sign_id}'")
                for p in range(n_slots):
                    pg = data[p * 4096 : min((p + 1) * 4096, cs_off)]
                    want = hashlib.sha256(pg).digest()
                    got = data[cd_pos + hash_off + p * 32 : cd_pos + hash_off + (p + 1) * 32]
                    if got != want:
                        errs.append(f"SHA-256 mismatch at CodeDirectory page slot {p}")
                        break

        # Verify chained fixups (including multi-page GOT chains)
        if fix_off > 0 and dc_off > 0:
            fver, starts_off, imp_off, sym_off, imp_cnt, imp_fmt, sym_fmt = struct.unpack_from("<7I", data, fix_off)
            for k in range(imp_cnt):
                w = struct.unpack_from("<Q", data, dc_off + k * 8)[0]
                if ((w >> 63) & 1) != 1 or (w & 0xFFFFFF) != k:
                    errs.append(f"bad chained fixup bind word at GOT slot {k}: 0x{w:x}")
                    break
                same_pg = (k + 1 < imp_cnt) and (((k + 1) * 8) // page_sz == (k * 8) // page_sz)
                want_next = 2 if same_pg else 0
                if ((w >> 51) & 0xFFF) != want_next:
                    errs.append(f"bad chained fixup next stride at slot {k}: got {(w >> 51) & 0xFFF}, want {want_next}")
                    break

        # Verify exports trie
        if args.expect_export:
            if exp_off == 0 or exp_sz == 0:
                errs.append("missing LC_DYLD_EXPORTS_TRIE")
            else:
                exports = decode_exports_trie(data[exp_off : exp_off + exp_sz])
                for sym in args.expect_export:
                    if sym not in exports and f"_{sym}" not in exports:
                        errs.append(f"export '{sym}' not found in exports trie: {sorted(exports)[:10]}")

    if errs:
        print(f"FAIL [macho] {path}:", file=sys.stderr)
        for e in errs:
            print(f"  {e}", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="FicshScript binary format & ISA auditor")
    ap.add_argument("--require-tools", action="store_true", help="Fail instead of skipping if disassembler missing")
    ap.add_argument("--x64-baseline", nargs="+", metavar="BIN")
    ap.add_argument("--arm64-baseline", nargs="+", metavar="BIN")
    ap.add_argument("--arm64-lse", nargs="+", metavar="BIN")
    ap.add_argument("--expect-lse", action="store_true")
    ap.add_argument("--expect-isb", action="store_true")
    ap.add_argument("--allow-cfi-prefix", action="store_true")
    ap.add_argument("--elf", metavar="BIN")
    ap.add_argument("--pe", metavar="BIN")
    ap.add_argument("--macho", metavar="BIN")
    ap.add_argument("--expect-arch", choices=("x64", "arm64"))
    ap.add_argument("--expect-pie", action="store_true")
    ap.add_argument("--expect-shared", action="store_true")
    ap.add_argument("--expect-dylib", action="store_true")
    ap.add_argument("--expect-align", type=lambda s: int(s, 0))
    ap.add_argument("--expect-interp")
    ap.add_argument("--expect-soname")
    ap.add_argument("--expect-install-name")
    ap.add_argument("--expect-sign-id")
    ap.add_argument("--expect-sec-hdrs", action="store_true")
    ap.add_argument("--expect-section", action="append")
    ap.add_argument("--expect-sym", action="append")
    ap.add_argument("--expect-syms", action="store_true")
    ap.add_argument("--expect-no-syms", action="store_true")
    ap.add_argument("--expect-import", action="append")
    ap.add_argument("--expect-export", action="append")
    args = ap.parse_args()

    fails = 0
    try:
        if args.x64_baseline:
            fails += audit_x64_baseline(args.x64_baseline, args.require_tools)
        if args.arm64_baseline:
            fails += audit_arm64(args.arm64_baseline, "baseline", False, False, args.allow_cfi_prefix, args.require_tools)
        if args.arm64_lse:
            fails += audit_arm64(args.arm64_lse, "lse", args.expect_lse, args.expect_isb, args.allow_cfi_prefix, args.require_tools)
        if args.elf:
            fails += audit_elf(args)
        if args.pe:
            fails += audit_pe(args)
        if args.macho:
            fails += audit_macho(args)
    except RuntimeError as e:
        print(f"FAIL [audit_binaries]: {e}", file=sys.stderr)
        return 1

    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
