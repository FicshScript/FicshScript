#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# C1 (F2) regression suite: per-target `when gpu_backend / gpu_arch / gpu_feature / vulkan_version`
# IR variants, host `none` view, top-level & unknown-feature errors, target-0/target-N text & JSON
# notes, audit deduplication, fat-vs-single byte identity, 20-target ISA simulation, and live runs.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

DEEP="$WORK/when_deep.fsc"
cat > "$DEEP" << 'EOF'
import std.gpu

// Plain helper used by host code and kernel: host sees no GPU target, kernel sees its own.
fn tag_of() -> u32 {
    var t: u32 = 100u32
    when gpu_backend == "amd" { t = 101u32 }
    else when gpu_backend == "vulkan" { t = 103u32 }
    else when gpu_backend == "nvidia" { t = 102u32 }
    return t
}

fn wrap_tag() -> u32 { return tag_of() + 1000u32 }

@device fn wave_bits() -> u32 {
    var w: u32 = 0u32
    when gpu_feature == "wmma" { w = w | 1u32 }
    when gpu_feature == "coop_matrix" { w = w | 2u32 }
    when gpu_feature == "fp32_atomic_add_global" { w = w | 4u32 }
    when gpu_feature == "subgroup_rotate" { w = w | 8u32 }
    when gpu_feature == "fp64" { w = w | 16u32 }
    return w
}

@device fn pick[T](a: T, b: T) -> T {
    when gpu_backend == "amd" { return a }
    return b
}

@kernel(workgroup = [64, 1, 1])
fn probe(out: []global u32) {
    let i = @global_id_x()
    if i == 0u32 {
        out[0] = tag_of()
        out[1] = wrap_tag()
        out[2] = wave_bits()
        out[3] = pick[u32](7u32, 9u32)
    }
}

@kernel(workgroup = [64, 1, 1])
fn plain(out: []global u32) {
    let i = @global_id_x()
    if i == 0u32 { out[4] = 55u32 }
}

fn main() -> i64 {
    if tag_of() != 100u32 { return 11 }
    if wrap_tag() != 1100u32 { return 12 }

    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 0 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var d = gpu_alloc[u32](&dev, 64)
    defer gpu_free[u32](&dev, &d)
    var h: [64]u32
    for i in 0..64 { h[i] = 0u32 }
    if gpu_upload[u32](&q, &d, h[0..64]) != GPU_OK { return 13 }
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    if @gpu_launch(&q, cfg, probe, gpu_slice[u32](&d)) != GPU_OK { return 14 }
    if @gpu_launch(&q, cfg, plain, gpu_slice[u32](&d)) != GPU_OK { return 15 }
    if gpu_download[u32](&q, h[0..64], &d) != GPU_OK { return 16 }
    let bk = dev.backend
    if bk == GPU_BACKEND_AMD {
        if h[0] != 101u32 || h[1] != 1101u32 || h[3] != 7u32 || h[4] != 55u32 { return 21 }
    } else if bk == GPU_BACKEND_VULKAN {
        if h[0] != 103u32 || h[1] != 1103u32 || h[3] != 9u32 || h[4] != 55u32 { return 22 }
    }
    return 0
}
EOF

REPRO="$WORK/when_repro.fsc"
cat > "$REPRO" << 'EOF'
import std.gpu

@kernel(workgroup = [64, 1, 1])
fn tag(out: []global u32) {
    let i = @global_id_x()
    var v: u32 = 0u32
    when gpu_backend == "amd" { v = 1u32 }
    else when gpu_backend == "nvidia" { v = 2u32 }
    else when gpu_backend == "vulkan" { v = 3u32 }
    else { v = 9u32 }
    var a: u32 = 0u32
    when gpu_arch == "gfx1101" { a = 1101u32 }
    else when gpu_arch == "spirv" { a = 7u32 }
    var vv: u32 = 0u32
    when vulkan_version == "1.4" { vv = 14u32 }
    else when vulkan_version == "1.2" { vv = 12u32 }
    if i < 64u32 {
        if i == 0u32 { out[i] = v }
        if i == 1u32 { out[i] = a }
        if i == 2u32 { out[i] = vv }
    }
}

fn main() -> i64 {
    when gpu_backend != "none" { return 1 }
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 0 }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)
    var d = gpu_alloc[u32](&dev, 64)
    defer gpu_free[u32](&dev, &d)
    var h: [64]u32
    for i in 0..64 { h[i] = 0u32 }
    if gpu_upload[u32](&q, &d, h[0..64]) != GPU_OK { return 2 }
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    if @gpu_launch(&q, cfg, tag, gpu_slice[u32](&d)) != GPU_OK { return 3 }
    if gpu_download[u32](&q, h[0..64], &d) != GPU_OK { return 4 }
    let bk = dev.backend
    if bk == GPU_BACKEND_AMD {
        if h[0] != 1u32 || h[1] != 1101u32 || h[2] != 0u32 { return 5 }
    } else if bk == GPU_BACKEND_VULKAN {
        if h[0] != 3u32 || h[1] != 7u32 { return 6 }
        if h[2] != 14u32 && h[2] != 12u32 { return 7 }
    }
    return 0
}
EOF

# 1. Host always sees none (also with `--gpu=vulkan:1.4 --gpu=auto`), and unknown/top-level errors fail
for casef in F2_when_toplevel.fsc F2_when_unknown_feat.fsc; do
    if "$FICSHC" --check --gpu=vulkan:1.4,amd:gfx1101 "$ROOT/tests/gpu/cases/$casef" 2>"$WORK/neg.txt"; then
        echo "FAIL: $casef compiled unexpectedly" >&2
        exit 1
    fi
done
echo "  ok: top-level gpu_* and unknown gpu_feature rejected"

# 2. Target-0 & target-1 branch error notes (text and JSON)
# Target-1 error (amd:gfx1101 in vulkan:1.4,amd:gfx1101)
if "$FICSHC" --check --gpu=vulkan:1.4,amd:gfx1101 --diagnostics=json "$ROOT/tests/gpu/cases/F2_when_branch_err.fsc" >"$WORK/j1.json" 2>"$WORK/j1.err"; then
    echo "FAIL: F2_when_branch_err compiled unexpectedly" >&2; exit 1
fi
python3 -I - "$WORK/j1.json" "amd:gfx1101" << 'PY'
import json, sys
objs = [json.loads(line) for line in open(sys.argv[1]) if line.strip()]
notes = [o for o in objs if o.get("severity") == "note" and o.get("code") == "gpu_target"]
assert notes and sys.argv[2] in notes[0]["message"], f"missing gpu_target note for {sys.argv[2]}: {objs}"
PY
# Target-0 error (first target vulkan:1.4 fails inside target-0 branch)
cat > "$WORK/tgt0_err.fsc" << 'EOF'
import std.gpu
@kernel(workgroup = [64, 1, 1])
fn k(o: []global u32) {
    when gpu_backend == "vulkan" { if o.len > 0 { o[0] = nope_v0 } }
    else { if o.len > 0 { o[0] = 1u32 } }
}
fn main() -> i64 { return 0 }
EOF
if "$FICSHC" --check --gpu=vulkan:1.4,amd:gfx1101 --diagnostics=json "$WORK/tgt0_err.fsc" >"$WORK/j0.json" 2>/dev/null; then
    echo "FAIL: tgt0_err compiled unexpectedly" >&2; exit 1
fi
python3 -I - "$WORK/j0.json" "vulkan:1.4" << 'PY'
import json, sys
objs = [json.loads(line) for line in open(sys.argv[1]) if line.strip()]
notes = [o for o in objs if o.get("severity") == "note" and o.get("code") == "gpu_target"]
assert notes and sys.argv[2] in notes[0]["message"], f"missing gpu_target note for {sys.argv[2]}: {objs}"
PY
echo "  ok: target-0 and target-1 JSON gpu_target notes verified"

# 3. Audit diagnostic printed once across multiple variants (`F2_when_audit_once.fsc`)
"$FICSHC" --check --gpu=vulkan:1.4,amd:gfx1101,nvidia:sm_89 "$ROOT/tests/gpu/cases/F2_when_audit_once.fsc" 2>"$WORK/aud.txt"
AUD_CNT=$(grep -c "gpu_shared_init" "$WORK/aud.txt" || true)
if [ "$AUD_CNT" -ne 1 ]; then
    echo "FAIL: expected 1 gpu_shared_init warning across 3 variants, got $AUD_CNT" >&2
    cat "$WORK/aud.txt" >&2
    exit 1
fi
echo "  ok: GPU audit diagnostic reported once across 3 targets"

# 4. --debug-gpu=report target view dump + --gpu=auto reset check
mkdir -p "$WORK/rep1"
"$FICSHC" -O2 --gpu=vulkan:1.4,amd:gfx1101 --debug-gpu=report --gpu-emit-only "--gpu-emit-dir=$WORK/rep1" "$REPRO" 2>"$WORK/rep1.txt"
grep -q "^\[gpu-target\] vulkan:1.4 " "$WORK/rep1.txt"
grep -q "^\[gpu-target\] amd:gfx1101 " "$WORK/rep1.txt"
"$FICSHC" -O2 --gpu=vulkan:1.4 --gpu=auto "$REPRO" -o "$WORK/auto_bin"
"$WORK/auto_bin"
echo "  ok: --debug-gpu=report prints [gpu-target] views and --gpu=auto resets state"

# 5. Fat vs single byte-identity across fast & off modes
for mode in --memory=fast --memory=off; do
    mkdir -p "$WORK/fat_${mode#--memory=}"
    "$FICSHC" -O2 "$mode" --gpu=vulkan:1.2,vulkan:1.4,amd:gfx1101,amd:gfx942,nvidia:sm_80,nvidia:sm_89 --gpu-emit-only "--gpu-emit-dir=$WORK/fat_${mode#--memory=}" "$DEEP"
    sha256sum "$WORK/fat_${mode#--memory=}"/* > "$WORK/fat_${mode#--memory=}.sha"
    for tgt in vulkan:1.2 vulkan:1.4 amd:gfx1101 amd:gfx942 nvidia:sm_80 nvidia:sm_89; do
        sd="$WORK/s_${mode#--memory=}_${tgt//:/_}"
        mkdir -p "$sd"
        "$FICSHC" -O2 "$mode" "--gpu=$tgt" --gpu-emit-only "--gpu-emit-dir=$sd" "$DEEP"
        for f in "$sd"/*; do
            h=$(sha256sum < "$f" | awk '{print $1}')
            if ! grep -q "^${h} " "$WORK/fat_${mode#--memory=}.sha"; then
                echo "FAIL ($mode): single-target artifact $(basename "$f") for $tgt not byte-identical in fat emit" >&2
                exit 1
            fi
        done
    done
done
echo "  ok: fat vs single artifacts byte-identical across 6 targets in --memory=fast and --memory=off"

# 6. 20-target ISA simulation of `when_deep` (backend + arch + gpu_feature bits + generic pick + plain)
python3 -I - "$ROOT/tools" "$FICSHC" "$DEEP" "$WORK" << 'PY'
import os, struct, sys
tools, ficshc, src, work = sys.argv[1:5]
sys.path.insert(0, tools)
import run_gpu_isa_sim as R

AMD_GEN = {"gfx908": 9, "gfx90a": 9, "gfx942": 9, "gfx950": 9, "gfx1010": 10, "gfx1030": 10,
           "gfx1101": 11, "gfx1150": 11, "gfx1200": 12,
           "gfx10-1-generic": 10, "gfx10-3-generic": 10, "gfx11-generic": 11, "gfx12-generic": 12}

def expect(backend, tgt):
    if backend == "amd":
        g = AMD_GEN[tgt]
        w = 16 | 8
        if g in (11, 12): w |= 1 | 2 | 4
        elif g == 9: w |= 4 | (0 if tgt == "gfx908" else 2)
        return [101, 1101, w, 7, 55]
    sm = int(tgt[3:])
    w = 16 | 8 | 4 | (2 if sm >= 75 else 0)
    return [102, 1102, w, 9, 55]

for backend, tgts in (("amd", R.AMD_TARGETS), ("nvidia", R.NVIDIA_TARGETS)):
    for tgt in tgts:
        b = R.compile_gpu(ficshc, f"{backend}:{tgt}", src, os.path.join(work, f"sim_{backend}_{tgt}"))
        mem = R.make_mem(backend)
        p = mem.alloc(64 * 4, b"\0" * 256, tag="out")
        trap = mem.alloc(64, b"\0" * 64, tag="trap")
        args = R.pack_slice(p, 64)
        R.run_bin(backend, b, "probe", (1, 1, 1), (64, 1, 1), mem, args, trap_addr=trap, has_traps=True)
        R.run_bin(backend, b, "plain", (1, 1, 1), (64, 1, 1), mem, args, trap_addr=trap, has_traps=True)
        got = list(struct.unpack("<5I", mem.read_bytes(p, 20)))
        exp = expect(backend, tgt)
        assert got == exp, f"{backend}:{tgt} when_deep mismatch: got={got} exp={exp}"
print("  ok: 20-target ISA simulation of per-target when gpu_backend/gpu_feature/plain passed")
PY

# 7. Live fat binary execution (AMD native, Vulkan 1.4, Vulkan 1.2 override, lavapipe)
"$FICSHC" -O2 --gpu=vulkan:1.2,vulkan:1.4,amd:gfx1101 "$REPRO" -o "$WORK/repro_bin"
"$FICSHC" -O2 --gpu=vulkan:1.2,vulkan:1.4,amd:gfx1101 "$DEEP" -o "$WORK/deep_bin"
"$WORK/repro_bin"
"$WORK/deep_bin"
for pair in "amd:native AMD" "vulkan:Vulkan hardware" "lavapipe:lavapipe"; do
    bk="${pair%%:*}"; nm="${pair#*:}"
    if gpu_has "$bk" "live F2 when ($nm)"; then
        FICSH_GPU_BACKEND="$bk" "$WORK/repro_bin"
        FICSH_GPU_BACKEND="$bk" "$WORK/deep_bin"
        if [ "$bk" = "vulkan" ] || [ "$bk" = "lavapipe" ]; then
            FICSH_GPU_BACKEND="$bk" FICSH_GPU_VK_VERSION=1.2 "$WORK/repro_bin"
        fi
        echo "  ok: live F2 per-target variants passed on $nm ($bk)"
    fi
done

gpu_summary
