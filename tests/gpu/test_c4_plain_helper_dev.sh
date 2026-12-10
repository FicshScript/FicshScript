#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# C4 (K15) regression suite:
#   - Plain (unannotated) helpers reachable from @kernel are cloned and re-lowered in device domain
#   - Global atomics (*global u32) inside direct, transitive, and generic plain helpers work (K15)
#   - Same plain helper called from both host and @kernel receives host vs device `when` views cleanly
#   - Validated with spirv-val (vulkan:1.4 / 1.2), ISA simulator (AMD + NVIDIA), and live GPUs

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC_ARG="${1:-$ROOT/build/ficshc}"
FICSHC="$(cd "$(dirname "$FICSHC_ARG")" && pwd)/$(basename "$FICSHC_ARG")"
. "$ROOT/tests/gpu/gpu_env.sh"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

SRC="$WORK/k15_plain_helper.fsc"
cat > "$SRC" << 'EOF'
import std.gpu

// Plain helper doing a direct global atomic (the K15 repro)
fn bump_global(p: *global u32, delta: u32) -> u32 {
    return @atomic_fetch_add(p, delta, relaxed)
}

// Transitive plain helper chain calling a global atomic helper
fn bump_chain_inner(p: *global u32) -> u32 {
    return bump_global(p, 2u32)
}

fn bump_chain_outer(p: *global u32) -> u32 {
    return bump_chain_inner(p)
}

// Generic plain helper doing a global atomic
fn bump_generic[T](p: *global T, delta: T) -> T {
    return @atomic_fetch_add(p, delta, relaxed)
}

// Plain helper shared between host and @kernel using exec_domain / gpu_backend
fn shared_domain_tag(x: u32) -> u32 {
    when exec_domain == "device" {
        when gpu_backend == "amd" { return x + 100u32 }
        else when gpu_backend == "nvidia" { return x + 200u32 }
        else when gpu_backend == "vulkan" { return x + 300u32 }
        else { return x + 900u32 }
    } else {
        return x + 10u32
    }
}

@kernel(workgroup = [64, 1, 1])
fn k15_test(acc: []global u32, out: []global u32) {
    let i = @global_id_x()
    if i < 64u32 {
        let _a = bump_global(&acc[0], 1u32)
        let _b = bump_chain_outer(&acc[1])
        let _c = bump_generic[u32](&acc[2], 3u32)
        if i == 0u32 {
            out[0] = shared_domain_tag(7u32)
        }
    }
}

@kernel(workgroup = [64, 1, 1])
fn k15_with_when(out: []global u32) {
    let i = @global_id_x()
    if i == 0u32 {
        var btag: u32 = 0u32
        when gpu_backend == "amd" { btag = 1000u32 }
        else when gpu_backend == "nvidia" { btag = 2000u32 }
        else when gpu_backend == "vulkan" { btag = 3000u32 }
        out[1] = btag + shared_domain_tag(5u32)
    }
}

fn main() -> i64 {
    // Host call to shared plain helper must still evaluate host domain branch
    if shared_domain_tag(7u32) != 17u32 { return 10 }

    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) { return 0 }
    var rc: i64 = 0
    var q = gpu_queue(&dev)
    var d_acc = gpu_alloc[u32](&dev, 8)
    var d_out = gpu_alloc[u32](&dev, 8)
    var h_acc: [8]u32
    var h_out: [8]u32
    for i in 0..8 {
        h_acc[i] = 0u32
        h_out[i] = 0u32
    }
    if gpu_upload[u32](&q, &d_acc, h_acc[0..8]) != GPU_OK { rc = 11 }
    if rc == 0 && gpu_upload[u32](&q, &d_out, h_out[0..8]) != GPU_OK { rc = 12 }
    let cfg = GpuLaunchCfg { grid: Dim3 { x: 1u32, y: 1u32, z: 1u32 }, workgroup: Dim3 { x: 64u32, y: 1u32, z: 1u32 }, shared_bytes: 0u32 }
    if rc == 0 && @gpu_launch(&q, cfg, k15_test, gpu_slice[u32](&d_acc), gpu_slice[u32](&d_out)) != GPU_OK { rc = 13 }
    if rc == 0 && @gpu_launch(&q, cfg, k15_with_when, gpu_slice[u32](&d_out)) != GPU_OK { rc = 20 }
    if rc == 0 && gpu_download[u32](&q, h_acc[0..8], &d_acc) != GPU_OK { rc = 14 }
    if rc == 0 && gpu_download[u32](&q, h_out[0..8], &d_out) != GPU_OK { rc = 15 }

    if rc == 0 && (h_acc[0] != 64u32 || h_acc[1] != 128u32 || h_acc[2] != 192u32) { rc = 16 }
    let bk = dev.backend
    if rc == 0 && bk == GPU_BACKEND_AMD {
        if h_out[0] != 107u32 { rc = 17 }
        else if h_out[1] != 1105u32 { rc = 21 }
    } else if rc == 0 && bk == GPU_BACKEND_VULKAN {
        if h_out[0] != 307u32 { rc = 18 }
        else if h_out[1] != 3305u32 { rc = 22 }
    }
    gpu_free[u32](&dev, &d_acc)
    gpu_free[u32](&dev, &d_out)
    gpu_shutdown(&dev)
    return rc
}
EOF

# 1. Verify compilation & SPIR-V validation on vulkan:1.4 and vulkan:1.2
for mode in --memory=fast --memory=off; do
    "$FICSHC" -O2 -I "$ROOT" "$mode" --gpu=vulkan:1.4,amd:gfx1101 --check "$SRC"
done
echo "  ok: K15 plain helpers (direct, transitive, generic global atomic + shared host/device) pass --check"

if gpu_tool spirv "spirv-val for C4 K15"; then
    for vk in 1.4 1.2; do
        edir="$WORK/spv_${vk}"
        mkdir -p "$edir"
        "$FICSHC" -O2 -I "$ROOT" "--gpu=vulkan:$vk" --gpu-emit-only "--gpu-emit-dir=$edir" "$SRC"
        spv_file="$(ls "$edir"/*.spv | head -n1)"
        spirv-val --target-env "vulkan${vk}" "$spv_file"
    done
    echo "  ok: spirv-val validated vulkan:1.4 and vulkan:1.2 SPIR-V for C4 K15"
fi

# 2. ISA simulator checks across AMD + NVIDIA
python3 -I - "$ROOT" "$FICSHC" "$SRC" "$WORK" << 'PY'
import os, struct, sys
root, ficshc, src, work = sys.argv[1:5]
sys.path.insert(0, os.path.join(root, "tools"))
import run_gpu_isa_sim as R

cases = [
    ("amd", "gfx1101", 107, 1105),
    ("amd", "gfx942", 107, 1105),
    ("nvidia", "sm_89", 207, 2205),
]
for backend, tgt, exp_tag, exp_wtag in cases:
    b = R.compile_gpu(ficshc, f"{backend}:{tgt}", src, os.path.join(work, f"sim_{backend}_{tgt}"))
    mem = R.make_mem(backend)
    acc = mem.alloc(32, b"\0" * 32, tag="acc")
    out = mem.alloc(32, b"\0" * 32, tag="out")
    trap = mem.alloc(64, b"\0" * 64, tag="trap")
    args = R.pack_slice(acc, 8) + R.pack_slice(out, 8)
    R.run_bin(backend, b, "k15_test", (1, 1, 1), (64, 1, 1), mem, args, trap_addr=trap, has_traps=True)
    R.run_bin(backend, b, "k15_with_when", (1, 1, 1), (64, 1, 1), mem, R.pack_slice(out, 8), trap_addr=trap, has_traps=True)
    got_acc = list(struct.unpack("<3I", mem.read_bytes(acc, 12)))
    got_out = list(struct.unpack("<2I", mem.read_bytes(out, 8)))
    assert got_acc == [64, 128, 192], f"{backend}:{tgt} acc mismatch: {got_acc}"
    assert got_out == [exp_tag, exp_wtag], f"{backend}:{tgt} tag mismatch: got={got_out} exp={[exp_tag, exp_wtag]}"
print("  ok: ISA simulation passed on amd:gfx1101, amd:gfx942, and nvidia:sm_89")
PY

# 3. Live GPU execution (AMD native, Vulkan hardware, lavapipe)
"$FICSHC" -O2 -I "$ROOT" --gpu=vulkan:1.2,vulkan:1.4,amd:gfx1101 "$SRC" -o "$WORK/k15_bin"
"$WORK/k15_bin"
for pair in "amd:native AMD" "vulkan:Vulkan hardware" "lavapipe:lavapipe"; do
    bk="${pair%%:*}"; nm="${pair#*:}"
    if gpu_has "$bk" "live C4 K15 ($nm)"; then
        FICSH_GPU_BACKEND="$bk" "$WORK/k15_bin"
        if [ "$bk" = "vulkan" ] || [ "$bk" = "lavapipe" ]; then
            FICSH_GPU_BACKEND="$bk" FICSH_GPU_VK_VERSION=1.2 "$WORK/k15_bin"
        fi
        echo "  ok: live C4 K15 passed on $nm ($bk)"
    fi
done

gpu_summary
