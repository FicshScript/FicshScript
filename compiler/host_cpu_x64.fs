// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// FicshScript Compiler (ficshc) — Host x86-64 Native CPU Capability Detection
// =============================================================================

fn host_arch() -> i64 {
    return ARCH_X86_64
}

// Detect actual host x86-64 CPU + OS-enabled XSAVE capabilities via CPUID + XGETBV
fn host_detect_cpu_native() -> u64 {
    var regs: [4]u32
    var feats: u64 = 0 as u64

    __cpuid(0, 0, &regs[0])
    let max_std = regs[0] as u64

    var os_ymm_ok: bool = false
    if max_std >= 1 {
        __cpuid(1, 0, &regs[0])
        let ecx = regs[2] as u64
        let edx = regs[3] as u64

        if (edx & (1 << 25)) != 0 { feats = feats | (CPU_FEAT_SSE as u64) }
        if (edx & (1 << 26)) != 0 { feats = feats | (CPU_FEAT_SSE2 as u64) }
        if (ecx & (1 << 0))  != 0 { feats = feats | (CPU_FEAT_SSE3 as u64) }
        if (ecx & (1 << 9))  != 0 { feats = feats | (CPU_FEAT_SSSE3 as u64) }
        if (ecx & (1 << 13)) != 0 { feats = feats | (CPU_FEAT_CMPXCHG16B as u64) }
        if (ecx & (1 << 19)) != 0 { feats = feats | (CPU_FEAT_SSE4_1 as u64) }
        if (ecx & (1 << 20)) != 0 { feats = feats | (CPU_FEAT_SSE4_2 as u64) }
        if (ecx & (1 << 22)) != 0 { feats = feats | (CPU_FEAT_MOVBE as u64) }
        if (ecx & (1 << 23)) != 0 { feats = feats | (CPU_FEAT_POPCNT as u64) }

        // Only enable AVX/FMA/F16C/AVX2 if BOTH OSXSAVE (ECX bit 27) AND XCR0[2:1] == 0b11!
        if (ecx & (1 << 27)) != 0 {
            let xcr0 = __xgetbv(0)
            if (xcr0 & (6 as u64)) == (6 as u64) {
                os_ymm_ok = true
            }
        }
        if os_ymm_ok {
            if (ecx & (1 << 28)) != 0 { feats = feats | (CPU_FEAT_AVX as u64) }
            if (ecx & (1 << 12)) != 0 { feats = feats | (CPU_FEAT_FMA as u64) }
            if (ecx & (1 << 29)) != 0 { feats = feats | (CPU_FEAT_F16C as u64) }
        }
    }

    if max_std >= 7 {
        __cpuid(7, 0, &regs[0])
        let ebx = regs[1] as u64
        if (ebx & (1 << 3)) != 0 { feats = feats | (CPU_FEAT_BMI1 as u64) }
        if (ebx & (1 << 8)) != 0 { feats = feats | (CPU_FEAT_BMI2 as u64) }
        if os_ymm_ok && (ebx & (1 << 5)) != 0 {
            feats = feats | (CPU_FEAT_AVX2 as u64)
        }
    }

    __cpuid(0x80000000, 0, &regs[0])
    let max_ext = regs[0] as u64
    if max_ext >= (0x80000001 as u64) {
        __cpuid(0x80000001, 0, &regs[0])
        let eecx = regs[2] as u64
        if (eecx & (1 << 0)) != 0 { feats = feats | (CPU_FEAT_LAHF_SAHF as u64) }
        if (eecx & (1 << 5)) != 0 { feats = feats | (CPU_FEAT_LZCNT as u64) }
    }
    return feats
}
