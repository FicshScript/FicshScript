#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
#
# R3 regression suite: GpuDevice tracked as a linear resource ("gpu_device"):
#   1. Static compile-time checks (leak, conditional leak, use-after-shutdown,
#      double-shutdown, wrong defer order, valid defer/explicit patterns,
#      JSON diagnostics with relatedLine, --memory=off|fast|strict parity,
#      @allow(mem_resource) / -Wno-mem-resource suppression, std/gpu.fsc lint).
#   2. Hardware-free struct-handle runtime tracking across all 7 --memory modes.
#   3. Live GPU / lavapipe leak detection (--no-mem-audit -> exit 134 +
#      "GPU device from gpu_init: gpu_shutdown was never called") and clean
#      SAXPY across all 7 --memory modes.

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
# 1. Static compile-time checks (no GPU needed)
# =========================================================================
echo "=== R3 static checks ==="

cat > "$TMP/leak1.fsc" << 'EOF'
import std.gpu
import std.io
fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) {
        io_eprintln("no GPU device found")
        return 1
    }
    io_eprintln("got device")
    return 0
}
EOF

if "$FICSHC" --check -I "$ROOT" "$TMP/leak1.fsc" 2> "$TMP/leak1.err"; then
    fail "leak1.fsc compiled unexpectedly"
fi
grep -qF "definite resource leak (GPU device from gpu_init is never passed to gpu_shutdown before return)" "$TMP/leak1.err" ||
    fail "missing GPU-specific leak diagnostic: $(cat "$TMP/leak1.err")"
grep -qF "(allocation/free at line 4)" "$TMP/leak1.err" ||
    fail "missing gpu_init line number (line 4): $(cat "$TMP/leak1.err")"
echo "  ok: unclosed GpuDevice reports compile-time leak pointing at gpu_init line"

# Same static error across --memory=off, --memory=fast, --memory=strict
for m in off fast strict; do
    if "$FICSHC" --check -I "$ROOT" "--memory=$m" "$TMP/leak1.fsc" 2> "$TMP/leak1_${m}.err"; then
        fail "leak1.fsc compiled unexpectedly under --memory=$m"
    fi
    grep -qF "GPU device from gpu_init is never passed to gpu_shutdown before return" "$TMP/leak1_${m}.err" ||
        fail "missing GPU leak message under --memory=$m: $(cat "$TMP/leak1_${m}.err")"
done
echo "  ok: compile-time leak error consistent across --memory=off/fast/strict"

# JSON diagnostics: severity, code, file, line, relatedLine, message
"$FICSHC" --check -I "$ROOT" --diagnostics=json "$TMP/leak1.fsc" > "$TMP/leak1.json" 2> "$TMP/leak1.jerr" || true
python3 -I - "$TMP/leak1.json" << 'PYEOF'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
assert len(rows) == 1, rows
d = rows[0]
assert d["severity"] == "error", d
assert d["code"] == "mem_resource", d
assert d["file"].endswith("leak1.fsc"), d
assert d["line"] == 10, d
assert d["relatedLine"] == 4, d
assert "GPU device from gpu_init is never passed to gpu_shutdown before return" in d["message"], d
PYEOF
echo "  ok: --diagnostics=json emits code=mem_resource, file, line=10, relatedLine=4"

# Conditional shutdown -> warning ("potential resource leak ... may skip gpu_shutdown")
cat > "$TMP/bad_cond.fsc" << 'EOF'
import std.gpu
fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 1 }
    var caps: GpuDeviceCaps
    let _ = gpu_device_caps(&dev, &caps)
    if caps.api_major > 1000i32 { gpu_shutdown(&dev) }
    return 0
}
EOF
"$FICSHC" --check -I "$ROOT" "$TMP/bad_cond.fsc" 2> "$TMP/bad_cond.err"
grep -qF "potential resource leak on some control-flow path (GPU device from gpu_init may skip gpu_shutdown)" "$TMP/bad_cond.err" ||
    fail "missing GPU potential leak warning: $(cat "$TMP/bad_cond.err")"
echo "  ok: conditional shutdown emits GPU-specific potential leak warning"

# Use-after-shutdown
cat > "$TMP/bad_uaf.fsc" << 'EOF'
import std.gpu
fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 1 }
    gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    return 0
}
EOF
if "$FICSHC" --check -I "$ROOT" "$TMP/bad_uaf.fsc" 2> "$TMP/bad_uaf.err"; then
    fail "bad_uaf.fsc compiled unexpectedly"
fi
grep -qF "use-after-close of released resource handle" "$TMP/bad_uaf.err" ||
    fail "missing use-after-close error: $(cat "$TMP/bad_uaf.err")"
echo "  ok: use-after-shutdown rejected statically"

# Double-shutdown
cat > "$TMP/bad_double.fsc" << 'EOF'
import std.gpu
fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 1 }
    gpu_shutdown(&dev)
    gpu_shutdown(&dev)
    return 0
}
EOF
if "$FICSHC" --check -I "$ROOT" "$TMP/bad_double.fsc" 2> "$TMP/bad_double.err"; then
    fail "bad_double.fsc compiled unexpectedly"
fi
grep -qF "definite double-release of resource handle" "$TMP/bad_double.err" ||
    fail "missing double-release error: $(cat "$TMP/bad_double.err")"
echo "  ok: double gpu_shutdown rejected statically"

# Wrong defer order: defer gpu_free before defer gpu_shutdown => shutdown runs first
cat > "$TMP/bad_defer_order.fsc" << 'EOF'
import std.gpu
fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 1 }
    var b = gpu_alloc[f32](&dev, 16)
    defer gpu_free(&dev, &b)
    defer gpu_shutdown(&dev)
    return 0
}
EOF
if "$FICSHC" --check -I "$ROOT" "$TMP/bad_defer_order.fsc" 2> "$TMP/bad_defer_order.err"; then
    fail "bad_defer_order.fsc compiled unexpectedly"
fi
grep -qF "use-after-close of released resource handle" "$TMP/bad_defer_order.err" ||
    fail "missing defer-order use-after-close error: $(cat "$TMP/bad_defer_order.err")"
echo "  ok: wrong defer order (gpu_free before gpu_shutdown) rejected statically"

# Valid defer order and explicit shutdown compile cleanly in off, fast, strict
cat > "$TMP/ok_defer.fsc" << 'EOF'
import std.gpu
fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 1 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var b = gpu_alloc[f32](&dev, 16)
    defer gpu_free(&dev, &b)
    return 0
}
EOF
for m in off fast strict; do
    "$FICSHC" --check -I "$ROOT" "--memory=$m" "$TMP/ok_defer.fsc" 2> "$TMP/ok_defer_${m}.err" ||
        fail "ok_defer.fsc failed under --memory=$m: $(cat "$TMP/ok_defer_${m}.err")"
    [ ! -s "$TMP/ok_defer_${m}.err" ] || fail "unexpected warning in ok_defer under $m: $(cat "$TMP/ok_defer_${m}.err")"
done
echo "  ok: correct defer order compiles cleanly with 0 warnings across off/fast/strict"

# Suppressions: @allow(mem_resource) and -Wno-mem-resource
cat > "$TMP/allow_attr.fsc" << 'EOF'
import std.gpu
@allow(mem_resource)
fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 1 }
    return 0
}
EOF
"$FICSHC" --check -I "$ROOT" "$TMP/allow_attr.fsc" 2> "$TMP/allow_attr.err" ||
    fail "@allow(mem_resource) failed: $(cat "$TMP/allow_attr.err")"
[ ! -s "$TMP/allow_attr.err" ] || fail "unexpected diagnostic with @allow(mem_resource): $(cat "$TMP/allow_attr.err")"

"$FICSHC" --check -I "$ROOT" -Wno-mem-resource "$TMP/leak1.fsc" 2> "$TMP/wno.err" ||
    fail "-Wno-mem-resource failed: $(cat "$TMP/wno.err")"
[ ! -s "$TMP/wno.err" ] || fail "unexpected diagnostic with -Wno-mem-resource: $(cat "$TMP/wno.err")"
echo "  ok: @allow(mem_resource) and -Wno-mem-resource suppress the static error"

# Lint check: every fn in std/gpu.fsc taking *GpuDevice / *const GpuDevice has a resource contract
# (allowlist: gpu_is_valid, gpu_vk_acquire_async_slot)
python3 -I - "$ROOT/std/gpu.fsc" << 'PYEOF'
import re, sys
src = open(sys.argv[1]).read()
allow = {"gpu_is_valid", "gpu_vk_acquire_async_slot"}
bad = []
for m in re.finditer(r'(?m)^fn\s+([A-Za-z0-9_]+)(?:\[[^\]]*\])?\s*\(([^)]*)\)', src):
    name, params = m.group(1), m.group(2)
    if re.search(r'\*(?:const\s+)?GpuDevice\b', params):
        if name in allow:
            continue
        if '@use_res("gpu_device")' not in params and '@release_res("gpu_device")' not in params:
            bad.append((name, params))
assert not bad, f"std/gpu.fsc functions missing gpu_device contract: {bad}"
PYEOF
echo "  ok: every public *GpuDevice/*const GpuDevice fn in std/gpu.fsc has a gpu_device contract"

# =========================================================================
# 2. Hardware-free struct-handle runtime test across all 7 --memory modes
# =========================================================================
echo "=== R3 hardware-free mock struct-handle runtime ==="

cat > "$TMP/mock_rt.fsc" << 'EOF'
import std.os
import std.io

struct Dev { state: *u8, backend: i64 }

@allow(mem_all)
fn dev_open(ok: i64) -> @acquire_res("mockdev", fail=false) Dev {
    var d: Dev
    d.state = null as *u8
    d.backend = 0
    if ok == 0 { return d }
    d.state = os_mmap_aligned(4096, 4096, null as **u8)
    d.backend = 1
    return d
}

@allow(mem_all)
fn dev_close(@release_res("mockdev") d: *Dev) {
    if d == null || d.state == null { return }
    os_munmap_aligned(d.state, 4096, null as *u8)
    d.state = null as *u8
    d.backend = 0
}

var g_a: Dev
var g_b: Dev
var g_c: Dev

fn main() -> i64 {
    g_a = dev_open(1)
    g_b = dev_open(1)
    g_c = dev_open(0)     // failed open: never reported
    dev_close(&g_a)
    dev_close(&g_a)       // second close of the same struct: no-op
    dev_close(&g_c)       // closing a failed handle: no-op
    io_eprintln("mock: g_b leaked")
    return 0
}
EOF

for m in off fast verified strict provenance tsan full; do
    "$FICSHC" -O2 -I "$ROOT" "--memory=$m" "$TMP/mock_rt.fsc" -o "$TMP/mock_rt_$m"
    set +e
    OUT="$("$TMP/mock_rt_$m" 2>&1)"
    RC=$?
    set -e
    if [ "$m" = "off" ]; then
        [ "$RC" -eq 0 ] || fail "mock_rt --memory=off exited $RC: $OUT"
        if printf '%s\n' "$OUT" | grep -q "leaked resource"; then
            fail "mock_rt --memory=off printed leak report: $OUT"
        fi
    else
        [ "$RC" -eq 134 ] || fail "mock_rt --memory=$m exited $RC (expected 134): $OUT"
        printf '%s\n' "$OUT" | grep -qF "1 unclosed handle(s):" ||
            fail "mock_rt --memory=$m expected 1 unclosed handle: $OUT"
        printf '%s\n' "$OUT" | grep -qF "leaked resource acquired at line 31" ||
            fail "mock_rt --memory=$m expected line 31 (g_b): $OUT"
        if printf '%s\n' "$OUT" | grep -qE "line (30|32)\b"; then
            fail "mock_rt --memory=$m falsely reported closed/failed handle: $OUT"
        fi
    fi
done
echo "  ok: mock struct-handle runtime passed all 7 --memory modes (off=0, checked=134 on g_b only)"

# =========================================================================
# 3. Live GPU / lavapipe tests (leak report + clean SAXPY in all 7 modes)
# =========================================================================
echo "=== R3 live device checks ==="

# Compile live test programs once (backend selected at runtime via FICSH_GPU_BACKEND)
"$FICSHC" -O2 -I "$ROOT" --no-mem-audit "$TMP/leak1.fsc" -o "$TMP/leak1_live"

cat > "$TMP/invalid_idx.fsc" << 'EOF'
import std.gpu
fn main() -> i64 {
    var dev = gpu_init(99)
    if gpu_is_valid(&dev) {
        gpu_shutdown(&dev)
        return 1
    }
    return 0
}
EOF
"$FICSHC" -O2 -I "$ROOT" --no-mem-audit "$TMP/invalid_idx.fsc" -o "$TMP/invalid_idx"

cat > "$TMP/saxpy_clean.fsc" << 'EOF'
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn saxpy_k(y: []global f32, x: []const global f32, a: f32, n: u32) {
    let i = @global_id_x()
    if i < n { y[i] = a * x[i] + y[i] }
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 1 }
    defer gpu_shutdown(&dev)

    let n: i64 = 128
    var hx: [128]f32
    var hy: [128]f32
    var i: i64 = 0
    while i < n {
        hx[i] = i as f32
        hy[i] = 1.0f32
        i += 1
    }

    var dx = gpu_alloc[f32](&dev, n)
    defer gpu_free[f32](&dev, &dx)
    var dy = gpu_alloc[f32](&dev, n)
    defer gpu_free[f32](&dev, &dy)

    var q = gpu_queue(&dev)
    if gpu_upload[f32](&q, &dx, hx[0..n]) != GPU_OK { return 2 }
    if gpu_upload[f32](&q, &dy, hy[0..n]) != GPU_OK { return 3 }

    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: 2u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    if @gpu_launch(&q, cfg, saxpy_k, gpu_slice[f32](&dy), gpu_const_slice[f32](&dx), 2.5f32, n as u32) != GPU_OK {
        return 4
    }
    if gpu_download[f32](&q, hy[0..n], &dy) != GPU_OK { return 5 }

    i = 0
    while i < n {
        if hy[i] != 2.5f32 * hx[i] + 1.0f32 { return 6 }
        i += 1
    }
    return 0
}
EOF
for m in off fast verified strict provenance tsan full; do
    "$FICSHC" -O2 -I "$ROOT" "--memory=$m" --gpu=vulkan:1.4,amd:gfx1101 "$TMP/saxpy_clean.fsc" -o "$TMP/saxpy_$m"
done

for LIVE_BE in lavapipe vulkan amd; do
    if ! gpu_has "$LIVE_BE" "R3 live GPU resource test ($LIVE_BE)"; then
        continue
    fi

    # Live leak with --no-mem-audit -> exit 134 + GPU device suffix, no std-line mmap leak
    set +e
    LEAK_OUT="$(FICSH_GPU_BACKEND="$LIVE_BE" "$TMP/leak1_live" 2>&1)"
    LEAK_RC=$?
    set -e
    [ "$LEAK_RC" -eq 134 ] || fail "live leak1 ($LIVE_BE) exited $LEAK_RC (expected 134): $LEAK_OUT"
    printf '%s\n' "$LEAK_OUT" | grep -qF "leaked resource acquired at line 4 (GPU device from gpu_init: gpu_shutdown was never called)" ||
        fail "live leak1 ($LIVE_BE) missing expected message: $LEAK_OUT"
    if printf '%s\n' "$LEAK_OUT" | grep -qF "unfreed allocation(s)"; then
        fail "live leak1 ($LIVE_BE) leaked internal GpuRtState mmap: $LEAK_OUT"
    fi
    echo "  ok: live --no-mem-audit leak ($LIVE_BE) exited 134 with GPU device message at line 4"

    # Invalid device index (gpu_init(99)) with --no-mem-audit -> exit 0, no leak report
    set +e
    INV_OUT="$(FICSH_GPU_BACKEND="$LIVE_BE" "$TMP/invalid_idx" 2>&1)"
    INV_RC=$?
    set -e
    [ "$INV_RC" -eq 0 ] || fail "invalid_idx ($LIVE_BE) exited $INV_RC: $INV_OUT"
    if printf '%s\n' "$INV_OUT" | grep -q "leak"; then
        fail "invalid_idx ($LIVE_BE) reported a leak: $INV_OUT"
    fi
    echo "  ok: failed gpu_init(99) produces no leak report ($LIVE_BE)"

    # Clean SAXPY across all 7 --memory modes
    for m in off fast verified strict provenance tsan full; do
        set +e
        SAX_OUT="$(FICSH_GPU_BACKEND="$LIVE_BE" "$TMP/saxpy_$m" 2>&1)"
        SAX_RC=$?
        set -e
        [ "$SAX_RC" -eq 0 ] || fail "saxpy_clean ($LIVE_BE, --memory=$m) exited $SAX_RC: $SAX_OUT"
        if printf '%s\n' "$SAX_OUT" | grep -q "leak"; then
            fail "saxpy_clean ($LIVE_BE, --memory=$m) printed leak: $SAX_OUT"
        fi
    done
    echo "  ok: clean SAXPY passed across all 7 --memory modes ($LIVE_BE)"
done

gpu_summary
echo "PASS: test_r3_gpu_resource.sh"
