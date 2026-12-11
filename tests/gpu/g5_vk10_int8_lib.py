# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""G5 Part C: 8-bit integer kernels on Vulkan 1.0, for tests/gpu/test_g5_vk10_int8.sh.

Kernel g5_int8: lane i reads one u32 word w = a[i] and takes its bytes as x, y (u8) and p, q (i8). It writes 16
results r[16i..16i+15], each widened to u32 (i8 values sign-extended): x + y, x - y, x * y, x / d, x % d (d = y | 1),
x << (y & 7), x >> (y & 7), x & y | ~x ^ y, p + q, p - q, p * q, p / e, p % e (e = (q & 63) | 1, so no overflow or
division by zero), p >> (y & 7) (arithmetic), -p, and the flags (bit 0: x < y, bit 1: p < q, bit 2: x == y, bit 3:
p >= 0). The SPIR-V module uses 8-bit integer types (capability Int8); the buffers are u32, so no 8-bit storage
access is needed. 8-bit arithmetic wraps modulo 256 (as on the hosts).
"""

import random
import struct

N = 64
OUTS = 16

KERNEL = """
@kernel(workgroup = [64, 1, 1])
fn g5_int8(r: []global u32, a: []const global u32) {
    let i = @global_id_x()
    let w = a[i]
    let x = (w & 0xFFu32) as u8
    let y = ((w >> 8u32) & 0xFFu32) as u8
    let p = (((w >> 16u32) & 0xFFu32) as u8) as i8
    let q = ((w >> 24u32) as u8) as i8
    let d = y | 1u8
    let e = (q & 63i8) | 1i8
    let s = y & 7u8
    let o = i * 16u32
    r[o] = (x + y) as u32
    r[o + 1u32] = (x - y) as u32
    r[o + 2u32] = (x * y) as u32
    r[o + 3u32] = (x / d) as u32
    r[o + 4u32] = (x % d) as u32
    r[o + 5u32] = (x << s) as u32
    r[o + 6u32] = (x >> s) as u32
    r[o + 7u32] = ((x & y) | (~x ^ y)) as u32
    r[o + 8u32] = ((p + q) as i32) as u32
    r[o + 9u32] = ((p - q) as i32) as u32
    r[o + 10u32] = ((p * q) as i32) as u32
    r[o + 11u32] = ((p / e) as i32) as u32
    r[o + 12u32] = ((p % e) as i32) as u32
    r[o + 13u32] = ((p >> s) as i32) as u32
    r[o + 14u32] = ((-p) as i32) as u32
    var fl: u32 = 0u32
    if x < y { fl = fl | 1u32 }
    if p < q { fl = fl | 2u32 }
    if x == y { fl = fl | 4u32 }
    if p >= 0i8 { fl = fl | 8u32 }
    r[o + 15u32] = fl
}
"""

HOST = """
fn write_all(buf: *const u8, len: i64) -> bool {
    var off: i64 = 0
    while off < len {
        let put = os_write(OS_STDOUT, &buf[off], len - off)
        if put <= 0 { return false }
        off += put
    }
    return true
}

// The input words are a fixed function of the lane (the same as inputs() in g5_vk10_int8_lib.py);
// stdout: 1024 results (u32). Exit 4 when the launch is refused (GPU_ERR_UNSUPPORTED).
fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { io_eprintln("SKIP: no GPU device"); return 77 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    let pa = heap_alloc(64 * 4); defer heap_free(pa)
    let pr = heap_alloc(1024 * 4); defer heap_free(pr)
    let ha = (pa as *u32)[0..64]
    var s: u32 = 0x9E3779B9u32
    var i: i64 = 0
    while i < 64 {
        s = s ^ (s << 13u32)
        s = s ^ (s >> 17u32)
        s = s ^ (s << 5u32)
        ha[i] = s
        i += 1
    }
    ha[0] = 0x80FF00FFu32
    ha[1] = 0x7F807F01u32
    ha[2] = 0xFF7F8080u32
    ha[3] = 0x01FFFFFFu32
    ha[4] = 0x80800000u32
    ha[5] = 0xC0407F80u32
    var da = gpu_alloc[u32](&dev, 64); defer gpu_free(&dev, &da)
    var dr = gpu_alloc[u32](&dev, 1024); defer gpu_free(&dev, &dr)
    if gpu_upload(&q, &da, ha) != GPU_OK { return 2 }
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    let rc = @gpu_launch(&q, cfg, g5_int8, gpu_slice(&dr), gpu_const_slice(&da))
    if rc == GPU_ERR_UNSUPPORTED { io_eprintln("launch g5_int8: GPU_ERR_UNSUPPORTED"); return 4 }
    if rc != GPU_OK { io_eprintln("launch g5_int8 failed"); return 3 }
    if gpu_download(&q, (pr as *u32)[0..1024], &dr) != GPU_OK { return 5 }
    if !write_all(pr as *u8, 1024 * 4) { return 5 }
    return 0
}
"""


def program(live=False):
    src = "import std.io\nimport std.os\nimport std.mem\nimport std.gpu\n" + KERNEL
    return src + (HOST if live else "\nfn main() -> i32 { return 0i32 }\n")


def inputs():
    """The 64 input words (the host program computes the same ones)."""
    s = 0x9E3779B9
    words = []
    for _ in range(N):
        s ^= (s << 13) & 0xFFFFFFFF
        s ^= s >> 17
        s ^= (s << 5) & 0xFFFFFFFF
        words.append(s)
    words[:6] = [0x80FF00FF, 0x7F807F01, 0xFF7F8080, 0x01FFFFFF, 0x80800000, 0xC0407F80]
    return words


def _s8(v):
    v &= 0xFF
    return v - 256 if v >= 128 else v


def _u32(v):
    return v & 0xFFFFFFFF


def _tdiv(a, b):
    """Integer division truncating toward zero, and its remainder (sign of the dividend)."""
    qt = abs(a) // abs(b)
    if (a < 0) != (b < 0):
        qt = -qt
    return qt, a - qt * b


def expected():
    out = []
    for w in inputs():
        x, y = w & 0xFF, (w >> 8) & 0xFF
        p, q = _s8(w >> 16), _s8(w >> 24)
        d = y | 1
        e = (q & 63) | 1
        s = y & 7
        pq, pr = _tdiv(p, e)
        fl = (x < y) | ((p < q) << 1) | ((x == y) << 2) | ((p >= 0) << 3)
        out += [(x + y) & 0xFF, (x - y) & 0xFF, (x * y) & 0xFF, x // d, x % d, (x << s) & 0xFF, x >> s,
                ((x & y) | ((~x & 0xFF) ^ y)) & 0xFF,
                _u32(_s8(p + q)), _u32(_s8(p - q)), _u32(_s8(p * q)), _u32(_s8(pq)), _u32(_s8(pr)), _u32(p >> s),
                _u32(_s8(-p)), fl]
    return out


NAMES = ["x+y", "x-y", "x*y", "x/d", "x%d", "x<<s", "x>>s", "x&y|~x^y", "p+q", "p-q", "p*q", "p/e", "p%e", "p>>s",
         "-p", "flags"]


def check(data, where):
    assert len(data) == N * OUTS * 4, f"{where}: {len(data)} result bytes, expected {N * OUTS * 4}"
    got = struct.unpack(f"<{N * OUTS}I", data)
    want = expected()
    bad = [k for k in range(N * OUTS) if got[k] != want[k]]
    if bad:
        k = bad[0]
        raise AssertionError(f"{where}: {len(bad)} of {N * OUTS} results wrong; first: lane {k // OUTS} "
                             f"{NAMES[k % OUTS]} (a = 0x{inputs()[k // OUTS]:08x}): got 0x{got[k]:08x}, "
                             f"expected 0x{want[k]:08x}")
