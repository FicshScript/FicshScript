# Metal Shading Language (MSL) backend

FicshScript targets Metal through **MSL source** and Apple's public Metal
interfaces. This document defines the offline-verifiable subset and its current
status. The Metal GPU instruction set, AIR and `.metallib` are not publicly
specified, so the compiler does not directly emit Apple GPU machine code.

## Target model

- `--gpu=metal` selects `metal:3.2`, matching the compiler's macOS 14.4 host
  floor.
- `--gpu=metal:3.2` selects MSL 3.2: relaxed 32-bit atomics, device
  `atomic_float`, single-precision float math.
- `--gpu=metal:4.1` selects MSL 4.1: adds ordered atomics and threadgroup
  `atomic_float`.
- Multiple targets (`--gpu=metal:3.2,metal:4.1`) emit one MSL module per
  version, just like the Vulkan/AMD/NVIDIA multi-target paths.
- The default `--gpu=auto` build still targets Vulkan 1.4 only.

`gpu_backend == "metal"`, and `gpu_arch` is `"msl3.2"` or `"msl4.1"`, so
target-specific code can use the normal per-target `when` machinery.

## Artifact and ABI

The backend emits UTF-8 MSL modules and embeds them in the existing `FICSHGPU`
bundle as backend id 6. `--gpu-emit-only` writes `.metal` files (plus a version
suffix such as `.msl32.metal` when several Metal versions are built).
`--debug-gpu=asm` lists the MSL as `=== GPU ASM: [metal:3.2] MSL ===`.

Each kernel has the shape:

```metal
[[kernel]] void ficsh_k_name(
    constant __ficsh_args_N& __args [[buffer(0)]],
    device uchar* __trap [[buffer(1)]],
    uint3 __gid [[thread_position_in_grid]],
    uint3 __lid [[thread_position_in_threadgroup]],
    uint3 __tgid [[threadgroup_position_in_grid]],
    uint3 __tgsize [[threads_per_threadgroup]],
    uint3 __ntg [[threadgroups_per_grid]],
    uint __simd_size [[threads_per_simdgroup]],
    uint __simd_lane [[thread_index_in_simdgroup]],
    uint __simd_gid [[simdgroup_index_in_threadgroup]],
    uint __simd_groups [[simdgroups_per_threadgroup]]
) { ... }
```

- `buffer(0)` is the packed kernel-argument blob using the same natural-alignment
  ABI as the other backends.
- `buffer(1)` is the hidden trap buffer (one 64-byte slot; state/kind/line/grid
  coordinates/bad/expected values match the native trap record layout).
- Buffers are addressed through 64-bit GPU addresses (`MTLBuffer.gpuAddress` in
  the planned runtime). Pointer values in the argument blob are raw addresses.
- `@shared` storage is a `threadgroup uchar[]` array; private slots are one
  `thread uchar[]` array per thread. Shared and private slots use the same
  alignment/size layout the limit checker validates.
- Control flow is emitted as structured MSL (`if`/`else`, `while (true)` with
  `break`/`continue`) derived from `CfgSelMerge` and `CfgLoopMerge`, so SIMT
  lanes naturally reconverge before barriers and SIMD-group collectives on real
  GPU hardware. A `while (true) switch (__pc)` state machine with parallel-copy
  phi temporaries is retained only as an atomic fallback for unexpected CFG
  shapes.
- Memory accesses are byte-addressed little-endian helpers inlined as byte
  loads/stores. This handles packed/unaligned layouts without relying on typed
  pointer alignment, and maps directly to the GPU IR's byte-pointer arithmetic.
- Traps claim the first trap slot with a relaxed 32-bit compare-exchange loop,
  write the record, then publish state 2 with an atomic store. With a workgroup
  barrier in the kernel, failed lanes become poisoned instead of returning so
  every lane still reaches the barrier; later global/shared accesses are guarded
  by `__poison == 0`.

The module begins with machine-readable comments (`@metal-target`,
`@metal-kernel`) that mirror the bundle metadata and let the simulator run
emit-only `.metal` artifacts directly.

## Capability view

Enabled in the `metal:3.2` target view:

- 8/16/32/64-bit integer types (`long`/`ulong` for 64-bit; MSL has no
  `long long`), f32.
- f16/bf16 conversion intrinsics (`@f32_to_f16`, `@f16_to_f32`,
  `@f32_to_bf16`, `@bf16_to_f32`).
- `u8x16`, `i32x4`, `u32x4`, `f32x4`, `f32x8`, `i32x8`, `i64x2` vector
  arithmetic, extracts, inserts, splats, horizontal adds and `u8x16.eq_mask*`.
- `@dot4x8_i32` / `@dot4x8_u32`.
- 32-bit integer and bool loads/stores/atomics in device/shared memory,
  `atomic_float` in device memory, relaxed ordering.
- 16/32/64-bit SIMD-group vote/elect/ballot/shuffle/rotate/reduce/scan operations
  (native 32-bit `simd_*`; 16-bit widened through 32-bit; 64-bit split into
  `(lo, hi)` 32-bit shuffles and butterfly/Hillis–Steele loops).
- `@coop_mma_16x16x16_f16_f32` row-major cooperative scalar fallback (safe for
  strided layouts and in-place `c == d`; does not advertise hardware
  `coop_matrix` / `simdgroup_matrix` acceleration yet).
- Global, shared and private memory, threadgroup and SIMD-group barriers,
  bounds/null/kernel traps, poisoned lanes, `Memcpy`/`Memzero`, and the normal
  loop/phi/switch lowering.
- `--gpu-watchdog` on kernels with loops is lowered to a per-thread countdown
  that records a watchdog trap.

`metal:4.1` additionally enables ordered atomics and threadgroup
`atomic_float`.

Documented exclusions (compile-time diagnostics, or target skip through
`@kernel(requires = [...])`):

- **No f64/double** — MSL has no `double` type. f64 kernels cannot target Metal;
  gate them with `when gpu_backend != "metal"` or `requires = [fp64]`.
- **No 64-bit atomics** — MSL exposes no general 64-bit atomic CAS/add/exchange.
  64-bit atomic IR fails with a Metal diagnostic.
- **No ordered atomics before MSL 4.1** — non-relaxed atomic operations require
  `metal:4.1`.
- **No matrix/packed-vector IR** — `GpuMatrixLoad`/`GpuMatrixMma`/`GpuMatrixStore`
  and `GpuPackVec`/`GpuUnpackVec` are not yet in the offline subset.
  (`@coop_mma_16x16x16_f16_f32` now lowers to an exact cooperative fallback, but
  a target requiring hardware `coop_matrix` is still skipped by the target view.)
- **No `maximal_reconvergence`**, `atomic_i64_*`, `wave32`/`wave64` fixed target
  claims, or f64 vector types.
- **Numerics caveat** — MSL fast math defaults on; the eventual runtime must
  select safe/precise math. Metal permits denormal flushing and RNE/RTZ
  rounding differences, so Metal cannot claim the same IEEE denormal guarantees
  as AMD/NVIDIA.

On macOS, `std.gpu` integrates `std.metal_rt` as backend `6` (`metal`):
`--gpu=metal` bundles MSL modules, `std.gpu` prefers Metal over MoltenVK when
Metal code is explicitly bundled (`FICSH_GPU_BACKEND=metal` also works), and
`@gpu_launch` / `@gpu_launch_async` / `gpu_queue_create` / `gpu_alloc` /
`gpu_upload` / `gpu_download` execute via `MTLResourceStorageModeShared`,
`gpuAddress()`, `useResource:usage:`, `setFastMathEnabled:NO`, and non-block
`MTLCommandBuffer.status` polling.

## Live verification (L3 — `metal:3.2`)

`metal:3.2` is attested at **L3** in
[docs/attestations/metal_ci_2026-12-18.json](attestations/metal_ci_2026-12-18.json)
from GitHub Actions run `50392936678` (`9cd776d`, macOS 26.7.3 / `25G342`,
`Apple Paravirtual device`):

- All **16/16** `metal:3.2` fixtures (compute, graphics, mesh/object) compiled
  through `xcrun -sdk macosx metal` → `.air` → `.metallib`.
- `msl41/ordered/ko.metal` was skipped because `-std=metal4.1` is unavailable in
  Xcode on that runner; `metal:4.1` remains **L2**.
- **7/7** live compute kernels passed via zero-SDK `std.metal_rt`
  (`saxpy`, `histogram`, `shared_reverse`, `subgroup`, `trap_barrier`,
  `subgroup_wide`, `coop_mma`).
- **2/2** live `std.gpu` backend `6` tests passed (sync `@gpu_launch`, async
  queue + `@gpu_launch_async` + `gpu_queue_wait` + `gpu_sync` + caps).
- **4/4** live offscreen graphics tests passed (triangle rasterization, mixed
  compute + depth occlusion, perspective/flat varyings + texture sampling +
  `discard_fragment()` + MRT + `frag_depth`, and compute `texture2d`
  write/readback). The object → mesh → fragment test was skipped live because
  `Apple Paravirtual device` does not advertise `MTLGPUFamilyMetal3`.

Note that physical Apple Silicon and Intel discrete hardware, live mesh/object
execution, real weak-memory timing, and denormal behavior beyond the
paravirtualized runner remain unverified.

## Offline verification (L2)

No Apple hardware or macOS compiler is needed:

```bash
# Compile now; inspect/emit MSL on any host
./build/ficshc --gpu=metal:3.2 --gpu-emit-only --gpu-emit-dir=build/art saxpy.fsc

# Static verifier (MSL subset + types/address spaces + bundle metadata)
python3 tools/verify_metal_msl.py build/art/saxpy.metal

# Verify the embedded FICSHGPU bundle of a host binary too
python3 tools/verify_metal_msl.py build/art/saxpy.metal --bundle ./saxpy_bin

# Execute the emitted MSL on the CPU reference model
python3 tools/sim_metal_msl.py build/art/saxpy.metal --kernel ficsh_k_saxpy --wg 8,1,1
```

- `tools/metal_msl.py` is the shared lexer/parser/AST for the emitted subset.
- `tools/verify_metal_msl.py` is the `spirv-val` analogue: it checks MSL syntax,
  types, address-space casts, vector types, kernel ABI/attributes, atomic
  rules, SIMD-group type limits and bundle metadata/blob consistency. It
  rejects forbidden MSL features (double, long long, cross-address-space pointer
  casts, `goto`, strings, arbitrary calls).
- `tools/sim_metal_msl.py` parses the actual emitted MSL and executes it with a
  deterministic workgroup/SIMD scheduler: per-thread private memory, per-
  workgroup shared memory, barriers/deadlock checks, SIMD-group collectives,
  32-bit atomics/CAS, trap records and byte-addressed global memory. It checks
  no GPU timing or weak memory-model reorderings.
- `tests/gpu/test_metal_offline.py` (registered as `metal-offline` in
  `tests/run_gpu_tests.sh`) drives compile → verify → simulate → bundle checks
  and negative gating tests.

**Verification ceiling:** offline checks establish the project's L2 level
(static + simulated semantics). Apple's acceptance of the MSL, real driver
scheduling, hardware divergence, weak memory-model timing, denormals and the
Objective-C runtime ABI remain L3 hardware checks and are not claimed here.

## Graphics workloads (implemented, L2 offline verified)

The Metal graphics stack (`@vertex`, `@fragment`, `@mesh`, `@object`, varyings,
discard, MRT, depth output, textures/samplers, shadow compare, and screen-space
derivatives) is implemented for `metal:3.2` / `metal:4.1` and verified offline
at L2:

- **Stages & entry points**:
  - `@vertex` (`-> f32x4` clip-space position; `@vertex_id()`, `@instance_id()`).
  - `@fragment` (`-> f32x4` RGBA color; `@frag_coord()`, `@front_facing()`,
    `@discard_fragment()`, `@frag_depth(f32)`, `@color_out(0..3, f32x4)`).
  - `@mesh` (`-> void`, optional `workgroup = [x, y, z]`, default `[32, 1, 1]`,
    max 64 vertices/primitives; `@mesh_set_vertex(vid, pos)`,
    `@mesh_set_vary(vid, slot, val)`, `@mesh_set_index(idx, vid)`,
    `@mesh_set_prim_count(n)`, `@mesh_payload_get(0..15)`).
  - `@object` (`-> void`, optional `workgroup = [x, y, z]`, default `[32, 1, 1]`;
    `@object_dispatch_mesh(gx, gy, gz)`, `@object_payload_set(0..15, val)`).
  - When object/mesh shaders use payload intrinsics, the module emits
    `struct __ficsh_payload { uint data[16]; };` bound as
    `object_data [const] __ficsh_payload& __payload [[payload]]`.
  - [Vulkan](vulkan_graphics.md) accepts the same vertex and fragment entry points.
    Vulkan 1.3 and 1.4 also accept object and mesh. Native AMD, SASS and PTX
    continue to compile compute entries in mixed builds.
- **Stage I/O & varyings**:
  - `@vary_out(0..7, f32x4)` / `@vary_out_flat(0..7, f32x4)` in `@vertex` and
    `@vary_in(0..7)` / `@vary_in_flat(0..7)` in `@fragment`, lowered to
    `[[user(locN)]]` / `[[user(locN), flat]]` across `__ficsh_vs_out` and
    `__ficsh_fs_in [[stage_in]]`.
  - Cross-stage verification confirms every fragment input varying exists in
    `__ficsh_vs_out` with a matching `flat` qualifier.
- **Textures, samplers & compute interop**:
  - `@tex_sample_2d(tex, samp, uv)` (fragment-only implicit LOD),
    `@tex_sample_lod_2d(tex, samp, uv, lod)` (all GPU stages),
    `@tex_gather_2d(tex, samp, uv)`, `@tex_read_2d(tex, x, y)`,
    `@tex_write_2d(tex, x, y, col)`, `@tex_size_2d(tex)`, and
    `@depth_sample_2d(dtex, samp, uv, cmp)` (shadow compare).
  - Slots: textures `0..7` (`[[texture(n)]]`), samplers `0..3` (`[[sampler(m)]]`);
    conflicting access modes on the same texture slot are rejected at compile time.
- **Screen-space derivatives**: `@dfdx(f32)`, `@dfdy(f32)`, and `@fwidth(f32)`
  (fragment-only).
- **Middle-end & bundle v2 metadata**:
  - IR opcodes `211..226` (`GpuDiscard`, `GpuVaryOut`, `GpuVaryIn`, `GpuColorOut`,
    `GpuFragDepth`, `GpuDeriv`, `GpuTexSample`, `GpuTexRead`, `GpuTexWrite`,
    `GpuTexSize`, `GpuDepthSample`, `GpuMeshSetVertex`, `GpuMeshSetVary`,
    `GpuMeshSetIndex`, `GpuMeshSetPrims`, `GpuDispatchMesh`).
  - `gpu_stage_is_entry` / `gpu_is_gpu_entry` thread all stages through G0
    lowering, audit, divergence, variants, bundle packaging, and
    `--gpu-emit-only`. `gpu_str_normalize_single_exit` preserves non-void `Ret`
    values. Bundle v2 meta offset `+76` records stage (`0` = compute, `2` = vertex,
    `3` = fragment, `4` = mesh, `5` = object). Graphics-only binaries embed
    their `FICSHGPU` bundle even without `@gpu_launch`.
- **Offline verification & CPU reference rasterizer (L2)**:
  - `tools/metal_msl.py`, `tools/verify_metal_msl.py`, and `tools/sim_metal_msl.py`
    parse, statically type/ABI-check, and execute all graphics stages,
    perspective-correct & flat varyings, MRT, `frag_depth`, `discard_fragment`,
    2D/depth textures with mipmaps/linear filtering/gather/compare, finite-difference
    screen-space derivatives, and `@object -> @mesh -> @fragment` rendering.
  - Fixtures: `tests/gpu/metal/triangle.fsc`, `gfx_depth_mixed.fsc`,
    `textured_vary.fsc`, `tex_compute_shadow.fsc`, and `mesh_object.fsc`.

Remaining items outside offline MSL L2:

1. **True MSL-spec compute ceilings** (not safely emulable in MSL source):
   no `f64`/`double`, no general 64-bit atomics, and no ordered atomics before
   `metal:4.1`. Hardware `simdgroup_matrix` tiling for `@coop_mma_16x16x16_f16_f32`
   (currently exact scalar fallback) and `GpuMatrix*` IR remain follow-on.
2. **Advanced graphics niceties**: 3D/cube/array texture bindings, configurable
   `@mesh` vertex/primitive caps, blending/stencil state descriptors, and ray
   tracing.
3. **Host runtime & L3 hardware validation**: `std.gpu` Objective-C/Metal HAL
   now covers compute (`GPU_BACKEND_METAL = 6` via `std.metal_rt`); render-pass
   HAL integration and live Apple Silicon / Intel discrete hardware tests remain
   follow-on.
4. **Cross-backend graphics**. Compare shared shader fixtures against the
   [Vulkan rendering tests](../tests/gpu/test_vulkan_graphics.sh) on additional devices.

This document tracks the Metal MSL backend: `metal:3.2` is L3-attested for
compute (and `.metallib` compile-verified for graphics/mesh/object) via CI on
`Apple Paravirtual device`; `metal:4.1` remains L2 offline-verified.
