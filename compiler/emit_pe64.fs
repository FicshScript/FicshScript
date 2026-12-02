// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// FicshScript Compiler (ficshc) — Native Windows x86-64 PE32+ (.exe) Emitter
// =============================================================================
// Cross-compiles standalone Windows x86-64 executables directly from Linux
// with ZERO MinGW, ZERO MSVC, ZERO Wine, and ZERO external linkers!
//
// Sections emitted:
//   .text  (RX) : Machine code (Win64 ABI + __chkstk)
//   .rdata (R)  : String literals & read-only constants
//   .data  (RW) : Initialized globals + zero-initialized BSS (VirtualSize)
//   .idata (RW) : Import Directory Table, ILTs, Hint/Name table, and IAT
// =============================================================================

const PE_IMAGE_BASE = 0x0000000140000000
const PE_SECT_ALIGN = 0x1000
const PE_FILE_ALIGN = 0x200

fn pe_write_sec_hdr(out: *Buf, name8: *u8, vsz: i64, rva: i64, rawsz: i64, rawptr: i64) {
    var i: i64 = 0
    let nlen = cstr_len(name8)
    while i < 8 {
        if i < nlen { buf_u8(out, name8[i] as i64) }
        else        { buf_u8(out, 0) }
        i += 1
    }
    buf_u32(out, vsz)    // VirtualSize
    buf_u32(out, rva)    // VirtualAddress
    buf_u32(out, rawsz)  // SizeOfRawData
    buf_u32(out, rawptr) // PointerToRawData
    buf_u32(out, 0)      // PointerToRelocations
    buf_u32(out, 0)      // PointerToLinenumbers
    buf_u16(out, 0)      // NumberOfRelocations
    buf_u16(out, 0)      // NumberOfLinenumbers
}

fn emit_pe64(out_path: *u8) {
    let hdr_raw_sz: i64 = PE_FILE_ALIGN // 0x200 (fits DOS+PE+COFF+Opt240+4*40 = 488 bytes!)

    // --- Section RVAs and Raw Sizes ---
    let text_rva = PE_SECT_ALIGN // 0x1000
    var text_vsz = g_code.len
    if text_vsz == 0 { text_vsz = 1 }
    let text_raw_off = hdr_raw_sz
    let text_raw_sz  = align_up(text_vsz, PE_FILE_ALIGN)

    let rdata_rva = align_up(text_rva + text_vsz, PE_SECT_ALIGN)
    var rdata_vsz = g_rodata.len
    if rdata_vsz == 0 { rdata_vsz = 16 }
    let rdata_raw_off = text_raw_off + text_raw_sz
    let rdata_raw_sz  = align_up(rdata_vsz, PE_FILE_ALIGN)

    let data_rva = align_up(rdata_rva + rdata_vsz, PE_SECT_ALIGN)
    let data_init_len = g_data_buf.len
    let bss_off_in_data = align_up(data_init_len, 128)
    var bss_sz = align_up(g_bss_size, 128)
    if bss_sz < 4096 { bss_sz = 4096 }
    let data_vsz = bss_off_in_data + bss_sz
    let data_raw_off = rdata_raw_off + rdata_raw_sz
    var data_raw_sz: i64 = 0
    if data_init_len > 0 {
        data_raw_sz = align_up(data_init_len, PE_FILE_ALIGN)
    }

    let idata_rva = align_up(data_rva + data_vsz, PE_SECT_ALIGN)
    let idata_raw_off = data_raw_off + data_raw_sz

    // --- Build .idata (Import Directory Table + IAT + ILT + DLL names + Hint/Names) ---
    // Layout inside .idata:
    //   [0 .. dir_sz)           : Import Directory Table ((g_ext_lib_cnt + 1) * 20 bytes)
    //   [iat_off .. iat_end)    : IAT arrays per library (each lib has (fn_cnt + 1) * 8 bytes)
    //   [ilt_off .. ilt_end)    : ILT arrays per library (mirrors IAT)
    //   [names_off .. end)      : DLL name strings + 2-byte-aligned Hint/Name entries
    var idata: Buf
    buf_init(&idata, 65536)

    let num_libs = g_ext_lib_cnt
    let dir_sz = (num_libs + 1) * 20
    var lib_fn_cnt: *i64   = arena_alloc((num_libs + 1) * sizeof(i64)) as *i64
    var lib_iat_off: *i64  = arena_alloc((num_libs + 1) * sizeof(i64)) as *i64
    var lib_ilt_off: *i64  = arena_alloc((num_libs + 1) * sizeof(i64)) as *i64
    var lib_name_off: *i64 = arena_alloc((num_libs + 1) * sizeof(i64)) as *i64
    var fn_iat_rva: *i64   = arena_alloc((g_ext_fn_cnt + 1) * sizeof(i64)) as *i64
    var fn_hn_rva: *i64    = arena_alloc((g_ext_fn_cnt + 1) * sizeof(i64)) as *i64

    // Count functions per library
    var li: i64 = 0
    while li < num_libs {
        lib_fn_cnt[li] = 0
        li += 1
    }
    var ei: i64 = 0
    while ei < g_ext_fn_cnt {
        let lidx = g_ext_fns[ei].lib_idx
        lib_fn_cnt[lidx] += 1
        ei += 1
    }

    // Compute IAT and ILT offsets within .idata
    let iat_start_off = align_up(dir_sz, 8)
    var cur = iat_start_off
    li = 0
    while li < num_libs {
        lib_iat_off[li] = cur
        cur += (lib_fn_cnt[li] + 1) * 8
        li += 1
    }
    let iat_total_sz = cur - iat_start_off

    let ilt_start_off = cur
    li = 0
    while li < num_libs {
        lib_ilt_off[li] = cur
        cur += (lib_fn_cnt[li] + 1) * 8
        li += 1
    }

    // Reserve header + IAT + ILT space in idata buffer (filled after strings are placed)
    buf_zeros(&idata, cur)

    // Append DLL names
    li = 0
    while li < num_libs {
        lib_name_off[li] = idata.len
        buf_cstr(&idata, g_ext_libs[li].name)
        li += 1
    }

    // Append Hint/Name entries (2-byte aligned: u16 hint=0 + NUL-terminated symbol name)
    ei = 0
    while ei < g_ext_fn_cnt {
        buf_align(&idata, 2)
        fn_hn_rva[ei] = idata_rva + idata.len
        buf_u16(&idata, 0) // Hint = 0
        buf_cstr(&idata, g_ext_fns[ei].sym_name)
        ei += 1
    }

    // Fill Import Directory Table, IAT, and ILT entries!
    li = 0
    while li < num_libs {
        let dir_off = li * 20
        buf_patch32(&idata, dir_off + 0,  idata_rva + lib_ilt_off[li])  // OriginalFirstThunk (ILT)
        buf_patch32(&idata, dir_off + 4,  0)                            // TimeDateStamp
        buf_patch32(&idata, dir_off + 8,  0)                            // ForwarderChain
        buf_patch32(&idata, dir_off + 12, idata_rva + lib_name_off[li]) // Name RVA
        buf_patch32(&idata, dir_off + 16, idata_rva + lib_iat_off[li])  // FirstThunk (IAT)

        var slot: i64 = 0
        ei = 0
        while ei < g_ext_fn_cnt {
            if g_ext_fns[ei].lib_idx == li {
                let iat_entry_off = lib_iat_off[li] + slot * 8
                let ilt_entry_off = lib_ilt_off[li] + slot * 8
                buf_patch64(&idata, iat_entry_off, fn_hn_rva[ei])
                buf_patch64(&idata, ilt_entry_off, fn_hn_rva[ei])
                fn_iat_rva[ei] = idata_rva + iat_entry_off
                slot += 1
            }
            ei += 1
        }
        li += 1
    }

    var idata_vsz = idata.len
    if idata_vsz == 0 { idata_vsz = 32 }
    let idata_raw_sz = align_up(idata_vsz, PE_FILE_ALIGN)
    let size_of_image = align_up(idata_rva + idata_vsz, PE_SECT_ALIGN)

    // --- Patch All Relocations in g_code Using Exact PE RVAs ---
    var ri: i64 = 0
    while ri < g_reloc_cnt {
        let rel = &g_relocs[ri]
        let patch_rva = text_rva + rel.code_off
        var target_rva: i64 = 0
        if rel.kind == RelocKind.FnCall || rel.kind == RelocKind.FnAddr {
            target_rva = text_rva + g_funcs[rel.target].code_off
        } else if rel.kind == RelocKind.Rodata {
            target_rva = rdata_rva + rel.target
        } else if rel.kind == RelocKind.GlobalData {
            target_rva = data_rva + rel.target
        } else if rel.kind == RelocKind.GlobalBss {
            target_rva = data_rva + bss_off_in_data + rel.target
        } else if rel.kind == RelocKind.ImportSlot {
            target_rva = fn_iat_rva[rel.target]
        }
        let disp = target_rva - (patch_rva + 4)
        buf_patch32(&g_code, rel.code_off, disp)
        ri += 1
    }

    // --- Assemble Complete PE32+ Executable Image ---
    var out: Buf
    buf_init(&out, idata_raw_off + idata_raw_sz + 4096)

    // 1. DOS Header (64 bytes, e_lfanew at 0x3C = 0x40)
    buf_u16(&out, 0x5A4D) // "MZ"
    buf_zeros(&out, 58)
    buf_u32(&out, 0x40)   // e_lfanew -> PE signature at 0x40

    // 2. PE Signature + COFF File Header (4 + 20 = 24 bytes)
    buf_u32(&out, 0x00004550) // "PE\0\0"
    buf_u16(&out, 0x8664)     // IMAGE_FILE_MACHINE_AMD64
    buf_u16(&out, 4)          // NumberOfSections = 4
    buf_u32(&out, 0)          // TimeDateStamp
    buf_u32(&out, 0)          // PointerToSymbolTable
    buf_u32(&out, 0)          // NumberOfSymbols
    buf_u16(&out, 240)        // SizeOfOptionalHeader (PE32+ with 16 data dirs)
    buf_u16(&out, 0x0022)     // EXECUTABLE_IMAGE | LARGE_ADDRESS_AWARE

    // 3. Optional Header PE32+ (240 bytes: 112 fixed + 16*8 data directories)
    buf_u16(&out, 0x020B)         // Magic = PE32+
    buf_u8(&out, 1)               // MajorLinkerVersion
    buf_u8(&out, 0)               // MinorLinkerVersion
    buf_u32(&out, text_raw_sz)    // SizeOfCode
    buf_u32(&out, rdata_raw_sz + data_raw_sz + idata_raw_sz) // SizeOfInitializedData
    buf_u32(&out, bss_sz)         // SizeOfUninitializedData
    buf_u32(&out, text_rva)       // AddressOfEntryPoint
    buf_u32(&out, text_rva)       // BaseOfCode
    buf_u64(&out, PE_IMAGE_BASE)  // ImageBase (0x140000000)
    buf_u32(&out, PE_SECT_ALIGN)  // SectionAlignment (0x1000)
    buf_u32(&out, PE_FILE_ALIGN)  // FileAlignment (0x200)
    buf_u16(&out, 6); buf_u16(&out, 0) // OSVersion 6.0
    buf_u16(&out, 0); buf_u16(&out, 0) // ImageVersion
    buf_u16(&out, 6); buf_u16(&out, 0) // SubsystemVersion 6.0
    buf_u32(&out, 0)              // Win32VersionValue
    buf_u32(&out, size_of_image)  // SizeOfImage
    buf_u32(&out, hdr_raw_sz)     // SizeOfHeaders
    buf_u32(&out, 0)              // CheckSum
    buf_u16(&out, 3)              // Subsystem = IMAGE_SUBSYSTEM_WINDOWS_CUI
    buf_u16(&out, 0x0100)         // DllCharacteristics = NX_COMPAT
    buf_u64(&out, 0x800000)       // SizeOfStackReserve (8 MB, matches Linux default)
    buf_u64(&out, 0x10000)        // SizeOfStackCommit (64 KB)
    buf_u64(&out, 0x100000)       // SizeOfHeapReserve (1 MB)
    buf_u64(&out, 0x1000)         // SizeOfHeapCommit (4 KB)
    buf_u32(&out, 0)              // LoaderFlags
    buf_u32(&out, 16)             // NumberOfRvaAndSizes

    // 16 Data Directories (each 8 bytes: RVA, Size)
    var dd: i64 = 0
    while dd < 16 {
        if dd == 1 && num_libs > 0 {
            // Directory 1: Import Table
            buf_u32(&out, idata_rva)
            buf_u32(&out, dir_sz)
        } else if dd == 12 && num_libs > 0 {
            // Directory 12: IAT
            buf_u32(&out, idata_rva + iat_start_off)
            buf_u32(&out, iat_total_sz)
        } else {
            buf_u32(&out, 0)
            buf_u32(&out, 0)
        }
        dd += 1
    }

    // 4. Four Section Headers (4 * 40 = 160 bytes)
    pe_write_sec_hdr(&out, ".text",  text_vsz,  text_rva,  text_raw_sz,  text_raw_off);  buf_u32(&out, 0x60000020)
    pe_write_sec_hdr(&out, ".rdata", rdata_vsz, rdata_rva, rdata_raw_sz, rdata_raw_off); buf_u32(&out, 0x40000040)
    pe_write_sec_hdr(&out, ".data",  data_vsz,  data_rva,  data_raw_sz,  data_raw_off);  buf_u32(&out, 0xC0000040)
    pe_write_sec_hdr(&out, ".idata", idata_vsz, idata_rva, idata_raw_sz, idata_raw_off); buf_u32(&out, 0xC0000040)

    // Pad headers to FileAlignment (0x200)
    buf_zeros(&out, hdr_raw_sz - out.len)

    // Section 1: .text
    buf_bytes(&out, g_code.data, g_code.len)
    buf_zeros(&out, (text_raw_off + text_raw_sz) - out.len)

    // Section 2: .rdata
    buf_bytes(&out, g_rodata.data, g_rodata.len)
    buf_zeros(&out, (rdata_raw_off + rdata_raw_sz) - out.len)

    // Section 3: .data (only initialized bytes on disk; BSS is VirtualSize)
    if data_raw_sz > 0 {
        buf_bytes(&out, g_data_buf.data, g_data_buf.len)
        buf_zeros(&out, (data_raw_off + data_raw_sz) - out.len)
    }

    // Section 4: .idata
    buf_bytes(&out, idata.data, idata.len)
    buf_zeros(&out, (idata_raw_off + idata_raw_sz) - out.len)

    // Optional COFF Symbol Table + String Table (for objdump/gdb symbol resolution)
    if g_emit_debug != 0 {
        let symtab_off = out.len
        var coff_str: Buf
        buf_init(&coff_str, 65536)
        buf_u32(&coff_str, 4) // placeholder for total string table length
        var nsyms: i64 = 0

        // _start entry symbol (<= 8 chars, inline)
        buf_bytes(&out, "_start", 6); buf_zeros(&out, 2)
        buf_u32(&out, 0)     // Value = 0 in .text
        buf_u16(&out, 1)     // SectionNumber = 1 (.text)
        buf_u16(&out, 0x20)  // DT_FUNCTION
        buf_u8(&out, 2)      // IMAGE_SYM_CLASS_EXTERNAL
        buf_u8(&out, 0)      // NumberOfAuxSymbols
        nsyms += 1

        var fi: i64 = 0
        while fi < g_func_cnt {
            if g_funcs[fi].defined != 0 && g_funcs[fi].name_len > 0 && g_funcs[fi].name_ptr != null {
                let nlen = g_funcs[fi].name_len
                if nlen <= 8 {
                    buf_bytes(&out, g_funcs[fi].name_ptr, nlen)
                    buf_zeros(&out, 8 - nlen)
                } else {
                    let soff = coff_str.len
                    buf_bytes(&coff_str, g_funcs[fi].name_ptr, nlen)
                    buf_u8(&coff_str, 0)
                    buf_u32(&out, 0)
                    buf_u32(&out, soff)
                }
                buf_u32(&out, g_funcs[fi].code_off)
                buf_u16(&out, 1)     // .text
                buf_u16(&out, 0x20)  // DT_FUNCTION
                buf_u8(&out, 2)      // EXTERNAL
                buf_u8(&out, 0)
                nsyms += 1
            }
            fi += 1
        }
        buf_patch32(&coff_str, 0, coff_str.len)
        buf_bytes(&out, coff_str.data, coff_str.len)

        // Patch COFF PointerToSymbolTable (0x4C) & NumberOfSymbols (0x50)
        buf_patch32(&out, 0x4C, symtab_off)
        buf_patch32(&out, 0x50, nsyms)
    }

    write_file_buf(out_path, &out, MODE_EXEC)
}
