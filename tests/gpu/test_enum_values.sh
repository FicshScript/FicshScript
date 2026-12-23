#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# Enums whose variants carry values in kernels: built, matched and passed on by `try` in helpers, read from a buffer and passed as a
# kernel parameter. Checked by spirv-val, the ISA simulators (AMD, NVIDIA) and live runs.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

SRC="$WORK/enum_values.fsc"
cat > "$SRC" << 'EOF'
import std.gpu

enum Cmd: u32 { Set(i32), Add(i32, i32), Keep }
enum Opt[T]: u32 { Some(T), None }

fn half(x: i32) -> Opt[i32] {
    if (x & 1) == 0 { return Opt.Some(x / 2) }
    return Opt.None
}

fn pick(t: u32) -> Cmd {
    if t % 3u32 == 0u32 { return Cmd.Set(t as i32) }
    if t % 3u32 == 1u32 { return Cmd.Add(t as i32, 100) }
    return Cmd.Keep
}

enum Res: u32 { Ok(i32), Err(i32) }

fn even(x: i32) -> Res {
    if (x & 1) == 0 { return Res.Ok(x) }
    return Res.Err(x)
}

fn even_twice(x: i32) -> Res {
    let a = try even(x)
    let b = try even(a / 2)
    return Res.Ok(b)
}

fn eval(c: Cmd, old: i32) -> i32 {
    match c {
        Cmd.Set(v) => { return v }
        Cmd.Add(a, b) => { return old + a * b }
        Cmd.Keep => { return old }
    }
}

@kernel(workgroup = [64, 1, 1])
fn run(out: []global i32, cmds: []const global Cmd, last: Cmd) {
    let t = @global_id_x()
    if t < 64u32 {
        var v = eval(cmds[t], 7)
        v = eval(pick(t), v)
        match half(v) { Opt.Some(h) => { v = h } Opt.None => { v = -v } }
        match even_twice(v) { Res.Ok(a) => { v = a * 3 } Res.Err(e) => { v = e - 1000 } }
        out[t] = eval(last, v)
    }
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 0 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    let n: i64 = 64
    var d_out = gpu_alloc[i32](&dev, n)
    defer gpu_free[i32](&dev, &d_out)
    var d_in = gpu_alloc[Cmd](&dev, n)
    defer gpu_free[Cmd](&dev, &d_in)
    var h_in: [64]Cmd
    var h_out: [64]i32
    for i in 0..n {
        if i % 4 == 0 { h_in[i] = Cmd.Keep }
        else if i % 4 == 1 { h_in[i] = Cmd.Set(1000 + i as i32) }
        else { h_in[i] = Cmd.Add(i as i32, 3) }
    }
    let last = Cmd.Add(2, 5)
    if gpu_upload[Cmd](&q, &d_in, h_in[..]) != GPU_OK { return 1 }
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    if @gpu_launch(&q, cfg, run, gpu_slice[i32](&d_out), gpu_slice[Cmd](&d_in), last) != GPU_OK { return 2 }
    if gpu_download[i32](&q, h_out[..], &d_out) != GPU_OK { return 3 }
    // The host runs the same functions.
    for i in 0..n {
        var v = eval(h_in[i], 7)
        v = eval(pick(i as u32), v)
        match half(v) { Opt.Some(h) => { v = h } Opt.None => { v = -v } }
        match even_twice(v) { Res.Ok(a) => { v = a * 3 } Res.Err(e) => { v = e - 1000 } }
        if h_out[i] != eval(last, v) { return 4 }
    }
    return 0
}
EOF

# 1. Every backend verifies its own output; spirv-val checks the Vulkan module.
for tgt in vulkan:1.4 amd:gfx1101 amd:gfx90a nvidia:sm_89 nvidia-ptx:sm_89; do
    "$FICSHC" -O2 "--gpu=$tgt" --gpu-emit-only --gpu-emit-dir="$WORK/art" --debug-gpu=verify "$SRC" > "$WORK/log" 2>&1 || { cat "$WORK/log"; exit 1; }
done
echo "  ok: kernels with enum values compile and verify on all backends"
if gpu_tool spirv "spirv-val of the enum kernel"; then
    spirv-val --target-env vulkan1.4 "$WORK/art/run.spv"
    echo "  ok: spirv-val"
fi

# 2. ISA simulators.
python3 -I - "$ROOT/tools" "$FICSHC" "$SRC" "$WORK" << 'PY'
import os, struct, sys
tools, ficshc, src, work = sys.argv[1:5]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R

N = 64
SET, ADD, KEEP = 0, 1, 2
def ev(c, old):
    return c[1] if c[0] == SET else old + c[1] * c[2] if c[0] == ADD else old
cmds = [(KEEP, 0, 0) if i % 4 == 0 else (SET, 1000 + i, 0) if i % 4 == 1 else (ADD, i, 3) for i in range(N)]
last = (ADD, 2, 5)
exp = []
for t in range(N):
    v = ev(cmds[t], 7)
    v = ev([(SET, t, 0), (ADD, t, 100), (KEEP, 0, 0)][t % 3], v)
    v = v // 2 if v % 2 == 0 else -v
    if v % 2 == 0: v = v // 2 * 3 if v // 2 % 2 == 0 else v // 2 - 1000
    else: v -= 1000
    exp.append(ev(last, v))
for backend, tgt in (("amd", "gfx1101"), ("nvidia", "sm_89")):
    bpath = R.compile_gpu(ficshc, f"{backend}:{tgt}", src, os.path.join(work, f"sim_{backend}"))
    mem = R.make_mem(backend)
    p_out = mem.alloc(N * 4, tag="out")
    p_in = mem.alloc(N * 12, b"".join(struct.pack("<Iii", *c) for c in cmds), tag="cmds")
    p_trap = mem.alloc(64, b"\x00" * 64, tag="trap")
    args = R.pack_slice(p_out, N) + R.pack_slice(p_in, N) + struct.pack("<Iii", *last)
    R.run_bin(backend, bpath, "run", (1, 1, 1), (64, 1, 1), mem, args, trap_addr=p_trap, has_traps=True)
    got = list(struct.unpack(f"<{N}i", mem.read_bytes(p_out, N * 4)))
    assert got == exp, f"{backend}:{tgt} mismatch: {got[:8]} != {exp[:8]}"
print("  ok: simulated on amd:gfx1101 and nvidia:sm_89")
PY

# 3. Live runs.
"$FICSHC" -O2 --gpu=amd:gfx1101,vulkan:1.4 "$SRC" -o "$WORK/bin"
for pair in "amd:native AMD" "vulkan:Vulkan hardware" "lavapipe:lavapipe"; do
    bk="${pair%%:*}"; nm="${pair#*:}"
    if gpu_has "$bk" "live enum kernel ($nm)"; then
        FICSH_GPU_BACKEND="$bk" "$WORK/bin"
        echo "  ok: live run on $nm"
    fi
done

gpu_summary
