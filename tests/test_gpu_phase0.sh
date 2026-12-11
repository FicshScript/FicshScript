#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
# for gpu_nv_verify_install: every NVIDIA compile below runs with --debug-gpu=verify
. "$ROOT/tests/gpu/gpu_env.sh"

echo "=== GPU Phase 0 Verification Suite (ficshc: $FICSHC) ==="

# 1. Support matrix & archetype registry invariants
python3 "$ROOT/tests/tools/check_gpu_support_matrix.py"
python3 "$ROOT/tests/tools/gen_arch_registry.py" --check

# 2. Frontend import firewall (G4)
if grep -rnE "^[[:space:]]*import[[:space:]]+(gpu_ir|gpu_opt|gpu_ra|amdgpu|nvgpu|spirv)\." "$ROOT/compiler/frontend/"; then
    echo "FAIL: frontend/ violated GPU import firewall"
    exit 1
fi
echo "  ok: G4 frontend import firewall intact"

# 3. Positive --check tests (address spaces, @kernel/@device/@host, when keys, contextual 'global', generics, for u32)
cat > "$TMP/pos_gpu.fsc" << 'EOF'
struct global {
    val: i64,
}

const TILE: u32 = 16u32

@host
fn host_helper(x: i64) -> i64 {
    return x + 1
}

@device
fn dev_scale(p: *global f32, idx: u32, s: f32) -> f32 {
    let q: *const global f32 = p
    return q[idx] * s
}

@kernel(workgroup = [16, 16, 1], subgroup_size = 32, max_threads = 256, min_blocks = 2, max_regs = 64, requires = [fp16, bda])
fn saxpy_k(a: []const global f32, b: []global f32, n: u32) {
    for k in 0u32..n {
        b[k] = dev_scale(b.ptr, k, 2.0f32) + a[k]
    }
    var priv_x: f32 = 1.0f32
    let pp: *private f32 = &priv_x
    *pp = 3.0f32

    var sub = a[0u32..4u32]
    for e in sub {
        let _ = e
    }
    when exec_domain == "device" {
        let _: i64 = 1
    }
}

@kernel(workgroup = [TILE, 1, 1])
fn generic_k[T](dst: []global T, src: []const global T, idx: u32) {
    let sp: *global T = dst.ptr + idx
    let cp: *const global T = src.ptr
    *sp = cp[idx]
}

fn use_contextual_struct_global(g: *global, cg: *const global) -> i64 {
    return g.val + cg.val
}

fn main() -> i64 {
    when gpu_backend == "amd" && gpu_arch == "gfx1101" && gpu_feature == "fp16" {
        let _: i64 = 42
    }
    when gpu_backend == "vulkan" && vulkan_version == "1.4" && gpu_feature == "expect_assume" {
        let _: i64 = 43
    }
    var g = global { val: 7 }
    let r = use_contextual_struct_global(&g, &g)
    return host_helper(r)
}
EOF

"$FICSHC" --check --gpu=amd:gfx1101 --gpu-trap=fast --gpu-sched=safe --debug-gpu=ir,verify "$TMP/pos_gpu.fsc"
"$FICSHC" --check --gpu=vulkan:1.4 --gpu-emit-only --gpu-emit-dir="$TMP" --gpu-trap=strict --gpu-sched=serial "$TMP/pos_gpu.fsc"
"$FICSHC" --check --gpu=nvidia:sm_89 --gpu-trap=off --gpu-sched=tuned "$TMP/pos_gpu.fsc"
echo "  ok: positive GPU --check & 5 canonical CLI flags accepted"

# 4. Reject invalid CLI flag values and non---check GPU compilation in Phase 0
if "$FICSHC" --check --gpu=invalid_vendor:xyz "$TMP/pos_gpu.fsc" 2>/dev/null; then
    echo "FAIL: invalid --gpu accepted"; exit 1
fi
if "$FICSHC" --check --gpu-trap=bogus "$TMP/pos_gpu.fsc" 2>/dev/null; then
    echo "FAIL: invalid --gpu-trap accepted"; exit 1
fi
if "$FICSHC" --check --gpu-sched=bogus "$TMP/pos_gpu.fsc" 2>/dev/null; then
    echo "FAIL: invalid --gpu-sched accepted"; exit 1
fi
if "$FICSHC" --check --debug-gpu=bogus "$TMP/pos_gpu.fsc" 2>/dev/null; then
    echo "FAIL: invalid --debug-gpu accepted"; exit 1
fi
"$FICSHC" "$TMP/pos_gpu.fsc" -o "$TMP/pos_gpu_bin"
test -x "$TMP/pos_gpu_bin"
if "$FICSHC" --gpu=nvidia:sm_50 "$TMP/pos_gpu.fsc" -o "$TMP/should_fail" 2>"$TMP/p0_err.txt"; then
    echo "FAIL: legacy Maxwell --gpu=nvidia:sm_50 succeeded"; exit 1
fi
grep -q "minimum supported architecture is Pascal" "$TMP/p0_err.txt"
if "$FICSHC" --gpu=nvidia-ptx:sm_50 "$TMP/pos_gpu.fsc" -o "$TMP/should_fail2" 2>"$TMP/p0_err2.txt"; then
    echo "FAIL: legacy Maxwell --gpu=nvidia-ptx:sm_50 succeeded"; exit 1
fi
grep -q "minimum supported architecture is Pascal" "$TMP/p0_err2.txt"
"$FICSHC" --gpu=nvidia-ptx:sm_89 "$TMP/pos_gpu.fsc" -o "$TMP/pos_nv_ptx_bin"
test -x "$TMP/pos_nv_ptx_bin"
echo "  ok: CLI validation & unsupported GPU target gate"

# 5. Negative compile-time error suite
check_fail() {
    local name="$1"
    local expect="$2"
    local code="$3"
    printf '%s\n' "$code" > "$TMP/neg.fsc"
    if "$FICSHC" --check "$TMP/neg.fsc" 2>"$TMP/neg.err"; then
        echo "FAIL: negative test '$name' unexpectedly passed!"
        exit 1
    fi
    if ! grep -qiE "$expect" "$TMP/neg.err"; then
        echo "FAIL: negative test '$name' gave unexpected diagnostic:"
        cat "$TMP/neg.err"
        exit 1
    fi
}

check_fail "shared_to_global_assign" "type mismatch" '
@device fn bad(s: *shared f32) -> *global f32 {
    let g: *global f32 = s
    return g
}
fn main() -> i64 { return 0 }'

check_fail "shared_to_global_cast" "distinct GPU address spaces" '
@device fn bad(s: *shared f32) -> *global f32 {
    return s as *global f32
}
fn main() -> i64 { return 0 }'

check_fail "global_to_host_assign" "type mismatch" '
@device fn bad(g: *global f32) -> *f32 {
    let h: *f32 = g
    return h
}
fn main() -> i64 { return 0 }'

check_fail "ptr_sub_cross_as" "different address spaces" '
@device fn bad(g: *global f32, s: *shared f32) -> i64 {
    return g - s
}
fn main() -> i64 { return 0 }'

check_fail "null_to_shared" "type mismatch" '
@device fn bad() -> *shared f32 {
    let p: *shared f32 = null
    return p
}
fn main() -> i64 { return 0 }'

check_fail "shared_to_u64_cast" "cannot cast \*shared" '
@device fn bad(s: *shared f32) -> u64 {
    return s as u64
}
fn main() -> i64 { return 0 }'

check_fail "u64_to_shared_cast" "cannot cast integer to \*shared" '
@device fn bad(x: u64) -> *shared f32 {
    return x as *shared f32
}
fn main() -> i64 { return 0 }'

check_fail "kernel_non_void" "must return void" '
@kernel(workgroup = [1, 1, 1])
fn k() -> i64 { return 0 }
fn main() -> i64 { return 0 }'

check_fail "kernel_direct_call" "cannot call @kernel" '
@kernel(workgroup = [1, 1, 1]) fn k() {}
fn main() -> i64 { k(); return 0 }'

check_fail "host_calls_device" "cannot call @device" '
@device fn d() -> i64 { return 1 }
fn main() -> i64 { return d() }'

check_fail "device_calls_host" "cannot call @host" '
@host fn h() -> i64 { return 1 }
@device fn d() -> i64 { return h() }
fn main() -> i64 { return 0 }'

check_fail "device_calls_extern" "host extern fn" '
extern "libc.so.6" fn puts(s: *const u8) -> i32
@device fn d() { let _ = puts("hi") }
fn main() -> i64 { return 0 }'

check_fail "device_calls_syscall" "@syscall is not allowed" '
@device fn d() -> i64 { return @syscall(39) }
fn main() -> i64 { return 0 }'

check_fail "device_host_global_var" "host global variable" '
var g_host: i64 = 1
@device fn d() -> i64 { return g_host }
fn main() -> i64 { return 0 }'

check_fail "device_fn_ptr" "cannot take function pointer" '
@device fn d() -> i64 { return 1 }
fn main() -> i64 { let _ = d; return 0 }'

check_fail "device_indirect_call" "indirect function pointer calls" '
@device fn d(cb: fn() -> i64) -> i64 { return cb() }
fn main() -> i64 { return 0 }'

check_fail "gpu_direct_recursion" "recursion is not allowed" '
@device fn rec(n: i64) -> i64 { if n <= 0 { return 0 } return rec(n - 1) }
fn main() -> i64 { return 0 }'

check_fail "gpu_mutual_recursion" "recursion is not allowed" '
@device fn b(n: i64) -> i64 { if n <= 0 { return 0 } return a(n - 1) }
@device fn a(n: i64) -> i64 { return b(n - 1) }
fn main() -> i64 { return 0 }'

echo "  ok: 18/18 negative GPU domain & address-space diagnostics verified"

# 6. Runtime CPU tests: u32 indexing zero-extension, for u32 range loops, gpu_buf isolation, ir_copy_inst proof
cat > "$TMP/rt_u32_idx.fsc" << 'EOF'
fn idx_val(x: u32) -> u32 {
    return x + 1u32
}

fn main() -> i64 {
    var arr: [8]i64 = [10, 20, 30, 40, 50, 60, 70, 80]
    let sl = arr[0..8]
    // Wraparound arithmetic in u32 MUST zero-extend to u64=4, not carry upper bits
    let i: u32 = idx_val(0xFFFFFFFFu32 + 4u32)
    if arr[i] != 50 { return 1 }
    if sl[i] != 50 { return 2 }

    var sum: u32 = 0u32
    for k in 0u32..5u32 { sum += k }
    if sum != 10u32 { return 3 }

    var odd: u32 = 0u32
    for k in 1u32..10u32 by 2u32 { odd += k }
    if odd != 25u32 { return 4 }

    var rev_s: u32 = 0u32
    for k in 1u32..10u32 by 2u32 rev { rev_s = rev_s * 10u32 + k }
    if rev_s != 97531u32 { return 5 }
    return 0
}
EOF
"$FICSHC" -O2 --memory=fast "$TMP/rt_u32_idx.fsc" -o "$TMP/rt_u32_fast"
"$TMP/rt_u32_fast"
"$FICSHC" -O2 --memory=strict "$TMP/rt_u32_idx.fsc" -o "$TMP/rt_u32_strict"
"$TMP/rt_u32_strict"

cat > "$TMP/rt_u32_oob.fsc" << 'EOF'
fn main(argc: i64, argv: **u8) -> i64 {
    let _ = argv
    var arr: [4]i64 = [1, 2, 3, 4]
    let i: u32 = (argc as u32) + 3u32
    return arr[i]
}
EOF
"$FICSHC" -O2 --memory=fast "$TMP/rt_u32_oob.fsc" -o "$TMP/rt_u32_oob"
set +e
"$TMP/rt_u32_oob" 2>/dev/null
rc=$?
set -e
if [ "$rc" -ne 134 ]; then
    echo "FAIL: u32 OOB index exited with $rc instead of 134"; exit 1
fi
echo "  ok: u32 indexing zero-extension, bounds trap (134), and for u32 loops pass"

# 7. gpu_buf mem_rt isolation test (4 GiB VRAM byte size under --memory=strict & double-free trap)
cat > "$TMP/rt_gpubuf.fsc" << 'EOF'
import std.mem

fn fake_gpu_alloc(sz: i64) -> @alloc("gpu_buf") *u8 {
    let _ = sz
    // Return an opaque aligned handle-like value outside normal slab
    return 0x770000001000u64 as *u8
}

fn fake_gpu_free(@free("gpu_buf") p: *u8) {
    let _ = p
}

fn main() -> i64 {
    let p = fake_gpu_alloc(4294967296)
    let q = heap_alloc(64)
    q[0] = 42u8
    heap_free(q)
    fake_gpu_free(p)
    return 0
}
EOF
"$FICSHC" -O2 --memory=strict "$TMP/rt_gpubuf.fsc" -o "$TMP/rt_gpubuf"
"$TMP/rt_gpubuf"

cat > "$TMP/rt_gpubuf_dfree.fsc" << 'EOF'
fn fake_gpu_alloc(sz: i64) -> @alloc("gpu_buf") *u8 {
    let _ = sz
    return 0x770000002000u64 as *u8
}

fn fake_gpu_free(@free("gpu_buf") p: *u8) {
    let _ = p
}

fn main(argc: i64, argv: **u8) -> i64 {
    let _ = argv
    let p = fake_gpu_alloc(4294967296)
    fake_gpu_free(p)
    if argc > 0 { fake_gpu_free(p) }
    return 0
}
EOF
"$FICSHC" -O2 --no-mem-audit --memory=strict "$TMP/rt_gpubuf_dfree.fsc" -o "$TMP/rt_gpubuf_dfree"
set +e
"$TMP/rt_gpubuf_dfree" 2>/dev/null
rc=$?
set -e
if [ "$rc" -ne 134 ]; then
    echo "FAIL: gpu_buf double-free exited with $rc instead of 134"; exit 1
fi
echo "  ok: mem_rt gpu_buf isolation (4 GiB alloc/free + 134 double-free) passes"

# 8. ir_copy_inst / Nop proof regression (ifconv / switch)
cat > "$TMP/rt_proof_switch.fsc" << 'EOF'
import std.mem

@inline(never)
fn pick_ptr(sel: i64, a: *u8, b: *u8) -> *u8 {
    if sel > 0 { return b }
    return a
}

fn main(argc: i64, argv: **u8) -> i64 {
    let _ = argv
    let p = heap_alloc(16)
    if p == null { return 1 }
    let q = pick_ptr(argc, p, null as *u8)
    heap_free(p)
    // Dereferencing q MUST null-trap with 134, not inherit p's nonnull proof via if-conv
    return q[0] as i64
}
EOF
"$FICSHC" -O2 --memory=fast "$TMP/rt_proof_switch.fsc" -o "$TMP/rt_proof_switch"
set +e
"$TMP/rt_proof_switch" 2>/dev/null
rc=$?
set -e
if [ "$rc" -ne 134 ]; then
    echo "FAIL: ir_copy_inst proof test exited with $rc instead of 134"; exit 1
fi
echo "  ok: ir_copy_inst / Nop proof isolation regression test passes"

echo "=== All GPU Phase 0 checks PASSED ==="
