# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""G8: checks for tests/gpu/test_g8_amd_memmodel.sh (the port of LLVM 23.1.5's SIMemoryLegalizer in
compiler/amdgpu/amd_memmodel.fsc, and check 11 of tools/verify_amd_hsaco.py).

  retag <tools> <target> <tagged-listing> <listing> <out>
      Writes <out>: <listing> (a listing without memory-model tags, from a compiler before G8) with the tags of
      <tagged-listing> (this compiler's listing of the same program). A tag on a memory access or s_barrier goes to the
      same access of the kernel (counted in order, the counts must agree); a fence tag goes to the first instruction
      after the access before it.
  mutate <tools> <expect> <hsaco>:<listing>...
      For each kernel: every cache invalidate or writeback taken out alone, every wait taken out alone, the gfx10/gfx11
      invalidate pair swapped, each cache-policy bit a tagged access needs cleared, and the kernel descriptor's TG_SPLIT
      set (gfx90a+): check 11 must report each cache-instruction removal (unless the same invalidates run again before
      any later load, as after an acquire at the end of a kernel), each swap and each cleared bit, and every
      rule in <expect> (target:rule,...) at least once. With WGP_MODE cleared (gfx10+) the code still passes and the
      workgroup-scope invalidates are no longer needed (the rules follow the descriptor).
  patch <tools> <hsaco> <listing> <rule> <regex>
      Patches the first instruction of the listing matching <regex> into s_nop 0 (as many as its size) in the code
      object and in a copy of the listing (<hsaco>.bad, <listing>.bad): verify_amd_hsaco --listing must reject it with
      [<rule>].
  patch-before-tag <tools> <hsaco> <listing> <rule> <regex>
      The same, for the first matching instruction right before a tagged one (a release wait, not a trap path's).
  patch-kd <tools> <hsaco> <listing> <tg_split|wgp_mode> <0|1> <rule|pass>
      Sets the kernel descriptor bit in every kernel: verify_amd_hsaco --listing must reject it with [<rule>] (or pass).
  llc-gen <work>
      ($G8_WIDTHS: the atomic widths, default 32,64) Writes <work>/mm.fsc and <work>/mm.ll: one kernel per case (op class x ordering x address space x width, fences,
      barriers), the same program in FicshScript and in LLVM IR.
  llc-diff <tools> <work> <target>...
      Compares, for every case and target, the memory-model instructions around the case's operation in ficshc's code
      object (the one .hsaco in <work>/<target>) and in llc 23.1.5's (built here): the operation's cache policy, the waits
      (as the counters they wait to 0 that have a memory operation outstanding) and cache instructions between the
      access before and the operation and between the operation and the access after, and the classes still
      outstanding at the operation and at the access after. Prints the table and every disagreement, and fails on any.
"""

import os
import re
import struct
import subprocess
import sys


def load_v(tools):
    sys.path.insert(0, tools)
    import verify_amd_hsaco as V
    return V


def decode(V, hsaco):
    """[(kernel, insts, bbs, reachable, mcpu, abi)] of a code object."""
    data = open(hsaco, "rb").read()
    abis, e_flags = V.parse_elf_kernel_abis(data)
    mcpu = V.MACH_TO_CPU[e_flags & 0xFF]
    out = []
    for fn, insts in V.disassemble(hsaco, mcpu, abis).items():
        insts = [i for i in insts if i["mnem"] not in ("s_code_end",)]
        while insts and insts[-1]["mnem"] == "s_nop" and len(insts) > 1 and insts[-2]["mnem"] in ("s_endpgm", "s_nop"):
            insts = insts[:-1]
        bbs = V.build_cfg(insts)
        reach = {0}
        work = [0]
        while work:
            b = work.pop()
            for s in bbs[b]["succs"]:
                if s not in reach:
                    reach.add(s)
                    work.append(s)
        out.append((fn, insts, bbs, reach, mcpu, abis.get(fn)))
    return out


LST_INST_RE = re.compile(r"^(\s+)(\S+)(.*?)//\s*([0-9A-Fa-f]{6}):((?:\s+[0-9A-Fa-f]{8})+)\s*$")
LST_HDR_RE = re.compile(r"^=== GPU ASM: (\S+) \[amd (\S+)\]")


def is_anchor_text(mn):
    mn = mn.lower()
    return (mn.startswith(("ds_", "global_", "flat_", "buffer_", "scratch_")) and
            mn not in ("buffer_wbinvl1_vol", "buffer_wbl2", "buffer_inv", "buffer_gl0_inv", "buffer_gl1_inv",
                       "global_inv")) or mn in ("s_barrier", "s_barrier_signal")


def listing_kernels(path, target):
    """{kernel: [(line index, mnemonic)]} of the instruction lines; and the lines."""
    lines = open(path, errors="replace").read().split("\n")
    res, cur = {}, None
    for li, line in enumerate(lines):
        m = LST_HDR_RE.match(line)
        if m:
            cur = m.group(1) if m.group(2) == target else None
            if cur:
                res[cur] = []
            continue
        if line.startswith("=== "):
            cur = None
            continue
        mi = LST_INST_RE.match(line)
        if cur and mi:
            res[cur].append((li, mi.group(2)))
    return res, lines


def cmd_retag(tools, target, tagged, plain, out):
    new, nl = listing_kernels(tagged, target)
    old, ol = listing_kernels(plain, target)
    ins_at = {}
    ntags = 0
    for k, insts in new.items():
        if k not in old:
            sys.exit(f"FAIL: {plain} has no {target} listing of {k}")
        na = [j for j, (_li, mn) in enumerate(insts) if is_anchor_text(mn)]
        oa = [j for j, (_li, mn) in enumerate(old[k]) if is_anchor_text(mn)]
        if len(na) != len(oa):
            sys.exit(f"FAIL: {k}: {len(na)} memory accesses and barriers in {tagged}, {len(oa)} in {plain}")
        for j, (li, mn) in enumerate(insts):
            tags = []
            t = li - 1
            while t >= 0 and nl[t].lstrip().startswith("// mm:"):
                tags.insert(0, nl[t])
                t -= 1
            if not tags:
                continue
            before = sum(1 for a in na if a < j)
            if j in na:
                tgt = old[k][oa[before]][0]
            else:
                tgt = old[k][oa[before - 1] + 1][0] if before else old[k][0][0]
            ins_at.setdefault(tgt, []).extend(tags)
            ntags += len(tags)
    res = []
    for li, line in enumerate(ol):
        res += ins_at.get(li, [])
        res.append(line)
    open(out, "w").write("\n".join(res))
    print(f"  ok: {ntags} memory-model tags copied onto {os.path.basename(plain)}")


def mm_viol(V, fn, insts, bbs, reach, mcpu, abi, tags):
    return V.check_memory_model(fn, insts, bbs, reach, mcpu, abi, tags)


def drop(insts, bbs, targets, repl=None):
    """insts/bbs without the instructions in targets (by id), or with repl[id] in their place."""
    repl = repl or {}
    keep = lambda x: id(x) not in targets or id(x) in repl
    sub = lambda x: repl.get(id(x), x)
    return [sub(x) for x in insts if keep(x)], [dict(bb, insts=[sub(x) for x in bb["insts"] if keep(x)]) for bb in bbs]


WAIT_MN = ("s_waitcnt", "s_waitcnt_vscnt", "s_wait_loadcnt", "s_wait_storecnt", "s_wait_dscnt", "s_wait_kmcnt")
INVALIDATES = ("buffer_wbinvl1_vol", "buffer_inv", "buffer_gl1_inv", "buffer_gl0_inv", "global_inv")
CACHED_LOADS = ("global_load", "flat_load", "buffer_load")


def repeated(bbs, after, seq):
    """True when, on every path from instruction `after` (by id) on, the invalidates `seq` ((mnemonic, operands), in
    order) all run again before any global load, or the kernel ends: taking out (or swapping) the invalidates before
    `after` then changes nothing a later load sees. LLVM emits such invalidates too (an acquire at the end of a kernel,
    or one followed by another acquire's invalidates before the next load)."""
    pos = {id(x): (b, i) for b, bb in enumerate(bbs) for i, x in enumerate(bb["insts"])}
    b0, i0 = pos[after]
    work, seen = [(b0, i0 + 1, 0)], set()
    while work:
        b, i, k = work.pop()
        if (b, i, k) in seen:
            continue
        seen.add((b, i, k))
        insts = bbs[b]["insts"]
        done = False
        while i < len(insts):
            x = insts[i]
            if k < len(seq) and (x["mnem"], x["ops"].strip()) == seq[k]:
                k += 1
                if k == len(seq):
                    done = True
                    break
            elif x["mnem"].startswith(CACHED_LOADS):
                return False
            elif x["mnem"] == "s_endpgm":
                done = True
                break
            i += 1
        if not done:
            work += [(s, 0, k) for s in bbs[b]["succs"]]
    return True


def cpol_mutants(V, ins, mcpu):
    """Copies of a tagged global access with one cache-policy bit it carries cleared."""
    toks = ins["ops"].split()
    out = []
    for t in toks:
        tl = t.lower()
        if tl in ("glc", "dlc", "sc0", "sc1", "slc", "nt") or tl.startswith("scope:"):
            out.append((tl, dict(ins, ops=" ".join(x for x in toks if x is not t))))
    return out


def cmd_mutate(tools, expect, pairs):
    V = load_v(tools)
    want = {tuple(e.split(":")) for e in expect.split(",") if e}
    found = set()
    stats = {"cache": 0, "again": 0, "wait": 0, "wait_rep": 0, "swap": 0, "cpol": 0, "tgsplit": 0, "wgp": 0,
             "wgp_inv": 0}
    errs = []
    for pair in pairs:
        hsaco, listing = pair.split(":")
        decoded = decode(V, hsaco)
        target = decoded[0][4]
        tags_all = V.parse_listing_mm_tags(listing, target)
        for fn, insts, bbs, reach, mcpu, abi in decoded:
            tags = tags_all.get(fn, {})
            base = mm_viol(V, fn, insts, bbs, reach, mcpu, abi, tags)
            if base:
                sys.exit(f"FAIL: {hsaco}:{fn}: check 11 reports {base[0][1]}")
            name = f"{os.path.basename(hsaco)}:{fn}"
            for k, x in enumerate(insts):
                mn = x["mnem"]
                if mn in V.MM_CACHE_MNEMONICS:
                    stats["cache"] += 1
                    mi, mb = drop(insts, bbs, {id(x)})
                    rep = mm_viol(V, fn, mi, mb, reach, mcpu, abi, tags)
                    found |= {(mcpu, r) for r, _ in rep}
                    # the invalidates from this one on, in their order, must run again before a later load
                    seq = [(mn, x["ops"].strip())]
                    if mn == "buffer_gl1_inv" and k + 1 < len(insts) and insts[k + 1]["mnem"] == "buffer_gl0_inv":
                        seq.append(("buffer_gl0_inv", ""))
                    if not rep:
                        if mn in INVALIDATES and repeated(bbs, id(x), seq):
                            stats["again"] += 1
                        else:
                            errs.append(f"{name} +0x{x['addr'] - insts[0]['addr']:x}: '{mn} {x['ops']}' taken out: "
                                        f"check 11 reports nothing")
                    if mn == "buffer_gl1_inv" and k + 1 < len(insts) and insts[k + 1]["mnem"] == "buffer_gl0_inv":
                        stats["swap"] += 1
                        y = insts[k + 1]
                        mi, mb = drop(insts, bbs, {id(x), id(y)}, {id(x): y, id(y): x})
                        rep = mm_viol(V, fn, mi, mb, reach, mcpu, abi, tags)
                        found |= {(mcpu, r) for r, _ in rep}
                        if not rep:
                            if repeated(bbs, id(y), seq):
                                stats["again"] += 1
                            else:
                                errs.append(f"{name}: buffer_gl0_inv before buffer_gl1_inv: check 11 reports nothing")
                elif mn in WAIT_MN:
                    stats["wait"] += 1
                    mi, mb = drop(insts, bbs, {id(x)})
                    rep = mm_viol(V, fn, mi, mb, reach, mcpu, abi, tags)
                    found |= {(mcpu, r) for r, _ in rep}
                    stats["wait_rep"] += bool(rep)
            base_off = insts[0]["addr"]
            for off, tl in tags.items():
                x = next((i for i in insts if i["addr"] - base_off == off), None)
                if x is None or not any(c in ("load", "store", "rmw") and a == "global" for c, _o, _s, a in tl):
                    continue
                cls = next(c for c, _o, _s, a in tl if c in ("load", "store", "rmw"))
                md = V.MmModes(mcpu, abi)
                for tok, y in cpol_mutants(V, x, mcpu):
                    if md.cpol_need(cls, "agent", x) is None and md.cpol_need(cls, "agent", y) is None:
                        continue  # a bit the model does not need (e.g. glc = return on an atomic)
                    stats["cpol"] += 1
                    mi, mb = drop(insts, bbs, {id(x)}, {id(x): y})
                    rep = mm_viol(V, fn, mi, mb, reach, mcpu, abi, tags)
                    found |= {(mcpu, r) for r, _ in rep}
                    if not any(r == "mm-cpol" for r, _ in rep):
                        errs.append(f"{name} +0x{off:x}: '{tok}' cleared: check 11 reports no [mm-cpol]")
            if mcpu in V.MM_GFX90A_PLUS:
                rep = mm_viol(V, fn, insts, bbs, reach, mcpu, dict(abi, tg_split=1), tags)
                found |= {(mcpu, r) for r, _ in rep}
                uses = any(i["mnem"].startswith("ds_") or i["mnem"] == "s_barrier" for i in insts)
                stats["tgsplit"] += bool(rep)
                if uses and not any(r == "mm-mode" for r, _ in rep):
                    errs.append(f"{name}: TG_SPLIT set on a kernel with LDS or s_barrier: no [mm-mode]")
            if mcpu.startswith("gfx1"):
                cu = dict(abi, wgp_mode=0)
                rep = mm_viol(V, fn, insts, bbs, reach, mcpu, cu, tags)
                if rep:
                    errs.append(f"{name}: WGP_MODE cleared: check 11 reports {rep[0][1]} (CU mode needs less)")
                stats["wgp"] += 1
                for x in insts:
                    se = x["mnem"] == "global_inv" and "scope:scope_se" in x["ops"].lower()
                    if x["mnem"] == "buffer_gl0_inv" and not (insts.index(x) > 0 and
                                                              insts[insts.index(x) - 1]["mnem"] == "buffer_gl1_inv"):
                        se = True
                    if se:
                        mi, mb = drop(insts, bbs, {id(x)})
                        if not mm_viol(V, fn, mi, mb, reach, mcpu, cu, tags):
                            stats["wgp_inv"] += 1
    missing = sorted(want - found)
    if missing:
        errs.append("no mutation made check 11 report " + ", ".join(f"[{r}] on {t}" for t, r in missing))
    if errs:
        sys.exit("FAIL: check 11 mutations:\n  " + "\n  ".join(errs[:20]))
    print(f"  ok: check 11 reports each of {stats['cache']} cache instructions taken out, {stats['swap']} gfx10/gfx11 "
          f"invalidate pairs swapped and {stats['cpol']} cache-policy bits cleared (except {stats['again']} invalidates "
          f"that run again before any later load); {stats['wait_rep']} of "
          f"{stats['wait']} waits taken out; TG_SPLIT set: {stats['tgsplit']} kernels rejected; WGP_MODE cleared: "
          f"{stats['wgp']} kernels pass, {stats['wgp_inv']} workgroup-scope invalidates no longer needed; rules seen: "
          f"{', '.join(sorted({r for _, r in found}))}")


def text_file_offset(blob):
    shoff = struct.unpack_from("<Q", blob, 0x28)[0]
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", blob, 0x3A)
    hs = [struct.unpack_from("<IIQQQQ", blob, shoff + i * shentsize) for i in range(shnum)]
    so = hs[shstrndx][4]
    for h in hs:
        if blob[so + h[0]: blob.index(b"\0", so + h[0])] == b".text":
            return h[3], h[4]
    sys.exit("FAIL: no .text section")


def run_verify(tools, hsaco, listing):
    p = subprocess.run([sys.executable, "-I", os.path.join(tools, "verify_amd_hsaco.py"), "--listing", listing, hsaco],
                       capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def cmd_patch(tools, hsaco, listing, rule, rx, before_tag=False):
    V = load_v(tools)
    blob = open(hsaco, "rb").read()
    decoded = decode(V, hsaco)
    target = decoded[0][4]
    starts = {fn: insts[0]["addr"] for fn, insts, *_ in decoded}
    sec_addr, sec_off = text_file_offset(blob)
    lines = open(listing, errors="replace").read().split("\n")
    cur = None
    for li, line in enumerate(lines):
        m = LST_HDR_RE.match(line)
        if m:
            cur = m.group(1) if m.group(2) == target else None
            continue
        mi = LST_INST_RE.match(line)
        if not (cur and mi):
            continue
        text = f"{mi.group(2)} {mi.group(3).strip()}".strip()
        if not re.fullmatch(rx, text):
            continue
        if before_tag and not (li + 1 < len(lines) and lines[li + 1].strip().startswith("// mm: ")):
            continue
        words = [int(w, 16) for w in mi.group(5).split()]
        off = int(mi.group(4), 16)
        at = starts[cur] - sec_addr + sec_off + off
        if blob[at:at + 4 * len(words)] != b"".join(w.to_bytes(4, "little") for w in words):
            sys.exit(f"FAIL: {listing}: '{text}' is not at offset 0x{at:x} of {hsaco}")
        bad = blob[:at] + (0xBF800000).to_bytes(4, "little") * len(words) + blob[at + 4 * len(words):]
        open(hsaco + ".bad", "wb").write(bad)
        nl = lines[:li] + [f"{mi.group(1)}s_nop 0 // {off + 4 * j:06X}: BF800000" for j in range(len(words))] + \
            lines[li + 1:]
        open(listing + ".bad", "w").write("\n".join(nl))
        rc, out = run_verify(tools, hsaco + ".bad", listing + ".bad")
        if rc == 0 or f"[{rule}]" not in out:
            sys.exit(f"FAIL: verify_amd_hsaco did not reject {cur}'s '{text}' patched out as [{rule}] (rc={rc}): "
                     f"{out.strip()[-500:]}")
        print(f"  ok: verify_amd_hsaco rejects {os.path.basename(hsaco)} with {cur}'s '{text}' patched out: [{rule}]")
        return
    sys.exit(f"FAIL: {listing}: no instruction matching {rx!r}")


def cmd_patch_kd(tools, hsaco, listing, field, val, rule):
    V = load_v(tools)
    blob = bytearray(open(hsaco, "rb").read())
    _abis, _e = V.parse_elf_kernel_abis(bytes(blob))
    # descriptors: every *.kd symbol; parse_elf_kernel_abis does not return their offsets, so find them by the entry
    shoff = struct.unpack_from("<Q", blob, 0x28)[0]
    shentsize, shnum, _shstrndx = struct.unpack_from("<HHH", blob, 0x3A)
    hs = [struct.unpack_from("<IIQQQQIIQQ", blob, shoff + i * shentsize) for i in range(shnum)]
    n = 0
    for h in hs:
        if h[1] != 11:  # SHT_DYNSYM
            continue
        strh = hs[h[6]]
        for i in range(h[5] // 24):
            st_name, _info, _other, _shndx, st_value, _size = struct.unpack_from("<IBBHQQ", blob, h[4] + i * 24)
            nm = bytes(blob[strh[4] + st_name: blob.index(b"\0", strh[4] + st_name)]).decode()
            if not nm.endswith(".kd"):
                continue
            koff = next(s[4] + st_value - s[3] for s in hs if s[3] <= st_value < s[3] + s[5] and s[1] != 8)
            fo, bit = (koff + 44, 16) if field == "tg_split" else (koff + 48, 29)
            v = struct.unpack_from("<I", blob, fo)[0]
            v = (v | (1 << bit)) if val == "1" else (v & ~(1 << bit))
            struct.pack_into("<I", blob, fo, v)
            n += 1
    open(hsaco + ".kd", "wb").write(bytes(blob))
    rc, out = run_verify(tools, hsaco + ".kd", listing)
    if rule == "pass":
        if rc != 0:
            sys.exit(f"FAIL: {field}={val} in {n} descriptors: verify_amd_hsaco rejects it: {out.strip()[-500:]}")
        print(f"  ok: {os.path.basename(hsaco)} with {field.upper()}={val} in {n} kernel descriptors passes check 11")
        return
    if rc == 0 or f"[{rule}]" not in out:
        sys.exit(f"FAIL: {field}={val}: verify_amd_hsaco did not reject it as [{rule}] (rc={rc}): {out.strip()[-500:]}")
    print(f"  ok: verify_amd_hsaco rejects {os.path.basename(hsaco)} with {field.upper()}={val} in {n} kernel "
          f"descriptors: [{rule}]")


# ---- llc 23.1.5 differential ---------------------------------------------------------------------------------------

ORDS = ["relaxed", "acquire", "release", "acq_rel", "seq_cst"]
LLORD = {"relaxed": "monotonic", "acquire": "acquire", "release": "release", "acq_rel": "acq_rel",
         "seq_cst": "seq_cst"}
CAS_FAIL = {"relaxed": "relaxed", "acquire": "acquire", "release": "relaxed", "acq_rel": "acquire",
            "seq_cst": "seq_cst"}
RMW_OPS = {"add": "add", "sub": "sub", "and": "and", "or": "or", "xor": "xor", "min": "umin", "max": "umax",
           "xchg": "xchg"}


def cases(widths=(32, 64)):
    """[(name, kind, op, ordering, address space, width)]"""
    out = []
    for w in widths:
        for as_ in ("global", "lds"):
            for o in ("relaxed", "acquire", "seq_cst"):
                out.append(("load", "load", o, as_, w))
            for o in ("relaxed", "release", "seq_cst"):
                out.append(("store", "store", o, as_, w))
            for op in RMW_OPS:
                for o in ORDS:
                    out.append(("rmw", op, o, as_, w))
            for o in ORDS:
                out.append(("cas", "cas", o, as_, w))
    for o in ("acquire", "release", "acq_rel", "seq_cst"):
        out.append(("fence", "fence", o, "all", 0))
    for b in ("wg", "wg_all", "sg"):
        out.append(("barrier", b, "acq_rel", "all", 0))
    res = [(f"c{i}_{k}_{op}_{o}_{a}_{w}", k, op, o, a, w) for i, (k, op, o, a, w) in enumerate(out)]
    # wave64 (64-lane subgroups, also on RDNA): the memory model does not depend on the wave size
    w64 = [("load", "load", "acquire", "global", 32), ("store", "store", "release", "global", 32),
           ("rmw", "add", "acq_rel", "global", 32), ("rmw", "add", "acq_rel", "lds", 32),
           ("cas", "cas", "seq_cst", "global", 32), ("fence", "fence", "acq_rel", "all", 0),
           ("barrier", "wg", "acq_rel", "all", 0), ("barrier", "wg_all", "acq_rel", "all", 0)]
    res += [(f"c{len(out) + i}_{k}_{op}_{o}_{a}_{w}_w64", k, op, o, a, w) for i, (k, op, o, a, w) in enumerate(w64)
            if w in widths or w == 0]
    return res


def cmd_llc_gen(work, widths=(32, 64)):
    fsc = ["import std.gpu", ""]
    ll = ['target triple = "amdgcn-amd-amdhsa"', "",
          "declare i32 @llvm.amdgcn.workitem.id.x()", "declare void @llvm.amdgcn.s.barrier()",
          "declare void @llvm.amdgcn.wave.barrier()", ""]
    hdr = len(ll)
    spans = []
    for name, kind, op, o, as_, w in cases(widths):
        spans.append((name, len(ll)))
        t = f"u{w}" if w else "u32"
        lt = f"i{w}" if w else "i32"
        lit = f"1{t}"
        fsc.append("@kernel(workgroup = [64, 1, 1], subgroup_size = 64)" if name.endswith("_w64") else
                   "@kernel(workgroup = [64, 1, 1])")
        fsc.append(f"fn {name}(out: []global u16, inp: []global u16, ga: []global {t}, v: {t}) {{")
        fsc.append(f"    @shared var sh: [64]u16")
        if as_ == "lds":
            fsc.append(f"    @shared var sa: [4]{t}")
        fsc.append("    let i = @local_id_x()")
        fsc.append("    let gp = &sa[0]" if as_ == "lds" else "    let gp = &ga[0]")
        fsc.append("    let a = inp[i]")
        fsc.append("    out[i] = a + 1u16")
        fsc.append("    sh[i] = a + (v as u16)")
        p = "gp"
        g = f"@sa_{name}" if as_ == "lds" else "%ga"
        sco = 'syncscope("agent")' if as_ == "global" else 'syncscope("workgroup")'
        asn = 1 if as_ == "global" else 3
        if as_ == "lds":
            ll.append(f"@sa_{name} = internal addrspace(3) global [4 x {lt}] poison, align 8")
        ll.append(f"@sh_{name} = internal addrspace(3) global [64 x i16] poison, align 2")
        ll.append(f"define amdgpu_kernel void @{name}(ptr addrspace(1) %out, ptr addrspace(1) %inp, "
                  f"ptr addrspace(1) %ga, {lt} %v){' #0' if name.endswith('_w64') else ''} {{")
        ll += ["  %i = call i32 @llvm.amdgcn.workitem.id.x()",
               "  %pa = getelementptr i16, ptr addrspace(1) %inp, i32 %i",
               "  %a = load i16, ptr addrspace(1) %pa, align 2",
               "  %a1 = add i16 %a, 1",
               "  %po = getelementptr i16, ptr addrspace(1) %out, i32 %i",
               "  store i16 %a1, ptr addrspace(1) %po, align 2",
               f"  %ps = getelementptr [64 x i16], ptr addrspace(3) @sh_{name}, i32 0, i32 %i",
               f"  %v16 = trunc {lt} %v to i16", "  %av = add i16 %a, %v16",
               "  store i16 %av, ptr addrspace(3) %ps, align 2"]
        md = ", !amdgpu.no.fine.grained.memory !0, !amdgpu.no.remote.memory !0" if as_ == "global" else ""
        al = w // 8 if w else 4
        if kind == "load":
            fsc.append(f"    let r = @atomic_load({p}, {o})")
            ll.append(f"  %r = load atomic {lt}, ptr addrspace({asn}) {g} {sco} {LLORD[o]}, align {al}")
        elif kind == "store":
            fsc.append(f"    @atomic_store({p}, v, {o})")
            fsc.append(f"    let r = 0{t}")
            ll.append(f"  store atomic {lt} %v, ptr addrspace({asn}) {g} {sco} {LLORD[o]}, align {al}")
            ll.append(f"  %r = add {lt} 0, 0")
        elif kind == "rmw":
            fn = "xchg" if op == "xchg" else f"fetch_{op}"
            fsc.append(f"    let r = @atomic_{fn}({p}, v, {o})")
            ll.append(f"  %r = atomicrmw {RMW_OPS[op]} ptr addrspace({asn}) {g}, {lt} %v {sco} {LLORD[o]}, align {al}{md}")
        elif kind == "cas":
            fsc.append(f"    let r = @atomic_cas_val({p}, v, v + {lit}, {o}, {CAS_FAIL[o]})")
            ll.append(f"  %v1 = add {lt} %v, 1")
            ll.append(f"  %pr = cmpxchg ptr addrspace({asn}) {g}, {lt} %v, {lt} %v1 {sco} {LLORD[o]} "
                      f"{LLORD[CAS_FAIL[o]]}, align {al}{md}")
            ll.append(f"  %r = extractvalue {{ {lt}, i1 }} %pr, 0")
        elif kind == "fence":
            fsc.append(f"    @atomic_fence({o})")
            fsc.append(f"    let r = 0{t}")
            ll.append(f'  fence syncscope("agent") {LLORD[o]}')
            ll.append(f"  %r = add {lt} 0, 0")
        else:
            if op == "wg":
                fsc.append("    @barrier_workgroup()")
                ll += ['  fence syncscope("workgroup") release, !mmra !1', "  call void @llvm.amdgcn.s.barrier()",
                       '  fence syncscope("workgroup") acquire, !mmra !1']
            elif op == "wg_all":
                fsc.append("    @barrier_workgroup_all()")
                ll += ['  fence syncscope("workgroup") release', "  call void @llvm.amdgcn.s.barrier()",
                       '  fence syncscope("workgroup") acquire']
            else:
                fsc.append("    @barrier_subgroup()")
                ll += ['  fence syncscope("wavefront") release', "  call void @llvm.amdgcn.wave.barrier()",
                       '  fence syncscope("wavefront") acquire']
            fsc.append(f"    let r = 0{t}")
            ll.append(f"  %r = add {lt} 0, 0")
        fsc += ["    let b = inp[i + 64u32]",
                "    let c = sh[(i + 1u32) & 63u32]",
                f"    out[i + 64u32] = a + b + c + ((r ^ (r >> 32u64)) as u16)" if w == 64 else
                f"    out[i + 64u32] = a + b + c + (r as u16)",
                "}", ""]
        ll += ["  %i64 = add i32 %i, 64",
               "  %pb = getelementptr i16, ptr addrspace(1) %inp, i32 %i64",
               "  %b = load i16, ptr addrspace(1) %pb, align 2",
               "  %i1 = add i32 %i, 1", "  %im = and i32 %i1, 63",
               f"  %pc = getelementptr [64 x i16], ptr addrspace(3) @sh_{name}, i32 0, i32 %im",
               "  %c = load i16, ptr addrspace(3) %pc, align 2",
               "  %rh = lshr i64 %r, 32" if w == 64 else "  %rh = add i32 0, 0",
               "  %rx = xor i64 %r, %rh" if w == 64 else "  %rx = add i32 %r, 0",
               f"  %r16 = trunc {lt} %rx to i16",
               "  %s1 = add i16 %a, %b", "  %s2 = add i16 %s1, %c", "  %s3 = add i16 %s2, %r16",
               "  %po2 = getelementptr i16, ptr addrspace(1) %out, i32 %i64",
               "  store i16 %s3, ptr addrspace(1) %po2, align 2",
               "  ret void", "}", ""]
    fsc.append("fn main() -> i64 { return 0 }")
    spans.append(("", len(ll)))
    ll += ['attributes #0 = { "target-features"="+wavefrontsize64" }', "",
           "!0 = !{}", '!1 = !{!"amdgpu-synchronize-as", !"local"}', ""]
    open(os.path.join(work, "mm.fsc"), "w").write("\n".join(fsc) + "\n")
    # wave64 kernels in a code object of their own (llc's wave32 code has VOPD, which has no wave64 decoding)
    for fname, want in (("mm.ll", False), ("mm64.ll", True)):
        body = []
        for (name, a), (_n, b) in zip(spans, spans[1:]):
            if name.endswith("_w64") == want:
                body += ll[a:b]
        open(os.path.join(work, fname), "w").write("\n".join(ll[:hdr] + body + ll[spans[-1][1]:]))
    print(f"  ok: {len(cases(widths))} cases written to {work}/mm.fsc, mm.ll and mm64.ll")


NARROW = ("short", "byte", "_u16", "_b16", "_i16", "_u8", "_b8", "_i8", "ushort", "sshort", "ubyte", "sbyte",
          "d16")
CPOL_TOKS = ("glc", "slc", "dlc", "sc0", "sc1", "nt")


def wide_access(V, ins):
    return V.mm_is_access(ins) and not any(s in ins["mnem"] for s in NARROW)


def signature(V, insts, mcpu, kind, op):
    """The memory-model view of one case's code (straight-line kernels)."""
    gen = V.mm_gen(mcpu)
    st = frozenset()
    states = []
    for ins in insts:
        states.append(st)
        st = V.mm_step(st, ins, mcpu, gen)
    acc = [k for k, ins in enumerate(insts) if V.mm_is_access(ins) and not ins["mnem"].startswith("scratch_")]
    if any(ins["mnem"].startswith("s_cbranch") or ins["mnem"] == "s_branch" for ins in insts):
        return ("branches",)
    if kind in ("load", "store", "rmw", "cas"):
        w = [k for k in acc if wide_access(V, insts[k])]
        if len(w) != 1:
            return ("focus?", tuple(insts[k]["mnem"] for k in w))
        f0 = f1 = w[0]
    elif kind == "barrier" and op != "sg":
        b = [k for k, ins in enumerate(insts) if ins["mnem"] in ("s_barrier", "s_barrier_signal")]
        if len(b) != 1:
            return ("barrier?", len(b))
        f0 = f1 = b[0]
        if insts[f0]["mnem"] == "s_barrier_signal":
            f1 = f0 + 1
    else:
        if len(acc) < 4:
            return ("accesses?", len(acc))
        f0 = f1 = None
    if f0 is not None:
        lo = max([k for k in acc if k < f0], default=-1)
        hi = min([k for k in acc if k > f1], default=len(insts))
    else:
        lo, hi = acc[2], acc[3]

    def items(a, b):
        out = []
        for k in range(a, b):
            ins = insts[k]
            if ins["mnem"] in V.MM_CACHE_MNEMONICS:
                toks = sorted(t for t in V.mm_tokens(ins) if t in CPOL_TOKS or t.startswith("scope:"))
                out.append(" ".join([ins["mnem"]] + toks))
            else:
                done = V.mm_waited(ins, gen)
                eff = set()
                for c, cls in V.MM_COUNTERS[gen].items():
                    if cls <= done and states[k] & (cls - {"SMEM"}):
                        eff.add(c)
                if eff:
                    if out and isinstance(out[-1], frozenset):
                        out[-1] = out[-1] | eff
                    else:
                        out.append(frozenset(eff))
        return tuple(sorted(x) if isinstance(x, frozenset) else x for x in out)

    def outst(k):
        return tuple(sorted(states[k] - {"SMEM", "DIRTY"})) if k < len(insts) else ("end",)

    if f0 is None:
        return ("fence", items(lo + 1, hi), outst(hi))
    foc = insts[f0]
    toks = tuple(sorted(t for t in V.mm_tokens(foc) if t in CPOL_TOKS or t.startswith(("scope:", "th:"))))
    return (foc["mnem"], toks, items(lo + 1, f0), outst(f0), items(f1 + 1, hi), outst(hi))


def fmt_items(it):
    return "; ".join(("wait " + "+".join(x)) if isinstance(x, list) else x for x in it) or "-"


def fmt_sig(s):
    if len(s) == 3 and s[0] == "fence":
        return f"[{fmt_items(s[1])}] next-access-outstanding={','.join(s[2]) or '-'}"
    if len(s) != 6:
        return repr(s)
    return (f"{s[0]} {' '.join(s[1])} | pre [{fmt_items(s[2])}] at-op={','.join(s[3]) or '-'} | post "
            f"[{fmt_items(s[4])}] next={','.join(s[5]) or '-'}")


def cmd_llc_diff(tools, work, targets):
    V = load_v(tools)
    widths = tuple(int(x) for x in os.environ.get("G8_WIDTHS", "32,64").split(","))
    cs = {name: (kind, op, o, as_, w) for name, kind, op, o, as_, w in cases(widths)}
    table = {}
    disagree = []
    for t in targets:
        d = os.path.join(work, t)
        theirs = {}
        for src in ("mm", "mm64"):
            obj, hs = os.path.join(d, f"llc_{src}.o"), os.path.join(d, f"llc_{src}.hsaco")
            p = subprocess.run(["llc", "-O2", "-mtriple=amdgcn-amd-amdhsa", f"-mcpu={t}",
                                "-amdgpu-atomic-optimizer-strategy=None", "-filetype=obj", "-o", obj,
                                os.path.join(work, f"{src}.ll")], capture_output=True, text=True)
            if p.returncode:
                sys.exit(f"FAIL: llc {t}: {p.stderr[-800:]}")
            subprocess.run(["ld.lld", "-shared", obj, "-o", hs], check=True)
            theirs.update({fn: insts for fn, insts, *_ in decode(V, hs)})
        mine = [f for f in os.listdir(d) if f.endswith(".hsaco") and not f.startswith("llc_")]
        if len(mine) != 1:
            sys.exit(f"FAIL: {d}: expected one ficshc code object, found {mine}")
        ours = {fn: insts for fn, insts, *_ in decode(V, os.path.join(d, mine[0]))}
        for name, (kind, op, o, as_, w) in cs.items():
            so = signature(V, ours[name], t, kind, op)
            sl = signature(V, theirs[name], t, kind, op)
            grp = f"{kind} {as_}" + (f" {w}" if w else "") if kind != "barrier" else f"barrier {op}"
            if kind == "rmw":
                grp = f"rmw {as_} {w}"
            if name.endswith("_w64"):
                grp = "wave64 (8 cases)"
            row = table.setdefault(grp, {})
            row.setdefault(t, [0, 0])
            row[t][0] += 1
            if so != sl:
                row[t][1] += 1
                disagree.append(f"{t} {name}:\n      ficshc {fmt_sig(so)}\n      llc    {fmt_sig(sl)}")
    hdr = "| case group | " + " | ".join(targets) + " |"
    print(hdr)
    print("|" + "---|" * (len(targets) + 1))
    for grp, row in table.items():
        print(f"| {grp} | " + " | ".join(f"{row[t][0] - row[t][1]}/{row[t][0]}" for t in targets) + " |")
    total = sum(r[t][0] for r in table.values() for t in targets)
    print(f"  {total} (case, target) pairs, {len(disagree)} disagreements")
    for x in disagree:
        print("  DIFF " + x)
    if disagree:
        sys.exit(f"FAIL: check 11's model and llc 23.1.x disagree on {len(disagree)} (case, target) pairs")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "retag":
        cmd_retag(*sys.argv[2:7])
    elif cmd == "mutate":
        cmd_mutate(sys.argv[2], sys.argv[3], sys.argv[4:])
    elif cmd == "patch":
        cmd_patch(*sys.argv[2:7])
    elif cmd == "patch-before-tag":
        cmd_patch(*sys.argv[2:7], before_tag=True)
    elif cmd == "patch-kd":
        cmd_patch_kd(*sys.argv[2:8])
    elif cmd == "llc-gen":
        cmd_llc_gen(sys.argv[2], tuple(int(x) for x in os.environ.get("G8_WIDTHS", "32,64").split(",")))
    elif cmd == "llc-diff":
        cmd_llc_diff(sys.argv[2], sys.argv[3], sys.argv[4:])
    else:
        sys.exit(f"unknown command {cmd}")
