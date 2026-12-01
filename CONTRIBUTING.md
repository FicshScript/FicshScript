# Contributing to FicshScript

Thank you for your interest in contributing to FicshScript. Before opening a pull request, please review the licensing terms and technical invariants below so there are no surprises.

## 1. License and Contributor License Agreement (CLA)

FicshScript is licensed under the **[FicshScript Public License, Version 1.0 (FSPL-1.0)](LICENSE.md)**.

By submitting a pull request, patch, or commit to the official FicshScript project, you agree to the **[FicshScript Contributor License Agreement (CLA.md)](CLA.md)**, which supplements and affirms **Sections 3.5 and 3.6 of FSPL-1.0**:

- **You keep copyright** in your contributions (this is a license grant, not a copyright assignment).
- **Public FSPL-1.0 license:** Your contribution is licensed to everyone under FSPL-1.0 (including the Section 5.2 Runtime Component exception for compiled applications and Section 6.3 patent non-assertion for Independent Implementations).
- **License Steward relicensing grant:** In accordance with FSPL-1.0 Section 3.6, upstream submissions grant the License Steward (Gavin, or a designated written successor) a perpetual, irrevocable, sublicensable license to relicense the contribution under future FSPL versions, other open-source licenses, or commercial/proprietary licenses. Already-distributed copies remain publicly available under FSPL-1.0.
- **Employer / third-party authorization:** Only submit code you have the legal right to contribute under [CLA.md](CLA.md). If your contribution includes third-party code under a separate license, clearly identify it and its license in your pull request.
- **Independent forks & implementations:** You do **not** need to agree to the CLA to fork FicshScript and distribute your own modifications independently under FSPL-1.0, nor to write an independent implementation of the language specification ([docs/spec.md](docs/spec.md)).

### Required Sign-Off on Every Commit

Sign off every commit with `git commit -s` to add a `Signed-off-by` trailer certifying your acceptance of [CLA.md](CLA.md):

```bash
git commit -s -m "Your concise commit message"
```

This appends:

```text
Signed-off-by: Your Name <you@example.com>
```

You must also confirm the CLA checkboxes in the pull request template (`.github/PULL_REQUEST_TEMPLATE.md`).

## 2. Non-Negotiable Technical Invariants

Every pull request targeting `main` must preserve FicshScript's core engineering invariants:

1. **Hex-Zero Bootstrap Purity**: Zero external C/C++/Rust/LLVM/Python compilers, assemblers, or linkers anywhere in `./bootstrap.sh`. `build/hex0` must self-reproduce bit-for-bit, and `compiler/*.fs` must still compile cleanly under the Rung 3 seed compiler (`build/fs1`).
2. **Bit-for-Bit Self-Hosting Fixpoint**: `stage2` and `stage3` (`ficshc_s2` and `ficshc_s3`) must be SHA-256 identical in both `--memory=fast` and `--memory=off`.
3. **2008+ Baseline x86-64 ISA Purity**: `--cpu=baseline` (the default) and the compiler host binary must emit zero post-SSE3 instructions (no SSE4.1/4.2, POPCNT, BMI, AVX, AVX2, or FMA). Higher ISA tiers must be gated cleanly behind `--cpu=x86-64-v2`, `--cpu=x86-64-v3`, or `--cpu=native`.
4. **Memory Verification Defaults**: Static CFG memory auditing and `--memory=fast` remain default-on even at `-O2`/`-O3`, orthogonal to `-O*` and `--cpu=*`, with `--memory=strict`, `--memory=provenance`, and `--memory=off` all passing.
5. **Explicit C-Like Systems & Concurrency Model**: Preserve unrestricted raw pointers, manual memory management, and explicit OS-thread concurrency — no mandatory garbage collector, borrow checker, async runtime, or hidden background threads.
6. **Cross-Platform Linux ELF64 & Win64 PE32+ Support**: Changes to the compiler, allocator, runtime, or standard library must preserve both Linux x86-64 ELF64 and Windows x86-64 PE32+ targets.

## 3. Running Verification Locally

Before submitting a pull request, run the full 10-step clean-room suite:

```bash
./tests/run_all.sh
```

If you changed compiler codegen, the allocator, `std/`, or multithreading, also build the Win64 PE32+ bundle (and verify under Wine if installed):

```bash
./tests/build_win64_suite.sh build/win64_ci
```

GitHub Actions (`.github/workflows/ci.yml`) automatically runs the full Linux clean-room suite, builds the 24-binary Win64 bundle, and executes it natively on `windows-latest`.

## 4. License Headers on New Source Files

Include the FSPL-1.0 notice at the top of every new source file (replace `<Copyright Holder>` with your name or organization):

```text
// Copyright (c) 2026 <Copyright Holder>
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
```

For new runtime or standard library files (`std/` or compiler runtime support routines incorporated into compiled programs), also append:

```text
//
// This file is a Runtime Component under Section 5.2 of the License.
```
