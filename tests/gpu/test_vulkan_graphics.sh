#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FICSHC="${1:-$ROOT/build/ficshc}"
. "$ROOT/tests/gpu/gpu_env.sh"
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/empty"
src="$ROOT/tests/gpu/graphics"
shaders="$ROOT/tests/gpu/metal"
compile() { "$FICSHC" -O2 -I "$shaders" "$@"; }

if gpu_tool spirv "Vulkan graphics modules"; then
    for version in 1.0 1.1 1.2 1.3 1.4; do
        art="$work/$version"
        mkdir "$art"
        for opt in -O0 -O2; do
            mkdir "$art/nested$opt"
            "$FICSHC" "$opt" --gpu="vulkan:$version" --debug-gpu=verify --gpu-emit-only \
                --gpu-emit-dir="$art/nested$opt" "$src/nested_return_live.fsc"
            spirv-val --target-env "vulkan$version" "$art/nested$opt/fs.spv"
            spirv-val --target-env "vulkan$version" "$art/nested$opt/vs_full.spv"
        done
        shaders_to_test=(triangle textured_vary gfx_depth_mixed tex_compute_shadow)
        if [[ "$version" > 1.2 ]]; then shaders_to_test+=(mesh_object); fi
        for stage in "${shaders_to_test[@]}"; do
            compile --gpu="vulkan:$version" --gpu-emit-only --gpu-emit-dir="$art" --debug-gpu=verify "$shaders/$stage.fsc"
        done
        compile --gpu="vulkan:$version" --gpu-emit-only --gpu-emit-dir="$art" "$src/shapes_live.fsc"
        for f in "$art"/*.spv; do
            spirv-val --target-env "vulkan$version" "$f"
            spirv-dis "$f" -o "$f.asm"
        done
        mkdir "$art/repeat"
        compile --gpu="vulkan:$version" --gpu-emit-only --gpu-emit-dir="$art/repeat" "$shaders/triangle.fsc"
        cmp "$art/vs_tri.spv" "$art/repeat/vs_tri.spv"
        cmp "$art/fs_tri.spv" "$art/repeat/fs_tri.spv"
        grep -q 'OpEntryPoint Vertex' "$art/vs_tri.spv.asm"
        grep -q 'BuiltIn Position' "$art/vs_tri.spv.asm"
        grep -q 'OpEntryPoint Fragment' "$art/fs_tri.spv.asm"
        grep -q 'OriginUpperLeft' "$art/fs_tri.spv.asm"
        grep -q 'DepthReplacing' "$art/fs_tex.spv.asm"
        grep -q 'OpImageWrite' "$art/k_gen_tex.spv.asm"
        grep -q 'OpImageSampleDref' "$art/fs_shadow.spv.asm"
        if [[ "$version" > 1.2 ]]; then
            for name in patch indexed raster views streams heap formats ray mesh dirty2d dmabuf; do
                compile --gpu="vulkan:$version" --gpu-emit-only --gpu-emit-dir="$art" "$src/${name}_live.fsc"
            done
            for stage in "$art"/*.spv; do
                spirv-val --target-env "vulkan$version" "$stage"
            done
            spirv-dis "$art/fs_heap.spv" -o "$art/heap.asm"
            grep -q 'OpTypeRuntimeArray' "$art/heap.asm"
            grep -q 'SpecId 14' "$art/heap.asm"
            spirv-dis "$art/visibility.spv" -o "$art/query.asm"
            grep -q 'OpRayQueryInitializeKHR' "$art/query.asm"
            mkdir "$art/early"
            compile --gpu="vulkan:$version" --gpu-emit-only --gpu-emit-dir="$art/early" --debug-gpu=verify,report \
                "$src/ray_early_exit.fsc" >"$art/early.log" 2>&1
            for want in any_loop=1 any_after_closest=1 full_one_path=0 full_next_round=0 full_counting=0; do
                if ! grep -Eq "fn ${want%=*} .* ray_any=${want#*=}\$" "$art/early.log"; then
                    echo "ray early exit: expected $want" >&2
                    grep gpu-opt "$art/early.log" >&2
                    exit 1
                fi
            done
            # 5 = Opaque | TerminateOnFirstHit. The closest query keeps 1.
            python3 "$ROOT/tests/gpu/check_ray_flags.py" "$art/early/any_after_closest.spv" 1 5
            python3 "$ROOT/tests/gpu/check_ray_flags.py" "$art/early/full_counting.spv" 1
            python3 "$ROOT/tests/gpu/check_ray_flags.py" "$art/shadows.spv" 5 5 1 5
            for f in "$art"/early/*.spv; do spirv-val --target-env "vulkan$version" "$f"; done
            spirv-dis "$art/cast_rays.spv" -o "$art/rays.asm"
            grep -q 'OpTraceRayKHR' "$art/rays.asm"
            grep -q 'OpSetMeshOutputsEXT' "$art/mesh_tri.spv.asm"
            grep -q 'OpEmitMeshTasksEXT' "$art/obj_main.spv.asm"
        fi
    done
fi
for name in triangle texture raster shapes dirty2d; do
    compile --gpu=vulkan:1.0,vulkan:1.1,vulkan:1.2 "$src/${name}_live.fsc" -o "$work/$name-legacy"
done
for name in triangle texture raster shapes mesh patch indexed views window streams heap formats ray dirty2d server_mem dmabuf; do
    compile --gpu=vulkan:1.3,vulkan:1.4 "$src/${name}_live.fsc" -o "$work/$name"
done
compile --memory=strict --gpu=vulkan:1.3,vulkan:1.4 "$src/server_mem_live.fsc" -o "$work/server_mem-strict"
for opt in -O0 -O2; do
    "$FICSHC" "$opt" --gpu=vulkan:1.0,vulkan:1.1,vulkan:1.2,vulkan:1.3,vulkan:1.4 \
        "$src/nested_return_live.fsc" -o "$work/nested$opt"
done
compile --gpu=vulkan:1.0,vulkan:1.1,vulkan:1.2,vulkan:1.3,vulkan:1.4 "$ROOT/tests/gpu/gpu_probe.fsc" -o "$work/probe"
compile --gpu=vulkan:1.3,vulkan:1.4 "$ROOT/examples/vulkan_scene.fsc" -o "$work/scene"
compile "$src/triangle_live.fsc" -o "$work/default"
compile --gpu=vulkan:1.1,vulkan:1.4 "$src/ray_live.fsc" -o "$work/mixed-ray"
compile --gpu=vulkan:1.1,vulkan:1.4 "$src/heap_live.fsc" -o "$work/mixed-heap"
compile --gpu=vulkan:1.4 "$src/native_live.fsc" -o "$work/native"
compile --gpu=off "$src/triangle_live.fsc" -o "$work/off"
compile --gpu=vulkan:1.4,metal:3.2,amd:gfx1101,nvidia-ptx:sm_80 "$shaders/gfx_depth_mixed.fsc" -o "$work/mixed"
python3 - "$work/triangle" "$work/mixed" <<'PY'
import struct, sys
from pathlib import Path
for path in sys.argv[1:]:
    buf = Path(path).read_bytes()
    pos = buf.index(b'FICSHGPU\x02\0\0\0')
    k, _, n = struct.unpack_from('<III', buf, pos + 12)
    stages = set()
    for i in range(n):
        row = pos + 32 + k * 24 + i * 88
        backend, version = struct.unpack_from('<II', buf, row + 4)
        stage = struct.unpack_from('<I', buf, row + 76)[0]
        stages.add((backend, stage))
        if backend == 1 and stage:
            flags, _, ref = struct.unpack_from('<III', buf, row + 20)
            assert flags & 32 and struct.unpack_from('<I', buf, pos + ref)[0] == 1
    assert {(1,2), (1,3)} <= stages, stages
    if path == sys.argv[2]:
        assert {(1,0), (6,2), (6,3)} <= stages, stages
PY
sed 's/, tint, 64.0f32)/, tint, 1u32)/' "$src/triangle_live.fsc" >"$work/bad.fsc"
if compile --check "$work/bad.fsc" >"$work/diag" 2>&1; then exit 1; fi
grep -q 'type mismatch in @gfx_args' "$work/diag"
sed 's/tri.vs_tri/tri.missing_shader/g' "$src/triangle_live.fsc" >"$work/bad.fsc"
if compile --check "$work/bad.fsc" >"$work/diag" 2>&1; then exit 1; fi
grep -q 'unknown GPU shader' "$work/diag"
cat >"$work/bad.fsc" <<'FSC'
import std.gpu
import triangle as tri
fn main() -> i32 {
    var q: GpuQueue
    var cfg: GpuLaunchCfg
    return @gpu_launch(&q, cfg, tri.vs_tri) as i32
}
FSC
if compile --check "$work/bad.fsc" >"$work/diag" 2>&1; then exit 1; fi
grep -q 'must be a @kernel function' "$work/diag"
cat >"$work/bad.fsc" <<'FSC'
@fragment
fn bad() -> f32x4 {
    let p = @frag_coord()
    if p[0] > 1.0f32 {
        return f32x4(@dfdx(p[1]), 0.0f32, 0.0f32, 0.0f32)
    }
    return p
}
fn main() -> i32 { return 0 }
FSC
if compile "$work/bad.fsc" -o "$work/bad" >"$work/diag" 2>&1; then exit 1; fi
grep -q "fragment derivatives and implicit LOD require uniform control flow" "$work/diag"
cat >"$work/bad.fsc" <<'FSC'
@fragment
fn bad() -> f32x4 {
    let p = @frag_coord()
    if p[0] > 1.0f32 {
        @frag_depth(0.0f32)
    }
    return p
}
fn main() -> i32 { return 0 }
FSC
if compile "$work/bad.fsc" -o "$work/bad" >"$work/diag" 2>&1; then exit 1; fi
grep -q "shader output is not written on every live return path" "$work/diag"
cat >"$work/bad.fsc" <<'FSC'
@fragment
fn bad() -> f32x4 { return @ray_payload() }
fn main() -> i32 { return 0 }
FSC
if compile --check "$work/bad.fsc" >"$work/diag" 2>&1; then exit 1; fi
grep -q 'requires a ray tracing stage' "$work/diag"
cat >"$work/bad.fsc" <<'FSC'
@kernel(workgroup = [1, 1, 1])
fn bad() { @tex_write_u32(0, 0u32, 0u32, 1.0f32) }
fn main() -> i32 { return 0 }
FSC
if compile --check "$work/bad.fsc" >"$work/diag" 2>&1; then exit 1; fi
grep -q 'integer texture value' "$work/diag"
if compile --gpu=vulkan:1.2 "$src/heap_live.fsc" -o "$work/bad" >"$work/diag" 2>&1; then exit 1; fi
grep -q 'variable descriptor arrays' "$work/diag"
run_case() {
    local expected="$1" name="$2" rc=0
    shift 2
    (cd "$work/empty"; "$@") >"$work/out" 2>"$work/err" || rc=$?
    gpu_vk_val_clean "$name" "$work/out" "$work/err"
    if [[ "$rc" == 77 && "$expected" == 0 && "$name" =~ ^(mesh|patch|indexed|views|interlock|ray|ray-query|ray-pipeline|heap|formats|dmabuf)$ ]] &&
        grep -Eq 'Shader unavailable|multiview unavailable|BC1 unavailable|rayTracingPipeline unavailable|runtimeDescriptorArray|rayQuery|requires capability (geometryShader|tessellationShader|shaderSampledImageArrayNonUniformIndexing|fragmentShaderPixelInterlock)|dmabuf/drm_modifier unavailable|no GBM or udmabuf source available|no /dev/dri/renderD128 available|render node Vulkan adapter unavailable|Linux-only DMA-BUF test skipped' "$work/err"; then
        echo "  skip: $driver $name feature unavailable"
        return
    fi
    if [[ "$rc" != "$expected" ]]; then
        cat "$work/out" "$work/err" >&2
        echo "FAIL $driver $name exited $rc, expected $expected" >&2
        exit 1
    fi
    echo "  ok: $driver $name"
}
for driver in lavapipe vulkan; do
    if ! gpu_has "$driver" "$driver Vulkan graphics" validate; then continue; fi
    export FICSH_GPU_VK_VALIDATE=1 FICSH_GPU_BACKEND="$driver"
    for version in 1.0 1.1 1.2 1.3 1.4; do
        export FICSH_GPU_VK_VERSION="$version"
        if ! "$work/probe" >"$work/probe-out" 2>"$work/probe-err"; then
            gpu_vk_val_clean "$driver $version probe" "$work/probe-out" "$work/probe-err"
            echo "  skip: $driver Vulkan $version unavailable"
            continue
        fi
        for opt in -O0 -O2; do
            run_case 0 "nested returns $version $opt" "$work/nested$opt"
        done
        if [[ "$version" < 1.3 ]]; then
            for name in triangle texture raster shapes dirty2d; do run_case 0 "$name $version" "$work/$name-legacy"; done
            continue
        fi
        run_case 0 "triangle $version" "$work/triangle"
        run_case 0 "texture $version" "$work/texture"
        run_case 0 "raster $version" "$work/raster"
        run_case 0 "shapes $version" "$work/shapes"
        run_case 0 "dirty2d $version" "$work/dirty2d"
        run_case 0 views "$work/views"
        run_case 0 interlock env FICSH_TEST_INTERLOCK=1 "$work/views"
        run_case 0 patch "$work/patch"
        run_case 0 indexed "$work/indexed"
        run_case 0 mesh "$work/mesh"
        run_case 0 streams "$work/streams"
        run_case 0 formats "$work/formats"
        if [[ "$version" == 1.4 ]]; then
            run_case 0 formats env FICSH_TEST_DRAW_FIRST=1 "$work/formats"
        fi
        run_case 0 heap "$work/heap"
        run_case 0 ray "$work/ray"
        if [[ "$version" == 1.4 ]]; then run_case 0 default "$work/default"; fi
    done
    unset FICSH_GPU_VK_VERSION
    if ! FICSH_GPU_VK_VERSION=1.3 "$work/probe" >"$work/probe-out" 2>"$work/probe-err"; then continue; fi
    gpu_vk_val_clean "$driver graphics probe" "$work/probe-out" "$work/probe-err"
    run_case 1 off "$work/off"
    run_case 0 server_mem "$work/server_mem"
    run_case 0 server_mem-strict "$work/server_mem-strict"
    run_case 0 dmabuf "$work/dmabuf"
    run_case 0 compute-queue env FICSH_TEST_COMPUTE_QUEUE=1 "$work/texture"
    run_case 0 compute-fallback env FICSH_TEST_COMPUTE_QUEUE=1 FICSH_GPU_DISABLE_COMPUTE_QUEUE=1 "$work/texture"
    run_case 0 cross-device env FICSH_TEST_GFX_DEVICE=1 "$work/triangle"
    run_case 134 trap env FICSH_TEST_GFX_TRAP=1 "$work/triangle"
    grep -q 'vertex draw=1 .*index out of bounds.*kernel=vs_tri' "$work/err"
    if FICSH_TEST_MESH_TRAP=1 "$work/mesh" >"$work/out" 2>"$work/err"; then exit 1; else rc=$?; fi
    gpu_vk_val_clean "mesh fault" "$work/out" "$work/err"
    if [[ $rc == 134 ]]; then
        grep -q 'mesh draw=1 .*index out of bounds.*kernel=mesh_tri' "$work/err"
        echo "  ok: $driver mesh fault"
    elif [[ $rc == 77 ]] && grep -q 'Shader unavailable' "$work/err"; then
        echo "  skip: $driver mesh fault unavailable"
    else
        cat "$work/err" >&2
        exit 1
    fi
    run_case 77 masked-views env FICSH_GPU_DISABLE_MULTIVIEW=1 "$work/views"
    grep -q 'multiview unavailable' "$work/err"
    run_case 77 masked-interlock env FICSH_TEST_INTERLOCK=1 FICSH_GPU_DISABLE_INTERLOCK=1 "$work/views"
    grep -q 'fragmentShaderPixelInterlock' "$work/err"
    run_case 77 masked env FICSH_GPU_DISABLE_MESH=1 "$work/mesh"
    grep -q 'meshShader unavailable for mesh_tri' "$work/err"
    run_case 77 masked-task env FICSH_GPU_DISABLE_TASK=1 "$work/mesh"
    grep -Eq '(taskShader unavailable for obj_main|meshShader unavailable for mesh_tri)' "$work/err"
    run_case 77 masked-heap env FICSH_GPU_DISABLE_HEAP=1 "$work/heap"
    grep -q 'runtimeDescriptorArray' "$work/err"
    run_case 77 masked-ray env FICSH_GPU_DISABLE_RAY_TRACING=1 "$work/ray"
    grep -q 'rayTracingPipeline unavailable' "$work/err"
    grep -q 'rayQuery' "$work/err"
    run_case 0 ray-query env FICSH_GPU_DISABLE_RAY_PIPELINE=1 "$work/ray"
    run_case 0 ray-pipeline env FICSH_GPU_DISABLE_RAY_QUERY=1 "$work/ray"
    run_case 77 masked-indexing env FICSH_GPU_DISABLE_INDEXING=1 "$work/indexed"
    grep -q 'shaderSampledImageArrayNonUniformIndexing' "$work/err"
    run_case 77 masked-tessellation env FICSH_GPU_DISABLE_TESSELLATION=1 "$work/patch"
    grep -q 'tessellationShader' "$work/err"
    run_case 77 masked-geometry env FICSH_GPU_DISABLE_GEOMETRY=1 "$work/patch"
    grep -Eq 'geometryShader|tessellationShader' "$work/err"
    run_case 0 "scene fallback" env FICSH_GPU_DISABLE_RAY_TRACING=1 FICSH_GPU_DISABLE_MESH=1 FICSH_GPU_DISABLE_INDEXING=1 "$work/scene"
    mv "$work/out" "$work/reference"
    run_case 0 "scene indexed" "$work/scene"
    cmp "$work/reference" "$work/out"
    if grep -q 'meshShader unavailable' "$work/err"; then exit 1; fi
    rc=0
    FICSH_SCENE_MESH=1 "$work/scene" >"$work/out" 2>"$work/err" || rc=$?
    gpu_vk_val_clean "mesh scene" "$work/out" "$work/err"
    if [[ "$rc" == 77 ]]; then
        echo "  skip: $driver mesh scene unavailable"
    elif [[ "$rc" != 0 ]]; then
        cat "$work/err" >&2
        exit 1
    else
        python3 - "$work/reference" "$work/out" <<'PY'
import sys
from pathlib import Path
a,b = (Path(p).read_bytes() for p in sys.argv[1:])
assert len(a) == len(b) == 15 + 640*360*3 and a.startswith(b"P6\n640 360\n255\n")
assert len(set(a[15:])) > 128
assert max(abs(x-y) for x,y in zip(a,b)) <= 2
PY
        echo "  ok: $driver indexed and mesh scene match"
    fi
    if [[ "${FICSH_GPU_WAYLAND:-0}" == 1 && -n "${WAYLAND_DISPLAY:-}" ]]; then
        run_case 0 Wayland env SDL_VIDEO_DRIVER=wayland "$work/native"
    fi
    if [[ "$driver" == lavapipe ]] && command -v xvfb-run >/dev/null && command -v xauth >/dev/null; then
        run_case 0 XCB xvfb-run -a "$work/window"
        run_case 0 XCB-fallback env FICSH_GPU_DISABLE_PRESENT_FENCE=1 xvfb-run -a "$work/window"
        run_case 0 viewer env FICSH_SCENE_WINDOW=1 FICSH_SCENE_TEST=1 xvfb-run -a "$work/scene"
    elif [[ "${FICSH_GPU_WINDOW:-0}" == 1 && -n "${DISPLAY:-}" ]]; then
        run_case 0 XCB "$work/window"
        run_case 0 XCB-fallback env FICSH_GPU_DISABLE_PRESENT_FENCE=1 "$work/window"
        run_case 0 viewer env FICSH_SCENE_WINDOW=1 FICSH_SCENE_TEST=1 "$work/scene"
    else
        echo "  skip: $driver XCB window (set FICSH_GPU_WINDOW=1 on an X11 display)"
    fi
done
if [[ "${FICSH_GPU_LIVE:-1}" != 0 && -n "${FICSH_GPU_SWIFTSHADER_ICD:-}" ]]; then
    # Use the legacy addressing path on CPU drivers without shaderInt64.
    # SwiftShader prepares compressed images on the first raster draw.
    driver=swiftshader
    compile --gpu=vulkan:1.1 "$src/formats_live.fsc" -o "$work/formats-11"
    run_case 0 "all compressed formats" env VK_DRIVER_FILES="$FICSH_GPU_SWIFTSHADER_ICD" \
        FICSH_GPU_BACKEND=lavapipe FICSH_GPU_VK_VERSION=1.1 FICSH_GPU_VK_VALIDATE=1 \
        FICSH_TEST_DRAW_FIRST=1 "$work/formats-11"
    grep -qx 'compressed formats transferred: 54' "$work/err"
fi
