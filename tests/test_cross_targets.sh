#!/bin/sh
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Cross-target and shared-library audit:
#   1. Linux x86-64 --shared .so (-O2, -Oz, 0-import) + C dlopen/pthread test
#   2. x86_64-macos Mach-O exe & .dylib (reproducibility, SHA-256 codesig, GOT)
#   3. aarch64-linux PIE & ficshc (64KB align, no x18, baseline/A53 ISA)
#   4. aarch64-android PIE & JNI .so (-Oz section headers, 16KB align, Bionic)
#   5. aarch64-macos Apple Silicon exe, .dylib & ficshc (16KB, SHA-256 sig)
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

OUT="build/cross_audit"
rm -rf "$OUT"
mkdir -p "$OUT"

# --- 1. Linux x86-64 --shared .so (-O2, -Oz, 0-import -Oz) ---
cat > "$OUT/lib_demo.fsc" << 'EOF'
import std.mem

extern "libc.so.6" fn strlen(s: *u8) -> i64

@export
fn fs_add(a: i64, b: i64) -> i64 { return a + b }

@export
fn fs_is_mt_ready() -> i64 {
    if mem_is_mt() { return 1 }
    return 0
}

@export
fn fs_alloc_sum(n: i64) -> i64 {
    let p = heap_alloc(n * 8) as *i64
    var i: i64 = 0
    while i < n { p[i] = i + 1; i += 1 }
    var s: i64 = 0
    i = 0
    while i < n { s += p[i]; i += 1 }
    heap_free(p as *u8)
    return s
}

@export
fn fs_c_strlen(s: *u8) -> i64 { return strlen(s) }
EOF

cat > "$OUT/lib_pure.fsc" << 'EOF'
@export
fn pure_mul(a: i64, b: i64) -> i64 { return a * b }
EOF

./build/ficshc "$OUT/lib_demo.fsc" --shared --soname libficsh_demo.so.1 -O2 -o "$OUT/libdemo_o2.so"
./build/ficshc "$OUT/lib_demo.fsc" --shared --soname libficsh_demo.so.1 -Oz -o "$OUT/libdemo_oz.so"
./build/ficshc "$OUT/lib_pure.fsc" --shared -Oz -o "$OUT/libpure_oz.so"

READELF=""
if command -v llvm-readelf >/dev/null 2>&1; then READELF="llvm-readelf"
elif command -v readelf >/dev/null 2>&1; then READELF="readelf"
fi

if [ -n "$READELF" ]; then
    $READELF -lW "$OUT/libdemo_oz.so" | grep -q 'GNU_STACK.*RW'
    $READELF -SW "$OUT/libdemo_oz.so" | grep -q '\.dynsym'
    $READELF -dW "$OUT/libdemo_oz.so" | grep -q 'libficsh_demo.so.1'
    # Verify GNU symbol versioning on glibc hosts (auto @@ default + explicit @VER override)
    if $READELF -SW "$OUT/libdemo_o2.so" | grep -q '\.gnu\.version_r'; then
        $READELF -SW "$OUT/libdemo_o2.so" | grep -q '\.gnu\.version '
        $READELF -dW "$OUT/libdemo_o2.so" | grep -q 'VERNEED'
        $READELF -dW "$OUT/libdemo_o2.so" | grep -q 'VERSYM'
        $READELF -V "$OUT/libdemo_o2.so" | grep -q 'GLIBC_'
    fi
fi

# Verify explicit @link_name("sym@@VER") and automatic @@ default resolution for versioned .so symbols
cat > "$OUT/ver_explicit.fsc" << 'EOF'
@abi("c")
@link_name("puts@@GLIBC_2.2.5")
extern "libc.so.6" fn c_puts(s: *const u8) -> i32
fn main() -> i64 {
    c_puts("ok: explicit @link_name symbol version")
    return 0
}
EOF
./build/ficshc "$OUT/ver_explicit.fsc" -O2 -o "$OUT/ver_explicit"
if [ -n "$READELF" ]; then
    $READELF -SW "$OUT/ver_explicit" | grep -q '\.gnu\.version_r'
    $READELF -V "$OUT/ver_explicit" | grep -q 'GLIBC_2\.2\.5'
fi
if [ -f /lib64/ld-linux-x86-64.so.2 ] || [ -f /lib/x86_64-linux-gnu/libc.so.6 ] || [ -f /usr/lib/libc.so.6 ]; then
    "$OUT/ver_explicit" >/dev/null
fi
if [ -f /usr/lib/libasound.so.2 ] || [ -f /usr/lib/x86_64-linux-gnu/libasound.so.2 ] || [ -f /usr/lib64/libasound.so.2 ]; then
    cat > "$OUT/ver_alsa.fsc" << 'EOF'
@abi("c")
extern "libasound.so.2" fn snd_pcm_hw_params_set_rate_near(pcm: *void, params: *void, val: *u32, dir: *i32) -> i32
@abi("c")
extern "libasound.so.2" fn snd_asoundlib_version() -> *const u8
fn main() -> i64 {
    let v = snd_asoundlib_version()
    if v == null || v[0] == (0 as u8) { return 1 }
    if false {
        var r: u32 = 48000 as u32
        var d: i32 = 0 as i32
        snd_pcm_hw_params_set_rate_near(null, null, &r, &d)
    }
    return 0
}
EOF
    ./build/ficshc "$OUT/ver_alsa.fsc" -O2 -o "$OUT/ver_alsa"
    if [ -n "$READELF" ]; then
        $READELF -V "$OUT/ver_alsa" | grep -q 'ALSA_0\.9\.0rc4'
        $READELF --dyn-syms -W "$OUT/ver_alsa" | grep -q 'snd_pcm_hw_params_set_rate_near@ALSA_0\.9\.0rc4'
    fi
    "$OUT/ver_alsa"
fi

if command -v gcc >/dev/null 2>&1; then
    cat > "$OUT/dltest.c" << 'EOF'
#include <stdio.h>
#include <stdlib.h>
#include <dlfcn.h>
#include <pthread.h>
#include <stdint.h>

typedef int64_t (*add_fn)(int64_t, int64_t);
typedef int64_t (*i0_fn)(void);
typedef int64_t (*i1_fn)(int64_t);
typedef int64_t (*str_fn)(const char *);
static i1_fn g_sum = NULL;

static void *worker(void *arg) {
    (void)arg;
    for (int i = 0; i < 100; i++) {
        if (g_sum(64) != 2080) { fprintf(stderr, "FAIL: thread sum\n"); exit(1); }
    }
    return NULL;
}

static void run_one(const char *path) {
    void *h = dlopen(path, RTLD_NOW);
    if (!h) { fprintf(stderr, "dlopen(%s): %s\n", path, dlerror()); exit(1); }
    add_fn f_add = (add_fn)dlsym(h, "fs_add");
    i0_fn  f_mt  = (i0_fn)dlsym(h, "fs_is_mt_ready");
    i1_fn  f_sum = (i1_fn)dlsym(h, "fs_alloc_sum");
    str_fn f_len = (str_fn)dlsym(h, "fs_c_strlen");
    if (!f_add || !f_mt || !f_sum || !f_len) { fprintf(stderr, "dlsym fail\n"); exit(1); }
    if (f_add(19, 23) != 42 || f_mt() != 1 || f_sum(100) != 5050 || f_len("ficsh") != 5) {
        fprintf(stderr, "FAIL: bad results on %s\n", path); exit(1);
    }
    g_sum = f_sum;
    pthread_t th[4];
    for (int i = 0; i < 4; i++) pthread_create(&th[i], NULL, worker, NULL);
    for (int i = 0; i < 4; i++) pthread_join(th[i], NULL);
    dlclose(h);
}

int main(void) {
    run_one("build/cross_audit/libdemo_o2.so");
    run_one("build/cross_audit/libdemo_oz.so");
    void *hp = dlopen("build/cross_audit/libpure_oz.so", RTLD_NOW);
    if (!hp) { fprintf(stderr, "dlopen pure: %s\n", dlerror()); exit(1); }
    add_fn f_mul = (add_fn)dlsym(hp, "pure_mul");
    if (!f_mul || f_mul(6, 7) != 42) { fprintf(stderr, "FAIL: pure_mul\n"); exit(1); }
    dlclose(hp);
    return 0;
}
EOF
    gcc -O2 "$OUT/dltest.c" -ldl -lpthread -o "$OUT/dltest"
    "$OUT/dltest"
fi
echo "  ok: Linux x86-64 --shared .so (-O2, -Oz, 0-import, MT dlopen/dlsym) verified"

# --- 2. Cross-target sources ---
cat > "$OUT/cross_app.fsc" << 'EOF'
import std.io
import std.mem
import std.sync
import std.net

fn worker(p: *i64) { p[0] = p[0] + 1 }

@export
fn exported_mul(a: i64, b: i64) -> i64 { return a * b }

fn main() -> i64 {
    var m: Mutex
    mutex_lock(&m)
    mutex_unlock(&m)
    var v: i64 = 41
    var t = thread_spawn[i64](worker, &v)
    thread_join(&t)
    let fd = net_tcp_socket()
    if fd >= 0 { net_close(fd) }
    let p = heap_alloc(40000)
    heap_free(p)
    io_println("Cross OK")
    return exported_mul(v, 2)
}
EOF

cat > "$OUT/cross_lib.fsc" << 'EOF'
import std.mem
import std.net

@export
fn Java_com_ficsh_Bridge_add(env: *void, thiz: *void, a: i64, b: i64) -> i64 { return a + b }

@export
fn Java_com_ficsh_Bridge_allocCheck(env: *void, thiz: *void, n: i64) -> i64 {
    let p = heap_alloc(n)
    heap_free(p)
    if mem_is_mt() { return n }
    return -1
}
EOF

CORE_NO_HOST="compiler/common.fsc compiler/types.fsc compiler/lexer.fsc compiler/ir.fsc compiler/frontend_decl.fsc compiler/frontend_expr.fsc compiler/mem_audit.fsc compiler/mem_rt.fsc compiler/ir_opt.fsc compiler/ra_core.fsc compiler/enc_x64.fsc compiler/backend_x64.fsc compiler/enc_arm64.fsc compiler/backend_arm64.fsc compiler/emit_elf64.fsc compiler/emit_pe64.fsc compiler/sha256.fsc compiler/emit_macho64.fsc compiler/main.fsc"

# --- 3. x86_64-macos & aarch64-macos Mach-O builds (including Apple Silicon ficshc) ---
./build/ficshc --target=x86_64-macos -O2 "$OUT/cross_app.fsc" -o "$OUT/mac_x64_a"
./build/ficshc --target=x86_64-macos -O2 "$OUT/cross_app.fsc" -o "$OUT/mac_x64_b"
cmp "$OUT/mac_x64_a" "$OUT/mac_x64_b"
./build/ficshc --target=x86_64-macos --shared --soname @rpath/libficsh.dylib -O2 "$OUT/cross_lib.fsc" -o "$OUT/libmac_x64.dylib"

./build/ficshc --target=aarch64-macos --cpu=apple-m1 -O2 "$OUT/cross_app.fsc" -o "$OUT/mac_arm64_a"
./build/ficshc --target=aarch64-macos --cpu=apple-m1 -O2 "$OUT/cross_app.fsc" -o "$OUT/mac_arm64_b"
cmp "$OUT/mac_arm64_a" "$OUT/mac_arm64_b"
./build/ficshc --target=aarch64-macos --cpu=apple-m1 --shared --soname @rpath/libficsh.dylib -O2 "$OUT/cross_lib.fsc" -o "$OUT/libmac_arm64.dylib"

./build/ficshc --target=aarch64-macos --cpu=apple-m1 -O2 $CORE_NO_HOST compiler/host_macos.fsc compiler/host_cpu_arm64.fsc -o "$OUT/ficshc_arm64_macos_a"
./build/ficshc --target=aarch64-macos --cpu=apple-m1 -O2 $CORE_NO_HOST compiler/host_macos.fsc compiler/host_cpu_arm64.fsc -o "$OUT/ficshc_arm64_macos_b"
cmp "$OUT/ficshc_arm64_macos_a" "$OUT/ficshc_arm64_macos_b"

# --- 4. aarch64-linux & aarch64-android ELF64 PIE / JNI .so builds ---
./build/ficshc --target=aarch64-linux --cpu=baseline -O2 "$OUT/cross_app.fsc" -o "$OUT/linux_arm64_app"
./build/ficshc --target=aarch64-linux --cpu=baseline -O2 $CORE_NO_HOST compiler/host_linux_arm64.fsc compiler/host_cpu_arm64.fsc -o "$OUT/ficshc_arm64_linux"
./build/ficshc --target=aarch64-android --cpu=baseline -Oz "$OUT/cross_app.fsc" -o "$OUT/android_app_oz"
./build/ficshc --target=aarch64-android --cpu=baseline --shared --soname libficsh_jni.so -Oz "$OUT/cross_lib.fsc" -o "$OUT/libficsh_jni.so"

# --- 5. ELF64 alignment / section-header / Bionic loader invariants ---
if [ -n "$READELF" ]; then
    $READELF -lW "$OUT/linux_arm64_app"   | grep 'LOAD' | grep -q '0x10000'
    $READELF -lW "$OUT/linux_arm64_app"   | grep -q 'PHDR'
    $READELF -lW "$OUT/linux_arm64_app"   | grep -q 'GNU_STACK.*RW'
    $READELF -lW "$OUT/android_app_oz"    | grep -q '/system/bin/linker64'
    $READELF -lW "$OUT/android_app_oz"    | grep -q 'PHDR'
    $READELF -lW "$OUT/android_app_oz"    | grep -q 'GNU_STACK.*RW'
    $READELF -lW "$OUT/android_app_oz"    | grep 'LOAD' | grep -q '0x4000'
    $READELF -dW "$OUT/android_app_oz"    | grep -q 'libc.so'
    $READELF -SW "$OUT/android_app_oz"    | grep -q '\.dynsym'
    $READELF -lW "$OUT/libficsh_jni.so"   | grep 'LOAD' | grep -q '0x4000'
    $READELF -SW "$OUT/libficsh_jni.so"   | grep -q '\.dynsym'
    $READELF -dW "$OUT/libficsh_jni.so"   | grep -q 'libficsh_jni.so'
    $READELF --dyn-syms -W "$OUT/libficsh_jni.so" | grep -q 'Java_com_ficsh_Bridge_add'
fi

# --- 6. AArch64 disassembly audit (no invalid insns, no x18/w18, no LSE/madd/msub/843419 in baseline) ---
if command -v llvm-objdump >/dev/null 2>&1; then
    llvm-objdump -d "$OUT/linux_arm64_app" "$OUT/ficshc_arm64_linux" "$OUT/android_app_oz" "$OUT/libficsh_jni.so" > "$OUT/dis_arm64_elf.txt"
    llvm-objdump --macho --disassemble "$OUT/mac_arm64_a" "$OUT/libmac_arm64.dylib" "$OUT/ficshc_arm64_macos_a" > "$OUT/dis_arm64_macho.txt"
    if grep -iE '<unknown>|\.word|\.inst|udf' "$OUT/dis_arm64_elf.txt" "$OUT/dis_arm64_macho.txt"; then
        echo "FAIL: Unknown/invalid AArch64 instruction detected!" >&2; exit 1
    fi
    if grep -wE 'x18|w18' "$OUT/dis_arm64_elf.txt" "$OUT/dis_arm64_macho.txt"; then
        echo "FAIL: Reserved register x18/w18 referenced!" >&2; exit 1
    fi
    if grep -E '[[:space:]](cas|casa|casl|casal|casb|casalb|cash|casalh|swp|swpal|ldadd|ldaddal|ldclr|ldclral|ldset|ldsetal|ldeor|ldeoral|madd|msub)[[:space:]]' "$OUT/dis_arm64_elf.txt"; then
        echo "FAIL: LSE or integer madd/msub leaked into --cpu=baseline AArch64 binary!" >&2; exit 1
    fi
    if grep -E 'ff[8c]:.*[[:space:]]adrp[[:space:]]' "$OUT/dis_arm64_elf.txt"; then
        echo "FAIL: Cortex-A53 erratum 843419 ADRP page-boundary violation!" >&2; exit 1
    fi
fi

# --- 7. Independent Python verification of Mach-O LC_CODE_SIGNATURE 4KB SHA-256 slots & chained fixups ---
if command -v python3 >/dev/null 2>&1; then
    python3 - << 'PY'
import struct, hashlib

def check_macho(path, expect_arm64, is_dylib):
    data = open(path, "rb").read()
    magic, cputype, cpusub, ftype, ncmds, sizeofcmds, flags, res = struct.unpack_from("<8I", data, 0)
    assert magic == 0xFEEDFACF
    assert cputype == (0x0100000C if expect_arm64 else 0x01000007)
    assert ftype == (6 if is_dylib else 2)
    page_sz = 0x4000 if expect_arm64 else 0x1000
    off = 32
    cs_off = cs_sz = fix_off = dc_off = text_fsz = link_off = link_fsz = 0
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<2I", data, off)
        if cmd == 0x19:
            seg = data[off+8:off+24].rstrip(b"\0").decode()
            vm, vms, fo, fs = struct.unpack_from("<4Q", data, off+24)
            assert vm % page_sz == 0 and vms % page_sz == 0
            if seg == "__TEXT": text_fsz = fs
            elif seg == "__DATA_CONST": dc_off = fo
            elif seg == "__LINKEDIT": link_off, link_fsz = fo, fs
        elif cmd == 0x1D:
            cs_off, cs_sz = struct.unpack_from("<2I", data, off+8)
        elif cmd == 0x80000034:
            fix_off, _ = struct.unpack_from("<2I", data, off+8)
        off += cmdsize
    assert off == 32 + sizeofcmds and cs_off + cs_sz == len(data) and link_off + link_fsz == len(data)
    sb_magic, sb_len, sb_cnt, b_type, b_off = struct.unpack_from(">5I", data, cs_off)
    assert sb_magic == 0xFADE0CC0 and sb_len == cs_sz and sb_cnt == 1
    cd_pos = cs_off + b_off
    (cd_magic, cd_len, cd_ver, cd_flags, hash_off, ident_off, n_spec, n_slots,
     code_limit, hsz, htype, plat, psize_log2, spare2, scat, team, spare3,
     cl64, exec_base, exec_limit, exec_flags) = struct.unpack_from(">9I4B4I4Q", data, cd_pos)
    assert cd_magic == 0xFADE0C02 and cd_ver == 0x00020400 and cd_flags == 0x00020002
    assert psize_log2 == 12 and code_limit == cs_off and exec_limit == text_fsz
    for p in range(n_slots):
        pg = data[p*4096 : min((p+1)*4096, cs_off)]
        assert data[cd_pos + hash_off + p*32 : cd_pos + hash_off + (p+1)*32] == hashlib.sha256(pg).digest()
    fver, starts_off, imp_off, sym_off, imp_cnt, imp_fmt, sym_fmt = struct.unpack_from("<7I", data, fix_off)
    for k in range(imp_cnt):
        w = struct.unpack_from("<Q", data, dc_off + k*8)[0]
        assert ((w >> 63) & 1) == 1 and (w & 0xFFFFFF) == k
        same_pg = (k + 1 < imp_cnt) and (((k + 1)*8)//page_sz == (k*8)//page_sz)
        assert ((w >> 51) & 0xFFF) == (2 if same_pg else 0)

check_macho("build/cross_audit/mac_x64_a", False, False)
check_macho("build/cross_audit/libmac_x64.dylib", False, True)
check_macho("build/cross_audit/mac_arm64_a", True, False)
check_macho("build/cross_audit/libmac_arm64.dylib", True, True)
check_macho("build/cross_audit/ficshc_arm64_macos_a", True, False)
PY
fi

echo "  ok: cross-targets (x86_64-macos, aarch64-macos, aarch64-linux 64KB, aarch64-android 16KB/-Oz) and ARM64 ficshc audited"
rm -rf "$OUT"
