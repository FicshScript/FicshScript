#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Cross-compile the macOS ARM64 and x86-64 Mach-O CI bundle (Apple Silicon
# ficshc, runtime suites, and .dylib shared libraries) for macOS runners.

set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

OUT="${1:-build/macos_ci}"
if [ ! -x build/ficshc ]; then
    echo "error: build/ficshc not found; run ./build.sh --fetch first" >&2
    exit 1
fi

rm -rf "$OUT"
mkdir -p "$OUT/tmp_src"

echo "Cross-compiling macOS ARM64 + x86-64 Mach-O bundle into $OUT..."

# Optional native presentation test for hosts with SDL3 and MoltenVK.
for arch in aarch64 x86_64; do
    ./build/ficshc -O2 --target="$arch-macos" --gpu=vulkan:1.0,vulkan:1.1,vulkan:1.2,vulkan:1.3,vulkan:1.4 \
        tests/gpu/graphics/native_live.fsc -o "$OUT/test_vulkan_window_$arch"
done

MAC_ARM64_COMP_SRCS="compiler/ficshc.fsc"

# 1. Native Apple Silicon compiler binary (ficshc_arm64)
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast $MAC_ARM64_COMP_SRCS -o "$OUT/ficshc_arm64"

# 2. Apple Silicon auto-vectorization, stdlib (all 6 memory modes), optimizer/RA/language, networking, and MT suites
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 tests/test_autovec.fsc -o "$OUT/test_autovec_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast tests/test_std_full.fsc -o "$OUT/test_std_arm64"
for mode in strict provenance tsan full off; do
    ./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=$mode tests/test_std_full.fsc -o "$OUT/test_std_arm64_${mode}"
done
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast tests/test_std_f64_print.fsc -o "$OUT/test_std_f64_print_arm64"
for t in test_std_fs test_std_dynlib test_std_env test_std_process; do
    for mode in fast strict; do
        ./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=$mode --mem-warnings-as-errors tests/${t}.fsc -o "$OUT/${t}_arm64_${mode}"
    done
done
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast tests/test_ir_opts.fsc -o "$OUT/test_ir_opts_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast tests/test_ra_pressure.fsc -o "$OUT/test_ra_pressure_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast tests/test_lang_codegen_edges.fsc -o "$OUT/test_lang_codegen_edges_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast tests/test_struct_copy_layouts.fsc -o "$OUT/test_struct_copy_layouts_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast tests/test_internal_abi.fsc -o "$OUT/test_internal_abi_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast tests/lang/test_26_2_uncovered_features.fsc -o "$OUT/test_26_2_uncovered_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast tests/abi_codegen/test_ra_torture.fsc -o "$OUT/test_ra_torture_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast tests/test_net_win64.fsc -o "$OUT/test_net_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast tests/test_mt_litmus.fsc -o "$OUT/test_mt_litmus_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast tests/concurrency/test_atomics_and_iriw_litmus.fsc -o "$OUT/test_atomics_litmus_arm64"
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast tests/test_mt_stress.fsc -o "$OUT/test_mt_stress_arm64"
for mode in strict provenance tsan full off; do
    ./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=$mode tests/test_mt_stress.fsc -o "$OUT/test_mt_stress_arm64_${mode}"
done
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast tests/test_mt_hardening.fsc -o "$OUT/test_mt_hardening_arm64"

# 2b. Apple Silicon runtime memory trap binaries (must exit 134 with diagnostic)
cat << 'EOF' > "$OUT/tmp_src/trap_oob.fsc"
fn read_oob(s: []i64, i: i64) -> i64 { return s[i] }
fn main() -> i64 {
    var a: [4]i64
    a[0] = 1; a[1] = 2; a[2] = 3; a[3] = 4
    let s = a[0..4]
    return read_oob(s, 4)
}
EOF
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast "$OUT/tmp_src/trap_oob.fsc" -o "$OUT/trap_oob_arm64"

cat << 'EOF' > "$OUT/tmp_src/trap_dfree.fsc"
import std.mem
fn main() -> i64 {
    let p = heap_alloc(64)
    heap_free(p)
    heap_free(p)
    return 0
}
EOF
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=fast --no-mem-audit "$OUT/tmp_src/trap_dfree.fsc" -o "$OUT/trap_dfree_arm64"

cat << 'EOF' > "$OUT/tmp_src/trap_uaf.fsc"
import std.mem
fn main() -> i64 {
    let p = heap_alloc(64)
    p[0] = 42 as u8
    heap_free(p)
    return p[0] as i64
}
EOF
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=strict --no-mem-audit "$OUT/tmp_src/trap_uaf.fsc" -o "$OUT/trap_uaf_arm64"

cat << 'EOF' > "$OUT/tmp_src/trap_prov.fsc"
import std.mem
fn main() -> i64 {
    let a = heap_alloc(32)
    let b = heap_alloc(32)
    b[0] = 99 as u8
    let diff = (b as i64) - (a as i64)
    let forged = a + diff
    let v = forged[0] as i64
    heap_free(a)
    heap_free(b)
    return v
}
EOF
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=provenance --no-mem-audit "$OUT/tmp_src/trap_prov.fsc" -o "$OUT/trap_prov_arm64"

cat << 'EOF' > "$OUT/tmp_src/trap_uninit.fsc"
import std.mem
@inline(never)
fn read_byte(p: *u8) -> i64 { return p[0] as i64 }
fn main() -> i64 {
    let p = heap_alloc(64)
    let v = read_byte(p)
    heap_free(p)
    return v
}
EOF
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=strict --no-mem-audit "$OUT/tmp_src/trap_uninit.fsc" -o "$OUT/trap_uninit_arm64"

cat << 'EOF' > "$OUT/tmp_src/trap_stack_oob.fsc"
import std.mem
@inline(never)
fn smash(p: *u8, n: i64) { mem_set_bytes(p, 0x5Au8, n) }
fn main() -> i64 {
    var a: [32]u8
    smash(&a[0], 48)
    return a[0] as i64
}
EOF
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=strict --no-mem-audit "$OUT/tmp_src/trap_stack_oob.fsc" -o "$OUT/trap_stack_oob_arm64"

cat << 'EOF' > "$OUT/tmp_src/trap_cfi.fsc"
fn callee1(a: i64) -> i64 { return a + 1 }
@inline(never)
fn call2(f: fn(i64, i64) -> i64) -> i64 { return f(10, 20) }
fn main() -> i64 {
    let f1: fn(i64) -> i64 = callee1
    let f2: fn(i64, i64) -> i64 = f1 as fn(i64, i64) -> i64
    return call2(f2)
}
EOF
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --memory=strict --no-mem-audit "$OUT/tmp_src/trap_cfi.fsc" -o "$OUT/trap_cfi_arm64"

# 3. Apple Silicon shared library (.dylib)
cat > "$OUT/tmp_src/lib_mac.fsc" << 'EOF'
import std.mem

@export
fn fs_add(a: i64, b: i64) -> i64 { return a + b }

@export
fn fs_alloc_sum(n: i64) -> i64 {
    let p = heap_alloc(n * 8) as *i64
    var i: i64 = 0
    while i < n { p[i] = i + 1; i += 1 }
    var s: i64 = 0
    i = 0
    while i < n { s += p[i]; i += 1 }
    heap_free(p as *u8)
    if !mem_is_mt() { return -1 }
    return s
}
EOF
./build/ficshc -O2 --target=aarch64-macos --cpu=apple-m1 --shared "$OUT/tmp_src/lib_mac.fsc" -o "$OUT/libficsh_arm64.dylib"

# 4. x86_64-macos binaries (codesign --verify and Rosetta 2)
./build/ficshc -O2 --target=x86_64-macos tests/test_std_full.fsc -o "$OUT/test_std_x64"
./build/ficshc -O2 --target=x86_64-macos tests/test_std_f64_print.fsc -o "$OUT/test_std_f64_print_x64"
./build/ficshc -O2 --target=x86_64-macos tests/test_ir_opts.fsc -o "$OUT/test_ir_opts_x64"
for t in test_std_fs test_std_dynlib test_std_env test_std_process; do
    ./build/ficshc -O2 --target=x86_64-macos --memory=fast --mem-warnings-as-errors tests/${t}.fsc -o "$OUT/${t}_x64"
done
./build/ficshc -O2 --target=x86_64-macos --shared "$OUT/tmp_src/lib_mac.fsc" -o "$OUT/libficsh_x64.dylib"

rm -rf "$OUT/tmp_src"
chmod +x "$OUT/ficshc_arm64" "$OUT"/test_* "$OUT"/trap_*
if command -v python3 >/dev/null 2>&1 && [ -f tests/tools/audit_binaries.py ]; then
    for f in "$OUT"/*; do
        case "$f" in
            *.dylib) python3 tests/tools/audit_binaries.py --macho "$f" --expect-dylib ;;
            *)       python3 tests/tools/audit_binaries.py --macho "$f" ;;
        esac
    done
fi
echo "ok: cross-compiled macOS Mach-O bundle in $OUT"
