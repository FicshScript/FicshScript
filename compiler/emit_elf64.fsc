// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// FicshScript Compiler (ficshc) - Native ELF64 Emitter (x86-64 & AArch64)
// Zero external linker! Emits:
//   - Linux x86-64:    ET_EXEC (4KB align) or --shared ET_DYN .so (4KB align)
//   - Linux AArch64:   ET_DYN PIE / --shared .so (64KB align -> 4K/16K/64K kernels)
//   - Android AArch64: ET_DYN PIE / --shared JNI .so (16KB align -> Android 15+,
//                      /system/bin/linker64, mandatory section headers even at -Oz)
//   - Always emits PT_GNU_STACK (RW, non-executable stack), PT_PHDR on PIE,
//     populated SysV DT_HASH + .dynsym for @export symbols, DT_SONAME, and
//     R_X86_64_GLOB_DAT / R_AARCH64_GLOB_DAT eager GOT relocations.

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

fn elf_write_ehdr(out: *Buf, e_type: i64, e_machine: i64, entry_vaddr: i64, phnum: i64) {
    // e_ident (16 bytes)
    buf_u8(out, 0x7F); buf_u8(out, 0x45); buf_u8(out, 0x4C); buf_u8(out, 0x46)
    buf_u8(out, 2) // ELFCLASS64
    buf_u8(out, 1) // ELFDATA2LSB
    buf_u8(out, 1) // EV_CURRENT
    buf_u8(out, 0) // ELFOSABI_NONE
    buf_zeros(out, 8)
    buf_u16(out, e_type)    // ET_EXEC (2) or ET_DYN (3)
    buf_u16(out, e_machine) // EM_X86_64 (0x3E) or EM_AARCH64 (0xB7)
    buf_u32(out, 1)         // EV_CURRENT
    buf_u64(out, entry_vaddr)
    buf_u64(out, 0x40)      // e_phoff
    buf_u64(out, 0)         // e_shoff (patched if sections emitted)
    buf_u32(out, 0)         // e_flags
    buf_u16(out, 64)        // e_ehsize
    buf_u16(out, 56)        // e_phentsize
    buf_u16(out, phnum)     // e_phnum
    buf_u16(out, 0)         // e_shentsize
    buf_u16(out, 0)         // e_shnum
    buf_u16(out, 0)         // e_shstrndx
}

fn elf_buf_read32(b: *Buf, off: i64) -> i64 {
    let p = (b.data + off) as *u32
    return p[0] as i64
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

        if rel.fmt == RelocFmt.Arm64Bl26 {
            let diff = target_vaddr - patch_vaddr
            let imm26 = (diff >> 2) & 0x03FFFFFF
            let w = elf_buf_read32(&g_code, rel.code_off)
            buf_patch32(&g_code, rel.code_off, (w & 0xFC000000) | imm26)
        } else if rel.fmt == RelocFmt.Arm64AdrpAdd || rel.fmt == RelocFmt.Arm64AdrpLdr64 {
            let target_page = target_vaddr & (~4095)
            let pc_page = patch_vaddr & (~4095)
            let page_diff = (target_page - pc_page) >> 12
            let immlo = page_diff & 3
            let immhi = (page_diff >> 2) & 0x7FFFF
            let w0 = elf_buf_read32(&g_code, rel.code_off)
            buf_patch32(&g_code, rel.code_off, (w0 & 0x9F00001F) | (immlo << 29) | (immhi << 5))
            let w1 = elf_buf_read32(&g_code, rel.code_off + 4)
            var lo12 = target_vaddr & 4095
            if rel.fmt == RelocFmt.Arm64AdrpLdr64 {
                lo12 = lo12 >> 3
            }
            buf_patch32(&g_code, rel.code_off + 4, (w1 & 0xFFC003FF) | (lo12 << 10))
        } else {
            let disp = target_vaddr - (patch_vaddr + 4)
            buf_patch32(&g_code, rel.code_off, disp)
        }
        i += 1
    }
}

fn elf_sysv_hash(p: *u8, len: i64) -> i64 {
    var h: i64 = 0
    var i: i64 = 0
    while i < len {
        h = ((h << 4) + (p[i] as i64)) & 0xFFFFFFFF
        let g = h & 0xF0000000
        if g != 0 {
            h = h ^ ((g >> 24) & 0xFF)
        }
        h = h & (0xFFFFFFFF ^ g)
        i += 1
    }
    return h & 0xFFFFFFFF
}

fn elf_basename(path: *u8) -> *u8 {
    var last = path
    var i: i64 = 0
    while path[i] != 0 {
        if path[i] == '/' || path[i] == '\\' {
            last = path + i + 1
        }
        i += 1
    }
    return last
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
    is_dynamic: i64,
    interp_off: i64,
    interp_vaddr: i64,
    interp_sz: i64,
    dynstr_off: i64,
    dynstr_vaddr: i64,
    dynstr_sz: i64,
    dynsym_off: i64,
    dynsym_vaddr: i64,
    dynsym_sz: i64,
    hash_off: i64,
    hash_vaddr: i64,
    hash_sz: i64,
    versym_off: i64,
    versym_vaddr: i64,
    versym_sz: i64,
    verneed_off: i64,
    verneed_vaddr: i64,
    verneed_sz: i64,
    verneed_cnt: i64,
    rela_off: i64,
    rela_vaddr: i64,
    rela_sz: i64,
    dyn_off: i64,
    dyn_vaddr: i64,
    dyn_sz: i64,
    got_off: i64,
    got_vaddr: i64,
    got_sz: i64,
}

struct ElfVernauxRec {
    lib_idx: i64,
    ver_name: *u8,
    dynstr_off: i64,
    hash: i64,
    ver_ndx: i64,
}

fn elf_read_u16(p: *u8, off: i64) -> i64 {
    return (p[off] as i64) | ((p[off + 1] as i64) << 8)
}

fn elf_read_u32(p: *u8, off: i64) -> i64 {
    return (p[off] as i64) |
           ((p[off + 1] as i64) << 8) |
           ((p[off + 2] as i64) << 16) |
           ((p[off + 3] as i64) << 24)
}

fn elf_read_u64(p: *u8, off: i64) -> i64 {
    let lo = elf_read_u32(p, off)
    let hi = elf_read_u32(p, off + 4)
    return lo | (hi << 32)
}

fn elf_cstr_has_slash(s: *u8) -> bool {
    var i: i64 = 0
    while s[i] != 0 {
        if s[i] == ('/' as u8) { return true }
        i += 1
    }
    return false
}

fn elf_join_path(dir: *u8, name: *u8) -> *u8 {
    let dlen = cstr_len(dir)
    let nlen = cstr_len(name)
    let out = arena_alloc(dlen + nlen + 1)
    mem_copy(out, dir, dlen)
    mem_copy(out + dlen, name, nlen)
    out[dlen + nlen] = 0 as u8
    return out
}

// Open and read a candidate ELF64 shared object matching expected_machine.
// Validates the 64-byte header before allocating so 32-bit libs and ld scripts are skipped cheaply.
fn elf_read_so_file(path: *u8, expected_machine: i64, out_len: *i64) -> *u8 {
    let fd = sys_open(path, O_RDONLY, 0)
    if fd < 0 { return null as *u8 }

    var ehdr: [64]u8
    var got: i64 = 0
    while got < 64 {
        let n = sys_read(fd, &ehdr[got], 64 - got)
        if n <= 0 { break }
        got += n
    }
    if got < 64 {
        sys_close(fd)
        return null as *u8
    }
    if ehdr[0] != (0x7F as u8) || ehdr[1] != ('E' as u8) ||
       ehdr[2] != ('L' as u8) || ehdr[3] != ('F' as u8) ||
       ehdr[4] != (2 as u8) || ehdr[5] != (1 as u8) {
        sys_close(fd)
        return null as *u8
    }
    if elf_read_u16(&ehdr[0], 18) != expected_machine {
        sys_close(fd)
        return null as *u8
    }
    let shoff = elf_read_u64(&ehdr[0], 40)
    let shent = elf_read_u16(&ehdr[0], 58)
    let shnum = elf_read_u16(&ehdr[0], 60)
    if shoff <= 0 || shent < 64 || shnum <= 0 || shnum >= 65280 {
        sys_close(fd)
        return null as *u8
    }
    let sh_end = shoff + shnum * shent
    if sh_end < 64 || sh_end > 134217728 {
        sys_close(fd)
        return null as *u8
    }

    let buf = sys_mmap(sh_end + 4096)
    mem_copy(buf, &ehdr[0], 64)
    var total: i64 = 64
    while total < sh_end {
        var want = sh_end - total
        if want > 65536 { want = 65536 }
        let n = sys_read(fd, buf + total, want)
        if n <= 0 { break }
        total += n
    }
    sys_close(fd)
    if total < sh_end {
        return null as *u8
    }
    out_len[0] = total
    return buf
}

// Search glibc /etc/ld.so.cache (new format "glibc-ld.so.cache1.1") for lib_name.
fn elf_find_so_in_ldcache(cache: *u8, cache_len: i64, lib_name: *u8, expected_machine: i64, out_len: *i64) -> *u8 {
    if cache == null || cache_len < 48 { return null as *u8 }
    var base: i64 = -1
    if str_eq(cache, 20, "glibc-ld.so.cache1.1", 20) {
        base = 0
    } else if str_eq(cache, 11, "ld.so-1.7.0", 11) {
        let old_nlibs = elf_read_u32(cache, 12)
        let cand = align_up(16 + old_nlibs * 12, 8)
        if cand + 48 <= cache_len && str_eq(cache + cand, 20, "glibc-ld.so.cache1.1", 20) {
            base = cand
        }
    }
    if base < 0 { return null as *u8 }

    let nlibs = elf_read_u32(cache, base + 20)
    let ent_off = base + 48
    if nlibs <= 0 || ent_off + nlibs * 24 > cache_len { return null as *u8 }

    let c0 = lib_name[0]
    var i: i64 = 0
    while i < nlibs {
        let eo = ent_off + i * 24
        let key_off = elf_read_u32(cache, eo + 4)
        let val_off = elf_read_u32(cache, eo + 8)
        if base + key_off < cache_len && base + val_off < cache_len {
            let ks = cache + base + key_off
            if ks[0] == c0 && cstr_eq(ks, lib_name) {
                let so = elf_read_so_file(cache + base + val_off, expected_machine, out_len)
                if so != null { return so }
            }
        }
        i += 1
    }
    return null as *u8
}

// Locate a host Linux shared library for symbol version inspection.
fn elf_open_host_so(lib_name: *u8, expected_machine: i64, cache: *u8, cache_len: i64, out_len: *i64) -> *u8 {
    if elf_cstr_has_slash(lib_name) {
        return elf_read_so_file(lib_name, expected_machine, out_len)
    }
    let from_cache = elf_find_so_in_ldcache(cache, cache_len, lib_name, expected_machine, out_len)
    if from_cache != null { return from_cache }

    var dirs: [8]*u8
    var dcnt: i64 = 0
    if expected_machine == 0xB7 {
        dirs[0] = "/lib/aarch64-linux-gnu/"
        dirs[1] = "/usr/lib/aarch64-linux-gnu/"
        dirs[2] = "/usr/lib64/"
        dirs[3] = "/lib64/"
        dirs[4] = "/usr/lib/"
        dirs[5] = "/lib/"
        dirs[6] = "/usr/local/lib/"
        dcnt = 7
    } else {
        dirs[0] = "/lib/x86_64-linux-gnu/"
        dirs[1] = "/usr/lib/x86_64-linux-gnu/"
        dirs[2] = "/usr/lib64/"
        dirs[3] = "/lib64/"
        dirs[4] = "/usr/lib/"
        dirs[5] = "/lib/"
        dirs[6] = "/usr/local/lib/"
        dirs[7] = "/usr/local/lib64/"
        dcnt = 8
    }
    var d: i64 = 0
    while d < dcnt {
        let p = elf_join_path(dirs[d], lib_name)
        let so = elf_read_so_file(p, expected_machine, out_len)
        if so != null { return so }
        d += 1
    }
    return null as *u8
}

// Resolve default (@@) symbol versions for unresolved imports belonging to lib_idx.
fn elf_resolve_so_versions(so: *u8, so_len: i64, lib_idx: i64, base_syms: **u8, sym_vers: **u8) {
    let shoff = elf_read_u64(so, 40)
    let shent = elf_read_u16(so, 58)
    let shnum = elf_read_u16(so, 60)

    var dynsym_off: i64 = 0
    var dynsym_sz: i64 = 0
    var dynsym_ent: i64 = 0
    var dynsym_link: i64 = -1
    var versym_off: i64 = 0
    var versym_sz: i64 = 0
    var verdef_off: i64 = 0
    var verdef_sz: i64 = 0

    var si: i64 = 0
    while si < shnum {
        let sho = shoff + si * shent
        let stype = elf_read_u32(so, sho + 4)
        if stype == 11 { // SHT_DYNSYM
            dynsym_off  = elf_read_u64(so, sho + 24)
            dynsym_sz   = elf_read_u64(so, sho + 32)
            dynsym_link = elf_read_u32(so, sho + 40)
            dynsym_ent  = elf_read_u64(so, sho + 56)
        } else if stype == 0x6FFFFFFF { // SHT_GNU_versym
            versym_off = elf_read_u64(so, sho + 24)
            versym_sz  = elf_read_u64(so, sho + 32)
        } else if stype == 0x6FFFFFFD { // SHT_GNU_verdef
            verdef_off = elf_read_u64(so, sho + 24)
            verdef_sz  = elf_read_u64(so, sho + 32)
        }
        si += 1
    }

    if dynsym_sz <= 0 || dynsym_ent != 24 || versym_sz <= 0 || verdef_sz <= 0 { return }
    if dynsym_link <= 0 || dynsym_link >= shnum { return }

    let str_sho = shoff + dynsym_link * shent
    if elf_read_u32(so, str_sho + 4) != 3 { return } // SHT_STRTAB
    let dynstr_off = elf_read_u64(so, str_sho + 24)
    let dynstr_sz  = elf_read_u64(so, str_sho + 32)
    if dynstr_sz <= 0 { return }

    if dynsym_off < 0 || dynsym_off + dynsym_sz > so_len { return }
    if dynstr_off < 0 || dynstr_off + dynstr_sz > so_len { return }
    if versym_off < 0 || versym_off + versym_sz > so_len { return }
    if verdef_off < 0 || verdef_off + verdef_sz > so_len { return }
    if so[dynstr_off + dynstr_sz - 1] != (0 as u8) { return }

    let sym_cnt = dynsym_sz / 24
    if versym_sz < sym_cnt * 2 { return }

    // Map verdef index -> version name C-string in so's .dynstr
    let max_vd: i64 = 4096
    var vd_names = arena_alloc(max_vd * sizeof(*u8)) as **u8
    mem_zero(vd_names as *u8, max_vd * sizeof(*u8))
    var vdo = verdef_off
    let vd_end = verdef_off + verdef_sz
    var vsteps: i64 = 0
    while vdo + 20 <= vd_end && vsteps < 4096 {
        let vd_ver  = elf_read_u16(so, vdo)
        let vd_flg  = elf_read_u16(so, vdo + 2)
        let vd_ndx  = elf_read_u16(so, vdo + 4)
        let vd_cnt  = elf_read_u16(so, vdo + 6)
        let vd_aux  = elf_read_u32(so, vdo + 12)
        let vd_next = elf_read_u32(so, vdo + 16)
        if vd_ver == 1 && (vd_flg & 1) == 0 && vd_ndx >= 2 && vd_ndx < max_vd && vd_cnt >= 1 {
            let aux_off = vdo + vd_aux
            if aux_off + 8 <= vd_end {
                let vda_name = elf_read_u32(so, aux_off)
                if vda_name > 0 && vda_name < dynstr_sz {
                    vd_names[vd_ndx] = so + dynstr_off + vda_name
                }
            }
        }
        if vd_next == 0 { break }
        vdo += vd_next
        vsteps += 1
    }

    var need_ei = arena_alloc((g_ext_fn_cnt + 1) * sizeof(i64)) as *i64
    var need_cnt: i64 = 0
    var ei: i64 = 0
    while ei < g_ext_fn_cnt {
        if g_ext_fns[ei].lib_idx == lib_idx && sym_vers[ei] == null {
            need_ei[need_cnt] = ei
            need_cnt += 1
        }
        ei += 1
    }
    if need_cnt == 0 { return }

    var remain = need_cnt
    si = 1
    while si < sym_cnt && remain > 0 {
        let eo = dynsym_off + si * 24
        let st_shndx = elf_read_u16(so, eo + 6)
        if st_shndx != 0 {
            let st_info = so[eo + 4] as i64
            let bind = st_info >> 4
            let stype = st_info & 15
            if (bind == 1 || bind == 2 || bind == 10) && stype != 3 && stype != 4 {
                let vs = elf_read_u16(so, versym_off + si * 2)
                if (vs & 0x8000) == 0 {
                    let vndx = vs & 0x7FFF
                    if vndx >= 2 && vndx < max_vd && vd_names[vndx] != null {
                        let st_name = elf_read_u32(so, eo)
                        if st_name > 0 && st_name < dynstr_sz {
                            let sname = so + dynstr_off + st_name
                            let c0 = sname[0]
                            var k: i64 = 0
                            while k < need_cnt {
                                let idx = need_ei[k]
                                if sym_vers[idx] == null && base_syms[idx][0] == c0 && cstr_eq(base_syms[idx], sname) {
                                    let vn = vd_names[vndx]
                                    sym_vers[idx] = str_dup_cstr(vn, cstr_len(vn))
                                    remain -= 1
                                }
                                k += 1
                            }
                        }
                    }
                }
            }
        }
        si += 1
    }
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

// Append ELF64 section headers (and optional .symtab/.strtab when g_emit_debug != 0).
// Always emitted on --shared and OS_ANDROID even under -Oz so Bionic API 26+ loader
// section-header validation passes
fn elf_append_sections(out: *Buf, lay: *ElfSecLayout) {
    let need_sections = g_emit_debug != 0 || g_emit_shared != 0 || g_target_os == OS_ANDROID
    if !need_sections {
        return
    }
    let need_debug = g_emit_debug != 0

    var strtab: Buf
    var symtab: Buf
    var shstr: Buf
    buf_init(&shstr, 512)

    if need_debug {
        buf_init(&strtab, 65536)
        buf_init(&symtab, 65536)
        // .strtab & .symtab entry 0 (STN_UNDEF)
        buf_u8(&strtab, 0)
        buf_zeros(&symtab, 24)

        // _start symbol (executables only)
        if g_emit_shared == 0 {
            let start_nm = strtab.len
            buf_cstr(&strtab, "_start")
            buf_u32(&symtab, start_nm)
            buf_u8(&symtab, 0x12)          // STB_GLOBAL | STT_FUNC
            buf_u8(&symtab, 0)
            buf_u16(&symtab, 1)            // .text section index = 1
            buf_u64(&symtab, lay.text_vaddr)
            buf_u64(&symtab, 32)
        }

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
                buf_u16(&symtab, 1)    // .text = 1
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
                    buf_u16(&symtab, 3) // .data = 3
                    buf_u64(&symtab, lay.data_vaddr + g_globals[gi].data_off)
                } else {
                    buf_u16(&symtab, 4) // .bss = 4
                    buf_u64(&symtab, lay.bss_vaddr + g_globals[gi].bss_off)
                }
                buf_u64(&symtab, type_sizeof(g_globals[gi].type_id))
            }
            gi += 1
        }
    }

    // .shstrtab
    buf_u8(&shstr, 0)
    let sh_text    = shstr.len; buf_cstr(&shstr, ".text")
    let sh_rodata  = shstr.len; buf_cstr(&shstr, ".rodata")
    let sh_data    = shstr.len; buf_cstr(&shstr, ".data")
    let sh_bss     = shstr.len; buf_cstr(&shstr, ".bss")
    var sh_dynstr: i64 = 0
    var sh_dynsym: i64 = 0
    var sh_hash: i64 = 0
    var sh_versym: i64 = 0
    var sh_verneed: i64 = 0
    var sh_dynamic: i64 = 0
    var sh_rela: i64 = 0
    var sh_got: i64 = 0
    var sh_interp: i64 = 0
    if lay.is_dynamic != 0 {
        sh_dynstr  = shstr.len; buf_cstr(&shstr, ".dynstr")
        sh_dynsym  = shstr.len; buf_cstr(&shstr, ".dynsym")
        sh_hash    = shstr.len; buf_cstr(&shstr, ".hash")
        if lay.versym_sz > 0  { sh_versym  = shstr.len; buf_cstr(&shstr, ".gnu.version") }
        if lay.verneed_sz > 0 { sh_verneed = shstr.len; buf_cstr(&shstr, ".gnu.version_r") }
        sh_dynamic = shstr.len; buf_cstr(&shstr, ".dynamic")
        if lay.rela_sz > 0   { sh_rela   = shstr.len; buf_cstr(&shstr, ".rela.dyn") }
        if lay.got_sz > 0    { sh_got    = shstr.len; buf_cstr(&shstr, ".got") }
        if lay.interp_sz > 0 { sh_interp = shstr.len; buf_cstr(&shstr, ".interp") }
    }
    var sh_strtab: i64 = 0
    var sh_symtab: i64 = 0
    if need_debug {
        sh_strtab = shstr.len; buf_cstr(&shstr, ".strtab")
        sh_symtab = shstr.len; buf_cstr(&shstr, ".symtab")
    }
    let sh_shstr = shstr.len; buf_cstr(&shstr, ".shstrtab")

    // Append non-ALLOC section payloads after PT_LOAD file contents
    var strtab_off: i64 = 0
    var symtab_off: i64 = 0
    if need_debug {
        buf_align(out, 8)
        strtab_off = out.len
        buf_bytes(out, strtab.data, strtab.len)
        buf_align(out, 8)
        symtab_off = out.len
        buf_bytes(out, symtab.data, symtab.len)
    }
    let shstr_off = out.len
    buf_bytes(out, shstr.data, shstr.len)

    buf_align(out, 8)
    let shoff = out.len
    var shnum: i64 = 0

    // 0: SHT_NULL
    buf_zeros(out, 64); shnum += 1
    // 1: .text (SHT_PROGBITS = 1, SHF_ALLOC | SHF_EXECINSTR = 6)
    elf_write_shdr_a(out, sh_text,   1, 6, lay.text_vaddr, lay.text_off)
    elf_write_shdr_b(out, lay.text_sz, 0, 0, 16, 0); shnum += 1
    // 2: .rodata (SHT_PROGBITS = 1, SHF_ALLOC = 2)
    elf_write_shdr_a(out, sh_rodata, 1, 2, lay.ro_vaddr, lay.ro_off)
    elf_write_shdr_b(out, lay.ro_sz, 0, 0, 16, 0); shnum += 1
    // 3: .data (SHT_PROGBITS = 1, SHF_WRITE | SHF_ALLOC = 3)
    elf_write_shdr_a(out, sh_data,   1, 3, lay.data_vaddr, lay.data_off)
    elf_write_shdr_b(out, lay.data_sz, 0, 0, 16, 0); shnum += 1
    // 4: .bss (SHT_NOBITS = 8, SHF_WRITE | SHF_ALLOC = 3)
    elf_write_shdr_a(out, sh_bss,    8, 3, lay.bss_vaddr, lay.bss_off)
    elf_write_shdr_b(out, lay.bss_sz, 0, 0, 16, 0); shnum += 1

    if lay.is_dynamic != 0 {
        // 5: .dynstr (SHT_STRTAB = 3, SHF_ALLOC = 2)
        let dynstr_idx = shnum
        elf_write_shdr_a(out, sh_dynstr,  3, 2, lay.dynstr_vaddr, lay.dynstr_off)
        elf_write_shdr_b(out, lay.dynstr_sz, 0, 0, 1, 0); shnum += 1
        // 6: .dynsym (SHT_DYNSYM = 11, SHF_ALLOC = 2, sh_link = .dynstr, sh_info = 1)
        let dynsym_idx = shnum
        elf_write_shdr_a(out, sh_dynsym, 11, 2, lay.dynsym_vaddr, lay.dynsym_off)
        elf_write_shdr_b(out, lay.dynsym_sz, dynstr_idx, 1, 8, 24); shnum += 1
        // 7: .hash (SHT_HASH = 5, SHF_ALLOC = 2, sh_link = .dynsym)
        elf_write_shdr_a(out, sh_hash,    5, 2, lay.hash_vaddr, lay.hash_off)
        elf_write_shdr_b(out, lay.hash_sz, dynsym_idx, 0, 4, 4); shnum += 1
        if lay.versym_sz > 0 {
            // .gnu.version (SHT_GNU_versym = 0x6FFFFFFF, SHF_ALLOC = 2, sh_link = .dynsym)
            elf_write_shdr_a(out, sh_versym, 0x6FFFFFFF, 2, lay.versym_vaddr, lay.versym_off)
            elf_write_shdr_b(out, lay.versym_sz, dynsym_idx, 0, 2, 2); shnum += 1
        }
        if lay.verneed_sz > 0 {
            // .gnu.version_r (SHT_GNU_verneed = 0x6FFFFFFE, SHF_ALLOC = 2, sh_link = .dynstr, sh_info = verneed_cnt)
            elf_write_shdr_a(out, sh_verneed, 0x6FFFFFFE, 2, lay.verneed_vaddr, lay.verneed_off)
            elf_write_shdr_b(out, lay.verneed_sz, dynstr_idx, lay.verneed_cnt, 8, 0); shnum += 1
        }
        // .dynamic (SHT_DYNAMIC = 6, SHF_WRITE | SHF_ALLOC = 3, sh_link = .dynstr)
        elf_write_shdr_a(out, sh_dynamic, 6, 3, lay.dyn_vaddr, lay.dyn_off)
        elf_write_shdr_b(out, lay.dyn_sz, dynstr_idx, 0, 8, 16); shnum += 1

        if lay.rela_sz > 0 {
            elf_write_shdr_a(out, sh_rela, 4, 2, lay.rela_vaddr, lay.rela_off)
            elf_write_shdr_b(out, lay.rela_sz, dynsym_idx, 0, 8, 24); shnum += 1
        }
        if lay.got_sz > 0 {
            elf_write_shdr_a(out, sh_got, 1, 3, lay.got_vaddr, lay.got_off)
            elf_write_shdr_b(out, lay.got_sz, 0, 0, 8, 8); shnum += 1
        }
        if lay.interp_sz > 0 {
            elf_write_shdr_a(out, sh_interp, 1, 2, lay.interp_vaddr, lay.interp_off)
            elf_write_shdr_b(out, lay.interp_sz, 0, 0, 1, 0); shnum += 1
        }
    }

    if need_debug {
        let strtab_idx = shnum
        elf_write_shdr_a(out, sh_strtab, 3, 0, 0, strtab_off)
        elf_write_shdr_b(out, strtab.len, 0, 0, 1, 0); shnum += 1
        elf_write_shdr_a(out, sh_symtab, 2, 0, 0, symtab_off)
        elf_write_shdr_b(out, symtab.len, strtab_idx, 1, 8, 24); shnum += 1
    }

    // Last: .shstrtab (SHT_STRTAB = 3)
    let shstr_idx = shnum
    elf_write_shdr_a(out, sh_shstr, 3, 0, 0, shstr_off)
    elf_write_shdr_b(out, shstr.len, 0, 0, 1, 0); shnum += 1

    // Patch ELF64 header section-table fields
    buf_patch64(out, 40, shoff)     // e_shoff
    buf_patch16(out, 58, 64)        // e_shentsize
    buf_patch16(out, 60, shnum)     // e_shnum
    buf_patch16(out, 62, shstr_idx) // e_shstrndx
}

fn emit_elf64_static(out_path: *u8) {
    let is_arm64 = g_target_arch == ARCH_AARCH64
    let is_pie = is_arm64
    var e_type: i64 = 2          // ET_EXEC
    var e_machine: i64 = 0x3E    // EM_X86_64
    var vaddr_base: i64 = ELF_VADDR_BASE
    var page_align: i64 = 0x1000
    var phnum: i64 = 3           // PT_LOAD RX, PT_LOAD RW, PT_GNU_STACK
    if is_arm64 {
        e_machine = 0xB7         // EM_AARCH64
        page_align = 0x10000     // 64KB: loads on 4K, 16K & 64K ARM64 kernels
    }
    if is_pie {
        e_type = 3               // ET_DYN (static PIE)
        vaddr_base = 0
        phnum = 4                // + PT_PHDR
    }

    let hdr_sz: i64 = 64 + phnum * 56
    var text_align: i64 = 16
    if is_arm64 && (g_cpu_feats & ARM_FEAT_LSE) == 0 { text_align = 4096 }
    let text_off = align_up(hdr_sz, text_align)
    let ro_off   = align_up(text_off + g_code.len, 16)
    let rx_end   = ro_off + g_rodata.len

    let rw_file_off = align_up(rx_end, 4096)
    var rw_vaddr = vaddr_base + rw_file_off
    if page_align > 4096 {
        // Keep p_offset % page_align == p_vaddr % page_align while separating RX/RW
        // across 16KB/64KB pages without bloating file size by up to 64KB.
        rw_vaddr = vaddr_base + rw_file_off + page_align
    }
    let data_len = g_data_buf.len
    let bss_off_in_rw = align_up(data_len, 128)
    var bss_sz = align_up(g_bss_size, 128)
    if bss_sz < 4096 { bss_sz = 4096 }
    let rw_memsz = bss_off_in_rw + bss_sz

    let text_vaddr = vaddr_base + text_off
    let ro_vaddr   = vaddr_base + ro_off
    let data_vaddr = rw_vaddr
    let bss_vaddr  = rw_vaddr + bss_off_in_rw

    elf_patch_relocs(text_vaddr, ro_vaddr, data_vaddr, bss_vaddr, 0)

    var out: Buf
    buf_init(&out, rw_file_off + data_len + 4096)
    elf_write_ehdr(&out, e_type, e_machine, text_vaddr, phnum)
    if is_pie {
        // PT_PHDR (6)
        elf_write_phdr(&out, 6 | (4 << 32), 0x40, vaddr_base + 0x40, phnum * 56, phnum * 56)
        elf_phdr_align(&out, 8)
    }
    // PT_LOAD 0: RX (headers + .text + .rodata)
    elf_write_phdr(&out, 1 | (5 << 32), 0, vaddr_base, rx_end, rx_end)
    elf_phdr_align(&out, page_align)
    // PT_LOAD 1: RW (.data + .bss)
    elf_write_phdr(&out, 1 | (6 << 32), rw_file_off, rw_vaddr, data_len, rw_memsz)
    elf_phdr_align(&out, page_align)
    // PT_GNU_STACK (0x6474E551): PF_R | PF_W (non-executable stack)
    elf_write_phdr(&out, 0x6474E551 | (6 << 32), 0, 0, 0, 0)
    elf_phdr_align(&out, 16)

    buf_zeros(&out, text_off - out.len)
    buf_bytes(&out, g_code.data, g_code.len)
    buf_zeros(&out, ro_off - out.len)
    buf_bytes(&out, g_rodata.data, g_rodata.len)

    if data_len > 0 {
        buf_zeros(&out, rw_file_off - out.len)
        buf_bytes(&out, g_data_buf.data, data_len)
    } else {
        // Ensure file covers rw_file_off so p_offset <= file_size (Linux kernel requirement)
        buf_zeros(&out, rw_file_off - out.len)
    }

    var lay: ElfSecLayout
    mem_zero((&lay) as *u8, sizeof(ElfSecLayout))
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
    lay.is_dynamic = 0
    elf_append_sections(&out, &lay)

    write_file_buf(out_path, &out, MODE_EXEC)
}

fn emit_elf64_dynamic(out_path: *u8) {
    let is_shared = g_emit_shared != 0
    let is_arm64  = g_target_arch == ARCH_AARCH64
    let is_android = g_target_os == OS_ANDROID
    let is_pie    = is_shared || is_android || is_arm64

    // Android PIE executables always link Bionic's libc.so even with 0 explicit externs.
    if is_android && !is_shared {
        extern_lib_intern("libc.so")
    }

    var e_type: i64 = 2          // ET_EXEC
    var e_machine: i64 = 0x3E    // EM_X86_64
    var vaddr_base: i64 = ELF_VADDR_BASE
    var page_align: i64 = 0x1000
    var glob_dat_reloc: i64 = 6  // R_X86_64_GLOB_DAT
    if is_arm64 {
        e_machine = 0xB7         // EM_AARCH64
        glob_dat_reloc = 1025    // R_AARCH64_GLOB_DAT
        page_align = 0x10000     // 64KB for aarch64-linux
    }
    if is_android {
        page_align = 0x4000      // 16KB mandatory for Android 15+
    }
    if is_pie {
        e_type = 3               // ET_DYN
        vaddr_base = 0
    }

    // Collect defined @export functions
    var exp_fns: *i64 = arena_alloc((g_func_cnt + 1) * sizeof(i64)) as *i64
    var exp_cnt: i64 = 0
    var fi: i64 = 0
    while fi < g_func_cnt {
        if g_funcs[fi].defined != 0 && g_funcs[fi].is_exported != 0 && g_funcs[fi].name_len > 0 && g_funcs[fi].name_ptr != null {
            exp_fns[exp_cnt] = fi
            exp_cnt += 1
        }
        fi += 1
    }

    // Split explicit sym@VER / sym@@VER overrides and resolve @@ defaults from host Linux .so files
    var base_syms = arena_alloc((g_ext_fn_cnt + 1) * sizeof(*u8)) as **u8
    var sym_vers  = arena_alloc((g_ext_fn_cnt + 1) * sizeof(*u8)) as **u8
    var ei: i64 = 0
    while ei < g_ext_fn_cnt {
        let raw = g_ext_fns[ei].sym_name
        var at_pos: i64 = -1
        var k: i64 = 0
        while raw[k] != 0 {
            if raw[k] == ('@' as u8) {
                at_pos = k
                break
            }
            k += 1
        }
        if at_pos > 0 {
            base_syms[ei] = str_dup_cstr(raw, at_pos)
            var vp = at_pos + 1
            if raw[vp] == ('@' as u8) { vp += 1 }
            let vlen = cstr_len(raw + vp)
            if vlen > 0 {
                sym_vers[ei] = str_dup_cstr(raw + vp, vlen)
            } else {
                sym_vers[ei] = null as *u8
            }
        } else {
            base_syms[ei] = raw
            sym_vers[ei] = null as *u8
        }
        ei += 1
    }

    if g_target_os == OS_LINUX && g_ext_fn_cnt > 0 && host_default_os() == OS_LINUX && g_target_arch == host_arch() {
        var ld_cache_len: i64 = 0
        let ld_cache = read_file_into("/etc/ld.so.cache", &ld_cache_len)
        var li_v: i64 = 0
        while li_v < g_ext_lib_cnt {
            var has_unres = false
            var check_ei: i64 = 0
            while check_ei < g_ext_fn_cnt {
                if g_ext_fns[check_ei].lib_idx == li_v && sym_vers[check_ei] == null {
                    has_unres = true
                    break
                }
                check_ei += 1
            }
            if has_unres {
                var so_len: i64 = 0
                let so = elf_open_host_so(g_ext_libs[li_v].name, e_machine, ld_cache, ld_cache_len, &so_len)
                if so != null {
                    elf_resolve_so_versions(so, so_len, li_v, base_syms, sym_vers)
                }
            }
            li_v += 1
        }
    }

    // Build .dynstr
    var dynstr: Buf
    buf_init(&dynstr, 65536)
    buf_u8(&dynstr, 0) // index 0 = empty string

    var li: i64 = 0
    while li < g_ext_lib_cnt {
        g_ext_libs[li].dynstr_off = dynstr.len
        buf_cstr(&dynstr, g_ext_libs[li].name)
        li += 1
    }

    var soname_off: i64 = 0
    if is_shared {
        soname_off = dynstr.len
        if g_soname != null {
            buf_cstr(&dynstr, g_soname)
        } else {
            buf_cstr(&dynstr, elf_basename(out_path))
        }
    }

    var fn_name_offs: *i64 = arena_alloc((g_ext_fn_cnt + 1) * sizeof(i64)) as *i64
    ei = 0
    while ei < g_ext_fn_cnt {
        fn_name_offs[ei] = dynstr.len
        buf_cstr(&dynstr, base_syms[ei])
        ei += 1
    }

    var exp_name_offs: *i64 = arena_alloc((exp_cnt + 1) * sizeof(i64)) as *i64
    var xi: i64 = 0
    while xi < exp_cnt {
        let f = &g_funcs[exp_fns[xi]]
        exp_name_offs[xi] = dynstr.len
        buf_bytes(&dynstr, f.name_ptr, f.name_len)
        buf_u8(&dynstr, 0)
        xi += 1
    }

    // Group needed symbol versions by library and append version strings to .dynstr
    var sym_ver_ndx = arena_alloc((g_ext_fn_cnt + 1) * sizeof(i64)) as *i64
    ei = 0
    while ei < g_ext_fn_cnt {
        sym_ver_ndx[ei] = 1 // VER_NDX_GLOBAL (unversioned)
        ei += 1
    }
    var vaux = arena_alloc((g_ext_fn_cnt + 1) * sizeof(ElfVernauxRec)) as *ElfVernauxRec
    var lib_vstart = arena_alloc((g_ext_lib_cnt + 1) * sizeof(i64)) as *i64
    var lib_vcnt   = arena_alloc((g_ext_lib_cnt + 1) * sizeof(i64)) as *i64
    var vaux_cnt: i64 = 0
    var next_ver_ndx: i64 = 2
    var verneed_cnt: i64 = 0
    li = 0
    while li < g_ext_lib_cnt {
        lib_vstart[li] = vaux_cnt
        var cnt: i64 = 0
        ei = 0
        while ei < g_ext_fn_cnt {
            if g_ext_fns[ei].lib_idx == li && sym_vers[ei] != null {
                let vn = sym_vers[ei]
                var found_ndx: i64 = 0
                var vi = lib_vstart[li]
                while vi < vaux_cnt {
                    if cstr_eq(vaux[vi].ver_name, vn) {
                        found_ndx = vaux[vi].ver_ndx
                        break
                    }
                    vi += 1
                }
                if found_ndx != 0 {
                    sym_ver_ndx[ei] = found_ndx
                } else {
                    let vn_off = dynstr.len
                    buf_cstr(&dynstr, vn)
                    vaux[vaux_cnt].lib_idx = li
                    vaux[vaux_cnt].ver_name = vn
                    vaux[vaux_cnt].dynstr_off = vn_off
                    vaux[vaux_cnt].hash = elf_sysv_hash(vn, cstr_len(vn))
                    vaux[vaux_cnt].ver_ndx = next_ver_ndx
                    sym_ver_ndx[ei] = next_ver_ndx
                    next_ver_ndx += 1
                    vaux_cnt += 1
                    cnt += 1
                }
            }
            ei += 1
        }
        lib_vcnt[li] = cnt
        if cnt > 0 { verneed_cnt += 1 }
        li += 1
    }
    let has_versym = verneed_cnt > 0

    var phnum: i64 = 6 // PT_PHDR, PT_INTERP, PT_LOAD RX, PT_LOAD RW, PT_DYNAMIC, PT_GNU_STACK
    if is_shared {
        phnum = 4      // PT_LOAD RX, PT_LOAD RW, PT_DYNAMIC, PT_GNU_STACK
    }
    let hdr_sz: i64 = 64 + phnum * 56

    // Dynamic linker path (executables only)
    var interp_str = "/lib64/ld-linux-x86-64.so.2"
    if is_android {
        interp_str = "/system/bin/linker64"
    } else if is_arm64 {
        interp_str = "/lib/ld-linux-aarch64.so.1"
    }
    var interp_off: i64 = hdr_sz
    var interp_len: i64 = 0
    if !is_shared {
        interp_len = cstr_len(interp_str) + 1
    }

    // RX segment layout (starting from file offset 0, vaddr vaddr_base)
    let dynstr_off = align_up(interp_off + interp_len, 8)
    let dynsym_off = align_up(dynstr_off + dynstr.len, 8)
    let dynsym_cnt = 1 + g_ext_fn_cnt + exp_cnt // 0=STN_UNDEF, 1..ext=imports, ext+1..=exports
    let dynsym_sz  = dynsym_cnt * 24

    // Populated SysV .hash: nbucket(4) + nchain(4) + bucket[nbucket] + chain[dynsym_cnt]
    var nbucket: i64 = 1
    if exp_cnt > 0 {
        nbucket = exp_cnt | 1
    }
    let hash_off = align_up(dynsym_off + dynsym_sz, 4)
    let hash_sz  = (2 + nbucket + dynsym_cnt) * 4

    // Optional .gnu.version + .gnu.version_r for versioned symbol imports
    var versym_off: i64 = 0
    var versym_sz: i64 = 0
    var verneed_off: i64 = 0
    var verneed_sz: i64 = 0
    var after_ver = hash_off + hash_sz
    if has_versym {
        versym_off  = align_up(hash_off + hash_sz, 2)
        versym_sz   = dynsym_cnt * 2
        verneed_off = align_up(versym_off + versym_sz, 8)
        verneed_sz  = (verneed_cnt + vaux_cnt) * 16
        after_ver   = verneed_off + verneed_sz
    }

    // .rela.dyn: g_ext_fn_cnt entries * 24 bytes (GLOB_DAT)
    let rela_off = align_up(after_ver, 8)
    let rela_sz  = g_ext_fn_cnt * 24

    var text_align: i64 = 16
    if is_arm64 && (g_cpu_feats & ARM_FEAT_LSE) == 0 { text_align = 4096 }
    let text_off = align_up(rela_off + rela_sz, text_align)
    let ro_off   = align_up(text_off + g_code.len, 16)
    let rx_end   = ro_off + g_rodata.len

    // RW segment layout
    let rw_file_off = align_up(rx_end, 4096)
    var rw_vaddr = vaddr_base + rw_file_off
    if page_align > 4096 {
        rw_vaddr = vaddr_base + rw_file_off + page_align
    }

    // Exact .dynamic entry count:
    //   g_ext_lib_cnt DT_NEEDED + [1 DT_SONAME] + 5 core tags + [3 RELA tags] + [3 VER tags] + 3 flags + 1 DT_NULL
    var dyn_cnt: i64 = g_ext_lib_cnt + 5 + 3 + 1
    if is_shared        { dyn_cnt += 1 }
    if g_ext_fn_cnt > 0 { dyn_cnt += 3 }
    if has_versym       { dyn_cnt += 3 }
    let dyn_sz     = dyn_cnt * 16
    let dyn_off_rw: i64 = 0

    let got_off_rw = align_up(dyn_off_rw + dyn_sz, 8)
    let got_sz     = g_ext_fn_cnt * 8

    let data_off_rw = align_up(got_off_rw + got_sz, 128)
    let data_len    = g_data_buf.len
    let rw_filesz   = data_off_rw + data_len

    let bss_off_rw = align_up(rw_filesz, 128)
    var bss_sz     = align_up(g_bss_size, 128)
    if bss_sz < 4096 { bss_sz = 4096 }
    let rw_memsz   = bss_off_rw + bss_sz

    let text_vaddr = vaddr_base + text_off
    let ro_vaddr   = vaddr_base + ro_off
    let dyn_vaddr  = rw_vaddr + dyn_off_rw
    let got_vaddr  = rw_vaddr + got_off_rw
    let data_vaddr = rw_vaddr + data_off_rw
    let bss_vaddr  = rw_vaddr + bss_off_rw
    var entry_vaddr: i64 = text_vaddr
    if is_shared {
        entry_vaddr = 0
    }

    elf_patch_relocs(text_vaddr, ro_vaddr, data_vaddr, bss_vaddr, got_vaddr)

    // Populate SysV hash buckets & chains for defined @export symbols
    var buckets: *i64 = arena_alloc(nbucket * sizeof(i64)) as *i64
    var chains: *i64  = arena_alloc(dynsym_cnt * sizeof(i64)) as *i64
    mem_zero(buckets as *u8, nbucket * sizeof(i64))
    mem_zero(chains as *u8, dynsym_cnt * sizeof(i64))
    xi = 0
    while xi < exp_cnt {
        let f = &g_funcs[exp_fns[xi]]
        let sym_idx = 1 + g_ext_fn_cnt + xi
        let h = elf_sysv_hash(f.name_ptr, f.name_len)
        let b = h % nbucket
        chains[sym_idx] = buckets[b]
        buckets[b] = sym_idx
        xi += 1
    }

    var out: Buf
    buf_init(&out, rw_file_off + rw_filesz + 4096)
    elf_write_ehdr(&out, e_type, e_machine, entry_vaddr, phnum)

    if !is_shared {
        // 1. PT_PHDR (6) - required by Bionic & glibc on PIE executables to compute load bias
        elf_write_phdr(&out, 6 | (4 << 32), 0x40, vaddr_base + 0x40, phnum * 56, phnum * 56)
        elf_phdr_align(&out, 8)
        // 2. PT_INTERP (3)
        elf_write_phdr(&out, 3 | (4 << 32), interp_off, vaddr_base + interp_off, interp_len, interp_len)
        elf_phdr_align(&out, 1)
    }
    // PT_LOAD RX (1)
    elf_write_phdr(&out, 1 | (5 << 32), 0, vaddr_base, rx_end, rx_end)
    elf_phdr_align(&out, page_align)
    // PT_LOAD RW (1)
    elf_write_phdr(&out, 1 | (6 << 32), rw_file_off, rw_vaddr, rw_filesz, rw_memsz)
    elf_phdr_align(&out, page_align)
    // PT_DYNAMIC (2)
    elf_write_phdr(&out, 2 | (6 << 32), rw_file_off + dyn_off_rw, dyn_vaddr, dyn_sz, dyn_sz)
    elf_phdr_align(&out, 8)
    // PT_GNU_STACK (0x6474E551): PF_R | PF_W
    elf_write_phdr(&out, 0x6474E551 | (6 << 32), 0, 0, 0, 0)
    elf_phdr_align(&out, 16)

    // .interp (executables only)
    if !is_shared {
        buf_cstr(&out, interp_str)
    }

    // .dynstr
    buf_zeros(&out, dynstr_off - out.len)
    buf_bytes(&out, dynstr.data, dynstr.len)

    // .dynsym
    buf_zeros(&out, dynsym_off - out.len)
    buf_zeros(&out, 24) // entry 0: STN_UNDEF
    ei = 0
    while ei < g_ext_fn_cnt {
        buf_u32(&out, fn_name_offs[ei]) // st_name
        buf_u8(&out, 0x12)              // (STB_GLOBAL << 4) | STT_FUNC
        buf_u8(&out, 0)                 // STV_DEFAULT
        buf_u16(&out, 0)                // SHN_UNDEF
        buf_u64(&out, 0)                // st_value
        buf_u64(&out, 0)                // st_size
        ei += 1
    }
    xi = 0
    while xi < exp_cnt {
        let f = &g_funcs[exp_fns[xi]]
        buf_u32(&out, exp_name_offs[xi])            // st_name
        buf_u8(&out, 0x12)                          // (STB_GLOBAL << 4) | STT_FUNC
        buf_u8(&out, 0)                             // STV_DEFAULT
        buf_u16(&out, 1)                            // .text section index = 1
        buf_u64(&out, text_vaddr + f.code_off)      // st_value
        buf_u64(&out, f.code_size)                  // st_size
        xi += 1
    }

    // .hash (SysV)
    buf_zeros(&out, hash_off - out.len)
    buf_u32(&out, nbucket)
    buf_u32(&out, dynsym_cnt)
    var bi: i64 = 0
    while bi < nbucket {
        buf_u32(&out, buckets[bi])
        bi += 1
    }
    var ci: i64 = 0
    while ci < dynsym_cnt {
        buf_u32(&out, chains[ci])
        ci += 1
    }

    if has_versym {
        // .gnu.version (SHT_GNU_versym): 1 u16 entry per .dynsym symbol
        buf_zeros(&out, versym_off - out.len)
        buf_u16(&out, 0) // index 0: STN_UNDEF -> VER_NDX_LOCAL
        ei = 0
        while ei < g_ext_fn_cnt {
            buf_u16(&out, sym_ver_ndx[ei])
            ei += 1
        }
        xi = 0
        while xi < exp_cnt {
            buf_u16(&out, 1) // @export symbols -> VER_NDX_GLOBAL
            xi += 1
        }

        // .gnu.version_r (SHT_GNU_verneed): Elf64_Verneed + Elf64_Vernaux per library
        buf_zeros(&out, verneed_off - out.len)
        var vn_emitted: i64 = 0
        li = 0
        while li < g_ext_lib_cnt {
            let vc = lib_vcnt[li]
            if vc > 0 {
                vn_emitted += 1
                var vn_next: i64 = 0
                if vn_emitted < verneed_cnt {
                    vn_next = (1 + vc) * 16
                }
                buf_u16(&out, 1)                         // vn_version = VER_NEED_CURRENT
                buf_u16(&out, vc)                        // vn_cnt
                buf_u32(&out, g_ext_libs[li].dynstr_off) // vn_file
                buf_u32(&out, 16)                        // vn_aux
                buf_u32(&out, vn_next)                   // vn_next

                let vstart = lib_vstart[li]
                var vi: i64 = 0
                while vi < vc {
                    let va = &vaux[vstart + vi]
                    var vna_next: i64 = 0
                    if vi + 1 < vc { vna_next = 16 }
                    buf_u32(&out, va.hash)       // vna_hash
                    buf_u16(&out, 0)             // vna_flags
                    buf_u16(&out, va.ver_ndx)    // vna_other
                    buf_u32(&out, va.dynstr_off) // vna_name
                    buf_u32(&out, vna_next)      // vna_next
                    vi += 1
                }
            }
            li += 1
        }
    }

    // .rela.dyn (R_X86_64_GLOB_DAT / R_AARCH64_GLOB_DAT)
    buf_zeros(&out, rela_off - out.len)
    ei = 0
    while ei < g_ext_fn_cnt {
        buf_u64(&out, got_vaddr + ei * 8)                  // r_offset
        let r_info = ((ei + 1) << 32) | glob_dat_reloc     // sym index (1-based) | GLOB_DAT
        buf_u64(&out, r_info)                              // r_info
        buf_u64(&out, 0)                                   // r_addend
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
        buf_u64(&out, 1)                                   // DT_NEEDED
        buf_u64(&out, g_ext_libs[li].dynstr_off)
        li += 1
    }
    if is_shared {
        buf_u64(&out, 14); buf_u64(&out, soname_off)       // DT_SONAME
    }
    buf_u64(&out, 4);  buf_u64(&out, vaddr_base + hash_off)   // DT_HASH
    buf_u64(&out, 5);  buf_u64(&out, vaddr_base + dynstr_off) // DT_STRTAB
    buf_u64(&out, 6);  buf_u64(&out, vaddr_base + dynsym_off) // DT_SYMTAB
    buf_u64(&out, 10); buf_u64(&out, dynstr.len)              // DT_STRSZ
    buf_u64(&out, 11); buf_u64(&out, 24)                      // DT_SYMENT
    if g_ext_fn_cnt > 0 {
        buf_u64(&out, 7); buf_u64(&out, vaddr_base + rela_off) // DT_RELA
        buf_u64(&out, 8); buf_u64(&out, rela_sz)               // DT_RELASZ
        buf_u64(&out, 9); buf_u64(&out, 24)                    // DT_RELAENT
    }
    if has_versym {
        buf_u64(&out, 0x6FFFFFF0); buf_u64(&out, vaddr_base + versym_off)  // DT_VERSYM
        buf_u64(&out, 0x6FFFFFFE); buf_u64(&out, vaddr_base + verneed_off) // DT_VERNEED
        buf_u64(&out, 0x6FFFFFFF); buf_u64(&out, verneed_cnt)              // DT_VERNEEDNUM
    }
    var flags1: i64 = 1 // DF_1_NOW
    if is_pie && !is_shared {
        flags1 = flags1 | 0x08000000 // DF_1_PIE
    }
    buf_u64(&out, 24);         buf_u64(&out, 0)      // DT_BIND_NOW
    buf_u64(&out, 30);         buf_u64(&out, 8)      // DT_FLAGS = DF_BIND_NOW
    buf_u64(&out, 0x6FFFFFFB); buf_u64(&out, flags1) // DT_FLAGS_1
    buf_u64(&out, 0);          buf_u64(&out, 0)      // DT_NULL

    // .got
    buf_zeros(&out, (rw_file_off + got_off_rw) - out.len)
    buf_zeros(&out, got_sz)

    // .data
    buf_zeros(&out, (rw_file_off + data_off_rw) - out.len)
    buf_bytes(&out, g_data_buf.data, data_len)

    var lay: ElfSecLayout
    mem_zero((&lay) as *u8, sizeof(ElfSecLayout))
    lay.text_off     = text_off
    lay.text_vaddr   = text_vaddr
    lay.text_sz      = g_code.len
    lay.ro_off       = ro_off
    lay.ro_vaddr     = ro_vaddr
    lay.ro_sz        = g_rodata.len
    lay.data_off     = rw_file_off + data_off_rw
    lay.data_vaddr   = data_vaddr
    lay.data_sz      = data_len
    lay.bss_off      = rw_file_off + rw_filesz
    lay.bss_vaddr    = bss_vaddr
    lay.bss_sz       = bss_sz
    lay.is_dynamic   = 1
    lay.interp_off   = interp_off
    lay.interp_vaddr = vaddr_base + interp_off
    lay.interp_sz    = interp_len
    lay.dynstr_off   = dynstr_off
    lay.dynstr_vaddr = vaddr_base + dynstr_off
    lay.dynstr_sz    = dynstr.len
    lay.dynsym_off   = dynsym_off
    lay.dynsym_vaddr = vaddr_base + dynsym_off
    lay.dynsym_sz    = dynsym_sz
    lay.hash_off     = hash_off
    lay.hash_vaddr   = vaddr_base + hash_off
    lay.hash_sz      = hash_sz
    if has_versym {
        lay.versym_off    = versym_off
        lay.versym_vaddr  = vaddr_base + versym_off
        lay.versym_sz     = versym_sz
        lay.verneed_off   = verneed_off
        lay.verneed_vaddr = vaddr_base + verneed_off
        lay.verneed_sz    = verneed_sz
        lay.verneed_cnt   = verneed_cnt
    }
    lay.rela_off     = rela_off
    lay.rela_vaddr   = vaddr_base + rela_off
    lay.rela_sz      = rela_sz
    lay.dyn_off      = rw_file_off + dyn_off_rw
    lay.dyn_vaddr    = dyn_vaddr
    lay.dyn_sz       = dyn_sz
    lay.got_off      = rw_file_off + got_off_rw
    lay.got_vaddr    = got_vaddr
    lay.got_sz       = got_sz
    elf_append_sections(&out, &lay)

    write_file_buf(out_path, &out, MODE_EXEC)
}

fn emit_elf64(out_path: *u8) {
    if g_emit_shared != 0 || g_ext_fn_cnt > 0 || g_target_os == OS_ANDROID {
        emit_elf64_dynamic(out_path)
    } else {
        emit_elf64_static(out_path)
    }
}
