#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Comprehensive regression suite for std.fs, std.dynlib, std.env, std.process,
# strict extern fn redzone/uninit/CFI behavior, static ELF purity, resource
# tracking, std.mem ST/MT strict codegen, and 6-target binary auditing.

set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

FICSHC="${1:-./build/ficshc}"
OUT="build/test_std_os_layers"
rm -rf "$OUT"
mkdir -p "$OUT"

cleanup() {
    rm -rf "$OUT" ficsh_std_fs_test_dir ficsh_proc_cwd_test ficsh_static_elf_tmp
}
trap cleanup EXIT

expect_check_fail() {
    name="$1"
    src="$2"
    if "$FICSHC" --check "$src" >/dev/null 2>&1; then
        echo "FAIL: expected static audit failure for $name, but --check succeeded" >&2
        exit 1
    fi
}

expect_trap_134() {
    name="$1"
    bin="$2"
    pattern="$3"
    set +e
    msg=$("$bin" 2>&1)
    rc=$?
    set -e
    if [ "$rc" -ne 134 ]; then
        echo "FAIL: expected exit 134 for $name, got rc=$rc" >&2
        echo "$msg" >&2
        exit 1
    fi
    if [ -n "$pattern" ] && ! printf '%s\n' "$msg" | grep -Eq "$pattern"; then
        echo "FAIL: $name stderr did not match /$pattern/:" >&2
        echo "$msg" >&2
        exit 1
    fi
}

# 1. Core cross-platform stdlib suites across all 7 memory modes + optimization levels
echo "  [std-os 1/8] Running std.fs, std.dynlib, std.env, std.process across all 7 memory modes & -O0/-O2/-O3/-Oz..."
for t in test_std_fs test_std_dynlib test_std_env test_std_process; do
    for mode in off fast verified strict provenance tsan full; do
        bin="$OUT/${t}_${mode}"
        "$FICSHC" -O2 --memory="$mode" --mem-warnings-as-errors "tests/${t}.fsc" -o "$bin"
        "$bin" >/dev/null
    done
    for opt in -O0 -O3 -Oz; do
        for mode in fast strict; do
            bin="$OUT/${t}_${mode}_${opt}"
            "$FICSHC" "$opt" --memory="$mode" --mem-warnings-as-errors "tests/${t}.fsc" -o "$bin"
            "$bin" >/dev/null
        done
    done
done

# 2. Static ELF zero-libc purity check (std.fs + std.process + unused std.env import)
echo "  [std-os 2/8] Verifying static zero-libc ELF purity for std.fs + std.process..."
cat > "$OUT/static_purity.fsc" << 'EOF'
import std.os
import std.fs
import std.process
import std.env  // Imported but uncalled: dead-extern compaction must keep ELF static!

fn main(argc: i64, argv: **u8) -> i64 {
    if argc >= 2 && argv[1][0] == ('-' as u8) { return 11 }
    var exe: [1024]u8
    let en = fs_exe_path(exe[..])
    if en <= 0 { return 1 }
    var st: FsStat
    if fs_stat(&exe[0], &st) != 0 || st.kind != FS_KIND_FILE { return 2 }
    if fs_mkdir_p("ficsh_static_elf_tmp/sub", 0x1ED) != 0 { return 3 }
    let d = fs_dir_open("ficsh_static_elf_tmp")
    if d == null { return 4 }
    var ent: FsDirEntry
    var found = false
    while fs_dir_next(d, &ent) {
        if ent.name[0] == ('s' as u8) && ent.name[1] == ('u' as u8) && ent.name[2] == ('b' as u8) && ent.name[3] == 0u8 {
            found = true
        }
    }
    fs_dir_close(d)
    fs_rmdir("ficsh_static_elf_tmp/sub")
    fs_rmdir("ficsh_static_elf_tmp")
    if !found { return 5 }

    var child_argv: [2]*const u8 = [(&exe[0]) as *const u8, "-c"]
    var pst: ProcStatus
    if proc_run(child_argv[..], null as *const ProcOpts, &pst) != 0 { return 6 }
    if !pst.exited || pst.exit_code != 11 { return 7 }
    return 0
}
EOF
"$FICSHC" -O2 --memory=fast --mem-warnings-as-errors "$OUT/static_purity.fsc" -o "$OUT/static_purity"
"$OUT/static_purity"
READELF=""
if command -v readelf >/dev/null 2>&1; then READELF="readelf"
elif command -v llvm-readelf >/dev/null 2>&1; then READELF="llvm-readelf"
fi
if [ -n "$READELF" ]; then
    if $READELF -lW "$OUT/static_purity" | grep -q 'DYNAMIC'; then
        echo "FAIL: std.fs + std.process binary unexpectedly linked PT_DYNAMIC/libc" >&2
        $READELF -dW "$OUT/static_purity" >&2 || true
        exit 1
    fi
fi

# 3. Static auditor negative tests (leaks, use-after-close, double-close, cross-kind)
echo "  [std-os 3/8] Verifying static auditor catches leaks, UAC, double-close, and cross-kind..."
cat > "$OUT/neg_leak_dir.fsc" << 'EOF'
import std.fs
fn main() -> i64 {
    let d = fs_dir_open(".")
    if d == null { return 1 }
    return 0
}
EOF
expect_check_fail "leak FsDir" "$OUT/neg_leak_dir.fsc"

cat > "$OUT/neg_leak_dynlib.fsc" << 'EOF'
import std.dynlib
fn main() -> i64 {
    let h = dynlib_open("libc.so.6", DYNLIB_LAZY)
    if h == null { return 1 }
    return 0
}
EOF
expect_check_fail "leak DynLib" "$OUT/neg_leak_dynlib.fsc"

cat > "$OUT/neg_leak_proc.fsc" << 'EOF'
import std.fs
import std.process
fn main() -> i64 {
    var exe: [512]u8
    if fs_exe_path(exe[..]) <= 0 { return 1 }
    var argv: [1]*const u8 = [(&exe[0]) as *const u8]
    let p = proc_spawn(argv[..], null as *const ProcOpts)
    if p == null { return 1 }
    return 0
}
EOF
expect_check_fail "leak Process" "$OUT/neg_leak_proc.fsc"

cat > "$OUT/neg_uac_dir.fsc" << 'EOF'
import std.fs
fn main() -> i64 {
    let d = fs_dir_open(".")
    if d == null { return 1 }
    fs_dir_close(d)
    var ent: FsDirEntry
    if fs_dir_next(d, &ent) { return 2 }
    return 0
}
EOF
expect_check_fail "use-after-close FsDir" "$OUT/neg_uac_dir.fsc"

cat > "$OUT/neg_uac_dynlib.fsc" << 'EOF'
import std.dynlib
fn main() -> i64 {
    let h = dynlib_open("libc.so.6", DYNLIB_LAZY)
    if h == null { return 1 }
    dynlib_close(h)
    let p = dynlib_sym(h, "abs")
    if p != null { return 2 }
    return 0
}
EOF
expect_check_fail "use-after-close DynLib" "$OUT/neg_uac_dynlib.fsc"

cat > "$OUT/neg_uac_proc.fsc" << 'EOF'
import std.fs
import std.process
fn main() -> i64 {
    var exe: [512]u8
    if fs_exe_path(exe[..]) <= 0 { return 1 }
    var argv: [1]*const u8 = [(&exe[0]) as *const u8]
    let p = proc_spawn(argv[..], null as *const ProcOpts)
    if p == null { return 1 }
    proc_close(p)
    return proc_pid(p)
}
EOF
expect_check_fail "use-after-close Process" "$OUT/neg_uac_proc.fsc"

cat > "$OUT/neg_dclose_dir.fsc" << 'EOF'
import std.fs
fn main() -> i64 {
    let d = fs_dir_open(".")
    if d == null { return 1 }
    fs_dir_close(d)
    fs_dir_close(d)
    return 0
}
EOF
expect_check_fail "double-close FsDir" "$OUT/neg_dclose_dir.fsc"

cat > "$OUT/neg_dclose_dynlib.fsc" << 'EOF'
import std.dynlib
fn main() -> i64 {
    let h = dynlib_open("libc.so.6", DYNLIB_LAZY)
    if h == null { return 1 }
    dynlib_close(h)
    dynlib_close(h)
    return 0
}
EOF
expect_check_fail "double-close DynLib" "$OUT/neg_dclose_dynlib.fsc"

cat > "$OUT/neg_dclose_proc.fsc" << 'EOF'
import std.fs
import std.process
fn main() -> i64 {
    var exe: [512]u8
    if fs_exe_path(exe[..]) <= 0 { return 1 }
    var argv: [1]*const u8 = [(&exe[0]) as *const u8]
    let p = proc_spawn(argv[..], null as *const ProcOpts)
    if p == null { return 1 }
    var st: ProcStatus
    let _ = proc_wait(p, &st)
    proc_close(p)
    return 0
}
EOF
expect_check_fail "double-close Process (wait+close)" "$OUT/neg_dclose_proc.fsc"

cat > "$OUT/neg_cross_kind.fsc" << 'EOF'
import std.fs
import std.dynlib
fn main() -> i64 {
    let d = fs_dir_open(".")
    if d == null { return 1 }
    dynlib_close(d as *void)
    return 0
}
EOF
expect_check_fail "cross-kind close (FsDir -> dynlib_close)" "$OUT/neg_cross_kind.fsc"

# 4. Runtime resource trap tests (--no-mem-audit, fast & strict)
echo "  [std-os 4/8] Verifying runtime resource traps (leak, UAC, double-close, cross-kind) in fast & strict..."
cat > "$OUT/rt_leak_proc.fsc" << 'EOF'
import std.fs
import std.process
fn main(argc: i64, argv: **u8) -> i64 {
    if argc >= 2 { return 0 }
    var exe: [512]u8
    if fs_exe_path(exe[..]) <= 0 { return 1 }
    var child_argv: [2]*const u8 = [(&exe[0]) as *const u8, "child"]
    let p = proc_spawn(child_argv[..], null as *const ProcOpts)
    if p == null { return 2 }
    return 0
}
EOF

for mode in fast strict; do
    "$FICSHC" -O2 --memory="$mode" --no-mem-audit "$OUT/neg_leak_dir.fsc" -o "$OUT/rt_leak_dir_$mode"
    expect_trap_134 "rt leak FsDir ($mode)" "$OUT/rt_leak_dir_$mode" "resource leak|unclosed"

    "$FICSHC" -O2 --memory="$mode" --no-mem-audit "$OUT/neg_leak_dynlib.fsc" -o "$OUT/rt_leak_dynlib_$mode"
    expect_trap_134 "rt leak DynLib ($mode)" "$OUT/rt_leak_dynlib_$mode" "resource leak|unclosed"

    "$FICSHC" -O2 --memory="$mode" --no-mem-audit "$OUT/rt_leak_proc.fsc" -o "$OUT/rt_leak_proc_$mode"
    expect_trap_134 "rt leak Process ($mode)" "$OUT/rt_leak_proc_$mode" "resource leak|unclosed"

    "$FICSHC" -O2 --memory="$mode" --no-mem-audit "$OUT/neg_uac_dynlib.fsc" -o "$OUT/rt_uac_dynlib_$mode"
    expect_trap_134 "rt UAC DynLib ($mode)" "$OUT/rt_uac_dynlib_$mode" "use-after-close|closed|resource"

    "$FICSHC" -O2 --memory="$mode" --no-mem-audit "$OUT/neg_dclose_dynlib.fsc" -o "$OUT/rt_dclose_dynlib_$mode"
    expect_trap_134 "rt double-close DynLib ($mode)" "$OUT/rt_dclose_dynlib_$mode" "double-close|already closed|resource"

    "$FICSHC" -O2 --memory="$mode" --no-mem-audit "$OUT/neg_cross_kind.fsc" -o "$OUT/rt_xkind_$mode"
    expect_trap_134 "rt cross-kind ($mode)" "$OUT/rt_xkind_$mode" "mismatch|resource|wrong"
done

# 5. Strict extern fn(...) compiler fix: redzone overflow detection + CFI message
echo "  [std-os 5/8] Verifying strict extern fn redzone overflow detection and CFI diagnostic hint..."
cat > "$OUT/trap_extern_fn_redzone.fsc" << 'EOF'
import std.dynlib
import std.mem

fn main() -> i64 {
    let lib = dynlib_open("libc.so.6", DYNLIB_LAZY)
    if lib == null { return 1 }
    defer dynlib_close(lib)
    let p_memset = dynlib_sym(lib, "memset")
    if p_memset == null { return 2 }
    let f_memset = p_memset as extern fn(*u8, i32, u64) -> *u8
    let buf = heap_alloc(32)
    if buf == null { return 3 }
    defer heap_free(buf)
    // Intentionally clobber 8 bytes past the 32-byte allocation into the 0xFE redzone
    f_memset(buf, 0x41i32, 40u64)
    return buf[0] as i64
}
EOF

for opt in -O0 -O2; do
    "$FICSHC" "$opt" --memory=strict --no-mem-audit "$OUT/trap_extern_fn_redzone.fsc" -o "$OUT/trap_ext_rz_${opt}"
    expect_trap_134 "extern fn redzone ($opt)" "$OUT/trap_ext_rz_${opt}" "external library buffer overflow detected"
done

cat > "$OUT/trap_dlsym_cfi.fsc" << 'EOF'
import std.dynlib

@inline(never)
fn call_ficsh_fn(f: fn(i32) -> i32) -> i32 {
    return f(-7i32)
}

fn main() -> i64 {
    let lib = dynlib_open("libc.so.6", DYNLIB_LAZY)
    if lib == null { return 1 }
    defer dynlib_close(lib)
    let p_abs = dynlib_sym(lib, "abs")
    if p_abs == null { return 2 }
    // Wrongly cast a dlsym foreign pointer to closed-world fn(...) instead of extern fn(...)
    let bad_f = p_abs as fn(i32) -> i32
    return call_ficsh_fn(bad_f) as i64
}
EOF
"$FICSHC" -O2 --memory=strict --no-mem-audit "$OUT/trap_dlsym_cfi.fsc" -o "$OUT/trap_dlsym_cfi"
expect_trap_134 "dlsym fn(...) CFI hint" "$OUT/trap_dlsym_cfi" "invalid indirect function call target \(CFI\) detected \(use 'extern fn\(\.\.\.\)' for foreign/dlsym pointers\)"

# 6. Strict std.mem ST + MT/opaque-FFI regression (__ficsh_rt_mru_on_st_free)
echo "  [std-os 6/8] Verifying strict std.mem ST + MT + opaque-FFI codegen (__ficsh_rt_mru_on_st_free)..."
cat > "$OUT/mem_mru_st.fsc" << 'EOF'
import std.mem

fn main() -> i64 {
    var i: i64 = 0
    while i < 128 {
        let p = heap_alloc(48)
        if p == null { return 1 }
        p[0] = (i & 0x7F) as u8
        p[47] = 0x5Au8
        let q = heap_realloc(p, 192)
        if q == null { heap_free(p); return 2 }
        if q[0] != ((i & 0x7F) as u8) || q[47] != 0x5Au8 { heap_free(q); return 3 }
        heap_free(q)
        i += 1
    }
    // Large mmap allocation (> slab threshold)
    let big = heap_alloc(131072)
    if big == null { return 4 }
    big[0] = 0xAAu8
    big[131071] = 0xBBu8
    if big[0] != 0xAAu8 || big[131071] != 0xBBu8 { heap_free(big); return 5 }
    heap_free(big)
    return 0
}
EOF

cat > "$OUT/mem_mru_mt_ffi.fsc" << 'EOF'
import std.mem
import std.sync
import std.dynlib

fn worker(arg: *i64) {
    let seed = (*arg) & 0xFF
    var i: i64 = 0
    while i < 64 {
        let p = heap_alloc(64)
        if p != null {
            p[0] = seed as u8
            p[63] = (i & 0x7F) as u8
            heap_free(p)
        }
        i += 1
    }
}

fn main() -> i64 {
    // Opaque FFI + multithreading forces MT allocator/MRU path
    let lib = dynlib_open("libc.so.6", DYNLIB_LAZY)
    if lib != null {
        let p_abs = dynlib_sym(lib, "abs")
        if p_abs != null {
            let f_abs = p_abs as extern fn(i32) -> i32
            if f_abs(-5i32) != 5i32 { dynlib_close(lib); return 1 }
        }
        dynlib_close(lib)
    }
    var s0: i64 = 1
    var s1: i64 = 2
    var t0 = thread_spawn[i64](worker, &s0)
    var t1 = thread_spawn[i64](worker, &s1)
    let ok0 = thread_join(&t0)
    let ok1 = thread_join(&t1)
    if !ok0 || !ok1 { return 2 }
    let big = heap_alloc(131072)
    if big == null { return 3 }
    big[0] = 7u8
    heap_free(big)
    return 0
}
EOF

for src in mem_mru_st mem_mru_mt_ffi; do
    for mode in off fast verified strict provenance tsan full; do
        "$FICSHC" -O2 --memory="$mode" --mem-warnings-as-errors "$OUT/${src}.fsc" -o "$OUT/${src}_${mode}"
        "$OUT/${src}_${mode}"
    done
    for san in quarantine uninit cfi provenance; do
        "$FICSHC" -O2 --memory=fast --sanitize="$san" --mem-warnings-as-errors "$OUT/${src}.fsc" -o "$OUT/${src}_san_${san}"
        "$OUT/${src}_san_${san}"
    done
done

# 7. Cross-target compilation & binary format / baseline ISA audit across all 6 targets
echo "  [std-os 7/8] Auditing all 4 new stdlib suites across all 6 targets (ELF/PE/Mach-O + baseline ISA)..."
HAS_AUDIT=0
if command -v python3 >/dev/null 2>&1 && [ -f tests/tools/audit_binaries.py ]; then
    HAS_AUDIT=1
fi

for t in test_std_fs test_std_dynlib test_std_env test_std_process; do
    for tgt in x86_64-linux aarch64-linux aarch64-android x86_64-windows aarch64-macos x86_64-macos; do
        ext=""
        if [ "$tgt" = "x86_64-windows" ]; then ext=".exe"; fi
        bin="$OUT/xt_${t}_${tgt}${ext}"
        "$FICSHC" -O2 --target="$tgt" --cpu=baseline --memory=strict --mem-warnings-as-errors "tests/${t}.fsc" -o "$bin"
        if [ "$HAS_AUDIT" -eq 1 ]; then
            case "$tgt" in
                x86_64-linux)
                    python3 tests/tools/audit_binaries.py --elf "$bin" --x64-baseline "$bin" >/dev/null
                    ;;
                aarch64-linux|aarch64-android)
                    python3 tests/tools/audit_binaries.py --elf "$bin" --arm64-baseline "$bin" --allow-cfi-prefix >/dev/null
                    ;;
                x86_64-windows)
                    python3 tests/tools/audit_binaries.py --pe "$bin" --x64-baseline "$bin" >/dev/null
                    ;;
                aarch64-macos|x86_64-macos)
                    python3 tests/tools/audit_binaries.py --macho "$bin" >/dev/null
                    ;;
            esac
        fi
    done
done

# 8. Win64 live execution under Wine (when installed)
if command -v wine >/dev/null 2>&1; then
    echo "  [std-os 8/8] Running Win64 std.fs, std.dynlib, std.env, std.process under Wine (off/fast/strict/provenance)..."
    for t in test_std_fs test_std_dynlib test_std_env test_std_process; do
        for mode in off fast strict provenance; do
            bin="$OUT/win_${t}_${mode}.exe"
            "$FICSHC" -O2 --target=x86_64-windows --memory="$mode" --mem-warnings-as-errors "tests/${t}.fsc" -o "$bin"
            WINEDEBUG=-all wine "$bin" >/dev/null
        done
    done
else
    echo "  [std-os 8/8] (wine not installed; skipping Win64 runtime execution)"
fi

echo "  ok: std.fs, std.dynlib, std.env, std.process + strict extern fn + std.mem MRU + 6-target audit passed"
