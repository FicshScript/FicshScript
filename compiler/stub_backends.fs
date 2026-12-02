// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// FicshScript Compiler (ficshc) — Stage-1 Bootstrap Backend Stubs
// =============================================================================
// Linked ONLY during Stage-1 (fs1 -> ficshc_s1) bootstrap so new AArch64 and
// Mach-O modules do not need to obey stage1/fs1's Core subset / 6-param cap.
// Stage-2 and Stage-3 self-hosted builds link the full native modules instead!
// =============================================================================

fn codegen_program_arm64() {
    die_msg("aarch64 backend is not linked in this compiler build")
}

fn emit_macho64(out_path: *u8) {
    die_msg("Mach-O 64-bit emitter is not linked in this compiler build")
}
