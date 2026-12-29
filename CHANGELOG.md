# Changelog

## 26.3.4.2 (2026-12-29)

Rebuild programs that were built with an earlier release: this one fixes wrong results at `-O2`, the default level, and missing memory checks.

### Behavior Changes
- Appending to a `StrBuf` that cannot grow stops the program with exit code 134. Before, text was dropped or written past the buffer.
- `fmt_parse_i64` rejects numbers outside the `i64` range.
- Files and sockets that `std` opens are closed when the process starts another program.
- Memory traps that know the source file print it before the line. Scripts that match `[line N]` must accept `[file:N]` too.

### Optimizer & Code Generation
- **Faster compiler.** `ficshc` builds itself in about 1.07 s instead of 1.55 s on the development machine. Generated programs keep their speed: most of the work is in the compiler's own passes.
- **Wrong results at `-O2` and `-O3`.** Fixed cases in every memory mode:
  - An `f32` comparison that selects between `f64` values.
  - Loop counters read after an unrolled or jammed inner loop.
  - Vectorized loops with more than 32 values, two different numerators over a square root, and four parallel states with constants.
  - A local that is assigned directly while a pointer to it is also read, and struct copies read through a pointer that is assigned twice.
- **Constant floating-point expressions.** The compiler rounds each operation once, ties to even, as the processor does. Before, about one `f64` result in twenty was off in the last bit, `f32` constants kept `f64` precision, and `0.0 / 0.0` gave 0.
- **AArch64.** Fixed a fused shift that used a stale register, branches out of reach in large functions, index checks whose operand lived in `x0` or `x1`, struct arguments on the macOS stack, and the alignment of composite arguments. These were checked in the machine code, not on hardware.
- **Smaller code.** x86-64 uses short branches, folds global addresses into memory operands and reuses condition codes.
- **`--bisect`.** `--bisect`, `--bisect-list` and `--skip-pass` find the optimizer pass that changes a result.

### Memory Audit & Runtime Verification
- **Missing checks.** The auditor could prove a wrong fact and delete a check that was needed, in `fast` and all higher modes. Fixed for pointers that may be null, `&&` and `||`, fields changed through copies or aliases, two objects from one allocation site, function pointers, locks and handles, arenas, and frees through another slot.
- **Paired arrays.** The proof that let a loop over two arrays of equal length skip one check was wrong and is switched off. Such loops can be slower in checked modes.
- **Fewer false errors.** Freeing or returning a pointer that is wrong only on some path is a warning, not an error. Branches that known values decide are skipped outside loops.
- **Trap messages.** Traps name the access, its size, the address and, where known, the object.
- **Stack objects.** `strict` tracks 1024 objects per region instead of 32 and checks whole records for initialization.
- **Freed blocks.** Checked modes above `fast` delay reuse of freed blocks and randomize its order, so more uses after a free are caught.
- **Race detector.** Fixed false and missed reports around fences, thread start and join, and locals reached through stored addresses.

### Standard Library
- **Threads.** `mutex_unlock`, `RwLock` releases and `tpool_submit` no longer touch the object after another thread may have freed it. `parallel_for` called from tasks of the same pool cannot hang any more.
- **Allocator.** Remote frees and small blocks in threaded programs cost fewer atomic operations. `mem_copy`, `mem_move` and `str_equal` are faster.
- **`std.process`.** On Linux, starting a child does not copy the address space. Environments over 128 KiB are passed whole. Fixed redirects and writes to a child that has exited.
- **`std.net`.** Writing to a closed connection returns an error instead of stopping the program with `SIGPIPE`.
- **`std.math`.** `sin`, `cos` and `tan` stay accurate for large arguments near multiples of pi/2.
- **Windows.** `std.fs` accepts standard handles and UNC paths. `std.os` memory functions return 0 or -1 as on other systems.

### GPU Compute & Graphics
- **Adapters.** `gfx_init_ex`, `gfx_init_kind` and `gfx_init_drm` choose a graphics device explicitly. `gfx_limits` reports its limits and memory use.
- **Partial updates.** Passes take a `render_area`. Added rectangle uploads, copies, blits and reads, `GFX_R8` and component swizzles.
- **Lifetimes.** `gfx_destroy_deferred` releases an object without waiting for the device. Small images share memory allocations.
- **Linux interop.** Added DMA-BUF import, DRM modifiers, sync files and external timeline semaphores. See [Linux DMA-BUF](docs/vulkan_graphics.md#linux-dma-buf-drm-modifiers-and-external-sync).
- **Waits.** `gpu_wait_timeout` takes a time limit. A lost device is reported as `GPU_ERR_DEVICE_LOST` instead of stopping the program.
- **Wrong results in kernels.** Fixed cases on every backend. Rebuild shaders and kernels:
  - Loops whose lanes leave in different iterations or through several exits, `continue` that only some lanes take, and early returns inside loops. Some of these gave invalid SPIR-V or stopped the compiler.
  - Unrolled loops with 64-bit counters, guarded loads that were moved out of a loop, and constants cast to `bool`.
  - AMD: signed division, 64-bit integers cast to `f32`, spilled values, and subgroup votes on wave64 devices.
  - NVIDIA: lanes that part in a loop meet again at its exit. PTX: swapped loop variables and signed 8- and 16-bit loads.
- **Pointers to locals.** Kernels that choose between pointers to two locals read the right one.
- **Ray queries.** Queries that read only `@ray_query_hit()`, such as shadow rays, now stop at the first triangle from `-O1`. No source change is needed. See [Ray tracing](docs/vulkan_graphics.md#ray-tracing).

### Tests
- Added model fuzzers for loops, pointers, float edges, proofs and runtime checks. CI runs them with new seeds each time.
- `gpu-regress` runs kernels that a backend once compiled wrongly in the AMD, SASS and PTX simulators.
- The self-compile limit counts instructions (17.0 billion) where the processor allows it, so a busy machine does not fail it.

## 26.3.4.1 (2026-12-27)

### Vulkan graphics

- Compile `@vertex` and `@fragment` to embedded SPIR-V for explicitly selected Vulkan 1.0–1.4 targets. The default remains Vulkan 1.4. Vulkan 1.3 and 1.4 also support task and mesh, triangle tessellation and geometry on capable devices.
- Use [`std.gfx`](docs/vulkan_graphics.md) with `std.gpu` buffers and tickets for offscreen rendering, texture sampling, recorded compute, indirect draws, depth/stencil, multisampling, device queries and presentation. Linux XCB and Wayland have live presentation coverage.
- Add [ray queries and six ray stages](docs/vulkan_graphics.md#ray-tracing), triangle and AABB builds and refits, variable-size sampled-image tables, integer storage, compressed texture uploads, multiple vertex streams and optional dedicated compute and presentation fences.
- Preserve structured SPIR-V loop exits for nested early returns in shaders, including vector-valued returns.
- Try the [shadowed scene](examples/vulkan_scene.fsc) in a window or render it to a PPM. [Hardware evidence](docs/attestations/rx7800xt_vulkan_graphics.json) covers RADV on the RX 7800 XT. Use `ficshc` 26.3.4.1 with its matching `std/`.

## 26.3.4.0 (2026-12-23)

Rebuild programs that were built with an earlier release: this one fixes wrong results from loops at `-O2`, the default level.

### Breaking Changes
Some programs need small edits. They affect few programs and are quick to make, so this is a minor release. [Porting and Upgrading](docs/porting.md#upgrade-from-26331) shows each change before and after. In the source tree, `python3 tools/ficsh.py fix main.fsc` previews the mechanical edits and `--apply` writes them.

| Change | What to write |
|---|---|
| Dropping a result that reports a failure is an error, for example from `thread_join`, `chan_send`, `map_put` or `os_write` | Check it, or `let _ = f()` |
| `io_write_all` returns a status that must be used | Check it, or `let _ = io_write_all(...)` |
| Enums are distinct types: a number or another enum is no longer accepted | `Mode.On`, or `n as Mode` |
| An enum that holds flags or unknown values must be open | End its list with `_` |
| A `match` on an enum must cover every variant | Add the arms, or `_ => { ... }` |
| Repeated, unreachable and out-of-range `match` patterns are errors | Remove them |
| Repeated variant names, and casts between a struct and a number, are errors | Rename the variant, use a field |
| Keywords cannot be used as names. `try` and `errdefer` are new keywords | Choose another name |
| Using a slice or pointer into a buffer that was certainly freed or moved is an error | Take the slice again |

Three changes alter programs that still compile:
- A run-time cast to an enum stops the program if the value is no variant, unless the enum is open, or `@no_bounds_check` or `--memory=off` is used.
- Generic unions are laid out as unions, so their size and field offsets can differ.
- The `main` of the file on the command line runs, even if an imported module also has one.

### Language & Frontend
- **Enums are distinct types.** A variant still converts to an integer without a cast. `enum Name: u8` sets the representation, and `_` at the end of the list makes an open enum that accepts any value.
- **Enums with values.** Variants can carry values: `enum Shape { Circle(f64), Rect(f64, f64), Empty }`. `match` takes them apart. They can be generic, and an enum such as `enum Opt[T] { Some(T), None }` over a pointer is stored as that pointer.
- **Errors.** `try f()` takes the value of an `Ok` or returns the `Err` to the caller. `errdefer` runs only when a function fails. `@status(ok: 0)` states which return codes mean success, for `errdefer` and for the memory auditor.
- **Required results.** Mark your own functions `@must_use` to make dropping their result an error.
- **Generic unions.** Fields of a generic union share their storage. Before, each field had its own space.
- **Imported `main` fix.** When an imported module had a `main`, that one ran instead of the program's own, without a message. An imported `main` is now used only if no file on the command line has one. All releases at least since 26.2.1.3 are affected.

### Standard Library
- **`std.result`.** Added `enum Res[T, E] { Ok(T), Err(E) }` for new functions that can fail. Existing `std` functions keep their return codes.
- **Write errors.** `io_write_all` returns `0` or a negative error. Before, a full disk or closed pipe went unnoticed.
- **Marked functions.** The [full list](docs/stdlib.md#results-that-must-be-used) names every `std` function whose result must be used.

### Diagnostics & Source Tools
- **Clearer errors.** Errors show the source line with the place marked and say what to do: the expected and the found type with the cast to write, the declaration of a function called with the wrong arguments, the fields or variants that exist, the import a name needs, and similar names. Common constructs from C, Rust, Go, Zig and Python (`x++`, `a ? b : c`, `let mut`, `p->x`, `v.push(3)`, `switch`) get the FicshScript form.
- **Memory reports.** Memory checker reports show the file, the line and the allocation or free they refer to.
- **Fix command.** `python3 tools/ficsh.py fix main.fsc` previews safe edits for a whole program, and `--apply` writes them. See [Repair a program](docs/source_tools.md#repair-a-program).
- **JSON.** Diagnostics gain `expected`, `found`, `note`, `help`, and `fix`, an edit that is safe to apply. Existing fields and messages are unchanged.

### Memory Audit
- **Stale slices.** Using a slice or pointer into a buffer after a call that certainly freed or moved it is an error. After a call that may have done so, such as `vec_push`, it is a warning.
- **Stale facts fix.** After a callee replaced the buffer behind a field, the auditor kept what it knew about the old one and could leave out a check that was needed. Earlier releases are affected.
- **Null check fix.** When a helper stored an unchecked `heap_alloc` result in a field of its argument, the caller could lose its null check on that field, so a failed allocation crashed with a segmentation fault instead of a null trap. The check is now left out only if the helper itself has already used the memory on every path. Earlier releases are affected.
- **Ownership across calls.** The auditor tracks every allocation a call makes, not only the first, and knows that memory belongs to the caller only if the call succeeded. A helper that frees or allocates only under a condition no longer causes a definite error in its callers; if the auditor cannot decide, it warns.

### Optimizer & Code Generation
- **Wrong results from loops at `-O2` and `-O3`.** Correct programs could silently print or store wrong values. No case was found at `-O0`, `-O1`, `-Os` or `-Oz`.
  - A counter kept across nested loops but mentioned only in the inner one could start again from its old value in each pass of the outer loop: `for p in parts { for i in 0..str_len(p) { out[n] = p[i]; n += 1 } }`. `--memory=strict`, `provenance` and `full` in 26.3.3.0 and 26.3.3.1.
  - A parameter that a loop changes and that is used only inside the loop could be read uninitialized. In every memory mode, `fast` and `off` included, for loops with a short constant trip count (since 26.1.3.2). In `verified`, `strict`, `provenance` and `full` also for loops with a masked index such as `t[p & 15]` (since 26.1.2.0).
  - A vectorized or jammed loop could miss that its buffers overlap when its counter did not start at the constant written nearest above it, for example after `if c { i = 0 }` or when an outer loop sets the counter back below 0. In every memory mode, in all releases at least since 26.2.1.3.
- **Hoisted range checks at `-O2` and `-O3`.** For the same kind of counter, the check that `verified`, `strict`, `provenance` and `full` make once before a loop covered the wrong elements. It could miss an access out of bounds or stop a correct program. Since 26.2.1.0.
- **AVX2.** Added `f64x4` and expanded AVX2 codec and DSP intrinsics for x86-64-v3 targets, including conversions, shuffles, gathers and fused multiply operations.
- **256-bit calls.** Fixed 256-bit argument and return handling across calls on System V AMD64 and Windows x64.
- **Windows x86-64 COFF objects.** `--emit=obj` with `--target=x86_64-windows` writes a relocatable COFF object with x64 unwind records for an external linker. The default output name is `a.obj`. The object needs no `main`. Combining it with `--shared` or `--gpu-emit-only` is rejected.

### GPU Compute & Graphics
- **Metal.** `--gpu=metal` compiles kernels to Metal Shading Language 3.2 and `--gpu=metal:4.1` to 4.1. On macOS, `std.gpu` launches them through the new `std.metal_rt` without an SDK. It is opt-in: the default and `--gpu=auto` still emit Vulkan 1.4 only. See the [Metal backend](docs/metal_backend.md) for the supported subset.
- **Graphics stages on Metal.** Added `@vertex`, `@fragment`, `@mesh` and `@object` functions with varyings, textures, samplers, depth and multiple render targets. Other backends reject them.
- **Metal test coverage.** Metal 3.2 compute, `std.gpu` launches and offscreen rendering passed on a virtual Apple GPU in CI. Mesh and object stages and Metal 4.1 are checked offline only. No physical Apple GPU was tested.
- **Vulkan batches.** `gpu_batch_begin` and `gpu_batch_end` record asynchronous launches into one submission. Between `gpu_batch_unordered_begin` and `gpu_batch_unordered_end`, independent launches can overlap. One barrier follows the group. See [Batches](docs/gpu.md#batches).
- **Vulkan queues.** `FICSH_GPU_COMPUTE_QUEUE=1` prefers a compute-only queue. `FICSH_GPU_QUEUE_PRIORITY=low|medium|high|realtime` requests a global priority and falls back to the default if the driver refuses it.
- **Cooperative matrices.** Added the per-subgroup `@mma_*` intrinsics for Vulkan, which load, multiply, scale and store tiles held in numbered slots.
- **SPIR-V output.** Aligned 16-byte vectors in shared memory are read and written as one `uvec4`. Accesses are marked `NonPrivate` only in kernels that order global memory. `@f16_to_f32` takes fewer instructions and keeps the same bits, including subnormals and NaN payloads.
- **SIMD address spaces.** Vector loads and stores in kernels keep the address space of their pointer.

### Tests & Documentation
- Added the [Porting and Upgrading](docs/porting.md) guide for earlier FicshScript, C, Rust and Zig. The tests compile every example in it.
- Added regression tests and generators for enums, `match`, `try`, `errdefer`, `@must_use`, stale slices, ownership across calls, suggested edits, values kept across loops and imported `main` functions.
- Added C interoperability tests for System V AMD64 and Windows x64, including Windows unwind checks, and a Metal verifier, simulator and macOS CI.
- The offline GPU suite runs its scripts in parallel. The self-compile overhead check interleaves its samples across memory modes and allows 1,600 ms locally.

## 26.3.3.1 (2026-12-18)

### Memory Audit & Proofs
- **Cross-call diagnostics.** The static auditor now follows known arguments, concrete roots, pointer fields, slices and stack-derived addresses through short private helpers, counted loops and recursive calls. It reports definite call-site buffer overruns, null dereferences after field resets, duplicate releases through aliases, leaks from constructor records, uninitialized strided or grown-tail bytes, guarded allocation-size overflow, lock/resource path errors and masked-index bounds.
- **Allocation-size proofs.** Signed helper expressions and counted-loop/record accumulators can prove allocation sizes and positive capacity doubling. Unproven sizes remain visible to `--mem-strict-static` and diagnostics.
- **Proof reporting.** Added `--mem-report=sites` for a pre-instrumentation IR inventory with stable site IDs, boundary records and supplemental `index_proof`/`operand_proof` evidence. `--mem-report=missed|all` and JSON output now include live-function counts and arithmetic overflow traps.

### Runtime Verification & Optimizer
- **Size checks.** Checked builds retain size validation for custom `@alloc`/`@free` pairs, guard loop-carried allocation arithmetic at its update, and make `std.sync.tpool_init` validate worker and queue sizes before multiplying, releasing workers if the queue allocation fails.
- **Check merging fix.** In uninitialized-read modes (`strict`, `provenance`, `full`), separate proven reads are no longer merged into one range check that would cover uninitialized bytes between them, including newly allocated realloc tails. Added a regression test covering `--no-proof-elision`.
- **Audit support.** Function-pointer specialization can inspect eligible callbacks during check-only builds.

### Tests & Documentation
- Added regression and oracle coverage for the new audit queries, diagnostics, memory sites, size recurrence, slice bounds, proof reporting and golden elision results; updated the GPU trap fixture for the stricter static audit.
- Updated `docs/cli_and_memory.md` (allocation-size arithmetic, non-null parameter proofs, cross-call diagnostics, `--mem-report=sites`) and `docs/stdlib.md` (`tpool_init` limits).

## 26.3.3.0 (2026-12-16)

### Source Tools & Debugging
- **Code navigation and rename.** Run `ficshc --semantic-index` to stream resolved bindings as JSON Lines. The Python 3 helper in the source tree, `tools/ficsh.py`, finds definitions, references and callers, shows types and previews renames. It checks that edited references still resolve to the intended declarations before applying a rename.
- **Opt-in caching.** Use `--token-cache DIR` to reuse tokens for unchanged files. The helper's `--cache-dir` reuses successful checks, indexes and native builds after validating their inputs. Changed dependencies trigger fresh semantic analysis and memory verification. Use a private cache directory because entries can contain source code and executables.
- **Native debugging.** All six host targets support DWARF line tables with `-g1` and typed locals with `-g` or `-g2`. Start with `-O0 -g` to inspect local values. See the [source tools guide](docs/source_tools.md) for examples and debugger limitations.

### Language & Frontend
- **Binary embedding.** Initialize a top-level `const` with `@embed_bytes("path")` to store a host `[]const u8` or exact-size `[N]u8` in read-only storage. Lookup starts beside the declaring file and continues through `-I` directories. The compiler enforces a 256 MiB read-only data budget. `--check` validates the file without reading its payload.
- **Diagnostics.** The compiler can report multiple independent errors in the same function. Generic template checks continue past array bounds that become nonpositive with placeholder types, so later errors remain visible.
- **Generics and deferred calls.** The frontend reuses generic body positions and simple parameter patterns. Simple deferred calls can reuse lowered instructions while still reading the argument at each exit.
- **Compiler timings.** `--time-passes` now works with `--check` and reports generic checking and function pointer specialization separately.

### Standard Library
- **Four new modules.** Use `std.fs` for file metadata, directory iteration and paths, `std.dynlib` for shared libraries and symbol lookup, `std.env` for environment variables and `std.process` for child processes, pipes, environment overrides and working directories. On Linux, `std.fs` and `std.process` work without libc.
- **Platform integration.** `std.gpu` now uses `std.dynlib` and `std.env`. On Windows, the runtime and `std.process` follow `CommandLineToArgvW` rules for quotes and backslashes.

### Optimizer, Audit & Runtime Verification
- **Optimization.** The compiler folds interval comparisons and redundant integer masks, deduplicates checks across basic blocks and extends loop versioning for spatial checks and bounds lookups. In verified and stricter modes, it can infer `*noalias` from provenance in closed programs.
- **Compiler resources.** Linux builds can grow the token buffer by remapping pages. Concurrency analysis and function pointer specialization reuse scratch buffers. The optimizer skips redundant copy propagation and avoids revisiting unchanged function summaries.
- **Memory proofs.** The auditor can prove bounds and initialization independently for eligible non-union structs. Instrumentation can prove bounds for constant offsets into stack slots.
- **Foreign calls.** Indirect `extern fn(...)` calls now get the same buffer redzone checks and initialization tracking as direct foreign calls in verified, strict, provenance and full modes. Control-flow trap messages point to the foreign function pointer syntax.
- **Multithreading.** The runtime uses wait-free stack bounds lookup and a most-recently-used cache with sequence and epoch checks.

### Tests & Documentation
- Added regression coverage for source queries, rename safety, cache invalidation, DWARF, generic bounds, error recovery, deferred calls, the new standard library modules, foreign calls and cross-target binary embedding.
- Added a [compiler comparison procedure](docs/benchmark_methodology.md#comparing-compiler-time-and-peak-memory) for elapsed time, peak memory and output hashes. Updated the language specification and guides for the new APIs, integer literal suffixes and verifier behavior.

## 26.3.2.0 (2026-12-13)

### GPU Migration from 26.3.1.0
- **Vulkan by default (breaking):** rebuild host programs and device images together with the matching `std/`. The default and `--gpu=auto` now emit **Vulkan 1.4 only**. To keep the old implicit Radeon image, use `--gpu=vulkan:1.4,amd:gfx1101`. List older Vulkan versions, NVIDIA SASS and `nvidia-ptx:sm_…` JIT fallback explicitly. `--target` still selects the host. `--gpu=off` keeps source checks, reports zero devices and returns `GPU_ERR_UNSUPPORTED` (−4) on launch.
- **Subgroups (breaking):** `@subgroup_ballot` now returns `u64`. Use `1u64 << lane` or the `gpu_ballot_*` helpers. `subgroup_size` is enforced when specified: RDNA defaults to 32 and also supports 64, CDNA requires 64, NVIDIA requires 32.
- **Launch geometry:** nonzero launch dimensions must match a fixed kernel workgroup. For dynamic sizes, zeros inherit `[64, 1, 1]` component by component, including on older Vulkan versions. Grid zeros mean one group. Invalid geometry or excessive resource use returns `GPU_ERR_CONFIG` (−6).
- **Host access (breaking):** use transfers to read or write device memory. Host dereferences of `global` views are compile errors, including in host-reachable helpers. Forming views and reading lengths remain valid.
- **Target selection:** `when gpu_backend`, `gpu_arch`, `gpu_feature` and `vulkan_version` are evaluated per target inside functions. Host code sees backend `"none"`. Top-level use and unknown features (including `async_copy_lds`) are errors. Use `when gpu == "off"` for host-only builds and `exec_domain` for dual-use helpers.

### Vulkan & SPIR-V
- **Tiled FP32 dot products:** at `-O2`/`-O3`, Vulkan-only builds can unroll a 16-step shared-memory dot product and guard all 32 reads with one branch when the audit proves the tile indices in bounds. A lane that failed an earlier check still reads zeros and reaches both barriers. Multiply/add order is preserved.
- **Cooperative matrices:** the Vulkan 1.0–1.3 software fallback reuses each B value across up to four output rows per lane. Vulkan 1.4 runs the matrix instructions once per workgroup in subgroup 0, fixing repeated accumulation when `C == D`. The runtime can select a compatible subgroup size or an older bundled module. See [Vulkan matrix kernels](docs/gpu.md#vulkan-matrix-kernels).
- **Correctness & driver support:** fixed structured loop exits, storage-buffer selection on 1.0/1.1, buffer visibility, atomic ordering, vector and aggregate accesses, and cached descriptor layouts. Added 64-bit global and shared atomics. The runtime checks 8/16-bit push constants, float controls and subgroup capabilities, and reuses Vulkan instance discovery when opening the first device.

### Language, Standard Library & Diagnostics
- **Kernels & generics:** generic launches infer types through device pointers and slices. Plain helpers get device copies; `std.math`, bit operations and 128-bit SIMD work independently of host CPU features. Device code rejects host-only calls, strings, globals, inline assembly, `cpu`/`feature` tests, AVX2 types and unsupported vector operations.
- **Launch bounds:** added `@kernel` settings `max_threads`, `min_blocks`, `max_regs` and `requires = [...]`. Bundles record per-kernel limits, required capabilities and reasons for skipped targets. No viable target is a build error; a device unable to meet a requirement returns `GPU_ERR_UNSUPPORTED`.
- **`std.gpu` queues:** added [asynchronous launches and transfers](docs/gpu.md#4-queues-and-asynchronous-work), `@gpu_launch_async`, `u64` tickets, `gpu_poll` (`GPU_PENDING = 1`) and cross-queue host waits. `gpu_sync` waits for one queue. A timeout leaves work pending. Completion reports traps in submission order with the kernel, launch site, ticket and observing operation.
- **Device discovery:** `gpu_device_count` and `gpu_init` share discovery order and deduplicate complete PCI identities. Automatic selection considers kernel coverage before backend preference, with Vulkan first within each hardware tier. `FICSH_GPU_BACKEND` accepts an ordered list. See the [runtime API](docs/stdlib.md#stdgpu).
- **Diagnostics & CLI:** GPU errors include source locations and JSON call chains. Added `gpu_ice` exit 70 for internal errors, consistent artifact naming, assembly listings, per-target reports and `--debug-gpu=long-branch`. `--memory=full` enables internal verification.

### Native GPU Codegen & ABI
- **AMD:** corrected ELF machine IDs for `gfx1034`–`gfx1036`, register spills, scalar argument waits, instruction hazards, atomic ordering, RDNA 3/4 shared compare-exchange and wave64 masks. Added native global and shared 64-bit integer atomics across all targets and long branches for distant jumps. Read-only arguments can avoid scratch copies; tuned `gfx1101` builds unroll tiled dot products and pair independent LDS reads.
- **NVIDIA loader:** rebuild old cubins. Blackwell SASS-only images use kind 4, CUDA OSABI `0x41`, ABI version 8 and compatibility notes. Fixed driver loading on 620.70.10 (B300 and RTX 5060 Ti), per-entry metadata, symbols, barriers and launch argument sizes. CUDA reports the failing operation and actual image, confirming PTX fallback only after a successful lookup. PTX versions now span 7.0–9.0.
- **NVIDIA codegen:** fixed Pascal products, shifts, control hazards and CAS alignment; 64-bit `@umulhi`; Hopper and newer branches and signed atomic min/max; HMMA accumulation and PTX matrix operands. Corrected 64-bit shared atomics, memory ordering, narrow arguments, vector copies, shuffles and scans. Longer issue delays after double arithmetic fix dependent results on P100 and V100 and can cost throughput.
- **Across backends:** fixed multiple loop exits, divergent subgroup operations, SIMD lane and byte arithmetic, binary16 conversions and workgroup-wide cooperative multiplication. Native scalar and vector square roots are correctly rounded. The auditor checks collective participation and recognizes more uniform reads. See [precision and matrix limits](docs/gpu.md#arithmetic-vectors-and-matrices).

### Memory Audit & Runtime Verification
- **Device checks:** `--gpu-trap` explicitly overrides `--memory`, including in device helpers. Strict checks cover allocation extents, shared initialization and subgroup participation at barriers. Trapped work-items kept alive for barriers skip later memory effects; guarded loads and atomics yield zero, including spilled results. The loop watchdog is native-only.
- **Resource lifetimes:** the auditor tracks device use and buffer ownership independently. Finish outstanding work, free buffers and shut down devices on all paths. Runtime leak reports identify the acquisition file and line. Opaque pointer handles are tracked by value on use and release, fixing a `CloseHandle` crash in the self-hosted Windows compiler.

### Benchmarks, Tests & Docs
- **Vulkan timings (Radeon RX 7800 XT, RADV):** tiled SGEMM on `vulkan:1.4` dropped from `175 → 160 µs` at 512² and `885 → 789 µs` at 1024² (**−10.8%**). The `vulkan:1.3` software MMA fallback dropped from `184 → 164 µs` and `1,472 → 932 µs` respectively (**−36.7%** at 1024²). These are median dispatch times over 11 alternating `-O2` runs against `64b8f15`, immediately before the two SPIR-V optimizations. Both shaders used more registers without spilling.
- **NVIDIA hardware:** the [2026-12-12 retest](docs/attestations/nvidia_vast_2026-12-12.json) covered 12 exact SMs: **180/180 native-only SASS** and **180/180 separate PTX** cases passed, plus 186 additional checks. All 360 modules regenerated at `e614d16` matched the tested hashes. The [support matrix](docs/gpu_support_matrix.json) lists these targets at L3 for correctness; SM62, SM72, SM87 and SM110 remain L2.
- **AMD & SPIR-V verification:** RX 7800 XT hardware checks covered `gfx1101` and `gfx11-generic`. `tests/test_rdna.sh` checks 25 RDNA profiles offline using LLVM, AMD ISA XML and simulation. The portable AMD bundle includes all 29 targets. `spirv-val` accepted 1,822 emitted test modules across Vulkan 1.0–1.4 at `-O0` and `-O2`.
- **Documentation & CI:** added the [GPU programming guide](docs/gpu.md) and integrated [GPU tests](docs/gpu.md#verification-tools) as step 14 of `tests/run_all.sh`. The CPU evolution suite now covers 36 workloads; the published CPU results are for 26.3.1.0.

## 26.3.1.0 (2026-12-10)

### GPU Compute
- **Kernels & launches:** added GPU compute kernels: `@kernel(workgroup = [x, y, z])` functions, `global` / `const global` slice address spaces (`[]global T`, `[]const global T`), `@shared` workgroup memory, barriers, atomics, subgroup operations, coordinate intrinsics (`@global_id_x()`, `@local_id_x()`, `@workgroup_id_x()`, ...), and host-side `@gpu_launch(&q, cfg, kernel, args...)`.
- **Backends (no vendor SDK, assembler, or linker):** Vulkan 1.0–1.4 compute SPIR-V (capability-driven, Synchronization2 async, cooperative matrix); native AMD code objects for RDNA 1–4 (`gfx1010`–`gfx1201`), CDNA Wave64 (`gfx908`, `gfx90a`, `gfx942`, `gfx950`), and COv6 generic targets; native NVIDIA SASS for SM 6.0–12.1 (`sm_60`–`sm_121`) with PTX 7.0–8.7 interop; and matrix/Tensor Core paths (WMMA, MFMA, HMMA). Select targets with `--gpu=<targets|auto|off>` (e.g. `--gpu=amd:gfx1101,nvidia:sm_89,vulkan:1.4`); several targets are bundled into one fat binary.
- **GPU middle-end:** added an SSA optimizer, a copy-coalescing register allocator, FIFO wait-count insertion, an AMDGPU scheduler (`--gpu-sched=serial|safe|tuned`), and pre-/post-RA machine-IR verification.
- **Safety & debugging:** out-of-bounds kernel accesses trap with exit `134` (`--gpu-trap=fast|strict|off`); `--gpu-watchdog=N` aborts runaway kernel loops; added `--gpu-emit-only`, `--gpu-emit-dir=<dir>`, and `--debug-gpu=ir,asm,verify,report,no-assume`.
- **Support levels:** `docs/gpu_support_matrix.json` (attestations in `docs/attestations/`) lists `vulkan:1.3`, `vulkan:1.4`, and `amd:gfx1101` as performance-validated (L4) on an AMD Radeon RX 7800 XT, `vulkan:1.0`–`1.2` and `amd:gfx11-generic` as hardware-verified (L3), and the other 27 AMD and all 16 NVIDIA targets as statically verified (L2, not yet run on hardware). Added offline ISA simulators (`tools/sim_amd_hsaco.py`, `tools/sim_nv_cubin.py`, `tools/run_gpu_isa_sim.py`).

### Language & Frontend
- **Const generics:** added generic value parameters of integer or `bool` type (`struct VecN[T, const N: u32]`, `fn sum_n[T, const N: u32](...)`), inferable from array argument lengths at call sites; float arguments and values that do not fit the parameter type are compile errors.

### Optimizer, Codegen & ABI
- **Miscompile fix (M-12):** in 26.3.0.0, a loop that tests its exit at the bottom (`loop { ...; i += 1; if !(i < n) { break } }`) was optimized at `-O2` as if it were `while i < n`, so when the counter started at or past the bound it could silently compute wrong results (or raise a spurious bounds trap in checked modes). Counted-loop transforms now require a proven entry guard. Upgrading is recommended.
- **Constant function-pointer specialization:** a new pass before the memory audit propagates constant function pointers through parameters and turns indirect calls into direct calls when the target's CFI signature hash matches, and the inliners now accept functions containing indirect calls (`--opt-report`: `fnptr-spec prom/clone`). `36_generic_monomorph`: `off` `72.1 → 60.4 ms`, `verified` `115.2 → 70.6 ms`, `provenance` `170.4 → 71.1 ms`.
- **Counted loops & stencils:** local CSE no longer turns a loop counter's self-update (`i = i + 1`) into a copy, which had blocked vectorization, unrolling, and hoisting; bounds checks on `iv + c` and on accesses wider than the stride are hoisted out of counted loops; and loads at constant element offsets from the counter vectorize. `30_slice_stencil_2d`: `off` `10.7 → 3.7 ms`, `fast` `15.4 → 3.8 ms`, `verified` `68.8 → 5.1 ms`, `strict` `69.9 → 20.4 ms` (Clang 23.1 `-O3`: `3.44 ms`).

### Memory Audit & Runtime Verification
- **Soundness fixes:** `-O2` no longer drops the bounds check of a loop that writes through its counter after updating it (`i += 1; a[i] = v`); the auditor's loop matchers (full-init, square-guard, slot-version) reject bottom-tested, post-update, and stale-slot loop shapes, so they can no longer prove such a loop initializes or bounds a whole array; pointer proofs account for `Memcpy`, `Memzero`, and atomic writes and for transitive borrows (V-09); and `mem_copy_bytes` / `mem_move_bytes` copy init state byte-exactly, including clearing destination bytes copied from uninitialized source bytes, with the auditor and optimizer dropping init proofs and cached checks across copies that may clear.
- **Large heap objects under `strict`:** uninitialized reads from non-zeroed heap objects over 256 KiB, previously undetected, are now tracked per byte (sparse radix shadow, sequential-write prefixes, and append tokens), with `strict` run times within 5% of 26.3.0.0.
- **Multithreaded range guards:** range-versioned loops keep their fast path after the first `thread_spawn` instead of falling back to per-access checks: `33_mt_parallel_radix` `verified` `938 → 346 ms`, `strict` `1042 → 414 ms`.
- **Concurrency false positives:** concurrently freeing or reallocating 64 KiB+ blocks no longer false-traps `interior pointer free` or `double-free detected` (records of unmapped ranges are retired before the address range can be reused, and page-map clears are compare-and-clear), and barriers or rwlocks with more than 32 waiters no longer overflow the lock tracker.

### Standard Library
- **`std.gpu` (new):** zero-SDK Vulkan, ROCr (HSA), and CUDA runtimes: `gpu_init`, `gpu_queue`, `gpu_alloc[T]`, `gpu_upload` / `gpu_download`, `gpu_slice` / `gpu_const_slice`, `gpu_sync` / `gpu_wait`, `gpu_device_caps`, `gpu_free`, and `gpu_shutdown`.
- **`std.mem`:** in multithreaded `--memory=fast` programs on Linux/Android, `heap_realloc` grows large blocks by allocate-copy-free instead of in-place `mremap` once threads are running; in `verified` and stricter modes, `heap_free_large` and `arena_unmap` retire runtime tracking records before unmapping.

### Benchmarks & Docs
- Added GPU benchmarks (`benchmarks/gpu/`: SAXPY, SGEMM, WMMA GEMM, reduce + histogram; `benchmarks/run_gpu_benchmarks.py`). On an RX 7800 XT: `vulkan:1.4` SAXPY `805 GB/s`, SGEMM `1.55 TFLOPS`, WMMA GEMM `2.61 TFLOPS`; native `amd:gfx1101` WMMA GEMM `2.24 TFLOPS`.
- The CPU evolution suite was not re-run for this release (README tables still show 26.3.0.0). The workload timings above are `-O2` medians of 26.3.0.0 against this release on a Ryzen 7 7700X.
- Updated `docs/cli_and_memory.md` (copies that clear init bytes, multithreaded range-versioned loops) and `docs/benchmark_methodology.md` (adversary case counts).

## 26.3.0.0 (2026-12-09)

### Language & Frontend
- **Slices, literals, and escapes:** added `[]const T` slices, `[..]` / `[lo..]` / `[..hi]` slice shorthands, local stack array literals (`[e0, e1, ...]`) with contextual element typing, top-level `const` string literals and aliases, and `\xHH` escapes (unknown escapes are now compile errors).
- **Generics:** added call-site generic type argument inference (`swap(&a, &b)`), eager checking of uninstantiated generic templates with placeholder types (also under `--check`), a 64-level instantiation depth limit, and instantiation-chain notes on errors inside generic instances.
- **Modules and scoping (breaking):** imports are no longer transitive—every file must explicitly `import` each module whose names it uses (unimported symbols are a compile error naming the module to add). Local bindings now shadow module-level names in expression and call position.
- **`defer` rules (breaking):** `return e` now evaluates and copies aggregate return values before pending defers run; `return` and outer `break`/`continue` inside a `defer` body are compile errors.
- **Diagnostics & CLI:** added multi-error recovery (one error per failing function body, `--max-errors=N`, default `20`) and `--audit-stats`.

### Optimizer, Codegen & ABI
- **Loop & IR passes:** added outer-iteration loop interleaving (`--interleave=auto|off|2|4`) for latency-bound loop nests, multi-def IR cleanup (dead definitions, loop-entry vector hoisting, back-edge copy coalescing), and `--opt-report` lines for interleaved loops, SLP packs, multi-def cleanup, and x86-64 STLF hazards.
- **Struct copies & x86-64 codegen:** added field-by-field SLF-safe aggregate copies, partial struct-literal zeroing (padding and omitted fields only), split float-pair aggregate loads, and long-NOP loop-header alignment.
- **Aggregate ABIs:** added internal register aggregate passing (up to 64 B in `rdi..r9`/`xmm0..xmm7` between direct-only internal x86-64 Linux/macOS functions), per-eightbyte System V `union` classification, memory passing for unaligned (`@packed`) SysV aggregates, and AArch64 largest-member `union` HFA classification.
- **Compile speed:** added first-byte keyword lookup, lex-time bracket indexing, hash-table generic-instance lookup, single-base-pointer IR/RA passes, and in-place IR body rebuilds.

### Memory Audit & Runtime Verification
- **Wrap-aware proofs & audit budgets:** made auditor integer intervals wrap-aware (`+`, `-`, `*`, `<<`, unary `-`, narrowing casts; narrow unsigned-to-signed index casts keep bounds checks), and added per-function state/work/sweep and 255-allocation-id caps that skip the flow audit soundly with a `mem_audit_budget` note (zero proofs, all runtime checks kept).
- **Soundness fixes:** stack objects whose addresses are stored to memory or merged into unknown pointers are now registered at runtime; tracked+untracked pointer joins drop bounds/init/lifecycle proofs; aggregate returns are checked as reads; unmatched lock/unlock paths withhold `PRF_RES_BALANCED`; address-taken locals reachable by another thread are race-checked; worker-thread analysis follows function pointers and all stores before spawn.

### Standard Library
- **`std.collections`:** `vec_pop` now traps (exit `134`) on an empty `Vec` in checked modes; `vec_push` traps on OOM in all modes; `vec_init`, `ring_init`, and `map_init` leave `cap == 0` on allocation failure.
- **`std.sync`:** `chan_init` now traps on `cap * sizeof(T)` overflow in checked modes before checking `cap > 1073741824`.

### Benchmarks & Docs
- Updated the 7-release (`v26.1.0.1` → `v26.3.0.0`) 24-workload evolution suite, toolchain suite, chart (`assets/benchmark_26_3_0_0_evolution.png`), and docs (`README.md`, `docs/`, `AGENTS.md`, `CONTRIBUTING.md`): default `-O2 --memory=fast` improved `0.80x → 0.77x` Clang 23.1 `-O3` (`3.56x` vs `v26.1.0.1`, all 6 domains `< 1.00x`), `off` `0.81x → 0.78x`, `verified` `0.99x → 0.95x`, `strict` `1.03x → 1.00x`, and `provenance` `1.06x → 1.03x` (`19_chacha20_stream` `-42.6%` to `44.35 ms`, `11_ecs_pool` `-19.6%` to `24.26 ms`), with self-host throughput up to `113.0K LOC/s` (`823.1 ms` across 95 active compiler files / `93.0K` LOC; `308.7K LOC/s` `--check`) and lower mean compile times in every tier.

## 26.2.1.3 (2026-12-07)

### Compiler Optimizations & Code Generation
- **IR & backend primitives (`compiler/ir/`, `compiler/frontend/`, `compiler/x64/`, `compiler/arm64/`, `compiler/mem_rt/`):** added `u8x16.min` (`IROp.VMinU8`, baseline SSE2 `pminub` / ARMv8.0-A NEON `umin.16b`), `IROp.VRolI` vector rotates, `VInsert(lane=2)` high-half packing (`unpckhpd` / ARMv8.0-A `trn2.2d`), and checked `@rep_movsb`/`@rep_stosb` intrinsics (`AsmOp.RepMovsb`/`AsmOp.RepStosb`, rejecting `*const` destinations and emitting guarded `NullTrap`, `BoundsTrap`, and `MemCheckRange` checks under runtime memory verification).
- **Optimizer passes (`compiler/opt/`):**
  - Added 4-way scalar unroll-and-jam (`opt_unroll_jam_scalar_once` in `loop_unroll.fsc`) with parameter-slot protection, pre-write read validation, and IV-escape guards.
  - Extended `f64x2` SLP (`slp_f64x2.fsc`) with multi-use root-store vectorization, `VExtract` leaf reuse, RAW disjointness verification for sunk stores, and `VInsert(VExtract, VExtract)` → `unpcklpd`/`unpckhpd`/`Mov` folding (`opt_slp_fold_extract_insert_fn`).
  - Added loop-site-only single-caller inlining (`inline.fsc`) with fixpoint readonly-aggregate verification and cloned aggregate-parameter `Memcpy` for mutable value arguments.
  - Added Kind-11 LICM base-offset reassociation (`licm.fsc`, emitted cleanly post-`gpass` so `opt_aff_clone0` never reads mutated IR), unmodified-parameter and fault-free proof hoisting, and guarded `opt_spatial_check_hoist_once` (`range_spec.fsc`) against hoisting `FetchBounds` into self-recursive TRE prologues.
  - Extended `sroa_mem2reg.fsc` with padded-struct `Memcpy` disqualification fixpoint, `cfg_cleanup.fsc` with O(N) orphan-label-gated CFG reachability and `IROp.Switch` label ref counting, and `ifconv_switch.fsc`/`scalar_simp.fsc` with tighter folding.
- **Register allocation & x86-64 codegen (`compiler/ra/`, `compiler/x64/`):** added Form-C switch-leaf shrink-wrapping (`ra/efast.fsc`, `x64/codegen_fn.fsc`), same-BB disjoint spilled `Load(base, imm)` rematerialization (`ra/allocator.fsc`) with adjacent `VInsert` `movups` fusion, commutative `ax < 0 && bx >= 0` spill-fold operand swap, adjacent-instruction XMM0 spill caching, `u8` `cmpb` load folding, and 32-bit `BypassSlowDivision`.
- **Compile-time & auditor throughput (`compiler/core/mem_io.fsc`, `compiler/audit/`, `compiler/mem_rt/`):** widened `mem_zero`, `mem_copy`, `ma_fill_i64`, and `ma_fill_u64` to 64B/iter baseline `u8x16` SIMD loops, converted `audit_summarize_one`'s 22-way vreg init loop to sequential fills, accelerated DAG audit flow and live-only `mem_rt` prescans (with `mem_rt_prepare_leafns` ordered before the `addr_taken` scan).

### Standard Library
- **`std.sync` (`std/sync.fsc`):** replaced `Channel[T]` with a cache-line-0 adaptive spin-mutex ring with single-flight futex wakeups, `cap > 1073741824` overflow checks, and coalesced lock-held control reads for fast `strict`/`verified`/`provenance`/`tsan` checking.
- **`std.mem` (`std/mem.fsc`):** accelerated `str_len` with 64B/iter `u8x16.min` SIMD scanning and added CPUID-gated ERMS `@rep_movsb`/`@rep_stosb` bulk copy/set paths with Zen 4KB-alias guards and `--memory=fast` null guards.

### Documentation & Benchmarks
- Documented FicshScript's memory-verified philosophy and `--memory=verified` tier across `README.md`, `AGENTS.md`, `CONTRIBUTING.md`, and `docs/`.
- Updated the unified 6-release (`v26.1.0.1` → `v26.2.1.3`) 24-workload evolution suite, extended toolchain suite, and chart (`assets/benchmark_26_2_1_3_evolution.png`): default `-O2 --memory=fast` improved from `0.90x` to `0.80x` Clang 23.1 `-O3` (`3.45x` faster than `v26.1.0.1`, with all 6 domains below `1.00x`: `Numeric 0.94x`, `Int 0.97x`, `Data Structs 0.72x`, `Strings 0.96x`, `Alloc 0.81x`, `MT & Net 0.51x`), `--memory=off` to `0.81x`, `--memory=verified` at `0.99x`, `--memory=strict` at `1.03x`, `--memory=provenance` at `1.06x`, and `--memory=tsan` on `18_mt_channel_pipeline` to `49.5 ms` (`32.3x` faster than Clang TSan).

## 26.2.1.2 (2026-12-07)

### Static Memory Audit Fixes
- **Fixed helper-returned arena (region) block tracking (`compiler/audit/summaries.fsc`, `fn_prep.fsc`, `fn_mem_calls.fsc`, `fn_exit.fsc`):** propagated `ret_region` and intersected `ret_dom` across helper chains (ignoring unreachable trailing `Ret(-1, TID_VOID)` instructions), marked region allocations loaded from struct fields with `"region"` domain, and skipped region-domain blocks in return and loop-overwrite leak checks while still catching leaked heap-allocated helper returns.
- **Fixed constructor/owner inner-block escape, 2-hop close helpers, and C-style `realloc(p, 0)` summaries (`compiler/audit/summaries.fsc`, `fn_mem_calls.fsc`):** tracked per-allocation escape masks (`alloc_esc_mask`) in interprocedural summaries so allocations registered into external/container/GC lists are not flagged as fresh caller-owned allocations; tracked 2-hop back-pointer close chains (e.g. `g = L.l_G; mt = g.mainthread; free(g); free(mt)`) so state close helpers infer `MA_PEFF_MUST_FREE`; and tracked size-parameter `realloc(p, 0)` free paths (`g_ma_sum_realloc_szp`).
- **Fixed objects kept in dynamically indexed local pointer arrays (`compiler/audit/state.fsc`, `fn_flow.fsc`, `fn_mem_calls.fsc`):** pre-scanned local `[N]*T` arrays for dynamic (non-constant) indexing (`g_ma_s_dyn_arr`) so storing allocations into them escapes cleanly without false loop-overwrite or exit leaks, while constant-slot overwrites without freeing remain caught as leaks.
- **Fixed heap pointers in structs pushed by value with snapshot guards (`compiler/audit/state.fsc`, `domain.fsc`, `fn_flow.fsc`, `fn_mem_calls.fsc`, `fn_exit.fsc`, `summaries.fsc`):** tracked unchanged field-length snapshots (`let before = base.field`) across mutation-free paths to redirect `if base.field == before` guards to the equal branch; distinguished by-value aggregate conditional field frees (escaping on the non-freed branch) from unconditional frees (still caught as double-free/UAF); and updated aliasing slots/fields on `MA_FEFF_FREE`.
- **Fixed idempotent free-and-null helpers (`compiler/audit/state.fsc`, `summaries.fsc`, `fn_prep.fsc`, `fn_mem_calls.fsc`, `fn_exit.fsc`):** introduced `MA_FEFF_FREE_NULL` with branch-sensitive conditional-free edge refinement (`g_ma_hf_cfree_*`) and `MA_NULL_YES` tracking so idempotent free-and-null helpers called on failure and again by callers no longer report false `"definite double-free of container"`, while preserving non-nulling double-free, post-free container UAF, lazy-init vs constructor `void` field-effect inference, and struct replacement (`Memcpy`/`mem_move_bytes`) handling.
- **Fixed false stack bounds and FFI buffer bounds verdicts (`compiler/audit/fn_prep.fsc`, `fn_flow.fsc`, `domain.fsc`):** always initialized `g_ma_vreg_off_lo/off_hi/rlo/rhi` and `ConstI` ranges regardless of `track_ranges`, included `has_contracts` in `track_ranges`, guarded `BoundsTrap`, stack OOB, heap OOB, and FFI bounds checks against inverted/empty intervals (`lo <= hi`), and suppressed definite FFI bounds errors on unknown-size parameter pointers.

### Runtime Memory Verification & Compiler Fixes
- **Fixed reused fd numbers tripping the runtime resource tracker (Bug 7, `compiler/mem_rt/state.fsc`, `hooks.fsc`, `src_common.fsc`, `instrument_prep.fsc`, `instrument_ir.fsc`):** added `__ficsh_rt_res_inval_closed()` (with an O(1) `__ficsh_rt_res_closed_cnt == 0` fast path) emitted after untracked `@syscall`, opaque `CallExtern`, and indirect calls when the program tracks resources, dropping closed OS-reusable tombstones (`st == 2`, excluding `"region"` and `"thread"`) so fds reused by raw `@syscall` (`memfd_create`, `socketpair`, etc.) or C FFI no longer false-trap in `__ficsh_rt_res_use`, while preserving `--memory=fast`, `--memory=strict`, and `--memory=full` traps on genuine use-after-close.
- **Fixed `-O2` false leak reports in strict, provenance, and verified modes (Bug 8, `compiler/audit/fn_exit.fsc`):** restricted `PRF_LOCAL_LIFECYCLE` stamping/deferral to symmetrically elidable direct `@alloc`/`@free` pairs (`heap_alloc` + `heap_free`, or matching custom non-zero allocator domains), preventing an inlined `heap_free` from lowering to `heap_free_unguarded` when its allocation was registered through a tracked helper or `heap_alloc_zeroed`.
- **Fixed `--no-mem-audit` out-of-bounds reads on `g_ma_sum_*` arrays (Bug 9, `compiler/audit/closed_arena.fsc`, `helpers.fsc`, `compiler/mem_rt/instrument_prep.fsc`, `hooks.fsc`):** sized `g_ma_sum_*` to `g_func_cnt + 16` before instrumentation (including after thunk synthesis) even when `--no-mem-audit` skips the static audit, and guarded `ma_call_domain`, `audit_eff_call_role`, and `mem_rt_tag_ovf_feeds` with `g_mem_audit != 0 && idx < g_ma_sum_cap`.

### Tests
- Added positive (across `-O0`/`-O2`, `fast`/`strict`, `--mem-warnings-as-errors`) and negative regression tests for Bugs 1–6 to `tests/test_mem_audit.sh`, and runtime regression tests for Bug 7 (reused fd via `memfd_create` + `socketpair` with `__ficsh_rt_res_use` symbol verification), Bug 8 (`-O2` in `strict`/`provenance`/`verified` plus real leak negative tests), and Bug 9 (>512 functions with `--no-mem-audit -O2 --memory=strict`, also verified with a `--memory=strict`-built `ficshc`) to `tests/test_mem_rt.sh`.

## 26.2.1.1 (2026-12-07)

### Static Memory Audit & Concurrency Fixes
- **Fixed inferred allocator sizing (`compiler/audit/summaries.fsc`, `helpers.fsc`, `fn_mem_calls.fsc`, `compiler/mem_rt/hooks.fsc`):** stopped treating caller argument 0/1 as the byte size of helpers inferred to return fresh allocations or reallocations (which caused false `mem_oob` and `mem_ffi` errors). Interprocedural summaries now track returned allocation size as a constant (`sizeof(T)`), an affine parameter expression (`param * scale + add`), or unknown (no compile-time bounds verdict), composing transitively through multi-level wrappers.
- **Fixed CFG-sensitive parameter free summaries (`compiler/audit/summaries.fsc`):** replaced the flat branch-flag check with a path-sensitive CFG parameter-effect solver (`ma_peff_cfg`) that infers `MUST_FREE` whenever every reachable return path frees the parameter (including after branches and through null-guarded free wrappers), eliminating false `mem_leak` findings at ownership hand-offs while preserving mutual-recursion SCC soundness.
- **Fixed return-conditional parameter free summaries (`compiler/audit/summaries.fsc`, `fn_prep.fsc`, `fn_mem_calls.fsc`, `fn_exit.fsc`):** helpers that free an argument only on a `false`/`0` (or non-zero) return value now record their condition (`g_ma_sum_peff_when`) and refine caller branch edges (freed on the error edge, live on the continuing edge), eliminating false `mem_uaf`, `mem_double_free`, and `mem_leak` diagnostics after checking the return value.
- **Fixed realloc-wrapper failure-path tracking (`compiler/audit/summaries.fsc`, `helpers.fsc`, `fn_mem_calls.fsc`):** inferred `heap_realloc` wrappers are now summarized as `MA_PEFF_REALLOC` (consuming the old pointer only when the return value is non-null) so freeing the old block on `null` no longer triggers a false `mem_double_free`, while freeing the old block after a successful realloc is still caught.
- **Fixed per-path CFG locksets in concurrency race detection (`compiler/audit/concurrency_detect.fsc`):** replaced the flat linear `held_lck_h` stack with a per-block MUST-held lock bitmask CFG fixpoint (`ma_conc_compute_blk_locks`, using intersection at merges and `try_lock` branch refinement), so early `mutex_unlock` + `return` paths inside loops/branches no longer clear the held lock on continuing paths and cause false `mem_race` errors.

### Optimizer Bug Fixes
- **Fixed `-O2 --memory=strict` / `--memory=provenance` compiler SIGSEGV (`compiler/opt/range_version.fsc`):** guarded `g_lp_def[a_iv]` in `opt_spec_range_version_once` with `pat_a_ok` so a failed Pattern A match no longer reads `g_lp_def[-1]`, and added defensive non-negative index guards in `opt_spec_range_version_once`. Verified the full compiler self-hosted with `--memory=strict` across the regression, fuzz, adversarial, and stress suites.

### Standard Library
- **Added `chan_len[T](ch: *Channel[T]) -> i64` to `std.sync`:** returns the buffered item count (masking `CHAN_CLOSED_BIT`, clamped to `[0, ch.cap]`; exact when quiescent, approximate under concurrency). Documented in `docs/stdlib.md` and `docs/agent_guide.md`.

### Tests
- Added positive (across `-O0`/`-O2` and `fast`/`strict` with `--mem-warnings-as-errors`) and negative regression tests for all five static-audit fixes to `tests/test_mem_audit.sh`, added `tests/test_opt_range_version_pat_a_fail.fsc` (strict + provenance at `-O2`) to `tests/run_all.sh`, and added `chan_len[T]` coverage to `tests/test_std_full.fsc` and `tests/test_std_sync_try_edges.fsc`.

## 26.2.1.0 (2026-12-06)

### Compiler Architecture
- **Modularized self-hosted compiler (`compiler/ficshc.fsc`):** split 25 monolithic `compiler/*.fsc` files into 93 focused files across 13 subsystem directories (`core`, `host`, `lex`, `ir`, `frontend`, `audit`, `mem_rt`, `opt`, `ra`, `x64`, `arm64`, `emit`, `driver`) with single-entry `when`-selected OS/CPU host shims, scratch-buffer arena file reads, and module/type lookup fast paths—cutting self-hosting compile time (`-O2 --memory=fast`, 89 active files, 77.6K LOC) to `701.5 ms` (`110.6K LOC/s`, `238.5 ms` / `325.3K LOC/s` for `--check`).

### Optimizer, Codegen & Register Allocation
- **IR optimizer (`compiler/opt/`):** added Phase 1.5 and Phase 2 cost-aware inliners, scalar replacement of aggregates (SROA), dominator-tree GVN, self tail-recursion elimination, unroll-and-jam, 4-lane SLP vectorization, `SpatialCheck` hoisting, proof-flag preservation across passes, call-graph dead code elimination (CG-DCE), and faster DCE/LICM.
- **Backends & register allocator (`compiler/x64/`, `compiler/arm64/`, `compiler/ra/`):** added x86-64/AArch64 SIMD and `SpatialCheck`/`FetchBounds` lowering, Tier-2 inline checks, 1-LEA jump tables, `SAN_PROVENANCE` enforcement, register-allocator fast paths with multi-arch parity, and emitter patching.

### Static Auditing & Runtime Memory Verification
- **New `--memory=verified` tier & composable sanitizers:** added `--memory=verified` (full spatial+temporal safety without quarantine/uninit/CFI overhead), `--sanitize=*`, and `--mem-report=*`.
- **Static proofs (`compiler/audit/`):** added sparse Pentagon range proofs, ownership/arena/unique-free proofs, concurrency SCC analysis for TSan elision, and closed-world CFI.
- **Demand runtime synthesis (`compiler/mem_rt/`):** synthesized only reachable runtime helpers, added PageMap/TSan/realloc fast paths, and unbounded provenance tracking—reducing `strict` grand geomean from `1.78x` to `1.02x` Clang `-O3` (`38.4 MB` peak RSS), `provenance` from `1.87x` to `1.04x`, `verified` to `0.99x`, and cold startup hello-world binaries to `4.0–11.0 KB` (`110–123 µs`).

### Standard Library
- **`std.mem`:** replaced legacy slab allocator with a PageMap slab allocator, OS-TLS `ThreadHeap` with owner-only reclamation (8-core allocator scaling up to `836.6 Mops/s`, `7.64x` / `95%` eff in `--memory=off`), proof-guided fast paths, and composable sanitize guards.
- **`std.collections`:** added SIMD SwissTable `MapI64`, generational `Pool` improvements, and outlined container growth.
- **`std.sync`:** added 8-byte `Mutex`/`RWLock` and Vyukov bounded MPMC `Channel`.

### Tests & Benchmarks
- Added unified parallel test runner, binary/pass auditors, C11 differential and profile-guided EMI fuzzers, `ficshc_strict`/JSON/compiler-bomb fuzzers, optimizer red-team & verifier-bypass suites, 26.2 language torture, RA stress, C-ABI interop, ULP math, concurrency/stdlib/toolchain matrix suites, QEMU ARM64, and expanded CI.
- Updated unified 5-release (`v26.1.0.1` → `v26.2.1.0`) 24-workload evolution, toolchain, and MT scaling benchmarks: default `-O2 --memory=fast` reached `0.90x` Clang 23.1 `-O3` (`3.05x` faster than `v26.1.0.1`).

## 26.2.0.2 (2026-12-05)

### Runtime Bug Fixes
- **Fixed `--memory=strict` (and `provenance`/`full`) record-table wraparound past 262,144 tracked allocations (`compiler/mem_rt.fsc`):**
  - Replaced the fixed 64-chunk (`[64]*__FicshRtEnt`) table and wrapping `rec_cnt % rec_cap` allocator with a write-once immutable two-level record directory (`[1024]**__FicshRtEnt` × `[512]*__FicshRtEnt` × `4096` = `2^31` records), preserving lock-free seqlock safety in `__ficsh_rt_ht_check_lf` while keeping `__FicshRtEnt` at 64 bytes.
  - Added Knuth Algorithm R backward-shift hash-table deletion (`__ficsh_rt_ht_del` / `__ficsh_rt_ht_del_slot`) under `__ficsh_rt_lock` and `ht_wbegin`/`ht_wend`, eliminating tombstones and enforcing a strict bijection so two pointers can never alias one tracking record.
  - Added an O(1) intrusive `st == 0` free list (chained via `r.line`) fed by bulk `__ficsh_rt_forget_range` unmaps (which immediately delete hash entries and compact `__ficsh_rt_lrg` in one pass) and by FIFO eviction from a bounded 1,024-entry `st == 3` retired queue (`__ficsh_rt_ret_q`, with O(1) slot cancellation on exact-address revival) used for single heap/mmap unmaps to preserve `"double-free detected (previously freed at line N)"` diagnostics and `__ficsh_rt_on_realloc` init-bitmap transfer.
  - Added OOM dead-record scavenging (`__ficsh_rt_rec_alloc_oom`) preferring retired (`st == 3`) then freed (`st == 2`) records after deleting their hash entries, while never aliasing a live (`st == 1`) record.
  - Eliminated duplicate hash-table probes in `__ficsh_rt_region_alloc` and `__ficsh_rt_on_realloc`, fixed duplicate `__ficsh_rt_lrg` insertion on recycled records, and switched `__ficsh_rt_region_reset` to scan compact `__ficsh_rt_lrg`.

### Tests
- Added `tests/test_strict_record_table.fsc` and `tests/test_strict_record_table.sh` (97 checks wired into `tests/run_all.sh` step 7e) covering the 300,000-`arena_push` repro, live heap records across growth and recycling, exact VA address reuse (both in `ret_q` and post-eviction), 1,000,000 `arena_push` calls across 4 arenas (sequential and simultaneous), multithreaded >262,144-record stress, and leak / double-free / domain-mismatch / use-after-free detection below and above 262,144 records.

## 26.2.0.1 (2026-12-05)

### Compiler Bug Fixes
- **Fixed `-O2`/`-O3`/`-Os` switch-table miscompile (`opt_switch_tables_fn`):** stopped chain lowering from bypassing unrelated `IROp.ConstI` instructions sitting between chain blocks (such as `var g = 7` at the top of an `else` block or a constant call argument ahead of an inlined switch chain) or between `Sub` and `UGt`/`ULe` on range arms. Only the matched test's own single-use case/range-low constants may occupy the bypassed region.
- **Fixed `-O2`/`-O3`/`-Os` constant-edge jump-threading miscompile (`opt_cfg_cleanup_fn`, section 2c):** stopped jump threading from redirecting `Jmp L_join` past unrelated `IROp.ConstI` stores between `L_join` and its branch (such as initializing a local ahead of an inlined `null` check) or past an overwrite of the tested vreg. Also maintained `g_opt_use_cnt` across `LNot`-branch inversion in step 0.
- **Fixed audited `ConstI`-skipping miscompiles in `opt_range_cmp_fn`, `opt_bitmask_or_fn`, and `opt_autovec_reduce_once`:**
  - `opt_range_cmp_fn` and `opt_bitmask_or_fn` now require every skipped `ConstI` to be unused or the matched compare's own single-use constant, and no longer hoist conditional `ConstI` stores above the combined branch.
  - `opt_autovec_reduce_once` now rejects reduction loops containing any `ConstI` in the loop body other than unused constants or the single-use `1` feeding `iv += 1`, preventing loop-body constant assignments from being dropped when the scalar remainder runs zero times.
- **Optimization reporting:** added `switch-tbl / cfg-thr` counts to `--opt-report`.

### Standard Library
- **Added overlap-safe `mem_move_bytes(dst, src, len)` to `std.mem`:** handles `dst < src`, `dst > src`, self-copy, and disjoint ranges with a fast SIMD/chunked path, registered with runtime memory verification (`@writes(len)` / `@reads(len)`) without slowing down `mem_copy_bytes`.
- **Documented `mem_copy_bytes` non-overlapping precondition** in `docs/stdlib.md` and `docs/agent_guide.md`.

### Tests
- Added regression suites covering all fixed optimizer passes (including call-argument and range-arm switch-table variants) and exhaustive `mem_move_bytes` overlap cases across `-O0`, `-O1`, `-O2`, `-O3`, `-Os`, and `-Oz` in both `--memory=fast` and `--memory=strict`.
