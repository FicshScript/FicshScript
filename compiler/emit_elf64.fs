// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// FicshScript Compiler (ficshc) — Native Linux x86-64 ELF64 Executable Emitter
// =============================================================================
// Zero external linker! Emits:
//   - Static Mode  (0 extern imports): Minimal 2-segment ELF64 (RX + RW)
//   - Dynamic Mode (1+ extern imports): Full dynamic ELF64 with PT_INTERP,
//     PT_DYNAMIC, .dynstr, .dynsym, SysV .hash, .rela.dyn (R_X86_64_GLOB_DAT),
//     DT_BIND_NOW, and .got — directly loadable by /lib64/ld-linux-x86-64.so.2!
// =============================================================================

const ELF_VADDR_BASE = 0x00400000

fn elf_write_phdr(out: *Buf, type_flags: i64, poff: i64, pvaddr: i64, pfilesz: i64, pmemsz: i64) {
    buf_u32(out, type_flags & 0xFFFFFFFF)
    buf_u32(out, (type_flags >> 32) & 0xFFFFFFFF)
    buf_u64(out, poff)
    buf_u64(out, pvaddr)
    buf_u64(out, pvaddr)
    buf_u64(out, pfilesz)
    buf_u64(out, pmemsz)
}

fn elf_phdr_align(out: *Buf, align: i64) {
    buf_u64(out, align)
}

fn elf_write_ehdr(out: *Buf, entry_vaddr: i64, phnum: i64) {
    // e_ident (16 bytes)
    buf_u8(out, 0x7F); buf_u8(out, 0x45); buf_u8(out, 0x4C); buf_u8(out, 0x46)
    buf_u8(out, 2) // ELFCLASS64
    buf_u8(out, 1) // ELFDATA2LSB
    buf_u8(out, 1) // EV_CURRENT
    buf_u8(out, 0) // ELFOSABI_NONE
    buf_zeros(out, 8)
    buf_u16(out, 2)       // ET_EXEC
    buf_u16(out, 0x3E)    // EM_X86_64
    buf_u32(out, 1)       // EV_CURRENT
    buf_u64(out, entry_vaddr)
    buf_u64(out, 0x40)    // e_phoff
    buf_u64(out, 0)       // e_shoff
    buf_u32(out, 0)       // e_flags
    buf_u16(out, 64)      // e_ehsize
    buf_u16(out, 56)      // e_phentsize
    buf_u16(out, phnum)   // e_phnum
    buf_u16(out, 0)       // e_shentsize
    buf_u16(out, 0)       // e_shnum
    buf_u16(out, 0)       // e_shstrndx
}

fn elf_patch_relocs(text_vaddr: i64, ro_vaddr: i64, data_vaddr: i64, bss_vaddr: i64, got_vaddr: i64) {
    var i: i64 = 0
    while i < g_reloc_cnt {
        let rel = &g_relocs[i]
        let patch_vaddr = text_vaddr + rel.code_off
        var target_vaddr: i64 = 0
        if rel.kind == RelocKind.FnCall || rel.kind == RelocKind.FnAddr {
            target_vaddr = text_vaddr + g_funcs[rel.target].code_off
        } else if rel.kind == RelocKind.Rodata {
            target_vaddr = ro_vaddr + rel.target
        } else if rel.kind == RelocKind.GlobalData {
            target_vaddr = data_vaddr + rel.target
        } else if rel.kind == RelocKind.GlobalBss {
            target_vaddr = bss_vaddr + rel.target
        } else if rel.kind == RelocKind.ImportSlot {
            target_vaddr = got_vaddr + rel.target * 8
        }
        let disp = target_vaddr - (patch_vaddr + 4)
        buf_patch32(&g_code, rel.code_off, disp)
        i += 1
    }
}

struct ElfSecLayout {
    text_off: i64,
    text_vaddr: i64,
    text_sz: i64,
    ro_off: i64,
    ro_vaddr: i64,
    ro_sz: i64,
    data_off: i64,
    data_vaddr: i64,
    data_sz: i64,
    bss_off: i64,
    bss_vaddr: i64,
    bss_sz: i64,
}

fn elf_write_shdr_a(out: *Buf, name: i64, stype: i64, flags: i64, addr: i64, off: i64) {
    buf_u32(out, name)
    buf_u32(out, stype)
    buf_u64(out, flags)
    buf_u64(out, addr)
    buf_u64(out, off)
}

fn elf_write_shdr_b(out: *Buf, sz: i64, link: i64, info: i64, align: i64, entsz: i64) {
    buf_u64(out, sz)
    buf_u32(out, link)
    buf_u32(out, info)
    buf_u64(out, align)
    buf_u64(out, entsz)
}

// Append .strtab, .symtab, .shstrtab & 8 Elf64_Shdr entries so gdb/objdump resolve every function & global!
fn elf_append_debug_sections(out: *Buf, lay: *ElfSecLayout) {
    if g_emit_debug == 0 {
        return
    }
    var strtab: Buf
    var symtab: Buf
    var shstr: Buf
    buf_init(&strtab, 65536)
    buf_init(&symtab, 65536)
    buf_init(&shstr, 256)

    // .strtab & .symtab entry 0 (STN_UNDEF)
    buf_u8(&strtab, 0)
    buf_zeros(&symtab, 24)

    // _start symbol
    let start_nm = strtab.len
    buf_cstr(&strtab, "_start")
    buf_u32(&symtab, start_nm)
    buf_u8(&symtab, 0x12)          // STB_GLOBAL | STT_FUNC
    buf_u8(&symtab, 0)
    buf_u16(&symtab, 1)            // .text section index = 1
    buf_u64(&symtab, lay.text_vaddr)
    buf_u64(&symtab, 32)

    // Every defined FicshScript function
    var fi: i64 = 0
    while fi < g_func_cnt {
        if g_funcs[fi].defined != 0 && g_funcs[fi].name_len > 0 && g_funcs[fi].name_ptr != null {
            let nm_off = strtab.len
            buf_bytes(&strtab, g_funcs[fi].name_ptr, g_funcs[fi].name_len)
            buf_u8(&strtab, 0)
            buf_u32(&symtab, nm_off)
            buf_u8(&symtab, 0x12)  // STB_GLOBAL | STT_FUNC
            buf_u8(&symtab, 0)
            buf_u16(&symtab, 1)    // .text
            buf_u64(&symtab, lay.text_vaddr + g_funcs[fi].code_off)
            buf_u64(&symtab, g_funcs[fi].code_size)
        }
        fi += 1
    }

    // Every global variable
    var gi: i64 = 0
    while gi < g_global_cnt {
        if g_globals[gi].name_len > 0 && g_globals[gi].name_ptr != null {
            let nm_off = strtab.len
            buf_bytes(&strtab, g_globals[gi].name_ptr, g_globals[gi].name_len)
            buf_u8(&strtab, 0)
            buf_u32(&symtab, nm_off)
            buf_u8(&symtab, 0x11)  // STB_GLOBAL | STT_OBJECT
            buf_u8(&symtab, 0)
            if g_globals[gi].has_init != 0 {
                buf_u16(&symtab, 3) // .data
                buf_u64(&symtab, lay.data_vaddr + g_globals[gi].data_off)
            } else {
                buf_u16(&symtab, 4) // .bss
                buf_u64(&symtab, lay.bss_vaddr + g_globals[gi].bss_off)
            }
            buf_u64(&symtab, type_sizeof(g_globals[gi].type_id))
        }
        gi += 1
    }

    // .shstrtab
    buf_u8(&shstr, 0)
    let sh_text   = shstr.len; buf_cstr(&shstr, ".text")
    let sh_rodata = shstr.len; buf_cstr(&shstr, ".rodata")
    let sh_data   = shstr.len; buf_cstr(&shstr, ".data")
    let sh_bss    = shstr.len; buf_cstr(&shstr, ".bss")
    let sh_strtab = shstr.len; buf_cstr(&shstr, ".strtab")
    let sh_symtab = shstr.len; buf_cstr(&shstr, ".symtab")
    let sh_shstr  = shstr.len; buf_cstr(&shstr, ".shstrtab")

    // Append section payloads after PT_LOAD file contents
    buf_align(out, 8)
    let strtab_off = out.len
    buf_bytes(out, strtab.data, strtab.len)
    buf_align(out, 8)
    let symtab_off = out.len
    buf_bytes(out, symtab.data, symtab.len)
    let shstr_off = out.len
    buf_bytes(out, shstr.data, shstr.len)

    buf_align(out, 8)
    let shoff = out.len

    // 0: SHT_NULL
    buf_zeros(out, 64)
    // 1: .text (SHT_PROGBITS, SHF_ALLOC | SHF_EXECINSTR = 6)
    elf_write_shdr_a(out, sh_text,   1, 6, lay.text_vaddr, lay.text_off)
    elf_write_shdr_b(out, lay.text_sz, 0, 0, 16, 0)
    // 2: .rodata (SHT_PROGBITS, SHF_ALLOC = 2)
    elf_write_shdr_a(out, sh_rodata, 1, 2, lay.ro_vaddr, lay.ro_off)
    elf_write_shdr_b(out, lay.ro_sz, 0, 0, 16, 0)
    // 3: .data (SHT_PROGBITS, SHF_WRITE | SHF_ALLOC = 3)
    elf_write_shdr_a(out, sh_data,   1, 3, lay.data_vaddr, lay.data_off)
    elf_write_shdr_b(out, lay.data_sz, 0, 0, 16, 0)
    // 4: .bss (SHT_NOBITS = 8, SHF_WRITE | SHF_ALLOC = 3)
    elf_write_shdr_a(out, sh_bss,    8, 3, lay.bss_vaddr, lay.bss_off)
    elf_write_shdr_b(out, lay.bss_sz, 0, 0, 16, 0)
    // 5: .strtab (SHT_STRTAB = 3)
    elf_write_shdr_a(out, sh_strtab, 3, 0, 0, strtab_off)
    elf_write_shdr_b(out, strtab.len, 0, 0, 1, 0)
    // 6: .symtab (SHT_SYMTAB = 2, sh_link = 5 (.strtab), sh_info = 1, entsize = 24)
    elf_write_shdr_a(out, sh_symtab, 2, 0, 0, symtab_off)
    elf_write_shdr_b(out, symtab.len, 5, 1, 8, 24)
    // 7: .shstrtab (SHT_STRTAB = 3)
    elf_write_shdr_a(out, sh_shstr,  3, 0, 0, shstr_off)
    elf_write_shdr_b(out, shstr.len, 0, 0, 1, 0)

    // Patch ELF64 header section-table fields
    buf_patch64(out, 40, shoff) // e_shoff
    buf_patch16(out, 58, 64)    // e_shentsize
    buf_patch16(out, 60, 8)     // e_shnum
    buf_patch16(out, 62, 7)     // e_shstrndx
}

fn emit_elf64_static(out_path: *u8) {
    let hdr_sz: i64 = 64 + 2 * 56 // 0xB0
    let text_off = align_up(hdr_sz, 16)
    let ro_off   = align_up(text_off + g_code.len, 16)
    let rx_end   = ro_off + g_rodata.len

    let rw_file_off = align_up(rx_end, 4096)
    let rw_vaddr    = ELF_VADDR_BASE + rw_file_off
    let data_len    = g_data_buf.len
    let bss_off_in_rw = align_up(data_len, 128)
    var bss_sz      = align_up(g_bss_size, 128)
    if bss_sz < 4096 { bss_sz = 4096 }
    let rw_memsz    = bss_off_in_rw + bss_sz

    let text_vaddr = ELF_VADDR_BASE + text_off
    let ro_vaddr   = ELF_VADDR_BASE + ro_off
    let data_vaddr = rw_vaddr
    let bss_vaddr  = rw_vaddr + bss_off_in_rw

    elf_patch_relocs(text_vaddr, ro_vaddr, data_vaddr, bss_vaddr, 0)

    var out: Buf
    buf_init(&out, rw_file_off + data_len + 4096)
    elf_write_ehdr(&out, text_vaddr, 2)
    // PT_LOAD 0: RX (headers + .text + .rodata)
    elf_write_phdr(&out, 1 | (5 << 32), 0, ELF_VADDR_BASE, rx_end, rx_end)
    elf_phdr_align(&out, 0x1000)
    // PT_LOAD 1: RW (.data + .bss)
    elf_write_phdr(&out, 1 | (6 << 32), rw_file_off, rw_vaddr, data_len, rw_memsz)
    elf_phdr_align(&out, 0x1000)

    buf_zeros(&out, text_off - out.len)
    buf_bytes(&out, g_code.data, g_code.len)
    buf_zeros(&out, ro_off - out.len)
    buf_bytes(&out, g_rodata.data, g_rodata.len)

    if data_len > 0 {
        buf_zeros(&out, rw_file_off - out.len)
        buf_bytes(&out, g_data_buf.data, data_len)
    } else {
        // Ensure file covers rw_file_off so p_offset <= file_size (Linux kernel requirement!)
        buf_zeros(&out, rw_file_off - out.len)
    }

    var lay: ElfSecLayout
    lay.text_off   = text_off
    lay.text_vaddr = text_vaddr
    lay.text_sz    = g_code.len
    lay.ro_off     = ro_off
    lay.ro_vaddr   = ro_vaddr
    lay.ro_sz      = g_rodata.len
    lay.data_off   = rw_file_off
    lay.data_vaddr = data_vaddr
    lay.data_sz    = data_len
    lay.bss_off    = rw_file_off + data_len
    lay.bss_vaddr  = bss_vaddr
    lay.bss_sz     = bss_sz
    elf_append_debug_sections(&out, &lay)

    write_file_buf(out_path, &out, MODE_EXEC)
}

fn emit_elf64_dynamic(out_path: *u8) {
    // Build .dynstr first
    var dynstr: Buf
    buf_init(&dynstr, 65536)
    buf_u8(&dynstr, 0) // index 0 = empty string

    var li: i64 = 0
    while li < g_ext_lib_cnt {
        g_ext_libs[li].dynstr_off = dynstr.len
        buf_cstr(&dynstr, g_ext_libs[li].name)
        li += 1
    }

    var fn_name_offs: *i64 = arena_alloc((g_ext_fn_cnt + 1) * sizeof(i64)) as *i64
    var ei: i64 = 0
    while ei < g_ext_fn_cnt {
        fn_name_offs[ei] = dynstr.len
        buf_cstr(&dynstr, g_ext_fns[ei].sym_name)
        ei += 1
    }

    let phnum: i64 = 5
    let hdr_sz: i64 = 64 + phnum * 56 // 344 bytes

    // RX segment layout (all starting from file offset 0, vaddr ELF_VADDR_BASE)
    let interp_str = "/lib64/ld-linux-x86-64.so.2"
    let interp_len = cstr_len(interp_str) + 1 // 28 bytes
    let interp_off = hdr_sz

    let dynstr_off = align_up(interp_off + interp_len, 8)
    let dynsym_off = align_up(dynstr_off + dynstr.len, 8)
    let dynsym_cnt = g_ext_fn_cnt + 1 // entry 0 is STN_UNDEF
    let dynsym_sz  = dynsym_cnt * 24

    // SysV .hash: nbucket(4) + nchain(4) + bucket[1](4) + chain[dynsym_cnt](4*cnt)
    let hash_off   = align_up(dynsym_off + dynsym_sz, 4)
    let hash_sz    = (2 + 1 + dynsym_cnt) * 4

    // .rela.dyn: g_ext_fn_cnt entries * 24 bytes (R_X86_64_GLOB_DAT)
    let rela_off   = align_up(hash_off + hash_sz, 8)
    let rela_sz    = g_ext_fn_cnt * 24

    let text_off   = align_up(rela_off + rela_sz, 16)
    let ro_off     = align_up(text_off + g_code.len, 16)
    let rx_end     = ro_off + g_rodata.len

    // RW segment layout (page-aligned)
    let rw_file_off = align_up(rx_end, 4096)
    let rw_vaddr    = ELF_VADDR_BASE + rw_file_off

    // .dynamic: g_ext_lib_cnt DT_NEEDED + 11 fixed tags + 1 DT_NULL
    let dyn_cnt     = g_ext_lib_cnt + 12
    let dyn_sz      = dyn_cnt * 16
    let dyn_off_rw: i64 = 0

    let got_off_rw  = align_up(dyn_off_rw + dyn_sz, 8)
    let got_sz      = g_ext_fn_cnt * 8

    let data_off_rw = align_up(got_off_rw + got_sz, 128)
    let data_len    = g_data_buf.len
    let rw_filesz   = data_off_rw + data_len

    let bss_off_rw  = align_up(rw_filesz, 128)
    var bss_sz      = align_up(g_bss_size, 128)
    if bss_sz < 4096 { bss_sz = 4096 }
    let rw_memsz    = bss_off_rw + bss_sz

    let text_vaddr  = ELF_VADDR_BASE + text_off
    let ro_vaddr    = ELF_VADDR_BASE + ro_off
    let dyn_vaddr   = rw_vaddr + dyn_off_rw
    let got_vaddr   = rw_vaddr + got_off_rw
    let data_vaddr  = rw_vaddr + data_off_rw
    let bss_vaddr   = rw_vaddr + bss_off_rw

    elf_patch_relocs(text_vaddr, ro_vaddr, data_vaddr, bss_vaddr, got_vaddr)

    var out: Buf
    buf_init(&out, rw_file_off + rw_filesz + 4096)
    elf_write_ehdr(&out, text_vaddr, phnum)

    // 1. PT_PHDR (6)
    elf_write_phdr(&out, 6 | (4 << 32), 0x40, ELF_VADDR_BASE + 0x40, phnum * 56, phnum * 56)
    elf_phdr_align(&out, 8)
    // 2. PT_INTERP (3)
    elf_write_phdr(&out, 3 | (4 << 32), interp_off, ELF_VADDR_BASE + interp_off, interp_len, interp_len)
    elf_phdr_align(&out, 1)
    // 3. PT_LOAD RX (1)
    elf_write_phdr(&out, 1 | (5 << 32), 0, ELF_VADDR_BASE, rx_end, rx_end)
    elf_phdr_align(&out, 0x1000)
    // 4. PT_LOAD RW (1)
    elf_write_phdr(&out, 1 | (6 << 32), rw_file_off, rw_vaddr, rw_filesz, rw_memsz)
    elf_phdr_align(&out, 0x1000)
    // 5. PT_DYNAMIC (2)
    elf_write_phdr(&out, 2 | (6 << 32), rw_file_off + dyn_off_rw, dyn_vaddr, dyn_sz, dyn_sz)
    elf_phdr_align(&out, 8)

    // .interp
    buf_cstr(&out, interp_str)

    // .dynstr
    buf_zeros(&out, dynstr_off - out.len)
    buf_bytes(&out, dynstr.data, dynstr.len)

    // .dynsym
    buf_zeros(&out, dynsym_off - out.len)
    buf_zeros(&out, 24) // entry 0: STN_UNDEF
    ei = 0
    while ei < g_ext_fn_cnt {
        buf_u32(&out, fn_name_offs[ei]) // st_name
        buf_u8(&out, 0x12)              // st_info = (STB_GLOBAL << 4) | STT_FUNC
        buf_u8(&out, 0)                 // st_other = STV_DEFAULT
        buf_u16(&out, 0)                // st_shndx = SHN_UNDEF
        buf_u64(&out, 0)                // st_value
        buf_u64(&out, 0)                // st_size
        ei += 1
    }

    // .hash (SysV)
    buf_zeros(&out, hash_off - out.len)
    buf_u32(&out, 1)          // nbucket = 1
    buf_u32(&out, dynsym_cnt) // nchain = dynsym_cnt
    buf_zeros(&out, (1 + dynsym_cnt) * 4)

    // .rela.dyn (R_X86_64_GLOB_DAT = 6)
    buf_zeros(&out, rela_off - out.len)
    ei = 0
    while ei < g_ext_fn_cnt {
        buf_u64(&out, got_vaddr + ei * 8)         // r_offset
        let r_info = ((ei + 1) << 32) | 6         // sym index (1-based) | R_X86_64_GLOB_DAT
        buf_u64(&out, r_info)                     // r_info
        buf_u64(&out, 0)                          // r_addend
        ei += 1
    }

    // .text & .rodata
    buf_zeros(&out, text_off - out.len)
    buf_bytes(&out, g_code.data, g_code.len)
    buf_zeros(&out, ro_off - out.len)
    buf_bytes(&out, g_rodata.data, g_rodata.len)

    // RW segment: .dynamic + .got + .data
    buf_zeros(&out, rw_file_off - out.len)

    // .dynamic entries
    li = 0
    while li < g_ext_lib_cnt {
        buf_u64(&out, 1)                          // DT_NEEDED
        buf_u64(&out, g_ext_libs[li].dynstr_off)
        li += 1
    }
    buf_u64(&out, 4);  buf_u64(&out, ELF_VADDR_BASE + hash_off)   // DT_HASH
    buf_u64(&out, 5);  buf_u64(&out, ELF_VADDR_BASE + dynstr_off) // DT_STRTAB
    buf_u64(&out, 6);  buf_u64(&out, ELF_VADDR_BASE + dynsym_off) // DT_SYMTAB
    buf_u64(&out, 10); buf_u64(&out, dynstr.len)                  // DT_STRSZ
    buf_u64(&out, 11); buf_u64(&out, 24)                          // DT_SYMENT
    buf_u64(&out, 7);  buf_u64(&out, ELF_VADDR_BASE + rela_off)   // DT_RELA
    buf_u64(&out, 8);  buf_u64(&out, rela_sz)                     // DT_RELASZ
    buf_u64(&out, 9);  buf_u64(&out, 24)                          // DT_RELAENT
    buf_u64(&out, 24); buf_u64(&out, 0)                           // DT_BIND_NOW
    buf_u64(&out, 30); buf_u64(&out, 8)                           // DT_FLAGS = DF_BIND_NOW
    buf_u64(&out, 0);  buf_u64(&out, 0)                           // DT_NULL

    // .got
    buf_zeros(&out, (rw_file_off + got_off_rw) - out.len)
    buf_zeros(&out, got_sz)

    // .data
    buf_zeros(&out, (rw_file_off + data_off_rw) - out.len)
    buf_bytes(&out, g_data_buf.data, data_len)

    var lay: ElfSecLayout
    lay.text_off   = text_off
    lay.text_vaddr = text_vaddr
    lay.text_sz    = g_code.len
    lay.ro_off     = ro_off
    lay.ro_vaddr   = ro_vaddr
    lay.ro_sz      = g_rodata.len
    lay.data_off   = rw_file_off + data_off_rw
    lay.data_vaddr = data_vaddr
    lay.data_sz    = data_len
    lay.bss_off    = rw_file_off + rw_filesz
    lay.bss_vaddr  = bss_vaddr
    lay.bss_sz     = bss_sz
    elf_append_debug_sections(&out, &lay)

    write_file_buf(out_path, &out, MODE_EXEC)
}

fn emit_elf64(out_path: *u8) {
    if g_ext_fn_cnt > 0 {
        emit_elf64_dynamic(out_path)
    } else {
        emit_elf64_static(out_path)
    }
}
