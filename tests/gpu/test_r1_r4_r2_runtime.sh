#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
#
# Regression suite for R1 (multi-ISA AMD selection), R4 (GpuDeviceCaps hardware
# fields and ISA-derived capability bits), and R2 (bundle-aware backend selection,
# FICSH_GPU_BACKEND comma lists, dev_idx bounds, --shared patching, and teardown).

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
# shellcheck source=tests/gpu/gpu_env.sh
source "$ROOT/tests/gpu/gpu_env.sh"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# -------------------------------------------------------------------------
# 1. Pure offline unit tests: R1 matcher + R4 ISA caps + R2 selection planner
# -------------------------------------------------------------------------
cat > "$TMP/unit_r1_r4.fsc" << 'EOF'
import std.os
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn sel_k(out: []global u32, n: u32) {
    let i = @global_id_x()
    if i < n { out[i] = i }
}

fn embed_bundle() -> i64 {
    var dev = gpu_init(0)
    var q = gpu_queue(&dev)
    var d = gpu_alloc[u32](&dev, 64)
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    let rc = @gpu_launch(&q, cfg, sel_k, gpu_slice[u32](&d), 64u32)
    gpu_free[u32](&dev, &d)
    gpu_shutdown(&dev)
    return rc
}

var g_fail: i64 = 0

fn fail(msg: *const u8, arg: *const u8) {
    let _ = os_write(OS_STDERR, "FAIL: ", 6)
    let _ = os_write(OS_STDERR, msg, gpu_cstr_len(msg))
    if arg != null {
        let _ = os_write(OS_STDERR, " [", 2)
        let _ = os_write(OS_STDERR, arg, gpu_cstr_len(arg))
        let _ = os_write(OS_STDERR, "]", 1)
    }
    let _ = os_write(OS_STDERR, "\n", 1)
    g_fail += 1
}

@allow(mem_all)
fn check_pick(bundle: *const u8, isa_list: *const u8, expect: *const u8) {
    var isas: [4]GpuAmdIsa
    var cnt: i64 = 0
    var buf: [128]u8
    var p: i64 = 0
    var b: i64 = 0
    loop {
        let c = isa_list[p]
        if c == ('|' as u8) || c == 0u8 {
            buf[b] = 0u8
            if cnt < 4 && gpu_amd_isa_parse(&buf[0], &isas[cnt]) { cnt += 1 }
            b = 0
            if c == 0u8 { break }
        } else if b < 127 {
            buf[b] = c
            b += 1
        }
        p += 1
    }
    let m = gpu_amd_pick_meta(bundle, 0, &isas[0], cnt, 0)
    var got: *const u8 = "none"
    if m != null { got = gpu_amd_sub_name(gpu_rd32(m, 8) as i64) }
    if !gpu_cstr_eq(got, expect) { fail("pick_meta", isa_list) }
}

@allow(mem_all)
fn hide_sub(src: *const u8, dst: *u8, target: *const u8) {
    let tot = gpu_rd64(src, 24) as i64
    gpu_memcpy(dst, src, tot)
    let k_cnt = gpu_rd32(dst, 12) as i64
    let m_cnt = gpu_rd32(dst, 20) as i64
    var mi: i64 = 0
    while mi < m_cnt {
        let m = dst + 32 + k_cnt * 24 + mi * 88
        if gpu_rd32(m, 4) as i64 == GPU_BACKEND_AMD {
            let nm = gpu_amd_sub_name(gpu_rd32(m, 8) as i64)
            if gpu_cstr_eq(nm, target) { gpu_wr32(m, 4, 0u32) }
        }
        mi += 1
    }
}

fn check_arch(name: *const u8, want: i64) {
    if gpu_amd_arch_num(name) != want { fail("arch_num", name) }
}

fn check_caps(name: *const u8, wave: i64, lo_has: u64, lo_not: u64, hi_exact: u64) {
    let n = gpu_amd_arch_num(name)
    let lo = gpu_amd_caps_lo(n, gpu_amd_native_wave(n))
    let hi = gpu_amd_caps_hi(n)
    if gpu_amd_native_wave(n) != wave || (lo & lo_has) != lo_has || (lo & lo_not) != 0u64 || hi != hi_exact {
        fail("amd_caps", name)
    }
}

fn main() -> i64 {
    let _ = embed_bundle
    if sizeof(GpuDeviceCaps) != 176 { fail("sizeof(GpuDeviceCaps) != 176", null as *const u8) }

    var rec: GpuAmdIsa
    if !gpu_amd_isa_parse("amdgcn-amd-amdhsa--gfx90a:sramecc+:xnack-", &rec) { fail("parse gfx90a", null as *const u8) }
    if rec.sub != 9010 || rec.is_generic != 0 || rec.sramecc != 1 || rec.xnack != 2 { fail("parse fields gfx90a", null as *const u8) }
    if !gpu_amd_isa_parse("amdgcn-amd-amdhsa--gfx11-generic", &rec) || rec.sub != 1199 || rec.is_generic != 1 { fail("parse generic", null as *const u8) }
    if !gpu_amd_isa_parse("amdgcn-amd-amdhsa--gfx906", &rec) || rec.sub != -1 { fail("parse unknown gfx906", null as *const u8) }
    if gpu_amd_isa_parse("spirv64-unknown-unknown", &rec) { fail("parse non-amdgcn", null as *const u8) }

    let b = __ficsh_gpu_bundle()
    if b == null { fail("bundle stub is null", null as *const u8) }

    // Exact match wins over reported generic
    check_pick(b, "amdgcn-amd-amdhsa--gfx1101|amdgcn-amd-amdhsa--gfx11-generic", "gfx1101")
    check_pick(b, "amdgcn-amd-amdhsa--gfx90a:sramecc+:xnack-", "gfx90a")
    check_pick(b, "amdgcn-amd-amdhsa--gfx942:xnack-", "gfx942")
    check_pick(b, "amdgcn-amd-amdhsa--gfx1010|amdgcn-amd-amdhsa--gfx10-1-generic", "gfx1010")
    check_pick(b, "amdgcn-amd-amdhsa--gfx1030|amdgcn-amd-amdhsa--gfx10-3-generic", "gfx1030")
    check_pick(b, "amdgcn-amd-amdhsa--gfx1200|amdgcn-amd-amdhsa--gfx12-generic", "gfx1200")
    // Reported generic fallback when exact is absent
    check_pick(b, "amdgcn-amd-amdhsa--gfx1102|amdgcn-amd-amdhsa--gfx11-generic", "gfx11-generic")
    check_pick(b, "amdgcn-amd-amdhsa--gfx1032|amdgcn-amd-amdhsa--gfx10-3-generic", "gfx10-3-generic")
    // Table generic fallback when agent reports only exact ISA
    check_pick(b, "amdgcn-amd-amdhsa--gfx1102", "gfx11-generic")
    check_pick(b, "amdgcn-amd-amdhsa--gfx1012", "gfx10-1-generic")
    // Unknown/mismatching ISA
    check_pick(b, "amdgcn-amd-amdhsa--gfx906", "none")

    // Exact hidden -> falls back to generic at nth=0
    let tot = gpu_rd64(b, 24) as i64
    let b2 = os_mmap(tot)
    hide_sub(b, b2, "gfx1101")
    check_pick(b2, "amdgcn-amd-amdhsa--gfx1101|amdgcn-amd-amdhsa--gfx11-generic", "gfx11-generic")
    os_munmap(b2, tot)

    // R4 ISA-derived caps checks
    check_arch("gfx1101", 1101)
    check_arch("amdgcn-amd-amdhsa--gfx90a:sramecc+:xnack-", 9010)
    check_arch("gfx10-1-generic", 1019)
    check_arch("gfx10-3-generic", 1039)
    check_arch("gfx11-generic", 1199)
    check_arch("gfx12-generic", 1299)
    check_arch("gfx906", 906)
    check_arch("RX 7800 XT", 0)

    let any_f32 = GPU_CAP_LO_ATOMIC_F32_GLOBAL_NORTN | GPU_CAP_LO_ATOMIC_F32_GLOBAL_RTN
    let any_f64 = GPU_CAP_LO_ATOMIC_F64_GLOBAL | GPU_CAP_LO_ATOMIC_F64_SHARED
    let base = GPU_CAP_LO_F64 | GPU_CAP_LO_F16 | GPU_CAP_LO_I64 | GPU_CAP_LO_BDA_64 | GPU_CAP_LO_ATOMIC_I64_GLOBAL
    let w32 = GPU_CAP_LO_WAVE32
    let w64 = GPU_CAP_LO_WAVE64
    // RDNA runs 32-lane waves by default and 64-lane ones for @kernel(subgroup_size = 64): both caps
    check_caps("gfx1010", 32, base | w32 | w64, any_f32 | any_f64, 0u64)
    check_caps("gfx1030", 32, base | w32 | w64, any_f32 | any_f64, 0u64)
    check_caps("gfx1101", 32, base | w32 | w64 | any_f32, any_f64, GPU_CAP_HI_COOP_MATRIX_KHR | GPU_CAP_HI_AMD_WMMA_GFX11)
    check_caps("gfx1150", 32, base | w32 | w64 | any_f32, any_f64, GPU_CAP_HI_COOP_MATRIX_KHR | GPU_CAP_HI_AMD_WMMA_GFX11)
    check_caps("gfx1200", 32, base | w32 | w64 | any_f32, any_f64, GPU_CAP_HI_COOP_MATRIX_KHR | GPU_CAP_HI_AMD_WMMA_GFX12)
    check_caps("gfx908", 64, base | w64 | GPU_CAP_LO_ATOMIC_F32_GLOBAL_NORTN, w32 | GPU_CAP_LO_ATOMIC_F32_GLOBAL_RTN | any_f64, 0u64)
    check_caps("gfx90a", 64, base | w64 | any_f32 | any_f64, w32, GPU_CAP_HI_COOP_MATRIX_KHR | GPU_CAP_HI_AMD_MFMA_CDNA)
    check_caps("gfx942", 64, base | w64 | any_f32 | any_f64, w32, GPU_CAP_HI_COOP_MATRIX_KHR | GPU_CAP_HI_AMD_MFMA_CDNA)
    check_caps("gfx950", 64, base | w64 | any_f32 | any_f64, w32, GPU_CAP_HI_COOP_MATRIX_KHR | GPU_CAP_HI_AMD_MFMA_CDNA)
    check_caps("gfx906", 64, base | w64, w32 | any_f32 | any_f64, 0u64)

    if g_fail != 0 { return 1 }
    return 0
}
EOF

"$FICSHC" -O2 --gpu="amd:gfx1101,amd:gfx1010,amd:gfx1030,amd:gfx1200,amd:gfx10-1-generic,amd:gfx10-3-generic,amd:gfx11-generic,amd:gfx12-generic,amd:gfx908,amd:gfx90a,amd:gfx942" \
    "$TMP/unit_r1_r4.fsc" -o "$TMP/unit_r1_r4"
"$TMP/unit_r1_r4"
echo "  ok: pure R1 multi-ISA matcher & R4 ISA capability derivation passed"

cat > "$TMP/unit_r2_plan.fsc" << 'EOF'
import std.io
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn k1(y: []global u32) { let i = @global_id_x(); y[i] = i }
@kernel(workgroup = [64, 1, 1])
fn k2(y: []global u32) { let i = @global_id_x(); y[i] = i + 1u32 }

fn launch_both(q: *GpuQueue, y: []global u32) -> i64 {
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    let a = @gpu_launch(q, cfg, k1, y)
    return a + @gpu_launch(q, cfg, k2, y)
}

fn be_name(be: i64) -> *const u8 {
    if be == GPU_SEL_BE_AMD { return "amd" }
    if be == GPU_SEL_BE_NVIDIA { return "nvidia" }
    if be == GPU_SEL_BE_VULKAN { return "vulkan" }
    return "lavapipe"
}

fn show(b: *const u8, env: *const u8) {
    var p_be: [16]i64
    var p_cov: [16]i64
    let n = gpu_sel_plan(b, env, &p_be[0], &p_cov[0])
    if env == null { io_print("<unset>") } else { io_print("'"); io_print(env); io_print("'") }
    io_print(" ->")
    if n < 0 { io_println(" error"); return }
    var i: i64 = 0
    while i < n {
        io_print(" "); io_print(be_name(p_be[i])); io_print("/"); io_print_i64(p_cov[i])
        i += 1
    }
    io_println("")
}

fn main() -> i64 {
    let _ = launch_both
    let b = __ficsh_gpu_bundle()
    show(b, null as *const u8)
    show(b, "auto")
    show(b, "vulkan")
    show(b, "vulkan,amd")
    show(b, "amd,nvidia,vulkan")
    show(b, "lavapipe")
    show(b, "cuda")
    show(b, "vulkan,,amd")
    show(b, "vulkan,vulkan")
    show(null as *const u8, null as *const u8)
    return 0
}
EOF

"$FICSHC" -O2 --gpu=amd:gfx1101,vulkan:1.4 "$TMP/unit_r2_plan.fsc" -o "$TMP/unit_r2_plan"
"$TMP/unit_r2_plan" > "$TMP/plan_out.txt"
cat > "$TMP/plan_exp.txt" << 'EOF'
<unset> -> vulkan/2 amd/2 vulkan/1 amd/1 lavapipe/1 vulkan/0 amd/0
'auto' -> vulkan/2 amd/2 vulkan/1 amd/1 lavapipe/1 vulkan/0 amd/0
'vulkan' -> vulkan/2 vulkan/1 vulkan/0
'vulkan,amd' -> vulkan/2 amd/2 vulkan/1 amd/1 vulkan/0 amd/0
'amd,nvidia,vulkan' -> amd/2 vulkan/2 amd/1 vulkan/1 amd/0 nvidia/0 vulkan/0
'lavapipe' -> lavapipe/2 lavapipe/1 lavapipe/0
'cuda' -> error
'vulkan,,amd' -> error
'vulkan,vulkan' -> error
<unset> -> vulkan/0 amd/0 nvidia/0 lavapipe/0
EOF
diff -u "$TMP/plan_exp.txt" "$TMP/plan_out.txt"

# Auto skips native drivers on every pass for a Vulkan-only bundle.
"$FICSHC" -O2 --gpu=vulkan:1.4 "$TMP/unit_r2_plan.fsc" -o "$TMP/unit_r2_vkonly"
"$TMP/unit_r2_vkonly" | grep -Fxq "<unset> -> vulkan/2 vulkan/1 lavapipe/1 vulkan/0"
echo "  ok: pure R2 gpu_sel_plan matrix passed"

# -------------------------------------------------------------------------
# 2. Mock ROCr (libhsa-runtime64.so.1) E2E: R1 ISA matching + R4 caps + R2 fallback
# -------------------------------------------------------------------------
cat > "$TMP/mock_hsa.fsc" << 'EOF'
import std.os

var g_q_widx: u64 = 0u64
var g_isas: [512]u8
var g_isa_off: [8]i64
var g_isa_cnt: i64 = 0

@allow(mem_all)
fn mh_len(s: *const u8) -> i64 {
    var n: i64 = 0
    while s[n] != 0u8 { n += 1 }
    return n
}

@allow(mem_all)
fn mh_env(name: *const u8, out: *u8, cap: i64) -> bool {
    let fd = os_open("/proc/self/environ", 0, 0)
    if fd < 0 { return false }
    let buf = os_mmap(65536)
    let nr = os_read(fd, buf, 65535)
    os_close(fd)
    let nl = mh_len(name)
    var pos: i64 = 0
    var found = false
    while pos < nr {
        var end = pos
        while end < nr && buf[end] != 0u8 { end += 1 }
        if end - pos > nl && buf[pos + nl] == ('=' as u8) {
            var eq = true
            var k: i64 = 0
            while k < nl { if buf[pos + k] != name[k] { eq = false; break }; k += 1 }
            if eq {
                var v: i64 = 0
                while pos + nl + 1 + v < end && v < cap - 1 { out[v] = buf[pos + nl + 1 + v]; v += 1 }
                out[v] = 0u8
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
fn mh_log(msg: *const u8) {
    var lp: [256]u8
    if !mh_env("MOCK_HSA_LOG_FILE", &lp[0], 256) { return }
    let fd = os_open(&lp[0], 1089, 420)
    if fd < 0 { return }
    let _ = os_write(fd, msg, mh_len(msg))
    os_close(fd)
}

@allow(mem_all)
fn mh_hex2(v: u32, out: *u8) {
    let hx = "0123456789abcdef"
    out[0] = ('0' as u8); out[1] = ('x' as u8)
    out[2] = hx[((v >> 4u32) & 15u32) as i64]; out[3] = hx[(v & 15u32) as i64]; out[4] = 0u8
}

@allow(mem_all)
fn mh_load_isas() {
    g_isa_cnt = 0
    var raw: [480]u8
    if !mh_env("MOCK_HSA_ISAS", &raw[0], 480) {
        let d = "amdgcn-amd-amdhsa--gfx1101,amdgcn-amd-amdhsa--gfx11-generic"
        var i: i64 = 0
        while d[i] != 0u8 { raw[i] = d[i]; i += 1 }
        raw[i] = 0u8
    }
    var i: i64 = 0
    var o: i64 = 0
    g_isa_off[0] = 0
    g_isa_cnt = 1
    while raw[i] != 0u8 {
        if raw[i] == (',' as u8) {
            g_isas[o] = 0u8; o += 1
            if g_isa_cnt < 8 { g_isa_off[g_isa_cnt] = o; g_isa_cnt += 1 }
        } else { g_isas[o] = raw[i]; o += 1 }
        i += 1
    }
    g_isas[o] = 0u8
}

@allow(mem_all)
fn mh_has_str(hay: *const u8, ndl: *const u8) -> bool {
    let hl = mh_len(hay); let nl = mh_len(ndl)
    if nl > hl { return false }
    var i: i64 = 0
    while i <= hl - nl {
        var k: i64 = 0
        while k < nl && hay[i + k] == ndl[k] { k += 1 }
        if k == nl { return true }
        i += 1
    }
    return false
}

@export fn hsa_init() -> i32 { mh_load_isas(); return 0i32 }
@export fn hsa_shut_down() -> i32 { return 0i32 }
@export @allow(mem_all) fn hsa_system_get_info(attr: i32, out: *u8) -> i32 {
    if attr == 0i32 { (out as *u16)[0] = 1u16; return 0i32 }
    if attr == 1i32 { (out as *u16)[0] = 15u16; return 0i32 }
    return 1i32
}

@export @allow(mem_all) fn hsa_iterate_agents(cb: *void, data: *u8) -> i32 {
    let f = cb as extern fn(u64, *u8) -> i32
    if f(1u64, data) != 0i32 { return 0i32 }
    f(2u64, data)
    return 0i32
}

@export @allow(mem_all) fn hsa_agent_get_info(agent: u64, attr: i32, out: *u8) -> i32 {
    if attr == 17i32 { (out as *u32)[0] = (agent == 2u64) as u32; return 0i32 }
    if attr == 4i32  { (out as *u32)[0] = 0u32; return 0i32 }
    if attr == 14i32 { (out as *u32)[0] = 128u32; return 0i32 }
    if attr == 0xA00Fi32 { (out as *u32)[0] = 0u32; return 0i32 }
    if attr == 0xA006i32 { (out as *u32)[0] = 0x300u32; return 0i32 }
    let s = &g_isas[0]
    let is_90a = mh_has_str(s, "gfx90a")
    if attr == 0i32 {
        var i: i64 = 19
        var k: i64 = 0
        while s[i] != 0u8 && s[i] != (':' as u8) && k < 62 { out[k] = s[i]; k += 1; i += 1 }
        out[k] = 0u8
        return 0i32
    }
    if attr == 0xA009i32 {
        var nm: *const u8 = "Mock AMD Radeon RX 7800 XT"
        if is_90a { nm = "Mock AMD Instinct MI250X" }
        var k: i64 = 0
        while nm[k] != 0u8 { out[k] = nm[k]; k += 1 }
        out[k] = 0u8
        return 0i32
    }
    if attr == 6i32 {
        var w: u32 = 32u32
        if is_90a || mh_has_str(s, "gfx942") || mh_has_str(s, "gfx908") || mh_has_str(s, "gfx950") { w = 64u32 }
        (out as *u32)[0] = w
        return 0i32
    }
    if attr == 8i32 { (out as *u32)[0] = 1024u32; return 0i32 }
    if attr == 7i32 {
        (out as *u16)[0] = 1024u16; (out as *u16)[1] = 1024u16; (out as *u16)[2] = 1024u16
        return 0i32
    }
    if attr == 0xA002i32 {
        var cus: u32 = 60u32
        if is_90a { cus = 104u32 }
        (out as *u32)[0] = cus
        return 0i32
    }
    if attr == 0xA003i32 { (out as *u32)[0] = 2430u32; return 0i32 }
    return 1i32
}

@export @allow(mem_all) fn hsa_agent_iterate_isas(agent: u64, cb: *void, data: *u8) -> i32 {
    if agent != 2u64 { return 0i32 }
    let f = cb as extern fn(u64, *u8) -> i32
    var i: i64 = 0
    while i < g_isa_cnt {
        if f((100 + i) as u64, data) != 0i32 { return 0i32 }
        i += 1
    }
    return 0i32
}

@export @allow(mem_all) fn hsa_isa_get_info_alt(isa: u64, attr: i32, out: *u8) -> i32 {
    let idx = (isa as i64) - 100
    if idx < 0 || idx >= g_isa_cnt { return 1i32 }
    let s = &g_isas[g_isa_off[idx]]
    if attr == 0i32 { (out as *u32)[0] = (mh_len(s) + 1) as u32; return 0i32 }
    if attr == 1i32 {
        var i: i64 = 0
        while s[i] != 0u8 { out[i] = s[i]; i += 1 }
        out[i] = 0u8
        mh_log("ISA="); mh_log(s); mh_log("\n")
        return 0i32
    }
    return 1i32
}

// Pools: 10 = GPU global VRAM, 12 = GPU group (LDS), 11 = CPU kernarg + fine
@export @allow(mem_all) fn hsa_amd_agent_iterate_memory_pools(agent: u64, cb: *void, data: *u8) -> i32 {
    let f = cb as extern fn(u64, *u8) -> i32
    if agent == 2u64 {
        let _ = f(10u64, data)
        let _ = f(12u64, data)
    } else {
        let _ = f(11u64, data)
    }
    return 0i32
}

@export @allow(mem_all) fn hsa_amd_memory_pool_get_info(pool: u64, attr: i32, out: *u8) -> i32 {
    if attr == 0i32 {
        if pool == 12u64 { (out as *u32)[0] = 3u32 } else { (out as *u32)[0] = 0u32 }
        return 0i32
    }
    if attr == 2i32 {
        if pool == 12u64 { (out as *u64)[0] = 65536u64 } else { (out as *u64)[0] = 17179869184u64 }
        return 0i32
    }
    if attr == 5i32 { out[0] = 1u8; return 0i32 }
    if attr == 1i32 {
        if pool == 10u64 { (out as *u32)[0] = 4u32 } else { (out as *u32)[0] = 3u32 }
        return 0i32
    }
    return 0i32
}

@export @allow(mem_all) fn hsa_amd_memory_pool_allocate(pool: u64, sz: u64, flags: u32, out: **u8) -> i32 {
    var n = sz as i64; if n < 64 { n = 64 }
    *out = os_mmap(n)
    return 0i32
}
@export fn hsa_amd_memory_pool_free(p: *u8) -> i32 { return 0i32 }
@export fn hsa_amd_agents_allow_access(n: u32, ag: *const u64, fl: *const u32, p: *const u8) -> i32 { return 0i32 }

@export @allow(mem_all) fn hsa_queue_create(agent: u64, size: u32, ty: i32, cb: *void, data: *void, ps: u32, gs: u32, out: **u8) -> i32 {
    let q = os_mmap(64 + 128 * 64)
    ((q + 8) as *u64)[0] = (q + 64) as u64
    ((q + 16) as *u64)[0] = 0xD00Bu64
    ((q + 24) as *u32)[0] = 128u32
    *out = q
    return 0i32
}
@export fn hsa_queue_destroy(q: *u8) -> i32 { return 0i32 }
@export fn hsa_queue_load_read_index_scacquire(q: *u8) -> u64 { return 0u64 }
@export fn hsa_queue_add_write_index_scacq_screl(q: *u8, n: u64) -> u64 { let o = g_q_widx; g_q_widx += n; return o }

@export @allow(mem_all) fn hsa_signal_create(init: i64, n: u32, cons: *const u64, out: *u64) -> i32 {
    let p = os_mmap(64); (p as *i64)[0] = init; *out = p as u64; return 0i32
}
@export fn hsa_signal_destroy(s: u64) -> i32 { return 0i32 }
@export @allow(mem_all) fn hsa_signal_store_screlease(s: u64, v: i64) {
    if s == 0xD00Bu64 { mh_log("DISPATCH\n"); return }
    (s as *i64)[0] = v
}
@export fn hsa_signal_wait_scacquire(s: u64, cond: i32, cmp: i64, tmo: u64, st: i32) -> i64 { return 0 }
@export @allow(mem_all) fn hsa_memory_copy(dst: *u8, src: *const u8, n: u64) -> i32 {
    var i: u64 = 0u64; while i < n { dst[i as i64] = src[i as i64]; i += 1u64 }; return 0i32
}
@export @allow(mem_all) fn hsa_code_object_reader_create_from_memory(p: *const u8, n: u64, out: *u64) -> i32 { *out = p as u64; return 0i32 }
@export fn hsa_code_object_reader_destroy(r: u64) -> i32 { return 0i32 }
@export fn hsa_executable_create_alt(pr: i32, rm: i32, o: *const u8, out: *u64) -> i32 { *out = 0xE0u64; return 0i32 }
@export fn hsa_executable_destroy(e: u64) -> i32 { return 0i32 }
@export fn hsa_executable_freeze(e: u64, o: *const u8) -> i32 { return 0i32 }

@export @allow(mem_all) fn hsa_executable_load_agent_code_object(e: u64, agent: u64, rdr: u64, o: *const u8, out: *u64) -> i32 {
    let img = rdr as *const u8
    let fl = ((img + 48) as *const u32)[0]
    let mach = fl & 0xFFu32
    var hx: [8]u8
    mh_hex2(mach, &hx[0])
    var allow: [256]u8
    var ok = true
    if mh_env("MOCK_HSA_LOADABLE", &allow[0], 256) {
        ok = false
        var i: i64 = 0
        while allow[i] != 0u8 {
            if allow[i] == hx[0] && allow[i + 1] == hx[1] && allow[i + 2] == hx[2] && allow[i + 3] == hx[3] { ok = true }
            i += 1
        }
    }
    mh_log("LOAD mach="); mh_log(&hx[0])
    if ok { mh_log(" OK\n"); return 0i32 }
    mh_log(" REJECT\n")
    return 0x1014i32
}

@export fn hsa_executable_get_symbol_by_name(e: u64, name: *const u8, ag: *const u64, out: *u64) -> i32 { *out = 0x5Bu64; return 0i32 }
@export @allow(mem_all) fn hsa_executable_symbol_get_info(sym: u64, attr: i32, out: *u8) -> i32 {
    if attr == 22i32 { (out as *u64)[0] = 0xC0DEu64; return 0i32 }
    (out as *u32)[0] = 0u32; return 0i32
}
EOF

mkdir -p "$TMP/mock_hsa"
"$FICSHC" -O2 --shared --soname libhsa-runtime64.so.1 "$TMP/mock_hsa.fsc" -o "$TMP/mock_hsa/libhsa-runtime64.so.1"

cat > "$TMP/mock_app.fsc" << 'EOF'
import std.os
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn mock_k(y: []global u32, idx: u32) {
    let i = @global_id_x()
    if i == 0u32 { y[idx] = 1u32 }
}

fn ws(s: *const u8) { let _ = os_write(OS_STDOUT, s, gpu_cstr_len(s)) }

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { ws("INVALID\n"); return 2 }
    var caps: GpuDeviceCaps
    if gpu_device_caps(&dev, &caps) != GPU_OK { gpu_shutdown(&dev); return 3 }
    ws("CAPS backend="); ws(gpu_backend_name(&dev))
    ws(" arch="); ws(&caps.arch[0])
    ws(" name="); ws(&caps.name[0])
    ws("\n")
    if caps.backend == GPU_BACKEND_AMD as i32 {
        if caps.api_major != 1i32 || caps.api_minor != 15i32 { gpu_shutdown(&dev); return 4 }
        if caps.lds_bytes != 65536i32 || caps.mem_bytes != 17179869184u64 { gpu_shutdown(&dev); return 5 }
        if caps.max_wg_invocations != 1024i32 || caps.clock_mhz != 2430i32 { gpu_shutdown(&dev); return 6 }
    }
    var idx: u32 = 0u32
    let tr = gpu_getenv("MOCK_TRAP")
    if tr != null && gpu_cstr_eq(tr, "1") { idx = 100u32 }
    var q = gpu_queue(&dev)
    var b = gpu_alloc[u32](&dev, 16)
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    let rc = @gpu_launch(&q, cfg, mock_k, gpu_slice[u32](&b), idx)
    gpu_free[u32](&dev, &b)
    gpu_shutdown(&dev)
    if rc != GPU_OK { return 10 + (-rc) }
    return 0
}
EOF

"$FICSHC" -O2 --gpu="amd:gfx1030,amd:gfx1101,amd:gfx1200,amd:gfx11-generic,amd:gfx90a,amd:gfx942,vulkan:1.4" \
    "$TMP/mock_app.fsc" -o "$TMP/mock_amd_app"

# Case 2a: gfx90a exact match (mach=0x3f) + R4 caps + wave64
LD_LIBRARY_PATH="$TMP/mock_hsa" FICSH_GPU_BACKEND=amd \
    MOCK_HSA_ISAS="amdgcn-amd-amdhsa--gfx90a:sramecc+:xnack-" MOCK_HSA_LOG_FILE="$TMP/mh_90a.log" \
    "$TMP/mock_amd_app" | grep -q "arch=gfx90a"
grep -q "LOAD mach=0x3f OK" "$TMP/mh_90a.log"
grep -q "DISPATCH" "$TMP/mh_90a.log"

# Case 2b: gfx1102 + gfx11-generic -> loads mach=0x54
LD_LIBRARY_PATH="$TMP/mock_hsa" FICSH_GPU_BACKEND=amd \
    MOCK_HSA_ISAS="amdgcn-amd-amdhsa--gfx1102,amdgcn-amd-amdhsa--gfx11-generic" MOCK_HSA_LOG_FILE="$TMP/mh_gen.log" \
    "$TMP/mock_amd_app" >/dev/null
grep -q "LOAD mach=0x54 OK" "$TMP/mh_gen.log"

# Case 2c: gfx1101 + gfx11-generic with ROCr rejecting 0x46 -> falls back to 0x54
LD_LIBRARY_PATH="$TMP/mock_hsa" FICSH_GPU_BACKEND=amd \
    MOCK_HSA_ISAS="amdgcn-amd-amdhsa--gfx1101,amdgcn-amd-amdhsa--gfx11-generic" \
    MOCK_HSA_LOADABLE="0x54" MOCK_HSA_LOG_FILE="$TMP/mh_fb.log" \
    "$TMP/mock_amd_app" >/dev/null
grep -q "LOAD mach=0x46 REJECT" "$TMP/mh_fb.log"
grep -q "LOAD mach=0x54 OK" "$TMP/mh_fb.log"

# Case 2d: Explicit FICSH_GPU_BACKEND=amd when ROCr rejects all -> prints nomatch diagnostic and fails cleanly
set +e
NOMATCH_OUT="$(LD_LIBRARY_PATH="$TMP/mock_hsa" FICSH_GPU_BACKEND=amd \
    MOCK_HSA_ISAS="amdgcn-amd-amdhsa--gfx1101" MOCK_HSA_LOADABLE="0x99" \
    "$TMP/mock_amd_app" 2>&1)"
NOMATCH_RC=$?
set -e
[ "$NOMATCH_RC" -ne 0 ]
echo "$NOMATCH_OUT" | grep -q "the ROCm runtime rejected every matching AMD code object"

# Case 2e: An image in the bundle does not imply a Vulkan device. Without
# one, auto's final zero-coverage pass opens AMD but cannot dispatch.
reject_amd=(env -u FICSH_GPU_BACKEND MOCK_HSA_ISAS=amdgcn-amd-amdhsa--gfx1101 MOCK_HSA_LOADABLE=0x99)
rc=0
"${reject_amd[@]}" LD_LIBRARY_PATH="$TMP/mock_hsa" MOCK_HSA_LOG_FILE="$TMP/mh_zero.log" \
    VK_DRIVER_FILES="$TMP/no_icd.json" VK_ICD_FILENAMES="$TMP/no_icd.json" \
    "$TMP/mock_amd_app" >"$TMP/zero.out" 2>&1 || rc=$?
[ "$rc" -eq 13 ] # mock_app returns 10 - GPU_ERR_LAUNCH
grep -q '^CAPS backend=amd ' "$TMP/zero.out"
grep -q 'the ROCm runtime rejected every matching AMD code object' "$TMP/zero.out"
grep -q 'LOAD mach=0x46 REJECT' "$TMP/mh_zero.log"
if grep -q DISPATCH "$TMP/mh_zero.log"; then
    echo "FAIL: auto dispatched an AMD code object rejected by ROCr"; exit 1
fi

# A usable Vulkan device must win over zero coverage, including CPU Vulkan.
if gpu_has vulkan "R2 auto fallback to Vulkan" || gpu_has lavapipe "R2 auto fallback to lavapipe"; then
    "${reject_amd[@]}" LD_LIBRARY_PATH="$TMP/mock_hsa" "$TMP/mock_amd_app" >"$TMP/auto.out"
    grep -Eq '^CAPS backend=(vulkan|lavapipe) ' "$TMP/auto.out"
fi

echo "  ok: mock ROCr R1/R4/R2 multi-ISA selection & fallback passed"

# -------------------------------------------------------------------------
# 3. Mock libcuda.so.1 E2E: R4 caps (sm_60..sm_120) & R2 coverage mismatch
# -------------------------------------------------------------------------
cat > "$TMP/mock_cuda_caps.fsc" << 'EOF'
import std.os

@allow(mem_all) fn mc_len(s: *const u8) -> i64 { var n: i64 = 0; while s[n] != 0u8 { n += 1 }; return n }
@allow(mem_all) fn mc_env(name: *const u8, out: *u8, cap: i64) -> bool {
    let fd = os_open("/proc/self/environ", 0, 0)
    if fd < 0 { return false }
    let buf = os_mmap(65536); let nr = os_read(fd, buf, 65535); os_close(fd)
    let nl = mc_len(name); var pos: i64 = 0; var found = false
    while pos < nr {
        var end = pos; while end < nr && buf[end] != 0u8 { end += 1 }
        if end - pos > nl && buf[pos + nl] == ('=' as u8) {
            var eq = true; var k: i64 = 0
            while k < nl { if buf[pos + k] != name[k] { eq = false; break }; k += 1 }
            if eq {
                var v: i64 = 0
                while pos + nl + 1 + v < end && v < cap - 1 { out[v] = buf[pos + nl + 1 + v]; v += 1 }
                out[v] = 0u8; found = true; break
            }
        }
        pos = end + 1
    }
    os_munmap(buf, 65536); return found
}
@allow(mem_all) fn mc_i64(name: *const u8, d: i64) -> i64 {
    var b: [32]u8; if !mc_env(name, &b[0], 32) { return d }
    var v: i64 = 0; var i: i64 = 0
    while b[i] >= ('0' as u8) && b[i] <= ('9' as u8) { v = v * 10 + ((b[i] - ('0' as u8)) as i64); i += 1 }
    return v
}

@export fn cuInit(fl: u32) -> i32 { return 0i32 }
@export fn cuDeviceGetCount(cnt: *i32) -> i32 { *cnt = 1i32; return 0i32 }
@export fn cuDeviceGet(d: *i32, ord: i32) -> i32 { if ord != 0i32 { return 101i32 }; *d = 0i32; return 0i32 }
@export @allow(mem_all) fn cuDeviceGetPCIBusId(out: *u8, len: i32, dev: i32) -> i32 {
    let _ = dev
    var addr: [32]u8
    if !mc_env("MOCK_CU_PCI", &addr[0], 32) { return 1i32 }
    var i: i64 = 0
    while i < (len as i64) - 1 && i < 31 && addr[i] != 0u8 { out[i] = addr[i]; i += 1 }
    out[i] = 0u8
    return 0i32
}
@export @allow(mem_all) fn cuDeviceGetAttribute(pi: *i32, attr: i32, dev: i32) -> i32 {
    if attr == 75i32 { *pi = mc_i64("MOCK_CU_MAJOR", 8) as i32; return 0i32 }
    if attr == 76i32 { *pi = mc_i64("MOCK_CU_MINOR", 9) as i32; return 0i32 }
    if attr == 16i32 { *pi = 128i32; return 0i32 }
    if attr == 1i32  { *pi = 1024i32; return 0i32 }
    if attr == 2i32  { *pi = 1024i32; return 0i32 }
    if attr == 3i32  { *pi = 1024i32; return 0i32 }
    if attr == 4i32  { *pi = 64i32; return 0i32 }
    if attr == 8i32  { *pi = 49152i32; return 0i32 }
    if attr == 13i32 { *pi = 2520000i32; return 0i32 }
    return 0i32
}
@export @allow(mem_all) fn cuDeviceGetName(name: *u8, len: i32, dev: i32) -> i32 {
    let s = "Mock NVIDIA GeForce RTX 4090"
    var i: i64 = 0; while s[i] != 0u8 && i < (len as i64) - 1 { name[i] = s[i]; i += 1 }
    name[i] = 0u8; return 0i32
}
@export fn cuDeviceTotalMem_v2(b: *u64, dev: i32) -> i32 { *b = 25757220864u64; return 0i32 }
@export fn cuDriverGetVersion(v: *i32) -> i32 { *v = 12080i32; return 0i32 }
@export fn cuDevicePrimaryCtxRetain(p: *u64, d: i32) -> i32 { *p = 0x101u64; return 0i32 }
@export fn cuDevicePrimaryCtxRelease_v2(d: i32) -> i32 { return 0i32 }
@export fn cuCtxSetCurrent(c: u64) -> i32 { return 0i32 }
@export fn cuStreamCreate(s: *u64, f: u32) -> i32 { *s = 0x202u64; return 0i32 }
@export fn cuStreamDestroy_v2(s: u64) -> i32 { return 0i32 }
@export fn cuStreamSynchronize(s: u64) -> i32 { return 0i32 }
@export @allow(mem_all) fn cuMemAlloc_v2(p: *u64, sz: u64) -> i32 { *p = os_mmap(4096) as u64; return 0i32 }
@export fn cuMemFree_v2(p: u64) -> i32 { return 0i32 }
@export fn cuMemsetD8_v2(d: u64, v: u8, n: u64) -> i32 { return 0i32 }
@export fn cuMemcpyHtoD_v2(d: u64, s: *const u8, n: u64) -> i32 { return 0i32 }
@export fn cuMemcpyDtoH_v2(d: *u8, s: u64, n: u64) -> i32 { return 0i32 }
@export fn cuModuleLoadData(m: *u64, i: *const u8) -> i32 { *m = 0x301u64; return 0i32 }
@export fn cuModuleUnload(m: u64) -> i32 { return 0i32 }
@export fn cuModuleGetFunction(f: *u64, m: u64, n: *const u8) -> i32 { *f = 0x401u64; return 0i32 }
@export fn cuLaunchKernel(f: u64, gx: u32, gy: u32, gz: u32, wx: u32, wy: u32, wz: u32, sm: u32, st: u64, kp: **void, ex: **void) -> i32 { return 0i32 }
EOF

mkdir -p "$TMP/mock_cuda"
"$FICSHC" -O2 --shared --soname libcuda.so.1 "$TMP/mock_cuda_caps.fsc" -o "$TMP/mock_cuda/libcuda.so.1"

# Exercise successful fallback even on hosts without a Vulkan driver.
"$FICSHC" -O2 --gpu=amd:gfx1101,nvidia:sm_89 "$TMP/mock_app.fsc" -o "$TMP/mock_native_app"
"${reject_amd[@]}" LD_LIBRARY_PATH="$TMP/mock_hsa:$TMP/mock_cuda" MOCK_HSA_LOG_FILE="$TMP/mh_cuda.log" \
    "$TMP/mock_native_app" >"$TMP/auto_cuda.out"
grep -q 'LOAD mach=0x46 REJECT' "$TMP/mh_cuda.log"
grep -q '^CAPS backend=nvidia arch=sm_89 ' "$TMP/auto_cuda.out"
echo "  ok: auto falls back from rejected ROCr code to mock CUDA"

cat > "$TMP/nv_caps_check.fsc" << 'EOF'
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn nv_k(y: []global u32) { let i = @global_id_x(); if i < 16u32 { y[i] = i } }

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 1 }
    var c: GpuDeviceCaps
    if gpu_device_caps(&dev, &c) != GPU_OK { gpu_shutdown(&dev); return 2 }
    if c.backend != GPU_BACKEND_NVIDIA as i32 { gpu_shutdown(&dev); return 3 }
    if c.compute_units != 128i32 || c.lds_bytes != 49152i32 || c.clock_mhz != 2520i32 || c.mem_bytes != 25757220864u64 {
        gpu_shutdown(&dev); return 4
    }
    if !gpu_cstr_eq(&c.name[0], "Mock NVIDIA GeForce RTX 4090") { gpu_shutdown(&dev); return 5 }

    var q = gpu_queue(&dev)
    var b = gpu_alloc[u32](&dev, 16)
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    let rc = @gpu_launch(&q, cfg, nv_k, gpu_slice[u32](&b))
    gpu_free[u32](&dev, &b)
    gpu_shutdown(&dev)

    let exp_arch = gpu_getenv("EXP_ARCH")
    if !gpu_cstr_eq(&c.arch[0], exp_arch) { return 6 }
    let sm = gpu_getenv("EXP_ARCH")
    if gpu_cstr_eq(sm, "sm_60") {
        if (c.cap_lo & GPU_CAP_LO_INT_DOT_4X8) != 0u64 || (c.cap_lo & GPU_CAP_LO_BF16) != 0u64 || c.cap_hi != 0u64 { return 7 }
    } else if gpu_cstr_eq(sm, "sm_75") {
        if (c.cap_hi & GPU_CAP_HI_NV_HMMA_SM75) == 0u64 || (c.cap_hi & GPU_CAP_HI_NV_HMMA_SM80) != 0u64 { return 8 }
    } else if gpu_cstr_eq(sm, "sm_89") || gpu_cstr_eq(sm, "sm_120") {
        if (c.cap_lo & GPU_CAP_LO_BF16) == 0u64 || (c.cap_hi & GPU_CAP_HI_NV_HMMA_SM80) == 0u64 { return 9 }
    }
    if rc != GPU_OK { return 10 + (-rc) }
    return 0
}
EOF

"$FICSHC" -O2 --gpu="nvidia:sm_60,nvidia:sm_75,nvidia:sm_89,nvidia:sm_120" "$TMP/nv_caps_check.fsc" -o "$TMP/nv_caps_check"
for sm in "6 0 sm_60" "7 5 sm_75" "8 9 sm_89" "12 0 sm_120"; do
    set -- $sm
    LD_LIBRARY_PATH="$TMP/mock_cuda" FICSH_GPU_BACKEND=nvidia MOCK_CU_MAJOR="$1" MOCK_CU_MINOR="$2" EXP_ARCH="$3" "$TMP/nv_caps_check"
done

# Unified enumeration across two mocked backends, including an unknown identity.
cat > "$TMP/device_count.fsc" << 'EOF'
import std.gpu

fn main() -> i64 {
    let expected = gpu_getenv("MOCK_COUNT")
    let order = gpu_getenv("FICSH_GPU_BACKEND")
    if expected == null || order == null { return 1 }
    let count = (expected[0] - ('0' as u8)) as i64
    if gpu_device_count() != count { return 2 }
    for idx in 0..count {
        var dev = gpu_init(idx)
        if !gpu_is_valid(&dev) { return 3 }
        defer gpu_shutdown(&dev)
        let name = gpu_backend_name(&dev)
        var amd_first = order[0] == ('a' as u8)
        if idx == 1 { amd_first = !amd_first }
        if amd_first && !gpu_cstr_eq(name, "amd") { return 4 }
        if !amd_first && !gpu_cstr_eq(name, "nvidia") { return 5 }
        if gpu_device_count() != count { return 6 }
    }
    var missing = gpu_init(count)
    if gpu_is_valid(&missing) { gpu_shutdown(&missing); return 7 }
    var negative = gpu_init(-1)
    if gpu_is_valid(&negative) { gpu_shutdown(&negative); return 8 }
    return 0
}
EOF
"$FICSHC" -O2 "$TMP/device_count.fsc" -o "$TMP/device_count"
"$FICSHC" -O2 --gpu=off "$TMP/device_count.fsc" -o "$TMP/device_count_off"
MOCK_DRIVER_PATH="$TMP/mock_hsa:$TMP/mock_cuda"
for order in amd,nvidia nvidia,amd; do
    LD_LIBRARY_PATH="$MOCK_DRIVER_PATH" FICSH_GPU_BACKEND="$order" MOCK_COUNT=1 MOCK_CU_PCI=0000:03:00.0 "$TMP/device_count"
    LD_LIBRARY_PATH="$MOCK_DRIVER_PATH" FICSH_GPU_BACKEND="$order" MOCK_COUNT=2 MOCK_CU_PCI=0001:03:00.0 "$TMP/device_count"
    LD_LIBRARY_PATH="$MOCK_DRIVER_PATH" FICSH_GPU_BACKEND="$order" MOCK_COUNT=2 MOCK_CU_PCI=unknown "$TMP/device_count"
    LD_LIBRARY_PATH="$MOCK_DRIVER_PATH" FICSH_GPU_BACKEND="$order" MOCK_COUNT=0 "$TMP/device_count_off"
done
echo "  ok: unified device ordinals, PCI identity, and device count passed with mock ROCr and CUDA"

# Coverage mismatch on CUDA: built for sm_89 only, simulated sm_70 -> Pass D opens dev, @gpu_launch returns -4 (rc == 14)
"$FICSHC" -O2 --gpu="nvidia:sm_89" "$TMP/nv_caps_check.fsc" -o "$TMP/nv_sm89_only"
set +e
LD_LIBRARY_PATH="$TMP/mock_cuda" FICSH_GPU_BACKEND=nvidia MOCK_CU_MAJOR=7 MOCK_CU_MINOR=0 EXP_ARCH="sm_70" "$TMP/nv_sm89_only"
NV_MIS_RC=$?
set -e
[ "$NV_MIS_RC" -eq 14 ]
echo "  ok: mock libcuda.so.1 R4 caps (sm_60/75/89/120) & coverage mismatch passed"

# -------------------------------------------------------------------------
# 4. Live tests: GpuDeviceCaps, generic-only AMD, R2 selection & teardown
# -------------------------------------------------------------------------
cat > "$TMP/live_suite.fsc" << 'EOF'
import std.os
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn saxpy_k(y: []global f32, x: []const global f32, a: f32, n: u32) {
    let i = @global_id_x()
    if i < n { y[i] = a * x[i] + y[i] }
}

fn ws(s: *const u8) { let _ = os_write(OS_STDOUT, s, gpu_cstr_len(s)) }

fn test_run() -> i64 {
    var iters: i64 = 1
    let it_env = gpu_getenv("LIVE_ITERS")
    if it_env != null && gpu_cstr_eq(it_env, "5") { iters = 5 }

    var it: i64 = 0
    while it < iters {
        var dev = gpu_init(0)
        if !gpu_is_valid(&dev) { return 77 }
        var caps: GpuDeviceCaps
        if gpu_device_caps(&dev, &caps) != GPU_OK { gpu_shutdown(&dev); return 1 }
        if caps.backend != dev.backend as i32 || caps.api_major < 1i32 { gpu_shutdown(&dev); return 2 }
        if caps.sg_size < 4i32 || caps.min_sg_size > caps.sg_size || caps.sg_size > caps.max_sg_size { gpu_shutdown(&dev); return 3 }
        if caps.max_wg_invocations < 128i32 || caps.max_wg_x < 1i32 || caps.lds_bytes < 16384i32 { gpu_shutdown(&dev); return 4 }
        if caps.mem_bytes < 268435456u64 || caps.arch[0] == 0u8 || caps.name[0] == 0u8 { gpu_shutdown(&dev); return 5 }
        if caps.backend == GPU_BACKEND_AMD as i32 {
            let n = gpu_amd_arch_num(&caps.arch[0])
            if n == 0 || caps.cap_hi != gpu_amd_caps_hi(n) || caps.clock_mhz <= 0i32 { gpu_shutdown(&dev); return 6 }
            // subgroup sizes: 32..64 on RDNA (wave32, or wave64 for @kernel(subgroup_size = 64)), 64 on CDNA
            var min_sg: i32 = 64i32
            if gpu_amd_gen(n) >= 10 { min_sg = 32i32 }
            if caps.compute_units <= 0i32 || caps.min_sg_size != min_sg || caps.max_sg_size != 64i32 { gpu_shutdown(&dev); return 7 }
        }

        let n: i64 = 128
        var hx: [128]f32
        var hy: [128]f32
        var k: i64 = 0
        while k < n { hx[k] = k as f32; hy[k] = 1.0f32; k += 1 }
        var dx = gpu_alloc[f32](&dev, n)
        var dy = gpu_alloc[f32](&dev, n)
        var q = gpu_queue(&dev)
        if gpu_upload[f32](&q, &dx, hx[0..n]) != GPU_OK { gpu_free[f32](&dev, &dx); gpu_free[f32](&dev, &dy); gpu_shutdown(&dev); return 8 }
        if gpu_upload[f32](&q, &dy, hy[0..n]) != GPU_OK { gpu_free[f32](&dev, &dx); gpu_free[f32](&dev, &dy); gpu_shutdown(&dev); return 9 }
        let cfg = GpuLaunchCfg { grid: Dim3 { x: 2u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
        if @gpu_launch(&q, cfg, saxpy_k, gpu_slice[f32](&dy), gpu_const_slice[f32](&dx), 3.0f32, n as u32) != GPU_OK { gpu_free[f32](&dev, &dx); gpu_free[f32](&dev, &dy); gpu_shutdown(&dev); return 10 }
        if gpu_download[f32](&q, hy[0..n], &dy) != GPU_OK { gpu_free[f32](&dev, &dx); gpu_free[f32](&dev, &dy); gpu_shutdown(&dev); return 11 }
        k = 0
        while k < n {
            if hy[k] != 3.0f32 * hx[k] + 1.0f32 { gpu_free[f32](&dev, &dx); gpu_free[f32](&dev, &dy); gpu_shutdown(&dev); return 12 }
            k += 1
        }
        if it == 0 { ws("PASS backend="); ws(gpu_backend_name(&dev)); ws(" arch="); ws(&caps.arch[0]); ws("\n") }
        gpu_free[f32](&dev, &dx)
        gpu_free[f32](&dev, &dy)
        gpu_shutdown(&dev)
        it += 1
    }

    // Negative and out-of-range dev_idx + bounded enumeration
    var dm1 = gpu_init(-1)
    if gpu_is_valid(&dm1) { gpu_shutdown(&dm1); return 13 }
    var d99 = gpu_init(99)
    if gpu_is_valid(&d99) { gpu_shutdown(&d99); return 14 }
    var idx: i64 = 0
    while idx < 16 {
        var di = gpu_init(idx)
        if !gpu_is_valid(&di) { break }
        gpu_shutdown(&di)
        idx += 1
    }
    if idx == 16 { return 15 }
    return 0
}

fn main() -> i64 { return test_run() }
EOF

"$FICSHC" -O2 --gpu=amd:gfx1101,vulkan:1.4 "$TMP/live_suite.fsc" -o "$TMP/live_fat"
"$FICSHC" -O2 --gpu=amd:gfx11-generic "$TMP/live_suite.fsc" -o "$TMP/live_amd_gen"
"$FICSHC" -O2 --gpu=vulkan:1.4 "$TMP/live_suite.fsc" -o "$TMP/live_vk_only"
"$FICSHC" -O2 --gpu=amd:gfx1200,vulkan:1.4 "$TMP/live_suite.fsc" -o "$TMP/live_amd1200_vk"

# Invalid FICSH_GPU_BACKEND must reject cleanly even offline
set +e
BAD_ENV_OUT="$(FICSH_GPU_BACKEND=bogus "$TMP/live_fat" 2>&1)"
BAD_ENV_RC=$?
set -e
[ "$BAD_ENV_RC" -ne 0 ]
echo "$BAD_ENV_OUT" | grep -q "FICSH_GPU_BACKEND='bogus' is not valid"
echo "  ok: invalid FICSH_GPU_BACKEND diagnostic rejected cleanly"

# --shared library test with ctypes
cat > "$TMP/live_lib.fsc" << 'EOF'
import std.gpu
@kernel(workgroup = [64, 1, 1])
fn lk(y: []global u32) { let i = @global_id_x(); if i < 64u32 { y[i] = i + 7u32 } }
@export
fn run_lib_check() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 77 }
    var q = gpu_queue(&dev)
    var d = gpu_alloc[u32](&dev, 64)
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    let rc = @gpu_launch(&q, cfg, lk, gpu_slice[u32](&d))
    gpu_free[u32](&dev, &d)
    gpu_shutdown(&dev)
    if rc != GPU_OK { return rc }
    return 0
}
EOF
"$FICSHC" -O2 --shared --gpu=amd:gfx1101,vulkan:1.4 "$TMP/live_lib.fsc" -o "$TMP/live_lib.so"

for be in amd vulkan lavapipe; do
    if ! gpu_has "$be" "R1/R4/R2 live ($be)"; then continue; fi
    LIVE_ITERS=5 FICSH_GPU_BACKEND="$be" "$TMP/live_fat" | grep -q "PASS backend=$be"
    echo "  ok: live [$be] 5x init/caps/SAXPY/shutdown + dev_idx bounds passed"
done

if gpu_has amd "R1 live generic-only AMD"; then
    "$TMP/live_amd_gen" | grep -q "PASS backend=amd"
    echo "  ok: live [amd] generic-only --gpu=amd:gfx11-generic passed"
fi

if gpu_has vulkan "R2 live auto bundle-aware selection"; then
    # Default auto (no FICSH_GPU_BACKEND) selects vulkan for vulkan-only and incompatible-amd+vulkan bundles
    "$TMP/live_vk_only" | grep -q "PASS backend=vulkan"
    "$TMP/live_amd1200_vk" | grep -q "PASS backend=vulkan"
    FICSH_GPU_BACKEND=vulkan,amd "$TMP/live_fat" | grep -q "PASS backend=vulkan"
    python3 -I - "$TMP/live_lib.so" <<'PYEOF'
import ctypes, sys
l = ctypes.CDLL(sys.argv[1])
l.run_lib_check.restype = ctypes.c_long
rc = l.run_lib_check()
assert rc == 0, f"expected 0, got {rc}"
PYEOF
    echo "  ok: live [vulkan] auto bundle-aware selection, comma list, and --shared ctypes passed"
fi

for be in vulkan lavapipe; do
    if ! gpu_has "$be" "R2 live validation teardown loop ($be)" validate; then continue; fi
    LIVE_ITERS=5 FICSH_GPU_BACKEND="$be" FICSH_GPU_VK_VALIDATE=1 "$TMP/live_fat" > "$TMP/live_val.out" 2> "$TMP/live_val.err" || {
        cat "$TMP/live_val.out" "$TMP/live_val.err" >&2
        exit 1
    }
    gpu_vk_val_clean "R2 live validation teardown loop ($be)" "$TMP/live_val.out" "$TMP/live_val.err" || exit 1
    grep -q "PASS backend=$be" "$TMP/live_val.out"
    echo "  ok: live [$be] + VK_LAYER_KHRONOS_validation 5x loop passed"
done

gpu_summary
echo "PASS: test_r1_r4_r2_runtime.sh"
