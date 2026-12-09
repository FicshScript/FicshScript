#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Regression & stress suite for:
#   1. Dynamic compiler tables & chunked arena (scaling past all legacy caps)
#   2. Cross-file/forward const, enum, and type alias resolution
#   3. Direct .field / slice / array postfix on struct-returning calls & rvalues
#   4. `as` cast inside `const` expressions & match patterns
#   5. Parenthesized pointer types (*const (*const u8), etc.)
#   6. Large per-function mem_audit (>64 allocs, >1024 blocks, >256 slots) & >256 returns
#   7. Duplicate top-level declarations are rejected per module & namespace (no hang),
#      and one file reached through two path spellings is loaded once
#   8. Expected types stop at array-literal / parenthesized postfix bases; a defer replay is a fresh statement, and a
#      `defer` inside a deferred block runs at the end of that block without clobbering the pending defers
#   9. Generic-instance cache (hashed, rehash-stress) and cached parameter patterns of inferred generic calls
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

FICSHC="$ROOT/build/ficshc"
TMP="$ROOT/build/limits_fixes_tmp"
rm -rf "$TMP"
mkdir -p "$TMP"

echo "=== Compiler Language Fixes & Scaling Limits Suite ==="

# ---------------------------------------------------------------------------
# 1. Cross-file & forward const / enum / type resolution
# ---------------------------------------------------------------------------
mkdir -p "$TMP/xfile"
cat > "$TMP/xfile/native_window.fsc" << 'EOF'
type NativeFlags = u32
enum NativeKind {
    None = 0,
    Quit = 42,
    Max  = NEV_BASE + 8,
}
const NEV_BASE = 100
const NEV_NONE = 0
const NEV_QUIT = NativeKind.Quit
const NEV_LEN  = 4
const NEV_MASK: NativeFlags = (0x10 as u32) | (0x20 as u32)
EOF

cat > "$TMP/xfile/window.fsc" << 'EOF'
import native_window
import native_window as nw

// Forward & cross-file references to consts, enums, and type aliases defined in
// native_window.fsc (which is lexed AFTER window.fsc) and later in window.fsc!
const EV_NONE = NEV_NONE
const EV_QUIT = NEV_QUIT
const EV_QUAL = nw.NEV_BASE + nw.NativeKind.Max
const EV_FWD  = EV_LATER + 1
const EV_LATER = 99
const EV_MASK: WinFlags = NEV_MASK
const EV_BUFSZ = sizeof(WinBuf)

type WinFlags = NativeFlags
enum WinEv {
    None = NEV_NONE,
    Quit = EV_QUIT,
    Tail = EV_FWD,
}
struct WinBuf {
    items: [NEV_LEN]WinFlags,
}
const WIN_LUT: [NEV_LEN]WinFlags = [0x01 as u32, 0x02 as u32, EV_MASK, 0xFF as u32]

fn main() -> i64 {
    if EV_NONE != 0 { return 1 }
    if EV_QUIT != 42 { return 2 }
    if EV_QUAL != 208 { return 3 }
    if EV_FWD != 100 { return 4 }
    if EV_MASK != (0x30 as u32) { return 5 }
    if WinEv.Quit != 42 || WinEv.Tail != 100 { return 6 }
    if sizeof(WinBuf) != 16 || EV_BUFSZ != 16 { return 7 }
    if WIN_LUT[0] != (1 as u32) || WIN_LUT[2] != (0x30 as u32) || WIN_LUT[3] != (0xFF as u32) { return 8 }
    return 0
}
EOF
"$FICSHC" -O2 -I "$TMP/xfile" "$TMP/xfile/window.fsc" -o "$TMP/xfile/app"
"$TMP/xfile/app"

# Negative: cyclic const & cyclic type alias must fail cleanly
cat > "$TMP/cyc_const.fsc" << 'EOF'
const A = B + 1
const B = A + 1
fn main() -> i64 { return A }
EOF
if "$FICSHC" "$TMP/cyc_const.fsc" -o "$TMP/cyc_const" >/dev/null 2>&1; then
    echo "FAIL: cyclic const was accepted"
    exit 1
fi

cat > "$TMP/cyc_type.fsc" << 'EOF'
type A = B
type B = A
fn main() -> i64 { var x: A; return 0 }
EOF
if "$FICSHC" "$TMP/cyc_type.fsc" -o "$TMP/cyc_type" >/dev/null 2>&1; then
    echo "FAIL: cyclic type alias was accepted"
    exit 1
fi

cat > "$TMP/bad_const_trail.fsc" << 'EOF'
const X = 123 bogus_trailing
fn main() -> i64 { return X }
EOF
if "$FICSHC" "$TMP/bad_const_trail.fsc" -o "$TMP/bad_const_trail" >/dev/null 2>&1; then
    echo "FAIL: malformed trailing token in const was accepted"
    exit 1
fi
echo "  ok: cross-file & forward const/enum/type resolution (+ cycle/error checks)"

# ---------------------------------------------------------------------------
# 2. `as` casts in const expressions, parenthesized pointer types,
#    and direct .field / slice / array access on struct-returning calls
# ---------------------------------------------------------------------------
cat > "$TMP/lang_fixes.fsc" << 'EOF'
import std.mem

const C_U32: u32 = 0x10 as u32
const C_U8_TRUNC = 0x1FF as u8
const C_I8_SEXT  = 0xFF as i8
const C_NEG_U32  = -1 as u32
const C_OR_U32   = (0x10 as u32) | (0x20 as u32)
const C_F32: f32 = 1.5 as f32
const C_F2I      = 3.7 as i64
const C_NF2I     = -3.7 as i64
const C_I2F: f64 = 42 as f64
const C_NULL_P: *const u8 = null as *const u8
const C_LUT: [2]u32 = [0x10 as u32, 0x20 as u32]
const C_PTR_SZ   = sizeof(*const (*const u8))

type CStrPP = *const (*const u8)

struct Box[T] {
    val: T,
}

fn make_box[T](v: T) -> Box[T] {
    return Box[T] { val: v }
}

struct Vec2 {
    x: i64,
    y: i64,
}

struct Outer {
    inner: Vec2,
    arr: [4]i64,
    ptr: *i64,
}

struct Holder {
    cb: fn(i64, i64) -> Vec2,
}

fn make_vec2(a: i64, b: i64) -> Vec2 {
    return Vec2 { x: a, y: b }
}

fn make_outer(p: *i64) -> Outer {
    var o: Outer
    o.inner = Vec2 { x: 11, y: 22 }
    o.arr[0] = 100
    o.arr[3] = 400
    o.ptr = p
    return o
}

fn make_slice(p: *i64, n: i64) -> []i64 {
    return p[0..n]
}

fn read_pp(pp: *const (*const u8), arr: [2](*const u8)) -> (*const (*const u8)) {
    let q = pp as *const (*const u8)
    if arr[0][0] != ('a' as u8) || arr[1][0] != ('b' as u8) {
        return null as *const (*const u8)
    }
    return q
}

fn test_realloc_std() -> i64 {
    let p = heap_alloc(32)
    if p == null { return 1 }
    p[0] = 77 as u8
    let nt = heap_realloc(p, 128)
    if nt == null {
        heap_free(p)
        return 2
    }
    if nt[0] != (77 as u8) {
        heap_free(nt)
        return 3
    }
    heap_free(nt)
    return 0
}

fn main() -> i64 {
    // 1. `as` casts in const expressions & match patterns
    if C_U32 != (0x10 as u32) { return 10 }
    if C_U8_TRUNC != (255 as u8) { return 11 }
    if C_I8_SEXT != (-1 as i8) { return 12 }
    if (C_NEG_U32 as i64) != 4294967295 { return 13 }
    if C_OR_U32 != (0x30 as u32) { return 14 }
    if C_F32 != 1.5f32 { return 15 }
    if C_F2I != 3 || C_NF2I != -3 { return 16 }
    if C_I2F != 42.0 { return 17 }
    if C_NULL_P != null { return 18 }
    if C_LUT[0] != (0x10 as u32) || C_LUT[1] != (0x20 as u32) { return 19 }
    if C_PTR_SZ != 8 { return 20 }
    var matched: i64 = 0
    match C_U32 {
        0x10 as u32 => { matched = 1 }
        _ => { matched = 0 }
    }
    if matched != 1 { return 21 }

    // 2. Parenthesized pointer types
    var s0: *const u8 = "alpha"
    var s1: *const u8 = "beta"
    var pair: [2](*const u8)
    pair[0] = s0
    pair[1] = s1
    var pp: CStrPP = &s0 as *const (*const u8)
    let out_pp = read_pp(pp, pair)
    if out_pp == null || out_pp[0][0] != ('a' as u8) { return 22 }

    // 3. Direct .field / chained .field / struct literal / slice / array / fnptr on call returns
    if make_vec2(10, 25).x != 10 { return 30 }
    if make_vec2(10, 25).y != 25 { return 31 }
    if (Vec2 { x: 3, y: 9 }).y != 9 { return 32 }

    var cell: i64 = 5
    if make_outer(&cell).inner.x != 11 { return 33 }
    if make_outer(&cell).inner.y != 22 { return 34 }
    if make_outer(&cell).arr[3] != 400 { return 35 }
    make_outer(&cell).ptr[0] = 99
    if cell != 99 { return 36 }

    var nums: [4]i64
    nums[0] = 7; nums[1] = 8; nums[2] = 9; nums[3] = 10
    if make_slice(&nums[0], 4).len != 4 { return 37 }
    if make_slice(&nums[0], 4)[2] != 9 { return 38 }
    if nums[1..4].len != 3 || nums[1..4][0] != 8 { return 39 }
    make_slice(&nums[0], 4)[2] = 77
    if nums[2] != 77 { return 40 }

    let h = Holder { cb: make_vec2 }
    if h.cb(4, 6).y != 6 { return 41 }
    if make_box[i64](77).val != 77 { return 42 }

    // 4. std.mem heap_realloc null-branch pattern under --mem-warnings-as-errors
    if test_realloc_std() != 0 { return 50 }
    return 0
}
EOF
for mode in fast strict provenance off; do
    "$FICSHC" -O2 --memory=$mode --mem-warnings-as-errors "$TMP/lang_fixes.fsc" -o "$TMP/lang_fixes_$mode"
    "$TMP/lang_fixes_$mode"
done

# Negative: assigning to or taking address of rvalue call-return field must still be rejected
cat > "$TMP/bad_rval_assign.fsc" << 'EOF'
struct P { x: i64 }
fn mk() -> P { return P { x: 1 } }
fn main() -> i64 { mk().x = 2; return 0 }
EOF
if "$FICSHC" "$TMP/bad_rval_assign.fsc" -o "$TMP/bad_rval_assign" >/dev/null 2>&1; then
    echo "FAIL: assigning to call-return struct field was accepted"
    exit 1
fi

cat > "$TMP/bad_rval_addr.fsc" << 'EOF'
struct P { x: i64 }
fn mk() -> P { return P { x: 1 } }
fn main() -> i64 { let p = &mk().x; return p[0] }
EOF
if "$FICSHC" "$TMP/bad_rval_addr.fsc" -o "$TMP/bad_rval_addr" >/dev/null 2>&1; then
    echo "FAIL: taking address of call-return struct field was accepted"
    exit 1
fi
echo "  ok: const 'as' casts, parenthesized pointer types, .field on calls, and std realloc audit"

# ---------------------------------------------------------------------------
# 3. Scaling test A: >128 CLI files AND >256 loaded/imported files (300 files total)
# ---------------------------------------------------------------------------
mkdir -p "$TMP/many_files"
python3 - "$TMP/many_files" << 'PY'
import sys, os
d = sys.argv[1]
# 150 CLI files + 150 transitively imported files = 300 total loaded files (entry imports four of the CLI files)
for i in range(150):
    with open(os.path.join(d, f"imp_{i}.fsc"), "w") as f:
        f.write(f"const IMP_C_{i} = {i + 1}\nfn imp_fn_{i}() -> i64 {{ return IMP_C_{i} }}\n")
for i in range(150):
    with open(os.path.join(d, f"cli_{i}.fsc"), "w") as f:
        f.write(f"import imp_{i}\nfn cli_fn_{i}() -> i64 {{ return imp_fn_{i}() + 1000 }}\n")
with open(os.path.join(d, "entry.fsc"), "w") as f:
    for i in (0, 127, 128, 149):
        f.write(f"import cli_{i}\n")
    f.write("fn main() -> i64 {\n")
    f.write("    let s = cli_fn_0() + cli_fn_127() + cli_fn_128() + cli_fn_149()\n")
    f.write("    if s != (1001 + 1128 + 1129 + 1150) { return 1 }\n")
    f.write("    return 0\n}\n")
PY
# Run from the files' directory: a module is identified by the path it is spelled with, so the names on the command
# line must match the `import` stems.
(cd "$TMP/many_files" && "$FICSHC" -O2 -I . cli_*.fsc entry.fsc -o app)
"$TMP/many_files/app"
echo "  ok: 300 loaded files (151 CLI args + 150 transitive imports; exceeded old 128 & 256 caps)"

# ---------------------------------------------------------------------------
# 4. Scaling test B: >524K tokens, >8K funcs (HT rehash), >4K structs (HT rehash),
#    >256 fields/struct (300 fields), >16K consts (HT rehash), >8K globals (HT rehash),
#    and >300K IR insts (growing g_ir + deferred reclamation)
# ---------------------------------------------------------------------------
python3 - "$TMP/big_tables.fsc" << 'PY'
import sys
out = sys.argv[1]
with open(out, "w") as f:
    # 17000 consts (>16384 old MAX_CONSTS + forces g_ht_const rehash)
    for i in range(17000):
        f.write(f"const KC_{i} = {i}\n")
    # 8500 globals (>8192 old MAX_GLOBALS + forces g_ht_global rehash)
    for i in range(8500):
        f.write(f"var kg_{i}: i64 = 0\n")
    # 1 giant struct with 300 fields (>256 old per-struct cap)
    f.write("struct BigStruct {\n")
    for i in range(300):
        f.write(f"    f{i}: i64,\n")
    f.write("}\n")
    # 4200 structs (>4096 old MAX_STRUCTS + forces g_ht_struct & g_ht_type rehash)
    for i in range(4200):
        f.write(f"struct S_{i} {{ a: i64, b: i64, c: i64, d: i64, e: i64, f: i64, g: i64, h: i64 }}\n")
    # 9000 functions (>8192 old MAX_FUNCS, >65536 old MAX_ALL_SLOTS, >800K tokens, >350K IR insts -> forces g_ir grow & reclaim)
    for i in range(9000):
        f.write(
            f"fn kf_{i}(x: i64) -> i64 {{ "
            f"let a = x + KC_{i}; let b = a + 1; let c = b + 2; let d = c - 3; "
            f"let e = d * 2 - d; let g = e + 4; let h = g - 4; return h + 1 }}\n"
        )
    f.write("""
fn main() -> i64 {
    var bs: BigStruct
    bs.f0 = 11
    bs.f299 = 299
    if bs.f0 + bs.f299 != 310 { return 1 }
    if sizeof(BigStruct) != 300 * 8 { return 2 }
    var s_last: S_4199
    s_last.h = 77
    if s_last.h != 77 { return 3 }
    kg_8499 = 5
    let r = kf_0(1) + kf_4500(2) + kf_8999(kg_8499) + KC_16999
    if r != ((1 + 0 + 1) + (2 + 4500 + 1) + (5 + 8999 + 1) + 16999) { return 4 }
    return 0
}
""")
PY
"$FICSHC" -O2 --memory=fast "$TMP/big_tables.fsc" -o "$TMP/big_tables"
"$TMP/big_tables"
echo "  ok: >800K tokens, 17K consts, 8.5K globals, 4.2K structs, 300-field struct, 9K fns, >72K slots, >350K IR insts"

# ---------------------------------------------------------------------------
# 5. Scaling test C: Single huge function exceeding per-fn audit & backend caps
#    (>64 allocs, >1024 basic blocks, >256 slots, >256 returns, >1024 labels)
# ---------------------------------------------------------------------------
python3 - "$TMP/big_fn_ok.fsc" "$TMP/big_fn_leak.fsc" << 'PY'
import sys
ok_path, leak_path = sys.argv[1], sys.argv[2]

def emit(path, inject_leak):
    with open(path, "w") as f:
        f.write("import std.mem\n\n")
        f.write("fn big_dispatch(sel: i64) -> i64 {\n")
        # 300 local slots (>256 old MAX_AUDIT_SLOTS)
        for i in range(300):
            f.write(f"    var loc_{i}: i64 = {i}\n")
        # 80 heap allocations (>64 old MAX_AUDIT_AIDS)
        for i in range(80):
            f.write(f"    let p_{i} = heap_alloc(16)\n")
            f.write(f"    if p_{i} == null {{ return -1 }}\n")
            f.write(f"    p_{i}[0] = {i} as u8\n")
            if not (inject_leak and i == 75):
                f.write(f"    heap_free(p_{i})\n")
        # 300 early returns & >1200 blocks/labels (>256 old ret_patches, >1024 old MAX_AUDIT_BLKS & lbl_r)
        for i in range(300):
            f.write(f"    if sel == {i} {{ return loc_{i} + 10 }}\n")
        for i in range(400):
            f.write(f"    if sel == {1000 + i} {{ loc_0 += 1 }}\n")
        f.write("    return loc_0 + loc_299\n")
        f.write("}\n\n")
        f.write("fn main() -> i64 {\n")
        f.write("    if big_dispatch(0) != 10 { return 1 }\n")
        f.write("    if big_dispatch(299) != 309 { return 2 }\n")
        f.write("    if big_dispatch(999) != 299 { return 3 }\n")
        f.write("    return 0\n")
        f.write("}\n")

emit(ok_path, False)
emit(leak_path, True)
PY
"$FICSHC" -O2 --memory=fast --mem-warnings-as-errors "$TMP/big_fn_ok.fsc" -o "$TMP/big_fn_ok"
"$TMP/big_fn_ok"
# Also verify AArch64 backend handles >256 returns and >1024 labels cleanly
"$FICSHC" -O2 --target=aarch64-linux "$TMP/big_fn_ok.fsc" -o "$TMP/big_fn_ok_arm64"
# Verify mem_audit actually audits past block #1024 / alloc #64 and catches leak at alloc #75!
if "$FICSHC" -O2 "$TMP/big_fn_leak.fsc" -o "$TMP/big_fn_leak" >/dev/null 2>&1; then
    echo "FAIL: mem_audit missed definite leak at alloc #75 in >1024-block function"
    exit 1
fi
echo "  ok: single fn with 80 allocs, 300 slots, 300 returns, >1200 blocks (x64+arm64 + leak #75 caught)"

# ---------------------------------------------------------------------------
# 6. Float literals convert exactly (round half to even, subnormals, overflow,
#    leading zeros not counted against precision, ties beyond 19 digits)
# ---------------------------------------------------------------------------
cat > "$TMP/float_lits.fsc" << 'EOF'
union B64 { f: f64, u: u64 }
union B32 { f: f32, u: u32 }

const C_SMALL: f64 = 0.000000003609387207560234

fn bits(v: f64) -> u64 { var b: B64; b.f = v; return b.u }
fn bits32(v: f32) -> u32 { var b: B32; b.f = v; return b.u }

fn main() -> i64 {
    if bits(0.1) != (0x3FB999999999999A as u64) { return 1 }
    if bits(1e23) != (0x44B52D02C7E14AF6 as u64) { return 2 }
    if bits(1.7976931348623157e308) != (0x7FEFFFFFFFFFFFFF as u64) { return 3 }
    if bits(1.7976931348623158e308) != (0x7FEFFFFFFFFFFFFF as u64) { return 4 }
    if bits(1.7976931348623159e308) != (0x7FF0000000000000 as u64) { return 5 }
    if bits(5e-324) != (0x0000000000000001 as u64) { return 6 }
    if bits(2.4703282292062327e-324) != (0x0000000000000000 as u64) { return 7 }
    if bits(2.4703282292062328e-324) != (0x0000000000000001 as u64) { return 8 }
    if bits(2.2250738585072011e-308) != (0x000FFFFFFFFFFFFF as u64) { return 9 }
    if bits(C_SMALL) != (0x3E2F01205C4191D3 as u64) { return 10 }
    if bits(0.000000003609387207560234) != (0x3E2F01205C4191D3 as u64) { return 11 }
    if bits(0.00000000000000000005421010862427522) != (0x3BF0000000000000 as u64) { return 12 }
    if bits(9007199254740993.0) != (0x4340000000000000 as u64) { return 13 }
    if bits(9007199254740995.0) != (0x4340000000000002 as u64) { return 14 }
    if bits(100000000000000024576.0) != (0x4415AF1D78B58C42 as u64) { return 15 }
    if bits(1e400) != (0x7FF0000000000000 as u64) { return 16 }
    if bits(1e-400) != (0x0000000000000000 as u64) { return 17 }
    if bits(0.15915494309189535) != (0x3FC45F306DC9C883 as u64) { return 18 }
    if bits32(0.1f32) != (0x3DCCCCCD as u32) { return 19 }
    if bits(1_000.5) != (0x408F440000000000 as u64) { return 20 }
    return 0
}
EOF
"$FICSHC" -O2 --mem-warnings-as-errors "$TMP/float_lits.fsc" -o "$TMP/float_lits"
"$TMP/float_lits"
echo "  ok: float literals convert exactly (ties, subnormals, overflow, 36-digit fractions)"

# ---------------------------------------------------------------------------
# 7. Duplicate top-level declarations: a clean error naming both lines for every
#    kind (const/enum/type alias used to hang the compiler; fn/struct/var were
#    silently accepted), while when variants, separate modules and separate
#    type/value namespaces stay legal
# ---------------------------------------------------------------------------
TIMEOUT=""
if command -v timeout >/dev/null 2>&1; then TIMEOUT="timeout 60"; fi
expect_dup() {
    local name="$1" src="$2" out
    printf '%b' "$src" > "$TMP/$name.fsc"
    if out=$($TIMEOUT "$FICSHC" "$TMP/$name.fsc" -o "$TMP/$name" 2>&1); then
        echo "FAIL: duplicate declaration accepted ($name)"
        exit 1
    fi
    if ! printf '%s\n' "$out" | grep -q "$name.fsc:2\]: duplicate declaration of .*previous .* declaration at .*$name.fsc:1)"; then
        echo "FAIL: wrong diagnostic for $name: $out"
        exit 1
    fi
}
expect_dup dup_const   'const A = 1\nconst A = 1\nfn main() -> i64 { return A }\n'
expect_dup dup_enum    'enum E { X }\nenum E { Y }\nfn main() -> i64 { return 0 }\n'
expect_dup dup_alias   'type T = i64\ntype T = i64\nfn main() -> i64 { return 0 }\n'
expect_dup dup_struct  'struct S { a: i64 }\nstruct S { b: i64 }\nfn main() -> i64 { return 0 }\n'
expect_dup dup_union   'union U { a: i64 }\nunion U { b: f64 }\nfn main() -> i64 { return 0 }\n'
expect_dup dup_fn      'fn f() -> i64 { return 1 }\nfn f() -> i64 { return 2 }\nfn main() -> i64 { return f() }\n'
expect_dup dup_var     'var g: i64 = 1\nvar g: i64 = 2\nfn main() -> i64 { return g }\n'
expect_dup dup_extern  'extern "libc.so.6" fn getpid() -> i32\nextern "libc.so.6" fn getpid() -> i32\nfn main() -> i64 { return 0 }\n'
expect_dup dup_gfn     'fn id[T](x: T) -> T { return x }\nfn id[T](x: T) -> T { return x }\nfn main() -> i64 { return 0 }\n'
expect_dup dup_gstruct 'struct B[T] { v: T }\nstruct B[T] { w: T }\nfn main() -> i64 { return 0 }\n'
expect_dup dup_val_ns  'const f = 1\nfn f() -> i64 { return 2 }\nfn main() -> i64 { return 0 }\n'
expect_dup dup_type_ns 'struct S { a: i64 }\nenum S { X }\nfn main() -> i64 { return 0 }\n'

mkdir -p "$TMP/dupmod"
printf 'const SHARED = 3\nfn dm_a() -> i64 { return SHARED }\n' > "$TMP/dupmod/a.fsc"
printf 'const SHARED = 4\nfn dm_b() -> i64 { return SHARED }\n' > "$TMP/dupmod/b.fsc"
cat > "$TMP/dup_ok.fsc" << 'EOF'
import build.limits_fixes_tmp.dupmod.a
import build.limits_fixes_tmp.dupmod.b
when os == "linux" {
    const PLAT = 1
    @packed
    struct PlatHdr { tag: u8 }
} else {
    const PLAT = 1
    @packed
    struct PlatHdr { tag: u8 }
}
struct Pair { a: i64, b: i64 }
fn Pair() -> i64 { return 0 }
fn main() -> i64 {
    var h: PlatHdr
    h.tag = 2
    if dm_a() + dm_b() != 7 { return 1 }
    return PLAT + (h.tag as i64) + Pair() - 3
}
EOF
$TIMEOUT "$FICSHC" "$TMP/dup_ok.fsc" -o "$TMP/dup_ok"
"$TMP/dup_ok"

# The entry file also imports itself under its module path: lexed once, not twice
cat > "$TMP/self_import.fsc" << 'EOF'
import build.limits_fixes_tmp.self_import
const SELF_K = 5
fn main() -> i64 { return SELF_K - 5 }
EOF
$TIMEOUT "$FICSHC" "./build/limits_fixes_tmp/self_import.fsc" -o "$TMP/self_import"
"$TMP/self_import"
echo "  ok: duplicate declarations rejected with both locations; when variants, modules, namespaces, path spellings fine"

# 15. Ergonomics upgrades: generic inference, local array literals, [..] shorthands, []const T, \xHH, const strings, and Option-2 rejections
for mode in fast strict provenance off; do
    $TIMEOUT "$FICSHC" -O2 --memory=$mode --mem-warnings-as-errors tests/lang/test_ergonomics_upgrades.fsc -o "$TMP/ergo_$mode"
    "$TMP/ergo_$mode"
done

expect_err_msg() {
    name="$1"
    pat="$2"
    code="$3"
    printf '%b\n' "$code" > "$TMP/$name.fsc"
    set +e
    out=$("$FICSHC" --check "$TMP/$name.fsc" 2>&1)
    rc=$?
    set -e
    if [ "$rc" -eq 0 ]; then
        echo "FAIL: expected compile error for $name"
        exit 1
    fi
    if [ -n "$pat" ] && ! printf '%s\n' "$out" | grep -q "$pat"; then
        echo "FAIL: wrong diagnostic for $name (expected '$pat'): $out"
        exit 1
    fi
}

# Option 2 enforcement: string literals do NOT implicitly coerce to []const u8 or []u8
expect_err_msg opt2_let      '\[..\]' 'fn main() -> i64 { let s: []const u8 = "hi"; return s.len }'
expect_err_msg opt2_call     '\[..\]' 'fn f(s: []const u8) -> i64 { return s.len }\nfn main() -> i64 { return f("hi") }'
expect_err_msg opt2_ret      '\[..\]' 'fn f() -> []const u8 { return "hi" }\nfn main() -> i64 { return f().len }'
expect_err_msg opt2_cast     '\[..\]' 'fn main() -> i64 { let s = "hi" as []const u8; return s.len }'
expect_err_msg opt2_const    '\[..\]' 'const S: []const u8 = "hi"\nfn main() -> i64 { return 0 }'
expect_err_msg opt2_gen      '\[..\]' 'fn f[T](s: []const T) -> i64 { return s.len }\nfn main() -> i64 { return f("hi") }'
expect_err_msg opt2_for      '\[..\]' 'fn main() -> i64 { for b in "hi" { } return 0 }'
expect_err_msg opt2_mut      'mutable' 'fn main() -> i64 { let s: []u8 = "hi"; return s.len }'
expect_err_msg opt2_cstr     '\[..\]' 'const S = "hi"\nfn main() -> i64 { let sl: []const u8 = S; return sl.len }'

# []const T immutability enforcement
expect_err_msg csl_mut_elem  'immutable' 'fn main() -> i64 { var a = [1, 2]; let s: []const i64 = a[..]; s[0] = 9; return 0 }'
expect_err_msg csl_drop      'type mismatch' 'fn main() -> i64 { var a = [1, 2]; let s: []const i64 = a[..]; let m: []i64 = s; return m[0] }'
expect_err_msg csl_ro_arr    'immutable' 'const RO: [2]i64 = [1, 2]\nfn main() -> i64 { let s = RO[..]; s[0] = 9; return 0 }'
expect_err_msg csl_let_arr   'immutable' 'fn main() -> i64 { let a = [1, 2]; let s = a[..]; s[0] = 9; return 0 }'
expect_err_msg csl_for_ref   'immutable' 'fn main() -> i64 { var a = [1, 2]; let s: []const i64 = a[..]; for &x in s { x[0] = 9 } return 0 }'
expect_err_msg csl_ptr       'type mismatch' 'fn main() -> i64 { var a = [1, 2]; let s: []const i64 = a[..]; let p: *i64 = s.ptr; return p[0] }'

# Local array literal & [..] validation
expect_err_msg arr_empty     'empty array literal' 'fn main() -> i64 { let a = []; return 0 }'
expect_err_msg arr_len       'length does not match' 'fn main() -> i64 { var a: [3]i64 = [1, 2]; return a[0] }'
expect_err_msg arr_range     'out of range' 'fn main() -> i64 { var a: [2]u8 = [1, 300]; return a[0] as i64 }'
expect_err_msg arr_mismatch  'element type mismatch' 'fn main() -> i64 { let a = [1i32, 2i64]; return 0 }'
expect_err_msg ptr_omit_hi   'cannot omit slice end' 'fn main() -> i64 { var x: i64 = 1; let p: *i64 = &x; let s = p[..]; return s.len }'
expect_err_msg arr_escape    'dangling' 'fn bad() -> []i64 { var a = [1, 2, 3]; return a[..] }\nfn main() -> i64 { return bad().len }'

# Generic inference rejections
expect_err_msg gen_ret_only  'cannot infer' 'fn z[T]() -> T { var v: T; return v }\nfn main() -> i64 { let x = z(); return 0 }'
expect_err_msg gen_conflict  'conflicting inferred' 'fn same[T](a: T, b: T) {}\nfn main() -> i64 { same(1i32, 2i64); return 0 }'
expect_err_msg gen_null      'cannot infer' 'fn take[T](p: *T) {}\nfn main() -> i64 { take(null); return 0 }'
expect_err_msg gen_const     'argument type mismatch' 'fn mutp[T](p: *T) {}\nfn main() -> i64 { let x: i64 = 1; mutp(&x); return 0 }'

# Strict escape & const string rejections
expect_err_msg esc_str_bad   'unknown escape' 'fn main() -> i64 { let s = "bad \\q"; return s[0] as i64 }'
expect_err_msg esc_str_hex1  'invalid hex escape' 'fn main() -> i64 { let s = "\\x1"; return s[0] as i64 }'
expect_err_msg esc_str_hexz  'invalid hex escape' 'fn main() -> i64 { let s = "\\xZZ"; return s[0] as i64 }'
expect_err_msg esc_chr_bad   'unknown escape' "fn main() -> i64 { let c = '\\\\q'; return c }"
expect_err_msg esc_chr_hexz  'invalid hex escape' "fn main() -> i64 { let c = '\\\\xGG'; return c }"
expect_err_msg const_str_num 'cannot use aggregate or string' 'const S = "hi"\nconst X = S + 1\nfn main() -> i64 { return X }'
echo "  ok: generic inference, local array literals, [..] shorthands, []const T, \\xHH, const strings, and Option-2 diagnostics"

# ---------------------------------------------------------------------------
# Generic-instance keys stay out of the identifier hash space: template 111 with type id 107 used to hash
# exactly like "ok", so `if ok {` (here, inside the runtime source) parsed as a struct literal
# ---------------------------------------------------------------------------
if command -v python3 >/dev/null 2>&1; then
    python3 "$ROOT/benchmarks/gen_generic_stress.py" --templates 100 --instances 50 -o "$TMP/gen_keys.fsc"
    if ! "$FICSHC" -O2 -I "$ROOT" "$TMP/gen_keys.fsc" -o "$TMP/gen_keys" > "$TMP/gen_keys.out" 2>&1; then
        echo "FAIL: a generic-instance key collided with an identifier's name hash"; cat "$TMP/gen_keys.out"; exit 1
    fi
    "$TMP/gen_keys" > /dev/null
    echo "  ok: generic-instance keys do not collide with identifier name hashes (100 templates x 50 instances)"
fi

# ---------------------------------------------------------------------------
# Expected types and postfix bases: an annotation's type belongs to the whole expression, so it must not reach an
# array literal (or parenthesized group) that is only the base of a postfix: `let c: [2]i64 = [[1, 2], [3, 4]][1]`
# ---------------------------------------------------------------------------
for t in test_expect_postfix test_defer_replay_expect test_defer_nested test_inferred_call_patterns; do
    for mode in fast strict off; do
        $TIMEOUT "$FICSHC" -O2 --memory=$mode --mem-warnings-as-errors "tests/lang/$t.fsc" -o "$TMP/$t.$mode"
        "$TMP/$t.$mode"
    done
done

# Real errors stay errors: only the expectation for a postfix base is withheld, not the checks on the result
expect_err_msg epf_len       'type mismatch' 'fn main() -> i64 { let c: [3]i64 = [[1, 2], [3, 4]][1]; return 0 }'
expect_err_msg epf_inner_len 'type mismatch' 'fn main() -> i64 { let c: [2]i64 = [[1, 2, 3], [4, 5, 6]][1]; return 0 }'
expect_err_msg epf_elem_ty   'type mismatch' 'fn main() -> i64 { let c: [2]i32 = [[1, 2], [3, 4]][1]; return 0 }'
expect_err_msg epf_paren_ty  'type mismatch' 'fn main() -> i64 { let c: [2]i32 = ([[1, 2], [3, 4]])[1]; return 0 }'
expect_err_msg epf_plain_len 'length does not match' 'fn main() -> i64 { let c: [3]i64 = [1, 2]; return 0 }'
expect_err_msg epf_paren_len 'length does not match' 'fn main() -> i64 { let c: [2]i64 = ([1, 2, 3]); return 0 }'

# Generated cross product of producers (literals, calls, struct literals, casts, generic calls, postfix nests) and
# contexts (let, var, assignment, return, call argument, struct field, array element, ...): every case must compile
# and produce the right array
if command -v python3 >/dev/null 2>&1; then
    for elem in i64 u8; do
        python3 "$ROOT/tests/tools/gen_expect_leaks.py" --elem $elem --random 40 --seed 1 -o "$TMP/expect_$elem.fsc"
        python3 "$ROOT/tests/tools/gen_expect_leaks.py" --elem $elem --random 40 --seed 1 --control -o "$TMP/expectc_$elem.fsc"
        for mode in fast off; do
            for v in expect expectc; do
                if ! "$FICSHC" -O2 --memory=$mode --max-errors=0 "$TMP/${v}_$elem.fsc" -o "$TMP/${v}_$elem.$mode" > "$TMP/${v}_$elem.out" 2>&1; then
                    echo "FAIL: an expected type leaked into the base of a postfix ($v, elem $elem, --memory=$mode)"
                    head -5 "$TMP/${v}_$elem.out"; echo "  ($(grep -c 'ficshc error' "$TMP/${v}_$elem.out") cases failed)"; exit 1
                fi
                if ! "$TMP/${v}_$elem.$mode"; then echo "FAIL: wrong array value in a generated case ($v, elem $elem, --memory=$mode)"; exit 1; fi
            done
        done
    done
    echo "  ok: expected types stop at postfix bases (readable cases, error checks, generated producers x contexts for i64 and u8)"
fi

# ---------------------------------------------------------------------------
# Generic-instance cache: a hashed table, grown past several rehashes (the program below holds 18,000 instances:
# 9,000 probe + 3,000 probe2 functions and 6,000 generic struct types). Each instance is requested several times from
# different sites and forms (inferred, explicit, through another instance); each must exist exactly once.
# ---------------------------------------------------------------------------
if command -v python3 >/dev/null 2>&1; then
    python3 - "$TMP/inst_cache.fsc" << 'PYEOF'
import sys
N = 3000
out = ["struct Box[T] { v: T }", "struct Pair[A, B] { a: A, b: B }",
       "fn probe[T](p: *T) -> i64 { return sizeof(T) }",
       "fn probe2[T](p: *T, q: *T) -> i64 { return sizeof(T) }"]
for j in range(N):
    out.append("struct S%d { a: i64 }" % j)
for j in range(N):
    out += ["fn use_%d() -> i64 {" % j, "    var v: S%d" % j, "    var b: Box[S%d]" % j, "    var q: Pair[S%d, i64]" % j,
            "    return probe(&v) + probe[S%d](&v) + probe2(&v, &v) + probe(&b) + probe(&q)" % j, "}"]
out += ["fn main() -> i64 {", "    var t: i64 = 0"] + ["    t += use_%d()" % j for j in range(N)]
# probe(&v) 8 + probe[S](&v) 8 + probe2 8 + probe(&b) 8 + probe(&q) 16 = 48 per site
out += ["    if t != %d { return 1 }" % (N * 48), "    return 0", "}"]
open(sys.argv[1], "w").write("\n".join(out) + "\n")
PYEOF
    $TIMEOUT "$FICSHC" -O0 --no-mem-audit --dump-ir=pre "$TMP/inst_cache.fsc" -o "$TMP/inst_cache" 2> "$TMP/inst_cache.ir"
    "$TMP/inst_cache"
    np=$(grep -c '^fn probe \[' "$TMP/inst_cache.ir" || true)
    np2=$(grep -c '^fn probe2 \[' "$TMP/inst_cache.ir" || true)
    if [ "$np" -ne 9000 ] || [ "$np2" -ne 3000 ]; then
        echo "FAIL: generic-instance cache created $np probe and $np2 probe2 instances (expected 9000 and 3000)"; exit 1
    fi
    echo "  ok: generic-instance cache holds 18,000 instances, each created exactly once (9,000 probe, 3,000 probe2)"
fi

# ---------------------------------------------------------------------------
# Inferred generic calls scan a template's signature once and keep the parameter positions; a signature that
# cannot be scanned is never kept, so every call that reaches it still reports the error
# ---------------------------------------------------------------------------
printf '%s\n' 'fn bad[T](a T, b: T) -> T { return a }' 'fn f1() -> i64 { return bad(1, 2) }' \
    'fn f2() -> i64 { return bad(3, 4) }' 'fn main() -> i64 { return f1() + f2() }' > "$TMP/pp_bad_sig.fsc"
if "$FICSHC" --check --max-errors=0 "$TMP/pp_bad_sig.fsc" > "$TMP/pp_bad_sig.out" 2>&1; then echo "FAIL: malformed generic signature accepted"; exit 1; fi
grep -q "expected ':' in generic function signature" "$TMP/pp_bad_sig.out" || { echo "FAIL: wrong diagnostic for malformed generic signature"; cat "$TMP/pp_bad_sig.out"; exit 1; }
printf '%s\n' 'fn two[T](a: T, b: T) -> T { return a }' 'fn ok1() -> i64 { return two(1, 2) }' \
    'fn bad1() -> i64 { return two(1) }' 'fn ok2() -> i64 { return two(3, 4) }' 'fn bad2() -> i64 { return two(1, 2, 3) }' \
    'fn ok3() -> i64 { return two(5, 6) + two(7, 8) }' 'fn main() -> i64 { return ok1() + ok2() + ok3() + bad1() + bad2() }' > "$TMP/pp_argc.fsc"
if "$FICSHC" --check --max-errors=0 "$TMP/pp_argc.fsc" > "$TMP/pp_argc.out" 2>&1; then echo "FAIL: wrong argument counts accepted"; exit 1; fi
if [ "$(grep -c 'wrong number of arguments in generic function call' "$TMP/pp_argc.out")" -ne 2 ]; then
    echo "FAIL: expected exactly two wrong-argument-count errors (one per bad caller, with good calls between them)"; cat "$TMP/pp_argc.out"; exit 1
fi
echo "  ok: inferred-call parameter patterns are cached per template; unscannable signatures and bad argument counts still report per call"

rm -rf "$TMP"
echo "All Compiler Language Fixes & Scaling Limits tests passed."
