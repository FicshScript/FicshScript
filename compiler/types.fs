// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// FicshScript Compiler (ficshc) - Full General-Purpose Type System
// Supports:
//   - Fixed-width integers: i8..i64, u8..u64, isize, usize, bool, void
//   - IEEE-754 floats:      f32, f64
//   - First-class SIMD:     f32x4, f64x2, i32x4, u32x4, u8x16 (16B aligned)
//   - Pointers (*T, *const T, *noalias T), Slices ([]T), Fixed Arrays ([N]T)
//   - Structs (@packed, @align(N)), Unions, Enums, Function Pointers, Type Aliases

enum TypeKind {
    Void = 0,
    Bool = 1,
    I8   = 2,
    U8   = 3,
    I16  = 4,
    U16  = 5,
    I32  = 6,
    U32  = 7,
    I64  = 8,
    U64  = 9,
    F32  = 10,
    F64  = 11,
    F32x4 = 12,
    F64x2 = 13,
    I32x4 = 14,
    U32x4 = 15,
    U8x16 = 16,
    I64x2 = 17,
    F32x8 = 18,
    I32x8 = 19,
    Ptr   = 20,
    Slice = 21,
    Array = 22,
    Struct = 23,
    Union  = 24,
    Enum   = 25,
    FnPtr  = 26,
}

struct TypeInfo {
    kind: i64,          // TypeKind
    size: i64,          // byte size
    align: i64,         // byte alignment
    inner: i64,         // TypeId for Ptr/Slice/Array element, or FnPtr ret type
    count: i64,         // Array length, or Struct/Union/Enum index, or FnPtr param count
    flags: i64,         // bit0: const, bit1: noalias, bit2: packed
    param_start: i64,   // for FnPtr: index into g_fnptr_params
}

struct FieldInfo {
    name_hash: u64,
    name_ptr: *u8,
    name_len: i64,
    type_id: i64,
    offset: i64,
}

struct StructInfo {
    name_hash: u64,
    mod_hash: u64,
    name_ptr: *u8,
    name_len: i64,
    type_id: i64,
    is_union: i64,
    is_packed: i64,
    explicit_align: i64,
    field_start: i64,
    field_count: i64,
    size: i64,
    align: i64,
    laid_out: i64,
    body_tok_pos: i64,
}

struct EnumInfo {
    mod_hash: u64,
    name_hash: u64,
    body_tok_pos: i64,
    end_tok_pos: i64,
    state: i64,         // 0 = unparsed, 1 = parsed, 2 = parsing
}

struct EnumVariant {
    mod_hash: u64,
    enum_hash: u64,
    var_hash: u64,
    val: i64,
}

struct TypeAlias {
    mod_hash: u64,
    name_hash: u64,
    type_id: i64,
    rhs_tok_pos: i64,
    end_tok_pos: i64,
    state: i64,         // 0 = unresolved, 1 = resolved, 2 = resolving
}

// Growable type tables (mmap-backed, auto-growing without fixed caps)
var g_types: *TypeInfo = 0
var g_type_cap: i64 = 0
var g_type_cnt: i64 = 0

var g_structs: *StructInfo = 0
var g_struct_cap: i64 = 0
var g_struct_cnt: i64 = 0

var g_fields: *FieldInfo = 0
var g_field_cap: i64 = 0
var g_field_cnt: i64 = 0

var g_enums: *EnumInfo = 0
var g_enum_cap: i64 = 0
var g_enum_cnt: i64 = 0

var g_enum_vars: *EnumVariant = 0
var g_enum_var_cap: i64 = 0
var g_enum_var_cnt: i64 = 0

var g_fnptr_params: *i64 = 0
var g_fnptr_param_cap: i64 = 0
var g_fnptr_param_cnt: i64 = 0

var g_aliases: *TypeAlias = 0
var g_alias_cap: i64 = 0
var g_alias_cnt: i64 = 0

// Auto-rehashing O(1) open-addressing hash tables (power-of-2, -1 = empty)
var g_ht_struct: *i64 = 0
var g_ht_struct_mask: i64 = 0
var g_ht_type: *i64 = 0
var g_ht_type_mask: i64 = 0
var g_ht_type_used: i64 = 0

// Well-known primitive TypeIds (match TypeKind 0..16 directly)
const TID_VOID  = 0
const TID_BOOL  = 1
const TID_I8    = 2
const TID_U8    = 3
const TID_I16   = 4
const TID_U16   = 5
const TID_I32   = 6
const TID_U32   = 7
const TID_I64   = 8
const TID_U64   = 9
const TID_F32   = 10
const TID_F64   = 11
const TID_F32X4 = 12
const TID_F64X2 = 13
const TID_I32X4 = 14
const TID_U32X4 = 15
const TID_U8X16 = 16
const TID_I64X2 = 17
const TID_F32X8 = 18
const TID_I32X8 = 19

var TID_PTR_U8: i64 = 0
var TID_PTR_VOID: i64 = 0

fn types_ensure_cap(need: i64) {
    if need <= g_type_cap { return }
    g_types = mmap_grow_buf(g_types as *u8, g_type_cap, sizeof(TypeInfo), need, &g_type_cap) as *TypeInfo
}

fn structs_ensure_cap(need: i64) {
    if need <= g_struct_cap { return }
    g_structs = mmap_grow_buf(g_structs as *u8, g_struct_cap, sizeof(StructInfo), need, &g_struct_cap) as *StructInfo
}

fn fields_ensure_cap(need: i64) {
    if need <= g_field_cap { return }
    g_fields = mmap_grow_buf(g_fields as *u8, g_field_cap, sizeof(FieldInfo), need, &g_field_cap) as *FieldInfo
}

fn fnptr_param_push(tid: i64) {
    if g_fnptr_param_cnt >= g_fnptr_param_cap {
        g_fnptr_params = mmap_grow_buf(g_fnptr_params as *u8, g_fnptr_param_cap, sizeof(i64), g_fnptr_param_cnt + 1, &g_fnptr_param_cap) as *i64
    }
    g_fnptr_params[g_fnptr_param_cnt] = tid
    g_fnptr_param_cnt += 1
}

fn add_prim_type(kind: i64, sz: i64, al: i64) -> i64 {
    types_ensure_cap(g_type_cnt + 1)
    let id = g_type_cnt
    g_type_cnt += 1
    g_types[id].kind = kind
    g_types[id].size = sz
    g_types[id].align = al
    g_types[id].inner = 0
    g_types[id].count = 0
    g_types[id].flags = 0
    g_types[id].param_start = 0
    return id
}

fn types_init() {
    g_type_cap        = 16384
    g_struct_cap      = 4096
    g_field_cap       = 16384
    g_enum_cap        = 1024
    g_enum_var_cap    = 8192
    g_fnptr_param_cap = 4096
    g_alias_cap       = 2048
    g_ht_struct_mask  = 8191
    g_ht_type_mask    = 32767
    g_ht_type_used    = 0

    g_types        = mmap_alloc_buf(g_type_cap, sizeof(TypeInfo)) as *TypeInfo
    g_structs      = mmap_alloc_buf(g_struct_cap, sizeof(StructInfo)) as *StructInfo
    g_fields       = mmap_alloc_buf(g_field_cap, sizeof(FieldInfo)) as *FieldInfo
    g_enums        = mmap_alloc_buf(g_enum_cap, sizeof(EnumInfo)) as *EnumInfo
    g_enum_vars    = mmap_alloc_buf(g_enum_var_cap, sizeof(EnumVariant)) as *EnumVariant
    g_fnptr_params = mmap_alloc_buf(g_fnptr_param_cap, sizeof(i64)) as *i64
    g_aliases      = mmap_alloc_buf(g_alias_cap, sizeof(TypeAlias)) as *TypeAlias
    g_ht_struct    = mmap_alloc_buf(g_ht_struct_mask + 1, sizeof(i64)) as *i64
    g_ht_type      = mmap_alloc_buf(g_ht_type_mask + 1, sizeof(i64)) as *i64

    var hi: i64 = 0
    while hi <= g_ht_struct_mask { g_ht_struct[hi] = -1; hi += 1 }
    hi = 0
    while hi <= g_ht_type_mask { g_ht_type[hi] = -1; hi += 1 }

    g_type_cnt = 0
    g_struct_cnt = 0
    g_field_cnt = 0
    g_enum_cnt = 0
    g_enum_var_cnt = 0
    g_fnptr_param_cnt = 0
    g_alias_cnt = 0

    add_prim_type(TypeKind.Void,  0, 1)
    add_prim_type(TypeKind.Bool,  1, 1)
    add_prim_type(TypeKind.I8,    1, 1)
    add_prim_type(TypeKind.U8,    1, 1)
    add_prim_type(TypeKind.I16,   2, 2)
    add_prim_type(TypeKind.U16,   2, 2)
    add_prim_type(TypeKind.I32,   4, 4)
    add_prim_type(TypeKind.U32,   4, 4)
    add_prim_type(TypeKind.I64,   8, 8)
    add_prim_type(TypeKind.U64,   8, 8)
    add_prim_type(TypeKind.F32,   4, 4)
    add_prim_type(TypeKind.F64,   8, 8)
    add_prim_type(TypeKind.F32x4, 16, 16)
    add_prim_type(TypeKind.F64x2, 16, 16)
    add_prim_type(TypeKind.I32x4, 16, 16)
    add_prim_type(TypeKind.U32x4, 16, 16)
    add_prim_type(TypeKind.U8x16, 16, 16)
    add_prim_type(TypeKind.I64x2, 16, 16)
    add_prim_type(TypeKind.F32x8, 32, 32)
    add_prim_type(TypeKind.I32x8, 32, 32)

    TID_PTR_U8   = type_make_ptr(TID_U8, 0)
    TID_PTR_VOID = type_make_ptr(TID_VOID, 0)
}

fn type_ht_hash(kind: i64, inner: i64, extra: i64) -> i64 {
    var h: u64 = ((kind as u64) * (0x9E3779B97F4A7C15 as u64)) ^
                 ((inner as u64) * (0xBF58476D1CE4E5B9 as u64)) ^
                 ((extra as u64) * (0x94D049BB133111EB as u64))
    h = h ^ (h >> 30)
    return (h as i64) & g_ht_type_mask
}

fn type_ht_rehash() {
    let old_len = g_ht_type_mask + 1
    let new_len = old_len * 2
    let new_mask = new_len - 1
    let nht = mmap_alloc_buf(new_len, sizeof(i64)) as *i64
    var hi: i64 = 0
    while hi < new_len { nht[hi] = -1; hi += 1 }
    let old_ht = g_ht_type
    g_ht_type = nht
    g_ht_type_mask = new_mask
    var id: i64 = 0
    while id < g_type_cnt {
        let k = g_types[id].kind
        if k == TypeKind.Ptr || k == TypeKind.Slice || k == TypeKind.Array {
            var extra: i64 = 0
            if k == TypeKind.Ptr { extra = g_types[id].flags }
            else if k == TypeKind.Array { extra = g_types[id].count }
            var slot = type_ht_hash(k, g_types[id].inner, extra)
            while g_ht_type[slot] >= 0 { slot = (slot + 1) & g_ht_type_mask }
            g_ht_type[slot] = id
        }
        id += 1
    }
    sys_munmap(old_ht as *u8, align_up(old_len * sizeof(i64), 4096))
}

fn type_make_ptr(inner: i64, flags: i64) -> i64 {
    var slot = type_ht_hash(TypeKind.Ptr, inner, flags)
    while true {
        let cur = g_ht_type[slot]
        if cur < 0 { break }
        if g_types[cur].kind == TypeKind.Ptr && g_types[cur].inner == inner && g_types[cur].flags == flags {
            return cur
        }
        slot = (slot + 1) & g_ht_type_mask
    }
    types_ensure_cap(g_type_cnt + 1)
    let id = g_type_cnt
    g_type_cnt += 1
    g_types[id].kind = TypeKind.Ptr
    g_types[id].size = 8
    g_types[id].align = 8
    g_types[id].inner = inner
    g_types[id].count = 0
    g_types[id].flags = flags
    g_ht_type[slot] = id
    g_ht_type_used += 1
    if g_ht_type_used * 2 >= g_ht_type_mask + 1 { type_ht_rehash() }
    return id
}

fn type_make_slice(inner: i64) -> i64 {
    var slot = type_ht_hash(TypeKind.Slice, inner, 0)
    while true {
        let cur = g_ht_type[slot]
        if cur < 0 { break }
        if g_types[cur].kind == TypeKind.Slice && g_types[cur].inner == inner {
            return cur
        }
        slot = (slot + 1) & g_ht_type_mask
    }
    types_ensure_cap(g_type_cnt + 1)
    let id = g_type_cnt
    g_type_cnt += 1
    g_types[id].kind = TypeKind.Slice
    g_types[id].size = 16       // { ptr: *T, len: i64 }
    g_types[id].align = 8
    g_types[id].inner = inner
    g_types[id].count = 0
    g_ht_type[slot] = id
    g_ht_type_used += 1
    if g_ht_type_used * 2 >= g_ht_type_mask + 1 { type_ht_rehash() }
    return id
}

fn type_make_array(inner: i64, count: i64) -> i64 {
    var slot = type_ht_hash(TypeKind.Array, inner, count)
    while true {
        let cur = g_ht_type[slot]
        if cur < 0 { break }
        if g_types[cur].kind == TypeKind.Array && g_types[cur].inner == inner && g_types[cur].count == count {
            return cur
        }
        slot = (slot + 1) & g_ht_type_mask
    }
    let esz = type_sizeof(inner)
    let eal = type_alignof(inner)
    types_ensure_cap(g_type_cnt + 1)
    let id = g_type_cnt
    g_type_cnt += 1
    g_types[id].kind = TypeKind.Array
    g_types[id].size = esz * count
    g_types[id].align = eal
    g_types[id].inner = inner
    g_types[id].count = count
    g_ht_type[slot] = id
    g_ht_type_used += 1
    if g_ht_type_used * 2 >= g_ht_type_mask + 1 { type_ht_rehash() }
    return id
}

fn type_make_fnptr_eff(ret_tid: i64, pstart: i64, pcnt: i64, eff_flags: i64) -> i64 {
    types_ensure_cap(g_type_cnt + 1)
    let id = g_type_cnt
    g_type_cnt += 1
    g_types[id].kind = TypeKind.FnPtr
    g_types[id].size = 8
    g_types[id].align = 8
    g_types[id].inner = ret_tid
    g_types[id].count = pcnt
    g_types[id].flags = eff_flags
    g_types[id].param_start = pstart
    return id
}

fn type_make_fnptr(ret_tid: i64, pstart: i64, pcnt: i64) -> i64 {
    return type_make_fnptr_eff(ret_tid, pstart, pcnt, 0)
}

fn type_sizeof(tid: i64) -> i64 {
    if tid < 0 || tid >= g_type_cnt {
        return 8
    }
    let k = g_types[tid].kind
    if k == TypeKind.Struct || k == TypeKind.Union {
        let sid = g_types[tid].count
        return g_structs[sid].size
    }
    return g_types[tid].size
}

fn type_alignof(tid: i64) -> i64 {
    if tid < 0 || tid >= g_type_cnt {
        return 8
    }
    let k = g_types[tid].kind
    if k == TypeKind.Struct || k == TypeKind.Union {
        let sid = g_types[tid].count
        if g_structs[sid].align > 0 {
            return g_structs[sid].align
        }
        return 8
    }
    if g_types[tid].align > 0 {
        return g_types[tid].align
    }
    return 1
}

fn type_is_int(tid: i64) -> bool {
    let k = g_types[tid].kind
    return k >= TypeKind.Bool && k <= TypeKind.U64
}

fn type_is_unsigned(tid: i64) -> bool {
    let k = g_types[tid].kind
    return k == TypeKind.Bool || k == TypeKind.U8 || k == TypeKind.U16 ||
           k == TypeKind.U32 || k == TypeKind.U64 || k == TypeKind.Ptr || k == TypeKind.FnPtr
}

fn type_is_float(tid: i64) -> bool {
    let k = g_types[tid].kind
    return k == TypeKind.F32 || k == TypeKind.F64
}

fn type_is_simd(tid: i64) -> bool {
    let k = g_types[tid].kind
    return k >= TypeKind.F32x4 && k <= TypeKind.I32x8
}

fn type_is_avx2(tid: i64) -> bool {
    let k = g_types[tid].kind
    return k == TypeKind.F32x8 || k == TypeKind.I32x8
}

fn type_is_xmm(tid: i64) -> bool {
    return type_is_float(tid) || type_is_simd(tid)
}

fn type_is_ptr(tid: i64) -> bool {
    return g_types[tid].kind == TypeKind.Ptr
}

fn type_is_slice(tid: i64) -> bool {
    return g_types[tid].kind == TypeKind.Slice
}

fn type_is_array(tid: i64) -> bool {
    return g_types[tid].kind == TypeKind.Array
}

fn type_is_struct_like(tid: i64) -> bool {
    let k = g_types[tid].kind
    return k == TypeKind.Struct || k == TypeKind.Union
}

fn type_is_aggregate(tid: i64) -> bool {
    let k = g_types[tid].kind
    return k == TypeKind.Struct || k == TypeKind.Union || k == TypeKind.Array || k == TypeKind.Slice
}

fn struct_ht_rehash() {
    let old_len = g_ht_struct_mask + 1
    let new_len = old_len * 2
    let new_mask = new_len - 1
    let nht = mmap_alloc_buf(new_len, sizeof(i64)) as *i64
    var hi: i64 = 0
    while hi < new_len { nht[hi] = -1; hi += 1 }
    let old_ht = g_ht_struct
    g_ht_struct = nht
    g_ht_struct_mask = new_mask
    var i: i64 = 0
    while i < g_struct_cnt {
        var slot = (g_structs[i].name_hash as i64) & g_ht_struct_mask
        while g_ht_struct[slot] >= 0 { slot = (slot + 1) & g_ht_struct_mask }
        g_ht_struct[slot] = i
        i += 1
    }
    sys_munmap(old_ht as *u8, align_up(old_len * sizeof(i64), 4096))
}

fn struct_ht_put(h: u64, sid: i64) {
    var slot = (h as i64) & g_ht_struct_mask
    while g_ht_struct[slot] >= 0 {
        slot = (slot + 1) & g_ht_struct_mask
    }
    g_ht_struct[slot] = sid
    if g_struct_cnt * 2 >= g_ht_struct_mask + 1 { struct_ht_rehash() }
}

fn struct_find(h: u64) -> i64 {
    var slot = (h as i64) & g_ht_struct_mask
    while true {
        let idx = g_ht_struct[slot]
        if idx < 0 { return -1 }
        if g_structs[idx].name_hash == h { return idx }
        slot = (slot + 1) & g_ht_struct_mask
    }
    return -1
}

fn struct_find_mod(mh: u64, h: u64) -> i64 {
    var slot = (h as i64) & g_ht_struct_mask
    while true {
        let idx = g_ht_struct[slot]
        if idx < 0 { return -1 }
        if g_structs[idx].mod_hash == mh && g_structs[idx].name_hash == h { return idx }
        slot = (slot + 1) & g_ht_struct_mask
    }
    return -1
}

fn struct_find_cur(mh: u64, h: u64) -> i64 {
    let local = struct_find_mod(mh, h)
    if local >= 0 { return local }
    return struct_find(h)
}

fn struct_register_mod(mh: u64, name_ptr: *u8, name_len: i64, is_union: i64, is_packed: i64, exp_align: i64) -> i64 {
    let h = fnv1a(name_ptr, name_len)
    let existing = struct_find_mod(mh, h)
    if existing >= 0 {
        return existing
    }
    structs_ensure_cap(g_struct_cnt + 1)
    types_ensure_cap(g_type_cnt + 1)
    let sid = g_struct_cnt
    g_struct_cnt += 1
    let tid = g_type_cnt
    g_type_cnt += 1
    if is_union != 0 {
        g_types[tid].kind = TypeKind.Union
    } else {
        g_types[tid].kind = TypeKind.Struct
    }
    g_types[tid].count = sid
    g_types[tid].size = 0
    g_types[tid].align = 1

    g_structs[sid].name_hash = h
    g_structs[sid].mod_hash = mh
    g_structs[sid].name_ptr = name_ptr
    g_structs[sid].name_len = name_len
    g_structs[sid].type_id = tid
    g_structs[sid].is_union = is_union
    g_structs[sid].is_packed = is_packed
    g_structs[sid].explicit_align = exp_align
    g_structs[sid].field_start = 0
    g_structs[sid].field_count = 0
    g_structs[sid].size = 0
    g_structs[sid].align = 1
    g_structs[sid].laid_out = 0
    g_structs[sid].body_tok_pos = -1
    struct_ht_put(h, sid)
    return sid
}

fn struct_register(name_ptr: *u8, name_len: i64, is_union: i64, is_packed: i64, exp_align: i64) -> i64 {
    return struct_register_mod(0 as u64, name_ptr, name_len, is_union, is_packed, exp_align)
}

fn field_find(sid: i64, fhash: u64) -> i64 {
    let start = g_structs[sid].field_start
    let cnt = g_structs[sid].field_count
    var i: i64 = 0
    while i < cnt {
        if g_fields[start + i].name_hash == fhash {
            return start + i
        }
        i += 1
    }
    return -1
}

fn enum_register_mod(mh: u64, eh: u64, body_pos: i64, end_pos: i64) -> i64 {
    if g_enum_cnt >= g_enum_cap {
        g_enums = mmap_grow_buf(g_enums as *u8, g_enum_cap, sizeof(EnumInfo), g_enum_cnt + 1, &g_enum_cap) as *EnumInfo
    }
    let idx = g_enum_cnt
    g_enum_cnt += 1
    g_enums[idx].mod_hash = mh
    g_enums[idx].name_hash = eh
    g_enums[idx].body_tok_pos = body_pos
    g_enums[idx].end_tok_pos = end_pos
    g_enums[idx].state = 0
    return idx
}

fn enum_find_info_mod(mh: u64, eh: u64) -> i64 {
    var i: i64 = 0
    while i < g_enum_cnt {
        if g_enums[i].mod_hash == mh && g_enums[i].name_hash == eh {
            return i
        }
        i += 1
    }
    return -1
}

fn enum_var_add_mod(mh: u64, ehash: u64, vhash: u64, val: i64) {
    if g_enum_var_cnt >= g_enum_var_cap {
        g_enum_vars = mmap_grow_buf(g_enum_vars as *u8, g_enum_var_cap, sizeof(EnumVariant), g_enum_var_cnt + 1, &g_enum_var_cap) as *EnumVariant
    }
    let idx = g_enum_var_cnt
    g_enum_var_cnt += 1
    g_enum_vars[idx].mod_hash = mh
    g_enum_vars[idx].enum_hash = ehash
    g_enum_vars[idx].var_hash = vhash
    g_enum_vars[idx].val = val
}

fn enum_var_add(ehash: u64, vhash: u64, val: i64) {
    enum_var_add_mod(0 as u64, ehash, vhash, val)
}

fn enum_var_find_mod(mh: u64, ehash: u64, vhash: u64, out_val: *i64) -> bool {
    var ei: i64 = 0
    while ei < g_enum_cnt {
        if g_enums[ei].mod_hash == mh && g_enums[ei].name_hash == ehash && g_enums[ei].state == 0 {
            ensure_enum_resolved(ei)
        }
        ei += 1
    }
    var i: i64 = 0
    while i < g_enum_var_cnt {
        if g_enum_vars[i].mod_hash == mh && g_enum_vars[i].enum_hash == ehash && g_enum_vars[i].var_hash == vhash {
            out_val[0] = g_enum_vars[i].val
            return true
        }
        i += 1
    }
    return false
}

fn enum_var_find(ehash: u64, vhash: u64, out_val: *i64) -> bool {
    var ei: i64 = 0
    while ei < g_enum_cnt {
        if g_enums[ei].name_hash == ehash && g_enums[ei].state == 0 {
            ensure_enum_resolved(ei)
        }
        ei += 1
    }
    var i: i64 = 0
    while i < g_enum_var_cnt {
        if g_enum_vars[i].enum_hash == ehash && g_enum_vars[i].var_hash == vhash {
            out_val[0] = g_enum_vars[i].val
            return true
        }
        i += 1
    }
    return false
}

fn enum_var_find_cur(mh: u64, ehash: u64, vhash: u64, out_val: *i64) -> bool {
    if enum_var_find_mod(mh, ehash, vhash, out_val) { return true }
    return enum_var_find(ehash, vhash, out_val)
}

fn enum_type_exists_mod(mh: u64, ehash: u64) -> bool {
    var ei: i64 = 0
    while ei < g_enum_cnt {
        if g_enums[ei].mod_hash == mh && g_enums[ei].name_hash == ehash {
            return true
        }
        ei += 1
    }
    var i: i64 = 0
    while i < g_enum_var_cnt {
        if g_enum_vars[i].mod_hash == mh && g_enum_vars[i].enum_hash == ehash {
            return true
        }
        i += 1
    }
    return false
}

fn enum_type_exists(ehash: u64) -> bool {
    var ei: i64 = 0
    while ei < g_enum_cnt {
        if g_enums[ei].name_hash == ehash {
            return true
        }
        ei += 1
    }
    var i: i64 = 0
    while i < g_enum_var_cnt {
        if g_enum_vars[i].enum_hash == ehash {
            return true
        }
        i += 1
    }
    return false
}

fn enum_type_exists_cur(mh: u64, ehash: u64) -> bool {
    if enum_type_exists_mod(mh, ehash) { return true }
    return enum_type_exists(ehash)
}

fn alias_register_mod(mh: u64, h: u64, rhs_pos: i64) -> i64 {
    if g_alias_cnt >= g_alias_cap {
        g_aliases = mmap_grow_buf(g_aliases as *u8, g_alias_cap, sizeof(TypeAlias), g_alias_cnt + 1, &g_alias_cap) as *TypeAlias
    }
    let idx = g_alias_cnt
    g_alias_cnt += 1
    g_aliases[idx].mod_hash = mh
    g_aliases[idx].name_hash = h
    g_aliases[idx].type_id = -1
    g_aliases[idx].rhs_tok_pos = rhs_pos
    g_aliases[idx].end_tok_pos = -1
    g_aliases[idx].state = 0
    return idx
}

fn alias_add_mod(mh: u64, h: u64, tid: i64) {
    if g_alias_cnt >= g_alias_cap {
        g_aliases = mmap_grow_buf(g_aliases as *u8, g_alias_cap, sizeof(TypeAlias), g_alias_cnt + 1, &g_alias_cap) as *TypeAlias
    }
    let idx = g_alias_cnt
    g_alias_cnt += 1
    g_aliases[idx].mod_hash = mh
    g_aliases[idx].name_hash = h
    g_aliases[idx].type_id = tid
    g_aliases[idx].rhs_tok_pos = -1
    g_aliases[idx].end_tok_pos = -1
    g_aliases[idx].state = 1
}

fn alias_add(h: u64, tid: i64) {
    alias_add_mod(0 as u64, h, tid)
}

fn alias_find_idx_mod(mh: u64, h: u64) -> i64 {
    var i: i64 = 0
    while i < g_alias_cnt {
        if g_aliases[i].mod_hash == mh && g_aliases[i].name_hash == h {
            return i
        }
        i += 1
    }
    return -1
}

fn alias_find_mod(mh: u64, h: u64) -> i64 {
    var i: i64 = 0
    while i < g_alias_cnt {
        if g_aliases[i].mod_hash == mh && g_aliases[i].name_hash == h {
            if g_aliases[i].state != 1 { ensure_alias_resolved(i) }
            return g_aliases[i].type_id
        }
        i += 1
    }
    return -1
}

fn alias_find(h: u64) -> i64 {
    var i: i64 = 0
    while i < g_alias_cnt {
        if g_aliases[i].name_hash == h {
            if g_aliases[i].state != 1 { ensure_alias_resolved(i) }
            return g_aliases[i].type_id
        }
        i += 1
    }
    return -1
}

fn alias_find_cur(mh: u64, h: u64) -> i64 {
    let local = alias_find_mod(mh, h)
    if local >= 0 { return local }
    return alias_find(h)
}

// --- Dual-ABI Aggregate Classification Helpers ---
// Helper: check whether all fields of `tid` overlapping [lo, hi) are pure SSE floats
fn sysv_range_is_sse(tid: i64, base_off: i64, lo: i64, hi: i64, saw: *i64) -> bool {
    let sz = type_sizeof(tid)
    if base_off >= hi || base_off + sz <= lo {
        return true
    }
    let k = g_types[tid].kind
    if k == TypeKind.F32 || k == TypeKind.F64 {
        saw[0] = 1
        return true
    }
    if k == TypeKind.Array {
        let inner = g_types[tid].inner
        let esz = type_sizeof(inner)
        let cnt = g_types[tid].count
        var i: i64 = 0
        while i < cnt {
            if !sysv_range_is_sse(inner, base_off + i * esz, lo, hi, saw) {
                return false
            }
            i += 1
        }
        return true
    }
    if k == TypeKind.Struct {
        let sid = g_types[tid].count
        let start = g_structs[sid].field_start
        let cnt = g_structs[sid].field_count
        var i: i64 = 0
        while i < cnt {
            let f = &g_fields[start + i]
            if !sysv_range_is_sse(f.type_id, base_off + f.offset, lo, hi, saw) {
                return false
            }
            i += 1
        }
        return true
    }
    saw[0] = 1
    return false
}

// Returns true if eightbyte `eb` (0 for bytes 0..7, 1 for bytes 8..15) of tid is pure SSE float
fn sysv_eightbyte_is_sse(tid: i64, eb: i64) -> bool {
    var saw: i64 = 0
    let ok = sysv_range_is_sse(tid, 0, eb * 8, eb * 8 + 8, &saw)
    return ok && saw != 0
}

// Returns true if returning `tid` by value requires a hidden `sret` pointer under `abi`
fn agg_uses_sret(tid: i64, is_win: bool) -> bool {
    if !type_is_aggregate(tid) { return false }
    let sz = type_sizeof(tid)
    if is_win {
        return sz != 1 && sz != 2 && sz != 4 && sz != 8
    }
    return sz > 16
}

// Returns true if passing `tid` by value on Win64 passes a hidden pointer instead of a GPR
fn win64_agg_by_ptr(tid: i64) -> bool {
    if !type_is_aggregate(tid) { return false }
    let sz = type_sizeof(tid)
    return sz != 1 && sz != 2 && sz != 4 && sz != 8
}

// Strict type compatibility check (for assignments, call args, returns)
fn type_assign_compat(dst: i64, src: i64) -> bool {
    if dst == src { return true }
    if dst == TID_VOID || src == TID_VOID { return false }
    // Allow null (*void) to any pointer or fn ptr
    if src == TID_PTR_VOID && (type_is_ptr(dst) || g_types[dst].kind == TypeKind.FnPtr) {
        return true
    }
    // Allow *void <-> *T pointer conversions for C FFI ergonomics (without dropping const)
    if type_is_ptr(dst) && type_is_ptr(src) {
        let src_const = g_types[src].flags & 1
        let dst_const = g_types[dst].flags & 1
        if src_const != 0 && dst_const == 0 && g_types[dst].inner != TID_VOID {
            return false
        }
        if g_types[dst].inner == TID_VOID || g_types[src].inner == TID_VOID {
            return true
        }
        // Allow *T -> *const T (same inner type; dropping const requires explicit `as *T`)
        if g_types[dst].inner == g_types[src].inner {
            return true
        }
        return false
    }
    // Structural compatibility for Function Pointers
    if g_types[dst].kind == TypeKind.FnPtr && g_types[src].kind == TypeKind.FnPtr {
        if g_types[dst].inner != g_types[src].inner || g_types[dst].count != g_types[src].count {
            return false
        }
        var pi: i64 = 0
        while pi < g_types[dst].count {
            let dp = g_fnptr_params[g_types[dst].param_start + pi]
            let sp = g_fnptr_params[g_types[src].param_start + pi]
            if dp != sp { return false }
            pi += 1
        }
        return true
    }
    // Structural compatibility for fixed Arrays
    if g_types[dst].kind == TypeKind.Array && g_types[src].kind == TypeKind.Array {
        return g_types[dst].count == g_types[src].count && g_types[dst].inner == g_types[src].inner
    }
    // Allow integer literals / integer widths (explicit cast needed for float<->int or ptr<->int)
    if type_is_int(dst) && type_is_int(src) {
        return true
    }
    // Allow float literals / f32 <-> f64
    if type_is_float(dst) && type_is_float(src) {
        return true
    }
    return false
}
