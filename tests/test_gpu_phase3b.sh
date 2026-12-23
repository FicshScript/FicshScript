#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
#
# Phase 3B GPU Test Suite:
#   Cat 1: Const generic value parameters [const N: u32] (CPU, GPU archetype, negative checks)
#   Cat 2: PTX 7.0-9.0 interop backend across SM 60..SM 121 + a/f + --ptx verifier
#   Cat 3: Pure-FicshScript --shared mock libcuda.so.1 E2E runtime test (SASS, Blackwell f-family,
#          capmerc -> PTX fallback, FICSH_GPU_NV_PREFER_PTX=1, async/caps, Strategy-B trap exit 134)
#   Cat 4: Portable NVIDIA CI bundle generator (tests/build_nvidia_suite.sh)
#   Cat 5: Live RX 7800 XT execution of const-generic @kernel on RADV Vulkan & Native AMD gfx1101

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
VERIFIER="$ROOT/tools/verify_nv_cubin.py"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

. "$ROOT/tests/gpu/gpu_env.sh"

echo "[phase3b] Testing Phase 3B (Const Generics + PTX Interop + CUDA Driver Runtime) with $FICSHC..."

# =========================================================================
# Cat 1: Const generic value parameters [const N: u32]
# =========================================================================
cat > "$TMP/cg_cpu.fsc" << 'EOF'
import std.os

struct VecN[T, const N: u32] {
    data: [N]T,
}

fn sum_n[T, const N: u32](v: *const VecN[T, N]) -> i64 {
    var acc: i64 = 0
    var i: u32 = 0u32
    while i < N {
        acc = acc + (v.data[i] as i64)
        i += 1u32
    }
    return acc
}

fn main() -> i64 {
    var a: VecN[i32, 4]
    a.data[0] = 10i32
    a.data[1] = 20i32
    a.data[2] = 30i32
    a.data[3] = 40i32

    var b: VecN[u64, 3]
    b.data[0] = 100u64
    b.data[1] = 200u64
    b.data[2] = 300u64

    let s1 = sum_n[i32, 4](&a)
    let s2 = sum_n[u64, 3](&b)
    if s1 != 100 || s2 != 600 { return 1 }
    if sizeof(VecN[i32, 4]) != 16 || sizeof(VecN[u64, 3]) != 24 { return 2 }
    return 0
}
EOF
"$FICSHC" -O2 "$TMP/cg_cpu.fsc" -o "$TMP/cg_cpu_bin"
"$TMP/cg_cpu_bin"

cat > "$TMP/cg_gpu_arch.fsc" << 'EOF'
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn tiled_norm[T, const TILE: u32](out: []global T, a: []const global T, b: []const global T, n: u32) {
    @shared var sm: [TILE * TILE]T
    let lx = @local_id_x()
    let gi = @global_id_x()
    if lx < TILE && gi < n {
        sm[lx] = a[gi] + b[gi]
        @barrier_workgroup()
        out[gi] = sm[lx]
    }
}

fn main() -> i64 { return 0 }
EOF
"$FICSHC" --check --debug-archetype-state "$TMP/cg_gpu_arch.fsc" >/dev/null

# Negative diagnostics for const generics
cat > "$TMP/cg_neg1.fsc" << 'EOF'
struct VecN[T, const N: u32] { data: [N]T }
fn bad(x: u32) -> i64 {
    var v: VecN[i32, x]
    return 0
}
fn main() -> i64 { return 0 }
EOF
if "$FICSHC" --check "$TMP/cg_neg1.fsc" 2>"$TMP/cg_neg1.err"; then
    echo "FAIL: non-constant arg to const generic succeeded"; exit 1
fi
test -s "$TMP/cg_neg1.err"

cat > "$TMP/cg_neg2.fsc" << 'EOF'
struct VecN[T, const N: u32] { data: [N]T }
fn bad() -> i64 {
    var v: VecN[i32, i32]
    return 0
}
fn main() -> i64 { return 0 }
EOF
if "$FICSHC" --check "$TMP/cg_neg2.fsc" 2>"$TMP/cg_neg2.err"; then
    echo "FAIL: type arg passed to const generic succeeded"; exit 1
fi
test -s "$TMP/cg_neg2.err"

cat > "$TMP/cg_neg3.fsc" << 'EOF'
struct VecI[T, const N: i32] { data: [N]T }
fn bad() -> i64 {
    var v: VecI[i32, -2]
    return 0
}
fn main() -> i64 { return 0 }
EOF
if "$FICSHC" --check "$TMP/cg_neg3.fsc" 2>"$TMP/cg_neg3.err"; then
    echo "FAIL: negative array size const generic succeeded"; exit 1
fi
test -s "$TMP/cg_neg3.err"

echo "  ok: Cat 1 const generic [const N: u32] CPU/GPU/archetype/diagnostics verified"

# =========================================================================
# Cat 2: PTX 7.0-9.0 interop backend across SM 60..SM 121 + a/f + watchdog
# =========================================================================
cat > "$TMP/ptx_suite.fsc" << 'EOF'
@kernel(workgroup = [64, 1, 1])
fn ptx_k(out: []global f32, a: []const global f32, b: []const global f32, n: u32) {
    @shared var tile: [64]f32
    let lx = @local_id_x()
    let i = @global_id_x()
    if i < n {
        tile[lx] = a[i] + b[i]
    } else {
        tile[lx] = 0.0f32
    }
    @barrier_workgroup()
    if i < n {
        out[i] = tile[lx]
    }
}
fn main() -> i64 { return 0 }
EOF

ALL_SMS="60 61 62 70 72 75 80 86 87 89 90 100 103 110 120 121"
for sm in $ALL_SMS; do
    OUT_P="$TMP/ptx_sm${sm}.ptx"
    "$FICSHC" -O2 --gpu="nvidia-ptx:sm_${sm}" --gpu-emit-only "$TMP/ptx_suite.fsc" -o "$OUT_P"
    python3 "$VERIFIER" --ptx --expect-sm "$sm" --expect-qual base "$OUT_P" >/dev/null
done

for qt in 90a 120a; do
    sm="${qt%a}"
    OUT_P="$TMP/ptx_sm${qt}.ptx"
    "$FICSHC" -O2 --gpu="nvidia-ptx:sm_${qt}" --gpu-emit-only "$TMP/ptx_suite.fsc" -o "$OUT_P"
    python3 "$VERIFIER" --ptx --expect-sm "$sm" --expect-qual a "$OUT_P" >/dev/null
done
for qt in 100f 120f; do
    sm="${qt%f}"
    OUT_P="$TMP/ptx_sm${qt}.ptx"
    "$FICSHC" -O2 --gpu="nvidia-ptx:sm_${qt}" --gpu-emit-only "$TMP/ptx_suite.fsc" -o "$OUT_P"
    python3 "$VERIFIER" --ptx --expect-sm "$sm" --expect-qual f "$OUT_P" >/dev/null
done

# Watchdog PTX check
cat > "$TMP/ptx_wd.fsc" << 'EOF'
@kernel(workgroup = [64, 1, 1])
fn wd_loop_k(out: []global u32, n: u32) {
    let i = @global_id_x()
    var x: u32 = 1u32
    var c: u32 = 0u32
    while c < n {
        x = x + c
        c += 1u32
    }
    if i < n { out[i] = x }
}
fn main() -> i64 { return 0 }
EOF
"$FICSHC" -O2 --gpu=nvidia-ptx:sm_89 --gpu-watchdog=1000 --gpu-emit-only "$TMP/ptx_wd.fsc" -o "$TMP/wd.ptx"
python3 "$VERIFIER" --ptx --expect-sm 89 --require-watchdog "$TMP/wd.ptx" >/dev/null

# Multi-target determinism check
mkdir -p "$TMP/p1" "$TMP/p2"
"$FICSHC" -O2 --gpu="nvidia-ptx:sm_75,nvidia-ptx:sm_89,nvidia-ptx:sm_120" --gpu-emit-only --gpu-emit-dir="$TMP/p1" "$TMP/ptx_suite.fsc"
"$FICSHC" -O2 --gpu="nvidia-ptx:sm_75,nvidia-ptx:sm_89,nvidia-ptx:sm_120" --gpu-emit-only --gpu-emit-dir="$TMP/p2" "$TMP/ptx_suite.fsc"
for sm in 75 89 120; do
    cmp -s "$TMP/p1/ptx_k.sm_${sm}.ptx" "$TMP/p2/ptx_k.sm_${sm}.ptx"
    python3 "$VERIFIER" --ptx --expect-sm "$sm" "$TMP/p1/ptx_k.sm_${sm}.ptx" >/dev/null
done

if "$FICSHC" --gpu=nvidia-ptx:sm_50 --gpu-emit-only "$TMP/ptx_suite.fsc" -o "$TMP/bad.ptx" 2>"$TMP/bad_ptx.err"; then
    echo "FAIL: nvidia-ptx:sm_50 succeeded"; exit 1
fi
grep -q "minimum supported architecture is Pascal" "$TMP/bad_ptx.err"

echo "  ok: Cat 2 PTX backend (all 16 SM + a/f + watchdog + determinism) verified"

# =========================================================================
# Cat 3: Pure-FicshScript --shared mock libcuda.so.1 E2E runtime tests
# =========================================================================
cat > "$TMP/mock_cuda.fsc" << 'EOF'
// Copyright (c) 2026 Gavin
// SPDX-License-Identifier: FSPL-1.0

import std.os

struct MockAlloc {
    ptr: u64,
    sz: i64,
}

var g_allocs: [256]MockAlloc
var g_alloc_cnt: i64 = 0
var g_trap_dev: u64 = 0u64

@allow(mem_all)
fn mc_cstr_len(s: *const u8) -> i64 {
    var n: i64 = 0
    while s[n] != 0u8 { n += 1 }
    return n
}

@allow(mem_all)
fn mc_read_env_val(name: *const u8, out: *u8, out_cap: i64) -> bool {
    let fd = os_open("/proc/self/environ", 0, 0)
    if fd < 0 { return false }
    let buf = os_mmap(65536)
    if buf == null { os_close(fd); return false }
    let nr = os_read(fd, buf, 65535)
    os_close(fd)
    if nr <= 0 { os_munmap(buf, 65536); return false }
    let nlen = mc_cstr_len(name)
    var pos: i64 = 0
    var found = false
    while pos < nr {
        var end = pos
        while end < nr && buf[end] != 0u8 { end += 1 }
        if end - pos > nlen + 1 && buf[pos + nlen] == ('=' as u8) {
            var eq = true
            var k: i64 = 0
            while k < nlen {
                if buf[pos + k] != name[k] { eq = false; break }
                k += 1
            }
            if eq {
                var vlen = end - (pos + nlen + 1)
                if vlen >= out_cap { vlen = out_cap - 1 }
                k = 0
                while k < vlen {
                    out[k] = buf[pos + nlen + 1 + k]
                    k += 1
                }
                out[vlen] = 0u8
                found = true
                break
            }
        }
        pos = end + 1
    }
    os_munmap(buf, 65536)
    return found
}

@allow(mem_all)
fn mc_env_i64(name: *const u8, defv: i64) -> i64 {
    var vb: [64]u8
    if !mc_read_env_val(name, &vb[0], 64) { return defv }
    var i: i64 = 0
    var neg = false
    if vb[0] == ('-' as u8) { neg = true; i = 1 }
    if vb[i] == 0u8 { return defv }
    var v: i64 = 0
    while vb[i] != 0u8 {
        if vb[i] < ('0' as u8) || vb[i] > ('9' as u8) { return defv }
        v = v * 10 + ((vb[i] - ('0' as u8)) as i64)
        i += 1
    }
    if neg { return -v }
    return v
}

@allow(mem_all)
fn mc_log(msg: *const u8) {
    var lpath: [256]u8
    if !mc_read_env_val("MOCK_CU_LOG_FILE", &lpath[0], 256) { return }
    let fd = os_open(&lpath[0], 1089, 420) // O_WRONLY|O_CREAT|O_APPEND, 0644
    if fd < 0 { return }
    let _ = os_write(fd, msg, mc_cstr_len(msg))
    os_close(fd)
}

@allow(mem_all)
fn mc_log_u32(pfx: *const u8, val: u32) {
    var buf: [64]u8
    var l = mc_cstr_len(pfx)
    var i: i64 = 0
    while i < l { buf[i] = pfx[i]; i += 1 }
    if val == 0u32 {
        buf[i] = ('0' as u8); i += 1
    } else {
        var tmp: [16]u8; var k: i64 = 0; var x = val
        while x > 0u32 { tmp[k] = (('0' as u32) + (x % 10u32)) as u8; k += 1; x = x / 10u32 }
        while k > 0 { k -= 1; buf[i] = tmp[k]; i += 1 }
    }
    buf[i] = ('\n' as u8); i += 1
    buf[i] = 0u8
    mc_log(&buf[0])
}

@export fn cuInit(flags: u32) -> i32 { return 0i32 }
@export fn cuDeviceGetCount(cnt: *i32) -> i32 { *cnt = 1i32; return 0i32 }
@export fn cuDeviceGet(dev: *i32, ord: i32) -> i32 {
    if ord != 0i32 { return 101i32 }
    *dev = 0i32
    return 0i32
}

@export @allow(mem_all) fn cuDeviceGetAttribute(pi: *i32, attr: i32, dev: i32) -> i32 {
    let _ = dev
    if attr == 1i32 { *pi = mc_env_i64("MOCK_CU_MAX_THREADS", 1024) as i32; return 0i32 }
    if attr == 2i32 || attr == 3i32 { *pi = 1024i32; return 0i32 }
    if attr == 4i32 { *pi = 64i32; return 0i32 }
    if attr == 5i32 { *pi = 2147483647i32; return 0i32 }
    if attr == 6i32 || attr == 7i32 { *pi = 65535i32; return 0i32 }
    if attr == 8i32 { *pi = mc_env_i64("MOCK_CU_SMEM", 49152) as i32; return 0i32 }
    if attr == 13i32 { *pi = 1500000i32; return 0i32 }
    if attr == 16i32 { *pi = 64i32; return 0i32 }
    if attr == 75i32 { *pi = mc_env_i64("MOCK_CU_MAJOR", 8) as i32; return 0i32 }
    if attr == 76i32 { *pi = mc_env_i64("MOCK_CU_MINOR", 9) as i32; return 0i32 }
    if attr == 97i32 { *pi = mc_env_i64("MOCK_CU_OPTIN_SMEM", 102400) as i32; return 0i32 }
    *pi = 1024i32
    return 0i32
}

@export @allow(mem_all) fn cuFuncGetAttribute(pi: *i32, attr: i32, fn_h: u64) -> i32 {
    let _ = fn_h
    if attr == 0i32 { *pi = mc_env_i64("MOCK_CU_FN_MAX_THREADS", 1024) as i32; return 0i32 }
    if attr == 1i32 { *pi = mc_env_i64("MOCK_CU_FN_STATIC_SMEM", 0) as i32; return 0i32 }
    *pi = 0i32
    return 0i32
}

@export @allow(mem_all) fn cuFuncSetAttribute(fn_h: u64, attr: i32, val: i32) -> i32 {
    let _ = fn_h
    if attr == 8i32 { mc_log_u32("FUNC_SET_OPTIN_SMEM=", val as u32) }
    return 0i32
}

@export fn cuDriverGetVersion(v: *i32) -> i32 { *v = 12080i32; return 0i32 }
@export fn cuDevicePrimaryCtxRetain(pctx: *u64, dev: i32) -> i32 { *pctx = 0x101u64; return 0i32 }
@export fn cuDevicePrimaryCtxRelease_v2(dev: i32) -> i32 { return 0i32 }
@export fn cuCtxSetCurrent(ctx: u64) -> i32 { return 0i32 }
@export fn cuStreamCreate(pstr: *u64, flags: u32) -> i32 { *pstr = 0x202u64; return 0i32 }
@export fn cuStreamDestroy_v2(str: u64) -> i32 { return 0i32 }
var g_sync_rc: i32 = 0i32
var g_query_rc: i32 = 0i32
@export fn cuStreamSynchronize(str: u64) -> i32 { return g_sync_rc }

@export @allow(mem_all) fn cuMemAlloc_v2(dptr: *u64, sz: u64) -> i32 {
    var asz: i64 = sz as i64
    if asz <= 0 { asz = 64 }
    let p = os_mmap(asz)
    if p == null { return 2i32 }
    if g_trap_dev == 0u64 && sz == 8192u64 {
        g_trap_dev = p as u64
    }
    if g_alloc_cnt < 256 {
        g_allocs[g_alloc_cnt].ptr = p as u64
        g_allocs[g_alloc_cnt].sz  = asz
        g_alloc_cnt += 1
    }
    *dptr = p as u64
    return 0i32
}

@export @allow(mem_all) fn cuMemAllocHost_v2(p: **u8, n: u64) -> i32 {
    var handle: u64
    let rc = cuMemAlloc_v2(&handle, n)
    *p = handle as *u8
    return rc
}
@export fn cuMemFreeHost(p: *u8) -> i32 { return cuMemFree_v2(p as u64) }

@export @allow(mem_all) fn cuMemFree_v2(dptr: u64) -> i32 {
    if dptr == 0u64 { return 0i32 }
    var i: i64 = 0
    while i < g_alloc_cnt {
        if g_allocs[i].ptr == dptr {
            os_munmap(dptr as *u8, g_allocs[i].sz)
            g_allocs[i].ptr = 0u64
            if dptr == g_trap_dev { g_trap_dev = 0u64 }
            return 0i32
        }
        i += 1
    }
    return 0i32
}

@export @allow(mem_all) fn cuMemsetD8_v2(dst: u64, val: u8, n: u64) -> i32 {
    let p = dst as *u8
    var i: u64 = 0u64
    while i < n { p[i as i64] = val; i += 1u64 }
    return 0i32
}

@export @allow(mem_all) fn cuMemcpyHtoD_v2(dst: u64, src: *const u8, n: u64) -> i32 {
    let p = dst as *u8
    var i: u64 = 0u64
    while i < n { p[i as i64] = src[i as i64]; i += 1u64 }
    return 0i32
}

@export @allow(mem_all) fn cuMemcpyDtoH_v2(dst: *u8, src: u64, n: u64) -> i32 {
    let p = src as *const u8
    var i: u64 = 0u64
    while i < n { dst[i as i64] = p[i as i64]; i += 1u64 }
    return 0i32
}

@export @allow(mem_all) fn cuMemcpyHtoDAsync_v2(dst: u64, src: *const u8, n: u64, str: u64) -> i32 {
    mc_log("HTOD_ASYNC\n")
    return cuMemcpyHtoD_v2(dst, src, n)
}

@export @allow(mem_all) fn cuMemcpyDtoHAsync_v2(dst: *u8, src: u64, n: u64, str: u64) -> i32 {
    mc_log("DTOH_ASYNC\n")
    return cuMemcpyDtoH_v2(dst, src, n)
}

@export @allow(mem_all) fn cuModuleLoadData(pmod: *u64, img: *const u8) -> i32 {
    if img == null { return 200i32 }
    let is_elf = (img[0] == 0x7fu8 && img[1] == ('E' as u8) && img[2] == ('L' as u8) && img[3] == ('F' as u8))
    if is_elf {
        let eflags = ((img + 48) as *const u32)[0]
        mc_log_u32("LOAD_ELF_EFLAGS=", eflags)
        if mc_env_i64("MOCK_CU_REJECT_ELF", 0) != 0 {
            mc_log("REJECT_ELF\n")
            return 200i32
        }
        *pmod = 0x3001u64
        return 0i32
    }
    mc_log("LOAD_PTX\n")
    if mc_env_i64("MOCK_CU_REJECT_PTX", 0) != 0 { return 218i32 }
    *pmod = 0x3002u64
    return 0i32
}

@export @allow(mem_all) fn cuModuleLoadDataEx(pmod: *u64, img: *const u8, nopts: u32, opts: *const i32, vals: **void) -> i32 {
    mc_log("LOAD_DATA_EX\n")
    return cuModuleLoadData(pmod, img)
}

@export fn cuModuleUnload(mod_h: u64) -> i32 { return 0i32 }

@export @allow(mem_all) fn cuModuleGetFunction(pfn: *u64, mod_h: u64, name: *const u8) -> i32 {
    mc_log("GET_FN=")
    mc_log(name)
    mc_log("\n")
    if mc_env_i64("MOCK_CU_NO_FUNCTION", 0) != 0 { return 500i32 }
    *pfn = 0x4001u64
    return 0i32
}

@allow(mem_all)
fn mc_append_u32(buf: *u8, pos: i64, val: u32) -> i64 {
    var i = pos
    if val == 0u32 {
        buf[i] = ('0' as u8); return i + 1
    }
    var tmp: [16]u8; var k: i64 = 0; var x = val
    while x > 0u32 { tmp[k] = (('0' as u32) + (x % 10u32)) as u8; k += 1; x = x / 10u32 }
    while k > 0 { k -= 1; buf[i] = tmp[k]; i += 1 }
    return i
}

@allow(mem_all)
fn mc_log_geom(gx: u32, gy: u32, gz: u32, wx: u32, wy: u32, wz: u32) {
    var buf: [128]u8
    let pfx = "LAUNCH_GEOM="
    var l = mc_cstr_len(pfx)
    var i: i64 = 0
    while i < l { buf[i] = pfx[i]; i += 1 }
    i = mc_append_u32(&buf[0], i, gx); buf[i] = (',' as u8); i += 1
    i = mc_append_u32(&buf[0], i, gy); buf[i] = (',' as u8); i += 1
    i = mc_append_u32(&buf[0], i, gz); buf[i] = (',' as u8); i += 1
    i = mc_append_u32(&buf[0], i, wx); buf[i] = (',' as u8); i += 1
    i = mc_append_u32(&buf[0], i, wy); buf[i] = (',' as u8); i += 1
    i = mc_append_u32(&buf[0], i, wz); buf[i] = ('\n' as u8); i += 1
    buf[i] = 0u8
    mc_log(&buf[0])
}

@export @allow(mem_all) fn cuLaunchKernel(
    fn_h: u64,
    gx: u32, gy: u32, gz: u32,
    wx: u32, wy: u32, wz: u32,
    smem: u32, stream: u64,
    kparams: **void, extra: **void
) -> i32 {
    let launch_rc = mc_env_i64("MOCK_CU_LAUNCH", 0)
    if launch_rc != 0 { return launch_rc as i32 }
    // Arm failures after launch so a pre-launch trap clear still succeeds.
    g_sync_rc = mc_env_i64("MOCK_CU_SYNC", 0) as i32
    g_query_rc = mc_env_i64("MOCK_CU_STREAM", 0) as i32
    if extra == null { return 1i32 }
    if (extra[0] as i64) != 1 || (extra[2] as i64) != 2 || extra[4] != null { return 1i32 }
    let ka_ptr = extra[1] as *const u8
    let ka_sz  = ((extra[3] as *const u64)[0]) as i64
    if ka_ptr == null { return 1i32 }
    mc_log_u32("LAUNCH_KA_SZ=", ka_sz as u32)
    mc_log_geom(gx, gy, gz, wx, wy, wz)

    if mc_env_i64("MOCK_CU_ARGS", 0) != 0 {
        if (ka_ptr as u64 & 7u64) != 0u64 { return 1i32 }
        if ka_sz == 1 && ka_ptr[0] != 73u8 { return 1i32 }
        if ka_sz == 18 && ((ka_ptr + 16) as *const u16)[0] != 501u16 { return 1i32 }
        if (ka_sz == 44 || ka_sz == 68) && ((ka_ptr + 40) as *const u32)[0] != 6u32 { return 1i32 }
        if ka_sz == 56 {
            let trap = ((ka_ptr + 24) as *const u64)[0]
            if g_trap_dev == 0u64 || trap < g_trap_dev || trap >= g_trap_dev + 8192u64 { return 1i32 }
        }
        if ka_sz == 56 || ka_sz == 68 {
            let dims = (ka_ptr + ka_sz - 24) as *const u32
            if dims[0] != wx || dims[1] != wy || dims[2] != wz ||
               dims[3] != gx || dims[4] != gy || dims[5] != gz { return 1i32 }
        }
        return 0i32
    }
    if ka_sz < 16 { return 1i32 }

    let trap_line = mc_env_i64("MOCK_CU_TRAP_LINE", 0)
    let trap_kind = mc_env_i64("MOCK_CU_TRAP_KIND", 0)
    if trap_line > 0 || trap_kind > 0 {
        if g_trap_dev == 0u64 { return 1i32 }
        // Confirm std/gpu.fsc wrote cu_trap_dev into the kernarg buffer
        var found_trap = false
        var off: i64 = 0
        while off + 8 <= ka_sz {
            if ((ka_ptr + off) as *const u64)[0] == g_trap_dev {
                found_trap = true
                break
            }
            off += 4
        }
        if !found_trap { return 1i32 }
        // The record an NVIDIA kernel writes (nv_emit_trap_store, AMD's layout): state 2 (published), kind, line,
        // global id x/y/z, local linear id, idx and len (u64): here one lane of a 2x2x2 grid of 4x4x2 workgroups
        var kind = trap_kind
        if kind == 0 { kind = 1 }
        let rec = g_trap_dev as *u32
        rec[0] = 2u32
        rec[1] = kind as u32
        rec[2] = 0u32
        rec[3] = trap_line as u32
        rec[4] = 5u32
        rec[5] = 6u32
        rec[6] = 3u32
        rec[7] = 25u32
        rec[8] = 1245u32
        rec[9] = 0u32
        rec[10] = 256u32
        rec[11] = 0u32
        return 0i32
    }

    // Emulate mock_vec_add_k(out: []global f32, a: []const global f32, b: []const global f32, n: u32)
    if ka_sz >= 56 {
        let out_p = ((ka_ptr + 0)  as *const u64)[0] as *f32
        let out_l = ((ka_ptr + 8)  as *const u64)[0] as i64
        let a_p   = ((ka_ptr + 16) as *const u64)[0] as *const f32
        let a_l   = ((ka_ptr + 24) as *const u64)[0] as i64
        let b_p   = ((ka_ptr + 32) as *const u64)[0] as *const f32
        let b_l   = ((ka_ptr + 40) as *const u64)[0] as i64
        let n     = ((ka_ptr + 48) as *const u32)[0] as i64
        if out_p != null && a_p != null && b_p != null && out_l == n && a_l == n && b_l == n {
            var i: i64 = 0
            while i < n {
                out_p[i] = a_p[i] + b_p[i]
                i += 1
            }
        }
    }
    return 0i32
}
EOF
"$FICSHC" -O2 --shared --soname libcuda.so.1 "$TMP/mock_cuda.fsc" -o "$TMP/libcuda.so.1"
test -f "$TMP/libcuda.so.1"

cat > "$TMP/mock_nv_app.fsc" << 'EOF'
import std.os
import std.mem
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn mock_vec_add_k(out: []global f32, a: []const global f32, b: []const global f32, n: u32) {
    let i = @global_id_x()
    if i < n {
        out[i] = a[i] + b[i]
    }
}

fn main() -> i64 {
    let n: i64 = 128
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 1 }
    var caps: GpuDeviceCaps
    if gpu_device_caps(&dev, &caps) != GPU_OK { gpu_shutdown(&dev); return 2 }
    if caps.backend != GPU_BACKEND_NVIDIA || caps.api_major != 12i32 || caps.api_minor != 8i32 { gpu_shutdown(&dev); return 3 }
    var q = gpu_queue(&dev)

    let pa = heap_alloc(n * sizeof(f32))
    let pb = heap_alloc(n * sizeof(f32))
    let pc = heap_alloc(n * sizeof(f32))
    let ha = (pa as *f32)[0..n]
    let hb = (pb as *f32)[0..n]
    let hc = (pc as *f32)[0..n]
    var i: i64 = 0
    while i < n {
        ha[i] = (i as f32) * 1.5f32
        hb[i] = (i as f32) * 0.5f32
        hc[i] = -1.0f32
        i += 1
    }

    var da = gpu_alloc[f32](&dev, n)
    var db = gpu_alloc[f32](&dev, n)
    var dc = gpu_alloc[f32](&dev, n)
    var tk: u64 = 0u64
    var err: i64 = 0
    if gpu_upload[f32](&q, &da, ha) != GPU_OK { err = 4 }
    if err == 0 && gpu_upload_async[f32](&dev, &db, pb as *const u8, n * sizeof(f32), &tk) != GPU_OK { err = 5 }
    if err == 0 && gpu_wait(&dev, tk) != GPU_OK { err = 6 }

    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 2u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    if err == 0 && @gpu_launch(&q, cfg, mock_vec_add_k, gpu_slice[f32](&dc), gpu_const_slice[f32](&da), gpu_const_slice[f32](&db), n as u32) != GPU_OK {
        err = 7
    }
    if err == 0 && gpu_download_async[f32](&dev, pc as *u8, &dc, n * sizeof(f32), &tk) != GPU_OK { err = 8 }
    if err == 0 && gpu_wait(&dev, tk) != GPU_OK { err = 9 }

    if err == 0 {
        i = 0
        while i < n {
            let exp = (i as f32) * 2.0f32
            var d = hc[i] - exp
            if d < 0.0f32 { d = -d }
            if d > 0.0001f32 { err = 10; break }
            i += 1
        }
    }

    gpu_free[f32](&dev, &da)
    gpu_free[f32](&dev, &db)
    gpu_free[f32](&dev, &dc)
    gpu_shutdown(&dev)
    heap_free(pa); heap_free(pb); heap_free(pc)
    return err
}
EOF

"$FICSHC" -O2 --debug-gpu=verify --gpu="nvidia:sm_89,nvidia:sm_120f,nvidia-ptx:sm_80,nvidia-ptx:sm_120" "$TMP/mock_nv_app.fsc" -o "$TMP/mock_nv_app" 2>/dev/null

# 3a: Native CUBIN selected on simulated sm_89 + async transfers + gpu_device_caps
LOG3A="$TMP/log3a.txt"
LD_LIBRARY_PATH="$TMP" FICSH_GPU_BACKEND=nvidia MOCK_CU_MAJOR=8 MOCK_CU_MINOR=9 MOCK_CU_LOG_FILE="$LOG3A" "$TMP/mock_nv_app"
grep -q "LOAD_ELF_EFLAGS=" "$LOG3A"
grep -q "HTOD_ASYNC" "$LOG3A"
grep -q "DTOH_ASYNC" "$LOG3A"
grep -q "GET_FN=mock_vec_add_k" "$LOG3A"
if grep -q "LOAD_PTX" "$LOG3A"; then echo "FAIL: 3a fell back to PTX unexpectedly"; exit 1; fi

# 3b: Blackwell 'f' family fallback (sm_120f matches simulated sm_121)
LOG3B="$TMP/log3b.txt"
LD_LIBRARY_PATH="$TMP" FICSH_GPU_BACKEND=nvidia MOCK_CU_MAJOR=12 MOCK_CU_MINOR=1 MOCK_CU_LOG_FILE="$LOG3B" "$TMP/mock_nv_app"
grep -q "LOAD_ELF_EFLAGS=" "$LOG3B"
if grep -q "LOAD_PTX" "$LOG3B"; then echo "FAIL: 3b fell back to PTX instead of sm_120f CUBIN"; exit 1; fi

# 3c: Blackwell capmerc fallback (reject ELF -> automatic PTX fallback via cuModuleLoadDataEx)
LOG3C="$TMP/log3c.txt"
LD_LIBRARY_PATH="$TMP" FICSH_GPU_BACKEND=nvidia MOCK_CU_MAJOR=12 MOCK_CU_MINOR=0 MOCK_CU_REJECT_ELF=1 MOCK_CU_LOG_FILE="$LOG3C" "$TMP/mock_nv_app"
grep -q "REJECT_ELF" "$LOG3C"
grep -q "LOAD_DATA_EX" "$LOG3C"
grep -q "LOAD_PTX" "$LOG3C"

# 3d: FICSH_GPU_NV_PREFER_PTX=1 skips ELF CUBIN completely
LOG3D="$TMP/log3d.txt"
LD_LIBRARY_PATH="$TMP" FICSH_GPU_BACKEND=nvidia FICSH_GPU_NV_PREFER_PTX=1 MOCK_CU_MAJOR=8 MOCK_CU_MINOR=9 MOCK_CU_LOG_FILE="$LOG3D" "$TMP/mock_nv_app"
grep -q "LOAD_DATA_EX" "$LOG3D"
grep -q "LOAD_PTX" "$LOG3D"
if grep -q "LOAD_ELF_EFLAGS=" "$LOG3D"; then echo "FAIL: 3d tried ELF despite PREFER_PTX=1"; exit 1; fi

# 3e: Strategy-B trap readback -> host exits 134 + [ficsh-gpu trap] backend=nvidia-cuda kind=1 line=21
set +e
TRAP_OUT="$(LD_LIBRARY_PATH="$TMP" FICSH_GPU_BACKEND=nvidia MOCK_CU_MAJOR=8 MOCK_CU_MINOR=9 MOCK_CU_TRAP_LINE=21 "$TMP/mock_nv_app" 2>&1)"
TRAP_RC=$?
set -e
if [ "$TRAP_RC" -ne 134 ]; then
    echo "FAIL: 3e expected exit 134 on GPU trap, got $TRAP_RC"
    echo "$TRAP_OUT"
    exit 1
fi
echo "$TRAP_OUT" | grep -qxF '[ficsh-gpu trap] backend=nvidia-cuda kind=1 line=21 gid=(5,6,3) lid=25 idx=1245 len=256 (index out of bounds)'

# 3e2 (K11): every field of the record is read back, and each kind prints its text (one numbering on every backend:
# 3 a trap the kernel requested, 6 the loop watchdog); a kind the runtime does not know still gets one
mock_trap_kind() { # mock_trap_kind <kind> <line> <text>
    local out rc
    set +e
    out="$(LD_LIBRARY_PATH="$TMP" FICSH_GPU_BACKEND=nvidia MOCK_CU_MAJOR=8 MOCK_CU_MINOR=9 MOCK_CU_TRAP_KIND="$1" MOCK_CU_TRAP_LINE="$2" "$TMP/mock_nv_app" 2>&1)"
    rc=$?
    set -e
    if [ "$rc" -ne 134 ]; then echo "FAIL: 3e2 kind $1: expected exit 134, got $rc"; echo "$out"; exit 1; fi
    local want="[ficsh-gpu trap] backend=nvidia-cuda kind=$1 line=$2 gid=(5,6,3) lid=25 idx=1245 len=256 ($3)"
    if ! printf '%s\n' "$out" | grep -qxF "$want"; then
        echo "FAIL: 3e2 kind $1: expected the report line"; echo "  $want"; echo "got:"; echo "$out"; exit 1
    fi
}
mock_trap_kind 3 9 "trap requested by the kernel"
mock_trap_kind 6 0 "watchdog: a loop ran more than --gpu-watchdog iterations"
mock_trap_kind 63 7 "unknown trap kind"

# 3f: K3 launch geometry under mock libcuda.so.1 (dynamic cfg=96 logged; fixed mismatch -> GPU_ERR_CONFIG without cuLaunchKernel)
cat > "$TMP/mock_nv_k3.fsc" << 'EOF'
import std.gpu

@kernel
fn mock_dyn_k(out: []global u32, n: u32) {
    let i = @global_id_x()
    if i < n { out[i] = @workgroup_size_x() }
}

@kernel(workgroup = [64, 1, 1])
fn mock_fixed_k(out: []global u32, n: u32) {
    let i = @global_id_x()
    if i < n { out[i] = @workgroup_size_x() }
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 1 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var d = gpu_alloc[u32](&dev, 256)
    defer gpu_free(&dev, &d)

    let cfg_dyn = GpuLaunchCfg {
        grid: Dim3 { x: 2u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 96u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    if @gpu_launch(&q, cfg_dyn, mock_dyn_k, gpu_slice[u32](&d), 192u32) != GPU_OK { return 2 }

    let cfg_bad = GpuLaunchCfg {
        grid: Dim3 { x: 2u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 128u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    if @gpu_launch(&q, cfg_bad, mock_fixed_k, gpu_slice[u32](&d), 128u32) != GPU_ERR_CONFIG { return 3 }
    return 0
}
EOF
"$FICSHC" -O2 --debug-gpu=verify --gpu="nvidia:sm_89,nvidia-ptx:sm_80" "$TMP/mock_nv_k3.fsc" -o "$TMP/mock_nv_k3" 2>/dev/null
LOG3F="$TMP/log3f.txt"
LD_LIBRARY_PATH="$TMP" FICSH_GPU_BACKEND=nvidia MOCK_CU_MAJOR=8 MOCK_CU_MINOR=9 MOCK_CU_LOG_FILE="$LOG3F" "$TMP/mock_nv_k3" 2>"$TMP/err3f.txt"
grep -qx "LAUNCH_GEOM=2,1,1,96,1,1" "$LOG3F"
[ "$(grep -c '^LAUNCH_GEOM=' "$LOG3F")" = 1 ]
grep -q "has cfg.workgroup 128x1x1 but the kernel fixes @kernel(workgroup = \[64, 1, 1\])" "$TMP/err3f.txt"

# 3g: K4-rt launch limits & opt-in dynamic shared memory under mock libcuda.so.1
cat > "$TMP/mock_nv_k4.fsc" << 'EOF'
import std.os
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn mock_k4_fixed(out: []global u32, n: u32) {
    let i = @global_id_x()
    if i < n { out[i] = i }
}

@kernel
fn mock_k4_dyn(out: []global u32, n: u32) {
    let i = @global_id_x()
    if i < n { out[i] = i }
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 1 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var d = gpu_alloc[u32](&dev, 64)
    defer gpu_free[u32](&dev, &d)

    let mode = gpu_getenv("MOCK_NV_K4_MODE")
    if mode != null && gpu_cstr_eq(mode, "smem") {
        let cfg_optin = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 65536u32 }
        if @gpu_launch(&q, cfg_optin, mock_k4_dyn, gpu_slice[u32](&d), 64u32) != GPU_OK { return 2 }
        let cfg_too_big = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 131072u32 }
        if @gpu_launch(&q, cfg_too_big, mock_k4_dyn, gpu_slice[u32](&d), 64u32) != GPU_ERR_CONFIG { return 3 }
        return 0
    }

    let cfg64 = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    if @gpu_launch(&q, cfg64, mock_k4_fixed, gpu_slice[u32](&d), 64u32) != GPU_ERR_CONFIG { return 4 }
    return 0
}
EOF
"$FICSHC" -O2 --debug-gpu=verify --gpu="nvidia:sm_89,nvidia-ptx:sm_80" "$TMP/mock_nv_k4.fsc" -o "$TMP/mock_nv_k4" 2>/dev/null

# MOCK_CU_MAX_THREADS=32 rejects 64-wide launch with GPU_ERR_CONFIG (-6) before cuLaunchKernel
LOG3G1="$TMP/log3g1.txt"
LD_LIBRARY_PATH="$TMP" FICSH_GPU_BACKEND=nvidia MOCK_CU_MAJOR=8 MOCK_CU_MINOR=9 MOCK_CU_MAX_THREADS=32 MOCK_CU_LOG_FILE="$LOG3G1" "$TMP/mock_nv_k4" 2>"$TMP/err3g1.txt"
grep -q "work-items per workgroup 64 exceeds the device limit 32 (backend=nvidia); returning GPU_ERR_CONFIG" "$TMP/err3g1.txt"
[ "$(grep -c '^LAUNCH_GEOM=' "$LOG3G1")" = 0 ]

# MOCK_CU_FN_MAX_THREADS=48 rejects 64-wide launch via cached cuFuncGetAttribute(0)
LOG3G2="$TMP/log3g2.txt"
LD_LIBRARY_PATH="$TMP" FICSH_GPU_BACKEND=nvidia MOCK_CU_MAJOR=8 MOCK_CU_MINOR=9 MOCK_CU_FN_MAX_THREADS=48 MOCK_CU_LOG_FILE="$LOG3G2" "$TMP/mock_nv_k4" 2>"$TMP/err3g2.txt"
grep -q "work-items per workgroup 64 exceeds the kernel's device thread limit 48 (backend=nvidia); returning GPU_ERR_CONFIG" "$TMP/err3g2.txt"
[ "$(grep -c '^LAUNCH_GEOM=' "$LOG3G2")" = 0 ]

# Dynamic shared opt-in (65536 <= 102400 passes via cuFuncSetAttribute) vs 131072 -> GPU_ERR_CONFIG
LOG3G3="$TMP/log3g3.txt"
LD_LIBRARY_PATH="$TMP" FICSH_GPU_BACKEND=nvidia MOCK_CU_MAJOR=8 MOCK_CU_MINOR=9 MOCK_CU_SMEM=49152 MOCK_CU_OPTIN_SMEM=102400 MOCK_NV_K4_MODE=smem MOCK_CU_LOG_FILE="$LOG3G3" "$TMP/mock_nv_k4" 2>"$TMP/err3g3.txt"
grep -qx "FUNC_SET_OPTIN_SMEM=65536" "$LOG3G3"
[ "$(grep -c '^LAUNCH_GEOM=' "$LOG3G3")" = 1 ]
grep -q "@shared bytes (kernel + cfg.shared_bytes) 131072 exceeds the device limit 102400 (backend=nvidia); returning GPU_ERR_CONFIG" "$TMP/err3g3.txt"

# 3h: CUDA's extra buffer length ends at the last parameter, even when the
# caller pack has spare capacity. The first two layouts reproduce k6_coop_wg.
cat > "$TMP/mock_nv_args.fsc" <<'EOF'
// Copyright (c) 2026 Gavin
// SPDX-License-Identifier: FSPL-1.0
import std.gpu

@kernel(workgroup = [8, 1, 1])
fn fixed(a: u64, b: u64, c: u64, d: u64, e: u64, n: u32) {}
@kernel
fn dynamic(a: u64, b: u64, c: u64, d: u64, e: u64, n: u32) {}
@kernel(workgroup = [8, 1, 1])
fn empty() {}
@kernel(workgroup = [8, 1, 1])
fn tiny(x: u8) {}
@kernel(workgroup = [8, 1, 1])
fn mixed(x: u8, y: u64, z: u16) {}
@kernel
fn checked(dst: []global u32, i: u32) { dst[i] = 9u32 }

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 1 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var d = gpu_alloc[u32](&dev, 16)
    defer gpu_free(&dev, &d)
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 2u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 8u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    if @gpu_launch(&q, cfg, fixed, 1u64, 2u64, 3u64, 4u64, 5u64, 6u32) != GPU_OK { return 2 }
    if @gpu_launch(&q, cfg, dynamic, 1u64, 2u64, 3u64, 4u64, 5u64, 6u32) != GPU_OK { return 3 }
    if @gpu_launch(&q, cfg, empty) != GPU_OK { return 4 }
    if @gpu_launch(&q, cfg, tiny, 73u8) != GPU_OK { return 5 }
    if @gpu_launch(&q, cfg, mixed, 7u8, 11u64, 501u16) != GPU_OK { return 6 }
    if @gpu_launch(&q, cfg, checked, gpu_slice[u32](&d), 5u32) != GPU_OK { return 7 }

    // Supply the full, padded host slot for fixed. Its tail must stay in the caller.
    var pack: [12]u32
    pack[10] = 6u32
    pack[11] = 99u32
    let blob = __ficsh_gpu_bundle()
    if __ficsh_gpu_launch(&q, &cfg, blob, gpu_rd64(blob, 24) as i64, 0, (&pack[0]) as *const u8, 48) != GPU_OK { return 8 }
    let st = q.state as *GpuRtState
    if st.cu_ka_cap < 48 || gpu_rd32(st.cu_ka_ptr, 44) != 0u32 { return 9 }
    return 0
}
EOF
for be in nvidia-ptx nvidia; do
    "$FICSHC" -O2 --gpu="$be:sm_89" "$TMP/mock_nv_args.fsc" -o "$TMP/mock_nv_args"
    log="$TMP/$be.args"
    rc=0
    LD_LIBRARY_PATH="$TMP" FICSH_GPU_BACKEND=nvidia MOCK_CU_MAJOR=8 MOCK_CU_MINOR=9 \
        MOCK_CU_LOG_FILE="$log" MOCK_CU_ARGS=1 "$TMP/mock_nv_args" || rc=$?
    diff -u <(printf '%s\n' 44 68 0 1 18 56 44) <(sed -n 's/^LAUNCH_KA_SZ=//p' "$log")
    if [ "$rc" != 0 ]; then echo "FAIL: $be mock_nv_args exited $rc" >&2; exit 1; fi
done
echo "  ok: exact CUDA argument bytes (PTX and SASS, padded host pack, small scalars, trap and geometry)"

# NV6: report the failed driver call before a later gpu_free trap. Keep the
# original mock above on the legacy synchronous path, then add query support.
"$FICSHC" -O2 --gpu=nvidia:sm_89 "$ROOT/tests/gpu/j1_wd.fsc" -o "$TMP/mock_nv_wait"
nv_diag() {
    local want=$1 app=$2 rc=0
    shift 2
    env LD_LIBRARY_PATH="$TMP" FICSH_GPU_BACKEND=nvidia FICSH_GPU_DEBUG=1 FICSH_GPU_NV_PREFER_PTX=0 \
        MOCK_CU_MAJOR=8 MOCK_CU_MINOR=9 MOCK_CU_LOG_FILE="$TMP/log_diag" "$@" "$TMP/$app" >"$TMP/diag" 2>&1 || rc=$?
    if [ "$rc" != "$want" ]; then cat "$TMP/diag"; echo "FAIL: $app exited $rc, expected $want"; exit 1; fi
}
nv_no_fallback() {
    if grep -i 'using.*PTX' "$TMP/diag"; then echo "FAIL: spurious PTX fallback"; exit 1; fi
}
nv_diag 2 mock_nv_wait MOCK_CU_REJECT_ELF=1
nv_no_fallback
grep -Fq 'cuModuleLoadData failed CUDA status=200 format=cubin target=sm_89 kernel=runaway' "$TMP/diag"
nv_diag 0 mock_nv_app MOCK_CU_REJECT_ELF=1 MOCK_CU_MAJOR=12 MOCK_CU_MINOR=1
grep -Fq 'cuModuleLoadData failed CUDA status=200 format=cubin target=sm_120f kernel=mock_vec_add_k' "$TMP/diag"
grep -Fq 'using PTX fallback format=PTX target=sm_120 kernel=mock_vec_add_k' "$TMP/diag"
nv_diag 7 mock_nv_app MOCK_CU_REJECT_ELF=1 MOCK_CU_REJECT_PTX=1
nv_no_fallback
grep -Fq 'cuModuleLoadData failed CUDA status=200 format=cubin target=sm_89 kernel=mock_vec_add_k' "$TMP/diag"
grep -Fq 'cuModuleLoadDataEx failed CUDA status=218 format=PTX target=sm_80 kernel=mock_vec_add_k' "$TMP/diag"
nv_diag 7 mock_nv_app MOCK_CU_REJECT_ELF=1 MOCK_CU_NO_FUNCTION=1
nv_no_fallback
grep -Fq 'cuModuleGetFunction failed CUDA status=500 format=PTX target=sm_80 kernel=mock_vec_add_k' "$TMP/diag"
nv_diag 7 mock_nv_app MOCK_CU_LAUNCH=719 FICSH_GPU_NV_PREFER_PTX=1
nv_no_fallback
grep -Fq "cuLaunchKernel failed CUDA status=719 format=PTX target=sm_80 kernel=mock_vec_add_k" "$TMP/diag"
nv_diag 2 mock_nv_wait MOCK_CU_LAUNCH=719
grep -Fq 'cuLaunchKernel failed CUDA status=719 format=cubin target=sm_89 kernel=runaway' "$TMP/diag"
nv_diag 2 mock_nv_wait MOCK_CU_LAUNCH=701
grep -Fq 'cuLaunchKernel failed CUDA status=701 format=cubin target=sm_89 kernel=runaway' "$TMP/diag"
grep -Fq 'launch rc=-6' "$TMP/diag"

nv_wait_failure() {
    local api=$1
    shift
    nv_diag 134 mock_nv_wait FICSH_GPU_DEBUG=0 "$@"
    grep -Fq 'launch rc=0' "$TMP/diag"
    grep -Fq 'wait rc=-3' "$TMP/diag"
    grep -Fq 'gpu_free: buffer is still in flight' "$TMP/diag"
    sed '/wait rc=-3/,$d' "$TMP/diag" | grep -Fq "$api failed CUDA status=700 format=cubin target=sm_89 kernel=runaway"
}
nv_wait_failure cuStreamSynchronize MOCK_CU_SYNC=700
cat >> "$TMP/mock_cuda.fsc" << 'EOF'
@export fn cuStreamQuery(stream: u64) -> i32 { return g_query_rc }
@export fn cuEventCreate(event: *u64, flags: u32) -> i32 { *event = 101u64; return 0i32 }
@export fn cuEventDestroy_v2(event: u64) -> i32 { return 0i32 }
@export @allow(mem_all) fn cuEventRecord(event: u64, stream: u64) -> i32 {
    return mc_env_i64("MOCK_CU_RECORD", 0) as i32
}
@export @allow(mem_all) fn cuEventQuery(event: u64) -> i32 {
    return mc_env_i64("MOCK_CU_EVENT", 0) as i32
}
EOF
"$FICSHC" -O2 --shared --soname libcuda.so.1 "$TMP/mock_cuda.fsc" -o "$TMP/libcuda.so.1"
nv_wait_failure cuEventQuery MOCK_CU_EVENT=700
nv_wait_failure cuStreamQuery MOCK_CU_RECORD=400 MOCK_CU_STREAM=700
grep -Fq 'cuEventRecord failed CUDA status=400 format=cubin target=sm_89 kernel=runaway' "$TMP/diag"
echo "  ok: CUDA module selection, launch and asynchronous failure reporting"

echo "  ok: Cat 3 mock libcuda.so.1 E2E (SASS, sm_120f, capmerc->PTX, PREFER_PTX=1, async/caps, trap 134, K3 geom, K4-rt limits/opt-in) verified"

# =========================================================================
# Cat 4: Portable NVIDIA CI bundle generator
# =========================================================================
"$ROOT/tests/build_nvidia_suite.sh" "$TMP/nvidia_ci" "$FICSHC" >/dev/null
for b in nv_vec_add nv_sgemm_const_generic nv_scan_hist nv_async_xfer nv_trap_strategy_b nv_watchdog_abort; do
    test -x "$TMP/nvidia_ci/$b"
done
test -x "$TMP/nvidia_ci/run_nvidia_ci.sh"
test -f "$TMP/nvidia_ci/artifacts/sgemm_cg.sm_89.cubin"
test -f "$TMP/nvidia_ci/artifacts/sgemm_cg.sm_89.ptx"
test -f "$TMP/nvidia_ci/artifacts/sgemm_cg.sm_120.ptx"
echo "  ok: Cat 4 portable NVIDIA CI bundle verified"

# =========================================================================
# Cat 5: Live RX 7800 XT execution of const-generic @kernel on Vulkan & Native AMD
# =========================================================================
cat > "$TMP/cg_live.fsc" << 'EOF'
import std.os
import std.mem
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn tiled_add[T, const TILE: u32](out: []global T, a: []const global T, b: []const global T, n: u32) {
    @shared var sm: [TILE]T
    let lx = @local_id_x()
    let gi = @global_id_x()
    if lx < TILE && gi < n {
        sm[lx] = a[gi] + b[gi]
    }
    @barrier_workgroup()
    if lx < TILE && gi < n {
        let rev = (TILE - 1u32) - lx
        let partner = sm[rev]
        out[gi] = sm[lx] + partner * 0.5f32
    }
}

fn write_str(fd: i64, s: *const u8) {
    var l: i64 = 0
    while s[l] != 0u8 { l += 1 }
    let _ = os_write(fd, s, l)
}

fn main() -> i64 {
    let n: i64 = 256
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 1 }
    var q = gpu_queue(&dev)

    let pa = heap_alloc(n * sizeof(f32))
    let pb = heap_alloc(n * sizeof(f32))
    let pc = heap_alloc(n * sizeof(f32))
    let ha = (pa as *f32)[0..n]
    let hb = (pb as *f32)[0..n]
    let hc = (pc as *f32)[0..n]
    var i: i64 = 0
    while i < n {
        ha[i] = ((i % 31) as f32) * 0.25f32
        hb[i] = (((i + 5) % 19) as f32) * 0.5f32
        hc[i] = -999.0f32
        i += 1
    }

    var da = gpu_alloc[f32](&dev, n)
    var db = gpu_alloc[f32](&dev, n)
    var dc = gpu_alloc[f32](&dev, n)
    var err: i64 = 0
    if gpu_upload[f32](&q, &da, ha) != GPU_OK { err = 2 }
    if err == 0 && gpu_upload[f32](&q, &db, hb) != GPU_OK { err = 3 }

    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 4u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    if err == 0 && @gpu_launch(&q, cfg, tiled_add[f32, 64], gpu_slice[f32](&dc), gpu_const_slice[f32](&da), gpu_const_slice[f32](&db), n as u32) != GPU_OK {
        err = 4
    }
    if err == 0 && gpu_download[f32](&q, hc, &dc) != GPU_OK { err = 5 }

    if err == 0 {
        i = 0
        while i < n {
            let base = (i / 64) * 64
            let lx = i % 64
            let p_idx = base + (63 - lx)
            let s_self = ha[i] + hb[i]
            let s_part = ha[p_idx] + hb[p_idx]
            let exp = s_self + s_part * 0.5f32
            var d = hc[i] - exp
            if d < 0.0f32 { d = -d }
            if d > 0.0001f32 {
                write_str(OS_STDERR, "FAIL: cg_live mismatch\n")
                err = 6
                break
            }
            i += 1
        }
    }

    if err == 0 {
        write_str(OS_STDOUT, "  PASS cg_live backend=")
        write_str(OS_STDOUT, gpu_backend_name(&dev))
        write_str(OS_STDOUT, "\n")
    }

    let _ = gpu_sync(&q)
    gpu_free[f32](&dev, &da)
    gpu_free[f32](&dev, &db)
    gpu_free[f32](&dev, &dc)
    gpu_shutdown(&dev)
    heap_free(pa); heap_free(pb); heap_free(pc)
    return err
}
EOF
"$FICSHC" -O2 --gpu="amd:gfx1101,vulkan:1.3" "$TMP/cg_live.fsc" -o "$TMP/cg_live_bin"

if gpu_has vulkan "Cat 5 const-generic @kernel on RADV Vulkan"; then
    FICSH_GPU_BACKEND=vulkan "$TMP/cg_live_bin"
fi
if gpu_has lavapipe "Cat 5 const-generic @kernel on Lavapipe"; then
    FICSH_GPU_BACKEND=lavapipe "$TMP/cg_live_bin"
fi
if gpu_has amd "Cat 5 const-generic @kernel on native AMD gfx1101"; then
    FICSH_GPU_BACKEND=amd "$TMP/cg_live_bin"
fi

echo "  ok: Cat 5 const-generic @kernel compiled; ran on every device found (RADV, lavapipe, native AMD)"
gpu_summary
echo "PASS: test_gpu_phase3b.sh"
