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
FICSHC="$ROOT/build/ficshc"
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

rm -rf "$TMP"
echo "Static Memory Auditor Suite: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
