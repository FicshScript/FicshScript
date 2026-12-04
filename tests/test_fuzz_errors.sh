#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Malformed-input and CLI diagnostic suite.
# Verifies ficshc rejects malformed inputs with exit 1 and no crashes.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FICSHC="$ROOT/build/ficshc"
TMPDIR="$ROOT/build/fuzz_tmp"
mkdir -p "$TMPDIR"

PASS=0
FAIL=0

check_reject() {
    name="$1"
    code="$2"
    src="$TMPDIR/case.fsc"
    out="$TMPDIR/case.out"
    printf "%s" "$code" > "$src"
    timeout 5 "$FICSHC" "$src" -o "$out" >/dev/null 2>&1
    rc=$?
    if [ "$rc" -eq 1 ]; then
        PASS=$((PASS + 1))
    else
        echo "FAIL [$name]: expected clean exit 1, got exit $rc (crash/hang/accept!)"
        FAIL=$((FAIL + 1))
    fi
}

check_cli_reject() {
    name="$1"
    shift
    timeout 5 "$FICSHC" "$@" >/dev/null 2>&1
    rc=$?
    if [ "$rc" -eq 1 ]; then
        PASS=$((PASS + 1))
    else
        echo "FAIL [CLI $name]: expected clean exit 1, got exit $rc"
        FAIL=$((FAIL + 1))
    fi
}

# 1. Lexer edge cases & truncation
check_reject "empty_file" ""
check_reject "unclosed_string" 'fn main() -> i64 { let s = "unterminated'
check_reject "unclosed_char" "fn main() -> i64 { let c = 'a"
check_reject "unclosed_block_comment" "/* never closed fn main() -> i64 { return 0 }"
check_reject "bad_escape_eof" 'fn main() -> i64 { let s = "abc\'
check_reject "stray_symbols" "@@@ ### $$$ %%%"
check_reject "truncated_hex" "fn main() -> i64 { return 0x }"

# 2. Parser truncation & malformed syntax
check_reject "truncated_fn_hdr" "fn main("
check_reject "truncated_fn_body" "fn main() -> i64 { let x = 1 + "
check_reject "unclosed_brace" "fn main() -> i64 { if true { return 1"
check_reject "extra_closing_brace" "fn main() -> i64 { return 0 } } }"
check_reject "missing_fn_name" "fn () -> i64 { return 0 }"
check_reject "missing_struct_body" "struct Foo"
check_reject "bad_enum_syntax" "enum E { 123 }"
check_reject "bad_match_empty" "fn main() -> i64 { match 1 { => } return 0 }"
check_reject "bad_generic_unclosed" "struct Box[T { x: T } fn main() -> i64 { return 0 }"
check_reject "bad_array_neg_size" "fn main() -> i64 { var a: [-5]i64; return 0 }"
check_reject "bad_cfg_expr" "@cfg(bad_key == 123) fn main() -> i64 { return 0 }"
check_reject "missing_import_file" "import nonexistent.module.xyz\nfn main() -> i64 { return 0 }"

# 3. Typechecker & semantic errors
check_reject "missing_return" "fn foo(x: i64) -> i64 { if x > 0 { return 1 } } fn main() -> i64 { return foo(0) }"
check_reject "wrong_arg_count" "fn add(a: i64, b: i64) -> i64 { return a + b } fn main() -> i64 { return add(1) }"
check_reject "type_mismatch_assign" "fn main() -> i64 { var x: i64 = 1; var p: *u8 = x; return 0 }"
check_reject "unknown_identifier" "fn main() -> i64 { return totally_undefined_var }"
check_reject "unknown_field" "struct S { a: i64 } fn main() -> i64 { var s: S; return s.nope }"
check_reject "bad_generic_arity" "struct Pair[A, B] { a: A, b: B } fn main() -> i64 { var p: Pair[i64]; return 0 }"
check_reject "deref_non_ptr" "fn main() -> i64 { let x: i64 = 5; return *x }"
check_reject "call_non_fn" "fn main() -> i64 { let x: i64 = 5; return x(1) }"
check_reject "baseline_rejects_avx2" "fn main() -> i64 { let v = f32x8.splat(1.0f32); return 0 }"
check_reject "baseline_rejects_popcnt" "fn main() -> i64 { return popcnt(42 as u64) as i64 }"

# 3b. Syscall hardware argument cap enforcement (>7 syscall args)
check_reject "too_many_syscall_args" "fn main() -> i64 { return syscall(1, 2, 3, 4, 5, 6, 7, 8) }"

# 3c. Existing-contract enforcement: let immutability, *const T safety, missing import
check_reject "let_mutate_scalar" "fn main() -> i64 { let x: i64 = 1; x = 2; return x }"
check_reject "let_mutate_compound" "fn main() -> i64 { let x: i64 = 1; x += 2; return x }"
check_reject "let_mutate_struct_field" "struct P { x: i64 } fn main() -> i64 { let p = P { x: 1 }; p.x = 2; return p.x }"
check_reject "const_ptr_write_idx" "fn f(p: *const i64) { p[0] = 1 } fn main() -> i64 { return 0 }"
check_reject "const_ptr_write_deref" "fn f(p: *const i64) { *p = 1 } fn main() -> i64 { return 0 }"
check_reject "const_ptr_write_arith" "fn f(p: *const i64) { (p + 1)[0] = 1 } fn main() -> i64 { return 0 }"
check_reject "const_ptr_drop_const" "fn f(p: *const i64) -> *i64 { return p } fn main() -> i64 { return 0 }"
check_reject "let_addr_drop_const" "fn f(p: *i64) { p[0] = 9 } fn main() -> i64 { let x: i64 = 1; f(&x); return x }"
check_reject "const_ptr_drop_const_via_void" "fn f(p: *const i64) -> *void { return p } fn main() -> i64 { return 0 }"
check_reject "let_addr_drop_const_via_void" "fn f(p: *void) { let m: *i64 = p; m[0] = 9 } fn main() -> i64 { let x: i64 = 1; f(&x); return x }"
check_reject "rodata_const_write" "const ARR: [2]i64 = [1, 2]\nfn main() -> i64 { ARR[0] = 9; return 0 }"
check_reject "missing_import_module" "import no.such.module\nfn main() -> i64 { return 0 }"

# 4. Static memory auditor definite errors
check_reject "audit_definite_leak" "@alloc extern \"libc.so.6\" fn malloc(n: i64) -> *u8\nfn main() -> i64 { let p = malloc(32); return 0 }"
check_reject "audit_double_free" "@alloc extern \"libc.so.6\" fn malloc(n: i64) -> *u8\n@free(0) extern \"libc.so.6\" fn free(p: *u8)\nfn main() -> i64 { let p = malloc(32); free(p); free(p); return 0 }"
check_reject "audit_uaf" "@alloc extern \"libc.so.6\" fn malloc(n: i64) -> *u8\n@free(0) extern \"libc.so.6\" fn free(p: *u8)\nfn main() -> i64 { let p = malloc(32); free(p); p[0] = 1 as u8; return 0 }"
check_reject "audit_stack_escape" "fn bad() -> *i64 { var x: i64 = 7; return &x } fn main() -> i64 { return 0 }"

# 5. CLI flag validation
check_cli_reject "unknown_flag" "--definitely-not-a-flag"
check_cli_reject "reserved_avx512" "--cpu=x86-64-v4" "tests/test_core.fsc"
check_cli_reject "unknown_cpu" "--cpu=pentium3" "tests/test_core.fsc"
check_cli_reject "unknown_target" "--target=arm64-darwin" "tests/test_core.fsc"
check_cli_reject "missing_o_arg" "-o"
check_cli_reject "no_input_files" "-O2"

rm -rf "$TMPDIR"
echo "Fuzz & Error Diagnostics Suite: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
