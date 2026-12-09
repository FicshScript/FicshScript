# Contributing to FicshScript

Before opening a pull request, read through the licensing rules and technical requirements below.

## 1. License and Contributor License Agreement

FicshScript is licensed under the [FicshScript Public License, Version 1.0 (FSPL-1.0)](LICENSE.md).

By submitting a pull request, patch, or commit to the official FicshScript repository, you agree to the [FicshScript Contributor License Agreement](CLA.md), which supplements and affirms Sections 3.5 and 3.6 of FSPL-1.0:

- You keep copyright in your contributions. This is a license grant, not a copyright assignment.
- Your contribution is licensed to everyone under FSPL-1.0, including the Section 5.2 Runtime Component exception for compiled programs and Section 6.3 patent non-assertion for independent implementations.
- Under FSPL-1.0 Section 3.6, upstream contributions grant the License Steward (Gavin, or a designated written successor) a perpetual, irrevocable, sublicensable license to relicense the contribution under future FSPL versions, other open-source licenses, or proprietary licenses. Copies already distributed remain publicly available under FSPL-1.0.
- Only submit code you have the legal right to contribute under [CLA.md](CLA.md). If your change includes third-party code under a separate license, identify it clearly in the pull request.
- You do not need to accept the CLA to fork FicshScript under FSPL-1.0 or to write an independent implementation of the language specification ([docs/spec.md](docs/spec.md)).

### Commit Sign-Off

Sign off every commit with `git commit -s` to add a `Signed-off-by` trailer affirming [CLA.md](CLA.md):

```bash
git commit -s -m "Fix register coalescing in compiler/x64"
```

This adds:

```text
Signed-off-by: Your Name <you@example.com>
```

Also check the CLA confirmation boxes in `.github/PULL_REQUEST_TEMPLATE.md`.

## 2. Technical Requirements

Pull requests targeting `main` must preserve these properties:

1. No external toolchain dependencies. The compiler build cannot depend on GCC, Clang, Rust, LLVM, Python, or an external assembler or linker. `26.1.0.0` (tag `v26.1.0.0`) is the final from-scratch hex-bootstrapped release; subsequent releases build from `PREV_RELEASE` via `./build.sh`.
2. Bit-for-bit self-hosting fixpoint. `stage2` and `stage3` (`ficshc_s2` and `ficshc_s3`) must match SHA-256 byte for byte in both `--memory=fast` and `--memory=off`.
3. Baseline ISA discipline. `--cpu=baseline` and the compiler host binary must emit only SSE/SSE2/SSE3 on x86-64 (no SSE4.1/4.2, POPCNT, BMI, AVX, AVX2, or FMA) and strict ARMv8.0-A on AArch64 (no LSE, no `x18`, Cortex-A53 errata 843419 and 835769 safe). Newer ISA features belong behind explicit `--cpu=*` profiles.
4. Memory verification stays default-on. The static CFG auditor and `--memory=fast` remain enabled by default across all `-O*` levels, and `--memory=verified`, `--memory=strict`, `--memory=provenance`, `--memory=tsan`, `--memory=full`, and `--memory=off` must all continue to pass.
5. Explicit systems and concurrency model. Keep raw pointers, manual allocation, and OS-thread concurrency explicit, without introducing a mandatory GC, borrow checker, async runtime, or hidden background threads.
6. Multi-platform compatibility. Changes to the compiler, runtime, allocator, or `std/` must keep Linux (`x86_64`, `aarch64`), Windows (`x86_64`), macOS (`aarch64`, `x86_64`), and Android (`aarch64`) working.

## 3. Local Verification

Run the regression, red-team PR, and boundary suites before opening a PR:

```bash
./tests/run_all.sh
./tests/run_tests.sh --tier=pr
./tests/test_mem_boundaries.sh
```

To rebuild from the pinned previous release:

```bash
./build.sh --fetch
# Or with an existing local compiler binary:
./build.sh /path/to/ficshc
```

If you changed codegen, emitters, the allocator, `std/`, or multithreading, also build the Windows and macOS CI bundles:

```bash
./tests/build_win64_suite.sh build/win64_ci
./tests/build_macos_suite.sh build/macos_ci
```

GitHub Actions (`.github/workflows/ci.yml`) runs the Linux regression and cross-target audit suite, builds both bundles, and executes them natively on `windows-latest` and `macos-latest` (Apple Silicon).

## 4. License Headers on New Files

Put the FSPL-1.0 notice at the top of every new source file, replacing `<Copyright Holder>` with your name or organization:

```text
// Copyright (c) 2026 <Copyright Holder>
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
```

For files in `std/` or runtime support code compiled into user binaries, also append:

```text
//
// This file is a Runtime Component under Section 5.2 of the License.
```
