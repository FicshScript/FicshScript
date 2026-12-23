#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Tiered runtime memory verification regression suite (fast, strict, provenance, off).
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FICSHC="${FICSHC:-$ROOT/build/ficshc}"
TMP="$ROOT/build/rt_tmp"
mkdir -p "$TMP"
PASS=0
FAIL=0

expect_trap() {
    name="$1"; flags="$2"; pat="$3"; code="$4"
    printf "%s\n" "$code" > "$TMP/rt.fsc"
    if ! "$FICSHC" -O2 $flags "$TMP/rt.fsc" -o "$TMP/rt.bin" >/dev/null 2>&1; then
        echo "FAIL [$name]: failed to compile"
        FAIL=$((FAIL + 1))
        return
    fi
    out=$("$TMP/rt.bin" 2>&1)
    rc=$?
    if [ "$rc" -eq 134 ] && echo "$out" | grep -qi "$pat"; then
        PASS=$((PASS + 1))
    else
        echo "FAIL [$name]: expected trap rc=134 matching '$pat', got rc=$rc: $out"
        FAIL=$((FAIL + 1))
    fi
}

expect_pass() {
    name="$1"; flags="$2"; code="$3"
    printf "%s\n" "$code" > "$TMP/rt.fsc"
    if ! "$FICSHC" -O2 $flags "$TMP/rt.fsc" -o "$TMP/rt.bin" >/dev/null 2>&1; then
        echo "FAIL [$name]: failed to compile"
        FAIL=$((FAIL + 1))
        return
    fi
    out=$("$TMP/rt.bin" 2>&1)
    rc=$?
    if [ "$rc" -eq 0 ]; then
        PASS=$((PASS + 1))
    else
        echo "FAIL [$name]: expected rc=0, got rc=$rc: $out"
        FAIL=$((FAIL + 1))
    fi
}

# --memory=fast (default)
expect_trap "fast_slice_oob" "--memory=fast --no-mem-audit" "out of bounds" '
fn main() -> i64 {
    var a: [4]i64
    a[0] = 1; a[1] = 2; a[2] = 3; a[3] = 4
    let sl: []i64 = a[0..4]
    var idx: i64 = 4
    return sl[idx]
}'

expect_trap "fast_subslice_oob" "--memory=fast --no-mem-audit" "out of bounds" '
fn main() -> i64 {
    var a: [4]i64
    a[0] = 1; a[1] = 2; a[2] = 3; a[3] = 4
    let sl: []i64 = a[0..4]
    var hi: i64 = 6
    let sub = sl[1..hi]
    return sub.len
}'

expect_trap "fast_null_deref" "--memory=fast" "null pointer" '
fn touch(p: *i64) -> i64 { return p[0] }
fn main() -> i64 { return touch(null as *i64) }
'

expect_trap "fast_double_free" "--memory=fast --no-mem-audit" "double-free" '
import std.mem
fn main() -> i64 {
    let p = heap_alloc(32)
    heap_free(p)
    heap_free(p)
    return 0
}'

expect_trap "fast_invalid_free" "--memory=fast --no-mem-audit" "invalid free" '
import std.mem
fn main() -> i64 {
    var x: i64 = 5
    heap_free((&x) as *u8)
    return 0
}'

expect_trap "fast_exit_leak_report" "--memory=fast --no-mem-audit" "leak report" '
import std.mem
fn main() -> i64 {
    let p = heap_alloc(48)
    p[0] = 1 as u8
    return 0
}'

# --memory=strict
expect_trap "strict_uaf" "--memory=strict --no-mem-audit" "use-after-free" '
import std.mem
fn main() -> i64 {
    let p = heap_alloc(32)
    p[0] = 42 as u8
    heap_free(p)
    return p[0] as i64
}'

expect_trap "strict_heap_overflow" "--memory=strict --no-mem-audit" "overflow" '
import std.mem
fn main() -> i64 {
    let p = heap_alloc(16)
    p[20] = 7 as u8
    heap_free(p)
    return 0
}'

# Registered local arrays (strict stack-object registry); see also tests/test_strict_stack_registry.fsc
expect_trap "strict_stack_array_overflow" "--memory=strict --no-mem-audit" "stack buffer overflow" '
import std.mem
@inline(never)
fn over(p: *u8, n: i64) -> i64 {
    mem_set_bytes(p, 0 as u8, n)
    return 0
}
fn main() -> i64 {
    var buf: [16]u8
    return over(&buf[0], 32)
}'

# More than 32 registered arrays in one 1 MiB window: dropped registrations must not pop the outer `buf`
expect_trap "strict_stack_overflow_after_registry_capacity" "--memory=strict --no-mem-audit" "stack buffer overflow" '
import std.mem
@inline(never)
fn sink(p: *u8) -> i64 { return p[0] as i64 }
@inline(never)
fn nest(d: i64) -> i64 {
    var cell: [64]u8
    cell[0] = d as u8
    if d <= 0 { return sink(&cell[0]) }
    return nest(d - 1) + sink(&cell[0])
}
@inline(never)
fn over(p: *u8, n: i64) -> i64 {
    mem_set_bytes(p, 0 as u8, n)
    return 0
}
fn main() -> i64 {
    var buf: [16]u8
    let t = sink(&buf[0]) + nest(40)
    return over(&buf[0], 32) + (t & 0)
}'

# An array larger than 1 MiB spans two registry buckets: a pointer past the first boundary must still find it
expect_trap "strict_stack_overflow_past_bucket_boundary" "--memory=strict --no-mem-audit" "stack buffer overflow" '
import std.mem
@inline(never)
fn over(p: *u8, n: i64) -> i64 {
    mem_set_bytes(p, 0 as u8, n)
    return 0
}
fn main() -> i64 {
    var big: [1114112]u8
    return over(&big[1114096], 32)
}'

expect_pass "strict_ffi_bypass_clean" "--memory=strict" '
import std.mem
extern "libc.so.6" fn getenv(name: *const u8) -> *const u8
fn main() -> i64 {
    let p = heap_alloc(32)
    p[0] = 9 as u8
    let env = getenv("PATH")
    var c: u8 = 0 as u8
    if env != null { c = env[0] }
    heap_free(p)
    if c == 0 { return 1 }
    return 0
}'

# --memory=provenance
expect_trap "provenance_cross_object_escape" "--memory=provenance --no-mem-audit" "provenance" '
import std.mem
fn main() -> i64 {
    let a = heap_alloc(16)
    let b = heap_alloc(16)
    b[0] = 55 as u8
    let diff = (b as i64) - (a as i64)
    let escaped = a + diff
    let v = escaped[0]
    heap_free(a)
    heap_free(b)
    return v as i64
}'

expect_pass "provenance_ffi_and_valid_arith" "--memory=provenance" '
import std.mem
extern "libc.so.6" fn getenv(name: *const u8) -> *const u8
fn main() -> i64 {
    let a = heap_alloc(32)
    let p = a + 16
    p[0] = 12 as u8
    let env = getenv("PATH")
    var ok: i64 = 0
    if env != null && env[0] != 0 && a[16] == (12 as u8) { ok = 1 }
    heap_free(a)
    if ok == 1 { return 0 }
    return 1
}'

# --memory=off
expect_pass "off_zero_overhead_clean" "--memory=off" '
import std.mem
fn main() -> i64 {
    let p = heap_alloc(32)
    p[0] = 5 as u8
    let v = p[0]
    heap_free(p)
    if v == (5 as u8) { return 0 }
    return 1
}'

# 0-trip loop null safety (hoisted NullTrap must not false-trap on 0 trips, must trap on 1 trip)
expect_pass "fast_0trip_loop_null_safe" "--memory=fast" '
@inline(never)
fn sum_p(p: *i64, n: i64) -> i64 {
    var s: i64 = 0
    var i: i64 = 0
    while i < n { s += p[i]; i += 1 }
    return s
}
fn main() -> i64 { return sum_p(null as *i64, 0) }
'

expect_trap "fast_1trip_loop_null_traps" "--memory=fast" "null pointer" '
@inline(never)
fn sum_p(p: *i64, n: i64) -> i64 {
    var s: i64 = 0
    var i: i64 = 0
    while i < n { s += p[i]; i += 1 }
    return s
}
fn main() -> i64 { return sum_p(null as *i64, 1) }
'

# Optimization level independence: -Oz --memory=fast must still catch slice OOB
expect_trap "oz_keeps_fast_bounds_trap" "-Oz --memory=fast --no-mem-audit" "out of bounds" '
fn main() -> i64 {
    var a: [4]i64
    a[0] = 1; a[1] = 2; a[2] = 3; a[3] = 4
    let sl: []i64 = a[0..4]
    var idx: i64 = 4
    return sl[idx]
}'

# Fixed-size array [N]T bounds checking under --memory=fast
expect_trap "fast_fixed_array_oob_trap" "--memory=fast --no-mem-audit" "out of bounds" '
fn main() -> i64 {
    var a: [4]i64
    a[0] = 1; a[1] = 2; a[2] = 3; a[3] = 4
    var idx: i64 = 4
    return a[idx]
}'

expect_trap "fast_fixed_array_subslice_oob_trap" "--memory=fast --no-mem-audit" "out of bounds" '
fn main() -> i64 {
    var a: [4]i64
    var hi: i64 = 5
    let sl = a[0..hi]
    return sl.len
}'

# @alloc wrapper returning an inner heap_alloc pointer must preserve r.sz when arg 0 is non-int
expect_pass "strict_alloc_wrapper_preserves_size" "--memory=strict" '
import std.mem
@inline(never)
fn read_wrapper(tag: *const u8, out_len: *i64) -> @alloc *u8 {
    let sz: i64 = 4096
    let buf = heap_alloc(sz)
    buf[0] = tag[0]
    buf[4000] = 99 as u8
    out_len[0] = sz
    return buf
}
fn main() -> i64 {
    let prev = heap_alloc(4096)
    prev[0] = 1 as u8
    heap_free(prev)
    var n: i64 = 0
    let p = read_wrapper("abc", &n)
    let a = p[0]
    let c = p[4000]
    heap_free(p)
    if n != 4096 || a != ('\''a'\'' as u8) || c != (99 as u8) { return 1 }
    return 0
}'

expect_trap "strict_alloc_wrapper_catches_oob" "--memory=strict --no-mem-audit" "overflow" '
import std.mem
@inline(never)
fn read_wrapper(tag: *const u8) -> @alloc *u8 {
    let buf = heap_alloc(128)
    buf[0] = tag[0]
    return buf
}
fn main() -> i64 {
    let p = read_wrapper("x")
    p[200] = 1 as u8
    heap_free(p)
    return 0
}'

expect_trap "fast_alloc_wrapper_leak_preserves_size" "--memory=fast --no-mem-audit" "leaked 4096 bytes" '
import std.mem
@inline(never)
fn read_wrapper(tag: *const u8) -> @alloc *u8 {
    let buf = heap_alloc(4096)
    buf[0] = tag[0]
    return buf
}
fn main() -> i64 {
    let p = read_wrapper("x")
    let v = p[0]
    if v == (0 as u8) { return 1 }
    return 0
}'

# 32753..32768 byte heap_alloc goes through os_mmap/os_munmap (16-byte header pushes total > 32768);
# freeing must set st=3 so subsequent VA reuse does not false-UAF, while <= 32752 remains slab-quarantined.
expect_pass "strict_mmap_boundary_32753_32768" "--memory=strict" '
import std.mem
import std.os
@inline(never)
fn wrap_32k(tag: *const u8) -> @alloc *u8 {
    let buf = heap_alloc(32768)
    buf[0] = tag[0]
    buf[32767] = 5 as u8
    return buf
}
fn main() -> i64 {
    var i: i64 = 0
    while i < 32 {
        let p1 = wrap_32k("k")
        let x1 = p1[32767]
        heap_free(p1)

        let p2 = heap_alloc(32753)
        p2[0] = 3 as u8
        p2[32752] = 4 as u8
        heap_free(p2)

        let raw = os_mmap(40960)
        raw[0] = 7 as u8
        raw[16] = 8 as u8
        raw[20000] = 9 as u8
        let v = raw[16] + raw[20000]
        os_munmap(raw, 40960)
        if x1 != (5 as u8) || v != (17 as u8) { return 1 }
        i += 1
    }
    return 0
}'

expect_trap "strict_slab_boundary_32752_uaf" "--memory=strict --no-mem-audit" "use-after-free" '
import std.mem
fn main() -> i64 {
    let p = heap_alloc(32752)
    p[0] = 42 as u8
    heap_free(p)
    return p[0] as i64
}'

# Phase 0 bugfix regressions:
# 1. @writes(len) (os_read) must NOT falsely mark entire buffer initialized on short read / EOF
expect_trap "strict_writes_short_read_uninit" "--memory=strict --no-mem-audit" "uninitialized" '
import std.os
import std.mem
fn main() -> i64 {
    let buf = heap_alloc(32)
    let fd = os_open("/dev/null", OS_O_RDONLY, 0)
    if fd < 0 { heap_free(buf); return 1 }
    let n = os_read(fd, buf, 32)
    os_close(fd)
    let v = buf[0] as i64
    heap_free(buf)
    return n + v
}'

# 2. @writes_all(len) (mem_set_bytes) initializes entire buffer cleanly in --memory=strict
expect_pass "strict_writes_all_init_ok" "--memory=strict" '
import std.mem
fn main() -> i64 {
    let buf = heap_alloc(32)
    mem_set_bytes(buf, 7 as u8, 32)
    let v = (buf[0] as i64) + (buf[31] as i64)
    heap_free(buf)
    if v != 14 { return 1 }
    return 0
}'

# 3. AtomicCas(acquire, acquire) has imm=1|(1<<4)=17 >= ATOMIC_ACQ_REL; must decode succ=imm&15 (no bogus release HB!)
expect_trap "tsan_cas_acq_acq_no_bogus_rel" "--memory=tsan --no-mem-audit" "data race" '
import std.sync
import std.os
var g_data: i64 = 0
var g_flag: i64 = 0
fn worker(arg: *void) -> *void {
    g_data = 123
    var exp: i64 = 0
    @atomic_cas(&g_flag, &exp, 1, acquire, acquire)
    return null
}
fn main() -> i64 {
    var t = thread_spawn_raw(worker, null)
    while @atomic_load(&g_flag, acquire) == 0 {
        os_sleep_ms(1)
    }
    let v = g_data
    let _ = thread_join(&t)
    return v - 123
}'

# 4. Closed-world CFI (zero addr_taken fns): forged non-null fnptr traps CFI (15), null traps null (2)
expect_trap "strict_closed_world_cfi_forged_nonnull" "--memory=strict --no-mem-audit" "CFI" '
@inline(never)
fn call_fp(x: i64) -> i64 {
    let f = x as fn() -> i64
    return f()
}
fn main() -> i64 {
    return call_fp(4096)
}'

expect_trap "strict_closed_world_cfi_null" "--memory=strict --no-mem-audit" "null" '
@inline(never)
fn call_fp(x: i64) -> i64 {
    let f = x as fn() -> i64
    return f()
}
fn main() -> i64 {
    return call_fp(0)
}'

# 5. Phase 1 regressions: overlapping RLE copy (no false-positive uninit trap), forward uninit read trap,
#    provenance inv_off escape trap, and PM_SLAB256 exact 49152B OOB trap.
expect_pass "strict_rle_overlap_copy_ok" "--memory=strict" '
import std.mem
@inline(never)
fn rle_copy(out: *u8, op: i64, base: i64, mlen: i64) {
    var k: i64 = 0
    while k < mlen {
        out[op + k] = out[base + k]
        k += 1
    }
}
fn main() -> i64 {
    let buf = heap_alloc(4096)
    buf[0] = 65u8; buf[1] = 66u8
    rle_copy(buf, 2, 0, 100)
    let ok = (buf[100] == 65u8 && buf[101] == 66u8)
    heap_free(buf)
    if ok { return 0 }
    return 1
}'

expect_trap "strict_uninit_fwd_loop_trap" "--memory=strict --no-mem-audit" "uninitialized" '
import std.mem
@inline(never)
fn bad_fwd(out: *u8, op: i64, mlen: i64) {
    var k: i64 = 0
    while k < mlen {
        out[op + k] = out[op + k + 1]
        k += 1
    }
}
fn main() -> i64 {
    let buf = heap_alloc(4096)
    buf[0] = 42u8
    bad_fwd(buf, 1, 16)
    let v = buf[1] as i64
    heap_free(buf)
    return v
}'

expect_trap "prov_inv_off_escape_trap" "--memory=provenance --no-mem-audit" "provenance" '
import std.mem
@inline(never)
fn copy_off(a: *u8, off: i64, dst: *u8, n: i64) {
    var k: i64 = 0
    while k < n {
        dst[k] = a[off + k]
        k += 1
    }
}
fn main() -> i64 {
    let a = heap_alloc(32)
    let b = heap_alloc(32)
    let dst = heap_alloc(32)
    for i in 0..32 { a[i] = 1u8; b[i] = 2u8 }
    let off = (b as i64) - (a as i64)
    copy_off(a, off, dst, 16)
    let v = dst[0] as i64
    heap_free(a); heap_free(b); heap_free(dst)
    return v
}'

expect_trap "strict_slab256_49152_oob" "--memory=strict --no-mem-audit" "overflow" '
import std.mem
@inline(never)
fn write_oob(p: *u8, idx: i64) { p[idx] = 1u8 }
fn main() -> i64 {
    let p = heap_alloc(49152)
    write_oob(p, 49152)
    heap_free(p)
    return 0
}'

# === v26.2.1.2 regressions (Bugs 7, 8, 9) ===

# Bug 7: reused fd from raw @syscall (memfd_create + socketpair) after os_open/defer os_close must not false-trap
# in --memory=fast or --memory=strict, while __ficsh_rt_res_use actually runs on write_fd_helper.
BUG7_SRC='import std.os
@inline(never)
fn open_ro(path: *const u8) -> i64 {
    return os_open(path, OS_O_RDONLY, 0)
}
@inline(never)
fn read_file_like_core(path: *const u8, out: *u8, cap: i64) -> i64 {
    let fd = open_ro(path)
    if fd < 0 { return -1 }
    defer os_close(fd)
    var total: i64 = 0
    while true {
        let n = os_read(fd, out + total, cap - total)
        if n < 0 { return -2 }
        if n == 0 { break }
        if total + n > cap { return -3 }
        total += n
    }
    return total
}
@inline(never)
fn write_fd_helper(fd: i64, p: *const u8, n: i64) -> i64 {
    return os_write(fd, p, n)
}
fn main() -> i32 {
    var tmp: [16]u8
    let r = read_file_like_core("/dev/null", &tmp[0], 16)
    if r < 0 { return 1 }
    var mfd: i64 = -1
    when arch == "aarch64" {
        mfd = @syscall(279, "bug7" as *const u8, 0)
    } else {
        mfd = @syscall(319, "bug7" as *const u8, 0)
    }
    if mfd < 0 { return 2 }
    var msg: [4]u8
    msg[0] = 65u8; msg[1] = 66u8; msg[2] = 67u8; msg[3] = 10u8
    let w1 = write_fd_helper(mfd, &msg[0], 4)
    if w1 != 4 { let _ = os_close(mfd); return 3 }
    let _ = os_close(mfd)
    let r2 = read_file_like_core("/dev/null", &tmp[0], 16)
    if r2 < 0 { return 4 }
    var sv: [2]i32
    sv[0] = -1i32; sv[1] = -1i32
    var sp: i64 = -1
    when arch == "aarch64" {
        sp = @syscall(199, 1, 1, 0, &sv[0])
    } else {
        sp = @syscall(53, 1, 1, 0, &sv[0])
    }
    if sp != 0 { return 5 }
    let w2 = write_fd_helper(sv[0] as i64, &msg[0], 4)
    if w2 != 4 {
        let _ = os_close(sv[0] as i64)
        let _ = os_close(sv[1] as i64)
        return 6
    }
    var got: [4]u8
    let n2 = os_read(sv[1] as i64, &got[0], 4)
    let _ = os_close(sv[0] as i64)
    let _ = os_close(sv[1] as i64)
    if n2 != 4 || got[0] != 65u8 { return 7 }
    return 0
}'
expect_pass "v26_2_1_2_bug7_reused_fd_o0_fast" "-O0 --memory=fast --mem-warnings-as-errors" "$BUG7_SRC"
expect_pass "v26_2_1_2_bug7_reused_fd_o0_strict" "-O0 --memory=strict --mem-warnings-as-errors" "$BUG7_SRC"
expect_pass "v26_2_1_2_bug7_reused_fd_o2_fast" "-O2 --memory=fast --mem-warnings-as-errors" "$BUG7_SRC"
expect_pass "v26_2_1_2_bug7_reused_fd_o2_strict" "-O2 --memory=strict --mem-warnings-as-errors" "$BUG7_SRC"
if command -v nm >/dev/null 2>&1; then
    printf "%s\n" "$BUG7_SRC" > "$TMP/bug7_sym.fsc"
    if "$FICSHC" -O2 --memory=fast "$TMP/bug7_sym.fsc" -o "$TMP/bug7_sym.bin" 2>/dev/null && \
       nm "$TMP/bug7_sym.bin" 2>/dev/null | grep -q "__ficsh_rt_res_use" && \
       nm "$TMP/bug7_sym.bin" 2>/dev/null | grep -q "__ficsh_rt_res_acq" && \
       nm "$TMP/bug7_sym.bin" 2>/dev/null | grep -q "__ficsh_rt_res_rel"; then
        PASS=$((PASS + 1))
    else
        echo "FAIL [v26_2_1_2_bug7_res_use_present]: expected __ficsh_rt_res_{acq,rel,use} in binary"
        FAIL=$((FAIL + 1))
    fi
fi

# Bug 8: -O2 inlined close helper must not free tracked allocation through heap_free_unguarded
BUG8_SRC='import std.mem
struct Inner { limit: i64, }
struct Obj { g: *Inner, a: i64, }
fn obj_new() -> *Obj {
    let g = heap_alloc(sizeof(Inner)) as *Inner
    if g == null { return null as *Obj }
    let o = heap_alloc(sizeof(Obj)) as *Obj
    if o == null {
        heap_free(g as *u8)
        return null as *Obj
    }
    g.limit = 0
    o.g = g
    o.a = 0
    return o
}
fn obj_close(o: *Obj) {
    if o == null { return }
    heap_free(o.g as *u8)
    heap_free(o as *u8)
}
fn obj_setup(o: *Obj, k: i64) -> i64 { if k < 0 { return 1 } o.a = k; return 0 }
fn obj_open(k: i64) -> *Obj {
    let o = obj_new()
    if o == null { return null as *Obj }
    if obj_setup(o, k) != 0 {
        obj_close(o)
        return null as *Obj
    }
    return o
}
fn main() -> i32 {
    let o = obj_open(3)
    if o == null { return 2 }
    let v = o.a
    obj_close(o)
    let b = obj_open(-1)
    if b != null {
        obj_close(b)
        return 3
    }
    if v != 3 { return 1 }
    return 0
}'
expect_pass "v26_2_1_2_bug8_o2_strict" "-O2 --memory=strict --mem-warnings-as-errors" "$BUG8_SRC"
expect_pass "v26_2_1_2_bug8_o2_provenance" "-O2 --memory=provenance --mem-warnings-as-errors" "$BUG8_SRC"
expect_pass "v26_2_1_2_bug8_o2_verified" "-O2 --memory=verified --mem-warnings-as-errors" "$BUG8_SRC"

# Bug 8 Negative: real leaked block at -O2 in strict, provenance, and verified is still reported
BUG8_NEG_SRC='import std.mem
fn main() -> i32 {
    let p = heap_alloc(24)
    if p == null { return 1 }
    p[0] = 7u8
    if p[0] != 7u8 { return 2 }
    return 0
}'
expect_trap "v26_2_1_2_bug8_neg_real_leak_strict" "-O2 --memory=strict --no-mem-audit" "leaked 24 bytes" "$BUG8_NEG_SRC"
expect_trap "v26_2_1_2_bug8_neg_real_leak_provenance" "-O2 --memory=provenance --no-mem-audit" "leaked 24 bytes" "$BUG8_NEG_SRC"
expect_trap "v26_2_1_2_bug8_neg_real_leak_verified" "-O2 --memory=verified --no-mem-audit" "leaked 24 bytes" "$BUG8_NEG_SRC"

# Bug 9: >512 functions compiled with --no-mem-audit at -O2 --memory=strict must not read g_ma_sum_* OOB
BUG9_FILE="$TMP/v26_2_1_2_bug9_600fns.fsc"
{
    echo 'import std.mem'
    i=0
    while [ "$i" -lt 600 ]; do
        echo "fn f_${i}(x: i64) -> i64 { return x + ${i} }"
        i=$((i + 1))
    done
    echo 'fn main() -> i32 {'
    echo '    let p = heap_alloc(32)'
    echo '    if p == null { return 1 }'
    echo '    p[0] = (f_599(1) - 600) as u8'
    echo '    let v = p[0] as i32'
    echo '    heap_free(p)'
    echo '    return v'
    echo '}'
} > "$BUG9_FILE"
b9_out=$("$FICSHC" -O2 --no-mem-audit --memory=strict "$BUG9_FILE" -o "$TMP/v26_2_1_2_bug9.bin" 2>&1)
b9_rc=$?
if [ "$b9_rc" -eq 0 ] && "$TMP/v26_2_1_2_bug9.bin"; then
    PASS=$((PASS + 1))
else
    echo "FAIL [v26_2_1_2_bug9_no_mem_audit_over_512_fns]: rc=$b9_rc out=$b9_out"
    FAIL=$((FAIL + 1))
fi

rm -rf "$TMP"
echo "Runtime Memory Verification Suite: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
