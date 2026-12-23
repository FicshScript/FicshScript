#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Static CFG allocation-flow auditor regression suite.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FICSHC="${FICSHC:-$ROOT/build/ficshc}"
TMP="$ROOT/build/audit_tmp"
mkdir -p "$TMP"
PASS=0
FAIL=0

HDR='extern "libc.so.6" fn malloc(n: i64) -> @alloc *u8
extern "libc.so.6" fn free(@free p: *u8)
extern "libc.so.6" fn realloc(p: *u8, n: i64) -> @realloc(p, n) *u8
'

expect_ok() {
    name="$1"; flags="$2"; body="$3"
    printf "%s\n%s\n" "$HDR" "$body" > "$TMP/t.fsc"
    out=$("$FICSHC" $flags "$TMP/t.fsc" -o "$TMP/t.bin" 2>&1)
    rc=$?
    if [ "$rc" -eq 0 ]; then
        PASS=$((PASS + 1))
    else
        echo "FAIL [$name]: expected accept, got rc=$rc: $out"
        FAIL=$((FAIL + 1))
    fi
}

expect_err() {
    name="$1"; flags="$2"; pat="$3"; body="$4"
    printf "%s\n%s\n" "$HDR" "$body" > "$TMP/t.fsc"
    out=$("$FICSHC" $flags "$TMP/t.fsc" -o "$TMP/t.bin" 2>&1)
    rc=$?
    if [ "$rc" -ne 0 ] && echo "$out" | grep -qi "$pat"; then
        PASS=$((PASS + 1))
    else
        echo "FAIL [$name]: expected error matching '$pat', got rc=$rc: $out"
        FAIL=$((FAIL + 1))
    fi
}

expect_warn_ok() {
    name="$1"; pat="$2"; body="$3"
    printf "%s\n%s\n" "$HDR" "$body" > "$TMP/t.fsc"
    out=$("$FICSHC" "$TMP/t.fsc" -o "$TMP/t.bin" 2>&1)
    rc=$?
    if [ "$rc" -eq 0 ] && echo "$out" | grep -qi "$pat"; then
        PASS=$((PASS + 1))
    else
        echo "FAIL [$name]: expected warning matching '$pat' + rc=0, got rc=$rc: $out"
        FAIL=$((FAIL + 1))
    fi
}

# Positive cases (raw pointers and aliasing)
expect_ok "clean_alloc_free" "" 'fn main() -> i64 { let p = malloc(32); p[0] = 1 as u8; free(p); return 0 }'
expect_ok "raw_pointer_alias_free" "" 'fn main() -> i64 { let p = malloc(32); let q = p; let r = q; r[0] = 7 as u8; free(q); return 0 }'
expect_ok "null_guard_early_return" "" 'fn main() -> i64 { let p = malloc(32); if p == null { return 1 }; free(p); return 0 }'
expect_ok "return_ownership_transfer" "" 'fn make_buf() -> *u8 { return malloc(64) } fn main() -> i64 { let p = make_buf(); free(p); return 0 }'
expect_ok "struct_store_transfer" "" 'struct Holder { buf: *u8 } fn init(h: *Holder) { h.buf = malloc(32) } fn main() -> i64 { var h: Holder; init(&h); free(h.buf); return 0 }'
expect_ok "realloc_transfer" "" 'fn main() -> i64 { var p = malloc(16); p = realloc(p, 64); free(p); return 0 }'
expect_ok "realloc_null_free_old" "--mem-warnings-as-errors" 'fn f() -> *u8 { let p = malloc(16); if p == null { return null }; let nt = realloc(p, 64); if nt == null { free(p); return null }; return nt } fn main() -> i64 { let r = f(); if r != null { free(r) }; return 0 }'
expect_ok "realloc_nonnull_else_free_old" "--mem-warnings-as-errors" 'fn main() -> i64 { var p = malloc(16); if p == null { return 1 }; let nt = realloc(p, 64); if nt != null { p = nt } else { free(p); return 1 }; free(p); return 0 }'
expect_ok "realloc_null_return_old" "--mem-warnings-as-errors" 'fn grow(sz: i64) -> *u8 { let p = malloc(16); if p == null { return null }; let nt = realloc(p, sz); if nt == null { return p }; return nt } fn main() -> i64 { let r = grow(64); if r != null { free(r) }; return 0 }'
expect_ok "realloc_null_cast_free_old" "--mem-warnings-as-errors" 'fn f() -> *i64 { let p = malloc(16) as *i64; if p == null { return null }; let nt = realloc(p as *u8, 64) as *i64; if nt == null { free(p as *u8); return null }; return nt } fn main() -> i64 { let r = f(); if r != null { free(r as *u8) }; return 0 }'

# Negative definite-bug cases (hard errors)
expect_err "definite_leak" "" "leak" 'fn main() -> i64 { let p = malloc(32); p[0] = 1 as u8; return 0 }'
expect_err "realloc_null_leak_old" "" "leak" 'fn f() -> *u8 { let p = malloc(16); if p == null { return null }; let nt = realloc(p, 64); if nt == null { return null }; return nt } fn main() -> i64 { return 0 }'
expect_err "realloc_nonnull_double_free_old" "" "double-free" 'fn main() -> i64 { let p = malloc(16); if p == null { return 1 }; let nt = realloc(p, 64); if nt == null { free(p); return 1 }; free(p); free(nt); return 0 }'
expect_err "unannotated_call_not_transfer" "" "leak" 'fn inspect(p: *u8) -> i64 { return p[0] as i64 } fn main() -> i64 { let p = malloc(32); let v = inspect(p); return v }'
expect_err "definite_double_free" "" "double-free" 'fn main() -> i64 { let p = malloc(32); free(p); free(p); return 0 }'
expect_err "definite_uaf_write" "" "use-after-free" 'fn main() -> i64 { let p = malloc(32); free(p); p[0] = 9 as u8; return 0 }'
expect_err "stack_address_escape" "" "stack" 'fn bad() -> *i64 { var x: i64 = 42; return &x } fn main() -> i64 { return 0 }'

# Branch-ambiguous warnings + --mem-warnings-as-errors + --no-mem-audit
BRANCH_LEAK='fn f(flag: i64) -> i64 { let p = malloc(32); if flag != 0 { free(p) }; return 0 } fn main() -> i64 { return f(1) }'
expect_warn_ok "branch_ambiguous_warning" "warning" "$BRANCH_LEAK"
expect_err "werror_promotes_warning" "--mem-warnings-as-errors" "error" "$BRANCH_LEAK"
expect_ok "no_mem_audit_bypass" "--no-mem-audit" 'fn main() -> i64 { let p = malloc(32); return 0 }'

# Expanded accuracy: merge precision, realloc-in-loop, interprocedural summaries, escape, null, OOB, opt-outs
expect_ok "branch_merge_two_allocs_clean" "--mem-warnings-as-errors" 'fn f(flag: i64) -> i64 { var p: *u8 = null; if flag != 0 { p = malloc(16) } else { p = malloc(32) }; if p == null { return 1 }; free(p); return 0 } fn main() -> i64 { return f(1) }'
expect_ok "realloc_loop_clean" "--mem-warnings-as-errors" 'fn f(n: i64) -> i64 { var p = malloc(16); if p == null { return 1 }; for i in 0..n { let np = realloc(p, 32 + i); if np == null { break }; p = np }; free(p); return 0 } fn main() -> i64 { return f(4) }'
expect_err "slice_local_escape" "" "dangling" 'fn bad() -> []i64 { var a: [4]i64; return a[0..4] } fn main() -> i64 { return 0 }'
expect_err "struct_local_escape" "" "dangling" 'struct Ref { p: *i64 } fn bad() -> Ref { var x: i64 = 7; return Ref { p: &x } } fn main() -> i64 { return 0 }'
expect_err "global_local_escape" "" "global" 'var g_p: *i64; fn bad() { var x: i64 = 1; g_p = &x } fn main() -> i64 { bad(); return 0 }'
expect_warn_ok "param_local_escape_warn" "warning" 'fn bad(out: **i64) { var x: i64 = 1; out[0] = &x } fn main() -> i64 { return 0 }'
expect_err "free_stack_ptr" "" "non-heap" 'fn main() -> i64 { var x: i64 = 1; free((&x) as *u8); return 0 }'
expect_err "free_rodata_ptr" "" "non-heap" 'fn main() -> i64 { free("hello" as *u8); return 0 }'
expect_err "definite_null_deref" "" "null" 'fn main() -> i64 { let p: *i64 = null as *i64; return p[0] }'
expect_err "null_branch_deref" "" "null" 'fn f(p: *i64) -> i64 { if p == null { return p[0] }; return 1 } fn main() -> i64 { return f(null as *i64) }'
expect_err "const_array_oob" "" "out of bounds" 'fn main() -> i64 { var a: [4]i64; return a[4] }'
expect_err "const_array_neg_oob" "" "out of bounds" 'fn main() -> i64 { var a: [4]i64; return a[-1] }'
expect_err "const_neg_alloc_size" "" "negative" 'fn main() -> i64 { let p = malloc(-16); if p != null { free(p) }; return 0 }'
expect_warn_ok "loop_overwrite_leak_warn" "loop" 'fn f(n: i64) -> i64 { var p: *u8 = null; for i in 0..n { p = malloc(16) }; if p != null { free(p) }; return 0 } fn main() -> i64 { return f(3) }'
expect_err "loop_overwrite_leak_werror" "--mem-warnings-as-errors" "loop" 'fn f(n: i64) -> i64 { var p: *u8 = null; for i in 0..n { p = malloc(16) }; if p != null { free(p) }; return 0 } fn main() -> i64 { return f(3) }'
expect_err "atomic_uaf" "" "atomic" 'fn main() -> i64 { let p = malloc(16) as *i64; free(p as *u8); return @atomic_load(p, seq_cst) }'
expect_err "store_freed_ptr_uaf" "" "already-freed" 'struct H { p: *u8 } fn main() -> i64 { var h: H; let p = malloc(16); free(p); h.p = p; return 0 }'
expect_err "interproc_ret_alloc_leak" "" "leak" 'fn make() -> *u8 { return malloc(32) } fn main() -> i64 { let p = make(); return 0 }'
expect_err "interproc_free_uaf" "" "use-after-free" 'fn drop_it(p: *u8) { free(p) } fn main() -> i64 { let p = malloc(32); drop_it(p); p[0] = 1 as u8; return 0 }'
expect_err "interproc_free_dfree" "" "double-free" 'fn drop_it(p: *u8) { free(p) } fn main() -> i64 { let p = malloc(32); drop_it(p); free(p); return 0 }'
expect_warn_ok "interproc_may_free_warn" "warning" 'fn maybe_drop(p: *u8, c: i64) { if c != 0 { free(p) } } fn main() -> i64 { let p = malloc(32); maybe_drop(p, 1); p[0] = 1 as u8; return 0 }'
expect_ok "attr_allow_mem_all" "" '@allow(mem_all) fn main() -> i64 { let p = malloc(32); return 0 }'
expect_err "attr_no_mem_audit_removed" "" "removed" '@no_mem_audit fn main() -> i64 { let p = malloc(32); return 0 }'
expect_ok "attr_allow_mem_leak" "" '@allow(mem_leak) fn main() -> i64 { let p = malloc(32); return 0 }'
expect_ok "attr_allow_mem_warn" "--mem-warnings-as-errors" '@allow(mem_warn) fn f(flag: i64) -> i64 { let p = malloc(32); if flag != 0 { free(p) }; return 0 } fn main() -> i64 { return f(1) }'
expect_ok "cli_wno_mem_leak" "-Wno-mem-leak" 'fn main() -> i64 { let p = malloc(32); return 0 }'
expect_ok "cli_no_mem_warnings" "--no-mem-warnings --mem-warnings-as-errors" "$BRANCH_LEAK"
expect_err "cli_warn_unchecked_alloc" "-Wmem-unchecked-alloc --mem-warnings-as-errors" "without null check" 'fn main() -> i64 { let p = malloc(32); p[0] = 1 as u8; free(p); return 0 }'
expect_ok "cli_warn_unchecked_alloc_checked" "-Wmem-unchecked-alloc --mem-warnings-as-errors" 'fn main() -> i64 { let p = malloc(32); if p == null { return 1 }; p[0] = 1 as u8; free(p); return 0 }'

# --- 26.2.1.1 audit regression suite: helper return-size, CFG free/cond-free/realloc summaries & CFG locksets ---
expect_std_run_matrix() {
    name="$1"; body="$2"
    printf "%s\n" "$body" > "$TMP/${name}.fsc"
    for ol in -O0 -O2; do
        for mode in fast strict; do
            bin="$TMP/${name}_${mode}${ol}"
            out=$("$FICSHC" $ol --memory=$mode --mem-warnings-as-errors "$TMP/${name}.fsc" -o "$bin" 2>&1)
            rc=$?
            if [ "$rc" -ne 0 ]; then
                echo "FAIL [${name} ${mode} ${ol}]: expected compile=0, got rc=$rc: $out"
                FAIL=$((FAIL + 1))
                continue
            fi
            run_out=$("$bin" 2>&1)
            run_rc=$?
            if [ "$run_rc" -ne 0 ]; then
                echo "FAIL [${name} ${mode} ${ol}]: expected run=0, got rc=$run_rc: $run_out"
                FAIL=$((FAIL + 1))
            else
                PASS=$((PASS + 1))
            fi
        done
    done
}

expect_std_err() {
    name="$1"; flags="$2"; pat="$3"; body="$4"
    printf "%s\n" "$body" > "$TMP/${name}.fsc"
    out=$("$FICSHC" $flags "$TMP/${name}.fsc" -o "$TMP/${name}.bin" 2>&1)
    rc=$?
    if [ "$rc" -ne 0 ] && echo "$out" | grep -qi "$pat"; then
        PASS=$((PASS + 1))
    else
        echo "FAIL [$name]: expected error matching '$pat', got rc=$rc: $out"
        FAIL=$((FAIL + 1))
    fi
}

# Positive 1a: helper returning fresh allocation must not be sized by caller arg 0
expect_std_run_matrix "v26_2_1_1_a_size_from_first_arg" 'import std.mem
struct Meta { guild_id: u64, }
struct Req { meta: Meta, priority: i32, }
fn req_new(op: i32) -> *Req {
    let mem = heap_alloc(sizeof(Req))
    if mem == null { return null as *Req }
    let r = mem as *Req
    return r
}
fn wrap_new(op: i32, id: u64) -> *Req {
    let r = req_new(op)
    return r
}
fn wrap_send(r: *Req, reason: *const u8) -> i64 {
    let id = r.meta.guild_id as i64 + (r.priority as i64)
    heap_free(r as *u8)
    return id
}
fn request(gid: u64) -> i64 {
    let r = wrap_new(3 as i32, gid)
    r.meta.guild_id = gid
    r.priority = 1 as i32
    return wrap_send(r, "x")
}
fn main() -> i32 {
    if request(41 as u64) != 42 { return 1 }
    return 0
}'

# Positive 1b: realloc wrapper sized by callee param * scale (not caller arg 0 pointer)
expect_std_run_matrix "v26_2_1_1_a2_realloc_wrapper_size" 'import std.mem
fn grow(p: *i64, n: i64) -> *i64 {
    let np = heap_realloc(p as *u8, n * 8) as *i64
    if np == null { return null as *i64 }
    return np
}
fn work(n: i64) -> i64 {
    let a = heap_alloc(64) as *i64
    if a == null { return -1 }
    a[0] = 7
    let b = grow(a, n)
    if b == null { return -2 }
    b[31] = 9
    let v = b[0] + b[31]
    heap_free(b as *u8)
    return v
}
fn main() -> i32 {
    if work(32) != 16 { return 1 }
    return 0
}'

# Positive 1c: helper with dynamic/unknown size gets unknown bounds (no false OOB or mem_ffi)
expect_std_run_matrix "v26_2_1_1_a3_unknown_size_wrapper" 'import std.mem
fn make_dyn(tag: i64, a: i64, b: i64) -> *u8 {
    var sz = a + b
    if sz < 32 { sz = 32 }
    let p = heap_alloc(sz)
    return p
}
fn main() -> i32 {
    let p = make_dyn(1, 16, 16)
    if p == null { return 1 }
    mem_set_bytes(p, 0u8, 32)
    p[31] = 7u8
    let ok = (p[31] == 7u8)
    heap_free(p)
    if !ok { return 2 }
    return 0
}'

# Positive 2: hand-off to callee that frees on every path after branching (and null-guarded free wrapper)
expect_std_run_matrix "v26_2_1_1_b_handoff_free_after_branch" 'import std.mem
struct Req { id: u64, prio: i64, }
fn req_new() -> *Req {
    let mem = heap_alloc(sizeof(Req))
    if mem == null { return null as *Req }
    return mem as *Req
}
fn req_free_guarded(r: *Req) {
    if r != null { heap_free(r as *u8) }
}
fn req_send(r: *Req, reason: *const u8) -> i64 {
    if reason == null {
        req_free_guarded(r)
        return 0
    }
    let v = r.id as i64 + r.prio
    req_free_guarded(r)
    return v
}
fn request(gid: u64) -> i64 {
    let r = req_new()
    if r == null { return -2 }
    r.id = gid
    r.prio = 1
    return req_send(r, "x")
}
fn main() -> i32 {
    if request(41 as u64) != 42 { return 1 }
    return 0
}'

# Positive 3: callee freeing parameter only on false return; caller branches on return value
expect_std_run_matrix "v26_2_1_1_c_free_on_false_return" 'import std.mem
struct Req { id: u64, prio: i64, }
fn req_new() -> *Req {
    let mem = heap_alloc(sizeof(Req))
    if mem == null { return null as *Req }
    mem_set_bytes(mem, 0 as u8, sizeof(Req))
    return mem as *Req
}
fn req_check(r: *Req, limit: i64) -> bool {
    if limit < 0 {
        heap_free(r as *u8)
        return false
    }
    return true
}
fn request(gid: u64, limit: i64) -> i64 {
    let r = req_new()
    if r == null { return -2 }
    if !req_check(r, limit) { return -3 }
    r.id = gid
    r.prio = 1
    let v = r.id as i64 + r.prio
    heap_free(r as *u8)
    return v
}
fn main() -> i32 {
    if request(41 as u64, 5) != 42 { return 1 }
    if request(41 as u64, -1) != -3 { return 2 }
    return 0
}'

# Positive 4: realloc wrapper failure path frees old block without false double-free
expect_std_run_matrix "v26_2_1_1_d_realloc_failure_free_old" 'import std.mem
fn grow(p: *i64, n: i64) -> *i64 {
    let np = heap_realloc(p as *u8, n * 8) as *i64
    if np == null { return null as *i64 }
    return np
}
fn work(n: i64) -> i64 {
    let a = heap_alloc(64) as *i64
    if a == null { return -1 }
    a[0] = 7
    let b = grow(a, n)
    if b == null {
        heap_free(a as *u8)
        return -2
    }
    let v = b[0]
    heap_free(b as *u8)
    return v
}
fn main() -> i32 {
    if work(32) != 7 { return 1 }
    return 0
}'

# Positive 5: mutex-held writes after early unlock+return inside loop are not a data race
expect_std_run_matrix "v26_2_1_1_e_mutex_early_unlock_race" 'import std.mem
import std.sync
var g_mtx: Mutex
var g_n: i64 = 0
var g_total: i64 = 0
fn note(x: i64) -> bool {
    mutex_lock(&g_mtx)
    var i: i64 = 0
    while i < g_n {
        if i == x {
            mutex_unlock(&g_mtx)
            return false
        }
        i += 1
    }
    if g_n < 1000 { g_n += 1 }
    g_total += 1
    mutex_unlock(&g_mtx)
    return true
}
fn worker(ctx: *i64) {
    for k in 0..500 { note(k + 100000 * ctx[0]) }
}
fn main() -> i32 {
    var a: i64 = 1
    var b: i64 = 2
    var ta = thread_spawn[i64](worker, &a)
    var tb = thread_spawn[i64](worker, &b)
    let _ = thread_join(&ta)
    let _ = thread_join(&tb)
    if g_total != 1000 { return 1 }
    return 0
}'

# Negative 1a: real OOB write past a helper-returned sizeof(T) block is still caught
expect_std_err "v26_2_1_1_neg_a_helper_oob" "-O2 --mem-warnings-as-errors" "out-of-bounds" 'import std.mem
struct Req { a: i64, b: i64, }
fn req_new(tag: i32) -> *Req {
    let mem = heap_alloc(sizeof(Req))
    if mem == null { return null as *Req }
    return mem as *Req
}
fn main() -> i32 {
    let r = req_new(64 as i32)
    if r == null { return 1 }
    let p = r as *i64
    p[2] = 99
    heap_free(r as *u8)
    return 0
}'

# Negative 1b: real OOB write past a realloc wrapper with constant count is still caught
expect_std_err "v26_2_1_1_neg_a2_realloc_oob" "-O2 --mem-warnings-as-errors" "out-of-bounds" 'import std.mem
fn grow(p: *i64, n: i64) -> *i64 {
    let np = heap_realloc(p as *u8, n * 8) as *i64
    if np == null { return null as *i64 }
    return np
}
fn main() -> i32 {
    let a = heap_alloc(16) as *i64
    if a == null { return 1 }
    let b = grow(a, 4)
    if b == null { heap_free(a as *u8); return 2 }
    b[4] = 1
    heap_free(b as *u8)
    return 0
}'

# Negative 2: hand-off to callee that does not free on one path is still caught as a leak
expect_std_err "v26_2_1_1_neg_b_handoff_leak" "-O2 --mem-warnings-as-errors" "leak" 'import std.mem
struct Req { id: i64, }
fn req_new() -> *Req {
    let mem = heap_alloc(sizeof(Req))
    if mem == null { return null as *Req }
    return mem as *Req
}
fn req_send_leaky(r: *Req, flag: i64) -> i64 {
    if flag != 0 {
        heap_free(r as *u8)
        return 1
    }
    return r.id
}
fn run(flag: i64) -> i64 {
    let r = req_new()
    if r == null { return -1 }
    r.id = 7
    return req_send_leaky(r, flag)
}
fn main() -> i32 {
    if run(1) != 1 { return 1 }
    return 0
}'

# Negative 3: use after a callee that frees unconditionally (even after branching) is still caught as UAF
expect_std_err "v26_2_1_1_neg_c_uaf_after_free" "-O2 --mem-warnings-as-errors" "use-after-free" 'import std.mem
struct Req { id: i64, }
fn req_new() -> *Req {
    let mem = heap_alloc(sizeof(Req))
    if mem == null { return null as *Req }
    return mem as *Req
}
fn req_drop(r: *Req, flag: i64) -> i64 {
    if flag != 0 {
        heap_free(r as *u8)
        return 0
    }
    heap_free(r as *u8)
    return 1
}
fn run(flag: i64) -> i64 {
    let r = req_new()
    if r == null { return -1 }
    r.id = 5
    let _ = req_drop(r, flag)
    return r.id
}
fn main() -> i32 {
    let _ = run(0)
    return 0
}'

# Negative 4: freeing old block after a successful realloc wrapper is still caught as double-free
expect_std_err "v26_2_1_1_neg_d_dfree_after_ok_realloc" "-O2 --mem-warnings-as-errors" "double-free" 'import std.mem
fn grow(p: *i64, n: i64) -> *i64 {
    let np = heap_realloc(p as *u8, n * 8) as *i64
    if np == null { return null as *i64 }
    return np
}
fn work(n: i64) -> i64 {
    let a = heap_alloc(64) as *i64
    if a == null { return -1 }
    a[0] = 7
    let b = grow(a, n)
    if b == null {
        heap_free(a as *u8)
        return -2
    }
    heap_free(a as *u8)
    let v = b[0]
    heap_free(b as *u8)
    return v
}
fn main() -> i32 {
    let _ = work(16)
    return 0
}'

# Negative 5: write outside the lock (including after non-returning unlock branch) is still caught as data race
expect_std_err "v26_2_1_1_neg_e_race_outside_lock" "-O2 --mem-warnings-as-errors" "data race" 'import std.sync
var g_mtx: Mutex
var g_total: i64 = 0
fn bump(early: bool) {
    mutex_lock(&g_mtx)
    if early {
        mutex_unlock(&g_mtx)
    }
    g_total += 1
    if !early {
        mutex_unlock(&g_mtx)
    }
}
fn worker(ctx: *i64) {
    bump(ctx[0] != 0)
}
fn main() -> i32 {
    var a: i64 = 0
    var b: i64 = 1
    var ta = thread_spawn[i64](worker, &a)
    var tb = thread_spawn[i64](worker, &b)
    let _ = thread_join(&ta)
    let _ = thread_join(&tb)
    return 0
}'

# === v26.2.1.2 regressions (Bugs 1-6 positive & negative) ===

# Bug 1 Positive: helper-returned arena (region) blocks through helper chains never count as leaked/overwritten
expect_std_run_matrix "v26_2_1_2_bug1_arena_helper_chain" 'import std.mem
struct Parser { a: *Arena, pos: i64, }
struct Node { tag: i64, text: *u8, }
fn p_alloc_str(p: *Parser, n: i64) -> *u8 {
    let s = arena_push(p.a, n, 8)
    if s == null { return null as *u8 }
    s[0] = 65u8
    return s
}
fn p_alloc_node(p: *Parser) -> *Node {
    let m = arena_push(p.a, sizeof(Node), 8)
    if m == null { return null as *Node }
    let nd = m as *Node
    nd.tag = 0
    nd.text = null as *u8
    return nd
}
fn parse_value(p: *Parser, count: i64) -> *Node {
    var last: *Node = null as *Node
    for i in 0..count {
        let s = p_alloc_str(p, 16)
        if s == null { return null as *Node }
        let nd = p_alloc_node(p)
        if nd == null { return null as *Node }
        if i == 5 { return null as *Node }
        nd.tag = i + 1
        nd.text = s
        last = nd
    }
    return last
}
fn main() -> i32 {
    var a: Arena
    arena_init(&a, 4096)
    defer arena_destroy(&a)
    var p = Parser { a: &a, pos: 0 }
    let nd = parse_value(&p, 3)
    if nd == null || nd.tag != 3 || nd.text[0] != 65u8 { return 1 }
    let early = parse_value(&p, 8)
    if early != null { return 2 }
    return 0
}'

# Bug 1 Negative: real leak of a heap (not arena) block returned by a helper is still caught
expect_std_err "v26_2_1_2_neg1_heap_helper_leak" "-O2 --mem-warnings-as-errors" "memory leak" 'import std.mem
fn make_heap_str(n: i64) -> *u8 {
    let s = heap_alloc(n)
    if s == null { return null as *u8 }
    s[0] = 65u8
    return s
}
fn parse_bad(flag: i64) -> i64 {
    let s = make_heap_str(16)
    if s == null { return -1 }
    if flag != 0 { return -2 }
    let v = s[0] as i64
    heap_free(s)
    return v
}
fn main() -> i32 {
    let _ = parse_bad(1)
    return 0
}'

# Bug 2 Positive: constructor whose outer object owns an inner block + 2-hop close helper
expect_std_run_matrix "v26_2_1_2_bug2_owner_inner_state" 'import std.mem
struct GState { mainthread: *LState, limit: i64, }
struct LState { g: *GState, val: i64, }
fn le_newstate() -> *LState {
    let g = heap_alloc(sizeof(GState)) as *GState
    if g == null { return null as *LState }
    let L = heap_alloc(sizeof(LState)) as *LState
    if L == null {
        heap_free(g as *u8)
        return null as *LState
    }
    g.mainthread = L
    g.limit = 1024
    L.g = g
    L.val = 42
    return L
}
fn le_close_state(L: *LState) {
    let g = L.g
    let mt = g.mainthread
    heap_free(g as *u8)
    heap_free(mt as *u8)
}
fn le_close(L: *LState) {
    if L == null { return }
    le_close_state(L)
}
fn state_new() -> *LState {
    return le_newstate()
}
fn state_close(L: *LState) {
    le_close(L)
}
fn main() -> i32 {
    let L = state_new()
    if L == null { return 1 }
    let v = L.val + L.g.limit
    state_close(L)
    if v != 1066 { return 2 }
    return 0
}'

# Bug 2 Negative: inner block allocated in constructor that is never stored or freed is still caught
expect_std_err "v26_2_1_2_neg2_inner_block_leaked" "-O2 --mem-warnings-as-errors" "memory leak" 'import std.mem
struct Inner { x: i64, }
struct Outer { tag: i64, }
fn bad_new() -> *Outer {
    let g = heap_alloc(sizeof(Inner)) as *Inner
    if g == null { return null as *Outer }
    g.x = 7
    let o = heap_alloc(sizeof(Outer)) as *Outer
    if o == null {
        heap_free(g as *u8)
        return null as *Outer
    }
    o.tag = g.x
    return o
}
fn main() -> i32 {
    let o = bad_new()
    if o == null { return 1 }
    heap_free(o as *u8)
    return 0
}'

# Bug 3 Positive: objects kept in a dynamically indexed local pointer array (f_local_pointer_array)
expect_std_run_matrix "v26_2_1_2_bug3_local_pointer_array" 'import std.mem
struct Req { id: i64, }
fn req_new(id: i64) -> *Req {
    if id > 100 { return null as *Req }
    let m = heap_alloc(sizeof(Req))
    if m == null { return null as *Req }
    let r = m as *Req
    r.id = id
    return r
}
fn req_free(r: *Req) { if r != null { heap_free(r as *u8) } }
fn submit_all(first: i64, n: i64) -> i64 {
    var kids: [4]*Req
    for i in 0..4 { kids[i] = null as *Req }
    var nk: i64 = 0
    var k: i64 = 0
    while k < n && nk < 4 {
        let r = req_new(first + k)
        if r == null {
            for i in 0..nk { req_free(kids[i]) }
            return -1
        }
        kids[nk] = r
        nk += 1
        k += 1
    }
    var sum: i64 = 0
    for i in 0..nk {
        sum += kids[i].id
        req_free(kids[i])
    }
    return sum
}
fn main() -> i32 {
    if submit_all(1, 3) != 6 { return 1 }
    if submit_all(99, 3) != -1 { return 2 }
    return 0
}'

# Bug 3 Negative: constant array slot overwritten without freeing first allocation is still caught
expect_std_err "v26_2_1_2_neg3_array_slot_overwrite_leak" "-O2 --mem-warnings-as-errors" "memory leak" 'import std.mem
struct Req { id: i64, }
fn req_new(id: i64) -> *Req {
    let m = heap_alloc(sizeof(Req))
    if m == null { return null as *Req }
    let r = m as *Req
    r.id = id
    return r
}
fn bad_overwrite() -> i64 {
    var kids: [4]*Req
    kids[0] = req_new(1)
    if kids[0] == null { return -1 }
    kids[0] = req_new(2)
    if kids[0] == null { return -2 }
    let v = kids[0].id
    heap_free(kids[0] as *u8)
    return v
}
fn main() -> i32 {
    let _ = bad_overwrite()
    return 0
}'

# Bug 4 Positive: heap pointers stored in a struct pushed into a Vec by value (h_struct_pushed_into_vec)
expect_std_run_matrix "v26_2_1_2_bug4_struct_pushed_into_vec" 'import std.mem
import std.collections
struct Job { url: *u8, key: *u8, }
fn dup(n: i64) -> *u8 {
    let m = heap_alloc(n)
    if m == null { return null as *u8 }
    m[0] = 0 as u8
    return m
}
fn queue(jobs: *Vec[Job]) -> i64 {
    var job: Job
    job.url = dup(8)
    job.key = dup(8)
    let before = jobs.len
    if job.url != null && job.key != null { vec_push[Job](jobs, job) }
    if jobs.len == before {
        if job.url != null { heap_free(job.url) }
        if job.key != null { heap_free(job.key) }
        return -1
    }
    return 0
}
fn main() -> i32 {
    var jobs: Vec[Job]
    vec_init[Job](&jobs, 4)
    let rc = queue(&jobs)
    for i in 0..jobs.len {
        heap_free(jobs.data[i].url)
        heap_free(jobs.data[i].key)
    }
    vec_free[Job](&jobs)
    if rc != 0 { return 1 }
    return 0
}'

# Bug 4 Negative: container push that copies the struct and then frees the strings is caught
expect_std_err "v26_2_1_2_neg4_push_then_free_strings" "-O2 --mem-warnings-as-errors" "double-free\|use-after-free" 'import std.mem
import std.collections
struct Job { url: *u8, key: *u8, }
fn bad_push(jobs: *Vec[Job], j: Job) {
    vec_push[Job](jobs, j)
    if j.url != null { heap_free(j.url) }
    if j.key != null { heap_free(j.key) }
}
fn main() -> i32 {
    var jobs: Vec[Job]
    vec_init[Job](&jobs, 4)
    var job: Job
    job.url = heap_alloc(8)
    job.key = heap_alloc(8)
    if job.url == null || job.key == null {
        if job.url != null { heap_free(job.url) }
        if job.key != null { heap_free(job.key) }
        vec_free[Job](&jobs)
        return 1
    }
    job.url[0] = 1u8
    job.key[0] = 2u8
    bad_push(&jobs, job)
    heap_free(job.url)
    vec_free[Job](&jobs)
    return 0
}'

# Bug 5 Positive: idempotent free-and-null helper called on failure and again by caller (g_free_and_null_twice)
expect_std_run_matrix "v26_2_1_2_bug5_free_and_null_twice" 'import std.mem
struct Entry { text: *u8, files: *u8, n: i64, }
fn entry_free(e: *Entry) {
    if e.text != null { heap_free(e.text) }
    e.text = null as *u8
    if e.files != null { heap_free(e.files) }
    e.files = null as *u8
    e.n = 0
}
fn entry_set_files(e: *Entry, n: i64) -> bool {
    if n <= 0 { return true }
    e.files = heap_alloc(n)
    if e.files == null || n > 64 {
        entry_free(e)
        return false
    }
    e.n = n
    return true
}
fn add(n: i64) -> i64 {
    var e: Entry
    mem_set_bytes((&e) as *u8, 0 as u8, sizeof(Entry))
    e.text = heap_alloc(16)
    if e.text == null { return -2 }
    if !entry_set_files(&e, n) {
        entry_free(&e)
        return -1
    }
    let got = e.n
    entry_free(&e)
    return got
}
fn main() -> i32 {
    if add(8) != 8 { return 1 }
    if add(100) != -1 { return 2 }
    return 0
}'

# Bug 5 Negative: real second free when helper does NOT null the field is still caught
expect_std_err "v26_2_1_2_neg5_free_without_null_twice" "-O2 --mem-warnings-as-errors" "double-free" 'import std.mem
struct Entry { text: *u8, files: *u8, n: i64, }
fn entry_free_bad(e: *Entry) {
    if e.text != null { heap_free(e.text) }
    if e.files != null { heap_free(e.files) }
    e.n = 0
}
fn entry_set_files_bad(e: *Entry, n: i64) -> bool {
    if n <= 0 { return true }
    e.files = heap_alloc(n)
    if e.files == null || n > 64 {
        entry_free_bad(e)
        return false
    }
    e.n = n
    return true
}
fn add_bad(n: i64) -> i64 {
    var e: Entry
    mem_set_bytes((&e) as *u8, 0 as u8, sizeof(Entry))
    e.text = heap_alloc(16)
    if e.text == null { return -2 }
    if !entry_set_files_bad(&e, n) {
        entry_free_bad(&e)
        return -1
    }
    let got = e.n
    entry_free_bad(&e)
    return got
}
fn main() -> i32 {
    let _ = add_bad(100)
    return 0
}'

# Bug 6 Positive: loop index bounded by checked parameter + FFI copy from unknown-size callback pointer
expect_std_run_matrix "v26_2_1_2_bug6_bounded_loop_and_ffi_param" 'import std.mem
fn interleave(src: *const i64, n: i64) -> i64 {
    if n <= 0 || n > 8 { return -1 }
    var tmp: [8]i64
    var w: i64 = 0
    var a: i64 = 0
    var b: i64 = n / 2
    while w < n {
        if (w & 1) == 0 && a < n / 2 {
            tmp[w] = src[a]
            a += 1
        } else if b < n {
            tmp[w] = src[b]
            b += 1
        } else {
            tmp[w] = src[a]
            a += 1
        }
        w += 1
    }
    var sum: i64 = 0
    for i in 0..n { sum += tmp[i] }
    return sum
}
fn read_u32_at(base: *const u8, off: i64) -> u32 {
    var v: u32 = 0u32
    mem_move_bytes((&v) as *u8, base + off, 4)
    return v
}
fn main() -> i32 {
    var arr: [8]i64
    for i in 0..8 { arr[i] = i + 1 }
    if interleave(&arr[0], 6) != 21 { return 1 }
    var raw: [8]u8
    raw[4] = 42u8; raw[5] = 0u8; raw[6] = 0u8; raw[7] = 0u8
    if read_u32_at(&raw[0], 4) != 42u32 { return 2 }
    return 0
}'

# Bug 6 Negative: unbounded / over-bound loop index into stack array is still reported
expect_std_err "v26_2_1_2_neg6_unbounded_oob_index" "-O2 --mem-warnings-as-errors" "out-of-bounds\|out of bounds" 'fn bad_oob(n: i64) -> i64 {
    if n <= 0 || n > 16 { return -1 }
    var tmp: [8]i64
    let p = &tmp[0]
    var sum: i64 = 0
    var w: i64 = 0
    while w < n {
        p[w] = w + 1
        sum += p[w]
        w += 1
    }
    return sum
}
fn main() -> i32 {
    let _ = bad_oob(10)
    return 0
}'

rm -rf "$TMP"
echo "Static Memory Auditor Suite: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
