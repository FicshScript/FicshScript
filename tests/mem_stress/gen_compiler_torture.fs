// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// S1 — Synthetic Compiler Complexity & Scalability Torture Generator
// Emits 5 extreme .fs programs testing CFG/AidSet scaling, nested-loop widening,
// 1,000-fn call chains + 64-fn mutual-recursion SCCs, 500-arm match fan-out,
// and 64-field pointer struct graphs — both clean and with planted bugs.
// Usage: gen_compiler_torture <out_dir>

import std.os
import std.mem
import std.io
import std.fmt

struct StrWriter {
    buf: *u8,
    len: i64,
    cap: i64,
}

fn sw_init(w: *StrWriter, cap: i64) {
    w.buf = heap_alloc_zeroed(cap)
    w.len = 0
    w.cap = cap
}

fn sw_free(w: *StrWriter) {
    if w.buf != null { heap_free(w.buf); w.buf = null as *u8 }
    w.len = 0; w.cap = 0
}

fn sw_grow(w: *StrWriter, need: i64) {
    if w.len + need <= w.cap { return }
    var ncap = w.cap * 2
    while ncap < w.len + need { ncap = ncap * 2 }
    let nb = heap_realloc(w.buf, ncap)
    if nb != null { w.buf = nb; w.cap = ncap }
}

fn sw_cstr(w: *StrWriter, s: *const u8) {
    var n: i64 = 0
    while s[n] != (0 as u8) { n += 1 }
    sw_grow(w, n + 1)
    var i: i64 = 0
    while i < n { w.buf[w.len + i] = s[i]; i += 1 }
    w.len += n
    w.buf[w.len] = 0 as u8
}

fn sw_i64(w: *StrWriter, val: i64) {
    var tmp: [32]u8
    var n: i64 = 0
    var v = val
    if v == 0 {
        sw_cstr(w, "0")
        return
    }
    if v < 0 { sw_cstr(w, "-"); v = -v }
    while v > 0 {
        tmp[n] = (48 + (v % 10)) as u8
        v = v / 10
        n += 1
    }
    sw_grow(w, n + 1)
    var i: i64 = n - 1
    while i >= 0 {
        w.buf[w.len] = tmp[i]
        w.len += 1
        i -= 1
    }
    w.buf[w.len] = 0 as u8
}

fn sw_write_file(w: *StrWriter, dir: *const u8, name: *const u8) -> bool {
    var path: [512]u8
    var pi: i64 = 0
    var i: i64 = 0
    while dir[i] != (0 as u8) && pi < 480 { path[pi] = dir[i]; pi += 1; i += 1 }
    path[pi] = 47 as u8; pi += 1
    i = 0
    while name[i] != (0 as u8) && pi < 510 { path[pi] = name[i]; pi += 1; i += 1 }
    path[pi] = 0 as u8
    let fd = os_open(&path[0], OS_O_WRONLY_CREAT_TRUNC, 420)
    if fd < 0 { return false }
    var off: i64 = 0
    while off < w.len {
        let r = os_write(fd, (w.buf + off) as *const u8, w.len - off)
        if r <= 0 { break }
        off += r
    }
    let _ = os_close(fd)
    return off == w.len
}

// T1: 200-diamond CFG ladder with 160 live allocations (tests 256-bit AidSet + RPO)
fn gen_t1_cfg_diamonds(dir: *const u8, name: *const u8, plant_bug: bool) -> bool {
    var w: StrWriter
    sw_init(&w, 131072)
    defer sw_free(&w)
    sw_cstr(&w, "import std.mem\n")
    sw_cstr(&w, "@inline(never) fn coin(k: i64) -> i64 { return k & 1 }\n")
    sw_cstr(&w, "fn main() -> i64 {\n")
    sw_cstr(&w, "    var acc: i64 = 0\n")
    for i in 0..160 {
        sw_cstr(&w, "    let p"); sw_i64(&w, i); sw_cstr(&w, " = heap_alloc_zeroed(16)\n")
    }
    for d in 0..200 {
        let idx = d % 160
        sw_cstr(&w, "    if coin("); sw_i64(&w, d); sw_cstr(&w, ") != 0 { p")
        sw_i64(&w, idx); sw_cstr(&w, "[0] = "); sw_i64(&w, d & 127)
        sw_cstr(&w, " as u8; acc += 1 } else { p")
        sw_i64(&w, idx); sw_cstr(&w, "[1] = "); sw_i64(&w, (d + 1) & 127)
        sw_cstr(&w, " as u8; acc += 2 }\n")
    }
    for i in 0..160 {
        if plant_bug && i == 147 {
            sw_cstr(&w, "    // planted leak on alloc #147 (beyond 64-alloc cap!)\n")
        } else {
            sw_cstr(&w, "    heap_free(p"); sw_i64(&w, i); sw_cstr(&w, ")\n")
        }
    }
    sw_cstr(&w, "    if acc > 0 { return 0 }\n    return 1\n}\n")
    return sw_write_file(&w, dir, name)
}

// T2: 10-deep nested loops + realloc + symbolic range lattice (tests widening convergence)
fn gen_t2_nested_loops(dir: *const u8, name: *const u8, plant_bug: bool) -> bool {
    var w: StrWriter
    sw_init(&w, 65536)
    defer sw_free(&w)
    sw_cstr(&w, "import std.mem\n")
    sw_cstr(&w, "fn main() -> i64 {\n")
    sw_cstr(&w, "    var buf = heap_alloc_zeroed(32)\n")
    sw_cstr(&w, "    if buf == null { return 1 }\n")
    sw_cstr(&w, "    var sz: i64 = 32\n")
    sw_cstr(&w, "    var total: i64 = 0\n")
    for d in 0..10 {
        sw_cstr(&w, "    for i"); sw_i64(&w, d); sw_cstr(&w, " in 0..2 {\n")
    }
    sw_cstr(&w, "        if sz < 128 {\n")
    sw_cstr(&w, "            let np = heap_realloc(buf, sz + 16)\n")
    sw_cstr(&w, "            if np == null { heap_free(buf); return 1 }\n")
    sw_cstr(&w, "            buf = np; sz += 16\n")
    sw_cstr(&w, "        }\n")
    sw_cstr(&w, "        buf[0] = (total & 127) as u8\n")
    sw_cstr(&w, "        total += 1\n")
    for d in 0..10 {
        sw_cstr(&w, "    }\n")
    }
    if plant_bug {
        sw_cstr(&w, "    heap_free(buf)\n    buf[0] = 9 as u8\n")
    } else {
        sw_cstr(&w, "    heap_free(buf)\n")
    }
    sw_cstr(&w, "    if total == 1024 { return 0 }\n    return 1\n}\n")
    return sw_write_file(&w, dir, name)
}

// T3: 1,000-fn call chain + 64-fn mutually recursive SCC ring
fn gen_t3_callchain_scc(dir: *const u8, name: *const u8, bug_mode: i64) -> bool {
    var w: StrWriter
    sw_init(&w, 262144)
    defer sw_free(&w)
    sw_cstr(&w, "import std.mem\n")
    // 1,000-function deep wrapper chain
    sw_cstr(&w, "fn ch_0(n: i64) -> *u8 { return heap_alloc_zeroed(n) }\n")
    for i in 1..1000 {
        sw_cstr(&w, "fn ch_"); sw_i64(&w, i); sw_cstr(&w, "(n: i64) -> *u8 { return ch_")
        sw_i64(&w, i - 1); sw_cstr(&w, "(n) }\n")
    }
    // 64-function mutually recursive SCC ring freeing `p`
    for i in 0..64 {
        let nxt = (i + 1) % 64
        sw_cstr(&w, "fn scc_"); sw_i64(&w, i)
        sw_cstr(&w, "(p: *u8, d: i64) {\n")
        sw_cstr(&w, "    if d <= 0 { heap_free(p); return }\n")
        sw_cstr(&w, "    scc_"); sw_i64(&w, nxt); sw_cstr(&w, "(p, d - 1)\n}\n")
    }
    sw_cstr(&w, "fn main() -> i64 {\n")
    sw_cstr(&w, "    let p = ch_999(32)\n")
    sw_cstr(&w, "    p[0] = 7 as u8\n")
    if bug_mode == 1 {
        // Planted leak at depth 999
        sw_cstr(&w, "    let v = p[0] as i64\n    if v == 7 { return 0 }\n    return 1\n}\n")
    } else if bug_mode == 2 {
        // Planted double-free through 64-fn SCC ring
        sw_cstr(&w, "    scc_0(p, 70)\n    heap_free(p)\n    return 0\n}\n")
    } else {
        sw_cstr(&w, "    let v = p[0] as i64\n    scc_0(p, 70)\n    if v == 7 { return 0 }\n    return 1\n}\n")
    }
    return sw_write_file(&w, dir, name)
}

// T4: 500-arm match fan-out (clean, or arm #437 leaks / arm #499 frees interior ptr)
fn gen_t4_match_500(dir: *const u8, name: *const u8, bug_mode: i64) -> bool {
    var w: StrWriter
    sw_init(&w, 131072)
    defer sw_free(&w)
    sw_cstr(&w, "import std.mem\n")
    sw_cstr(&w, "@inline(never) fn pick() -> i64 { return 250 }\n")
    sw_cstr(&w, "fn dispatch(k: i64) -> i64 {\n")
    sw_cstr(&w, "    let p = heap_alloc_zeroed(32)\n")
    sw_cstr(&w, "    match k {\n")
    for i in 0..500 {
        sw_cstr(&w, "        "); sw_i64(&w, i); sw_cstr(&w, " => { p[0] = "); sw_i64(&w, i & 127)
        sw_cstr(&w, " as u8; ")
        if bug_mode == 1 && i == 437 {
            sw_cstr(&w, "return 437 }\n")
        } else if bug_mode == 2 && i == 499 {
            sw_cstr(&w, "heap_free(p + 8); return 499 }\n")
        } else {
            sw_cstr(&w, "heap_free(p); return "); sw_i64(&w, i); sw_cstr(&w, " }\n")
        }
    }
    sw_cstr(&w, "        _ => { heap_free(p); return -1 }\n")
    sw_cstr(&w, "    }\n}\n")
    sw_cstr(&w, "fn main() -> i64 {\n    if dispatch(pick()) == 250 { return 0 }\n    return 1\n}\n")
    return sw_write_file(&w, dir, name)
}

// T5: 64-field pointer struct graph
fn gen_t5_struct_64(dir: *const u8, name: *const u8, plant_bug: bool) -> bool {
    var w: StrWriter
    sw_init(&w, 65536)
    defer sw_free(&w)
    sw_cstr(&w, "import std.mem\n")
    sw_cstr(&w, "struct Big64 {\n")
    for i in 0..64 {
        sw_cstr(&w, "    f"); sw_i64(&w, i); sw_cstr(&w, ": *u8,\n")
    }
    sw_cstr(&w, "}\n")
    sw_cstr(&w, "fn main() -> i64 {\n")
    sw_cstr(&w, "    let bg = heap_alloc_zeroed(sizeof(Big64)) as *Big64\n")
    for i in 0..64 {
        sw_cstr(&w, "    bg.f"); sw_i64(&w, i); sw_cstr(&w, " = heap_alloc_zeroed(16)\n")
        sw_cstr(&w, "    bg.f"); sw_i64(&w, i); sw_cstr(&w, "[0] = "); sw_i64(&w, i); sw_cstr(&w, " as u8\n")
    }
    if plant_bug {
        sw_cstr(&w, "    heap_free(bg.f31)\n    bg.f31[0] = 99 as u8\n")
    }
    for i in 0..64 {
        if !(plant_bug && i == 31) {
            sw_cstr(&w, "    heap_free(bg.f"); sw_i64(&w, i); sw_cstr(&w, ")\n")
        }
    }
    sw_cstr(&w, "    heap_free(bg as *u8)\n    return 0\n}\n")
    return sw_write_file(&w, dir, name)
}

fn main(argc: i64, argv: **u8) -> i64 {
    if argc < 2 {
        io_eprint("usage: gen_compiler_torture <out_dir>\n")
        return 1
    }
    let dir = argv[1] as *const u8
    var ok = true
    ok = ok && gen_t1_cfg_diamonds(dir, "t1_clean.fs", false)
    ok = ok && gen_t1_cfg_diamonds(dir, "t1_bug_leak147.fs", true)
    ok = ok && gen_t2_nested_loops(dir, "t2_clean.fs", false)
    ok = ok && gen_t2_nested_loops(dir, "t2_bug_uaf.fs", true)
    ok = ok && gen_t3_callchain_scc(dir, "t3_clean.fs", 0)
    ok = ok && gen_t3_callchain_scc(dir, "t3_bug_leak999.fs", 1)
    ok = ok && gen_t3_callchain_scc(dir, "t3_bug_scc_dfree.fs", 2)
    ok = ok && gen_t4_match_500(dir, "t4_clean.fs", 0)
    ok = ok && gen_t4_match_500(dir, "t4_bug_arm437_leak.fs", 1)
    ok = ok && gen_t4_match_500(dir, "t4_bug_arm499_interior.fs", 2)
    ok = ok && gen_t5_struct_64(dir, "t5_clean.fs", false)
    ok = ok && gen_t5_struct_64(dir, "t5_bug_f31_uaf.fs", true)
    if !ok {
        io_eprint("error: failed to emit one or more S1 torture files\n")
        return 1
    }
    return 0
}
