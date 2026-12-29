# Vulkan graphics in FicshScript

Write shader functions and host code together. `ficshc` emits SPIR-V into the
executable. [`std.gfx`](../std/gfx.fsc) uses the Vulkan loader at run time.
The build needs neither a Vulkan SDK nor an external shader compiler.

## Run a scene

Use **FicshScript 26.3.4.2** and its matching `std/`.
From the repository root on Linux, run

```bash
./build/ficshc -O2 examples/vulkan_scene.fsc -o build/scene
./build/scene > build/scene.ppm
FICSH_SCENE_WINDOW=1 ./build/scene
```

The first scene run writes a binary 640×360 PPM. The second opens an XCB window
and needs an X11 display and `libxcb.so.1`. Use the left and right arrow keys
to orbit, M to switch drawing paths on a mesh-capable device and Escape to exit.
The [scene](../examples/vulkan_scene.fsc) paints a material in compute,
renders a shadow map and draws three spheres and a floor from the same grid.
It uses the same indices, lighting and tone mapping on both paths.

- Set `FICSH_GPU_BACKEND=vulkan` for a hardware adapter or `lavapipe` for a
  CPU Vulkan device. Automatic selection prefers hardware.
- `FICSH_SCENE_MESH=1 ./build/scene > build/mesh.ppm` requests mesh drawing
  offscreen. Exit 77 means the requested path is unavailable.
- `FICSH_SCENE_BENCH=1 ./build/scene` runs 120 timed frames after a warm-up.
  It prints setup, mean CPU recording/submission and mean GPU time in
  nanoseconds to stderr. Setup includes resource and pipeline creation.
  Each frame completes before the next, with no image readback in the loop.
  Disable validation for timing. This mode requires timestamp support.

To start smaller, build the [triangle](../tests/gpu/graphics/triangle_live.fsc)
or [compute-to-texture example](../tests/gpu/graphics/texture_live.fsc).
Both use shared shader sources and check their own pixels. Exit zero means success.

```bash
./build/ficshc -I tests/gpu/metal tests/gpu/graphics/triangle_live.fsc -o build/triangle
./build/triangle
./build/ficshc -I tests/gpu/metal tests/gpu/graphics/texture_live.fsc -o build/texture
./build/texture
```

## Targets and capabilities

The default, `--gpu=auto` and `--gpu=vulkan` bundle **Vulkan 1.4 only**.
For 1.3 too, build with `--gpu=vulkan:1.4,vulkan:1.3`. To test one path, set
`FICSH_GPU_VK_VERSION=1.3` at run time. A newer driver cannot add a missing
shader image. A mixed build can include native AMD, NVIDIA SASS or PTX compute
alongside graphics. See [GPU target selection](gpu.md#1-choose-the-device-code).

| Target | Graphics path |
|---|---|
| Vulkan 1.0 and 1.1 | Vertex and fragment, classic render passes, tagged storage-buffer arguments, 64 bytes of push constants per stage including instrumentation. The 1.0 vertex module flips Y. |
| Vulkan 1.2 | Classic render passes with device-address arguments. Nonuniform texture selection requires the corresponding device feature. |
| Vulkan 1.3 and 1.4 | Dynamic rendering when enabled, classic fallback, optional task, mesh, tessellation, geometry, variable descriptor arrays, ray queries and ray pipelines. |
| Metal | The [Metal backend](metal_backend.md#graphics-workloads-implemented-l2-offline-verified) shares the portable shader syntax. The host API here opens Vulkan. |

Check `gpu_is_valid(&device)` after initialization. `gfx_caps(&device)` returns
the enabled high capability word. Use the `GPU_CAP_HI_GFX_*` and
`GPU_CAP_HI_RT_ROBUSTNESS2` constants from `std.gpu`. Query hardware limits and
memory usage with `gfx_limits(&device, &limits)` (`max_image_2d`,
`max_memory_allocations`, `buffer_image_granularity`, `device_mem_bytes`,
`allocated_mem_bytes`, `slab_count`, `dedicated_count`, `is_software`, DRM
major/minor numbers, and adapter `name`). Check `gfx_image_supported` with the
actual size, format, sample count and usage. Handle `GPU_ERR_UNSUPPORTED` when
linking an optional path. Select an alternative pipeline explicitly.
Incompatible stages, resources or recording state return `GPU_ERR_CONFIG`.
`VK_ERROR_DEVICE_LOST` on submit, poll, or wait surfaces as `GFX_DEVICE_LOST`
(`GPU_ERR_DEVICE_LOST = -8`) without aborting, and `robustBufferAccess` /
`VK_EXT_robustness2` are enabled when supported. Use `FICSH_GPU_VK_VALIDATE=1`
with the Khronos validation layer during development.

To select an adapter explicitly without relying on `FICSH_GPU_BACKEND`, open
with `gfx_init_ex(&desc)` (or `gfx_init_window_ex(&desc, platform, display, window)`),
`gfx_init_kind(index, GFX_DEVICE_HARDWARE | GFX_DEVICE_SOFTWARE | GFX_DEVICE_AUTO)`,
or `gfx_init_drm("/dev/dri/renderD128")` on Linux (matches `stat(path).st_rdev`
major/minor against `VkPhysicalDeviceDrmPropertiesEXT`). Set
`GfxInitDesc.staging_cap` or call `gfx_set_staging_cap(&dev, max_bytes)` to
control the per-recording staging overflow budget (default 256 MiB).

## Record a frame

Import both `std.gpu` and `std.gfx`. Every status in this sequence must be
checked. The [triangle harness](../tests/gpu/graphics/triangle_live.fsc)
contains a complete program with uploads, cancellation, draws and readback.

1. Open `var dev = gfx_init(0)` for offscreen work. After the validity check,
   register `defer gpu_shutdown(&dev)`. Use `gpu_queue`, `gpu_alloc[T]`,
   `gpu_upload` and `gpu_free` as for [compute](stdlib.md#stdgpu).
2. Create a device-owned image with `gfx_image_create`. For a readable
   RGBA8 target use `GFX_RGBA8`, one sample and `GFX_COLOR | GFX_TRANSFER_SRC`.
   Create a pipeline from `gfx_pipeline_desc(@gfx_shader(vs), @gfx_shader(fs), GFX_RGBA8)`
   and `gfx_pipeline_create(&dev, &desc, &pipeline)`. Keep pipelines between
   frames. A device-local Vulkan pipeline cache is shared across creations.
3. Call `gfx_begin(&dev, &cmd, upload_bytes)` on a stable `GfxCmd`. Zero is
   fine for a small frame without uploads; larger single-frame uploads overflow
   into temporary staging chunks up to the device's staging cap (256 MiB by
   default, configurable via `gfx_set_staging_cap` or `GfxInitDesc.staging_cap`).
   The recorder reserves 64 KiB beyond `upload_bytes` in the base staging buffer
   for arguments, traps and alignment. Use `defer gfx_cancel(&cmd)` to roll back
   layout changes and external ownership transitions on early return.
4. Bind sampled images and samplers before the pass. Start with
   `gfx_pass(image)`, optionally set `pass.render_area` to restrict a
   partial-damage pass, then call `gfx_begin_pass(&cmd, &pass)` and
   `gfx_bind_pipeline(&cmd, pipeline)`. A bind resets stage arguments and
   the vertex stream bindings (preserving any clipped scissor). Set arguments
   with `@gfx_args(&cmd, vs, gpu_slice(&vertices), x)`
   and `@gfx_args(&cmd, fs, tint, width)`. This checks types against the
   declaration and snapshots each stage separately. A stage with no arguments
   can use `@gfx_args(&cmd, shader)`.
5. Record `gfx_draw(&cmd, count, instances, first, first_instance)` and
   `gfx_end_pass(&cmd)`. Repeat steps 4–5 for more passes. A single recording
   may also dispatch compute outside passes.
6. Call `gfx_submit(&cmd, &ticket)` (or `gfx_submit_fence_fd(&cmd, &ticket, &sync_fd)`
   on Linux). Use `gpu_wait`, `gpu_wait_timeout(&dev, ticket, timeout_ns)`, or
   `gpu_poll` with the returned `u64`. `gfx_read(&dev, image, dst)` queues and
   waits for a tightly packed copy of level zero. The first row is the top of
   the image. A checked shader fault is reported when observing the submission
   and terminates the process with status 134.

Keep the device alive through all its commands. One recording may be open per
device. Finish an open compute batch before recording. Graphics and compute
recorded with `gfx_begin` share a queue. To submit compute separately, use
`gfx_begin_compute`, record dispatches and copies, and call `gfx_submit`.
When `GPU_CAP_HI_GFX_COMPUTE_QUEUE` is enabled this uses a dedicated compute
family. Both queues follow the same timeline. Their buffers and images use
concurrent sharing, so later submissions observe earlier writes without
a host wait or a queue-family ownership barrier. The fallback runs on the
combined queue with the same command restrictions. Use `gfx_begin` for
render passes, presentation, queries, mip generation and ray pipelines.

The runtime snapshots descriptors, tracks layouts and
conservatively retains buffers until completion. Image barriers name only the
stages and accesses of the uses on both sides, and repeated reads need none.
Memory that the runtime cannot track, `GpuBuf` data and storage images, keeps
a full barrier after each pass while a buffer exists or a storage image is
bound. Draws with the same pipeline, bindings and arguments share one
descriptor set. Keep external synchronization
around access to a device from multiple host threads. A timeout leaves work
pending; use `gpu_wait_timeout(&dev, ticket, timeout_ns)` in watchdogs or
worker-thread stop loops to avoid the fixed 15-second budget of `gpu_wait`.
`gfx_destroy(&dev, &handle)` drains the queue and releases an object immediately;
`gfx_destroy_deferred(&dev, &handle)` invalidates the handle at once and retires
the underlying Vulkan object automatically once prior submissions complete,
without stalling the GPU. Device-owned images up to 4 MiB are sub-allocated
from coalescing memory slabs so long-lived servers can hold thousands of small
pixmaps and glyph masks without exhausting `maxMemoryAllocationCount`, while
larger images and external DMA-BUF imports use dedicated allocations. A stale
copy cannot name a replacement object. Otherwise `gpu_shutdown` reclaims the
device's objects. The handle table grows in pages. Never free a borrowed
swapchain image.

## Drawing and sampling

| Operation | Supported contract |
|---|---|
| Vertex input | Read slices with `@vertex_id()` and `@instance_id()`, or use `@vertex_attr(0..7)` with [up to eight streams](../tests/gpu/graphics/streams_live.fsc). Use `attribute_bindings` to map locations to streams, `stream_strides` for byte strides and `instance_streams` for the per-instance bitmask. Set `attribute_formats` and byte `attribute_offsets`, then call `gfx_bind_vertex_stream(&cmd, binding, &buf)` for each stream. `stride` and `gfx_bind_vertices` are shortcuts for stream zero. Formats are RGBA8 UNORM, RGBA16F and RGBA32F. |
| Primitive assembly | `topology` uses Vulkan values 0–5 for points, line list, line strip, triangle list, triangle strip and fan. Points have unit size. Enable `restart` for strips or fans. `gfx_bind_indices` takes a u16 or u32 buffer. `gfx_draw_indexed` adds a signed base vertex. |
| Indirect drawing | `gfx_draw_indirect` consumes tightly packed Vulkan command records at a byte offset. Its last argument chooses indexed drawing. With `GPU_CAP_HI_GFX_INDIRECT_COUNT`, `gfx_draw_indirect_count` takes a maximum and two additional arguments for the u32 count buffer and its byte offset. `gfx_draw_mesh_indirect` consumes triples of u32 group counts. The caller supplies valid indirect contents. |
| Raster state | `gfx_viewport` sets viewport and scissor together in upper-left pixel coordinates. Clip-space Y points up, depth is 0..1 and the default front face is counterclockwise. Set culling, winding, depth bias, depth comparison and writes, stencil and blend fields before pipeline creation. Use `gfx_scissor` to restrict the scissor separately. With dynamic rendering enabled, set `desc.dynamic_raster = true` and call `gfx_set_raster` after each pipeline bind to vary culling, winding, depth test, depth writes and comparison between draws. |
| Attachments | Up to four colors, a depth or depth/stencil image and individual single-sample resolve images. Match the pipeline formats and sample count. The pass clears unless `load` is set. Set `pass.render_area` (`VkRect2D`) for partial-damage passes (defaults to full extent when zero); the viewport covers the full framebuffer while the initial scissor clips to `render_area`. Use zero colors and omit the fragment stage for a shadow pass. See [raster state and MSAA](../tests/gpu/graphics/raster_live.fsc). |
| Images | 2D `GFX_R8` (1-byte alpha/glyph mask, color/sampled/transfer), RGBA8 and BGRA8 including sRGB, RGBA16F, RGBA32F, D32, D24S8 and D32S8, subject to format support. Storage supports RGBA32F, R32_UINT and R32_SINT. Use `gfx_image_create_swizzle` with `gfx_swizzle(r, g, b, a)` (`GFX_SWIZZLE_*`) for sampled component swizzles (for example forcing alpha to `GFX_SWIZZLE_ONE` on 24-bit XRGB or swapping R↔B); attachment/storage views automatically keep identity swizzle. Use `gfx_upload` / `gfx_upload_rect` with a byte row pitch, `gfx_clear_color` outside a pass, `gfx_copy_image` / `gfx_copy_rect` (supports different image sizes, offsets and non-overlapping self-copy), `gfx_blit_rect` (nearest or linear scaling, flips and format conversion), `gfx_read_rect`, batched `gfx_record_read_rect` + `gfx_readback_copy`, or `gfx_read_rects`. `gfx_texture_create` allocates a full sampled mip chain; call `gfx_generate_mips` after filling the base and inspect any level with `gfx_read_level`. See [2D dirty-region test](../tests/gpu/graphics/dirty2d_live.fsc). |
| Slots | `gfx_bind_image(&cmd, slot, image, storage)` prepares slots 0–7. Use `gfx_sampler_create` for nearest or linear clamp-to-edge sampling with optional depth comparison. `gfx_bind_sampler` uses slots 0–3. Rebind an image after writing it and before sampling. |
| Recorded compute | Set `GfxPipelineDesc.compute = @gfx_shader(kernel)`. Bind the compute pipeline, bind storage images, call `@gfx_args`, then `gfx_dispatch(&cmd, x, y, z)` in workgroups. Use `@gpu_launch` for standalone buffer kernels. |
| Queries | Create a `GFX_OCCLUSION` or `GFX_TIMESTAMP` handle with `gfx_query_create`. Reset with `gfx_query_reset` outside a pass. Pair `gfx_query_begin` and `gfx_query_end` in the same recording, inside one pass for occlusion. After submission `gfx_query_result` waits and returns visibility (zero or positive) or elapsed nanoseconds. |

## Array, cube and volume textures

Use `gfx_texture_shape(&dev, shape, width, height, count, format, &handle)`
for a sampled color texture with a full mip chain. Upload consecutive rows
for all layers, faces or Z slices in one `gfx_upload`. Generate mips, bind
as a sampled image and use the corresponding explicit-LOD operation.
All three take a constant texture slot, constant sampler slot, `f32x4`
coordinates and `f32` LOD. See the [texture test](../tests/gpu/graphics/shapes_live.fsc).

| Shape | Count | Operation and coordinates |
|---|---|---|
| `GFX_ARRAY` | Layer count | `@tex_sample_lod_array` uses u, v and the layer index |
| `GFX_CUBE` | Six square faces in +X, −X, +Y, −Y, +Z, −Z order | `@tex_sample_lod_cube` uses a direction vector |
| `GFX_3D` | Depth | `@tex_sample_lod_3d` uses normalized u, v, w |

## Integer and compressed images

Create a single-sample 2D `GFX_R32_UINT` or `GFX_R32_SINT` image with
`GFX_STORAGE` and the transfer flags you need. Bind with `storage = true`.
Use `@tex_read_u32(slot, x, y)` or `@tex_read_i32(slot, x, y)` with u32
coordinates. The corresponding `@tex_write_u32` and `@tex_write_i32` take
a fourth argument of the matching scalar type. The compiler rejects
conflicting slot types and the runtime checks the actual image format.

Sampled compressed textures accept BC1–7, ETC2, EAC and ASTC LDR formats
when the device advertises the compression feature and format. See the
[format constants](../std/gfx.fsc) and [BC1 test](../tests/gpu/graphics/formats_live.fsc).
Supply precompressed bytes to `gfx_upload_level(&cmd, image, level, src, pitch)`
for **each mip**. Pitch counts bytes between consecutive rows of blocks.
Round each level up to whole blocks, including the final 1×1 mip.
For instance, 7×5 BC1 RGBA needs two rows of two 8-byte blocks each.
`gfx_read_pitched(&dev, image, level, dst, pitch)` copies the same layout,
leaving row padding untouched. A zero read pitch requests tight packing.
Compressed textures do not support automatic mip generation.

## Optional stages

- [Task and mesh](../tests/gpu/graphics/mesh_live.fsc) require
  `VK_EXT_mesh_shader`. Set `desc.mesh` instead of `desc.vertex` and
  optionally set `desc.task` to an `@object` entry. Use `gfx_draw_mesh`.
  Supply at most 64 vertices, 64 triangles and 16 u32 payload words per
  workgroup. Use a single exit and a single dispatch or primitive-count site.
  The compiler stages output in workgroup memory and performs collective
  operations in a uniform epilogue.
- [Descriptor indexing](../tests/gpu/graphics/indexed_live.fsc) uses
  `gfx_bind_indexed_image` with a fixed table of 16 sampled images.
  Bind index zero first. Holes and out-of-range indices use slot zero.
  `@tex_indexed_2d(sampler, uv, index)` samples at LOD 0 and accepts a
  nonuniform u32 index. This requires `shaderSampledImageArrayNonUniformIndexing`.
- [Variable texture tables](../tests/gpu/graphics/heap_live.fsc) require
  `GPU_CAP_HI_GFX_HEAP`. Set `desc.heap_count` to the number of entries.
  Before a pass or dispatch, use `gfx_bind_heap(&cmd, images)` with a slice
  of that length and bind the sampler. Reserve 32 bytes of recording space
  per entry in `gfx_begin`. Use `@tex_heap_2d(sampler, uv, index)` at LOD 0.
  Each table holds single-sample 2D color views. A zero handle fills a hole
  from slot zero, which must be valid. Out-of-range indices also select zero.
  A stale or foreign handle is an error. The runtime checks device and
  descriptor layout limits, specializes the shader bound and keeps each
  draw's descriptors alive until completion. Descriptor pools grow on
  demand. Tables can change between submissions without waiting. The
  16-entry table remains available. This is a sampled-image array using
  Vulkan descriptor indexing. Buffers, storage images and samplers keep
  their own bindings.
- [Tessellation and geometry](../tests/gpu/graphics/patch_live.fsc) use
  triangular patches. Pair `desc.control` with `desc.evaluation`. An optional
  `desc.geometry` takes triangles and emits one strip with at most six vertices.
  These stages require a vertex pipeline.

- [Multiview](../tests/gpu/graphics/views_live.fsc) uses
  `gfx_attachment_array` with matching nonzero `view_mask` fields in
  `desc.targets` and the pass. Each bit selects a layer from 0 through 5.
  Use `@view_index()` in a vertex or fragment shader. This path requires
  dynamic rendering and the multiview feature.
- [Ordered pixel interlock](../tests/gpu/graphics/views_live.fsc) requires
  `VK_EXT_fragment_shader_interlock`. Put one `@pixel_interlock_begin()`
  and `@pixel_interlock_end()` pair in the fragment entry block, with no
  potential shader traps. The fixture accumulates four overlapping
  fragments into a storage image and checks every pixel.

## Ray tracing

The [ray test](../tests/gpu/graphics/ray_live.fsc) is a complete program.
It traces two rays, moves geometry and checks the results against known
intersections. Compile it with the default Vulkan 1.4 target or select
`--gpu=vulkan:1.3,vulkan:1.4`. Check `GPU_CAP_HI_GFX_RAY_QUERY` and
`GPU_CAP_HI_GFX_RAY_PIPELINE` independently. A device may support just one.

1. Build a bottom-level acceleration structure (BLAS) with
   `gfx_triangles(&dev, vertices, indices, &geometry)` or
   `gfx_aabbs(&dev, boxes, &geometry)`. Vertices are `f32x4` positions
   with W ignored, indices are u32 triples and `GfxAabb` stores two XYZ bounds.
2. Start each `GfxInstance` with `gfx_instance(custom_index)`. It initializes
   a row-major 3×4 identity transform and an eight-bit mask of 255.
   The custom index has 24 bits. `gfx_instances(&dev, geometry, instances, &scene)`
   creates the top-level structure (TLAS). Override the default BLAS per
   instance with `instance.geometry`. All instances use one geometry type.
3. Pass a zero handle for a new build. Pass the same live handle to refit
   without changing counts or triangle indices. Builds wait for completion.
   Refit all affected scenes after updating a BLAS. Release scenes before
   the geometry they reference. Use `gfx_bind_scene(&cmd, scene)` to bind a TLAS.

**Inline queries.** In a shader call `@ray_query_begin(origin, direction)`
with `f32x4` arguments. The W components are the minimum and maximum ray
distances. Iterate `while @ray_query_proceed() {}` and check
`@ray_query_hit()` before reading `@ray_query_t()`, `@ray_query_instance()`,
`@ray_query_custom_index()`, `@ray_query_primitive()` or
`@ray_query_barycentrics()`. The last returns the two barycentric components
in XY. This path treats triangles as opaque and has one query per invocation.
Use a ray pipeline for procedural intersections.

For shadow rays, read only `@ray_query_hit()` and keep the proceed loop empty.
From `-O1` the compiler then ends the search at the first triangle, because any
hit gives the same answer. Reading a distance, ID or barycentrics on any path
before the next `@ray_query_begin` keeps the closest-hit search. `ray_any` in
`--debug-gpu=report` counts the queries that stop early.

**Ray pipelines.** Start with a zeroed `GfxPipelineDesc`. Supply `raygen`,
`miss` and `closest_hit` via `@gfx_shader`. Optional fields are `any_hit`,
`intersection` for AABBs and `callable`. `recursion` defaults to one.
The runtime checks the device limit, computes the stack size from the
linked groups and packs aligned shader binding table records per dispatch.
Bind the pipeline and scene, set each stage's arguments with `@gfx_args`
and call `gfx_trace(&cmd, width, height, depth)` outside a render pass.

| Stage | Contract |
|---|---|
| `@raygen` | Returns void. Use `@ray_launch_x()`, `@ray_launch_y()` and `@ray_launch_z()` to address outputs. `@trace_ray(origin, direction, payload)` returns the resulting `f32x4` payload. |
| `@miss`, `@closest_hit` | Read `@ray_payload()`, `@ray_origin()`, `@ray_direction()` and return an `f32x4`. Secondary rays must stay within the configured recursion depth. |
| `@any_hit` | Return true to accept the candidate, false to ignore it. Hit stages can read `@ray_t()`, `@ray_hit_kind()`, `@ray_attributes()`, `@ray_instance()`, `@ray_custom_index()` and `@ray_primitive()`. |
| `@intersection` | Return void. Report a candidate with `@report_intersection(t, kind, attributes)`. The first two components of the `f32x4` attributes are passed on. |
| `@callable` | Read `@ray_payload()` and return an `f32x4` to `@call_shader(payload)`. |

A pipeline has one miss group, one hit group and at most one callable
group. Use `FICSH_GPU_DISABLE_RAY_QUERY=1`, `FICSH_GPU_DISABLE_RAY_PIPELINE=1`
or `FICSH_GPU_DISABLE_RAY_TRACING=1` to test fallback paths.

## Present to a window

The application owns the window and event loop. Keep both alive until after
`gpu_shutdown`. The [XCB test](../tests/gpu/graphics/window_live.fsc) and
[viewer](../examples/vulkan_scene.fsc) show recreation and shutdown.

| `gfx_init_window(index, platform, display, window)` | `display` | `window` | Live evidence |
|---|---|---|---|
| `GFX_XCB` | XCB connection | window ID | Linux X11, RADV and Xvfb with Lavapipe |
| `GFX_WAYLAND` | wl_display | wl_surface | Weston with GL, RADV and Lavapipe |
| `GFX_WIN32` | HINSTANCE | HWND | Wine on Linux, native Windows pending |
| `GFX_ANDROID` | ANativeWindow | 0 | API 34 emulator with ARM64 translation, physical device pending |
| `GFX_METAL_LAYER` | CAMetalLayer | 0 | Cross-built for both macOS targets, live test pending |

Use native values as `u64`. Call `gfx_resize(&dev, w, h, &format)` first and
after size changes. Use the returned format to build compatible pipelines.
Acquire a borrowed image with `gfx_acquire`, record the frame and finish with
`gfx_present(&cmd, &ticket)` in place of `gfx_submit`. Acquisition is valid
for one frame only. FIFO presentation uses two frame slots and a separate
render-finished semaphore per image. Where available, presentation fences
retire per-image resources. Devices without swapchain maintenance and
abandoned frames use a device-idle wait during recreation.
Cancel an abandoned recording and recreate before acquiring another frame.

Handle `GPU_PENDING` by retrying, `GFX_RECREATE` by resizing and
`GFX_SUSPENDED` by waiting for a nonzero extent. Reopen after
`GFX_SURFACE_LOST` or `GFX_DEVICE_LOST`.

## Linux DMA-BUF, DRM modifiers and external sync

On Linux (`when os == "linux"`), `std.gpu` probes and enables
`VK_EXT_physical_device_drm`, `VK_KHR_external_memory_fd`,
`VK_EXT_external_memory_dma_buf`, `VK_EXT_image_drm_format_modifier`,
`VK_EXT_queue_family_foreign`, `VK_KHR_external_fence_fd` and
`VK_KHR_external_semaphore_fd` when available, exposing
`GPU_CAP_HI_GFX_DRM_NODE`, `GPU_CAP_HI_GFX_DMABUF`,
`GPU_CAP_HI_GFX_DRM_MODIFIER`, `GPU_CAP_HI_GFX_SYNC_FD` and
`GPU_CAP_HI_GFX_EXTERNAL_TIMELINE`. On non-Linux targets these Linux interop
helpers compile cleanly and return `GPU_ERR_UNSUPPORTED`. See
[the DMA-BUF interop test](../tests/gpu/graphics/dmabuf_live.fsc) and
[server lifetime test](../tests/gpu/graphics/server_mem_live.fsc).

- **DRM render node selection:** `gfx_init_drm("/dev/dri/renderD128")` (or
  `GfxInitDesc.drm_node`) matches `stat(path).st_rdev` major/minor against
  `VkPhysicalDeviceDrmPropertiesEXT` without consulting `FICSH_GPU_BACKEND`.
- **DRM modifier enumeration:** `gfx_dmabuf_modifiers(&dev, format, out, &count)`
  queries `vkGetPhysicalDeviceFormatProperties2` +
  `VkDrmFormatModifierPropertiesListEXT`, returning `(modifier, plane_count, tiling_features)`
  tuples. Pass an empty slice to query the total count first.
- **DMA-BUF image import:** `gfx_image_import_dmabuf(&dev, &desc, &handle)`
  imports 1–4 planes (`width`, `height`, `format`, `usage`, `modifier`, `fds`,
  `strides`, `offsets` and optional `VkComponentMapping` swizzle). Every plane
  FD is duplicated with `F_DUPFD_CLOEXEC` before `vkAllocateMemory`, so the
  caller retains ownership of its FDs. Imported images start owned by
  `VK_QUEUE_FAMILY_FOREIGN_EXT` (or `VK_QUEUE_FAMILY_EXTERNAL`) in `GENERAL`
  layout and are acquired automatically on first `gfx_transition`; call
  `gfx_release_external(&cmd, img)` before handing the buffer back to KMS or a
  client, and `gfx_acquire_external(&cmd, img)` when re-acquiring after
  external writes.
- **`SYNC_FD` fences and semaphores:** attach incoming sync files (for example
  from `DMA_BUF_IOCTL_EXPORT_SYNC_FILE`) before submission with
  `gfx_wait_sync_fd(&cmd, fd)` (dups the FD and imports a temporary semaphore
  payload; `-1` is an already-signaled no-op). Export an outgoing sync file
  with `gfx_submit_fence_fd(&cmd, &ticket, &out_sync_fd)` (caller owns and
  closes `out_sync_fd` when `>= 0`; `-1` means already signaled).
- **External `OPAQUE_FD` timeline semaphores:** create or import Linux DRM
  syncobj timeline semaphores with `gfx_timeline_create(&dev, initial, &out_fd, &sem)`
  and `gfx_timeline_import_fd(&dev, fd, initial, &sem)`, attach waits/signals
  via `gfx_wait_timeline` / `gfx_signal_timeline`, and inspect or signal from
  the host with `gfx_timeline_value` / `gfx_timeline_signal_host`.

## Verification and limits

```bash
FICSH_GPU_LIVE=0 tests/gpu/test_vulkan_graphics.sh ./build/ficshc
VK_LAYER_VALIDATE_SYNC=1 FICSH_GPU_WINDOW=1 \
  FICSH_GPU_REQUIRE=tools,lavapipe,vulkan,validation \
  tests/gpu/test_vulkan_graphics.sh ./build/ficshc
python3 tests/tools/check_gpu_support_matrix.py
```

The second command requires both drivers and the validation layer. Xvfb
and xauth enable the software XCB test. A hardware window needs a working
display. The test checks exact interior pixels and permits two byte values
of error per color channel between lit mesh and indexed images on a given
driver. Feature masks check diagnostics and fallback. See the
[hardware evidence](attestations/rx7800xt_vulkan_graphics.json) and
[graphics rows](gpu_support_matrix.json). A forced older target on a
1.4 driver establishes the code path only.

For a third software driver, set `FICSH_GPU_SWIFTSHADER_ICD` to an absolute
path to `vk_swiftshader_icd.json` when running the suite. This adds a
Vulkan 1.1 run that requires all 54 compressed formats to survive pitched
upload and readback. It checks BC1 colors in a fragment draw followed by
compute. On the tested SwiftShader build, using compute as the first
reader of a newly uploaded BC1 image returned zeros. RADV and Lavapipe
passed both orders.

The [native window fixture](../tests/gpu/graphics/native_live.fsc) draws
a full-screen triangle, suspends the swapchain and resumes presentation.

| Host | Running the fixture |
|---|---|
| Wayland | Set `FICSH_GPU_WAYLAND=1` when running the suite with SDL3 and an active compositor. |
| Windows | Run `test_vulkan_window.exe` from the [Win64 test bundle](../tests/build_win64_suite.sh) on a desktop with a Vulkan driver. |
| macOS | Run `test_vulkan_window_aarch64` or `test_vulkan_window_x86_64` from the [macOS bundle](../tests/build_macos_suite.sh) with SDL3 and MoltenVK. |
| Android | Set `ANDROID_HOME` and run [the APK builder](../tests/gpu/graphics/android/build.sh). Install the locally signed `graphics-smoke.apk` on an ARM64-capable device and launch `org.ficshscript.gfx/.Smoke`. The activity logs `FicshGfx: result=0` after PixelCopy verifies the displayed color. Each build uses a fresh debug signing key. |

See the [implementation checklist](vulkan_graphics_plan.md) for remaining
hardware coverage. The checked-in [Vulkan declarations](../std/vk_graphics.fsc)
can be regenerated by maintainers using
`python3 tests/tools/gen_vk_graphics.py /path/to/registry/vk.xml`.
