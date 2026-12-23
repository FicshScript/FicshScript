# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""G5 (K10 on AMD): kernels, inputs, references and code-object readers for tests/gpu/test_g5_amd_kernarg.sh.

Kernels with aggregate parameters that the AMD backend now reads straight from the kernarg segment (no private copy,
so no scratch): g5_saxpy (two slices), g5_sargs (a struct of two slices and an f32), g5_pargs (a struct of two
`*global` pointers and a u32), g5_mixed (a struct with u8/i8/i16/u16/u8/f32/u64/u32x4 fields: sub-dword loads with
shift and sign extension, an 8-byte and a 16-byte load) and g5_loop (a slice length bounding a uniform loop).
g5_copy copies its struct parameter into a local and keeps the private copy (negative control: results only).

Every kernel runs on one workgroup of N = 64 lanes. Inputs: x[i] = i / 4 (f32), y[i] = 1 + i (f32),
u[i] = 7 i + 1 (u32); all f32 results are exact, so they hold with or without contraction to fma.
"""

import struct

N = 64
POSITIVE = ("g5_saxpy", "g5_sargs", "g5_pargs", "g5_mixed", "g5_loop")
ALL_KERNELS = POSITIVE + ("g5_copy",)
M32 = 0xFFFFFFFF

MIXED = {"a": 200, "d": -5, "b": -1234, "c": 54321, "e": 90, "f": 2.75, "g": 0x123456789ABCDEF0,
         "v": (11, 22, 33, 0xFFFFFFFF)}
LOOP_W = 5

KERNELS = """
struct G5Slices {
    dst: []global f32,
    src: []const global f32,
    k: f32,
}

struct G5Ptrs {
    dst: *global u32,
    src: *const global u32,
    n: u32,
}

struct G5Mixed {
    a: u8,
    d: i8,
    b: i16,
    c: u16,
    e: u8,
    f: f32,
    g: u64,
    v: u32x4,
}

@kernel(workgroup = [64, 1, 1])
fn g5_saxpy(y: []global f32, x: []const global f32, a: f32, n: u32) {
    let i = @global_id_x()
    if i < n {
        y[i] = a * x[i] + y[i] // G5_LINE_SAXPY
    }
}

@kernel(workgroup = [64, 1, 1])
fn g5_sargs(s: G5Slices, n: u32) {
    let i = @global_id_x()
    if i < n {
        s.dst[i] = s.src[i] * s.k + 1.0f32 // G5_LINE_SARGS
    }
}

@kernel(workgroup = [64, 1, 1])
fn g5_pargs(p: G5Ptrs) {
    let i = @global_id_x()
    if i < p.n {
        p.dst[i] = p.src[i] * 3u32 + i
    }
}

@kernel(workgroup = [64, 1, 1])
fn g5_mixed(out: []global u32, m: G5Mixed) {
    let i = @global_id_x()
    let b = i * 12u32
    out[b] = (m.a as u32) + i
    out[b + 1u32] = ((m.d as i32) + (i as i32)) as u32
    out[b + 2u32] = ((m.b as i32) - (i as i32)) as u32
    out[b + 3u32] = (m.c as u32) + i
    out[b + 4u32] = (m.e as u32) ^ i
    out[b + 5u32] = ((m.f * 4.0f32) as u32) + i
    out[b + 6u32] = (m.g as u32) + i
    out[b + 7u32] = (m.g >> 32u64) as u32
    out[b + 8u32] = m.v[0] + i
    out[b + 9u32] = m.v[1]
    out[b + 10u32] = m.v[2]
    out[b + 11u32] = m.v[3] ^ i
}

@kernel(workgroup = [64, 1, 1])
fn g5_loop(out: []global u32, w: []const global u32) {
    let i = @global_id_x()
    if (i as i64) < out.len {
        var acc: u32 = 0u32
        var k: i64 = 0
        while k < w.len {
            acc = acc + w[k] * (i + 1u32)
            k += 1
        }
        out[i] = acc
    }
}

@kernel(workgroup = [64, 1, 1])
fn g5_copy(s: G5Slices, n: u32) {
    var t = s
    let i = @global_id_x()
    if i < n {
        t.dst[i] = t.src[i] + t.k
    }
}
"""

HOST_COMMON = """
fn die(msg: *const u8) -> i32 {
    var l: i64 = 0
    while msg[l] != 0u8 { l += 1 }
    let _ = os_write(OS_STDERR, msg, l)
    let _ = os_write(OS_STDERR, "\\n", 1)
    return 1i32
}
"""

# Runs every kernel once and writes the results to stdout (raw little-endian words, in the order of parse_live_output)
HOST_LIVE = """
fn main() -> i32 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return die("gpu_init failed") }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    var hx: [64]f32
    var hy: [64]f32
    var hu: [64]u32
    var hm: [768]u32
    var i: i64 = 0
    while i < 64 {
        hx[i] = (i as f32) * 0.25f32
        hy[i] = 1.0f32 + (i as f32)
        hu[i] = (i as u32) * 7u32 + 1u32
        i += 1
    }
    var bx = gpu_alloc[f32](&dev, 64)
    defer gpu_free(&dev, &bx)
    var by = gpu_alloc[f32](&dev, 64)
    defer gpu_free(&dev, &by)
    var bu = gpu_alloc[u32](&dev, 64)
    defer gpu_free(&dev, &bu)
    var bo = gpu_alloc[u32](&dev, 768)
    defer gpu_free(&dev, &bo)
    if gpu_upload(&q, &bx, hx[0..64]) != GPU_OK { return die("upload x") }
    if gpu_upload(&q, &by, hy[0..64]) != GPU_OK { return die("upload y") }
    if gpu_upload(&q, &bu, hu[0..64]) != GPU_OK { return die("upload u") }

    if @gpu_launch(&q, cfg, g5_saxpy, gpu_slice(&by), gpu_const_slice(&bx), 2.5f32, 64u32) != GPU_OK { return die("launch g5_saxpy") }
    if gpu_download(&q, hy[0..64], &by) != GPU_OK { return die("download g5_saxpy") }
    let _ = os_write(OS_STDOUT, &hy[0] as *const u8, 256)

    let sa = G5Slices { dst: gpu_slice(&by), src: gpu_const_slice(&bx), k: 1.5f32 }
    if @gpu_launch(&q, cfg, g5_sargs, sa, 64u32) != GPU_OK { return die("launch g5_sargs") }
    if gpu_download(&q, hy[0..64], &by) != GPU_OK { return die("download g5_sargs") }
    let _ = os_write(OS_STDOUT, &hy[0] as *const u8, 256)

    let pa = G5Ptrs { dst: gpu_ptr(&bo), src: gpu_const_ptr(&bu), n: 64u32 }
    if @gpu_launch(&q, cfg, g5_pargs, pa) != GPU_OK { return die("launch g5_pargs") }
    if gpu_download(&q, hm[0..768], &bo) != GPU_OK { return die("download g5_pargs") }
    let _ = os_write(OS_STDOUT, &hm[0] as *const u8, 256)

    let mx = G5Mixed {
        a: 200u8, d: -5i8, b: -1234i16, c: 54321u16, e: 90u8, f: 2.75f32, g: 0x123456789ABCDEF0u64,
        v: u32x4(11u32, 22u32, 33u32, 0xFFFFFFFFu32),
    }
    if @gpu_launch(&q, cfg, g5_mixed, gpu_slice(&bo), mx) != GPU_OK { return die("launch g5_mixed") }
    if gpu_download(&q, hm[0..768], &bo) != GPU_OK { return die("download g5_mixed") }
    let _ = os_write(OS_STDOUT, &hm[0] as *const u8, 3072)

    if @gpu_launch(&q, cfg, g5_loop, gpu_slice(&bo)[0..64], gpu_const_slice(&bu)[0..5]) != GPU_OK { return die("launch g5_loop") }
    if gpu_download(&q, hm[0..768], &bo) != GPU_OK { return die("download g5_loop") }
    let _ = os_write(OS_STDOUT, &hm[0] as *const u8, 256)

    let sc = G5Slices { dst: gpu_slice(&by), src: gpu_const_slice(&bx), k: 0.5f32 }
    if @gpu_launch(&q, cfg, g5_copy, sc, 64u32) != GPU_OK { return die("launch g5_copy") }
    if gpu_download(&q, hy[0..64], &by) != GPU_OK { return die("download g5_copy") }
    let _ = os_write(OS_STDOUT, &hy[0] as *const u8, 256)
    return 0i32
}
"""

# g5_saxpy with y one element short of n: lane 63 stores out of bounds (kind 1, idx 63, len 63) and the runtime aborts
HOST_TRAP = """
fn main() -> i32 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return die("gpu_init failed") }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    var bx = gpu_alloc[f32](&dev, 64)
    defer gpu_free(&dev, &bx)
    var by = gpu_alloc[f32](&dev, 64)
    defer gpu_free(&dev, &by)
    let _ = @gpu_launch(&q, cfg, g5_saxpy, gpu_slice(&by)[0..63], gpu_const_slice(&bx), 2.5f32, 64u32)
    let _ = gpu_sync(&q)
    return 0i32
}
"""

PRELUDE = "import std.os\nimport std.gpu\n"


def program(host="none"):
    src = PRELUDE + KERNELS
    if host == "live":
        src += HOST_COMMON + HOST_LIVE
    elif host == "trap":
        src += HOST_COMMON + HOST_TRAP
    else:
        src += "\nfn main() -> i32 { return 0i32 }\n"
    return src


def marker_line(src, marker):
    for n, line in enumerate(src.splitlines(), 1):
        if marker in line:
            return n
    raise AssertionError(f"marker {marker} not in the program")


def f32(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


def inputs():
    x = [f32(i * 0.25) for i in range(N)]
    y = [f32(1.0 + i) for i in range(N)]
    u = [(7 * i + 1) & M32 for i in range(N)]
    return x, y, u


def expected():
    """{kernel: list of result words} (f32 results as bit patterns)."""
    x, y, u = inputs()
    fb = lambda v: struct.unpack("<I", struct.pack("<f", v))[0]
    m = MIXED
    mixed = []
    for i in range(N):
        mixed += [(m["a"] + i) & M32, (m["d"] + i) & M32, (m["b"] - i) & M32, (m["c"] + i) & M32, m["e"] ^ i,
                  (int(m["f"] * 4.0) + i) & M32, ((m["g"] & M32) + i) & M32, m["g"] >> 32, (m["v"][0] + i) & M32,
                  m["v"][1], m["v"][2], m["v"][3] ^ i]
    w = sum(u[:LOOP_W])
    return {
        "g5_saxpy": [fb(f32(2.5 * x[i] + y[i])) for i in range(N)],
        "g5_sargs": [fb(f32(x[i] * 1.5 + 1.0)) for i in range(N)],
        "g5_pargs": [(u[i] * 3 + i) & M32 for i in range(N)],
        "g5_mixed": mixed,
        "g5_loop": [(w * (i + 1)) & M32 for i in range(N)],
        "g5_copy": [fb(f32(x[i] + 0.5)) for i in range(N)],
    }


LIVE_ORDER = (("g5_saxpy", N), ("g5_sargs", N), ("g5_pargs", N), ("g5_mixed", 12 * N), ("g5_loop", N), ("g5_copy", N))


def parse_live_output(data):
    need = sum(n for _k, n in LIVE_ORDER) * 4
    if len(data) != need:
        raise AssertionError(f"live output has {len(data)} bytes, expected {need}")
    out, o = {}, 0
    for k, n in LIVE_ORDER:
        out[k] = list(struct.unpack_from(f"<{n}I", data, o))
        o += 4 * n
    return out


def check(results, tag):
    exp = expected()
    for k, got in results.items():
        want = exp[k]
        if got != want:
            bad = [i for i in range(len(want)) if got[i] != want[i]]
            i = bad[0]
            raise AssertionError(f"{tag} {k}: {len(bad)} wrong words, first [{i}] = {got[i]:#x}, expected {want[i]:#x}")


# --- code-object readers (no LLVM needed) ---

def _elf_sections(data):
    if data[:4] != b"\x7fELF" or data[4] != 2:
        raise AssertionError("not an ELF64 file")
    e_shoff = struct.unpack_from("<Q", data, 0x28)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 0x3A)
    secs = []
    for i in range(e_shnum):
        name, typ, _fl, addr, off, size, link, _info, _al, ent = struct.unpack_from("<IIQQQQIIQQ", data, e_shoff + i * e_shentsize)
        secs.append({"name": name, "type": typ, "addr": addr, "off": off, "size": size, "link": link, "ent": ent})
    return secs


def _cstr(data, off):
    return data[off:data.index(b"\0", off)].decode()


def kernel_descriptors(data):
    """{kernel: (private_segment_fixed_size, kernarg_size, rsrc1, rsrc2)} from the .kd symbols."""
    secs = _elf_sections(data)
    out = {}
    for s in secs:
        if s["type"] != 11:  # SHT_DYNSYM
            continue
        strtab = secs[s["link"]]
        for k in range(0, s["size"], s["ent"] or 24):
            st_name, _i, _o, _shndx, val, size = struct.unpack_from("<IBBHQQ", data, s["off"] + k)
            nm = _cstr(data, strtab["off"] + st_name)
            if not nm.endswith(".kd") or size != 64:
                continue
            sec = next(x for x in secs if x["type"] != 8 and x["addr"] <= val < x["addr"] + x["size"])
            o = sec["off"] + val - sec["addr"]
            _lds, priv, karg = struct.unpack_from("<III", data, o)
            rsrc1, rsrc2 = struct.unpack_from("<II", data, o + 48)
            out[nm[:-3]] = (priv, karg, rsrc1, rsrc2)
    return out


def _mp(b, p):
    t = b[p]
    p += 1
    if t <= 0x7F:
        return t, p
    if t >= 0xE0:
        return t - 0x100, p
    if 0x80 <= t <= 0x8F or t in (0xDE, 0xDF):
        n = t & 15
        if t == 0xDE:
            n, p = struct.unpack_from(">H", b, p)[0], p + 2
        elif t == 0xDF:
            n, p = struct.unpack_from(">I", b, p)[0], p + 4
        d = {}
        for _ in range(n):
            k, p = _mp(b, p)
            v, p = _mp(b, p)
            d[k] = v
        return d, p
    if 0x90 <= t <= 0x9F or t in (0xDC, 0xDD):
        n = t & 15
        if t == 0xDC:
            n, p = struct.unpack_from(">H", b, p)[0], p + 2
        elif t == 0xDD:
            n, p = struct.unpack_from(">I", b, p)[0], p + 4
        a = []
        for _ in range(n):
            v, p = _mp(b, p)
            a.append(v)
        return a, p
    if 0xA0 <= t <= 0xBF or t in (0xD9, 0xDA, 0xDB):
        n = t & 31
        if t == 0xD9:
            n, p = b[p], p + 1
        elif t == 0xDA:
            n, p = struct.unpack_from(">H", b, p)[0], p + 2
        elif t == 0xDB:
            n, p = struct.unpack_from(">I", b, p)[0], p + 4
        return b[p:p + n].decode(), p + n
    fixed = {0xC0: None, 0xC2: False, 0xC3: True}
    if t in fixed:
        return fixed[t], p
    ints = {0xCC: ">B", 0xCD: ">H", 0xCE: ">I", 0xCF: ">Q", 0xD0: ">b", 0xD1: ">h", 0xD2: ">i", 0xD3: ">q"}
    if t in ints:
        f = ints[t]
        return struct.unpack_from(f, b, p)[0], p + struct.calcsize(f)
    raise AssertionError(f"msgpack type {t:#x} not handled")


def kernel_metadata(data):
    """{kernel: metadata map} from the NT_AMDGPU_METADATA note (msgpack)."""
    for s in _elf_sections(data):
        if s["type"] != 7:  # SHT_NOTE
            continue
        p, end = s["off"], s["off"] + s["size"]
        while p + 12 <= end:
            namesz, descsz, typ = struct.unpack_from("<III", data, p)
            name = data[p + 12:p + 12 + namesz].rstrip(b"\0")
            desc = p + 12 + ((namesz + 3) & ~3)
            if name == b"AMDGPU" and typ == 32:
                md, _ = _mp(data[desc:desc + descsz], 0)
                return {k[".name"]: k for k in md["amdhsa.kernels"]}
            p = desc + ((descsz + 3) & ~3)
    raise AssertionError("no AMDGPU metadata note")


def scratch_facts(data):
    """{kernel: (KD private_segment_fixed_size, metadata .private_segment_fixed_size, rsrc2 bit 0)}."""
    kds = kernel_descriptors(data)
    md = kernel_metadata(data)
    return {k: (kds[k][0], md[k][".private_segment_fixed_size"], kds[k][3] & 1) for k in kds}


# --- simulator ---

def _kernargs(md, params):
    """User kernarg bytes: params[i] (bytes) at the offset the metadata gives argument i."""
    args = md[".args"]
    end = max(a[".offset"] + a[".size"] for a in args[:len(params)])
    buf = bytearray(end)
    for a, pb in zip(args, params):
        if len(pb) != a[".size"]:
            raise AssertionError(f"{md['.name']}: argument at {a['.offset']} has size {a['.size']}, packed {len(pb)}")
        buf[a[".offset"]:a[".offset"] + len(pb)] = pb
    return bytes(buf)


def sim_run(sim, runner, hsaco, kname, y_len=N, dst_len=N):
    """Run kname in the simulator; returns (result words, trap record words)."""
    data = open(hsaco, "rb").read()
    md = kernel_metadata(data)[kname]
    x, y, u = inputs()
    mem = sim.SimMemory(high_addr=True)
    px = mem.alloc(4 * N, struct.pack(f"<{N}f", *x), tag="x")
    py = mem.alloc(4 * N, struct.pack(f"<{N}f", *y), tag="y")
    pu = mem.alloc(4 * N, struct.pack(f"<{N}I", *u), tag="u")
    po = mem.alloc(4 * 12 * N, b"\xEE" * (4 * 12 * N), tag="o")
    pt = mem.alloc(64, b"\0" * 64, tag="trap")
    sl = runner.pack_slice
    m = MIXED
    if kname == "g5_saxpy":
        params = [sl(py, y_len), sl(px, N), struct.pack("<f", 2.5), struct.pack("<I", N)]
        res, n = py, N
    elif kname in ("g5_sargs", "g5_copy"):
        k = 1.5 if kname == "g5_sargs" else 0.5
        params = [sl(py, dst_len) + sl(px, N) + struct.pack("<f", k) + b"\0" * 4, struct.pack("<I", N)]
        res, n = py, N
    elif kname == "g5_pargs":
        params = [struct.pack("<QQI", po, pu, N) + b"\0" * 4]
        res, n = po, N
    elif kname == "g5_mixed":
        mb = struct.pack("<BbhHBxf4xQ8x4I", m["a"], m["d"], m["b"], m["c"], m["e"], m["f"], m["g"], *m["v"])
        params = [sl(po, 12 * N), mb]
        res, n = po, 12 * N
    elif kname == "g5_loop":
        params = [sl(po, N), sl(pu, LOOP_W)]
        res, n = po, N
    else:
        raise AssertionError(kname)
    runner.run_bin("amd", hsaco, kname, (1, 1, 1), (N, 1, 1), mem, _kernargs(md, params), trap_addr=pt, has_traps=True)
    return list(struct.unpack(f"<{n}I", mem.read_bytes(res, 4 * n))), struct.unpack("<8IQQ", mem.read_bytes(pt, 48))
