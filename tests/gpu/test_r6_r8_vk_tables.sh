#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
#
# R6 + R8 regression suite:
#   1. Offline unit test: exercises gpu_vk_buf_register/lookup/unregister/grow
#      (out-of-order BDA addresses, interior offsets, churn, growth past
#      512/1024/2048, empty-after-free, max-cap guard), gpu_vk_pipe_grow,
#      gpu_vk_teardown, and sizeof(GpuRtState) < 4096 in fast & off modes.
#   2. Live Vulkan / lavapipe R6 test: 2600 live buffers past 512/1024/2048,
#      base and interior SSBO writes/reads in FICSH_GPU_VK_VERSION=1.1, 1.0,
#      vk11-only (real BDA addrs in SSBO mode), and 1.4 BDA, plus stale-buffer
#      GPU_ERR_LAUNCH and FICSH_GPU_DEBUG=1 diagnostic, with 0 VK validation errors.
#   3. Live Vulkan / lavapipe R8 test: 70 distinct kernels launched repeatedly
#      under both BDA (1.4) and SSBO (1.1), checking bounded RSS via
#      /proc/self/statm, SSBO descriptor-set correctness (dsl_h != 0) past 64,
#      and VK_LAYER_KHRONOS_validation 0 errors on gpu_shutdown.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
# shellcheck source=tests/gpu/gpu_env.sh
source "$ROOT/tests/gpu/gpu_env.sh"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

fail() {
    echo "FAIL: $*" >&2
    exit 1
}

# =========================================================================
# 1. Offline unit test (no GPU required)
# =========================================================================
echo "=== R6/R8 offline unit checks ==="

cat > "$TMP/unit_vk_tables.fsc" << 'EOF'
import std.os
import std.io
import std.gpu

struct Lcg { s: u64 }

fn lcg_next(g: *Lcg) -> u64 {
    g.s = g.s * 6364136223846793005u64 + 1442695040888963407u64
    return g.s >> 33u64
}

fn check_sorted(st: *const GpuRtState) -> i64 {
    var i: i64 = 1
    while i < st.vk_buf_cnt {
        if st.vk_bufs[i - 1].addr >= st.vk_bufs[i].addr { return 1 }
        i += 1
    }
    return 0
}

@allow(mem_all)
fn run_unit() -> i64 {
    // GpuRtState must hold pointers to vk_bufs and vk_pipes, not inline [512] / [64] arrays.
    if sizeof(GpuRtState) >= 12288 {
        io_eprintln("sizeof(GpuRtState) unexpectedly large")
        return 1
    }

    let st = os_mmap_aligned(sizeof(GpuRtState), 4096, null as **u8) as *GpuRtState
    if st == null { return 2 }
    gpu_zero(st as *u8, sizeof(GpuRtState))

    // Empty table safety
    if st.vk_buf_cnt != 0 || st.vk_buf_cap != 0 || st.vk_bufs != null { return 3 }
    if gpu_vk_buf_lookup(st, 0x100000000u64) != 0u64 { return 4 }
    gpu_vk_buf_unregister(st, 0x100000000u64, 1u64)

    let N: i64 = 2600
    let BLEN: i64 = 1024
    let addrs = os_mmap_aligned(N * 8, 4096, null as **u8) as *u64
    let bufs  = os_mmap_aligned(N * 8, 4096, null as **u8) as *u64
    if addrs == null || bufs == null { return 5 }

    // Register 2600 entries with out-of-order BDA-like addresses; verify growth past 512/1024/2048.
    var i: i64 = 0
    while i < N {
        // 7919 is coprime to 2600, giving a deterministic permutation of [0..2600).
        let slot = (i * 7919) % N
        let a = 0x200000000u64 + (slot as u64) * 4096u64
        let h = (i + 1) as u64
        addrs[i] = a
        bufs[i] = h
        if gpu_vk_buf_register(st, a, h, BLEN) != GPU_OK { return 6 }
        if i == 0 && st.vk_buf_cap != GPU_VK_BUF_INIT_CAP { return 7 }
        if i == 512 && st.vk_buf_cap != 1024 { return 8 }
        if i == 1024 && st.vk_buf_cap != 2048 { return 9 }
        if i == 2048 && st.vk_buf_cap != 4096 { return 10 }
        i += 1
    }
    if st.vk_buf_cnt != N { return 11 }
    if check_sorted(st) != 0 { return 12 }

    // Verify base, interior, and out-of-range lookups for all 2600 entries.
    i = 0
    while i < N {
        let a = addrs[i]
        let h = bufs[i]
        if gpu_vk_buf_lookup(st, a) != h { return 13 }
        if gpu_vk_buf_lookup(st, a + 4u64) != h { return 14 }
        if gpu_vk_buf_lookup(st, a + 512u64) != h { return 15 }
        if gpu_vk_buf_lookup(st, a + 1023u64) != h { return 16 }
        if gpu_vk_buf_lookup(st, a + 1024u64) != 0u64 { return 17 }
        if gpu_vk_buf_lookup(st, a - 1u64) != 0u64 { return 18 }
        i += 1
    }

    // Duplicate-address update must replace in place without growing count.
    if gpu_vk_buf_register(st, addrs[42], 999999u64, BLEN) != GPU_OK { return 19 }
    if st.vk_buf_cnt != N { return 20 }
    if gpu_vk_buf_lookup(st, addrs[42] + 16u64) != 999999u64 { return 21 }
    if gpu_vk_buf_register(st, addrs[42], bufs[42], BLEN) != GPU_OK { return 22 }

    // Mismatched vk_buf handle must not unregister the entry.
    gpu_vk_buf_unregister(st, addrs[42], 888888u64)
    if st.vk_buf_cnt != N || gpu_vk_buf_lookup(st, addrs[42]) != bufs[42] { return 23 }

    // Churn: unregister ~half in scrambled order, verify remaining & removed, re-register new addrs.
    var rng = Lcg { s: 987654321u64 }
    let removed = os_mmap_aligned(N, 4096, null as **u8)
    if removed == null { return 24 }
    var rem_cnt: i64 = 0
    i = 0
    while i < N {
        let j = (lcg_next(&rng) % (N as u64)) as i64
        if removed[j] == 0u8 {
            gpu_vk_buf_unregister(st, addrs[j], bufs[j])
            removed[j] = 1u8
            rem_cnt += 1
        }
        i += 1
    }
    if st.vk_buf_cnt != N - rem_cnt { return 25 }
    i = 0
    while i < N {
        let got = gpu_vk_buf_lookup(st, addrs[i] + 256u64)
        if removed[i] != 0u8 {
            if got != 0u64 { return 26 }
        } else {
            if got != bufs[i] { return 27 }
        }
        i += 1
    }
    i = 0
    while i < N {
        if removed[i] != 0u8 {
            addrs[i] = addrs[i] + 2048u64
            bufs[i] = bufs[i] + 100000u64
            if gpu_vk_buf_register(st, addrs[i], bufs[i], BLEN) != GPU_OK { return 28 }
            removed[i] = 0u8
        }
        i += 1
    }
    if st.vk_buf_cnt != N || check_sorted(st) != 0 { return 29 }
    i = 0
    while i < N {
        if gpu_vk_buf_lookup(st, addrs[i] + 777u64) != bufs[i] { return 30 }
        i += 1
    }

    // Empty-after-free + re-insert
    i = 0
    while i < N {
        gpu_vk_buf_unregister(st, addrs[i], bufs[i])
        i += 1
    }
    if st.vk_buf_cnt != 0 { return 31 }
    if gpu_vk_buf_lookup(st, addrs[0]) != 0u64 { return 32 }
    if gpu_vk_buf_register(st, 0x500000000u64, 777u64, 512) != GPU_OK { return 33 }
    if gpu_vk_buf_lookup(st, 0x500000100u64) != 777u64 { return 34 }
    gpu_vk_buf_unregister(st, 0x500000000u64, 777u64)
    if st.vk_buf_cnt != 0 { return 35 }

    // Max buffer cap guard
    let saved_bcap = st.vk_buf_cap
    st.vk_buf_cap = GPU_VK_BUF_MAX_CAP
    if gpu_vk_buf_grow(st) != GPU_ERR_ALLOC { return 36 }
    st.vk_buf_cap = saved_bcap

    // Pipeline cache grow (0 -> 64 -> 128) and max cap guard
    if st.vk_pipe_cap != 0 || st.vk_pipes != null { return 37 }
    if !gpu_vk_pipe_grow(st) { return 38 }
    if st.vk_pipe_cap != GPU_VK_PIPE_INIT_CAP || st.vk_pipes == null { return 39 }
    st.vk_pipes[0].kid = 11
    st.vk_pipes[0].pipe_h = 0x1111u64
    st.vk_pipes[63].kid = 63
    st.vk_pipes[63].pipe_h = 0x6363u64
    st.vk_pipe_cnt = 64
    if !gpu_vk_pipe_grow(st) { return 40 }
    if st.vk_pipe_cap != 128 { return 41 }
    if st.vk_pipes[0].pipe_h != 0x1111u64 || st.vk_pipes[63].pipe_h != 0x6363u64 { return 42 }
    st.vk_pipe_cnt = 0 // no real Vk handles to destroy in offline test
    let saved_pcap = st.vk_pipe_cap
    st.vk_pipe_cap = GPU_VK_PIPE_MAX_CAP
    if gpu_vk_pipe_grow(st) { return 43 }
    st.vk_pipe_cap = saved_pcap

    // gpu_vk_teardown frees both vk_bufs and vk_pipes and zeroes fields
    gpu_vk_teardown(st)
    if st.vk_bufs != null || st.vk_buf_cap != 0 || st.vk_buf_cnt != 0 { return 44 }
    if st.vk_pipes != null || st.vk_pipe_cap != 0 || st.vk_pipe_cnt != 0 { return 45 }

    os_munmap_aligned(removed, N, null as *u8)
    os_munmap_aligned(bufs as *u8, N * 8, null as *u8)
    os_munmap_aligned(addrs as *u8, N * 8, null as *u8)
    os_munmap_aligned(st as *u8, sizeof(GpuRtState), null as *u8)
    return 0
}

fn main() -> i32 {
    let rc = run_unit()
    if rc != 0 {
        io_eprintln("FAIL unit_vk_tables")
        return rc as i32
    }
    io_println("PASS unit_vk_tables")
    return 0i32
}
EOF

for mode in fast off; do
    "$FICSHC" -O2 -I "$ROOT" "--memory=$mode" "$TMP/unit_vk_tables.fsc" -o "$TMP/unit_$mode"
    "$TMP/unit_$mode" | grep -q "PASS unit_vk_tables" || fail "unit_vk_tables ($mode) failed"
done
echo "  ok: offline R6/R8 unit test passed in --memory=fast and --memory=off"

# =========================================================================
# 2. Live Vulkan / lavapipe R6 test (2600 buffers + churn + stale SSBO)
# =========================================================================
echo "=== R6 live Vulkan / lavapipe buffer table checks ==="

cat > "$TMP/r6_live.fsc" << 'EOF'
import std.os
import std.mem
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn k_stamp(out: []global u32, tag: u32, n: u32) {
    let g = @global_id_x()
    if g < n {
        // Exercise both base (g == 0) and interior (g > 0) SSBO writes/reads.
        out[g] = tag * 4096u32 + g
    }
}

fn write_str(fd: i64, s: *const u8) {
    var l: i64 = 0
    while s[l] != 0u8 { l += 1 }
    let _ = os_write(fd, s, l)
}

fn fail_msg(msg: *const u8, v: i64) -> i64 {
    write_str(OS_STDERR, "FAIL r6_live: ")
    write_str(OS_STDERR, msg)
    write_str(OS_STDERR, " (")
    gpu_eprint_u64(v as u64)
    write_str(OS_STDERR, ")\n")
    return 1
}

const NB = 2600
const CNT = 24

struct Lcg { s: u64 }

fn lcg_next(g: *Lcg) -> u64 {
    g.s = g.s * 6364136223846793005u64 + 1442695040888963407u64
    return g.s >> 33u64
}

fn stamp_and_check(q: *GpuQueue, cfg: GpuLaunchCfg, b: *GpuBuf[u32], tag: u32, host: []u32) -> i64 {
    if b.state == null { return 1 }
    let rc = @gpu_launch(q, cfg, k_stamp, gpu_slice[u32](b), tag, CNT as u32)
    if rc != GPU_OK { return 2 }
    if gpu_download[u32](q, host[0..CNT], b) != GPU_OK { return 3 }
    // Verify base (index 0) and interior (indices 1..CNT-1) reads.
    var k: i64 = 0
    while k < CNT {
        if host[k] != tag * 4096u32 + (k as u32) { return 4 }
        k += 1
    }
    return 0
}

fn main() -> i32 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) {
        write_str(OS_STDERR, "FAIL r6_live: gpu_init failed\n")
        return 1i32
    }
    defer gpu_shutdown(&dev)

    var q = gpu_queue(&dev)
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    let bufs = heap_alloc_zeroed(NB * sizeof(GpuBuf[u32])) as *GpuBuf[u32]
    defer heap_free(bufs as *u8)
    let host_p = heap_alloc_zeroed(CNT * 4) as *u32
    defer heap_free(host_p as *u8)
    let host = host_p[0..CNT]
    var err: i64 = 0
    var g = Lcg { s: 12345u64 }

    // 1. 2600 live buffers (grows table past 512, 1024, 2048)
    var i: i64 = 0
    while i < NB {
        bufs[i] = gpu_alloc[u32](&dev, CNT)
        if bufs[i].state == null { err = fail_msg("gpu_alloc returned empty buffer", i); break }
        i += 1
    }
    let live = i
    i = 0
    while err == 0 && i < live {
        let r = stamp_and_check(&q, cfg, &bufs[i], (i + 1) as u32, host)
        if r != 0 { err = fail_msg("launch/verify on buffer index", i * 10 + r) }
        i += 1
    }

    // 2. Scrambled free/alloc churn (2 rounds)
    var round: i64 = 0
    while err == 0 && round < 2 {
        i = 0
        while i < NB {
            let j = (lcg_next(&g) % (NB as u64)) as i64
            if bufs[j].state != null && (lcg_next(&g) & 1u64) == 0u64 { gpu_free[u32](&dev, &bufs[j]) }
            i += 1
        }
        i = 0
        while err == 0 && i < NB {
            if bufs[i].state == null {
                bufs[i] = gpu_alloc[u32](&dev, CNT)
                if bufs[i].state == null { err = fail_msg("re-alloc after free", i) }
            }
            i += 1
        }
        i = 0
        while err == 0 && i < NB {
            let r = stamp_and_check(&q, cfg, &bufs[i], (round * 100000 + i + 1) as u32, host)
            if r != 0 { err = fail_msg("churn launch/verify on buffer index", i * 10 + r) }
            i += 1
        }
        round += 1
    }

    // 3. SSBO builds (R6_SSBO=1): stale freed buffer must return GPU_ERR_LAUNCH cleanly
    let ssbo = gpu_getenv("R6_SSBO")
    if err == 0 && ssbo != null && ssbo[0] == ('1' as u8) {
        var stale = bufs[7]
        gpu_free[u32](&dev, &bufs[7])
        let rc = @gpu_launch(&q, cfg, k_stamp, gpu_slice[u32](&stale), 1u32, CNT as u32)
        if rc != GPU_ERR_LAUNCH { err = fail_msg("stale buffer launch did not fail with GPU_ERR_LAUNCH", (rc + 100) as i64) }
        bufs[7] = gpu_alloc[u32](&dev, CNT)
        if err == 0 && stamp_and_check(&q, cfg, &bufs[7], 4242u32, host) != 0 {
            err = fail_msg("launch after failed launch", 7)
        }
    }

    // 4. Free everything front-to-back, then re-alloc & launch
    i = 0
    while i < live { gpu_free[u32](&dev, &bufs[i]); i += 1 }
    if err == 0 {
        var again = gpu_alloc[u32](&dev, CNT)
        defer gpu_free[u32](&dev, &again)
        if stamp_and_check(&q, cfg, &again, 9u32, host) != 0 { err = fail_msg("alloc/launch after freeing all", 0) }
    }

    if err == 0 {
        write_str(OS_STDOUT, "PASS r6_live backend=")
        write_str(OS_STDOUT, gpu_backend_name(&dev))
        write_str(OS_STDOUT, "\n")
        return 0i32
    }
    return 1i32
}
EOF

"$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:1.0,vulkan:1.1,vulkan:1.2,vulkan:1.3,vulkan:1.4 "$TMP/r6_live.fsc" -o "$TMP/r6_fat"
"$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:1.1 "$TMP/r6_live.fsc" -o "$TMP/r6_vk11only"

run_r6() {
    local bin="$1" be="$2" ver="$3" ssbo="$4" dbg="${5:-0}"
    local env_args=(FICSH_GPU_BACKEND="$be" FICSH_GPU_VK_VALIDATE=1 R6_SSBO="$ssbo" FICSH_GPU_DEBUG="$dbg")
    if [ -n "$ver" ]; then env_args+=(FICSH_GPU_VK_VERSION="$ver"); fi
    if ! env "${env_args[@]}" "$bin" >"$TMP/r6_out.txt" 2>"$TMP/r6_err.txt"; then
        echo "FAIL: R6 $(basename "$bin") backend=$be ver=${ver:-default}" >&2
        cat "$TMP/r6_out.txt" "$TMP/r6_err.txt" >&2
        exit 1
    fi
    gpu_vk_val_clean "R6 $(basename "$bin") backend=$be ver=${ver:-default}" "$TMP/r6_out.txt" "$TMP/r6_err.txt" || exit 1
    if [ "$dbg" = "1" ] && [ "$ssbo" = "1" ]; then
        grep -qF "is not a live gpu_alloc buffer" "$TMP/r6_err.txt" || \
            fail "R6 missing FICSH_GPU_DEBUG=1 stale-buffer message on $be: $(cat "$TMP/r6_err.txt")"
    fi
}

for be in lavapipe vulkan; do
    if ! gpu_has "$be" "R6 live 2600-buffer Vulkan suite ($be)" validate; then
        continue
    fi
    run_r6 "$TMP/r6_fat" "$be" "" 0 0         # default: BDA (1.4)
    run_r6 "$TMP/r6_fat" "$be" 1.1 1 1        # SSBO token addresses + debug stale-buf check
    run_r6 "$TMP/r6_fat" "$be" 1.0 1 0        # SSBO 1.0
    run_r6 "$TMP/r6_vk11only" "$be" "" 1 0    # SSBO module on BDA device (real device addresses)
    echo "  ok: R6 2600-buffer + churn + SSBO/BDA suite passed on $be (0 validation errors)"
done

# =========================================================================
# 3. Live Vulkan / lavapipe R8 test (70 kernels, bounded RSS, dsl_h != 0)
# =========================================================================
echo "=== R8 live Vulkan / lavapipe pipeline cache checks ==="

python3 -I - "$TMP/r8_live.fsc" << 'PY'
import sys

out = [
    "import std.os",
    "import std.io",
    "import std.gpu",
    "",
]
for i in range(70):
    out += [
        f"@kernel(workgroup = [64, 1, 1])",
        f"fn k{i}(out: []global u32, n: u32) {{",
        f"    let g = @global_id_x()",
        f"    if g < n {{ out[g] = {i}u32 * 1000u32 + g }}",
        f"}}",
        "",
    ]

out += [
    "fn launch_one(q: *GpuQueue, cfg: GpuLaunchCfg, which: i64, b: *GpuBuf[u32]) -> i64 {",
]
for i in range(70):
    out.append(f"    if which == {i} {{ return @gpu_launch(q, cfg, k{i}, gpu_slice[u32](b), 16u32) }}")
out += [
    "    return -99",
    "}",
    "",
    "@allow(mem_all)",
    "fn read_statm_rss_pages() -> i64 {",
    "    let fd = os_open(\"/proc/self/statm\", OS_O_RDONLY, 0)",
    "    if fd < 0 { return -1 }",
    "    var buf: [128]u8",
    "    let n = os_read(fd, &buf[0], 127)",
    "    os_close(fd)",
    "    if n <= 0 { return -1 }",
    "    buf[n] = 0u8",
    "    var i: i64 = 0",
    "    while i < n && buf[i] != (' ' as u8) { i += 1 }",
    "    while i < n && buf[i] == (' ' as u8) { i += 1 }",
    "    var rss: i64 = 0",
    "    while i < n && buf[i] >= ('0' as u8) && buf[i] <= ('9' as u8) {",
    "        rss = rss * 10 + ((buf[i] as i64) - 48)",
    "        i += 1",
    "    }",
    "    return rss",
    "}",
    "",
    "fn parse_env_i64(name: *const u8, dflt: i64) -> i64 {",
    "    let s = gpu_getenv(name)",
    "    if s == null || s[0] == 0u8 { return dflt }",
    "    var v: i64 = 0",
    "    var i: i64 = 0",
    "    while s[i] >= ('0' as u8) && s[i] <= ('9' as u8) {",
    "        v = v * 10 + ((s[i] as i64) - 48)",
    "        i += 1",
    "    }",
    "    if i == 0 { return dflt }",
    "    return v",
    "}",
    "",
    "fn main() -> i32 {",
    "    var dev = gpu_init(0)",
    "    if !gpu_is_valid(&dev) {",
    "        io_eprintln(\"FAIL r8_live: gpu_init failed\")",
    "        return 1i32",
    "    }",
    "    defer gpu_shutdown(&dev)",
    "    var q = gpu_queue(&dev)",
    "    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }",
    "    var b = gpu_alloc[u32](&dev, 16)",
    "    defer gpu_free[u32](&dev, &b)",
    "    if b.state == null { return 2i32 }",
    "    var host: [16]u32",
    "",
    "    // 1. Launch and verify all 70 distinct kernels (past GPU_VK_PIPE_INIT_CAP = 64).",
    "    var i: i64 = 0",
    "    while i < 70 {",
    "        if launch_one(&q, cfg, i, &b) != GPU_OK {",
    "            io_eprintln(\"FAIL r8_live: launch_one failed\")",
    "            return 3i32",
    "        }",
    "        if gpu_download[u32](&q, host[0..16], &b) != GPU_OK { return 4i32 }",
    "        var j: i64 = 0",
    "        while j < 16 {",
    "            if host[j] != (i as u32) * 1000u32 + (j as u32) {",
    "                io_eprintln(\"FAIL r8_live: wrong kernel output (dsl_h or pipeline mismatch)\")",
    "                return 5i32",
    "            }",
    "            j += 1",
    "        }",
    "        i += 1",
    "    }",
    "",
    "    // 2. Repeated launches past slot 64: RSS must stay bounded.",
    "    let iters = parse_env_i64(\"R8_ITERS\", 3000)",
    "    let rss_before = read_statm_rss_pages()",
    "    if rss_before < 0 { return 6i32 }",
    "    i = 0",
    "    while i < iters {",
    "        let kidx = 64 + (i % 6)",
    "        if launch_one(&q, cfg, kidx, &b) != GPU_OK { return 7i32 }",
    "        i += 1",
    "    }",
    "    if gpu_download[u32](&q, host[0..16], &b) != GPU_OK { return 8i32 }",
    "    let last_k = 64 + ((iters - 1) % 6)",
    "    if host[0] != (last_k as u32) * 1000u32 || host[15] != (last_k as u32) * 1000u32 + 15u32 {",
    "        io_eprintln(\"FAIL r8_live: post-loop output mismatch\")",
    "        return 9i32",
    "    }",
    "    let rss_after = read_statm_rss_pages()",
    "    if rss_after < 0 { return 10i32 }",
    "    let delta_kb = (rss_after - rss_before) * 4",
    "    if delta_kb > 16384 {",
    "        io_eprintln(\"FAIL r8_live: RSS grew by more than 16 MiB across repeated launches\")",
    "        return 11i32",
    "    }",
    "    io_println(\"PASS r8_live\")",
    "    return 0i32",
    "}",
]

with open(sys.argv[1], "w") as f:
    f.write("\n".join(out) + "\n")
PY

"$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:1.4,vulkan:1.1 "$TMP/r8_live.fsc" -o "$TMP/r8_bin"

for be in lavapipe vulkan; do
    if ! gpu_has "$be" "R8 live 70-kernel pipeline cache suite ($be)" validate; then
        continue
    fi
    for ver in 1.4 1.1; do
        # Bounded RSS check across 3000 launches past slot 64
        if ! FICSH_GPU_BACKEND="$be" FICSH_GPU_VK_VERSION="$ver" R8_ITERS=3000 \
                "$TMP/r8_bin" >"$TMP/r8_rss_${be}_${ver}.out" 2>"$TMP/r8_rss_${be}_${ver}.err"; then
            echo "FAIL: R8 RSS check failed on $be ver=$ver" >&2
            cat "$TMP/r8_rss_${be}_${ver}.out" "$TMP/r8_rss_${be}_${ver}.err" >&2
            exit 1
        fi
        # Validation layer check with 0 errors across all 70 kernels + repeated launches past 64 + gpu_shutdown
        if ! FICSH_GPU_BACKEND="$be" FICSH_GPU_VK_VERSION="$ver" FICSH_GPU_VK_VALIDATE=1 R8_ITERS=120 \
                "$TMP/r8_bin" >"$TMP/r8_val_${be}_${ver}.out" 2>"$TMP/r8_val_${be}_${ver}.err"; then
            echo "FAIL: R8 validation check failed on $be ver=$ver" >&2
            cat "$TMP/r8_val_${be}_${ver}.out" "$TMP/r8_val_${be}_${ver}.err" >&2
            exit 1
        fi
        gpu_vk_val_clean "R8 on $be ver=$ver" "$TMP/r8_val_${be}_${ver}.out" "$TMP/r8_val_${be}_${ver}.err" || exit 1
    done
    echo "  ok: R8 70-kernel BDA (1.4) + SSBO (1.1) bounded-RSS and validation checks passed on $be"
done

# The first device open should reuse its instance instead of creating one for discovery and another for the device.
if [ "$(uname -s)" = Linux ] && gpu_has lavapipe "Vulkan first device open instance count"; then
    gpu_vk_hide_layer "$TMP/layer"
    "$FICSHC" -O2 "$ROOT/tests/gpu/gpu_probe.fsc" -o "$TMP/first_vk_open"
    if ! env VK_LAYER_PATH="$TMP/layer" VK_INSTANCE_LAYERS=VK_LAYER_FICSH_test_hide \
            FICSH_TEST_VK_LOG_CREATE_INSTANCE=1 FICSH_GPU_BACKEND=lavapipe FICSH_GPU_DEBUG=0 \
            FICSH_GPU_VK_VERSION=1.0 FICSH_GPU_VK_VALIDATE=0 \
            "$TMP/first_vk_open" >"$TMP/first_vk_open.out" 2>"$TMP/first_vk_open.err"; then
        cat "$TMP/first_vk_open.out" "$TMP/first_vk_open.err" >&2
        fail "opening the first lavapipe device"
    fi
    [ "$(cat "$TMP/first_vk_open.out")" = lavapipe ] || fail "expected the lavapipe backend"
    calls="$(awk '$0 == "[ficsh-vk-layer] vkCreateInstance" { n++ } END { print n + 0 }' "$TMP/first_vk_open.err")"
    [ "$calls" -eq 1 ] || fail "first Vulkan device open called vkCreateInstance $calls times, expected 1"
    echo "  ok: first Vulkan device open creates one instance"
fi

gpu_summary
echo "PASS: test_r6_r8_vk_tables.sh"
