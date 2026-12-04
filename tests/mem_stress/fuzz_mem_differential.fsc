// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// S3 — Self-Hosted Deterministic Differential & 14-Mutator Bug Fuzzer
// Usage: fuzz_mem_differential <seed> <mut_id: 0..14> <out_file>
//   mut_id == 0: generates a complex valid program with deterministic checksum stdout
//   mut_id == 1..14: injects semantic bug mutator #k corresponding to blind spot #k
//                    (100% of mutations MUST be caught statically or trap 134 at runtime!)

import std.os
import std.mem
import std.io

struct FBuf {
    data: *u8,
    len: i64,
    cap: i64,
}

fn fb_init(b: *FBuf, cap: i64) {
    b.data = heap_alloc_zeroed(cap)
    b.len = 0
    b.cap = cap
}
fn fb_free(b: *FBuf) {
    if b.data != null { heap_free(b.data); b.data = null as *u8 }
}
fn fb_grow(b: *FBuf, n: i64) {
    if b.len + n <= b.cap { return }
    var nc = b.cap * 2
    while nc < b.len + n { nc = nc * 2 }
    let nd = heap_realloc(b.data, nc)
    if nd != null { b.data = nd; b.cap = nc }
}
fn fb_s(b: *FBuf, s: *const u8) {
    var n: i64 = 0
    while s[n] != (0 as u8) { n += 1 }
    fb_grow(b, n + 1)
    var i: i64 = 0
    while i < n { b.data[b.len + i] = s[i]; i += 1 }
    b.len += n
    b.data[b.len] = 0 as u8
}
fn fb_i(b: *FBuf, val: i64) {
    var tmp: [32]u8
    var n: i64 = 0
    var v = val
    if v == 0 { fb_s(b, "0"); return }
    if v < 0 { fb_s(b, "-"); v = -v }
    while v > 0 { tmp[n] = (48 + (v % 10)) as u8; v = v / 10; n += 1 }
    fb_grow(b, n + 1)
    var i: i64 = n - 1
    while i >= 0 { b.data[b.len] = tmp[i]; b.len += 1; i -= 1 }
    b.data[b.len] = 0 as u8
}

fn parse_i64(s: *const u8) -> i64 {
    var i: i64 = 0; var v: i64 = 0
    while s[i] >= (48 as u8) && s[i] <= (57 as u8) {
        v = v * 10 + ((s[i] as i64) - 48)
        i += 1
    }
    return v
}

fn rng_next(st: *u64) -> i64 {
    let x = st[0] * (6364136223846793005 as u64) + (1442695040888963407 as u64)
    st[0] = x
    return ((x >> (17 as u64)) & (2147483647 as u64)) as i64
}

fn main(argc: i64, argv: **u8) -> i64 {
    if argc < 4 {
        io_eprint("usage: fuzz_mem_differential <seed> <mut_id> <out_file>\n")
        return 1
    }
    let seed = parse_i64(argv[1] as *const u8)
    let mut_id = parse_i64(argv[2] as *const u8)
    let out_path = argv[3] as *const u8

    var rng: u64 = ((seed + 1) * 11400714819323198485) as u64
    let n_bufs = 3 + (rng_next(&rng) % 5)
    let sz0 = 16 + (rng_next(&rng) % 48)
    let sz1 = 24 + (rng_next(&rng) % 64)
    let k_val = 1 + (rng_next(&rng) % 97)
    let loop_n = 4 + (rng_next(&rng) % 12)

    var b: FBuf
    fb_init(&b, 65536)
    defer fb_free(&b)

    fb_s(&b, "import std.os\nimport std.mem\nimport std.io\n")
    if mut_id == 1 || mut_id == 2 || mut_id == 14 {
        fb_s(&b, "import std.sync\n")
    }
    if mut_id == 11 {
        fb_s(&b, "@alloc extern \"libc.so.6\" fn malloc(n: i64) -> *u8\n")
    }
    if mut_id == 12 {
        fb_s(&b, "extern \"libc.so.6\" fn memcpy(dst: *u8, src: *u8, n: i64) -> *u8\n")
    }

    fb_s(&b, "struct FBox { p: *u8, tag: i64 }\n")
    fb_s(&b, "fn wrap_mk(n: i64) -> *u8 { return heap_alloc_zeroed(n) }\n")
    fb_s(&b, "fn wrap_fr(p: *u8) { heap_free(p) }\n")
    fb_s(&b, "@inline(never) fn dyn_id(x: i64) -> i64 { return x }\n")

    if mut_id == 1 {
        fb_s(&b, "var g_go: i64 = 0\n")
        fb_s(&b, "fn w_cuaf(p: *i64) { while atomic_load_ord(&g_go, ORDER_RELAXED) == 0 { sync_pause() }; p[0] = 7 }\n")
    } else if mut_id == 2 {
        fb_s(&b, "var g_shared: i64 = 0\nvar g_go: i64 = 0\n")
        fb_s(&b, "fn w_r1(x: *i64) { g_shared = 11 + x[0]; atomic_store_ord(&g_go, 1, ORDER_RELAXED) }\n")
        fb_s(&b, "fn w_r2(x: *i64) { while atomic_load_ord(&g_go, ORDER_RELAXED) == 0 { sync_pause() }; g_shared = 22 + x[0] }\n")
    }

    fb_s(&b, "fn main() -> i64 {\n")
    fb_s(&b, "    var chk: i64 = "); fb_i(&b, seed); fb_s(&b, "\n")

    // Generate deterministic clean multi-buffer workload (exercising alloc, slice, realloc, arena, tagged ptr, FD)
    for bi in 0..n_bufs {
        let bsz = 16 + (rng_next(&rng) % 48)
        fb_s(&b, "    var b"); fb_i(&b, bi); fb_s(&b, " = heap_alloc_zeroed("); fb_i(&b, bsz); fb_s(&b, ")\n")
        fb_s(&b, "    if b"); fb_i(&b, bi); fb_s(&b, " == null { ")
        for pj in 0..bi { fb_s(&b, "heap_free(b"); fb_i(&b, pj); fb_s(&b, "); ") }
        fb_s(&b, "return 1 }\n")
        fb_s(&b, "    for j in 0.."); fb_i(&b, bsz); fb_s(&b, " { b"); fb_i(&b, bi)
        fb_s(&b, "[j] = ((j + "); fb_i(&b, k_val + bi); fb_s(&b, ") & 127) as u8 }\n")
        fb_s(&b, "    let sl"); fb_i(&b, bi); fb_s(&b, " = b"); fb_i(&b, bi); fb_s(&b, "[0.."); fb_i(&b, bsz); fb_s(&b, "]\n")
        fb_s(&b, "    for j in 0.."); fb_i(&b, bsz); fb_s(&b, " { chk = (chk * 31 + (sl"); fb_i(&b, bi); fb_s(&b, "[j] as i64)) & 2147483647 }\n")
    }

    // Realloc + Arena + Tagged-ptr + FD clean section
    fb_s(&b, "    let nb0 = heap_realloc(b0, "); fb_i(&b, sz0 + 32); fb_s(&b, ")\n")
    fb_s(&b, "    if nb0 == null { ")
    for bi in 0..n_bufs { fb_s(&b, "heap_free(b"); fb_i(&b, bi); fb_s(&b, "); ") }
    fb_s(&b, "return 1 }\n    b0 = nb0\n")
    fb_s(&b, "    chk = (chk + (b0[0] as i64)) & 2147483647\n")
    fb_s(&b, "    var ar: Arena\n    arena_init(&ar, 4096)\n")
    fb_s(&b, "    let ap = arena_push(&ar, "); fb_i(&b, sz1); fb_s(&b, ", 8)\n")
    fb_s(&b, "    if ap != null { ap[0] = "); fb_i(&b, k_val & 127); fb_s(&b, " as u8; chk += ap[0] as i64 }\n")
    fb_s(&b, "    arena_destroy(&ar)\n")
    fb_s(&b, "    let wp = wrap_mk("); fb_i(&b, 16 + loop_n); fb_s(&b, ")\n")
    fb_s(&b, "    let tg = ((wp as u64) | (1 as u64))\n")
    fb_s(&b, "    let ut = (tg & ~(1 as u64)) as *u8\n")
    fb_s(&b, "    ut[0] = "); fb_i(&b, (k_val + 3) & 127); fb_s(&b, " as u8\n")
    fb_s(&b, "    chk += ut[0] as i64\n")
    fb_s(&b, "    wrap_fr(ut)\n")
    fb_s(&b, "    let fd_c = os_open(\"/dev/zero\", OS_O_RDONLY, 0)\n")
    fb_s(&b, "    if fd_c >= 0 { var zb: [8]u8; let _ = os_read(fd_c, &zb[0], 8); chk += zb[0] as i64; let _ = os_close(fd_c) }\n")

    // Apply semantic bug mutator mut_id (1..14)
    if mut_id == 1 {
        fb_s(&b, "    let cp = heap_alloc_zeroed(32) as *i64\n")
        fb_s(&b, "    var th = thread_spawn[i64](w_cuaf, cp)\n")
        fb_s(&b, "    heap_free(cp as *u8)\n")
        fb_s(&b, "    atomic_store_ord(&g_go, 1, ORDER_RELAXED)\n")
        fb_s(&b, "    thread_join(&th)\n")
    } else if mut_id == 2 {
        fb_s(&b, "    var dummy: i64 = 1\n")
        fb_s(&b, "    var t1 = thread_spawn[i64](w_r1, &dummy)\n")
        fb_s(&b, "    var t2 = thread_spawn[i64](w_r2, &dummy)\n")
        fb_s(&b, "    thread_join(&t1); thread_join(&t2)\n")
        fb_s(&b, "    chk += g_shared\n")
    } else if mut_id == 3 {
        fb_s(&b, "    let un = heap_alloc(64)\n    chk += un["); fb_i(&b, (seed % 32) + 1); fb_s(&b, "] as i64\n    heap_free(un)\n")
    } else if mut_id == 4 {
        fb_s(&b, "    let ob = heap_alloc_zeroed("); fb_i(&b, sz0); fb_s(&b, ")\n")
        fb_s(&b, "    ob[dyn_id("); fb_i(&b, sz0 + 1 + (seed % 32)); fb_s(&b, ")] = 1 as u8\n")
        fb_s(&b, "    heap_free(ob)\n")
    } else if mut_id == 5 {
        fb_s(&b, "    let huge = dyn_id((1 << 61) + 1) * 8\n    let ov = heap_alloc(huge)\n    if ov != null { heap_free(ov) }\n")
    } else if mut_id == 6 {
        fb_s(&b, "    let bx = heap_alloc_zeroed(sizeof(FBox)) as *FBox\n")
        fb_s(&b, "    let fp = heap_alloc_zeroed(32)\n    bx.p = fp\n    heap_free(fp)\n    bx.p[0] = 3 as u8\n    heap_free(bx as *u8)\n")
    } else if mut_id == 7 {
        fb_s(&b, "    let pa = heap_alloc_zeroed(32)\n    let pb = heap_alloc_zeroed(32)\n")
        fb_s(&b, "    let q = pa + ((pb as i64) - (pa as i64))\n    q[0] = 9 as u8\n    heap_free(pa); heap_free(pb)\n")
    } else if mut_id == 8 {
        fb_s(&b, "    let ip = heap_alloc_zeroed(32)\n    let f: fn(*u8) = heap_free\n    f(ip)\n    ip[0] = 4 as u8\n")
    } else if mut_id == 9 {
        fb_s(&b, "    let rp = heap_alloc_zeroed(16)\n    let rq = rp\n    let rn = heap_realloc(rp, 24)\n    rq[0] = 2 as u8\n    if rn != null { heap_free(rn) }\n")
    } else if mut_id == 10 {
        fb_s(&b, "    let mp = heap_alloc_zeroed(64)\n    heap_free(mp + "); fb_i(&b, 1 + (seed % 15)); fb_s(&b, ")\n")
    } else if mut_id == 11 {
        fb_s(&b, "    let lm = malloc(32)\n    lm[0] = 1 as u8\n    heap_free(lm)\n")
    } else if mut_id == 12 {
        fb_s(&b, "    let fd1 = heap_alloc_zeroed(16)\n    let fs1 = heap_alloc_zeroed(64)\n    let _ = memcpy(fd1, fs1, 64)\n    heap_free(fd1); heap_free(fs1)\n")
    } else if mut_id == 13 {
        fb_s(&b, "    let lp = wrap_mk(32)\n    lp[0] = 5 as u8\n    chk += lp[0] as i64\n")
    } else if mut_id == 14 {
        fb_s(&b, "    let lfd = os_open(\"/dev/null\", OS_O_RDONLY, 0)\n    if lfd < 0 { return 1 }\n")
    }

    for bi in 0..n_bufs {
        fb_s(&b, "    heap_free(b"); fb_i(&b, bi); fb_s(&b, ")\n")
    }
    fb_s(&b, "    io_print_i64(chk); io_print(\"\\n\")\n    return 0\n}\n")

    let fd = os_open(out_path, OS_O_WRONLY_CREAT_TRUNC, 420)
    if fd < 0 { return 1 }
    var off: i64 = 0
    while off < b.len {
        let r = os_write(fd, (b.data + off) as *const u8, b.len - off)
        if r <= 0 { break }
        off += r
    }
    let _ = os_close(fd)
    if off == b.len { return 0 }
    return 1
}
