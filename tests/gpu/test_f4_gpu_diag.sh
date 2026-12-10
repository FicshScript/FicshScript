#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# F4 (C2) regression suite: calls and operations that GPU code may not use are reported with
# file:line in user code, call chain from kernel, reason/cause/hint (text & JSON), exact column
# for direct @kernel string literals, consistency across --memory modes & -O levels, and F2
# non-first target variants.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
cd "$TMP"

fail() { echo "FAIL: $*"; exit 1; }

# 1. A heap allocation in a helper: located error on user call, call chain, cause note, and hint.
cat > heap.fsc << 'EOF'
import std.mem

fn h(n: i64) -> i64 {
    let p = heap_alloc(n)
    if p == null { return 0 }
    return 1
}

@kernel(workgroup = [64, 1, 1])
fn k(y: []global u32) {
    let i = @global_id_x()
    if h(16) == 0 { return }
    y[i] = 1u32
}

fn main() -> i64 { return 0 }
EOF
if "$FICSHC" --check -I "$ROOT" --gpu=vulkan:1.4 heap.fsc 2> heap.err; then fail "heap_alloc in a kernel was accepted"; fi
head -1 heap.err | grep -qF "ficshc error [heap.fsc:4]: 'heap_alloc' cannot be used in GPU code: it makes operating-system calls" ||
    fail "primary line: $(head -1 heap.err)"
grep -qF "note: kernel 'k' calls 'h' at heap.fsc:12" heap.err || fail "missing first call note"
grep -qF "note: 'h' calls 'heap_alloc' at heap.fsc:4" heap.err || fail "missing second call note"
grep -qE "^note: '[a-z_0-9]+' makes an operating-system call \(@syscall\) at std/" heap.err || fail "missing cause note"
grep -qF "allocate buffers on the host (gpu_alloc)" heap.err || fail "missing allocation hint"
grep -q "recursion" heap.err && fail "heap allocation was reported as recursion"
echo "  ok: heap_alloc in helper: located error, call chain, cause and hint"

# 2. Identical primary location and chain across --memory modes and -O levels.
for m in "--memory=off" "--memory=fast" "--memory=full" "-O0" "-O3"; do
    "$FICSHC" --check $m --gpu=vulkan:1.4 heap.fsc 2> heap.m.err && fail "accepted with $m"
    head -1 heap.m.err | grep -qF "heap.fsc:4]: 'heap_alloc' cannot be used in GPU code" || fail "primary line with $m: $(head -1 heap.m.err)"
    grep -qF "note: kernel 'k' calls 'h' at heap.fsc:12" heap.m.err || fail "chain differs with $m"
done
echo "  ok: same primary location and chain under --memory=off/fast/full, -O0, -O3"

# 3. JSON: code, file, line, callChain, cause.
"$FICSHC" --check --diagnostics=json --gpu=vulkan:1.4 heap.fsc > heap.json || true
python3 -I - heap.json << 'EOF'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
assert len(rows) == 1, rows
d = rows[0]
assert d["severity"] == "error" and d["code"] == "gpu_host_only", d
assert d["file"].endswith("heap.fsc") and d["line"] == 4, d
assert "'heap_alloc' cannot be used in GPU code" in d["message"], d
chain = d["callChain"]
assert [c["caller"] for c in chain[:2]] == ["k", "h"], chain
assert [c["callee"] for c in chain[:2]] == ["h", "heap_alloc"], chain
assert chain[0]["line"] == 12 and chain[1]["line"] == 4, chain
assert d["cause"]["kind"] == "syscall" and d["cause"]["file"].endswith("std/os.fsc"), d["cause"]
EOF
echo "  ok: --diagnostics=json carries code gpu_host_only, file, line, callChain and cause"

# 4. Multiple problems: sorted by line, count line, and --max-errors=1 honoured.
cat > multi.fsc << 'EOF'
var g_x: u32 = 5u32
fn rg() -> u32 { return g_x }
fn fr(n: u32) -> u32 {
    if n == 0u32 { return 0u32 }
    return fr(n - 1u32)
}

@kernel(workgroup = [64, 1, 1])
fn k(y: []global u32) {
    let i = @global_id_x()
    y[i] = rg() + fr(i)
}

fn main() -> i64 { return 0 }
EOF
"$FICSHC" --check --gpu=vulkan:1.4 multi.fsc 2> multi.err && fail "multi accepted"
grep -qF "ficshc error [multi.fsc:2]: cannot access host global variable 'g_x' from GPU code" multi.err || fail "global error"
grep -qF "ficshc error [multi.fsc:5]: recursion is not allowed in GPU code: 'fr' calls itself" multi.err || fail "recursion error"
grep -qF "ficshc: 2 error(s)" multi.err || fail "missing error count"
"$FICSHC" --check --max-errors=1 --gpu=vulkan:1.4 multi.fsc 2> multi1.err && fail "accepted"
[ "$(grep -c '^ficshc error' multi1.err)" = "1" ] || fail "--max-errors=1 printed more than one error"
echo "  ok: multiple problems sorted, counted, and --max-errors honoured"

# 5. Pure std.math helpers (min_i64, max_i64, clamp_f64) accepted across Vulkan/AMD/NVIDIA.
cat > ok.fsc << 'EOF'
import std.math

@device
fn dev(x: i64) -> i64 { return min_i64(x, 9) + max_i64(x, 1) }

@kernel(workgroup = [64, 1, 1])
fn k(y: []global i64, f: []global f64) {
    let i = @global_id_x()
    y[i] = dev(i as i64)
    f[i] = clamp_f64(f[i], 0.0, 1.0)
}

fn main() -> i64 { return 0 }
EOF
"$FICSHC" --check -I "$ROOT" --gpu=vulkan:1.4,amd:gfx1101,nvidia:sm_89 ok.fsc || fail "pure std.math helpers were rejected"
echo "  ok: pure std helpers (min_i64, max_i64, clamp_f64) are accepted"

# 6. Direct string literal in @kernel rejected with exact file:line:col; helper string literal
#    rejected with full call chain via gpu_check.
cat > direct.fsc << 'EOF'
extern "libc.so.6" fn abs(x: i32) -> i32

@kernel(workgroup = [64, 1, 1])
fn k(y: []global u32) {
    let i = @global_id_x()
    let r = abs(3)
    y[i] = 1u32
}

fn main() -> i64 { return 0 }
EOF
"$FICSHC" --check --gpu=vulkan:1.4 direct.fsc 2> direct.err && fail "direct extern accepted"
head -1 direct.err | grep -qE "^ficshc error \[direct.fsc:6:[0-9]+\]: cannot call host extern fn from GPU @kernel/@device code" || fail "direct extern: $(head -1 direct.err)"

cat > str.fsc << 'EOF'
@kernel(workgroup = [64, 1, 1])
fn k(y: []global u32) {
    let i = @global_id_x()
    let s = "abc"
    y[i] = s[1] as u32
}

fn main() -> i64 { return 0 }
EOF
for t in vulkan:1.4 amd:gfx1101 nvidia:sm_89 nvidia-ptx:sm_89; do
    "$FICSHC" --gpu=$t str.fsc -o str.bin 2> str.err && fail "string literal in @kernel accepted for $t"
    head -1 str.err | grep -qE "^ficshc error \[str\.fsc:4:14\]: string literals are not supported in GPU code" || fail "string literal ($t): $(head -1 str.err)"
done

cat > helper_str.fsc << 'EOF'
fn msg_byte() -> u8 {
    let s = "abc"
    return s[1]
}
@kernel(workgroup = [64, 1, 1])
fn k(y: []global u32) {
    let i = @global_id_x()
    y[i] = msg_byte() as u32
}
fn main() -> i64 { return 0 }
EOF
"$FICSHC" --check --gpu=amd:gfx1101 helper_str.fsc 2> hstr.err && fail "string literal in helper accepted"
head -1 hstr.err | grep -qF "ficshc error [helper_str.fsc:2]: string literals are not supported in GPU code" || fail "helper str: $(head -1 hstr.err)"
grep -qF "note: kernel 'k' calls 'msg_byte' at helper_str.fsc:8" hstr.err || fail "missing call chain for helper str"
echo "  ok: direct @kernel string literals rejected at exact col; helper string literals carry call chains"

# 7. F2 interaction: problem hidden inside non-first target branch is still caught by gpu_check.
cat > var_heap.fsc << 'EOF'
import std.mem
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn k(y: []global u32) {
    when gpu_backend == "amd" {
        let _p = heap_alloc(16)
    } else {
        if y.len > 0 { y[0] = 1u32 }
    }
}
fn main() -> i64 { return 0 }
EOF
"$FICSHC" --check -I "$ROOT" --gpu=vulkan:1.4,amd:gfx1101 var_heap.fsc 2> vh.err && fail "F2 target-1 heap_alloc accepted"
grep -qF "'heap_alloc' cannot be used in GPU code" vh.err || fail "F2 target-1 branch check: $(cat vh.err)"
echo "  ok: F2 non-first target branch validated by gpu_check_program"

gpu_summary
