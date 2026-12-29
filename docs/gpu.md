# GPU compute in FicshScript

For drawing, recorded compute and ray tracing, see [Vulkan graphics](vulkan_graphics.md).
It uses the same embedded device images, `GpuDevice`, buffers and completion
tickets as the compute examples below. Graphics results have their own
[`graphics` entries in the support matrix](gpu_support_matrix.json).

> **Metal (Apple) targeting:** the compiler now has a Metal Shading Language
> backend (`--gpu=metal`, `metal:3.2`, `metal:4.1`) with offline verification
> and a CPU MSL simulator. On macOS, `std.gpu` launches the kernels. See
> [metal_backend.md](metal_backend.md) for the supported subset, verification
> commands and Metal graphics workloads.

Write the kernel and its host code in the same `.fsc` program. `ficshc` generates the device code and embeds it in the host binary. [The `std.gpu` runtime](stdlib.md#stdgpu) loads a system driver, selects an image for each kernel, and manages memory and queues. Building needs neither a GPU nor a vendor SDK, assembler, or linker.

Use **FicshScript 26.3.4.1** and its matching `std/` for these examples. If you used the first GPU release, see the [migration notes](../CHANGELOG.md#gpu-migration-from-26310).

Start with [SAXPY](#2-quick-start), then try [a histogram](#example-histogram-and-sum), [a generic reduction](#generic-and-const-generic-kernels) or [an async download](#4-queues-and-asynchronous-work). For a failing program, see [device selection](#opening-a-device) and [diagnostics](#7-safety-and-debugging).

## 1. Choose the device code

`--target` selects the **host** OS and CPU. `--gpu` selects the **device code to include**, independently of the build machine. With kernels, omitting `--gpu`, `--gpu=auto` and `--gpu=vulkan` all select **only Vulkan 1.4**. They do not detect the GPU or include native code.

| Example | What `ficshc` emits | Who executes it |
|---|---|---|
| `--gpu=vulkan:1.4,vulkan:1.3` | SPIR-V modules for two Vulkan versions | Vulkan driver |
| `--gpu=amd:gfx1101` | Native AMD instructions in an HSA code object (`.hsaco`) | ROCr/HSA |
| `--gpu=nvidia:sm_89` | Native NVIDIA SASS in a CUDA binary (`.cubin`) | CUDA driver, no PTX fallback in this build |
| `--gpu=nvidia-ptx:sm_89` | PTX text (`.ptx`) | CUDA driver JIT |
| `--gpu=metal:3.2` / `metal:4.1` | MSL source (`.metal`) | macOS, through `std.metal_rt` |
| `--gpu=off` | Host code only | No GPU driver required |

Combine targets with commas, without spaces. Include older Vulkan versions or PTX explicitly if you want those fallback paths. See [runtime selection](#5-targets-and-runtime-selection), [hardware coverage](#6-hardware-coverage), and [inspection commands](#8-inspection-and-performance).

## 2. Quick start

Save this as `saxpy.fsc`. It computes `y = a*x + y` for one million floats and checks every result on the CPU:

```ficsh
import std.io
import std.mem
import std.gpu

@kernel(workgroup = [256, 1, 1])
fn saxpy(y: []global f32, x: []const global f32, a: f32, n: u32) {
    let i = @global_id_x()
    if i < n {
        y[i] = a * x[i] + y[i]
    }
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) {
        io_eprintln("no GPU device found")
        return 1
    }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)

    let n: i64 = 1000000
    let px = heap_alloc(n * sizeof(f32))
    if px == null { return 1 }
    defer heap_free(px)
    let py = heap_alloc(n * sizeof(f32))
    if py == null { return 1 }
    defer heap_free(py)
    let hx = (px as *f32)[0..n]
    let hy = (py as *f32)[0..n]
    for i in 0..n {
        hx[i] = (i % 100) as f32
        hy[i] = 1.0f32
    }

    var dx = gpu_alloc[f32](&dev, n)
    defer gpu_free(&dev, &dx)
    var dy = gpu_alloc[f32](&dev, n)
    defer gpu_free(&dev, &dy)
    if dx.count != n || dy.count != n { return 1 }
    if gpu_upload(&q, &dx, hx) != GPU_OK { return 1 }
    if gpu_upload(&q, &dy, hy) != GPU_OK { return 1 }

    let groups = ((n + 255) / 256) as u32
    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: groups, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 256u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    let a: f32 = 2.0f32
    let rc = @gpu_launch(&q, cfg, saxpy, gpu_slice(&dy), gpu_const_slice(&dx), a, n as u32)
    if rc != GPU_OK {
        io_print("launch failed: "); io_print_i64(rc); io_println("")
        return 1
    }
    if gpu_download(&q, hy, &dy) != GPU_OK { return 1 }

    var bad: i64 = 0
    for i in 0..n {
        let want = a * ((i % 100) as f32) + 1.0f32
        if hy[i] != want { bad += 1 }
    }
    io_print("backend: "); io_println(gpu_backend_name(&dev))
    io_print("y[99] = "); io_print_f64(hy[99] as f64, 1); io_println("")
    io_print("mismatches: "); io_print_i64(bad); io_println("")
    if bad != 0 { return 1 }
    return 0
}
```

From the repository root:

```bash
./build/ficshc saxpy.fsc -o saxpy
./saxpy

# One binary with four device targets:
./build/ficshc --gpu=vulkan:1.4,vulkan:1.3,amd:gfx1101,nvidia:sm_89 saxpy.fsc -o saxpy
./saxpy
# On an RX 7800 XT with ROCr installed, request the native AMD image:
FICSH_GPU_BACKEND=amd ./saxpy
```

Expect the selected backend, `y[99] = 199.0` and `mismatches: 0`. An invalid device means initialization failed; use `FICSH_GPU_DEBUG=1 ./saxpy` to see discovery and selection.

Three details matter here:

1. **Grid dimensions count workgroups.** With 256 work-items per group, rounding up gives 3,907 groups. The last has only 64 useful work-items. Guard the access with `i < n`.
2. **The buffers live on the device.** `gpu_slice` makes a view, not a copy. `gpu_download` is what makes the result available to the CPU.
3. **Cleanup runs in reverse order.** Register device shutdown first, then each buffer's free. The synchronous launch finishes before returning; [asynchronous launches](#4-queues-and-asynchronous-work) require a completion check before releasing buffers.

## 3. Kernel language

### Functions and address spaces

`@kernel` declares a void entry point. Launch it from host code with `@gpu_launch` or `@gpu_launch_async`, never by calling it directly. `@device` marks a GPU-only helper, `@host` a CPU-only function. A plain function can serve both: the compiler builds a separate device copy when needed. See the [language rules](spec.md#gpu-kernels-and-launches).

| Parameter or local | Use |
|---|---|
| `[]global T`, `[]const global T` | Device buffer view with a length, from `gpu_slice` or `gpu_const_slice` |
| `*global T`, `*const global T` | Device pointer without a length, from `gpu_ptr` or `gpu_const_ptr` |
| `@shared var tile: [N]T` | One uninitialized allocation per workgroup, declared in a kernel. `&tile[i]` is `*shared T`. |
| Ordinary local | Private to a work-item |
| Plain value argument | Passed by value; use `u32` for dimensions and cast a typed host `i64` explicitly |

`const` controls writes; `global` specifies the address space. A read-write view can supply a read-only parameter. On the host, passing, slicing, taking addresses and inspecting lengths are legal. Reading or writing device elements is a `gpu_host_access` compile error. Do not cast between address spaces. In particular, an integer made from a device address is not a CPU address. Vulkan 1.0/1.1 encode a storage-buffer tag in the upper 32 bits and a byte offset in the lower 32.

Kernels may call ordinary arithmetic helpers, including `std.math` functions such as `min_i64`, `abs_f32`, `clamp_f64`, `floor_f64`, `sin_f64` and `cos_f64`. Keep host I/O, allocation, globals, string literals, foreign and indirect calls, `asm` and system calls out of the device call graph. Recursion is forbidden; keep call depth within 64. Loops support short-circuit conditions, `break`, `continue` and early `return`, subject to collective participation.

Work-items can leave a nested loop by different exits and retain their own values. A `return` ends that invocation: it cannot contribute to later stores or votes. Deeply nested divergent branches on native SM70+ can exhaust the 16 simultaneous reconvergence slots (B0–B15). For a `gpu_limit` diagnostic here, reduce the nesting; sequential regions can reuse slots.

### Dimensions and launch bounds

`@kernel(workgroup = [X, Y, Z])` fixes the group size. Omitted Y and Z are 1. In `GpuLaunchCfg.workgroup`, leave a fixed component zero or repeat the declared value. Without a fixed size, zeros select the corresponding component of `[64, 1, 1]`. A zero **grid** component always means 1. Set `shared_bytes` to 0 for statically declared `@shared` storage.

| Optional `@kernel(...)` setting | Contract |
|---|---|
| `max_threads = N` | Positive upper bound on work-items per group; a fixed group's product must fit. |
| `min_blocks = N` | Positive occupancy request for native code generation; requires `workgroup` or `max_threads`. |
| `max_regs = N` | Register budget, at least 32. A lower budget may increase spills. |
| `subgroup_size = 32` or `64` | Required size. NVIDIA supports 32, CDNA 64, RDNA both (default 32). Vulkan needs a matching fixed size or subgroup size control. |
| `requires = [fp64, dp4a]` | Require all listed capabilities. Accepted names: `fp64`, `fp16`, `bf16`, `bda`, `dp4a`, `coop_matrix`, `maximal_reconvergence`. |

An unsatisfied requirement can exclude a particular kernel/target pair with a diagnostic; no viable target is an error. A launch missing the required image or capability returns `GPU_ERR_UNSUPPORTED` (−4). Invalid fixed sizes or excessive static storage can fail at compile time. At launch, conflicting geometry or exceeding device, register, grid or shared-memory limits returns `GPU_ERR_CONFIG` (−6). Inspect `gpu_device_caps` before choosing dynamic sizes. Static NVIDIA shared storage is limited to 48 KiB; AMD LDS limits vary by target (including 160 KiB on gfx950). Strict checks can consume extra shared storage.

Prefer a fixed size for kernels that index a fixed-size tile by local ID. With dynamic sizing, `max_threads` caps the product but does not require a particular shape. The runtime also checks the post-allocation workgroup bound. CUDA can request additional dynamic shared memory through `cuFuncSetAttribute` where supported.

### Work-items, barriers and atomics

All coordinate intrinsics return `u32`. The `_x` forms below also have `_y` and `_z` forms:

| Intrinsic | Value |
|---|---|
| `@global_id_x()` | `@workgroup_id_x() * @workgroup_size_x() + @local_id_x()` |
| `@local_id_x()`, `@local_linear_id()` | Coordinate or flattened index within the group |
| `@workgroup_id_x()`, `@num_workgroups_x()` | Group coordinate and grid extent in groups |
| `@workgroup_size_x()` | Work-items along this axis |
| `@subgroup_size()`, `@subgroup_lane()` | Lanes per subgroup and this lane's index |
| `@subgroup_id()`, `@subgroup_count()` | Subgroup index and count within the workgroup |

Initialize `@shared` explicitly. `@barrier_workgroup()` synchronizes shared memory, `@barrier_workgroup_all()` also orders global memory, and `@barrier_subgroup()` orders both within a subgroup. A workgroup barrier is **not** a grid barrier. To synchronize different groups globally, split the calculation into ordered launches.

Shared storage takes values, not pointers or slices. Vulkan rejects individual 8- or 16-bit shared stores: use `u32` elements and pack the values yourself. This restriction does not prevent storing a whole `u8x16` vector.

All work-items must reach the same workgroup barriers. In the last, partial group of a reduction, supply a neutral value instead of returning before the barrier. The auditor rejects potentially divergent barriers (`gpu_barrier_div`) and warns about shared reads without writes (`gpu_shared_init`). A read through a uniform read-only argument may be provably uniform; earlier writes or synchronization can invalidate the proof.

Use `&buf[i]` or `&tile[i]` with `@atomic_load`, `@atomic_store`, `@atomic_xchg`, `@atomic_cas`, `@atomic_cas_val` and `@atomic_fetch_add/sub/and/or/xor`. Device code also has `@atomic_fetch_min` and `@atomic_fetch_max`. Fetch operations return the old value. Use naturally aligned `i32`, `u32`, `i64` or `u64` and the [ordering and scope rules](concurrency.md#gpu-synchronization).

* AMD supports native 64-bit global and shared atomics. NVIDIA implements shared 64-bit arithmetic and bitwise updates with compare-exchange loops. Min/max use the signedness of the element type.
* Vulkan requires `atomic_i64_global` for 64-bit buffer atomics (via `VK_KHR_shader_atomic_int64` on 1.0/1.1). For 64-bit shared atomics use 1.2+ with `atomic_i64_shared` and explicit workgroup layout. Test the corresponding `GPU_CAP_LO_*` bits at run time.

### Subgroups

Subgroup operations act on participating lanes, including partial last subgroups. Do not hardcode 32 lanes. Vulkan subgroup operations need 1.1+ and the corresponding feature bits; extended integer types require `shaderSubgroupExtendedTypes`.

| Operation | Result |
|---|---|
| `@subgroup_elect()` | `bool`, true in one active lane |
| `@subgroup_all(b)`, `@subgroup_any(b)` | `bool` vote |
| `@subgroup_ballot(b)` | `u64` mask; use `1u64 << lane`. A Vulkan device unable to limit a wider subgroup to 64 rejects a ballot launch. |
| `@subgroup_broadcast(v, lane)`, `@subgroup_shuffle(v, lane)` | Value from the specified participating lane |
| `@subgroup_shuffle_xor(v, mask)`, `@subgroup_shuffle_up(v, d)`, `@subgroup_shuffle_down(v, d)`, `@subgroup_rotate(v, d)` | Lane exchange with a `u32` mask or distance |
| `@subgroup_add(v)`, `@subgroup_min(v)`, `@subgroup_max(v)` | Reduction |
| `@subgroup_inclusive_add(v)`, `@subgroup_exclusive_add(v)` | Prefix sum including or excluding this lane |

Use `i32`, `u32`, `f32`, `i64`, `u64` or `f64` values for lane exchanges and arithmetic. A raw shuffle from an inactive source is undefined.

Use the [ballot helpers](stdlib.md#ballot-helpers) to count, rank and locate participating lanes. On NVIDIA, reductions and scans account for partial and sparse warps. At proven branch joins PTX restores the participating set; ambiguous joins and loops use the current active mask. Keep a collective outside divergent control flow if it must include every lane. An early exit can also make a warp unsuitable for a hardware matrix instruction.

### Example: histogram and sum

The histogram below combines `@shared`, barriers, shared and global atomics, and a subgroup reduction. Each subgroup issues one global atomic for the running total, instead of one per work-item:

```ficsh
import std.io
import std.mem
import std.gpu

// 256-bin histogram of the low byte of each value, plus the total sum.
@kernel(workgroup = [256, 1, 1])
fn histogram(hist: []global u32, total: []global u32, data: []const global u32, n: u32) {
    @shared var local_hist: [256]u32

    let lx = @local_id_x()
    local_hist[lx] = 0u32
    @barrier_workgroup()

    let i = @global_id_x()
    var v: u32 = 0u32
    if i < n {
        v = data[i]
        @atomic_fetch_add(&local_hist[v & 255u32], 1u32, relaxed)
    }

    // One atomic per subgroup instead of one per work-item.
    let sg_sum = @subgroup_add(v)
    if @subgroup_elect() {
        @atomic_fetch_add(&total[0], sg_sum, relaxed)
    }

    @barrier_workgroup()
    let c = local_hist[lx]
    if c != 0u32 {
        @atomic_fetch_add(&hist[lx], c, relaxed)
    }
}

fn main() -> i64 {
    var dev = gpu_init(0)
    if !gpu_is_valid(&dev) {
        io_eprintln("no GPU device found")
        return 1
    }
    defer gpu_shutdown(&dev)
    var q = gpu_queue(&dev)

    let n: i64 = 100000
    let pd = heap_alloc(n * sizeof(u32))
    if pd == null { return 1 }
    defer heap_free(pd)
    let data = (pd as *u32)[0..n]
    var want_hist: [256]i64
    var want_total: i64 = 0
    for i in 0..n {
        let v = ((i * 7919) % 1000) as u32
        data[i] = v
        want_hist[(v & 255u32) as i64] += 1
        want_total += v as i64
    }

    var d_data = gpu_alloc[u32](&dev, n)
    defer gpu_free(&dev, &d_data)
    var d_hist = gpu_alloc[u32](&dev, 256)
    defer gpu_free(&dev, &d_hist)
    var d_total = gpu_alloc[u32](&dev, 1)
    defer gpu_free(&dev, &d_total)
    if d_data.count != n || d_hist.count != 256 || d_total.count != 1 { return 1 }

    var zeros: [256]u32
    if gpu_upload(&q, &d_data, data) != GPU_OK { return 1 }
    if gpu_upload(&q, &d_hist, zeros[..]) != GPU_OK { return 1 }
    if gpu_upload(&q, &d_total, zeros[0..1]) != GPU_OK { return 1 }

    let cfg = GpuLaunchCfg {
        grid: Dim3 { x: ((n + 255) / 256) as u32, y: 1u32, z: 1u32 },
        workgroup: Dim3 { x: 256u32, y: 1u32, z: 1u32 },
        shared_bytes: 0u32,
    }
    let rc = @gpu_launch(&q, cfg, histogram, gpu_slice(&d_hist), gpu_slice(&d_total),
                         gpu_const_slice(&d_data), n as u32)
    if rc != GPU_OK { return 1 }

    var hist: [256]u32
    var total: [1]u32
    if gpu_download(&q, hist[..], &d_hist) != GPU_OK { return 1 }
    if gpu_download(&q, total[..], &d_total) != GPU_OK { return 1 }

    var bad: i64 = 0
    for b in 0..256 {
        if hist[b] as i64 != want_hist[b] { bad += 1 }
    }
    if total[0] as i64 != want_total { bad += 1 }
    io_print("total = "); io_print_i64(total[0] as i64); io_println("")
    io_print("bin 7 = "); io_print_i64(hist[7] as i64); io_println("")
    io_print("mismatches: "); io_print_i64(bad); io_println("")
    if bad != 0 { return 1 }
    return 0
}
```

```text
total = 49950000
bin 7 = 400
mismatches: 0
```

### Generic and const-generic kernels

Kernels can take type parameters and `const` parameters. A `const` parameter can size `@shared` arrays:

```ficsh
// Each workgroup of TILE work-items sums TILE consecutive values.
@kernel(workgroup = [256, 1, 1])
fn tile_sum[T, const TILE: u32](out: []global T, inp: []const global T, n: u32) {
    @shared var part: [TILE]T
    let lx = @local_id_x()
    let i = @global_id_x()
    var v: T = 0 as T
    if i < n { v = inp[i] }
    part[lx] = v
    @barrier_workgroup()

    var stride = TILE / 2u32
    while stride > 0u32 {
        if lx < stride {
            part[lx] = part[lx] + part[lx + stride]
        }
        @barrier_workgroup()
        stride = stride / 2u32
    }
    if lx == 0u32 {
        out[@workgroup_id_x()] = part[0]
    }
}
```

```ficsh
    // TILE cannot be inferred from the arguments, so both parameters are explicit.
    let rc = @gpu_launch(&q, cfg, tile_sum[u32, 256], gpu_slice(&d_out), gpu_const_slice(&d_in), n as u32)
```

For this reduction, use a power-of-two `TILE` equal to the workgroup size and allocate one output per group. Type arguments can be inferred through global pointers and slices. A slice's runtime length cannot supply a compile-time `TILE`. An explicit list must supply **all** arguments.

### Specialize a kernel for each target

```ficsh
@kernel
fn describe_target(out: []global u32) {
    if @global_id_x() == 0u32 {
        when gpu_backend == "amd" { out[0] = 1u32 }
        else when gpu_backend == "nvidia" { out[0] = 2u32 }
        else { out[0] = 3u32 }
    }
}
```

Each image in a multi-target build gets its own branch. The function-body keys are `gpu_backend`, `gpu_arch`, `gpu_feature` and `vulkan_version`. Both SASS and PTX see `"nvidia"`. Host code sees backend `"none"`. A feature may be emulated; test the physical device with `gpu_device_caps`. Use `when exec_domain == "device"` in a dual-use helper, and `when gpu == "off"` for a host-only build. See [all predicate values](spec.md#conditional-compilation-when).

Some useful `when gpu_feature == "…"` conditions:

| Feature | Vulkan | AMD | NVIDIA |
|---|---|---|---|
| `subgroup_rotate` | 1.1+ (shuffle before 1.4) | All | All |
| `atomic_i64_global` / `atomic_i64_shared` | 1.0+ / 1.2+, subject to device features | Both | Both |
| `fp32_atomic_add_global` | No | CDNA and RDNA 3/4 | All |
| `coop_matrix` | 1.4 | gfx90a, gfx942, gfx950, RDNA 3/4 | SM75+ |
| `wmma` | No | RDNA 3/4 | No |

These predicates describe the compiler's target view. For example, `coop_matrix` selects the hardware route, even though the intrinsic also has software implementations. `requires = [coop_matrix]` instead excludes targets without that route. A capability bit alone does not extend the argument types of an intrinsic: the atomic operations above take integers.

### Arithmetic, vectors and matrices

Device code supports `@fma`, `@sqrt`, `@umulhi`, `@popcnt`, `@lzcnt`, `@tzcnt`, `@bswap32` and `@bswap64` independently of the host CPU profile. Use the 128-bit SIMD types in the [specification](spec.md#gpu-kernels-and-launches); each vector belongs to **one work-item**. A subgroup operation instead combines values from multiple work-items.

* `@dot4x8_i32(a, b, acc)` and `@dot4x8_u32(a, b, acc)` take packed bytes in two `u32` operands. The accumulator and result are `i32` or `u32`, respectively.
* `@f32_to_f16`, `@f32_to_bf16` return `u16` bit patterns; `@f16_to_f32`, `@bf16_to_f32` unpack them. Binary16 conversion rounds to nearest even, overflows to infinity and quiets NaNs while preserving sign and the representable payload. Conversion alone does not need Vulkan `shaderFloat16`.
* `@expect(v, expected)` takes matching integer or `bool` values, returns `v` and provides an optimization hint.

All four code paths support `f32x4`, `f64x2`, `i32x4`, `u32x4` and `u8x16` as arguments and in global, private and shared storage. Read lanes by constant index. `u8x16` supports wrapping byte arithmetic, `.min`, `.eq_mask`, `.eq_mask4` and `.hadd` (sum modulo 256). Use lane-wise conversions and comparisons; there is no vector `as` or `==`.

Native AMD and NVIDIA implement correctly rounded scalar and vector square roots, including subnormal inputs and signed zero. `--fast-math` permits contraction; it does not opt into approximate native square roots or flushing denormals. Vulkan division and square root follow Vulkan precision rules. Subnormal preservation depends on `shaderDenormPreserveFloat*` support; the driver may otherwise flush to zero. Missing required round-to-nearest-even support rejects a launch. For missing signed-zero, infinity or NaN preservation the runtime reports a note and uses device behavior.

```ficsh
@kernel(workgroup = [64, 1, 1])
fn mma_tile(a: *const global u16, b: *const global u16, c: *const global f32, d: *global f32) {
    @coop_mma_16x16x16_f16_f32(a, b, c, d, 16u32)
}
```

One **workgroup** computes one row-major 16×16 tile `D = A × B + C`. A and B hold binary16 bits; C and D hold FP32. The `u32` stride counts elements per row in all four matrices. All work-items must pass the same arguments. Launch the example with **one group**; for multiple groups, offset the output tile by workgroup ID. Synchronize before consuming D or reusing it as C in the next step.

The compiler can use RDNA 3/4 WMMA, CDNA MFMA (gfx90a/942/950), NVIDIA HMMA or PTX `mma.sync` (SM75+), and Vulkan 1.4 `VK_KHR_cooperative_matrix`. Only one subgroup needs to compute the tile. Native paths can use a scalar fallback for older targets or incomplete groups. Vulkan 1.0–1.3 use a software implementation. For Vulkan 1.4 the runtime looks for a compatible subgroup size dividing workgroup X; include `vulkan:1.3` for fallback. If geometry cannot fit and no older module works, expect −6. Matrix engines can differ from scalar IEEE arithmetic, notably with negative half subnormals on RDNA 3.

## 4. Queues and asynchronous work

`@gpu_launch(&q, cfg, kernel, args...)` waits. `@gpu_launch_async(&q, &ticket, cfg, kernel, args...)` returns a submission status and writes a `u64` ticket. For example, replace the launch through download in `saxpy.fsc` with:

```ficsh
    var ticket: u64
    defer let _ = gpu_sync(&q) // before the deferred frees, even on early return
    let rc = @gpu_launch_async(&q, &ticket, cfg, saxpy, gpu_slice(&dy), gpu_const_slice(&dx), a, n as u32)
    if rc != GPU_OK { return 1 }
    // The copy follows the kernel on this queue. Its byte count is not an element count.
    var copied: u64
    if gpu_queue_download_async(&q, hy.ptr as *u8, &dy, n * sizeof(f32), &copied) != GPU_OK { return 1 }
    // Independent CPU work can go here. Do not read or release hy yet.
    if gpu_wait(&dev, copied) != GPU_OK { return 1 }
```

The later ticket covers earlier work on that queue. Use `gpu_poll(&dev, ticket)` to check without waiting (`GPU_PENDING` means try again), `gpu_wait` for a ticket, or `gpu_sync(&q)` for that queue. `gpu_queue_wait(&other, ticket)` waits on the **host** before subsequent submissions to `other`. It does not drain unrelated work on `other`. Keep tickets with their device. A zero ticket means no wait; always check the submission result first.

Use one host submitter per device. A device owns up to eight queues including `gpu_queue(&dev)`; `gpu_queue_create(&dev)` returns a queue with null `state` on failure. The 32 submission slots are shared. Submitting to a full pool can wait for the oldest slot. Queues may share hardware and transfers can be synchronous. See [a two-queue example](../tests/gpu/j1_smoke.fsc).

Uploads snapshot their source. Keep download destinations alive and untouched until successful observation, and keep all referenced device allocations alive. Waits have a 15-second limit per pending submission; timeout leaves work pending, not cancelled. Retry completion before releasing storage. In checked builds, freeing an in-flight buffer reports misuse and exits 134 even if the runtime can finish the work. In `--memory=off` it waits and retains the buffer on failure. Shutdown likewise retains a device it cannot drain.

### Batches

On Vulkan, `gpu_batch_begin(&q)` records the following asynchronous launches into one command buffer and `gpu_batch_end(&q, &ticket)` submits it. This saves a submission per launch. A synchronous transfer on the queue submits an open batch first. Launches that need trap reporting, descriptors (Vulkan 1.0 and 1.1 modules) or more than 128 bytes of arguments run outside the batch. Other backends ignore the calls.

Launches in a batch run in order, with a barrier after each. Group independent launches to let them overlap:

```ficsh
    if gpu_batch_begin(&q) != GPU_OK { return 1 }
    rc |= @gpu_launch_async(&q, &ticket, cfg, norm, x, n)
    rc |= gpu_batch_unordered_begin(&q)
    rc |= @gpu_launch_async(&q, &ticket, cfg, project, a, x, n) // reads x, writes a
    rc |= @gpu_launch_async(&q, &ticket, cfg, project, b, x, n) // reads x, writes b
    rc |= gpu_batch_unordered_end(&q)
    rc |= @gpu_launch_async(&q, &ticket, cfg, combine, x, a, b, n)
    rc |= gpu_batch_end(&q, &ticket)
```

**No launch in a group may write memory that another launch in it reads or writes**, including scratch buffers. The runtime does not check this; a violation is a data race with undefined results. The group stays ordered after earlier launches and before later ones. Submitting the batch ends the group. Without an open batch, or on another backend, launches keep their usual order. Groups do not nest.

## 5. Targets and runtime selection

### Target spellings

* **Vulkan:** `vulkan:1.0` through `vulkan:1.4`. The highest compatible **bundled** module is chosen per kernel. For portability, try `--gpu=vulkan:1.4,vulkan:1.3,vulkan:1.1`. A driver supporting Vulkan 1.3 cannot run a 1.4-only build.
* **Native AMD:** `amd:` followed by `gfx1010`–`gfx1013`, `gfx1030`–`gfx1036`, `gfx1100`–`gfx1103`, `gfx1150`–`gfx1153`, `gfx1200`, `gfx1201`, or CDNA `gfx908`, `gfx90a`, `gfx942`, `gfx950`. ROCr can match the agent's ISAs and fall back to a compatible COv6 profile (`gfx10-1-generic`, `gfx10-3-generic`, `gfx11-generic`, `gfx12-generic`). Include concrete images for drivers without generic support.
* **NVIDIA:** use `nvidia:sm_89` for SASS or `nvidia-ptx:sm_89` for PTX, substituting a target from the table below. CUDA looks for exact-SM SASS, then a compatible family (`f`) image. Without a match, or if loading the cubin fails, it can use the highest bundled PTX target no newer than the device. The driver must accept that PTX version and qualifier. A failed launch is not retried as PTX.

| PTX ISA | Accepted SM suffixes for both `nvidia:sm_` and `nvidia-ptx:sm_` |
|---|---|
| 7.0 | 60, 61, 62, 70, 72, 75 |
| 7.8 | 80, 86, 87, 89 |
| 8.0 | 90, 90a |
| 8.7 | 100, 100a, 120, 120a |
| 8.8 | 100f, 103, 103a, 103f, 120f, 121, 121a, 121f |
| 9.0 | 110, 110a, 110f |

Use a base target unless you specifically need an architecture (`a`) or family (`f`) variant. For native-only testing, include just `nvidia:sm_N`. For a native build with JIT fallback, try `--gpu=nvidia:sm_89,nvidia-ptx:sm_80`. Rebuild old Blackwell cubins: the new writer identifies a SASS-only payload (image kind 4), with CUDA OSABI `0x41`, ABI version 8, compatibility notes and per-entry API metadata.

### Opening a device

`gpu_device_count()` and `gpu_init(i)` share a zero-based order. Counting discovers candidates; opening can still fail. Complete PCI identities are deduplicated across drivers. Without a complete identity the ordinal is backend-local.

1. With a bundle, automatic selection considers hardware with images for **all** kernels before hardware with partial coverage. Within each tier it tries Vulkan, AMD, then NVIDIA. It skips backends with no bundled code.
2. A CPU Vulkan device (`lavapipe`) with coverage comes next, then a last attempt at hardware on bundled backends with zero matching kernels. An opened device does not guarantee every launch is supported.
3. `FICSH_GPU_BACKEND` can restrict the search and set preference within a tier. An explicit request may open a backend for host operations even without a matching kernel. Without a bundle, discovery works independently of image coverage.

### Bundle and host compatibility

The embedded [`FICSHGPU` v2 bundle](../compiler/gpu_pkg/bundle.fsc) holds kernel names, 88-byte per-target metadata records and code blobs. Each record includes required capabilities, subgroup size, shared bytes (offset 64), maximum workgroup size (68), register count (72) and the upper capability mask (80). A skipped target has a reason record instead of code. The runtime can therefore distinguish a kernel excluded by its requirements from a missing architecture.

The compiler packs arguments in declaration order with their natural alignment. Slices carry both address and length. The launch machinery supplies hidden data such as allocation extents and the trap buffer. CUDA receives the exact parameter span, including the required suffix, not the size of a padded host temporary. Do not call emitted kernels as ordinary host functions. Rebuild host and device code together when migrating.

A bundle can hold several device targets, but each executable has one host ABI. For example, build `saxpy.fsc` for an Arm Linux host with an SM121 GPU separately from an x86-64 Linux host with an SM89 GPU:

```bash
./build/ficshc --target=aarch64-linux --gpu=nvidia:sm_121 saxpy.fsc -o saxpy_arm
./build/ficshc --target=x86_64-linux --gpu=nvidia:sm_89 saxpy.fsc -o saxpy_x64
```

| Host | Runtime driver libraries |
|---|---|
| Linux | Vulkan `libvulkan.so.1`, AMD ROCr `libhsa-runtime64.so.1`, NVIDIA `libcuda.so.1` |
| Windows | Vulkan `vulkan-1.dll`, NVIDIA `nvcuda.dll` |
| macOS | Vulkan loader `libvulkan.1.dylib` or MoltenVK `libMoltenVK.dylib` |
| Android | System `libvulkan.so` |

The table describes loader paths. Hardware results below identify the platforms actually tested. On Vulkan, check capabilities as well as the version: for example, small scalar kernel parameters require `storagePushConstant8` (`bool`, `u8`, `i8`) or `storagePushConstant16` (`u16`, `i16`). Widen to `u32`/`i32` if missing. Older devices may need the corresponding storage extensions. A 1.2+ device without required features can use the 1.1 descriptor path if bundled and not forced to a newer version.

| Vulkan target | Portability notes |
|---|---|
| 1.0 / 1.1 | Storage-buffer descriptors and tagged offsets, including pointers embedded in structs. Tag zero is reserved for null. Synchronizing kernels use coherent buffers. Denormal control needs `VK_KHR_shader_float_controls`. |
| 1.0 | No subgroup ballots. Small push constants need `VK_KHR_8bit_storage` or `VK_KHR_16bit_storage`; actual `u8` arithmetic needs `shaderInt8` through `VK_KHR_shader_float16_int8`. |
| 1.1 | 16-bit storage features are core. 8-bit storage and extended subgroup integer types still require extensions. |
| 1.2+ | Buffer device addresses and the Vulkan memory model. Check 64-bit atomic support for each storage class separately. |
| 1.3+ | Subgroup size control is core, still subject to device features and size range. On 1.1/1.2 the runtime can use `VK_EXT_subgroup_size_control`. |
| 1.4 | Optional cooperative matrices, maximal reconvergence and expect/assume support. Bundle an older module for a software matrix path. |

### Environment variables

| Variable | Effect |
|---|---|
| `FICSH_GPU_BACKEND=auto` | Default. Alternatively list `amd`, `nvidia`, `vulkan`, `lavapipe` in order, e.g. `nvidia,vulkan`. |
| `FICSH_GPU_DEBUG=1` | Trace driver discovery and image selection. CUDA fallback is reported after PTX function lookup succeeds. |
| `FICSH_GPU_NV_PREFER_PTX=1` | Bypass native SASS selection. Include a compatible PTX image. |
| `FICSH_GPU_VK_VERSION=1.3` | Request a specific Vulkan version (`1.0`–`1.4`) for testing. |
| `FICSH_GPU_VK_VALIDATE=1` | Request the Vulkan validation layer; install it separately. Check both stdout and stderr. |

`--gpu=off` keeps frontend and audit checks, skips device code generation and ignores backend preferences. Device count is zero, `gpu_init` returns an invalid handle and launches return `GPU_ERR_UNSUPPORTED`. Use `when gpu == "off"` to select a CPU implementation. There is no automatic translation of a kernel into a CPU loop.

## 6. Hardware coverage

The [support matrix](gpu_support_matrix.json) lists **50 base targets**: five Vulkan versions, 29 AMD targets including generics, and 16 NVIDIA SMs. PTX and qualified spellings are not additional base targets. L0 means planned, L1 implemented, L2 statically verified, L3 checked on hardware, and L4 also benchmarked. A level applies to the recorded tests and devices.

| Level | Targets | Evidence |
|---|---|---|
| L4 | `vulkan:1.3`, `vulkan:1.4`, `amd:gfx1101` | [RX 7800 XT benchmarks](attestations/rx7800xt_phase4_l4.json) |
| L3 | `vulkan:1.0`–`1.2`, `amd:gfx11-generic` | [Vulkan](attestations/rx7800xt_phase2b.json) and [ROCr](attestations/rx7800xt_phase2a.json) on the same card |
| L3 | NVIDIA SM 60, 61, 70, 75, 80, 86, 89, 90, 100, 103, 120, 121 | [Linux hardware retest, 12 December 2026](attestations/nvidia_vast_2026-12-12.json) |
| L2 | NVIDIA SM 62, 72, 87, 110 and the other 27 AMD targets | Offline checks only |

**NVIDIA:** On Vast.ai, 15 workloads per exact SM passed separately as native-only SASS (180/180) and PTX (180/180). They include numerical comparisons, tiled multiplication, subgroups, transfers, spills, 64-bit atomics, and expected bounds and watchdog traps. All 186 additional checks passed, including 18 qualified-target vector adds. The latter do not establish full instruction coverage for variants. The 360 standalone device modules regenerated at `e614d16` matched the retest hashes. These are execution results, not throughput measurements.

The native-only image kind fixed driver loading on the B300 (SM103) and RTX 5060 Ti (SM120) with driver 620.70.10. GB10 (SM121) used an AArch64 Linux host; the other 11 used x86-64 Linux. The [attestation](attestations/nvidia_vast_2026-12-12.json) lists each device, driver, workload, run identifier and evidence digest. All 360 standalone modules also loaded directly through CUDA. Offline assembly and disassembly alone would not have caught the driver issue.

**AMD:** The RX 7800 XT ran native concrete and generic images, including 33,024 differential output comparisons at `568ef25`. The separate RDNA offline sweep covered 25 profiles and 1,100 objects across `-O0`–`-O3` against LLVM and AMD ISA definitions. This does not give other Radeon or CDNA devices hardware credit. Lavapipe provides software Vulkan testing only.

## 7. Safety and debugging

### Diagnose a failure

| Symptom | First check |
|---|---|
| `gpu_call`, `gpu_host_only` or `gpu_recursion` | Follow the call chain to the host-only or recursive operation. Allocate buffers on the host with `gpu_alloc`, then pass views. |
| `gpu_host_access` | Use `gpu_download` for a host read or `gpu_upload` for a write. |
| `gpu_barrier_div` | Move synchronization outside divergent branches. For cooperative matrix calls also make the operands uniform. |
| `gpu_limit` or `GPU_ERR_CONFIG` | Check declared and requested shapes, shared bytes, subgroup constraints and `--debug-gpu=report`. |
| `GPU_ERR_UNSUPPORTED` | Compare the selected backend and bundled images. Check for a skipped target or missing feature, including push-constant width. |
| `GPU_ERR_LAUNCH` | Check the ticket and the first driver error, including errors reported at a wait. CUDA lists a rejected native image before an unsuccessful PTX fallback. |
| Exit 134 | Read the trap or resource message. For async work identify the original submission, not just the wait site. |

`--check --diagnostics=json` provides source-level diagnostics. Use [device emission](#8-inspection-and-performance) for backend errors. Report internal compiler errors (`gpu_ice`, exit 70) with a reproducer and the full command.

### Device traps

Choose `--gpu-trap=fast` for bounds and null checks, `strict` for additional checks or `off` to disable automatic device traps. An explicit flag wins even under `--memory=off`. See [automatic mode selection and diagnostics](cli_and_memory.md#gpu-flags). `@no_bounds_check` suppresses bounds instrumentation in its body; `@allow(gpu_barrier_div)`, `@allow(gpu_shared_init)` and `@allow(gpu_all)` affect static findings, not synchronization or runtime checks.

Device faults are reported on the host with `[ficsh-gpu trap]`, backend, kind, source line, coordinates, `idx`, `len` and a reason. Vulkan reports `wg`/`loc`; native backends use `gid`/`lid`. A reported trap exits **134**. A synchronous call observes its own launch. Async traps surface oldest first at a covering observation, including a later blocking operation or slot reuse. The report identifies the kernel, launch line, ticket and observer. Check for submission errors separately.

| Kind | Meaning |
|---|---|
| 1 / 2 / 3 | Index out of bounds / null pointer / kernel-requested trap |
| 4 | Strict: tracked shared bytes read before being written |
| 5 | Strict: partial subgroup participating in a workgroup barrier |
| 6 | Native loop watchdog exceeded |
| 7 | Strict: pointer access outside its allocation |
| 8 | Reserved for misalignment; do not rely on an alignment check |

Strict mode uses tracked allocation extents, including for interior pointers. The runtime supplies a base and span for raw global pointer parameters. On Vulkan 1.0/1.1 it uses buffer tags and lengths with padding excluded. Null and out-of-allocation accesses have distinct reports. For kind 7 the index is a byte offset and the limit is the exclusive upper bound on **starting** offsets. Unknown origins can produce a warning rather than a check.

For tracked shared storage the compiler reserves one initialization bit per byte, rounded to words per slot. A read-modify-write needs an initialized value. A proven full write followed by a barrier can eliminate the check. Strict barrier checks compare the participating subgroup lanes with the entry ballot. They cannot detect an entire missing subgroup, and Vulkan 1.0 lacks ballots. These checks do not prove race freedom.

In kernels with barriers a failed check can leave the lane participating in synchronization while suppressing subsequent memory effects. Guarded loads and atomic results contribute zero; do not rely on partial output. `--gpu-watchdog=N` is a separate loop counter on **AMD and NVIDIA**, not a wall-clock timer or a Vulkan safeguard. A trip ends the affected NVIDIA lane or AMD wave. Choose a budget above normal loop-header visits, including the final test. The host wait timeout does not terminate a running kernel.

One outstanding software-driver case: a read through a null, empty slice on lavapipe has terminated the process before a bounds report. Skip empty workloads rather than relying on a trap to handle them.

## 8. Inspection and performance

Emit and inspect the quick-start kernel without opening a device:

```bash
./build/ficshc -O2 --gpu=vulkan:1.4,amd:gfx1101,nvidia:sm_89,nvidia-ptx:sm_89 \
    --gpu-emit-only --gpu-emit-dir=art --debug-gpu=report,asm,verify saxpy.fsc
spirv-val --target-env vulkan1.4 art/saxpy.spv
python3 tools/verify_amd_hsaco.py art/saxpy.hsaco --mcpu=gfx1101
python3 tools/verify_nv_cubin.py art/saxpy.cubin --expect-sm 89
python3 tools/verify_nv_cubin.py --ptx art/saxpy.ptx
```

Selected `-O2` report lines for this source at `e614d16`:

```text
[gpu-opt] fn saxpy folded=0 strred=3 cse=9 licm=0 dce=15 unrolled=0 coal_ok=3 coal_strided=0 coal_irreg=0 lds_bank_warn=0 ray_any=0
[gpu-be] fn saxpy arch=gfx1101 vgprs=24 sgprs=16 lds=0 scratch=0 spills=0 coalesced=0 est_occ=16 vgpr_cap=256 max_wg=256
[gpu-nv] sm_89 kernel=saxpy regs=21 reg_cap=255 max_wg=256 smem=0 local=0 code=2816
```

Look first for spills, scratch/local storage, strided accesses and shared bank warnings. `est_occ` is a compiler estimate. In AMD listings, `// mm:` annotates ordering, scope and address space; the HSACO verifier's `--listing` option can check the encoded instructions and memory model against the listing. In SASS listings `S` is the gap after issue; `WT` waits before operand access. Conservative double-precision issue spacing on several SMs trades scheduling freedom for correct dependent results.

### Vulkan matrix kernels

At `-O2` and `-O3`, Vulkan-only builds with the default checks can unroll a 16-step FP32 dot product like the one in [tiled SGEMM](../benchmarks/gpu/bench_sgemm.fsc). Look for `unrolled=1` in `--debug-gpu=report`. When the audit proves the tile indices in bounds, the 32 shared reads can use one branch between the barriers. Lanes that failed an earlier check still receive zero for each read. The multiply/add order is preserved. Bundling a native backend keeps the smaller loop in the shared IR.

The Vulkan 1.0–1.3 software implementation of `@coop_mma_16x16x16_f16_f32` can reuse a B value across four output rows per lane for fixed groups of 16, 32 or 64 work-items, and two rows for 128. Dynamic and irregular groups compute one element at a time. Vulkan 1.4 uses cooperative matrix instructions. These optimizations trade larger SPIR-V modules and more live values for fewer branches or loads; measure on the intended driver.

### Reading native listings

* Read-only, nonescaping slice and struct fields at constant offsets can be read directly from AMD kernel arguments or NVIDIA constant bank 0 / PTX `ld.param`. A write, a dynamic field offset, an unsupported alignment or an escaping address can require a private copy. Look at `scratch=` on AMD and `local=` on NVIDIA.
* AMD scalar argument dependencies need a zero LGKM count on gfx9–11 or KM count on gfx12. `s_waitcnt_depctr`, `s_wait_alu` and padding instructions can reflect generation-specific hazards. The HSACO verifier checks scalar waits independently. `long_branches=` and `long_branch_sgprs=` identify distant branches and their temporary register pair.
* RDNA `wave=64` can change register pressure and occupancy. On gfx10, cross-half lane exchange can use four additional LDS bytes per possible work-item; gfx11+ can use `v_permlane64_b32`. Reductions and scans reserve separate registers for operations that temporarily activate the whole wave.
* NVIDIA uses longer double-arithmetic delays on SM60, 70, 72, 80, 90 and 100 after incorrect dependent results on P100 and V100. Pascal instruction expansions can wait at their first instruction and signal the result at their last. Treat stalls as part of the generated dependency schedule.

At `-O2` and above, `--gpu-sched=tuned` can reorder independent AMD operations. `safe` avoids that reordering; `serial` uses conservative native waits and stalls for comparison. Vulkan scheduling belongs to the driver. AMD emits long branches when a short displacement cannot reach. Read-only parameters can stay in argument storage instead of scratch.

The tuned gfx1101 wave32 path can expand bounded shared dot products, fold row offsets and pair independent LDS reads under one guard while preserving watchdog counts. Do not extrapolate this to size-optimized or mixed-target builds. On one RX 7800 XT, the 1024² FP32 tiled SGEMM median over 11 interleaved batches improved from 9.734 ms (`568ef25`) to 2.636 ms (`db1f227`). This is a kernel timing, distinct from Vulkan startup and the earlier L4 measurements.

Run `python3 benchmarks/run_gpu_benchmarks.py --json-out=results.json` on a compatible RX 7800 XT setup for the repository's SAXPY, SGEMM, matrix and histogram workloads. See [GPU benchmark methodology](benchmark_methodology.md#gpu-benchmarks) for what the timer includes.

### Verification tools

The ISA simulators use Python 3.13+ (`math.fma`). For Vulkan 1.4 install SPIRV-Tools 2025.1+. For AMD byte-for-byte encoding checks and the hazard and memory-model comparisons, use LLVM and LLD 23.1.x as in CI. LLVM 21 encodes unused RDNA VOP3 operands differently. Set `LLVM_OBJDUMP` to override the HSACO verifier's ROCm or `PATH` lookup. NVIDIA's offline tools can disassemble cubins or assemble PTX when available; the driver is needed to load or execute an image.

* `./tests/run_gpu_tests.sh --offline ./build/ficshc` runs the GPU suite without devices. Drop `--offline` for available live tests (also step 14 of `tests/run_all.sh`). `FICSH_GPU_LIVE=0` disables live checks; `FICSH_GPU_REQUIRE=tools,amd,vulkan` makes missing requested prerequisites fail. Other requirements are `nvidia`, `lavapipe`, `validation`.
* `./tests/test_gpu_sim.sh ./build/ficshc` runs the AMD, SASS and PTX simulator checks. `./tests/test_rdna.sh ./build/ficshc /path/to/AMD_GPU_MR_ISA_XML_2026_08_06.zip` runs the separate Radeon gate with [AMD's machine-readable ISA](https://gpuopen.com/machine-readable-isa/). Offline tools check selected encodings, behavior and dependencies, not physical timing.
* `./tests/build_amd_suite.sh build/amd_ci` and `./tests/build_nvidia_suite.sh build/nvidia_ci` produce portable x86-64 Linux bundles. The AMD bundle includes all 29 targets. On a suitable host run the included `run_amd_ci.sh` or `run_nvidia_ci.sh`; exit 77 means skipped. A mixed SASS/PTX bundle alone does not prove native execution.

The Radeon gate also looks for the XML archive in `${XDG_CACHE_HOME:-$HOME/.cache}/ficshc` or at `AMD_ISA_XML_ZIP`. The wait checker tracks register dependencies, pending memory operations and shared releases at barriers, with up to 63 entries per queue. It does not model cache coherence, arbitrary cross-wave races or throughput.
