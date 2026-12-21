#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Language/CLI/Matrix/Cross-Target/Self-Host Suite (Suite 4)
# Continues on all failures and prints a comprehensive summary.

set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FICSHC="${FICSHC:-$ROOT/build/ficshc}"
WORK="$(mktemp -d /tmp/ficsh_matrix.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT

if [ ! -x "$FICSHC" ]; then
    echo "error: compiler not found at $FICSHC" >&2
    exit 1
fi
# The default-output test invokes the compiler from an isolated directory.
[[ "$FICSHC" = /* ]] || FICSHC="$PWD/$FICSHC"

PASS=0
FAIL=0

record_pass() { PASS=$((PASS + 1)); }
record_fail() {
    echo "FAIL [$1]: $2"
    FAIL=$((FAIL + 1))
}

check_reject() {
    local name="$1" code="$2"
    printf "%b" "$code" > "$WORK/rej.fsc"
    local out rc
    out=$(timeout 10 "$FICSHC" -I "$ROOT" "$WORK/rej.fsc" -o "$WORK/rej.bin" 2>&1)
    rc=$?
    if [ "$rc" -eq 1 ]; then
        record_pass
    else
        record_fail "REJECT $name" "expected exit 1, got rc=$rc: $(echo "$out" | head -n 2 | tr '\n' ' ')"
    fi
}

check_compile_run() {
    local name="$1" flags="$2" src="$3"
    local bin="$WORK/run_$(echo "$name" | tr ' /=:.' '_____')"
    local out rc
    out=$(timeout 30 "$FICSHC" -I "$ROOT" $flags "$src" -o "$bin" 2>&1)
    rc=$?
    if [ "$rc" -ne 0 ]; then
        record_fail "COMPILE $name" "rc=$rc: $(echo "$out" | head -n 3 | tr '\n' ' ')"
        return 1
    fi
    out=$(timeout 30 "$bin" 2>&1)
    rc=$?
    rm -f "$bin"
    if [ "$rc" -ne 0 ]; then
        record_fail "RUN $name" "rc=$rc: $(echo "$out" | head -n 3 | tr '\n' ' ')"
        return 1
    fi
    record_pass
    return 0
}

# =========================================================================
# 1. Negative language & typechecker rejection checks
# =========================================================================
check_reject "float_modulo" 'fn main() -> i64 { let x: f64 = 5.5 % 2.0; return x as i64 }\n'
check_reject "float_modulo_assign" 'fn main() -> i64 { var x: f64 = 5.5; x %= 2.0; return x as i64 }\n'
check_reject "simd_modulo" 'fn main() -> i64 { let a = f32x4.splat(5.0f32) % f32x4.splat(2.0f32); return a[0] as i64 }\n'
check_reject "break_outside_loop" 'fn main() -> i64 { break; return 0 }\n'
check_reject "continue_outside_loop" 'fn main() -> i64 { continue; return 0 }\n'
check_reject "invalid_offsetof" 'struct S { a: i64 }\nfn main() -> i64 { return offsetof(S, nope) }\n'
check_reject "let_uninit" 'fn main() -> i64 { let a: [2]i64; return a[0] }\n'
check_reject "let_struct_mutate" 'struct S { x: i64 }\nfn main() -> i64 { let s = S { x: 1 }; s.x = 2; return s.x }\n'
check_reject "pub_removed" 'pub fn main() -> i64 { return 0 }\n'
check_reject "static_removed" 'static var g: i64 = 0\nfn main() -> i64 { return g }\n'
check_reject "isize_removed" 'fn main() -> i64 { var x: isize = 0; return x as i64 }\n'
check_reject "usize_removed" 'fn main() -> i64 { var x: usize = 0 as u64; return x as i64 }\n'
check_reject "bare_inline_removed" '@inline fn f() -> i64 { return 1 }\nfn main() -> i64 { return f() }\n'
check_reject "bad_inline_arg" '@inline(maybe) fn f() -> i64 { return 1 }\nfn main() -> i64 { return f() }\n'
check_reject "else_comptime_if_removed" 'fn main() -> i64 { comptime if os == "windows" { return 1 } else comptime if os == "linux" { return 0 }; return 0 }\n'
check_reject "extern_unnamed_param" 'extern "libc.so.6" fn puts(*const u8) -> i32\nfn main() -> i64 { return 0 }\n'
check_reject "asm_cpuid_removed" 'fn main() -> i64 { var out: u64 = 0 as u64; asm { "cpuid" : "=a"(out) }; return out as i64 }\n'
check_reject "struct_missing_comma" 'struct P { x: i64 y: i64 }\nfn main() -> i64 { return 0 }\n'
check_reject "struct_semi_sep" 'struct P { x: i64; y: i64 }\nfn main() -> i64 { return 0 }\n'
check_reject "enum_missing_comma" 'enum E { A B }\nfn main() -> i64 { return 0 }\n'
check_reject "struct_lit_missing_comma" 'struct P { x: i64, y: i64 }\nfn main() -> i64 { let p = P { x: 1 y: 2 }; return p.x }\n'
check_reject "struct_lit_double_comma" 'struct P { x: i64, y: i64 }\nfn main() -> i64 { let p = P { x: 1,, y: 2 }; return p.x }\n'
check_reject "match_braceless_arm" 'fn main() -> i64 { var y: i64 = 0; match 1 { 1 => y = 2 _ => { y = 3 } }; return y }\n'
check_reject "unknown_attr" '@paked struct P { x: i64 }\nfn main() -> i64 { return 0 }\n'
check_reject "unknown_allow_cat" '@allow(mem_leek) fn main() -> i64 { return 0 }\n'
check_reject "unknown_abi" '@abi("cdecl") fn main() -> i64 { return 0 }\n'
check_reject "unknown_res_fail" 'extern "libc.so.6" fn open_x(p: *const u8) -> @acquire_res("fd", fail="bad") i32\nfn main() -> i64 { return 0 }\n'
check_reject "unknown_alloc_param" 'extern "libc.so.6" fn malloc(n: i64) -> @alloc("heap", nope) *u8\nfn main() -> i64 { return 0 }\n'
check_reject "unknown_writes_param" 'extern "libc.so.6" fn fill(@writes(missing) p: *u8, n: i64)\nfn main() -> i64 { return 0 }\n'
check_reject "conflict_free_and_realloc" 'extern "libc.so.6" fn r(@free p: *u8, n: i64) -> @realloc(p, n) *u8\nfn main() -> i64 { return 0 }\n'
check_reject "old_header_alloc_rejected" '@alloc extern "libc.so.6" fn malloc(n: i64) -> *u8\nfn main() -> i64 { return 0 }\n'
check_reject "misplaced_packed_on_fn" '@packed fn main() -> i64 { return 0 }\n'
check_reject "misplaced_inline_on_struct" '@inline(always) struct P { x: i64 }\nfn main() -> i64 { return 0 }\n'
check_reject "bad_fnptr_effect_attr" 'fn main() -> i64 { var f: fn(@bogus *u8); return 0 }\n'
check_reject "bad_fnptr_param_named_contract" 'fn main() -> i64 { var f: fn(@writes(len) *u8, i64); return 0 }\n'
check_reject "bad_fnptr_prefix_effect" 'fn main() -> i64 { var f: @free(0) fn(*u8); return 0 }\n'
check_reject "global_ptr_eq_zero" 'var g: *u8 = 0\nfn main() -> i64 { return 0 }\n'
check_reject "global_ptr_eq_int" 'var g: *u8 = 42\nfn main() -> i64 { return 0 }\n'
check_reject "global_arr_eq_zero" 'var g: [4]u8 = 0\nfn main() -> i64 { return 0 }\n'
check_reject "global_f64_eq_int" 'var g: f64 = 1\nfn main() -> i64 { return 0 }\n'

# Positive global init checks: recursive nested struct + array + f32 + null ptr
printf 'struct Inner { a: i32, b: [2]i16 }\nstruct Outer { tag: u8, inner: Inner, w: f32, p: *u8 }\nvar g_out: Outer = Outer { tag: 7 as u8, inner: Inner { a: 100 as i32, b: [3 as i16, 4 as i16] }, w: 2.5f32, p: null }\nvar g_f: f64 = 1.5\nfn main() -> i64 {\n    if g_out.tag != (7 as u8) { return 1 }\n    if g_out.inner.a != (100 as i32) { return 2 }\n    if g_out.inner.b[0] != (3 as i16) || g_out.inner.b[1] != (4 as i16) { return 3 }\n    if g_out.w != 2.5f32 { return 4 }\n    if g_out.p != null { return 5 }\n    if g_f != 1.5 { return 6 }\n    return 0\n}\n' > "$WORK/glob_rec_init.fsc"
if "$FICSHC" -I "$ROOT" "$WORK/glob_rec_init.fsc" -o "$WORK/glob_rec_init.bin" >/dev/null 2>&1 && "$WORK/glob_rec_init.bin"; then
    record_pass
else
    record_fail "global_recursive_struct_init" "compile or runtime failed"
fi

# Positive narrow-int SlotStore truncation parity (-O0 vs -O2 mem2reg)
printf '@inline(never) fn hide(x: i64) -> i64 { return x }\nfn main() -> i64 {\n    let x: i64 = hide(300)\n    var b: u8 = x as u8\n    if (b as i64) != 44 { return 1 }\n    b = hide(513) as u8\n    if (b as i64) != 1 { return 2 }\n    var s: i8 = hide(255) as i8\n    if (s as i64) != -1 { return 3 }\n    return 0\n}\n' > "$WORK/narrow_slot.fsc"
if "$FICSHC" -O0 "$WORK/narrow_slot.fsc" -o "$WORK/narrow_slot_o0" >/dev/null 2>&1 && "$WORK/narrow_slot_o0" && \
   "$FICSHC" -O2 "$WORK/narrow_slot.fsc" -o "$WORK/narrow_slot_o2" >/dev/null 2>&1 && "$WORK/narrow_slot_o2"; then
    record_pass
else
    record_fail "narrow_int_slotstore_mem2reg_parity" "-O0 vs -O2 mismatch"
fi

# Strict binary-op and variable-narrowing type checks
check_reject "strict_narrow_var_init" 'fn main() -> i64 { let x: i64 = 300; var b: u8 = x; return b as i64 }\n'
check_reject "strict_sign_mix_var" 'fn main() -> i64 { let x: i64 = 1; var u: u64 = x; return u as i64 }\n'
check_reject "strict_float_narrow_var" 'fn main() -> i64 { let x: f64 = 1.5; var f: f32 = x; return f as i64 }\n'
check_reject "strict_binop_add_mixed_int" 'fn main() -> i64 { let a: i64 = 1; let b: u64 = 2; return (a + b) as i64 }\n'
check_reject "strict_binop_cmp_mixed_int" 'fn main() -> i64 { let a: i32 = 1; let b: i64 = 2; if a < b { return 1 }; return 0 }\n'
check_reject "strict_binop_eq_mixed_float" 'fn main() -> i64 { let a: f32 = 1.0; let b: f64 = 1.0; if a == b { return 1 }; return 0 }\n'
check_reject "strict_binop_add_mixed_float" 'fn main() -> i64 { let a: f32 = 1.0; let b: f64 = 1.0; return (a + b) as i64 }\n'
check_reject "strict_binop_bitand_mixed" 'fn main() -> i64 { let a: u32 = 3; let b: u64 = 1; return (a & b) as i64 }\n'
check_reject "strict_compound_mixed" 'fn main() -> i64 { var a: u32 = 1; let b: i64 = 2; a += b; return a as i64 }\n'
check_reject "strict_bool_to_int" 'fn main() -> i64 { let ok: bool = true; var x: i64 = ok; return x }\n'

# String literals are *const u8: writes and implicit drops of const must be rejected
check_reject "str_lit_index_write" 'fn main() -> i64 { "hi"[0] = 65 as u8; return 0 }\n'
check_reject "str_lit_deref_write" 'fn main() -> i64 { *"hi" = 65 as u8; return 0 }\n'
check_reject "str_lit_to_mut_param" 'fn f(p: *u8) -> u8 { return p[0] }\nfn main() -> i64 { return f("hi") as i64 }\n'
check_reject "str_lit_to_mut_var" 'fn main() -> i64 { var p: *u8 = "hi"; return p[0] as i64 }\n'
printf 'fn first_byte(p: *const u8) -> u8 { return p[0] }\nfn main() -> i64 {\n    var buf: [4]u8\n    buf[0] = 66 as u8\n    if first_byte("A") != (65 as u8) { return 1 }\n    if first_byte(&buf[0]) != (66 as u8) { return 2 }\n    return 0\n}\n' > "$WORK/cstr_lit.fsc"
if "$FICSHC" -I "$ROOT" "$WORK/cstr_lit.fsc" -o "$WORK/cstr_lit.bin" >/dev/null 2>&1 && "$WORK/cstr_lit.bin"; then
    record_pass
else
    record_fail "str_lit_const_ptr_positive" "compile or runtime failed"
fi

# Integer literal suffixes and single-pass is_lit adaptation (positive + negative)
check_reject "lit_u8_overflow" 'fn main() -> i64 { var b: u8 = 300; return b as i64 }\n'
check_reject "lit_u8_negative" 'fn main() -> i64 { var b: u8 = -1; return b as i64 }\n'
check_reject "lit_i8_overflow" 'fn main() -> i64 { var s: i8 = 128; return s as i64 }\n'
check_reject "lit_i8_underflow" 'fn main() -> i64 { var s: i8 = -129; return s as i64 }\n'
check_reject "lit_i64_hi64" 'fn main() -> i64 { var x: i64 = 0xcbf29ce484222325; return x }\n'
check_reject "lit_let_hi64" 'fn main() -> i64 { let x = 0xcbf29ce484222325; return x as i64 }\n'
check_reject "lit_suf_i8_128" 'fn main() -> i64 { let x = 128i8; return x as i64 }\n'
check_reject "lit_suf_u8_256" 'fn main() -> i64 { let x = 256u8; return x as i64 }\n'
check_reject "lit_neg_unsigned_suf" 'fn main() -> i64 { let x = -1u8; return x as i64 }\n'
check_reject "lit_bad_int_suffix" 'fn main() -> i64 { let x = 42u128; return x as i64 }\n'
check_reject "lit_bad_flt_suffix" 'fn main() -> i64 { let x = 1.5u32; return x as i64 }\n'
check_reject "lit_tilde_unsigned" 'fn main() -> i64 { var x: u64 = ~15; return x as i64 }\n'
check_reject "lit_global_u8_ovf" 'var g: u8 = 300\nfn main() -> i64 { return g as i64 }\n'
check_reject "lit_global_i64_hi64" 'var g: i64 = 0xcbf29ce484222325\nfn main() -> i64 { return g }\n'
cat > "$WORK/lit_adapt.fsc" << 'EOF'
const C_U64 = 1u64
const C_I8 = -128i8
const C_UNTYPED = 200
struct S { a: u8, b: i8, c: f32, d: u64 }
fn take_narrow(x: u8, y: i8, z: f32, w: u64) -> i64 {
    if x != 255 { return 1 }
    if y != -128 { return 2 }
    if z != -1.5 { return 3 }
    if w != 0xcbf29ce484222325 { return 4 }
    return 0
}
fn ret_u8() -> u8 { return 250 }
fn ret_f32() -> f32 { return 2.25 }
fn main() -> i64 {
    let a = 0xFFu8
    let b = 0b1010_0101u8
    let c = -128i8
    let d = -32768i16
    let e = -2147483648i32
    let f = -9223372036854775808i64
    let g = 0xcbf29ce484222325u64
    let h = ~65535u64
    if a != 255 || b != 165 || c != -128 || d != -32768 || e != -2147483648 { return 10 }
    if f != -9223372036854775808 || g != 0xcbf29ce484222325 || (h & 65535) != 0 { return 11 }
    if C_U64 != 1 || C_I8 != -128 { return 12 }
    var u8v: u8 = C_UNTYPED
    if u8v != 200 { return 13 }
    var fv: f32 = 1.5
    var nfv: f32 = -1.5
    let fv2 = fv + 0.5
    if fv2 != 2.0 || nfv != -1.5 || ret_f32() != 2.25 { return 14 }
    var sh_u8: u8 = 10
    let sh_res = 1 << sh_u8
    if sh_res != 1024 { return 15 }
    let sh_u64 = 1u64 << 63
    let k_i64: i64 = 63
    if (sh_u64 >> k_i64) != 1 { return 16 }
    let s = S { a: 255, b: -128, c: -1.5, d: 0xcbf29ce484222325 }
    if take_narrow(s.a, s.b, s.c, s.d) != 0 { return 17 }
    if take_narrow(255, -128, -1.5, 0xcbf29ce484222325) != 0 { return 18 }
    if ret_u8() != 250 { return 19 }
    var ch: u8 = 'A'
    if ch != 'A' { return 20 }
    return 0
}
EOF
if "$FICSHC" -O0 "$WORK/lit_adapt.fsc" -o "$WORK/lit_adapt_o0" >/dev/null 2>&1 && "$WORK/lit_adapt_o0" && \
   "$FICSHC" -O2 "$WORK/lit_adapt.fsc" -o "$WORK/lit_adapt_o2" >/dev/null 2>&1 && "$WORK/lit_adapt_o2"; then
    record_pass
else
    record_fail "lit_suffix_and_adapt_positive" "compile or runtime failed"
fi

# Positive syntax checks: trailing commas + balanced multi-line defer
printf 'fn add_pair[T,](a: T, b: T,) -> T { return a + b }\nfn bump(p: *i64, d: i64,) { p[0] = p[0] + d }\nfn main() -> i64 {\n    var acc: i64 = 0\n    {\n        defer bump(\n            &acc,\n            add_pair[i64,](10, 32,),\n        )\n    }\n    if acc != 42 { return 1 }\n    return 0\n}\n' > "$WORK/punct_defer.fsc"
if "$FICSHC" -I "$ROOT" "$WORK/punct_defer.fsc" -o "$WORK/punct_defer.bin" >/dev/null 2>&1 && "$WORK/punct_defer.bin"; then
    record_pass
else
    record_fail "punct_trailing_comma_and_multiline_defer" "compile or runtime failed"
fi
check_reject "bad_inline_asm" 'fn main() -> i64 { asm { "not_an_insn" }; return 0 }\n'
check_reject "fnptr_effect_mismatch" 'extern "libc.so.6" fn malloc(n: i64) -> @alloc *u8\nfn main() -> i64 { let fp: fn(i64) -> *u8 = malloc; return 0 }\n'
printf 'import std.mem\nfn main() -> i64 {\n    let a: fn(i64) -> @alloc *u8 = heap_alloc\n    let d: fn(@free *u8) = heap_free\n    let p = a(32)\n    p[0] = 7\n    d(p)\n    return 0\n}\n' > "$WORK/fnptr_inline_eff.fsc"
if "$FICSHC" -I "$ROOT" --mem-warnings-as-errors "$WORK/fnptr_inline_eff.fsc" -o "$WORK/fnptr_inline_eff.bin" >/dev/null 2>&1 && "$WORK/fnptr_inline_eff.bin"; then
    record_pass
else
    record_fail "fnptr_inline_effect_positive" "compile or runtime failed"
fi

# loop + upgraded for (by, postfix rev, slice/array + *const T propagation)
check_reject "for_by_zero_rejected" 'fn main() -> i64 { for i in 0..10 by 0 { }; return 0 }\n'
check_reject "for_by_neg_rejected" 'fn main() -> i64 { for i in 0..10 by -2 { }; return 0 }\n'
check_reject "for_by_zero_i64_rejected" 'fn main() -> i64 { for i in 0..10 by 0i64 { }; return 0 }\n'
check_reject "for_range_ref_rejected" 'fn main() -> i64 { for &i in 0..10 { }; return 0 }\n'
check_reject "for_range_pair_rejected" 'fn main() -> i64 { for a, b in 0..10 { }; return 0 }\n'
check_reject "for_ref_const_rodata_write" 'const A: [3]i64 = [1, 2, 3]\nfn main() -> i64 { for &x in A { *x = 9 }; return 0 }\n'
check_reject "for_ref_let_arr_write" 'const C: [3]i64 = [1, 2, 3]\nfn main() -> i64 { let a: [3]i64 = C; for i, &x in a { *x = i }; return 0 }\n'
check_reject "for_non_iterable_rejected" 'fn main() -> i64 { let n: i64 = 5; for x in n { }; return 0 }\n'
check_reject "for_coll_by_rejected" 'fn main() -> i64 { var a: [3]i64; for x in a by 2 { }; return 0 }\n'
check_reject "loop_break_missing_return" 'fn f() -> i64 { loop { break } }\nfn main() -> i64 { return f() }\n'
check_reject "for_ref_stack_escape" 'fn bad() -> *i64 { var a: [3]i64; for &x in a { return x }; return null as *i64 }\nfn main() -> i64 { return (bad() != null) as i64 }\n'

cat > "$WORK/loop_for_pos.fsc" << 'EOF'
struct Pair { a: i64, b: i64 }
const CONST_ARR: [4]i64 = [10, 20, 30, 40]

fn find_loop(target: i64) -> i64 {
    var i: i64 = 0
    loop {
        if i == target { return i * 10 }
        i += 1
    }
}

fn dyn_step_check(s: i64) -> i64 {
    var acc: i64 = 0
    for i in 0..10 by s { acc = acc * 100 + (i + 1) }
    for i in 0..10 by s rev { acc = acc * 100 + (i + 1) }
    return acc
}

fn main() -> i64 {
    // 1. loop with return (no trailing return) and break/continue
    if find_loop(7) != 70 { return 1 }
    var lsum: i64 = 0
    var lk: i64 = 0
    loop {
        lk += 1
        if lk == 3 { continue }
        lsum += lk
        if lk == 5 { break }
    }
    if lsum != 12 { return 2 }

    // 2. Range by + postfix rev
    var seq1: i64 = 0
    for i in 0..10 by 2 { seq1 = seq1 * 10 + i }
    if seq1 != 2468 { return 3 }

    var seq2: i64 = 0
    for i in 0..10 by 8 rev { seq2 = seq2 * 100 + (i + 1) }
    // Expected: 8, 0 -> (9)*100 + 1 = 901
    if seq2 != 901 { return 4 }

    var seq3: i64 = 0
    for i in 0..5 rev { seq3 = seq3 * 10 + i }
    if seq3 != 43210 { return 5 }

    var seq4: i64 = 0
    for i in -5..5 by 3 rev { seq4 = seq4 * 100 + (i + 10) }
    // Expected: 4, 1, -2, -5 -> 14, 11, 8, 5
    if seq4 != 14110805 { return 6 }

    var cnt_one: i64 = 0
    for i in 0..1 by 8 rev { cnt_one += i + 10 }
    if cnt_one != 10 { return 7 }

    var cnt_empty: i64 = 0
    for i in 5..5 rev { cnt_empty += 1 }
    for i in 10..2 by 3 rev { cnt_empty += 1 }
    if cnt_empty != 0 { return 8 }

    // 3. Dynamic step (>0 and <=0)
    if dyn_step_check(0) != 0 { return 9 }
    if dyn_step_check(-4) != 0 { return 10 }
    // s=3: fwd 0,3,6,9 (1,4,7,10); rev 9,6,3,0 (10,7,4,1)
    if dyn_step_check(3) != 104071010070401 { return 11 }

    // 4. Contextual 'rev' and 'by' as ordinary variable names
    let rev: i64 = 3
    var rsum: i64 = 0
    for i in rev - 1..6 { rsum += i } // 2+3+4+5 = 14
    if rsum != 14 { return 12 }
    let by: i64 = 5
    var bseq: i64 = 0
    for i in 0..by by 2 rev { bseq = bseq * 10 + i } // 4, 2, 0
    if bseq != 420 { return 13 }

    // 5. Fixed array iteration (value, &ref, i, &ref, rev, const_arr, structs)
    var arr: [4]i64
    arr[0] = 1; arr[1] = 2; arr[2] = 3; arr[3] = 4
    var asum: i64 = 0
    for x in arr { asum = asum * 10 + x }
    if asum != 1234 { return 14 }
    var arev: i64 = 0
    for x in arr rev { arev = arev * 10 + x }
    if arev != 4321 { return 15 }

    for &x in arr { *x = *x * 2 }
    for i, &x in arr rev { *x = *x + i }
    // arr should be [2+0, 4+1, 6+2, 8+3] = [2, 5, 8, 11]
    if arr[0] != 2 || arr[1] != 5 || arr[2] != 8 || arr[3] != 11 { return 16 }

    var csum: i64 = 0
    for i, &x in CONST_ARR rev { csum += i * (*x) }
    // 3*40 + 2*30 + 1*20 + 0*10 = 200
    if csum != 200 { return 17 }

    let let_arr: [4]i64 = CONST_ARR
    var larr_sum: i64 = 0
    for &x in let_arr { larr_sum += *x }
    if larr_sum != 100 { return 18 }

    var pairs: [2]Pair
    pairs[0] = Pair { a: 3, b: 4 }
    pairs[1] = Pair { a: 5, b: 6 }
    var psum: i64 = 0
    for p in pairs rev { psum = psum * 100 + p.a * 10 + p.b }
    if psum != 5634 { return 19 }

    // 6. Slice iteration (subslice, rev, &ref, empty null slice)
    let sl = arr[1..4] // [5, 8, 11]
    var ssum: i64 = 0
    for i, x in sl rev { ssum = ssum * 100 + i * 10 + x }
    // i=2,x=11 -> 31; i=1,x=8 -> 18; i=0,x=5 -> 5 => 311805
    if ssum != 311805 { return 20 }

    for &x in sl { *x = *x + 1 }
    if arr[1] != 6 || arr[2] != 9 || arr[3] != 12 { return 21 }

    var empty_sl: []i64
    var ecnt: i64 = 0
    for x in empty_sl { ecnt += x + 1 }
    for x in empty_sl rev { ecnt += x + 1 }
    if ecnt != 0 { return 22 }

    return 0
}
EOF
if "$FICSHC" -O0 --memory=fast "$WORK/loop_for_pos.fsc" -o "$WORK/loop_for_o0" >/dev/null 2>&1 && "$WORK/loop_for_o0" && \
   "$FICSHC" -O2 --memory=fast "$WORK/loop_for_pos.fsc" -o "$WORK/loop_for_o2" >/dev/null 2>&1 && "$WORK/loop_for_o2" && \
   "$FICSHC" -O2 --memory=strict "$WORK/loop_for_pos.fsc" -o "$WORK/loop_for_st" >/dev/null 2>&1 && "$WORK/loop_for_st"; then
    record_pass
else
    record_fail "loop_and_for_positive" "compile or runtime failed"
fi

# @intrinsics, 11 @atomic_*, raw asm { db / dw }, and unified when ... else when
check_reject "unknown_at_intrinsic" 'fn main() -> i64 { return @not_an_intrinsic() }\n'
check_reject "old_atomic_load_removed" 'fn main() -> i64 { var x: i64 = 0; return atomic_load(&x) }\n'
check_reject "old_atomic_ord_removed" 'fn main() -> i64 { var x: i64 = 0; return atomic_load_ord(&x, 0) }\n'
check_reject "atomic_unknown_ordering" 'fn main() -> i64 { var x: i64 = 0; return @atomic_load(&x, bogus) }\n'
check_reject "atomic_load_release_bad" 'fn main() -> i64 { var x: i64 = 0; return @atomic_load(&x, release) }\n'
check_reject "atomic_store_acquire_bad" 'fn main() -> i64 { var x: i64 = 0; @atomic_store(&x, 1, acquire); return 0 }\n'
check_reject "atomic_cas_fail_stronger" 'fn main() -> i64 { var x: i64 = 0; var e: i64 = 0; let _ = @atomic_cas(&x, &e, 1, release, acquire); return 0 }\n'
check_reject "atomic_fence_relaxed_bad" 'fn main() -> i64 { @atomic_fence(relaxed); return 0 }\n'
check_reject "atomic_store_const_ptr_bad" 'fn f(p: *const i64) { @atomic_store(p, 1, release) }\nfn main() -> i64 { return 0 }\n'
check_reject "old_asm_pause_removed" 'fn main() -> i64 { asm { "pause" }; return 0 }\n'
check_reject "old_asm_rdtsc_removed" 'fn main() -> i64 { var t: u64 = 0; asm { "rdtsc" : "=a"(t) }; return t as i64 }\n'
check_reject "empty_asm_rejected" 'fn main() -> i64 { asm { }; return 0 }\n'
check_reject "asm_dw_on_x64_rejected" 'fn main() -> i64 { asm { dw 0xD503201F }; return 0 }\n'
check_reject "unclosed_top_when_rejected" 'when os == "linux" { fn main() -> i64 { return 0 }\n'
check_reject "legacy_cfg_removed" '@cfg(os == "linux")\nfn main() -> i64 { return 0 }\n'
check_reject "legacy_comptime_removed" 'fn main() -> i64 { comptime if os == "linux" { return 0 }; return 1 }\n'
check_reject "legacy_syscall_removed" 'fn main() -> i64 { return syscall(39) }\n'
check_reject "legacy_cpuid_removed" 'fn main() -> i64 { var r: [4]u32; return __cpuid(0, 0, &r[0]) }\n'
check_reject "legacy_xgetbv_removed" 'fn main() -> i64 { return __xgetbv(0) as i64 }\n'
check_reject "when_unknown_key_rejected" 'when bogus_key == "x" { fn main() -> i64 { return 0 } }\nfn main() -> i64 { return 0 }\n'
check_reject "when_non_string_val_rejected" 'when os == 123 { fn main() -> i64 { return 0 } }\nfn main() -> i64 { return 0 }\n'

cat > "$WORK/intrinsics_when_pos.fsc" << 'EOF'
when os == "windows" {
    import totally.nonexistent.win32.module
    const PLAT_TAG = 1
} else when os == "linux" {
    when arch == "x86_64" {
        const PLAT_TAG = 42
    } else {
        const PLAT_TAG = 43
    }
} else {
    const PLAT_TAG = 99
}

// Unprefixed sqrt, fma, syscall, and comptime are now ordinary user identifiers
fn sqrt(x: i64) -> i64 { return x + 100 }
fn fma(a: i64, b: i64, c: i64) -> i64 { return a * b + c }
fn syscall(x: i64) -> i64 { let comptime = x * 2; return comptime }

fn read_const_atomic(p: *const i64) -> i64 {
    return @atomic_load(p, acquire)
}

fn main() -> i64 {
    if PLAT_TAG != 42 { return 1 }
    if sqrt(5) != 105 || fma(3, 4, 5) != 17 || syscall(21) != 42 { return 2 }

    var st_tag: i64 = 0
    when os == "windows" {
        st_tag = 1
    } else when os == "linux" && arch == "x86_64" {
        st_tag = 77
    } else {
        st_tag = 2
    }
    if st_tag != 77 { return 3 }

    // Hardware intrinsics + raw asm { db }
    let t0 = @rdtsc()
    @pause()
    @nop()
    @mfence()
    @lfence()
    @sfence()
    asm { db 0x90, 0x90 }
    let t1 = @rdtsc()
    if t1 < t0 { return 4 }
    if @bswap64(0x0102030405060708u64) != 0x0807060504030201u64 { return 5 }
    if @bswap32(0x12345678u32) != 0x78563412u32 { return 6 }
    if @bsr(0x80u64) != 7u64 || @bsf(0x80u64) != 7u64 { return 7 }
    let sq = @sqrt(9.0)
    if sq < 2.999 || sq > 3.001 { return 8 }
    let sq32 = @sqrt(9.0f32)
    if sq32 < 2.999f32 || sq32 > 3.001f32 { return 9 }

    // All 11 @atomic_* intrinsics
    var cell: i64 = 10
    @atomic_store(&cell, 20, release)
    if read_const_atomic(&cell) != 20 { return 10 }
    if @atomic_xchg(&cell, 30, acq_rel) != 20 { return 11 }
    var exp: i64 = 30
    if !@atomic_cas(&cell, &exp, 40, seq_cst, acquire) { return 12 }
    if @atomic_cas_val(&cell, 40, 50, acq_rel, relaxed) != 40 { return 13 }
    if @atomic_fetch_add(&cell, 5, relaxed) != 50 { return 14 }
    if @atomic_fetch_sub(&cell, 3, relaxed) != 55 { return 15 }
    if @atomic_fetch_and(&cell, 0xF, relaxed) != 52 { return 16 } // 52 & 15 = 4
    if @atomic_fetch_or(&cell, 0x10, relaxed) != 4 { return 17 } // 4 | 16 = 20
    if @atomic_fetch_xor(&cell, 0x14, seq_cst) != 20 { return 18 } // 20 ^ 20 = 0
    @atomic_fence(seq_cst)
    if @atomic_load(&cell, relaxed) != 0 { return 19 }
    return 0
}

when os == "linux" {
    const TRAILING_EOF_WHEN = 1
}
EOF
if "$FICSHC" -O0 "$WORK/intrinsics_when_pos.fsc" -o "$WORK/iw_o0" >/dev/null 2>&1 && "$WORK/iw_o0" && \
   "$FICSHC" -O2 "$WORK/intrinsics_when_pos.fsc" -o "$WORK/iw_o2" >/dev/null 2>&1 && "$WORK/iw_o2"; then
    record_pass
else
    record_fail "intrinsics_atomics_and_when_positive" "compile or runtime failed"
fi
printf 'fn main() -> i64 { asm { dw 0xD503201F, 0xD503201F }; return 0 }\n' > "$WORK/asm_dw_a64.fsc"
if "$FICSHC" -O2 --target=aarch64-linux "$WORK/asm_dw_a64.fsc" -o "$WORK/asm_dw_a64.bin" >/dev/null 2>&1; then
    record_pass
else
    record_fail "asm_dw_aarch64_positive" "failed to cross-compile raw asm { dw }"
fi

# =========================================================================
# 2. All 18 -Wno-mem-* flags + -Wno-mem-all + @allow(...)
# =========================================================================
LEAK_HDR='extern "libc.so.6" fn malloc(n: i64) -> @alloc *u8
extern "libc.so.6" fn free(@free p: *u8)
'
check_wno() {
    local cat="$1" code="$2"
    printf "%s\n%b\n" "$LEAK_HDR" "$code" > "$WORK/wno.fsc"
    local out rc
    out=$("$FICSHC" -I "$ROOT" "-Wno-mem-${cat}" --mem-warnings-as-errors "$WORK/wno.fsc" -o "$WORK/wno.bin" 2>&1)
    rc=$?
    if [ "$rc" -eq 0 ]; then
        record_pass
    else
        record_fail "WNO-MEM-$cat" "rc=$rc: $(echo "$out" | head -n 2 | tr '\n' ' ')"
    fi
}

check_wno "leak" 'fn main() -> i64 { let p = malloc(16); return 0 }'
check_wno "uaf" 'fn main() -> i64 { let p = malloc(16); free(p); return p[0] as i64 }'
check_wno "double-free" 'fn main() -> i64 { let p = malloc(16); free(p); free(p); return 0 }'
check_wno "escape" 'fn bad() -> *i64 { var x: i64 = 1; return &x } fn main() -> i64 { return 0 }'
check_wno "null" 'fn main() -> i64 { let p: *i64 = null as *i64; return p[0] }'
check_wno "oob" 'fn main() -> i64 { var a: [4]i64; return a[4] }'
check_wno "unchecked-alloc" 'fn main() -> i64 { let p = malloc(16); p[0] = 1 as u8; free(p); return 0 }'
check_wno "uninit" 'fn main() -> i64 { let p = malloc(16); let v = p[0] as i64; free(p); return v }'
check_wno "alloc-overflow" 'fn main() -> i64 { let p = malloc(-16); if p != null { free(p) }; return 0 }'
check_wno "interior-free" '@allow(mem_leak)\nfn main() -> i64 { let p = malloc(32); free(p + 8); return 0 }'
check_wno "ptr-int-cast" 'fn main() -> i64 { let p = (12345 as u64) as *u8; return p[0] as i64 }'
check_wno "alloc-mismatch" 'import std.mem\nfn main() -> i64 { let p = malloc(16); heap_free(p); return 0 }'
check_wno "ffi" 'extern "libc.so.6" fn strcpy(d: *u8, s: *const u8) -> *u8\nfn main() -> i64 { var b: [4]u8; let _ = strcpy(&b[0], "toolong"); return 0 }'
check_wno "resource" 'import std.os\nfn main() -> i64 { let fd = os_open("/dev/null", OS_O_RDONLY, 0); return 0 }'
check_wno "lock" 'import std.sync\nfn main() -> i64 { var m: Mutex; mutex_lock(&m); return 0 }'
check_wno "concurrent" 'import std.sync\nfn w(p: *i64) {}\n@allow(mem_resource)\nfn main() -> i64 { var x: i64 = 0; let t = thread_spawn[i64](w, &x); return 0 }'
check_wno "race" 'import std.sync\nvar g: i64 = 0\nfn w(p: *i64) { g += 1 }\nfn main() -> i64 { var x: i64 = 0; var t1 = thread_spawn[i64](w, &x); var t2 = thread_spawn[i64](w, &x); let _ = thread_join(&t1); let _ = thread_join(&t2); return 0 }'
check_wno "indirect-call" 'fn f(p: *u8) {}\n@allow(mem_leak)\nfn main() -> i64 { let fp: fn(*u8) = f; let p = malloc(16); fp(p); return 0 }'
check_wno "all" 'fn main() -> i64 { let p = malloc(16); free(p); free(p); return p[0] as i64 }'

# =========================================================================
# 3. --single-threaded runtime execution, --fast-math, --shared strict+, CLI dumps
# =========================================================================
for mode in off fast strict provenance; do
    check_compile_run "st_${mode}_std_full" "--single-threaded -O2 --memory=$mode" "$ROOT/tests/test_std_full.fsc"
    check_compile_run "st_${mode}_ra" "--single-threaded -O2 --memory=$mode" "$ROOT/tests/test_ra_pressure.fsc"
done

check_compile_run "fast_math_std_full" "-O3 --fast-math" "$ROOT/tests/test_std_full.fsc"
check_compile_run "fast_math_std_ext" "-O3 --fast-math" "$ROOT/tests/test_std_extended.fsc"

# CPU feature positive test (v2 / v3)
if grep -q "sse4_2" /proc/cpuinfo 2>/dev/null && grep -q "popcnt" /proc/cpuinfo 2>/dev/null; then
    check_compile_run "cpu_v2_features" "-O2 --cpu=x86-64-v2" "$ROOT/tests/test_cpu_features.fsc"
fi
if grep -q "avx2" /proc/cpuinfo 2>/dev/null && grep -q "fma" /proc/cpuinfo 2>/dev/null; then
    check_compile_run "cpu_v3_features" "-O2 --cpu=x86-64-v3" "$ROOT/tests/test_cpu_features.fsc"
fi

# Language/codegen edges + RA pressure across opt levels
for opt in -O0 -O1 -O2 -O3 -Os -Oz; do
    check_compile_run "ra_pressure_${opt}" "$opt --memory=fast" "$ROOT/tests/test_ra_pressure.fsc"
    check_compile_run "lang_edges_${opt}" "$opt --memory=fast" "$ROOT/tests/test_lang_codegen_edges.fsc"
done

# std.sync try-lock & init error-return false-positive / runtime-trap check
check_compile_run "sync_try_edges_fast_audit" "-O2 --memory=fast" "$ROOT/tests/test_std_sync_try_edges.fsc"
check_compile_run "sync_try_edges_fast_noaudit" "-O2 --memory=fast --no-mem-audit" "$ROOT/tests/test_std_sync_try_edges.fsc"
check_compile_run "sync_try_edges_off" "-O2 --memory=off --no-mem-audit" "$ROOT/tests/test_std_sync_try_edges.fsc"

# --shared .so under strict, provenance, tsan, full + C dlopen/dlsym
cat > "$WORK/sh_lib.fsc" << 'EOF'
import std.mem
@export
fn sh_compute(n: i64) -> i64 {
    let p = heap_alloc_zeroed(n * 8) as *i64
    if p == null { return -1 }
    for i in 0..n { p[i] = i + 1 }
    var s: i64 = 0
    for i in 0..n { s += p[i] }
    heap_free(p as *u8)
    return s
}
EOF
if command -v gcc >/dev/null 2>&1; then
    cat > "$WORK/sh_host.c" << 'EOF'
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
int main(int argc, char **argv) {
    void *h = dlopen(argv[1], RTLD_NOW);
    if (!h) { fprintf(stderr, "dlopen: %s\n", dlerror()); return 1; }
    int64_t (*fn)(int64_t) = (int64_t (*)(int64_t))dlsym(h, "sh_compute");
    if (!fn || fn(50) != 1275) return 2;
    dlclose(h);
    return 0;
}
EOF
    gcc -O2 "$WORK/sh_host.c" -ldl -o "$WORK/sh_host"
    for mode in strict provenance tsan full; do
        if "$FICSHC" -I "$ROOT" -O2 --shared "--memory=$mode" "$WORK/sh_lib.fsc" -o "$WORK/libsh_${mode}.so" >"$WORK/sh.log" 2>&1; then
            if timeout 15 "$WORK/sh_host" "$WORK/libsh_${mode}.so" >>"$WORK/sh.log" 2>&1; then
                record_pass
            else
                record_fail "SHARED-RUN $mode" "rc=$?: $(head -n 2 "$WORK/sh.log" | tr '\n' ' ')"
            fi
        else
            record_fail "SHARED-COMPILE $mode" "$(head -n 2 "$WORK/sh.log" | tr '\n' ' ')"
        fi
    done
fi

# Mach-O --install-name & --sign-id verification
if "$FICSHC" -I "$ROOT" --target=aarch64-macos --cpu=apple-m1 --shared --install-name @rpath/libcustom.dylib --sign-id com.ficsh.custom -O2 "$WORK/sh_lib.fsc" -o "$WORK/libcustom.dylib" >"$WORK/mac_flags.log" 2>&1; then
    if python3 - "$WORK/libcustom.dylib" << 'PY'
import sys
data = open(sys.argv[1], "rb").read()
assert b"@rpath/libcustom.dylib" in data, "missing install-name"
assert b"com.ficsh.custom" in data, "missing sign-id"
PY
    then
        record_pass
    else
        record_fail "MACHO-INSTALL-SIGN-ID" "strings missing from dylib"
    fi
else
    record_fail "MACHO-INSTALL-SIGN-ID" "compile failed: $(head -n 2 "$WORK/mac_flags.log")"
fi

# Win64 --emit=obj relocatable COFF objects (main-less, scalar @export)
cat > "$WORK/obj_lib.fsc" << 'EOF'
when output == "shared" {
    @export
    @abi("win64")
    fn obj_add(a: i64, b: i64) -> i64 { return a + b }
}
EOF
mkdir -p "$WORK/obj_default"
if (cd "$WORK/obj_default" && timeout 10 "$FICSHC" -I "$ROOT" -O2 --target=x86_64-windows --emit=obj "$WORK/obj_lib.fsc" >/dev/null 2>&1) && [ -f "$WORK/obj_default/a.obj" ]; then
    record_pass
else
    record_fail "EMIT-OBJ-DEFAULT-A-OBJ" "expected a.obj in isolated working directory"
fi
if "$FICSHC" -I "$ROOT" -O2 --target=x86_64-windows --emit=obj "$WORK/obj_lib.fsc" -o "$WORK/obj_explicit.obj" >/dev/null 2>&1 && cmp -s "$WORK/obj_default/a.obj" "$WORK/obj_explicit.obj"; then
    record_pass
else
    record_fail "EMIT-OBJ-EXPLICIT-O" "explicit -o output differs from default a.obj"
fi
if python3 -c "import sys; sys.exit(0 if open(sys.argv[1], 'rb').read(2) == b'\x64\x86' else 1)" "$WORK/obj_explicit.obj"; then
    record_pass
else
    record_fail "EMIT-OBJ-COFF-MACHINE" "first two bytes are not the little-endian AMD64 machine id 0x8664"
fi
if command -v objdump >/dev/null 2>&1; then
    objdump_info=$(objdump -t "$WORK/obj_explicit.obj" 2>&1)
    if printf '%s' "$objdump_info" | grep -q 'file format pe-x86-64' && printf '%s' "$objdump_info" | grep -q 'obj_add'; then
        record_pass
    else
        record_fail "EMIT-OBJ-OBJDUMP-SYMBOL" "objdump did not report pe-x86-64 format and obj_add symbol"
    fi
fi
rm -f "$WORK/obj_check.obj"
if "$FICSHC" -I "$ROOT" --target=x86_64-windows --emit=obj --check "$WORK/obj_lib.fsc" -o "$WORK/obj_check.obj" >/dev/null 2>&1 && [ ! -e "$WORK/obj_check.obj" ]; then
    record_pass
else
    record_fail "EMIT-OBJ-CHECK-NO-FILE" "--check should succeed without writing an object file"
fi
check_obj_reject() {
    local name="$1" expect="$2"; shift 2
    local out rc obj="$WORK/$name.obj"
    out=$(timeout 10 "$FICSHC" -I "$ROOT" "$@" "$WORK/obj_lib.fsc" -o "$obj" 2>&1)
    rc=$?
    if [ "$rc" -eq 1 ] && [ ! -e "$obj" ] && [[ "$out" == *"$expect"* ]]; then
        record_pass
    else
        record_fail "EMIT-OBJ-REJECT $name" "rc=$rc expected '$expect': $(echo "$out" | head -n 2 | tr '\n' ' ')"
    fi
}
check_obj_reject "non_windows_default" "--emit=obj is only supported" --emit=obj
for target in x86_64-linux aarch64-linux aarch64-android x86_64-macos aarch64-macos; do
    check_obj_reject "$target" "--emit=obj is only supported" --target="$target" --emit=obj
done
check_obj_reject "unknown_mode" "unknown --emit mode" --target=x86_64-windows --emit=elf
check_obj_reject "empty_mode" "unknown --emit mode" --target=x86_64-windows --emit=
check_obj_reject "shared_first" "--emit=obj cannot be combined with --shared" --target=x86_64-windows --shared --emit=obj
check_obj_reject "shared_second" "--emit=obj cannot be combined with --shared" --target=x86_64-windows --emit=obj --shared
check_obj_reject "gpu_emit_first" "--emit=obj cannot be combined with --gpu-emit-only" --target=x86_64-windows --gpu-emit-only --emit=obj
check_obj_reject "gpu_emit_second" "--emit=obj cannot be combined with --gpu-emit-only" --target=x86_64-windows --emit=obj --gpu-emit-only

# Introspection flags & --opt-report proof-elision assertion
for flag in "--dump-ir=pre" "--dump-ir=all" "--dump-asm" "-h" "--help" "-V" "--version"; do
    if [ "$flag" = "-h" ] || [ "$flag" = "--help" ] || [ "$flag" = "-V" ] || [ "$flag" = "--version" ]; then
        if "$FICSHC" "$flag" >"$WORK/cli.log" 2>&1; then record_pass; else record_fail "CLI $flag" "rc=$?"; fi
    else
        if "$FICSHC" -I "$ROOT" -O2 "$flag" "$ROOT/tests/test_core.fsc" -o "$WORK/cli.bin" >"$WORK/cli.log" 2>&1; then
            record_pass
        else
            record_fail "CLI $flag" "rc=$?"
        fi
    fi
done

OPT_RPT=$("$FICSHC" -I "$ROOT" -O2 --memory=fast --opt-report "$ROOT/benchmarks/bench_matmul.fsc" -o "$WORK/mm_rpt" 2>&1)
if echo "$OPT_RPT" | grep -qE "Proof-elide.* [1-9]"; then
    record_pass
else
    record_fail "OPT-REPORT-PROOF-ELIDE" "expected non-zero proof elisions in: $(echo "$OPT_RPT" | grep -i proof | tr '\n' ' ')"
fi

# --opt-report store-forwarding hazard counter: always printed; zero for a program that copies no aggregate
if echo "$OPT_RPT" | grep -qE "STLF hazards \(x86-64\) +: [0-9]+"; then
    record_pass
else
    record_fail "OPT-REPORT-STLF-LINE" "missing 'STLF hazards (x86-64)' line in: $(echo "$OPT_RPT" | tail -n 4 | tr '\n' ' ')"
fi
printf 'fn main() -> i64 { return 0 }\n' > "$WORK/stlf_none.fsc"
STLF_RPT=$("$FICSHC" -I "$ROOT" -O2 --memory=fast --opt-report "$WORK/stlf_none.fsc" -o "$WORK/stlf_none.bin" 2>&1)
if echo "$STLF_RPT" | grep -qE "STLF hazards \(x86-64\) +: 0$"; then
    record_pass
else
    record_fail "OPT-REPORT-STLF-ZERO" "expected 0 hazards for an empty main in: $(echo "$STLF_RPT" | grep -i stlf | tr '\n' ' ')"
fi

# --mem-strict-static audit on self-contained provably safe code
cat > "$WORK/strict_st.fsc" << 'EOF'
fn sum_local(n: i64) -> i64 {
    var a: [4]i64
    a[0] = 1; a[1] = 2; a[2] = 3; a[3] = 4
    var s: i64 = 0
    if n >= 0 && n < 4 { s = a[n] }
    return s + a[0] + a[3]
}
fn main() -> i64 { return sum_local(2) - 8 }
EOF
out=$("$FICSHC" -I "$ROOT" -O2 --mem-strict-static "$WORK/strict_st.fsc" -o "$WORK/strict_st.bin" 2>&1)
rc=$?
if [ "$rc" -eq 0 ]; then
    record_pass
else
    record_fail "MEM-STRICT-STATIC self_contained" "rc=$rc: $(echo "$out" | head -n 3 | tr '\n' ' ')"
fi

# =========================================================================
# 4. Extended S4 (stress_opt_adversary across fast/provenance/tsan/full + dead uninit read)
# =========================================================================
for mode in fast provenance tsan full; do
    if "$FICSHC" -I "$ROOT" -O2 "--memory=$mode" --no-mem-audit "$ROOT/tests/mem_stress/stress_opt_adversary.fsc" -o "$WORK/s4_${mode}" >"$WORK/s4.log" 2>&1; then
        # Clean control
        c_out=$("$WORK/s4_${mode}" 0 2>&1)
        if [ "$c_out" = "14304" ]; then record_pass; else record_fail "S4-CLEAN $mode" "got '$c_out'"; fi
        # Cases applicable to mode (case 1 UAF, case 3/4/5/8 heap OOB/UAF, case 7 ovf, case 9 CFI in strict+)
        for cid in 1 3 4 5 7 8 9; do
            if [ "$mode" = "fast" ] && [ "$cid" != "7" ]; then continue; fi
            if [ "$mode" = "tsan" ] && [ "$cid" != "7" ]; then continue; fi
            timeout 10 "$WORK/s4_${mode}" "$cid" >/dev/null 2>&1
            rc=$?
            if [ "$rc" -eq 134 ]; then record_pass; else record_fail "S4-TRAP $mode cid=$cid" "expected 134, got $rc"; fi
        done
    else
        record_fail "S4-COMPILE $mode" "$(head -n 2 "$WORK/s4.log")"
    fi
done

# Truly dead uninit read (no sink_i64) must still trap in strict at -O2/-O3
cat > "$WORK/dead_uninit.fsc" << 'EOF'
import std.mem
fn main() -> i64 {
    let p = heap_alloc(64)
    let _ = p[19] as i64
    heap_free(p)
    return 0
}
EOF
for opt in -O0 -O2 -O3; do
    if "$FICSHC" -I "$ROOT" "$opt" --memory=strict --no-mem-audit "$WORK/dead_uninit.fsc" -o "$WORK/du_${opt}" 2>/dev/null; then
        timeout 10 "$WORK/du_${opt}" >/dev/null 2>&1
        rc=$?
        if [ "$rc" -eq 134 ]; then record_pass; else record_fail "DEAD-UNINIT-DCE $opt" "expected 134, got $rc"; fi
    else
        record_fail "DEAD-UNINIT-COMPILE $opt" "compile error"
    fi
done

# =========================================================================
# 5. Extended S5 (ficshc_strict & ficshc_provenance self-hosting + cross-targets)
#    & Self-host fixpoint across -O0, -O3, -Os, -Oz
# =========================================================================
COMP_SRCS="$ROOT/compiler/ficshc.fsc"

for mode in strict provenance; do
    out=$("$FICSHC" -O2 "--memory=$mode" --mem-warnings-as-errors $COMP_SRCS -o "$WORK/ficshc_${mode}" 2>&1)
    rc=$?
    if [ "$rc" -ne 0 ]; then
        record_fail "S5-BUILD-$mode" "rc=$rc: $(echo "$out" | head -n 3 | tr '\n' ' ')"
        continue
    fi
    record_pass
    # Self-host the 21-file compiler using ficshc_strict / ficshc_provenance!
    out=$(timeout 60 "$WORK/ficshc_${mode}" -O2 --memory=fast $COMP_SRCS -o "$WORK/ficshc_from_${mode}" 2>&1)
    rc=$?
    if [ "$rc" -eq 0 ]; then record_pass; else record_fail "S5-SELFHOST-$mode" "rc=$rc: $(echo "$out" | head -n 3 | tr '\n' ' ')"; fi
    # Also exercise cross-target, autovec, and AVX2 codegen under strict compiler
    if [ "$mode" = "strict" ]; then
        for xtgt in "--target=aarch64-linux" "--target=x86_64-windows" "--target=aarch64-macos --cpu=apple-m1" "--cpu=x86-64-v3"; do
            t_src="$ROOT/tests/test_autovec.fsc"
            if [ "$xtgt" = "--cpu=x86-64-v3" ]; then t_src="$ROOT/tests/test_avx2.fsc"; fi
            out=$(timeout 30 "$WORK/ficshc_strict" -I "$ROOT" -O2 $xtgt "$t_src" -o "$WORK/s5_xtgt.out" 2>&1)
            rc=$?
            if [ "$rc" -eq 0 ]; then record_pass; else record_fail "S5-STRICT-XTARGET ($xtgt)" "rc=$rc: $(echo "$out" | head -n 2 | tr '\n' ' ')"; fi
        done
    fi
done

# Self-host stage2 == stage3 fixpoint across -O0, -O3, -Os, -Oz
for opt in -O0 -O3 -Os -Oz; do
    if "$FICSHC" "$opt" --memory=fast $COMP_SRCS -o "$WORK/sh_s2_${opt}" 2>"$WORK/sh_fp.log" && \
       "$WORK/sh_s2_${opt}" "$opt" --memory=fast $COMP_SRCS -o "$WORK/sh_s3_${opt}" 2>>"$WORK/sh_fp.log" && \
       cmp -s "$WORK/sh_s2_${opt}" "$WORK/sh_s3_${opt}"; then
        record_pass
    else
        record_fail "SELFHOST-FIXPOINT $opt" "failed or stage2 != stage3: $(head -n 2 "$WORK/sh_fp.log" | tr '\n' ' ')"
    fi
    rm -f "$WORK/sh_s2_${opt}" "$WORK/sh_s3_${opt}"
done

# =========================================================================
# 6. Pairwise (opt, mode) matrix on core tests
# =========================================================================
PAIRS="-O0:strict -O0:tsan -O1:provenance -O2:full -O3:strict -O3:provenance -Os:fast -Os:strict -Oz:strict -Oz:off"
CORE_TESTS="test_core.fsc test_full_lang.fsc test_abi_generics.fsc test_ir_opts.fsc test_struct_copy_layouts.fsc test_internal_abi.fsc test_ra_pressure.fsc test_std_extended.fsc test_mt_litmus.fsc"
for tc in $CORE_TESTS; do
    for pair in $PAIRS; do
        opt="${pair%%:*}"
        mode="${pair#*:}"
        check_compile_run "MATRIX_${tc}_${opt}_${mode}" "$opt --memory=$mode" "$ROOT/tests/$tc" >/dev/null || true
    done
done

# =========================================================================
# 7. Cross-target compile + AArch64 disassembly/errata audit + Win64 Wine execution
# =========================================================================
ARM_TESTS="test_ir_opts.fsc test_autovec.fsc test_lang_codegen_edges.fsc test_struct_copy_layouts.fsc test_internal_abi.fsc test_ra_pressure.fsc test_std_extended.fsc"
for tc in $ARM_TESTS; do
    for cpu in baseline lse; do
        for mode in fast strict provenance; do
            outp="$WORK/a64_${tc}_${cpu}_${mode}"
            if "$FICSHC" -I "$ROOT" -O2 --target=aarch64-linux "--cpu=$cpu" "--memory=$mode" "$ROOT/tests/$tc" -o "$outp" 2>"$WORK/a64.log"; then
                record_pass
                if [ "$cpu" = "baseline" ] && command -v llvm-objdump >/dev/null 2>&1; then
                    llvm-objdump -d "$outp" > "$WORK/a64.dis" 2>/dev/null
                    bad_a64=0
                    if [ "$mode" = "fast" ] && grep -iE '<unknown>|\.word|\.inst|udf' "$WORK/a64.dis" >/dev/null; then bad_a64=1; fi
                    if grep -wE 'x18|w18' "$WORK/a64.dis" >/dev/null || \
                       grep -E '[[:space:]](cas|casa|casl|casal|swp|swpal|ldadd|ldaddal|madd|msub)[[:space:]]' "$WORK/a64.dis" >/dev/null || \
                       grep -E 'ff[8c]:.*[[:space:]]adrp[[:space:]]' "$WORK/a64.dis" >/dev/null; then
                        bad_a64=1
                    fi
                    if [ "$bad_a64" -ne 0 ]; then
                        record_fail "A64-ISA-ERRATA $tc $mode" "forbidden insn / x18 / 835769 / 843419 violation"
                    else
                        record_pass
                    fi
                fi
            else
                record_fail "A64-COMPILE $tc $cpu $mode" "$(head -n 2 "$WORK/a64.log" | tr '\n' ' ')"
            fi
            rm -f "$outp"
        done
    done
done

# Wine Win64 execution of expanded suites + deep-stack TID test
if command -v wine >/dev/null 2>&1; then
    for tc in test_ir_opts.fsc test_ra_pressure.fsc test_std_extended.fsc test_net_win64.fsc test_lang_codegen_edges.fsc test_struct_copy_layouts.fsc test_internal_abi.fsc; do
        exe="$WORK/${tc%.fsc}.exe"
        if "$FICSHC" -I "$ROOT" -O2 --target=x86_64-windows --memory=fast "$ROOT/tests/$tc" -o "$exe" 2>"$WORK/w64.log"; then
            WINEDEBUG=-all timeout 25 wine "$exe" >/dev/null 2>&1
            rc=$?
            if [ "$rc" -eq 0 ]; then record_pass; else record_fail "WINE-RUN $tc" "rc=$rc"; fi
        else
            record_fail "WINE-COMPILE $tc" "$(head -n 2 "$WORK/w64.log" | tr '\n' ' ')"
        fi
        rm -f "$exe"
    done

    # Win64 --memory=strict deep-stack (>512KB) Mutex unlock test (checks __ficsh_rt_tid stack-bucket bug)
    cat > "$WORK/win_deep_tid.fsc" << 'EOF'
import std.sync
@inline(never)
fn deep_unlock(m: *Mutex, depth: i64) -> i64 {
    var pad: [65536]u8
    pad[0] = depth as u8
    if depth <= 0 {
        mutex_unlock(m)
        return pad[0] as i64
    }
    return deep_unlock(m, depth - 1) + (pad[0] as i64)
}
fn main() -> i64 {
    var m: Mutex
    mutex_lock(&m)
    let r = deep_unlock(&m, 10) // >640KB stack growth crosses 512KB bucket!
    if r < 0 { return 1 }
    return 0
}
EOF
    if "$FICSHC" -I "$ROOT" -O2 --target=x86_64-windows --memory=strict --no-mem-audit "$WORK/win_deep_tid.fsc" -o "$WORK/win_deep_tid.exe" 2>"$WORK/w64.log"; then
        out=$(WINEDEBUG=-all timeout 20 wine "$WORK/win_deep_tid.exe" 2>&1)
        rc=$?
        if [ "$rc" -eq 0 ]; then record_pass; else record_fail "WIN64-DEEP-STACK-TID" "rc=$rc: $(echo "$out" | head -n 2 | tr '\n' ' ')"; fi
    else
        record_fail "WIN64-DEEP-STACK-TID-COMPILE" "$(head -n 2 "$WORK/w64.log")"
    fi
fi

echo "=== CLI, Language, Stdlib, Matrix & Cross-Target Summary: $PASS passed, $FAIL failed ==="
if [ "$FAIL" -gt 0 ]; then
    exit 1
fi
