# Phase 5 · Vulkan graphics in FicshScript

**Implementation status, December 26, 2026.** The starting revision
`64c6faa` accepted the triangle for Metal and rejected it for Vulkan.
The [current guide](vulkan_graphics.md) describes the implemented API.
The [graphics suite](../tests/gpu/test_vulkan_graphics.sh) checks emission,
offscreen pixels and presentation. See [hardware evidence](attestations/rx7800xt_vulkan_graphics.json)
for the driver, configurations and timing scope.

| Milestone | Current result |
|---|---|
| First draw | Embedded modules, typed arguments, full clear and draw readback, partial creation failure, checked vertex and mesh faults |
| Presentation | XCB and Wayland live on Linux. Fenced and fallback retirement tested. Win32 through Wine and Android through an API 34 emulator. Both macOS targets cross-built |
| Raster | Multiple vertex and instance streams, indexed and indirect draws, depth, stencil, MRT, MSAA, queries and dynamic raster state |
| Shared images | Combined and dedicated compute queues, timeline dependencies, shadow sampling, mip chains, arrays, cubes, volumes, signed and unsigned storage and block-compressed textures |
| Advanced | Direct and indirect mesh, task payloads, triangle tessellation, geometry, fixed and variable sampled-image tables, multiview and pixel interlock |
| Ray tracing | Triangle and procedural geometry, BLAS and TLAS updates, inline queries, six stages, shader binding table and stack sizing. See [ray tests](../tests/gpu/graphics/ray_live.fsc) |
| Release | [Scene](../examples/vulkan_scene.fsc), six-host cross-builds, Lavapipe and RADV live runs and a local timing sample |

**Coverage still needed.** Native Windows, macOS and physical Android runs,
additional GPU vendors and decoded pixel checks beyond BC1. Pitched copies
passed for all 54 block formats on SwiftShader and all 16 BC formats on
RADV and Lavapipe. See the [SwiftShader limitation](vulkan_graphics.md#verification-and-limits).
The remaining checklist preserves the original design goals. The shipped
API uses device-owned handles, per-stage argument snapshots and a shared
queue timeline. It uses concurrent sharing between queue families and a
device-local Vulkan pipeline cache. See the guide for the public contracts.

**Start with one triangle.** Build one `.fsc` executable with the existing shaders,
run it without shader files or a window, and check the pixels on Lavapipe and a
Radeon RX 7800 XT.

**Ship a complete scene.** Run one textured, physically based scene both
offscreen and in a resizable window. Compute generates part of the
scene. Indexed draws work on the baseline path. A mesh path renders the same
geometry on capable devices.

## Scope and order

| Milestone | Deliverable | Evidence required to close it |
|---|---|---|
| 1. First draw | Vulkan 1.4 and explicit 1.3, vertex and fragment shaders, typed arguments, offscreen draw and readback | Correct pixels from the embedded bundle on software and hardware, clean validation, checked shader fault reported |
| 2. Presentation | Surface selection, swapchain, acquire, submit, present and recreation | Linux window survives repeated resize, minimize, restore and shutdown with multiple frames in flight |
| 3. Raster graphics | Vertex input, indexed, instanced and indirect draws, depth, stencil, blending, multiple targets and multisampling | Overlapping geometry, instance offsets, culling, stencil masks, blending and resolves match reference pixels |
| 4. Textures and compute | Images, sampling, descriptors, shader derivatives, shadows and shared compute resources | A draw samples a compute-generated texture and a later pass reads the result without a CPU copy |
| 5. Advanced graphics | Task and mesh, bindless resources, tessellation and geometry on supporting devices | Each path has a positive rendering test and a missing-feature test. Fallback rendering works with optional features hidden |
| 6. Portability and release | Additional window systems, older Vulkan targets, examples, evidence and performance | Published support by feature, driver and platform, with a reproducible scene and measurements |

Milestones 2 and 3 can proceed independently after 1. Start image sampling as soon
as the offscreen image and binding contracts exist. The first window needs only
the triangle. The scene needs 3 and 4. Run the portability tests as each feature
lands. Ray tracing has a separate workstream below.

Keep the [current target rules](gpu.md#1-choose-the-device-code). Default,
`--gpu=auto` and `--gpu=vulkan` select Vulkan 1.4 only. Name each additional
image explicitly. Emit SPIR-V directly and load Vulkan through `std.dynlib`.
An application build must work without a GPU, Vulkan SDK, external shader
compiler, assembler or linker.

## 1. First draw in four reviewable changes

### 1A. Make shader stages explicit

- [ ] Replace the blanket rejection in [limits.fsc](../compiler/gpu_ir/limits.fsc)
  with a shared stage and operation support check for each target variant.
  Enable a combination only alongside its emitter. Point errors at unsupported
  operations in the source, including in helpers after inlining. Keep
  `@gpu_launch` exclusive to compute.
- [x] In [spv_driver.fsc](../compiler/spirv/spv_driver.fsc), visit supported
  graphics entries as well as kernels. Split stage setup, built-ins, exits and
  execution modes out of [spv_emit.fsc](../compiler/spirv/spv_emit.fsc). Reuse
  the existing type, arithmetic, memory and structured control-flow lowering.
  Start with a vertex-ID triangle and constant fragment color. Preserve compute
  output byte for byte for the reference fixtures.
- [x] Emit one module per entry and Vulkan target. Store the vertex return in
  `Position` and the fragment return at location 0 before the SPIR-V void return,
  including early returns. Map IDs to `VertexIndex` and `InstanceIndex`, and
  fragment inputs to `FragCoord` and `FrontFacing`. Use `OriginUpperLeft` on
  fragments. Exclude compute workgroup modes and built-ins from both stages.
  Update the assembly listing and verifier. Follow the [Vulkan SPIR-V rules](https://docs.vulkan.org/spec/latest/appendices/spirvenv.html).
- [x] Extend `SpvKernelBlob` and the Vulkan writer in
  [bundle.fsc](../compiler/gpu_pkg/bundle.fsc). Keep the 88-byte v2 record and
  write its stage at offset 76 via `gpu_pkg_meta_tail_stage`. Compute encodes
  as **0** on disk even though its internal stage is **1**. Vertex, fragment,
  mesh and object encode as 2, 3, 4 and 5. Tessellation and geometry use
  7–9 and the six ray stages use 10–15. Preserve graphics-only embedding
  without a launch site. Test mixed compute, Vulkan and Metal bundles.

### 1B. Bind real shader arguments and preserve memory checks

- [x] Compile the unchanged shader bodies in
  [triangle.fsc](../tests/gpu/metal/triangle.fsc). They exercise a vertex slice,
  a scalar offset, fragment tint and width, two built-in IDs, facing and branches.
  Add a host harness. The fixture's own `main` immediately returns.
- [ ] Add the host operations described below. Generate a versioned reflection
  table alongside the bundle in read-only storage, indexed by bundle metadata
  row. Include argument layout, buffer references, stage inputs and outputs,
  descriptor types, access modes and required features. Derive host packing and
  shader offsets from one layout. Check bounds and versions before use. Leave
  existing compute records and their storage-buffer offsets intact.
- [ ] Replace the compute coordinates in `spv_emit_strategy_a_trap` for graphics.
  Record the stage, shader, draw, source line and vertex/instance or pixel.
  Preserve first-fault reporting at ticket observation, before readback, and
  exit 134. Handle helper invocations and define safe outputs for failed lanes.
  Check [stage storage and atomic features](https://docs.vulkan.org/refpages/latest/refpages/source/VkPhysicalDeviceFeatures.html)
  when instrumentation needs them. Fail with a named missing feature if a
  requested check cannot run. Never silently disable checks.

### 1C. Open a graphics device and read back a clear

- [x] Extend [std.gpu](../std/gpu.fsc) device selection with an explicit graphics
  request before instance and device creation. Reuse the Vulkan loader, device,
  allocation registry, queues, submission slots and tickets. Require a graphics
  and compute queue for the initial path. Ignore `FICSH_GPU_COMPUTE_QUEUE=1`
  for graphics selection. A compute-only backend cannot satisfy `gfx_init`.
  Keep ordinary `gpu_init` behavior and count only compute entries when ranking
  compute coverage in mixed bundles.
- [x] Load graphics commands only for graphics devices. Query and enable
  [dynamic rendering](https://docs.vulkan.org/refpages/latest/refpages/source/VK_KHR_dynamic_rendering.html)
  and [synchronization2](https://docs.vulkan.org/refpages/latest/refpages/source/VK_KHR_synchronization2.html).
  Validate feature chains, structure sizes, alignment, offsets and missing
  function pointers. Allocate graphics state lazily. Headless use needs no
  surface extensions, display server or swapchain.
- [x] Create a 64×64 RGBA8 UNORM image with color-attachment and transfer-source
  usage. Bind compatible memory, make a view, clear, transition, copy to staging,
  wait, invalidate non-coherent memory when necessary and compare every texel.
  Test partial initialization failure and teardown. This change can run alongside 1A and 1B.

### 1D. Draw and verify the triangle

- [x] Create shader modules from the executable, a pipeline layout and a graphics
  pipeline. Record viewport, scissor, clear, bind, draw, end rendering and
  readback. Run from an empty directory. Validate interior and background
  pixels, horizontal gradient, offset, reversed winding and instance selection.
  Deliberately submit a too-short vertex slice in a separate checked process.
- [x] Verify both target versions independently, the default build, an explicit
  dual-version build and `--gpu=off`. Test a missing shader, wrong stage,
  mismatched argument type, wrong device and an unsupported target. Require
  both driver runs to pass before announcing the first draw.

### Proposed host API and ownership

Keep the shader source portable across Metal and Vulkan. Put graphics functions
in a new `std.gfx` module, with Vulkan implementation files for device setup,
images, pipelines, recording and presentation. Share the existing `GpuDevice`,
`GpuQueue`, `GpuBuf[T]` and `u64` tickets with `std.gpu`. One graphics device
can dispatch compute and draw using the same allocations. Start with Vulkan
as the first implementation of this host API.

| Proposed operation | Contract |
|---|---|
| `gfx_init` | Take a device choice, optional native window and feature requests. Return a graphics-capable `GpuDevice` released by `gpu_shutdown`. Expose enabled features, format support and limits through `gfx_caps`. |
| `@gfx_shader(vs_tri)` | Resolve a shader declaration to its bundle identity and stage at compile time. Handle imported names and explicit generic specializations. |
| `gfx_pipeline_create` | Accept shader references, attachment formats, sample count and fixed-function state. Link just the selected stages. Reject incompatible interfaces and formats before submitting work. |
| `@gfx_args(&cmd, vs_tri, gpu_slice(&verts), x_off)` | Check argument types and pack a snapshot for this stage of the bound pipeline. Require the matching shader identity. Bind fragment arguments independently. |
| `gfx_begin`, `gfx_begin_pass`, `gfx_bind_pipeline`, `gfx_draw`, `gfx_end_pass`, `gfx_submit` | Record one or more passes. Submission returns a status and writes a ticket for `gpu_wait` or `gpu_poll`. Allow explicit cancellation of an unsubmitted recording. |
| `gfx_bind_image`, `gfx_bind_sampler`, `@gfx_dispatch` | Bind views and samplers by slot. Type-check a compute dispatch recorded outside a render pass. |
| `gfx_acquire`, `gfx_present` | Borrow a swapchain image for one frame. Report recreation, surface loss and device loss distinctly. |

Factor static reference resolution and argument checking out of
[lower_gpu_launch](../compiler/frontend/expr_postfix.fsc) and reuse the
[host argument packer](../compiler/gpu_pkg/bundle.fsc). On the existing Vulkan
buffer-device-address path, push a small table of per-stage argument addresses
and a trap address. Store aligned argument blocks in submission-owned memory.
Test two stages with different values at argument offset zero and two draws
with different values in one recording. Keep compute's push layout unchanged.

Use `@must_use` for fallible operations and the existing resource annotations
for owned images, views, samplers, pipelines, recordings and swapchains. Track
the owning device and generation. Pin references from recording through
completion, including buffers nested in arguments. Cancellation releases
recording references. A timeout leaves pending work alive. Test stale copies,
cross-device use, premature destruction, repeated cleanup, allocation failures
and shutdown with work pending. Preserve the [queue and ticket rules](stdlib.md#queues-launches-and-tickets).

## 2. Bring the triangle to a window

- [x] Borrow an application-owned native window. Start with XCB and Wayland.
  Select the required instance extensions up front, create the surface and
  check presentation support for that surface before selecting the device.
  Enable `VK_KHR_swapchain` only for presentation. Support distinct graphics
  and present families with concurrent sharing first.
- [x] Negotiate extent, format, color space, usage, image count and present mode.
  Start with FIFO. Give each frame its own reusable command and allocation
  storage. Use [binary acquisition semaphores](https://docs.vulkan.org/refpages/latest/refpages/source/vkAcquireNextImageKHR.html)
  and [binary present waits](https://docs.vulkan.org/refpages/latest/refpages/source/vkQueuePresentKHR.html).
  Keep a [render-finished semaphore per swapchain image](https://docs.vulkan.org/guide/latest/swapchain_semaphore_reuse.html).
  Use internal timelines or fences for submission completion. A draw ticket
  alone cannot prove the presentation engine released a resource.
- [x] Handle zero extent, resize, suboptimal and out-of-date results, abandoned
  frames, surface loss and device loss. Retain old swapchain resources until
  presentation is finished. Use [presentation fences](https://docs.vulkan.org/refpages/latest/refpages/source/VK_KHR_swapchain_maintenance1.html)
  when available and test retirement without the extension. Rebuild
  format-dependent pipelines when necessary.
  Validate an extended resize loop, including image counts different from the
  number of frames in flight. Avoid device-wide waits in the steady-state loop.

## 3. Complete the raster pipeline

- [x] Match the [Metal fixtures](../tests/gpu/metal/) with upper-left framebuffer
  coordinates, positive clip-space Y up, depth in 0..1 and counterclockwise
  front faces in normalized device coordinates. Use a [negative-height viewport](https://docs.vulkan.org/refpages/latest/refpages/source/VkViewport.html)
  on modern Vulkan. Test asymmetric geometry, culling and fragment coordinates.
- [x] Add perspective and flat varyings, multiple color attachments, discard,
  depth-only passes and [fragment depth replacement](https://docs.vulkan.org/refpages/latest/refpages/source/FragDepth.html).
  A normal fragment return supplies the final color at location 0, including
  after an earlier `@color_out(0, ...)`. Check types, locations,
  interpolation and required writes along all live paths. Test two unrelated
  pipeline pairs in the same module against the [interface rules](https://docs.vulkan.org/spec/latest/chapters/interfaces.html).
- [x] Support typed vertex layouts alongside buffer reads by vertex ID. Add
  usage-aware buffer allocation for vertex, index, uniform and indirect data.
  Cover points, lines, triangles, strips, primitive restart, base vertex, first
  instance, 16/32-bit indices, indirect draws and optional multi-draw/count.
- [ ] Expose viewport, scissor, rasterization, depth bias, depth/stencil tests,
  blending, write masks, multisampling and resolve. Cache pipelines by shader
  variants, layout, formats, samples and static state. Test cache separation
  and reuse across frames. Compare occlusion with
  [gfx_depth_mixed.fsc](../tests/gpu/metal/gfx_depth_mixed.fsc).

## 4. Share images between drawing and compute

- [x] Add image, view and sampler handles, format and usage queries, uploads,
  copies, mip generation and readback with explicit row pitch. Start with 2D
  color, depth and storage images. Extend to arrays, cube maps, 3D, sRGB,
  floating-point, integer and compressed formats where supported.
- [x] Lower the existing texture operations in vertex, fragment and compute
  code. Cover size, fetch, write, implicit and explicit LOD, gather, comparison
  sampling, derivatives and discard. Check derivative use in divergent flow.
  Validate [textured_vary.fsc](../tests/gpu/metal/textured_vary.fsc) and
  [tex_compute_shadow.fsc](../tests/gpu/metal/tex_compute_shadow.fsc).
- [x] Start with ordinary descriptor sets. Reserve set 0 for internal and
  buffer bindings. Use disjoint image and sampler bindings in set 1. Generate
  deterministic slot mappings from reflection. Check type, access, format,
  stage visibility and device limits. Snapshot descriptors until completion.
  Keep existing fixed slots usable as arrays and typed resources are added.
- [x] Add a typed compute dispatch to the recorder outside render passes so
  kernels can bind images and share a submission with draws. Keep existing
  launches working. Reject incompatible open batch or pass states explicitly.
  Track full image ranges and layouts. Retain referenced buffers through
  submission completion. Derive [synchronization](https://docs.vulkan.org/guide/latest/synchronization_examples.html)
  for upload → sample, compute → indirect draw, compute → sample, render →
  compute and render → transfer. Use concurrent sharing for resources
  crossing queue families and roll back unsubmitted state on cancellation.

## 5. Add advanced paths by capability

Query and enable each requested feature independently. Mirror the reserved
[graphics flags](../compiler/core/config.fsc) in the runtime. Keep target
eligibility separate from features enabled on the actual device. Report
`GPU_ERR_UNSUPPORTED` with the missing feature and entry name. Let the
application select a simpler pipeline explicitly.

### Task and mesh

- [x] Map the existing `@object` spelling to `TaskEXT` and `@mesh` to `MeshEXT`
  through [VK_EXT_mesh_shader](https://docs.vulkan.org/refpages/latest/refpages/source/VK_EXT_mesh_shader.html).
  Support mesh-only and task-plus-mesh producers, payloads, direct and indirect
  draws. Check task and mesh feature bits separately, plus workgroup, payload,
  shared-memory, vertex, primitive and output limits.
- [x] Address the ordering in [mesh_object.fsc](../tests/gpu/metal/mesh_object.fsc).
  Lane zero dispatches tasks, and mesh output writes precede the primitive
  count. [SPV_EXT_mesh_shader](https://github.khronos.org/SPIRV-Registry/extensions/EXT/SPV_EXT_mesh_shader.html)
  requires uniform execution of the dispatch and output-count operations.
  Dispatch terminates its block and both output counts must precede output
  stores. Stage the existing calls in workgroup memory, synchronize and emit
  the operations in a uniform epilogue. Derive a bounded vertex count and
  validate complete index triples before copying outputs. Preserve collective
  participation on fault paths. Reject ambiguous writers and invalid exits.
- [x] Test the unchanged fixture, empty output, several workgroups, invalid
  counts and missing features. Match an indexed reference image on hardware.

### Bindless resources and other programmable stages

- [x] Extend the fixed-slot API with typed descriptor arrays. Check the specific
  [descriptor indexing features](https://docs.vulkan.org/refpages/latest/refpages/source/VkPhysicalDeviceDescriptorIndexingFeatures.html)
  each shader needs. Test nonuniform indices, partial binding, stale handles
  and updates with draws outstanding.
  Keep the public API independent of the [deprecated descriptor buffer extension](https://docs.vulkan.org/refpages/latest/refpages/source/VK_EXT_descriptor_buffer.html).
- [x] Add tessellation control and evaluation as a pair, plus geometry shaders.
  Define patch sizes, topology, per-patch and per-vertex interfaces, tessellation
  levels, geometry streams and limits. Extend stage IDs without renumbering
  existing values. Verify a subdivided patch and a geometry expansion against
  precomputed geometry. Test unsupported combinations with mesh pipelines.
- [x] Cover multiview, occlusion and timestamp queries, optional fragment
  interlock and extended dynamic state in separate feature tests.

### Ray tracing workstream

The runtime detects ray queries and [ray tracing pipelines](https://docs.vulkan.org/guide/latest/extensions/ray_tracing.html)
independently. The [ray fixture](../tests/gpu/graphics/ray_live.fsc) verifies
triangle and procedural intersections, misses, candidate rejection, callable
output, instance IDs, animated refits and invalid resource lifetimes. The
[shader contracts](vulkan_graphics.md#ray-tracing) specify the payload,
one hit and one miss group per pipeline and the optional callable group.
The graphics suite also runs the indexed scene with ray tracing disabled.

## 6. Portability and release

| Track | Implementation and acceptance |
|---|---|
| Vulkan 1.3 and 1.4 | Test separate and combined builds. Pick the highest compatible set of linked stages with matching reflection. Force each version using `FICSH_GPU_VK_VERSION`. Run with and without optional features. |
| Explicit 1.2 | Add a classic render pass and framebuffer path, legacy barriers and fence submission. Test with dynamic rendering and synchronization2 unavailable. |
| Explicit 1.0 and 1.1 | Adapt the existing tagged storage-buffer path for stage arguments, device limits and traps. Handle positive-only viewports on 1.0. Test the appropriate SPIR-V version and shader subset. Keep all compute versions green throughout. |
| Other devices | Let graphics initialization select an explicitly bundled storage-buffer variant on devices missing address or integer features. Test selection before the current Vulkan 1.2+ device-address requirement can reject the device. |
| Mixed builds | Keep native AMD, SASS and PTX compute-only. Emit compute for those targets and graphics for capable targets. Report omitted stages per target and diagnose any entry with no eligible target. |
| Window systems | Add Win32, Android native windows and macOS Metal surfaces through MoltenVK. Reuse portability enumeration. Test real acquire/present and window recreation per platform. Record cross-compilation separately. |

### Release scene

Use one small, repository-owned scene with a textured mesh, several instances,
a shadow pass, physically based lighting and tone mapping. Generate instance
data or a material texture with a compute shader each frame. Let the viewer
move the camera and switch between indexed and mesh rendering when available.
Use fixed camera poses and time steps for offscreen image comparisons. Check
the shadow map, final image and selected draw path so an accidental fallback
cannot pass a mesh test. Run a second time with mesh and bindless features
hidden. The indexed path must still render the scene.

### Verification throughout the work

1. **Offline.** Register graphics tests in [run_gpu_tests.sh](../tests/run_gpu_tests.sh).
   Change `bad_vs_vk` and `bad_mesh_vk` in [test_metal_offline.py](../tests/gpu/test_metal_offline.py)
   as each stage lands. Retain negative tests for unsupported combinations.
   Verify entry models, locations, decorations, bindings, execution modes,
   stage tags, linked bytes and deterministic emission. Include diagnostics
   under `--check` and run actual code generation separately.
2. **Software Vulkan.** Use [gpu_env.sh](../tests/gpu/gpu_env.sh) and add
   graphics-specific probes. Require `FICSH_GPU_REQUIRE=tools,lavapipe,validation`
   in the Linux GPU job. Capture stdout and stderr for `gpu_vk_val_clean`.
   Run core, synchronization and GPU-assisted validation in supported
   configurations. Require clean logs and report skips by feature. Test
   missing features through the existing [test layer](../tests/gpu/vk_layer/).
3. **Hardware and presentation.** Start with RADV on the RX 7800 XT. Add
   NVIDIA and Intel driver runs, then mobile and portability drivers. Use
   deterministic scene inputs, exact clear values and interior pixel probes.
   Document format-specific tolerances for filtered and lit images. Preserve
   expected, actual and difference images on failure. Check window presentation
   in a separate job with a display.
4. **Regression and performance.** Run the full suite, Metal checks, all memory
   modes, all six host builds, shared-library checks and both fast/off bootstrap
   fixpoints. Regenerate the archetype registry if frontend globals change.
   Measure cold pipeline creation, warmed CPU submission, GPU frame time,
   allocation churn and compute regressions separately, with validation off.
   Record resolution, workload, build flags, hardware and driver.

Run this offline check from the repository root with a rebuilt compiler.

```bash
set -eu
art=$(mktemp -d)
trap 'rm -rf -- "$art"' EXIT
for version in 1.3 1.4; do
    dir="$art/$version"
    mkdir "$dir"
    ./build/ficshc --gpu="vulkan:$version" --gpu-emit-only \
        --gpu-emit-dir="$dir" --debug-gpu=verify,report tests/gpu/metal/triangle.fsc
    for stage in vs_tri fs_tri; do
        spirv-val --target-env "vulkan$version" "$dir/$stage.spv"
        spirv-dis "$dir/$stage.spv" -o "$dir/$stage.spvasm"
    done
    grep -q 'OpEntryPoint Vertex ' "$dir/vs_tri.spvasm"
    grep -q 'OpEntryPoint Fragment ' "$dir/fs_tri.spvasm"
done
```

Publish the triangle, a compute-generated texture and the full scene with
build commands. Update the language spec, GPU and Metal guides, standard library
reference, agent guide and release notes. Extend the [support matrix](gpu_support_matrix.json)
and [checker](../tests/tools/check_gpu_support_matrix.py) with independent
graphics evidence for compilation, offscreen rendering, presentation and
optional stages. Existing Vulkan L3/L4 results cover compute. Link hardware
and timing attestations only after the corresponding graphics runs.
