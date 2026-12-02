// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// FicshScript Compiler (ficshc) — AArch64 Host CPU Feature Detection
// =============================================================================
// Detects ARMv8.1-A LSE atomics for `--cpu=native` on AArch64 hosts:
//   - macOS Apple Silicon: sysctlbyname("hw.optional.arm.FEAT_LSE")
//   - Linux AArch64:       /proc/self/auxv AT_HWCAP (16) bit 8 (HWCAP_ATOMICS)
// =============================================================================

@cfg(os == "macos")
@link_name("sysctlbyname")
extern "libSystem.B.dylib" fn host_mac_sysctlbyname(name: *const u8, oldp: *void, oldlenp: *u64, newp: *void, newlen: u64) -> i32

fn host_arch() -> i64 {
    return ARCH_AARCH64
}

fn host_detect_cpu_native() -> u64 {
    var feats: u64 = 0 as u64
    comptime if os == "macos" {
        var val: i32 = 0 as i32
        var sz: u64 = 4 as u64
        if host_mac_sysctlbyname("hw.optional.arm.FEAT_LSE", (&val) as *void, &sz, null, 0 as u64) == 0 && val != 0 {
            feats = feats | (ARM_FEAT_LSE as u64)
        }
        g_cpu_apple_m1 = 1
    } else {
        // Read /proc/self/auxv for AT_HWCAP (tag == 16), bit 8 == HWCAP_ATOMICS
        let fd = sys_open("/proc/self/auxv", O_RDONLY, 0)
        if fd >= 0 {
            var aux: [128]u64
            let n = sys_read(fd, (&aux[0]) as *u8, 1024)
            sys_close(fd)
            let pairs = n / 16
            var i: i64 = 0
            while i < pairs {
                let tag = aux[i * 2]
                let val = aux[i * 2 + 1]
                if tag == (0 as u64) { break }
                if tag == (16 as u64) {
                    if (val & ((1 as u64) << (8 as u64))) != (0 as u64) {
                        feats = feats | (ARM_FEAT_LSE as u64)
                    }
                    break
                }
                i += 1
            }
        }
    }
    return feats
}
