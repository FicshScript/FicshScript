// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// =============================================================================
// FicshScript Compiler (ficshc) — Native Mach-O 64-bit Emitter (macOS)
// =============================================================================
// Zero external linker, zero external codesign! Emits:
//   - x86_64-macos  (CPU_TYPE_X86_64, PAGE_SZ = 4KB)  MH_EXECUTE & MH_DYLIB
//   - aarch64-macos (CPU_TYPE_ARM64,  PAGE_SZ = 16KB) MH_EXECUTE & MH_DYLIB
//   - Modern LC_DYLD_CHAINED_FIXUPS (DYLD_CHAINED_PTR_64_OFFSET, zero __stubs!)
//   - Compact prefix-compressed LC_DYLD_EXPORTS_TRIE
//   - Leading-'_' Darwin symbol table (LC_SYMTAB + LC_DYSYMTAB)
//   - LC_BUILD_VERSION (macOS 14.4 -> public os_sync_wait_on_address!)
//   - Deterministic LC_UUID + ad-hoc SHA-256 LC_CODE_SIGNATURE (4KB pages,
//     constant sign-id -> bit-for-bit reproducible stage2 == stage3!)
// =============================================================================

const MH_MAGIC_64               = 0xFEEDFACF
const CPU_TYPE_X86_64           = 0x01000007
const CPU_SUBTYPE_X86_64_ALL    = 3
const CPU_TYPE_ARM64            = 0x0100000C
const CPU_SUBTYPE_ARM64_ALL     = 0

const MH_EXECUTE                = 2
const MH_DYLIB                  = 6
const MH_FLAGS_EXE              = 0x00200085 // NOUNDEFS | DYLDLINK | TWOLEVEL | PIE
const MH_FLAGS_DYLIB            = 0x00100085 // NOUNDEFS | DYLDLINK | TWOLEVEL | NO_REEXPORTED_DYLIBS

const LC_SYMTAB                 = 0x00000002
const LC_DYSYMTAB               = 0x0000000B
const LC_LOAD_DYLIB             = 0x0000000C
const LC_ID_DYLIB               = 0x0000000D
const LC_LOAD_DYLINKER          = 0x0000000E
const LC_SEGMENT_64             = 0x00000019
const LC_UUID                   = 0x0000001B
const LC_CODE_SIGNATURE         = 0x0000001D
const LC_BUILD_VERSION          = 0x00000032
const LC_MAIN                   = 0x80000028
const LC_DYLD_EXPORTS_TRIE      = 0x80000033
const LC_DYLD_CHAINED_FIXUPS    = 0x80000034

const MACHO_PLATFORM_MACOS      = 1
const MACHO_MINOS_14_4          = 0x000E0400 // macOS 14.4.0

const CSMAGIC_EMBEDDED_SIG      = 0xFADE0CC0
const CSMAGIC_CODEDIRECTORY     = 0xFADE0C02
const CS_CD_VERSION             = 0x00020400
const CS_CD_FLAGS_ADHOC         = 0x00020002 // CS_ADHOC | CS_LINKER_SIGNED

fn macho_be32(b: *Buf, v: i64) {
    buf_u8(b, (v >> 24) & 0xFF)
    buf_u8(b, (v >> 16) & 0xFF)
    buf_u8(b, (v >> 8) & 0xFF)
    buf_u8(b, v & 0xFF)
}

fn macho_be64(b: *Buf, v: i64) {
    macho_be32(b, (v >> 32) & 0xFFFFFFFF)
    macho_be32(b, v & 0xFFFFFFFF)
}

fn macho_str16(b: *Buf, s: *u8) {
    var i: i64 = 0
    while i < 16 && s[i] != 0 {
        buf_u8(b, s[i] as i64)
        i += 1
    }
    while i < 16 {
        buf_u8(b, 0)
        i += 1
    }
}

fn macho_uleb_len(val: u64) -> i64 {
    var v = val
    var n: i64 = 1
    while v >= (0x80 as u64) {
        v = v >> (7 as u64)
        n += 1
    }
    return n
}

fn macho_uleb(b: *Buf, val: u64) {
    var v = val
    while true {
        var byte = (v & (0x7F as u64)) as i64
        v = v >> (7 as u64)
        if v != (0 as u64) {
            byte = byte | 0x80
        }
        buf_u8(b, byte)
        if v == (0 as u64) {
            break
        }
    }
}

fn macho_write_seg(out: *Buf, name: *u8, vmaddr: i64, vmsize: i64, fileoff: i64, filesize: i64, maxprot: i64, initprot: i64, nsects: i64, flags: i64) -> i64 {
    let off = out.len
    buf_u32(out, LC_SEGMENT_64)
    buf_u32(out, 72 + nsects * 80)
    macho_str16(out, name)
    buf_u64(out, vmaddr)
    buf_u64(out, vmsize)
    buf_u64(out, fileoff)
    buf_u64(out, filesize)
    buf_u32(out, maxprot)
    buf_u32(out, initprot)
    buf_u32(out, nsects)
    buf_u32(out, flags)
    return off
}

fn macho_write_sect(out: *Buf, sectname: *u8, segname: *u8, addr: i64, size: i64, offset: i64, align_log2: i64, flags: i64) {
    macho_str16(out, sectname)
    macho_str16(out, segname)
    buf_u64(out, addr)
    buf_u64(out, size)
    buf_u32(out, offset)
    buf_u32(out, align_log2)
    buf_u32(out, 0) // reloff
    buf_u32(out, 0) // nreloc
    buf_u32(out, flags)
    buf_u32(out, 0) // reserved1
    buf_u32(out, 0) // reserved2
    buf_u32(out, 0) // reserved3
}

fn macho_write_dylib_cmd(out: *Buf, cmd: i64, path: *u8, ts: i64) {
    let plen = cstr_len(path) + 1
    let cmdsz = align_up(24 + plen, 8)
    buf_u32(out, cmd)
    buf_u32(out, cmdsz)
    buf_u32(out, 24)         // name.offset
    buf_u32(out, ts)         // timestamp
    buf_u32(out, 0x00010000) // current_version = 1.0.0
    buf_u32(out, 0x00010000) // compatibility_version = 1.0.0
    buf_cstr(out, path)
    buf_zeros(out, cmdsz - (24 + plen))
}

// =============================================================================
// Compact Prefix-Compressed Exports Trie (LC_DYLD_EXPORTS_TRIE)
// =============================================================================
struct MachoTrieNode {
    label_ptr: *u8,
    label_len: i64,
    is_terminal: i64,
    sym_off: i64,
    first_child: i64,
    next_sib: i64,
    trie_off: i64,
}

var g_mt_nodes: *MachoTrieNode = 0
var g_mt_cnt: i64 = 0
var g_mt_cap: i64 = 0

fn mt_new_node(lbl: *u8, lbl_len: i64) -> i64 {
    if g_mt_cnt >= g_mt_cap {
        let ncap = g_mt_cap * 2
        let nn = arena_alloc(ncap * sizeof(MachoTrieNode)) as *MachoTrieNode
        mem_copy(nn as *u8, g_mt_nodes as *u8, g_mt_cnt * sizeof(MachoTrieNode))
        g_mt_nodes = nn
        g_mt_cap = ncap
    }
    let idx = g_mt_cnt
    g_mt_cnt += 1
    g_mt_nodes[idx].label_ptr = lbl
    g_mt_nodes[idx].label_len = lbl_len
    g_mt_nodes[idx].is_terminal = 0
    g_mt_nodes[idx].sym_off = 0
    g_mt_nodes[idx].first_child = -1
    g_mt_nodes[idx].next_sib = -1
    g_mt_nodes[idx].trie_off = 0
    return idx
}

fn mt_insert(root: i64, name: *u8, nlen: i64, sym_off: i64) {
    var cur = root
    var pos: i64 = 0
    while pos < nlen {
        let ch = name[pos]
        // Find child matching ch in sorted sibling list
        var prev: i64 = -1
        var child = g_mt_nodes[cur].first_child
        while child >= 0 && g_mt_nodes[child].label_ptr[0] < ch {
            prev = child
            child = g_mt_nodes[child].next_sib
        }
        if child >= 0 && g_mt_nodes[child].label_ptr[0] == ch {
            cur = child
        } else {
            let nc = mt_new_node(name + pos, 1)
            g_mt_nodes[nc].next_sib = child
            if prev < 0 {
                g_mt_nodes[cur].first_child = nc
            } else {
                g_mt_nodes[prev].next_sib = nc
            }
            cur = nc
        }
        pos += 1
    }
    g_mt_nodes[cur].is_terminal = 1
    g_mt_nodes[cur].sym_off = sym_off
}

// Compress non-terminal single-child chains into compact radix edges
fn mt_compress(node: i64) {
    var c = g_mt_nodes[node].first_child
    while c >= 0 {
        while g_mt_nodes[c].is_terminal == 0 &&
              g_mt_nodes[c].first_child >= 0 &&
              g_mt_nodes[g_mt_nodes[c].first_child].next_sib < 0 {
            let gc = g_mt_nodes[c].first_child
            let nl = g_mt_nodes[c].label_len + g_mt_nodes[gc].label_len
            let nb = arena_alloc(nl + 1)
            mem_copy(nb, g_mt_nodes[c].label_ptr, g_mt_nodes[c].label_len)
            mem_copy(nb + g_mt_nodes[c].label_len, g_mt_nodes[gc].label_ptr, g_mt_nodes[gc].label_len)
            nb[nl] = 0 as u8
            g_mt_nodes[c].label_ptr = nb
            g_mt_nodes[c].label_len = nl
            g_mt_nodes[c].is_terminal = g_mt_nodes[gc].is_terminal
            g_mt_nodes[c].sym_off = g_mt_nodes[gc].sym_off
            g_mt_nodes[c].first_child = g_mt_nodes[gc].first_child
        }
        mt_compress(c)
        c = g_mt_nodes[c].next_sib
    }
}

// Compute serialized size of a single node using current child trie_off values
fn mt_node_size(idx: i64) -> i64 {
    var sz: i64 = 0
    if g_mt_nodes[idx].is_terminal != 0 {
        // flags (0 -> 1 byte) + uleb(sym_off)
        let tlen = 1 + macho_uleb_len(g_mt_nodes[idx].sym_off as u64)
        sz += macho_uleb_len(tlen as u64) + tlen
    } else {
        sz += 1 // terminal size = 0
    }
    sz += 1 // child_count (u8)
    var c = g_mt_nodes[idx].first_child
    while c >= 0 {
        sz += g_mt_nodes[c].label_len + 1 // edge label + NUL
        sz += macho_uleb_len(g_mt_nodes[c].trie_off as u64)
        c = g_mt_nodes[c].next_sib
    }
    return sz
}

fn mt_collect_dfs(idx: i64, order: *i64, cnt: *i64) {
    order[cnt[0]] = idx
    cnt[0] = cnt[0] + 1
    var c = g_mt_nodes[idx].first_child
    while c >= 0 {
        mt_collect_dfs(c, order, cnt)
        c = g_mt_nodes[c].next_sib
    }
}

fn macho_build_exports_trie(out: *Buf, exp_fns: *i64, exp_cnt: i64, text_off: i64) {
    g_mt_cap = 256
    g_mt_nodes = arena_alloc(g_mt_cap * sizeof(MachoTrieNode)) as *MachoTrieNode
    g_mt_cnt = 0

    let root = mt_new_node("", 0)
    var i: i64 = 0
    while i < exp_cnt {
        let f = &g_funcs[exp_fns[i]]
        let full_len = f.name_len + 1
        let nm = arena_alloc(full_len + 1)
        nm[0] = '_' as u8
        mem_copy(nm + 1, f.name_ptr, f.name_len)
        nm[full_len] = 0 as u8
        mt_insert(root, nm, full_len, text_off + f.code_off)
        i += 1
    }
    mt_compress(root)

    // Flatten reachable nodes in DFS order (root first -> offset 0)
    var order = arena_alloc((g_mt_cnt + 1) * sizeof(i64)) as *i64
    var ord_cnt: i64 = 0
    mt_collect_dfs(root, order, &ord_cnt)

    // Fixed-point layout pass (converges in 2..4 iterations)
    var iter: i64 = 0
    while iter < 16 {
        var cur_off: i64 = 0
        var changed: i64 = 0
        var k: i64 = 0
        while k < ord_cnt {
            let n = order[k]
            if g_mt_nodes[n].trie_off != cur_off {
                g_mt_nodes[n].trie_off = cur_off
                changed = 1
            }
            cur_off += mt_node_size(n)
            k += 1
        }
        if changed == 0 {
            break
        }
        iter += 1
    }

    // Emit finalized trie bytes
    var k: i64 = 0
    while k < ord_cnt {
        let n = order[k]
        if g_mt_nodes[n].is_terminal != 0 {
            let tlen = 1 + macho_uleb_len(g_mt_nodes[n].sym_off as u64)
            macho_uleb(out, tlen as u64)
            buf_u8(out, 0) // EXPORT_SYMBOL_FLAGS_KIND_REGULAR
            macho_uleb(out, g_mt_nodes[n].sym_off as u64)
        } else {
            buf_u8(out, 0)
        }
        var ccnt: i64 = 0
        var c = g_mt_nodes[n].first_child
        while c >= 0 {
            ccnt += 1
            c = g_mt_nodes[c].next_sib
        }
        buf_u8(out, ccnt)
        c = g_mt_nodes[n].first_child
        while c >= 0 {
            buf_bytes(out, g_mt_nodes[c].label_ptr, g_mt_nodes[c].label_len)
            buf_u8(out, 0)
            macho_uleb(out, g_mt_nodes[c].trie_off as u64)
            c = g_mt_nodes[c].next_sib
        }
        k += 1
    }
    buf_align(out, 8)
}

fn macho_is_libsystem(name: *u8) -> bool {
    if cstr_eq(name, "/usr/lib/libSystem.B.dylib") { return true }
    if cstr_eq(name, "libSystem.B.dylib")          { return true }
    if cstr_eq(name, "/usr/lib/libSystem.dylib")   { return true }
    if cstr_eq(name, "libSystem.dylib")            { return true }
    return false
}

fn emit_macho64(out_path: *u8) {
    let is_shared = g_emit_shared != 0
    let is_arm64  = g_target_arch == ARCH_AARCH64

    var cputype: i64 = CPU_TYPE_X86_64
    var cpusubtype: i64 = CPU_SUBTYPE_X86_64_ALL
    var page_sz: i64 = 0x1000 // 4KB on x86_64-macos
    if is_arm64 {
        cputype = CPU_TYPE_ARM64
        cpusubtype = CPU_SUBTYPE_ARM64_ALL
        page_sz = 0x4000 // 16KB on aarch64-macos (Apple Silicon)
    }

    var filetype: i64 = MH_EXECUTE
    var mh_flags: i64 = MH_FLAGS_EXE
    if is_shared {
        filetype = MH_DYLIB
        mh_flags = MH_FLAGS_DYLIB
    }

    // Resolve dylib ordinals: ordinal 1 is ALWAYS /usr/lib/libSystem.B.dylib
    var dylib_paths = arena_alloc((g_ext_lib_cnt + 2) * sizeof(*u8)) as **u8
    var lib_ords = arena_alloc((g_ext_lib_cnt + 1) * sizeof(i64)) as *i64
    dylib_paths[0] = "/usr/lib/libSystem.B.dylib"
    var dylib_cnt: i64 = 1

    var li: i64 = 0
    while li < g_ext_lib_cnt {
        let nm = g_ext_libs[li].name
        if macho_is_libsystem(nm) {
            lib_ords[li] = 1
        } else {
            var found: i64 = -1
            var di: i64 = 1
            while di < dylib_cnt {
                if cstr_eq(dylib_paths[di], nm) {
                    found = di + 1
                    break
                }
                di += 1
            }
            if found < 0 {
                dylib_paths[dylib_cnt] = nm
                dylib_cnt += 1
                found = dylib_cnt
            }
            lib_ords[li] = found
        }
        li += 1
    }

    // Install name for MH_DYLIB (--soname / --install-name override or @loader_path/<basename>)
    var id_name: *u8 = ""
    if is_shared {
        if g_soname != null {
            id_name = g_soname
        } else {
            let base = elf_basename(out_path)
            let pfx = "@loader_path/"
            let pfx_len = cstr_len(pfx)
            let blen = cstr_len(base)
            let buf_nm = arena_alloc(pfx_len + blen + 1)
            mem_copy(buf_nm, pfx, pfx_len)
            mem_copy(buf_nm + pfx_len, base, blen)
            buf_nm[pfx_len + blen] = 0 as u8
            id_name = buf_nm
        }
    }

    // Segment & section counts
    let has_rodata = g_rodata.len > 0
    let has_dc     = g_ext_fn_cnt > 0
    let has_data   = g_data_buf.len > 0

    var text_nsects: i64 = 1
    if has_rodata { text_nsects = 2 }
    var data_nsects: i64 = 1 // __bss (always present)
    if has_data { data_nsects = 2 } // __data + __bss

    var seg_count: i64 = 3 // __TEXT, __DATA, __LINKEDIT
    if !is_shared { seg_count += 1 } // + __PAGEZERO
    if has_dc     { seg_count += 1 } // + __DATA_CONST

    var dc_seg_idx: i64 = 1
    if !is_shared { dc_seg_idx = 2 }

    // Precompute exact load command count (ncmds) and total byte size (sizeofcmds)
    var ncmds: i64 = 0
    var sizeofcmds: i64 = 0

    // Segments
    if !is_shared { ncmds += 1; sizeofcmds += 72 }                           // __PAGEZERO
    ncmds += 1; sizeofcmds += 72 + text_nsects * 80                          // __TEXT
    if has_dc     { ncmds += 1; sizeofcmds += 72 + 80 }                      // __DATA_CONST (__got)
    ncmds += 1; sizeofcmds += 72 + data_nsects * 80                          // __DATA
    ncmds += 1; sizeofcmds += 72                                             // __LINKEDIT

    // Fixed linkedit & metadata commands
    ncmds += 1; sizeofcmds += 16                                             // LC_DYLD_CHAINED_FIXUPS
    ncmds += 1; sizeofcmds += 16                                             // LC_DYLD_EXPORTS_TRIE
    ncmds += 1; sizeofcmds += 24                                             // LC_SYMTAB
    ncmds += 1; sizeofcmds += 80                                             // LC_DYSYMTAB
    if !is_shared {
        ncmds += 1; sizeofcmds += align_up(12 + cstr_len("/usr/lib/dyld") + 1, 8) // LC_LOAD_DYLINKER
    } else {
        ncmds += 1; sizeofcmds += align_up(24 + cstr_len(id_name) + 1, 8)    // LC_ID_DYLIB
    }
    ncmds += 1; sizeofcmds += 24                                             // LC_UUID
    ncmds += 1; sizeofcmds += 24                                             // LC_BUILD_VERSION
    if !is_shared {
        ncmds += 1; sizeofcmds += 24                                         // LC_MAIN
    }
    var di: i64 = 0
    while di < dylib_cnt {
        ncmds += 1; sizeofcmds += align_up(24 + cstr_len(dylib_paths[di]) + 1, 8) // LC_LOAD_DYLIB
        di += 1
    }
    ncmds += 1; sizeofcmds += 16                                             // LC_CODE_SIGNATURE

    // Compute exact virtual & file layout
    var text_vmaddr: i64 = 0x100000000
    if is_shared {
        text_vmaddr = 0
    }
    let text_off      = align_up(32 + sizeofcmds, 16)
    let ro_off        = align_up(text_off + g_code.len, 16)
    let text_raw_end  = ro_off + g_rodata.len
    let text_filesize = align_up(text_raw_end, page_sz)
    let text_vmsize   = text_filesize
    let text_vaddr    = text_vmaddr + text_off
    let ro_vaddr      = text_vmaddr + ro_off

    var cur_vmaddr  = text_vmaddr + text_vmsize
    var cur_fileoff = text_filesize

    var dc_vmaddr: i64 = cur_vmaddr
    var dc_fileoff: i64 = cur_fileoff
    var dc_filesize: i64 = 0
    var dc_vmsize: i64 = 0
    let got_sz = g_ext_fn_cnt * 8
    if has_dc {
        dc_filesize = align_up(got_sz, page_sz)
        dc_vmsize   = dc_filesize
        cur_vmaddr  += dc_vmsize
        cur_fileoff += dc_filesize
    }
    let got_vaddr = dc_vmaddr

    let data_vmaddr  = cur_vmaddr
    let data_fileoff = cur_fileoff
    let data_len     = g_data_buf.len
    let bss_off_seg  = align_up(data_len, 128)
    var bss_sz       = align_up(g_bss_size, 128)
    if bss_sz < 16 { bss_sz = 16 }
    var data_filesize: i64 = 0
    if has_data {
        data_filesize = align_up(data_len, page_sz)
    }
    var data_vmsize = align_up(bss_off_seg + bss_sz, page_sz)
    if data_vmsize < data_filesize { data_vmsize = data_filesize }
    if data_vmsize < page_sz       { data_vmsize = page_sz }

    let data_vaddr = data_vmaddr
    let bss_vaddr  = data_vmaddr + bss_off_seg

    let linkedit_vmaddr  = data_vmaddr + data_vmsize
    let linkedit_fileoff = data_fileoff + data_filesize

    // Patch all code relocations (x86-64 RIP-relative & AArch64 BL26 / ADRP+ADD / ADRP+LDR64)
    elf_patch_relocs(text_vaddr, ro_vaddr, data_vaddr, bss_vaddr, got_vaddr)

    // Collect exported defined functions (+ main on MH_EXECUTE)
    var exp_fns = arena_alloc((g_func_cnt + 2) * sizeof(i64)) as *i64
    var exp_cnt: i64 = 0
    var fi: i64 = 0
    while fi < g_func_cnt {
        if g_funcs[fi].defined != 0 && g_funcs[fi].name_len > 0 && g_funcs[fi].name_ptr != null {
            let is_main_exe = (!is_shared) && (fi == g_main_fn_idx)
            if g_funcs[fi].is_exported != 0 || is_main_exe {
                exp_fns[exp_cnt] = fi
                exp_cnt += 1
            }
        }
        fi += 1
    }

    // Build __LINKEDIT payload 1: LC_DYLD_CHAINED_FIXUPS
    var fixups: Buf
    buf_init(&fixups, 4096 + g_ext_fn_cnt * 48)
    buf_u32(&fixups, 0)            // fixups_version = 0
    buf_u32(&fixups, 32)           // starts_offset = 32
    buf_u32(&fixups, 0)            // imports_offset (patched below)
    buf_u32(&fixups, 0)            // symbols_offset (patched below)
    buf_u32(&fixups, g_ext_fn_cnt) // imports_count
    buf_u32(&fixups, 1)            // imports_format = DYLD_CHAINED_IMPORT
    buf_u32(&fixups, 0)            // symbols_format = 0
    buf_u32(&fixups, 0)            // pad to 32

    // dyld_chained_starts_in_image (at offset 32)
    let starts_off = fixups.len
    buf_u32(&fixups, seg_count)
    let seg_offs_pos = fixups.len
    var si: i64 = 0
    while si < seg_count {
        buf_u32(&fixups, 0)
        si += 1
    }
    buf_align(&fixups, 8)

    if has_dc {
        let seg_info_pos = fixups.len
        buf_patch32(&fixups, seg_offs_pos + dc_seg_idx * 4, seg_info_pos - starts_off)
        let page_count = (got_sz + page_sz - 1) / page_sz
        let seg_info_sz = align_up(22 + page_count * 2, 4)
        buf_u32(&fixups, seg_info_sz)               // size
        buf_u16(&fixups, page_sz)                   // page_size
        buf_u16(&fixups, 6)                         // DYLD_CHAINED_PTR_64_OFFSET
        buf_u64(&fixups, dc_vmaddr - text_vmaddr)   // segment_offset from __TEXT
        buf_u32(&fixups, 0)                         // max_valid_pointer
        buf_u16(&fixups, page_count)                // page_count
        var pi: i64 = 0
        while pi < page_count {
            buf_u16(&fixups, 0)                     // first bind on each page at byte 0
            pi += 1
        }
        buf_zeros(&fixups, seg_info_sz - (22 + page_count * 2))
    }

    var imp_syms: Buf
    buf_init(&imp_syms, 1024 + g_ext_fn_cnt * 32)
    buf_u8(&imp_syms, 0)
    var imp_name_offs = arena_alloc((g_ext_fn_cnt + 1) * sizeof(i64)) as *i64
    var ei: i64 = 0
    while ei < g_ext_fn_cnt {
        imp_name_offs[ei] = imp_syms.len
        buf_u8(&imp_syms, '_' as i64)
        buf_cstr(&imp_syms, g_ext_fns[ei].sym_name)
        ei += 1
    }

    buf_align(&fixups, 4)
    let imports_off = fixups.len
    ei = 0
    while ei < g_ext_fn_cnt {
        let ord = lib_ords[g_ext_fns[ei].lib_idx]
        let imp_word = (ord & 0xFF) | ((imp_name_offs[ei] & 0x7FFFFF) << 9)
        buf_u32(&fixups, imp_word)
        ei += 1
    }

    let symbols_off = fixups.len
    buf_bytes(&fixups, imp_syms.data, imp_syms.len)
    buf_align(&fixups, 8)
    buf_patch32(&fixups, 8, imports_off)
    buf_patch32(&fixups, 12, symbols_off)

    // Build __LINKEDIT payload 2: LC_DYLD_EXPORTS_TRIE
    var exports_trie: Buf
    buf_init(&exports_trie, 1024 + exp_cnt * 48)
    macho_build_exports_trie(&exports_trie, exp_fns, exp_cnt, text_off)

    // Build __LINKEDIT payload 3: LC_SYMTAB (nlist_64 + strtab, leading '_')
    var symtab: Buf
    var strtab: Buf
    buf_init(&symtab, 4096)
    buf_init(&strtab, 4096)
    buf_u8(&strtab, 0)

    var nlocalsym: i64 = 0
    if g_emit_debug != 0 {
        fi = 0
        while fi < g_func_cnt {
            if g_funcs[fi].defined != 0 && g_funcs[fi].name_len > 0 && g_funcs[fi].name_ptr != null {
                let is_ext = (g_funcs[fi].is_exported != 0) || ((!is_shared) && (fi == g_main_fn_idx))
                if !is_ext {
                    let soff = strtab.len
                    buf_u8(&strtab, '_' as i64)
                    buf_bytes(&strtab, g_funcs[fi].name_ptr, g_funcs[fi].name_len)
                    buf_u8(&strtab, 0)
                    buf_u32(&symtab, soff)
                    buf_u8(&symtab, 0x0E) // N_SECT (local)
                    buf_u8(&symtab, 1)    // __text
                    buf_u16(&symtab, 0)
                    buf_u64(&symtab, text_vaddr + g_funcs[fi].code_off)
                    nlocalsym += 1
                }
            }
            fi += 1
        }
    }

    var nextdefsym: i64 = 0
    var xi: i64 = 0
    while xi < exp_cnt {
        let f = &g_funcs[exp_fns[xi]]
        let soff = strtab.len
        buf_u8(&strtab, '_' as i64)
        buf_bytes(&strtab, f.name_ptr, f.name_len)
        buf_u8(&strtab, 0)
        buf_u32(&symtab, soff)
        buf_u8(&symtab, 0x0F) // N_SECT | N_EXT
        buf_u8(&symtab, 1)    // __text
        buf_u16(&symtab, 0)
        buf_u64(&symtab, text_vaddr + f.code_off)
        nextdefsym += 1
        xi += 1
    }

    var nundefsym: i64 = 0
    ei = 0
    while ei < g_ext_fn_cnt {
        let ord = lib_ords[g_ext_fns[ei].lib_idx]
        let soff = strtab.len
        buf_u8(&strtab, '_' as i64)
        buf_cstr(&strtab, g_ext_fns[ei].sym_name)
        buf_u32(&symtab, soff)
        buf_u8(&symtab, 0x01)           // N_UNDF | N_EXT
        buf_u8(&symtab, 0)              // NO_SECT
        buf_u16(&symtab, (ord & 0xFF) << 8)
        buf_u64(&symtab, 0)
        nundefsym += 1
        ei += 1
    }
    buf_align(&strtab, 8)
    let total_nsyms = nlocalsym + nextdefsym + nundefsym

    // Exact __LINKEDIT sub-offsets (pre-signature)
    let fixups_fileoff  = linkedit_fileoff
    let exports_fileoff = fixups_fileoff + fixups.len
    let symtab_fileoff  = exports_fileoff + exports_trie.len
    let strtab_fileoff  = symtab_fileoff + symtab.len
    let cs_off          = align_up(strtab_fileoff + strtab.len, 16)

    // Constant ad-hoc signature identifier (never output filename -> guarantees s2 == s3!)
    var ident: *u8 = "ficsh.bin"
    if is_shared { ident = "ficsh.dylib" }
    if g_sign_id != null { ident = g_sign_id }
    let ident_len    = cstr_len(ident)
    let n_code_slots = (cs_off + 4095) / 4096
    let cd_sz        = 88 + ident_len + 1 + n_code_slots * 32
    let sig_sz       = 20 + cd_sz

    let linkedit_filesize = (cs_off + sig_sz) - linkedit_fileoff
    let linkedit_vmsize   = align_up(linkedit_filesize, page_sz)

    // Emit Mach-O 64-bit file buffer
    var out: Buf
    buf_init(&out, cs_off + sig_sz + 256)

    // 1. mach_header_64 (32 bytes)
    buf_u32(&out, MH_MAGIC_64)
    buf_u32(&out, cputype)
    buf_u32(&out, cpusubtype)
    buf_u32(&out, filetype)
    buf_u32(&out, ncmds)
    buf_u32(&out, sizeofcmds)
    buf_u32(&out, mh_flags)
    buf_u32(&out, 0) // reserved

    // 2. Load commands
    if !is_shared {
        macho_write_seg(&out, "__PAGEZERO", 0, 0x100000000, 0, 0, 0, 0, 0, 0)
    }

    macho_write_seg(&out, "__TEXT", text_vmaddr, text_vmsize, 0, text_filesize, 5, 5, text_nsects, 0)
    macho_write_sect(&out, "__text", "__TEXT", text_vaddr, g_code.len, text_off, 4, 0x80000400)
    if has_rodata {
        macho_write_sect(&out, "__const", "__TEXT", ro_vaddr, g_rodata.len, ro_off, 4, 0)
    }

    if has_dc {
        macho_write_seg(&out, "__DATA_CONST", dc_vmaddr, dc_vmsize, dc_fileoff, dc_filesize, 3, 3, 1, 0x10)
        macho_write_sect(&out, "__got", "__DATA_CONST", got_vaddr, got_sz, dc_fileoff, 3, 0)
    }

    var seg_data_fileoff: i64 = 0
    if has_data { seg_data_fileoff = data_fileoff }
    macho_write_seg(&out, "__DATA", data_vmaddr, data_vmsize, seg_data_fileoff, data_filesize, 3, 3, data_nsects, 0)
    if has_data {
        macho_write_sect(&out, "__data", "__DATA", data_vaddr, data_len, data_fileoff, 4, 0)
    }
    macho_write_sect(&out, "__bss", "__DATA", bss_vaddr, bss_sz, 0, 4, 1) // S_ZEROFILL

    macho_write_seg(&out, "__LINKEDIT", linkedit_vmaddr, linkedit_vmsize, linkedit_fileoff, linkedit_filesize, 1, 1, 0, 0)

    // LC_DYLD_CHAINED_FIXUPS
    buf_u32(&out, LC_DYLD_CHAINED_FIXUPS)
    buf_u32(&out, 16)
    buf_u32(&out, fixups_fileoff)
    buf_u32(&out, fixups.len)

    // LC_DYLD_EXPORTS_TRIE
    buf_u32(&out, LC_DYLD_EXPORTS_TRIE)
    buf_u32(&out, 16)
    buf_u32(&out, exports_fileoff)
    buf_u32(&out, exports_trie.len)

    // LC_SYMTAB
    buf_u32(&out, LC_SYMTAB)
    buf_u32(&out, 24)
    buf_u32(&out, symtab_fileoff)
    buf_u32(&out, total_nsyms)
    buf_u32(&out, strtab_fileoff)
    buf_u32(&out, strtab.len)

    // LC_DYSYMTAB (80 bytes)
    buf_u32(&out, LC_DYSYMTAB)
    buf_u32(&out, 80)
    buf_u32(&out, 0)
    buf_u32(&out, nlocalsym)
    buf_u32(&out, nlocalsym)
    buf_u32(&out, nextdefsym)
    buf_u32(&out, nlocalsym + nextdefsym)
    buf_u32(&out, nundefsym)
    buf_zeros(&out, 48) // remaining 12 u32 fields = 0

    if !is_shared {
        let dyl_path = "/usr/lib/dyld"
        let dyl_len  = cstr_len(dyl_path) + 1
        let dyl_sz   = align_up(12 + dyl_len, 8)
        buf_u32(&out, LC_LOAD_DYLINKER)
        buf_u32(&out, dyl_sz)
        buf_u32(&out, 12)
        buf_cstr(&out, dyl_path)
        buf_zeros(&out, dyl_sz - (12 + dyl_len))
    } else {
        macho_write_dylib_cmd(&out, LC_ID_DYLIB, id_name, 0)
    }

    // LC_UUID (zero placeholder — deterministically computed & patched BEFORE page hashing!)
    let lc_uuid_pos = out.len
    buf_u32(&out, LC_UUID)
    buf_u32(&out, 24)
    buf_zeros(&out, 16)

    // LC_BUILD_VERSION (macOS 14.4+)
    buf_u32(&out, LC_BUILD_VERSION)
    buf_u32(&out, 24)
    buf_u32(&out, MACHO_PLATFORM_MACOS)
    buf_u32(&out, MACHO_MINOS_14_4)
    buf_u32(&out, MACHO_MINOS_14_4)
    buf_u32(&out, 0) // ntools = 0

    if !is_shared {
        buf_u32(&out, LC_MAIN)
        buf_u32(&out, 24)
        buf_u64(&out, text_off) // entryoff relative to __TEXT
        buf_u64(&out, 0)        // stacksize = default
    }

    di = 0
    while di < dylib_cnt {
        macho_write_dylib_cmd(&out, LC_LOAD_DYLIB, dylib_paths[di], 2)
        di += 1
    }

    // LC_CODE_SIGNATURE (always final load command!)
    buf_u32(&out, LC_CODE_SIGNATURE)
    buf_u32(&out, 16)
    buf_u32(&out, cs_off)
    buf_u32(&out, sig_sz)

    // 3. __TEXT payload (__text + __const)
    buf_zeros(&out, text_off - out.len)
    buf_bytes(&out, g_code.data, g_code.len)
    buf_zeros(&out, ro_off - out.len)
    buf_bytes(&out, g_rodata.data, g_rodata.len)
    buf_zeros(&out, text_filesize - out.len)

    // 4. __DATA_CONST payload (__got with DYLD_CHAINED_PTR_64_OFFSET bind chains)
    if has_dc {
        var k: i64 = 0
        while k < g_ext_fn_cnt {
            let same_page = (k + 1 < g_ext_fn_cnt) && (((k + 1) * 8) / page_sz == (k * 8) / page_sz)
            var next: u64 = 0 as u64
            if same_page {
                next = 2 as u64
            }
            let bind_word: u64 = ((1 as u64) << (63 as u64)) | ((next & (0xFFF as u64)) << (51 as u64)) | ((k as u64) & (0xFFFFFF as u64))
            buf_u64(&out, bind_word as i64)
            k += 1
        }
        buf_zeros(&out, (dc_fileoff + dc_filesize) - out.len)
    }

    // 5. __DATA payload
    if has_data {
        buf_bytes(&out, g_data_buf.data, data_len)
        buf_zeros(&out, (data_fileoff + data_filesize) - out.len)
    }

    // 6. __LINKEDIT pre-signature payloads
    buf_bytes(&out, fixups.data, fixups.len)
    buf_bytes(&out, exports_trie.data, exports_trie.len)
    buf_bytes(&out, symtab.data, symtab.len)
    buf_bytes(&out, strtab.data, strtab.len)
    buf_zeros(&out, cs_off - out.len)

    // 7. Step A of deterministic signing: compute & patch LC_UUID BEFORE hashing pages!
    var uuid_hash: [32]u8
    sha256_digest(out.data, cs_off, &uuid_hash[0])
    uuid_hash[6] = ((uuid_hash[6] as i64 & 0x0F) | 0x40) as u8 // RFC 4122 version 4
    uuid_hash[8] = ((uuid_hash[8] as i64 & 0x3F) | 0x80) as u8 // RFC 4122 variant 1
    mem_copy(out.data + lc_uuid_pos + 8, &uuid_hash[0], 16)

    // 8. Step B of deterministic signing: append big-endian CS_SuperBlob + CS_CodeDirectory + 4KB SHA-256 page hashes!
    macho_be32(&out, CSMAGIC_EMBEDDED_SIG)
    macho_be32(&out, sig_sz)
    macho_be32(&out, 1)  // count = 1
    macho_be32(&out, 0)  // CSSLOT_CODEDIRECTORY
    macho_be32(&out, 20) // offset to CodeDirectory

    // CS_CodeDirectory (88-byte v0x20400 header)
    macho_be32(&out, CSMAGIC_CODEDIRECTORY)
    macho_be32(&out, cd_sz)
    macho_be32(&out, CS_CD_VERSION)
    macho_be32(&out, CS_CD_FLAGS_ADHOC)
    macho_be32(&out, 88 + ident_len + 1) // hashOffset
    macho_be32(&out, 88)                 // identOffset
    macho_be32(&out, 0)                  // nSpecialSlots
    macho_be32(&out, n_code_slots)       // nCodeSlots
    macho_be32(&out, cs_off)             // codeLimit
    buf_u8(&out, 32)                     // hashSize = SHA-256
    buf_u8(&out, 2)                      // hashType = CS_HASHTYPE_SHA256
    buf_u8(&out, 0)                      // platform = 0
    buf_u8(&out, 12)                     // pageSize = log2(4096) = 12 (always 4KB!)
    macho_be32(&out, 0)                  // spare2
    macho_be32(&out, 0)                  // scatterOffset
    macho_be32(&out, 0)                  // teamOffset
    macho_be32(&out, 0)                  // spare3
    macho_be64(&out, 0)                  // codeLimit64
    macho_be64(&out, 0)                  // execSegBase
    macho_be64(&out, text_filesize)      // execSegLimit
    var exec_flags: i64 = 1              // CS_EXECSEG_MAIN_BINARY
    if is_shared { exec_flags = 0 }
    macho_be64(&out, exec_flags)         // execSegFlags

    // Constant identifier string
    buf_cstr(&out, ident)

    // 4KB page SHA-256 code slots
    var page_hash: [32]u8
    var pi: i64 = 0
    while pi < n_code_slots {
        let pg_start = pi * 4096
        var pg_len = cs_off - pg_start
        if pg_len > 4096 { pg_len = 4096 }
        sha256_digest(out.data + pg_start, pg_len, &page_hash[0])
        buf_bytes(&out, &page_hash[0], 32)
        pi += 1
    }

    write_file_buf(out_path, &out, MODE_EXEC)
}
