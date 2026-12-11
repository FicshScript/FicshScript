# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""K14: kernels, inputs and the exact reference for tests/gpu/test_k14_amd_atomics64.sh.

Four kernels apply every 64-bit atomic read-modify-write (add, sub, unsigned and signed min/max, and, or, xor,
exchange) to global memory (gret, gnoret) and to @shared memory (lret, lnoret), keeping the returned values (ret) or
dropping them (noret). Each runs on 2 workgroups of 64 lanes in three sections:

  C  contended: all 128 lanes on one global word (add/sub/min/max/exchange), or the 64 lanes of a workgroup (and, or,
     xor and every @shared word). The returned values must form one sequential order of the operations (checked
     below); the final word must be the fold of every operand.
  P  per lane: each lane on its own word with its own operand; it must return the word's initial value.
  Q  per lane with a uniform (scalar) operand derived from a kernel parameter.

Operands and initial values cross the sign bit and the 32-bit boundary, so 32-bit truncation or a signedness mix-up
changes the result.
"""

import struct

M64 = (1 << 64) - 1
NL = 128                      # lanes: 2 workgroups x 64
UOPS = ["add", "sub", "umin", "umax", "and", "or", "xor", "xchg"]
SOPS = ["smin", "smax"]
BITWISE = ("and", "or", "xor")
FN = {"add": "@atomic_fetch_add", "sub": "@atomic_fetch_sub", "umin": "@atomic_fetch_min",
      "umax": "@atomic_fetch_max", "and": "@atomic_fetch_and", "or": "@atomic_fetch_or",
      "xor": "@atomic_fetch_xor", "xchg": "@atomic_xchg", "smin": "@atomic_fetch_min", "smax": "@atomic_fetch_max"}
ORDS = ["relaxed", "acquire", "release", "acq_rel", "seq_cst"]
EDGE = [0x7FFFFFFFFFFFFFFF, 0x8000000000000000, 0xFFFFFFFFFFFFFFFF, 0, 1, 0xFFFFFFFF, 0x100000000, 0x80000000,
        0xFFFFFFFF80000000, 0x7FFFFFFF, 0xFFFFFFFF7FFFFFFF, 0x1FFFFFFFF]
CINIT = {"add": 0x7FFFFFFFFFFFF000, "sub": 0x0000000100000010, "umin": 0x0000000080000000,
         "umax": 0x000000007FFFFFFF, "and": M64, "or": 0, "xor": 0x5555555555555555, "xchg": 0xDEADBEEFCAFEF00D,
         "smin": 0x0000000080000000, "smax": 0x000000007FFFFFFF}
QX = [0x8000000000000001, 0x00000000FFFFFFFF, 0xFFFFFFFF00000000, 0x7FFFFFFF00000000,
      0xF0F0F0F00F0F0F0F, 0x0000000180000000, 0xFFFFFFFFFFFFFFFF, 0x123456789ABCDEF0]
QY = [-0x7FFFFFFF00000000, 0x100000000]
N_PARAM = 0x0123456789ABCDEF
NI_PARAM = -0x00000000FFFFFFFF  # as a signed kernel parameter

# Layout (indices into the u64 / i64 buffers; i = global lane id, k = op index):
#   m  (global words, also the @shared init image and output): C 2k (+ workgroup for and/or/xor and every @shared
#      word), P 16 + k*128 + i, Q 16 + (8 + k)*128 + i                                          -> 2064 words
#   mi (signed words): C 2k (+ workgroup for @shared), P 4 + k*128 + i, Q 4 + (2 + k)*128 + i   -> 516 words
#   r  (returned u64): C k*128 + i, P (8 + k)*128 + i, Q (16 + k)*128 + i                        -> 3072
#   ri (returned i64): C k*128 + i, P (2 + k)*128 + i, Q (4 + k)*128 + i                         -> 768
#   src: C k*128 + i, P (8 + k)*128 + i -> 2048; srci: C k*128 + i, P (2 + k)*128 + i -> 512
NM, NMI, NR, NRI, NSRC, NSRCI = 16 + 16 * NL, 4 + 4 * NL, 24 * NL, 6 * NL, 16 * NL, 4 * NL


def to_s64(u):
    u &= M64
    return u - (1 << 64) if u >> 63 else u


def apply(op, old, v):
    old &= M64
    v &= M64
    if op == "add": return (old + v) & M64
    if op == "sub": return (old - v) & M64
    if op == "umin": return min(old, v)
    if op == "umax": return max(old, v)
    if op == "smin": return min(old, v, key=to_s64)
    if op == "smax": return max(old, v, key=to_s64)
    if op == "and": return old & v
    if op == "or": return old | v
    if op == "xor": return old ^ v
    if op == "xchg": return v
    raise ValueError(op)


def bit_of(lane):  # a permutation of 0..63: the 64 lanes of a workgroup own distinct bits (31, 32 and 63 among them)
    return (lane * 37 + 11) % 64


def c_operand(op, i):
    l = i % 64
    if op == "add": return (0xFFFFFFFF + i * 0x100000001 + 1) & M64
    if op == "sub": return (0x80000001 + i * 0x100000003) & M64
    if op in ("umin", "umax", "smin", "smax"):
        j = ["umin", "umax", "smin", "smax"].index(op)
        return EDGE[(i + j) % 12] ^ ((i // 12) << 4)
    if op == "and": return M64 ^ (1 << bit_of(l))
    if op in ("or", "xor"): return 1 << bit_of(l)
    if op == "xchg": return (((i + 1) * 0x0101010101010101) ^ 0x8000000080000000) & M64
    raise ValueError(op)


def p_operand(k, i):
    return EDGE[(i * 5 + 3 + k) % 12] ^ ((i & 63) << 8)


def p_init(s, i):
    return (EDGE[(i * 7 + s) % 12] ^ (i << 20) ^ (s << 44)) & M64


def q_operand_u(k):
    return N_PARAM ^ QX[k]


def q_operand_s(k):
    return (NI_PARAM + QY[k]) & M64


def inputs():
    """src, srci, m0, mi0 (lists of unsigned 64-bit values)."""
    src = [0] * NSRC
    srci = [0] * NSRCI
    m0 = [0] * NM
    mi0 = [0] * NMI
    for k, op in enumerate(UOPS):
        m0[2 * k] = m0[2 * k + 1] = CINIT[op]
        for i in range(NL):
            src[k * NL + i] = c_operand(op, i)
            src[(8 + k) * NL + i] = p_operand(k, i)
    for k, op in enumerate(SOPS):
        mi0[2 * k] = mi0[2 * k + 1] = CINIT[op]
        for i in range(NL):
            srci[k * NL + i] = c_operand(op, i)
            srci[(2 + k) * NL + i] = p_operand(8 + k, i)
    for s in range(16):
        for i in range(NL):
            m0[16 + s * NL + i] = p_init(s, i)
    for s in range(4):
        for i in range(NL):
            mi0[4 + s * NL + i] = p_init(16 + s, i)
    return src, srci, m0, mi0


def _ret(store, lhs, call):
    return f"    {lhs} = {call}" if store else f"    let _ = {call}"


def kernels():
    out = []
    for ret in (True, False):
        name = "gret" if ret else "gnoret"
        b = [f"@kernel(workgroup = [64, 1, 1])",
             f"fn {name}(m: []global u64, mi: []global i64, r: []global u64, ri: []global i64, "
             f"src: []const global u64, srci: []const global i64, n: u64, ni: i64) {{",
             "    let i = @global_id_x()",
             "    let w = @workgroup_id_x()"]
        for k, op in enumerate(UOPS):
            slot = f"{2 * k}u32 + w" if op in BITWISE else f"{2 * k}"
            b.append(_ret(ret, f"r[{k * NL}u32 + i]", f"{FN[op]}(&m[{slot}], src[{k * NL}u32 + i], {ORDS[k % 5]})"))
        for k, op in enumerate(SOPS):
            b.append(_ret(ret, f"ri[{k * NL}u32 + i]", f"{FN[op]}(&mi[{2 * k}], srci[{k * NL}u32 + i], {ORDS[(k + 3) % 5]})"))
        for k, op in enumerate(UOPS):
            b.append(_ret(ret, f"r[{(8 + k) * NL}u32 + i]",
                          f"{FN[op]}(&m[{16 + k * NL}u32 + i], src[{(8 + k) * NL}u32 + i], {ORDS[(k + 1) % 5]})"))
            b.append(_ret(ret, f"r[{(16 + k) * NL}u32 + i]",
                          f"{FN[op]}(&m[{16 + (8 + k) * NL}u32 + i], n ^ {QX[k]:#x}u64, {ORDS[(k + 2) % 5]})"))
        for k, op in enumerate(SOPS):
            b.append(_ret(ret, f"ri[{(2 + k) * NL}u32 + i]",
                          f"{FN[op]}(&mi[{4 + k * NL}u32 + i], srci[{(2 + k) * NL}u32 + i], relaxed)"))
            qy = f"ni + {QY[k]}i64" if QY[k] >= 0 else f"ni - {-QY[k]}i64"
            b.append(_ret(ret, f"ri[{(4 + k) * NL}u32 + i]",
                          f"{FN[op]}(&mi[{4 + (2 + k) * NL}u32 + i], {qy}, seq_cst)"))
        b.append("}")
        out.append("\n".join(b))
    for ret in (True, False):
        name = "lret" if ret else "lnoret"
        b = [f"@kernel(workgroup = [64, 1, 1])",
             f"fn {name}(fin: []global u64, fini: []global i64, r: []global u64, ri: []global i64, "
             f"src: []const global u64, srci: []const global i64, init: []const global u64, "
             f"initi: []const global i64, n: u64, ni: i64) {{",
             "    @shared var a: [8]u64",
             "    @shared var ai: [2]i64",
             "    @shared var p: [1024]u64",
             "    @shared var pi: [256]i64",
             "    let i = @global_id_x()",
             "    let lx = @local_id_x()",
             "    let w = @workgroup_id_x()",
             "    if lx < 8u32 { a[lx] = init[2u32 * lx + w] }",
             "    if lx < 2u32 { ai[lx] = initi[2u32 * lx + w] }"]
        for s in range(16):
            b.append(f"    p[{s * 64}u32 + lx] = init[{16 + s * NL}u32 + i]")
        for s in range(4):
            b.append(f"    pi[{s * 64}u32 + lx] = initi[{4 + s * NL}u32 + i]")
        b.append("    @barrier_workgroup()")
        for k, op in enumerate(UOPS):
            b.append(_ret(ret, f"r[{k * NL}u32 + i]", f"{FN[op]}(&a[{k}], src[{k * NL}u32 + i], {ORDS[k % 5]})"))
        for k, op in enumerate(SOPS):
            b.append(_ret(ret, f"ri[{k * NL}u32 + i]", f"{FN[op]}(&ai[{k}], srci[{k * NL}u32 + i], {ORDS[(k + 3) % 5]})"))
        for k, op in enumerate(UOPS):
            b.append(_ret(ret, f"r[{(8 + k) * NL}u32 + i]",
                          f"{FN[op]}(&p[{k * 64}u32 + lx], src[{(8 + k) * NL}u32 + i], {ORDS[(k + 1) % 5]})"))
            b.append(_ret(ret, f"r[{(16 + k) * NL}u32 + i]",
                          f"{FN[op]}(&p[{(8 + k) * 64}u32 + lx], n ^ {QX[k]:#x}u64, {ORDS[(k + 2) % 5]})"))
        for k, op in enumerate(SOPS):
            b.append(_ret(ret, f"ri[{(2 + k) * NL}u32 + i]",
                          f"{FN[op]}(&pi[{k * 64}u32 + lx], srci[{(2 + k) * NL}u32 + i], relaxed)"))
            qy = f"ni + {QY[k]}i64" if QY[k] >= 0 else f"ni - {-QY[k]}i64"
            b.append(_ret(ret, f"ri[{(4 + k) * NL}u32 + i]",
                          f"{FN[op]}(&pi[{(2 + k) * 64}u32 + lx], {qy}, seq_cst)"))
        b.append("    @barrier_workgroup()")
        b.append("    if lx < 8u32 { fin[2u32 * lx + w] = a[lx] }")
        b.append("    if lx < 2u32 { fini[2u32 * lx + w] = ai[lx] }")
        for s in range(16):
            b.append(f"    fin[{16 + s * NL}u32 + i] = p[{s * 64}u32 + lx]")
        for s in range(4):
            b.append(f"    fini[{4 + s * NL}u32 + i] = pi[{s * 64}u32 + lx]")
        b.append("}")
        out.append("\n".join(b))
    return "\n\n".join(out) + "\n"


# Live host program: reads src, srci, m0, mi0 from stdin (little-endian u64), runs the 4 kernels, prints every output
# buffer as "K <kernel>" followed by one hex value per line (m/fin, mi/fini, r, ri).
HOST = f"""
fn read_all(buf: *u8, len: i64) -> bool {{
    var off: i64 = 0
    while off < len {{
        let got = os_read(OS_STDIN, &buf[off], len - off)
        if got <= 0 {{ return false }}
        off += got
    }}
    return true
}}

fn dump(name: *const u8, a: []u64, b: []u64, c: []u64, d: []u64) {{
    io_print("K "); io_println(name)
    for k in 0..a.len {{ io_print_hex(a[k]); io_println("") }}
    for k in 0..b.len {{ io_print_hex(b[k]); io_println("") }}
    for k in 0..c.len {{ io_print_hex(c[k]); io_println("") }}
    for k in 0..d.len {{ io_print_hex(d[k]); io_println("") }}
}}

fn main() -> i64 {{
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) {{ io_eprintln("SKIP: no GPU device"); return 77 }}
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    let cfg = GpuLaunchCfg {{
        grid: Dim3 {{ x: 2u32, y: 1u32, z: 1u32 }},
        workgroup: Dim3 {{ x: 64u32, y: 1u32, z: 1u32 }},
        shared_bytes: 0u32,
    }}
    let nin = {NSRC + NSRCI + NM + NMI}
    let pin = heap_alloc(nin * 8); defer heap_free(pin)
    if !read_all(pin as *u8, nin * 8) {{ io_eprintln("short input"); return 2 }}
    let hin = (pin as *u64)[0..nin]
    let hsrc = hin[0..{NSRC}]
    let hsrci = hin[{NSRC}..{NSRC + NSRCI}]
    let hm0 = hin[{NSRC + NSRCI}..{NSRC + NSRCI + NM}]
    let hmi0 = hin[{NSRC + NSRCI + NM}..{NSRC + NSRCI + NM + NMI}]
    let pm = heap_alloc({NM} * 8); defer heap_free(pm)
    let pmi = heap_alloc({NMI} * 8); defer heap_free(pmi)
    let pr = heap_alloc({NR} * 8); defer heap_free(pr)
    let pri = heap_alloc({NRI} * 8); defer heap_free(pri)
    let hm = (pm as *u64)[0..{NM}]
    let hmi = (pmi as *u64)[0..{NMI}]
    let hr = (pr as *u64)[0..{NR}]
    let hri = (pri as *u64)[0..{NRI}]
    var dsrc = gpu_alloc[u64](&dev, {NSRC}); defer gpu_free(&dev, &dsrc)
    var dsrci = gpu_alloc[i64](&dev, {NSRCI}); defer gpu_free(&dev, &dsrci)
    var dinit = gpu_alloc[u64](&dev, {NM}); defer gpu_free(&dev, &dinit)
    var dinitI = gpu_alloc[i64](&dev, {NMI}); defer gpu_free(&dev, &dinitI)
    var dm = gpu_alloc[u64](&dev, {NM}); defer gpu_free(&dev, &dm)
    var dmi = gpu_alloc[i64](&dev, {NMI}); defer gpu_free(&dev, &dmi)
    var dr = gpu_alloc[u64](&dev, {NR}); defer gpu_free(&dev, &dr)
    var dri = gpu_alloc[i64](&dev, {NRI}); defer gpu_free(&dev, &dri)
    if gpu_upload(&q, &dsrc, hsrc) != GPU_OK {{ return 2 }}
    if gpu_upload(&q, &dsrci, (hsrci.ptr as *i64)[0..{NSRCI}]) != GPU_OK {{ return 2 }}
    if gpu_upload(&q, &dinit, hm0) != GPU_OK {{ return 2 }}
    if gpu_upload(&q, &dinitI, (hmi0.ptr as *i64)[0..{NMI}]) != GPU_OK {{ return 2 }}
    let n = {N_PARAM:#x}u64
    let ni = 0i64 - {-NI_PARAM}i64
    for kern in 0..4 {{
        for k in 0..{NM} {{ hm[k] = hm0[k] }}
        for k in 0..{NMI} {{ hmi[k] = hmi0[k] }}
        if kern >= 2 {{
            for k in 0..{NM} {{ hm[k] = 0xEEEEEEEEEEEEEEEEu64 }}
            for k in 0..{NMI} {{ hmi[k] = 0xEEEEEEEEEEEEEEEEu64 }}
        }}
        for k in 0..{NR} {{ hr[k] = 0xEEEEEEEEEEEEEEEEu64 }}
        for k in 0..{NRI} {{ hri[k] = 0xEEEEEEEEEEEEEEEEu64 }}
        if gpu_upload(&q, &dm, hm) != GPU_OK {{ return 2 }}
        if gpu_upload(&q, &dmi, (pmi as *i64)[0..{NMI}]) != GPU_OK {{ return 2 }}
        if gpu_upload(&q, &dr, hr) != GPU_OK {{ return 2 }}
        if gpu_upload(&q, &dri, (pri as *i64)[0..{NRI}]) != GPU_OK {{ return 2 }}
        var rc: i64 = 0
        if kern == 0 {{
            rc = @gpu_launch(&q, cfg, gret, gpu_slice(&dm), gpu_slice(&dmi), gpu_slice(&dr), gpu_slice(&dri),
                             gpu_slice(&dsrc), gpu_slice(&dsrci), n, ni)
        }} else if kern == 1 {{
            rc = @gpu_launch(&q, cfg, gnoret, gpu_slice(&dm), gpu_slice(&dmi), gpu_slice(&dr), gpu_slice(&dri),
                             gpu_slice(&dsrc), gpu_slice(&dsrci), n, ni)
        }} else if kern == 2 {{
            rc = @gpu_launch(&q, cfg, lret, gpu_slice(&dm), gpu_slice(&dmi), gpu_slice(&dr), gpu_slice(&dri),
                             gpu_slice(&dsrc), gpu_slice(&dsrci), gpu_slice(&dinit), gpu_slice(&dinitI), n, ni)
        }} else {{
            rc = @gpu_launch(&q, cfg, lnoret, gpu_slice(&dm), gpu_slice(&dmi), gpu_slice(&dr), gpu_slice(&dri),
                             gpu_slice(&dsrc), gpu_slice(&dsrci), gpu_slice(&dinit), gpu_slice(&dinitI), n, ni)
        }}
        if rc != GPU_OK {{ io_eprint("launch rc="); io_print_i64(rc); io_println(""); return 3 }}
        if gpu_download(&q, hm, &dm) != GPU_OK {{ return 4 }}
        if gpu_download(&q, (pmi as *i64)[0..{NMI}], &dmi) != GPU_OK {{ return 4 }}
        if gpu_download(&q, hr, &dr) != GPU_OK {{ return 4 }}
        if gpu_download(&q, (pri as *i64)[0..{NRI}], &dri) != GPU_OK {{ return 4 }}
        if kern == 0 {{ dump("gret", hm, hmi, hr, hri) }}
        else if kern == 1 {{ dump("gnoret", hm, hmi, hr, hri) }}
        else if kern == 2 {{ dump("lret", hm, hmi, hr, hri) }}
        else {{ dump("lnoret", hm, hmi, hr, hri) }}
    }}
    return 0
}}
"""


def program():
    return "import std.io\nimport std.os\nimport std.mem\nimport std.gpu\n\n" + kernels() + HOST


def input_bytes():
    src, srci, m0, mi0 = inputs()
    vals = src + srci + m0 + mi0
    return struct.pack(f"<{len(vals)}Q", *vals)


def _linearize(tag, op, x0, lanes, ops, rets, final):
    """The returned values of the lanes in `lanes` must be one sequential order of their operations from x0 to
    final. At each step take a lane that returned the current value (one whose operation leaves the value unchanged
    first; otherwise exactly one may change it)."""
    by_ret = {}
    for l in lanes:
        by_ret.setdefault(rets[l], []).append(l)
    cur, left = x0, set(lanes)
    while left:
        cands = [l for l in by_ret.get(cur, []) if l in left]
        assert cands, (f"{tag}: no lane returned {cur:#x} ({len(left)} of {len(lanes)} operations left); "
                       f"not one sequential order")
        same = [l for l in cands if apply(op, cur, ops[l]) == cur]
        if same:
            l = same[0]
        else:
            assert len(cands) == 1, f"{tag}: lanes {cands[:4]} all returned {cur:#x}; not one sequential order"
            l = cands[0]
        cur = apply(op, cur, ops[l])
        left.discard(l)
    assert cur == final, f"{tag}: the returned values end at {cur:#x}, memory holds {final:#x}"


def _fold(op, x0, vals):
    v = x0
    for x in vals:
        v = apply(op, v, x)
    return v


def check(kname, m, mi, r, ri):
    """Check the downloaded buffers of one kernel run (m/mi are fin/fini for the @shared kernels)."""
    src, srci, m0, mi0 = inputs()
    ret = kname.endswith("ret") and not kname.endswith("noret")
    lds = kname.startswith("l")
    groups = []  # (tag, op, x0, lanes, ops, rets, final)
    for k, op in enumerate(UOPS + SOPS):
        signed = op in SOPS
        kk = k - 8 if signed else k
        mem, sv, rv = (mi, srci, ri) if signed else (m, src, r)
        ops = [sv[kk * NL + i] for i in range(NL)]
        rets = [rv[kk * NL + i] for i in range(NL)]
        if lds or op in BITWISE:
            for w in range(2):
                groups.append((f"{kname} C {op} wg{w}", op, CINIT[op], list(range(64 * w, 64 * w + 64)), ops, rets,
                               mem[2 * kk + w]))
        else:
            groups.append((f"{kname} C {op}", op, CINIT[op], list(range(NL)), ops, rets, mem[2 * kk]))
            assert mem[2 * kk + 1] == CINIT[op], f"{kname}: word {2 * kk + 1} changed"
    for tag, op, x0, lanes, ops, rets, final in groups:
        if op == "xchg":
            assert final in {ops[l] for l in lanes}, f"{tag}: final {final:#x} is no lane's operand"
        else:
            want = _fold(op, x0, [ops[l] for l in lanes])
            assert final == want, f"{tag}: final {final:#x}, expected {want:#x}"
        if ret:
            _linearize(tag, op, x0, lanes, ops, rets, final)
    for k, op in enumerate(UOPS + SOPS):
        signed = op in SOPS
        kk = k - 8 if signed else k
        mem, mem0, sv, rv, base, nsec = (mi, mi0, srci, ri, 4, 2) if signed else (m, m0, src, r, 16, 8)
        for sec in ("P", "Q"):
            s = kk if sec == "P" else nsec + kk
            for i in range(NL):
                x0 = mem0[base + s * NL + i]
                if sec == "P":
                    v = sv[(nsec + kk) * NL + i]
                else:
                    v = q_operand_s(kk) if signed else q_operand_u(kk)
                got = mem[base + s * NL + i]
                want = apply(op, x0, v)
                assert got == want, f"{kname} {sec} {op} lane {i}: word {got:#x}, expected {want:#x}"
                if ret:
                    old = rv[((1 if sec == "P" else 2) * nsec + kk) * NL + i]
                    assert old == x0, f"{kname} {sec} {op} lane {i}: returned {old:#x}, expected {x0:#x}"
    if not ret:
        bad = [x for x in r + ri if x != 0xEEEEEEEEEEEEEEEE]
        assert not bad, f"{kname}: wrote a result buffer it does not store to"


def parse_live(text):
    """{kernel: (m, mi, r, ri)} from the host program's stdout."""
    out = {}
    cur = None
    vals = []
    def flush():
        if cur is not None:
            assert len(vals) == NM + NMI + NR + NRI, f"{cur}: {len(vals)} values"
            out[cur] = (vals[:NM], vals[NM:NM + NMI], vals[NM + NMI:NM + NMI + NR], vals[NM + NMI + NR:])
    for line in text.splitlines():
        if line.startswith("K "):
            flush()
            cur, vals = line[2:].strip(), []
        elif line.startswith("0x"):
            vals.append(int(line, 16))
    flush()
    return out
