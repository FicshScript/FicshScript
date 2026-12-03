// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.

// FicshScript Compiler (ficshc) - Symbol Tables & Three-Address IR

enum AbiKind {
    Default     = 0, // Target's native C ABI (SysV/Win64/AAPCS64/DarwinARM64)
    SysV        = 1,
    Win64       = 2,
    AAPCS64     = 3,
    DarwinARM64 = 4,
}

enum InlineHint {
    Normal = 0,
    Always = 1,
    Never  = 2,
}

// Memory allocator annotation roles for Static Alloc/Free Auditor & Runtime Hooks
enum AllocRole {
    None    = 0,
    Alloc   = 1,   // @alloc   -> returns newly allocated pointer
    Free    = 2,   // @free(i) -> frees parameter i
    Consume = 3,   // @consume(i) -> takes ownership of parameter i
    Realloc = 4,   // @realloc(i) -> frees parameter i and returns new pointer
}

struct ConstSym {
    name_hash: u64,
    mod_hash: u64,
    val: i64,
    type_id: i64,
    is_float: i64,
    is_rodata: i64,    // 1 if global const array/struct stored in g_rodata at val=ro_off
    type_tok_pos: i64, // token pos after ':' if typed, else -1
    expr_tok_pos: i64, // token pos after '='
    end_tok_pos: i64,  // token pos right after initializer once resolved
    state: i64,        // 0 = unresolved, 1 = resolved, 2 = resolving
}

struct GlobalSym {
    name_hash: u64,
    mod_hash: u64,
    name_ptr: *u8,
    name_len: i64,
    type_id: i64,
    bss_off: i64,       // offset in .bss (zero-initialized RW)
    init_val: i64,      // non-zero compile-time init if has_init != 0
    has_init: i64,
    data_off: i64,      // offset in .data if has_init != 0
}

struct ExternLib {
    name: *u8,          // C-string e.g. "libc.so.6" or "kernel32.dll"
    name_hash: u64,
    dynstr_off: i64,    // used by ELF64 / PE64 emitter
}

// Per-function / extern memory contract record (@reads, @writes, @inout, @nonnull, @escapes)
const MC_READS      = 1
const MC_WRITES     = 2
const MC_INOUT      = 3
const MC_READS_CSTR = 4
const MC_WRITES_CSTR = 5
const MC_NONNULL    = 6
const MC_ESCAPES    = 7

struct MemContract {
    kind: i64,          // MC_*
    ptr_arg: i64,       // 0-based parameter index
    len_arg: i64,       // 0-based length param index, or -1 if cstr/nonnull/escapes
}

struct ExternFn {
    name_hash: u64,
    mod_hash: u64,
    sym_name: *u8,      // C-string exported symbol name (or @link_name)
    lib_idx: i64,       // index into g_ext_libs
    ret_tid: i64,
    abi: i64,           // AbiKind
    param_start: i64,
    param_cnt: i64,
    is_variadic: i64,   // 1 if ends with `...`
    alloc_role: i64,    // AllocRole
    alloc_arg: i64,     // arg index for @free/@consume/@realloc
    alloc_domain: u64,  // FNV-1a domain hash (0 = default)
    alloc_size_arg_p1: i64, // 0 = default, else 1-based size param index
    alloc_flags: i64,   // MF_* bitmask
    res_kind: u64,      // resource/lock kind hash
    res_fail: i64,      // 0=null/0, 1=<0, 2=false
    res_arg: i64,       // region/resource/lock param index
    contract_start: i64,
    contract_cnt: i64,
    got_slot_idx: i64,  // slot index in .got / IAT
}

struct LocalSlot {
    name_hash: u64,
    type_id: i64,
    stack_off: i64,     // negative rbp offset (assigned by backend if spilled/addr_taken)
    addr_taken: i64,    // 1 if &local or aggregate
    home_vreg: i64,     // persistent vreg for register promotion (>= 0 if promotable)
    is_param: i64,
    param_idx: i64,
    is_const: i64,      // 1 if declared with immutable `let`
}

struct FuncInfo {
    name_hash: u64,
    mod_hash: u64,
    name_ptr: *u8,
    name_len: i64,
    ret_tid: i64,
    param_start: i64,   // index into g_fn_params
    param_cnt: i64,
    abi: i64,           // AbiKind
    inline_hint: i64,   // InlineHint
    is_hot: i64,
    is_cold: i64,
    alloc_role: i64,    // AllocRole
    alloc_arg: i64,     // arg index for @free/@consume/@realloc
    alloc_domain: u64,  // FNV-1a domain hash (0 = default)
    alloc_size_arg_p1: i64, // 0 = default, else 1-based size param index
    alloc_flags: i64,   // MF_* bitmask
    res_kind: u64,      // resource/lock kind hash
    res_fail: i64,      // 0=null/0, 1=<0, 2=false
    res_arg: i64,       // region/resource/lock param index
    contract_start: i64,
    contract_cnt: i64,
    addr_taken: i64,    // 1 if LeaFn ever takes this function's address (emits CFI magic word)
    thunk_fn_p1: i64,   // 0 = none, else (thunk_fi + 1) for LeaFn allocator hook wrapper
    // IR range in g_ir_insts
    ir_start: i64,
    ir_count: i64,
    vreg_count: i64,
    label_count: i64,
    slot_start: i64,    // index into g_all_slots
    slot_count: i64,
    // Backend codegen results
    code_off: i64,      // byte offset in g_code
    code_size: i64,     // byte length in g_code (for .symtab / .pdata)
    defined: i64,
    is_runtime_fn: i64, // 1 if internal compiler-emitted helper
    is_exported: i64,   // 1 if marked @export (exported in .so / .dylib)
    no_bounds: i64,     // 1 if marked @no_bounds_check
    mem_suppress: i64,  // MA_CAT_* | MA_SUPPRESS_WARN bitmask from @allow(...) / @no_mem_audit
}

struct ParamInfo {
    name_hash: u64,
    type_id: i64,
}

// --- Inline ASM Builtin Hardware Ops ---
enum AsmOp {
    Nop     = 0,
    Rdtsc   = 1,   // -> u64 (edx:eax)
    Pause   = 2,
    Mfence  = 3,
    Lfence  = 4,
    Sfence  = 5,
    Int3    = 6,
    Cpuid   = 7,   // a=leaf -> eax
    Bswap64 = 8,   // a -> bswap r64
    Bswap32 = 9,   // a -> bswap r32
    Popcnt  = 10,  // v2+: popcnt r64, r64
    Lzcnt   = 11,  // v3+: lzcnt r64, r64
    Tzcnt   = 12,  // v3+: tzcnt r64, r64
    RawByte = 13,  // aux = literal opcode byte
    Bsr     = 14,  // baseline: bsr r64, r64
    Bsf     = 15,  // baseline: bsf r64, r64
    CpuidEx   = 16,  // baseline x64: __cpuid(leaf, subleaf, out_ptr)
    Xgetbv    = 17,  // OSXSAVE-guarded x64: __xgetbv(xcr) -> u64
    RawWord32 = 18,  // AArch64: aux = literal 32-bit instruction word ("dw")
}

// --- Three-Address IR Opcodes ---
enum IROp {
    Nop        = 0,
    Label      = 1,   // dst = label_id
    ConstI     = 2,   // dst = vreg, imm = i64, tid
    ConstF     = 3,   // dst = vreg, imm = f64/f32 bits, tid
    Mov        = 4,   // dst = vreg, a = src, tid
    SlotLoad   = 5,   // dst = vreg, imm = local_slot_idx, tid
    SlotStore  = 6,   // a = val_vreg, imm = local_slot_idx, tid
    LeaLocal   = 7,   // dst = vreg, imm = local_slot_idx
    LeaGlobal  = 8,   // dst = vreg, imm = global_idx
    LeaRodata  = 9,   // dst = vreg, imm = ro_off
    LeaFn      = 10,  // dst = vreg, imm = fn_idx
    Load       = 11,  // dst = vreg, a = addr_vreg, imm = disp32, tid = val_tid
    Store      = 12,  // a = addr_vreg, b = val_vreg, imm = disp32, tid = val_tid
    Memcpy     = 13,  // a = dst_addr, b = src_addr, imm = byte_size
    Memzero    = 14,  // a = dst_addr, imm = byte_size
    LoadIdx    = 15,  // dst = *(tid*)(a + b * aux + imm)  [SIB indexed load]
    StoreIdx   = 16,  // *(tid*)(a + b * aux + imm) = sret [SIB indexed store]

    // Integer binary (dst = a op b)
    Add  = 20,
    Sub  = 21,
    Mul  = 22,
    SDiv = 23,
    UDiv = 24,
    SRem = 25,
    URem = 26,
    And  = 27,
    Or   = 28,
    Xor  = 29,
    Shl  = 30,
    Sar  = 31,
    Shr  = 32,
    UMulHi = 33, // dst = high 64 bits of (u128)a * (u128)b
    SMulHi = 34, // dst = high 64 bits of (i128)a * (i128)b

    // Integer unary (dst = op a)
    Neg    = 35,
    BitNot = 36,
    LNot   = 37,

    // Integer compare (dst = (a cmp b) ? 1 : 0)
    Eq  = 40,
    Ne  = 41,
    SLt = 42,
    SLe = 43,
    SGt = 44,
    SGe = 45,
    ULt = 46,
    ULe = 47,
    UGt = 48,
    UGe = 49,

    // Scalar float (f32 or f64 per tid)
    FAdd  = 50,
    FSub  = 51,
    FMul  = 52,
    FDiv  = 53,
    FNeg  = 54,
    FSqrt = 55,
    FEq   = 56,
    FNe   = 57,
    FLt   = 58,
    FLe   = 59,
    FGt   = 60,
    FGe   = 61,

    // First-class 128-bit SIMD (f32x4, f64x2, i32x4, u32x4, u8x16 per tid)
    VSplat   = 70,  // dst = splat(a)
    VAdd     = 71,
    VSub     = 72,
    VMul     = 73,
    VDiv     = 74,
    VSqrt    = 75,
    VAnd     = 76,
    VOr      = 77,
    VXor     = 78,
    VExtract = 79,  // dst = lane imm of a
    VInsert  = 80,  // dst = insert scalar b into lane imm of a
    VHAdd    = 81,  // dst = horizontal sum of lanes of a -> scalar
    VFma     = 82,  // v3+ FMA: dst = a * b + aux (vfmadd213ss/sd/ps/pd)

    // Conversions & Conditional Select
    Cast   = 85,    // dst = cast(a) from imm (src_tid) -> tid (dst_tid)
    Select = 86,    // dst = (a != 0) ? b : aux  (branchless cmovcc / csel)

    // Control flow
    Jmp  = 90,      // imm = label_id
    BrZ  = 91,      // a = cond, imm = label_id
    BrNZ = 92,      // a = cond, imm = label_id

    // Calls & low-level hardware
    Arg        = 95,  // a = val_vreg, imm = arg_idx, tid = arg_tid
    Call       = 96,  // dst = ret_vreg, imm = fn_idx, aux = arg_cnt, sret = agg_dst_vreg, tid = ret_tid
    CallExtern = 97,  // dst = ret_vreg, imm = ext_idx, aux = arg_cnt, sret = agg_dst_vreg, tid = ret_tid
    CallInd    = 98,  // dst = ret_vreg, a = fnptr_vreg, aux = arg_cnt, sret = agg_dst_vreg, tid = ret_tid
    Syscall    = 99,  // dst = ret_vreg, aux = arg_cnt
    Asm        = 100, // dst = out_vreg, a = in1, b = in2, imm = AsmOp, aux = extra
    Ret        = 101, // a = val_vreg (-1 if void), tid = ret_tid
    BoundsTrap = 102, // a = idx, b = len, imm = line_num -> trap if (u64)idx >= (u64)len
    NullTrap   = 103, // a = ptr, imm = line_num -> trap if ptr == 0
    MemCheck   = 104, // a = ptr, imm = size, aux = line_num -> strict/provenance access check
    ProvCheck  = 105, // a = base_ptr, b = derived_ptr, imm = size, aux = line_num -> provenance check
    AddOvfTrap = 106, // dst = a + b, imm = line, aux = 0(signed)|1(unsigned) -> trap kind 8 on overflow
    SubOvfTrap = 107, // dst = a - b, imm = line, aux = 0(signed)|1(unsigned) -> trap kind 8 on overflow
    MulOvfTrap = 108, // dst = a * b, imm = line, aux = 0(signed)|1(unsigned) -> trap kind 8 on overflow
    ShlOvfTrap = 109, // dst = a << b, imm = line, aux = 0(signed)|1(unsigned) -> trap kind 8 on overflow

    // Architecture-Independent Atomic Operations (8/16/32/64-bit int/bool/ptr + explicit memory ordering)
    AtomicLoad     = 110, // dst = atomic_load(a), imm = ord, tid = elem_tid
    AtomicStore    = 111, // atomic_store(a, b), imm = ord, tid = elem_tid
    AtomicXchg     = 112, // dst = atomic_xchg(a, b), imm = ord, tid = elem_tid
    AtomicCas      = 113, // dst = old_val; cas(a, expected=b, desired=aux), imm = succ|(fail<<4), tid = elem_tid
    AtomicFetchAdd = 114, // dst = fetch_add(a, b), imm = ord, tid = elem_tid
    AtomicFetchSub = 115, // dst = fetch_sub(a, b), imm = ord, tid = elem_tid
    AtomicFetchAnd = 116, // dst = fetch_and(a, b), imm = ord, tid = elem_tid
    AtomicFetchOr  = 117, // dst = fetch_or(a, b), imm = ord, tid = elem_tid
    AtomicFetchXor = 118, // dst = fetch_xor(a, b), imm = ord, tid = elem_tid
    AtomicFence    = 119, // atomic_fence(imm = ord)

    // Proof-Guided Residual Runtime Verification Opcodes
    MemCheckRange = 120, // a = ptr, b = len_vreg (or -1 if const in imm>>2), imm = flags(bit0=write,bit1=cstr), aux = line
    CfiCheck      = 121, // a = fnptr_vreg, imm = expected_sig_hash_u32, aux = line -> 2-inst inline magic check
    ProvExpose    = 122, // a = ptr, aux = line -> PNVI-ae-udi mark allocation exposed
    ProvFromInt   = 123, // a = ptr, aux = line -> PNVI-ae-udi verify int->ptr lands in exposed alloc
    StackObjPush  = 124, // a = addr, imm = size, aux = line -> register address-taken stack object
    StackObjPop   = 125, // a = lo, b = hi, aux = line -> unregister this frame's stack objects in [lo, hi) before return
    RaceCheck     = 126, // a = ptr, imm = width|(is_write<<16), aux = line -> proof-elided FastTrack TSan check
}

struct IRInst {
    op: i64,
    dst: i64,
    a: i64,
    b: i64,
    imm: i64,
    aux: i64,
    sret: i64,      // aggregate return destination address vreg (-1 if scalar/void)
    tid: i64,
    line: i64,      // source line for diagnostics & memory traps
    proof: i64,     // PRF_* proof certificate stamped by static mem_audit.fs
}

// --- Growable Program-Wide Tables (mmap-backed, no fixed caps) ---
var g_consts: *ConstSym = 0
var g_const_cap: i64 = 0
var g_const_cnt: i64 = 0

var g_globals: *GlobalSym = 0
var g_global_cap: i64 = 0
var g_global_cnt: i64 = 0
var g_bss_size: i64 = 0
var g_data_buf: Buf

var g_ext_libs: *ExternLib = 0
var g_ext_lib_cap: i64 = 0
var g_ext_lib_cnt: i64 = 0

var g_ext_fns: *ExternFn = 0
var g_ext_fn_cap: i64 = 0
var g_ext_fn_cnt: i64 = 0

var g_funcs: *FuncInfo = 0
var g_func_cap: i64 = 0
var g_func_cnt: i64 = 0
var g_main_fn_idx: i64 = -1

var g_fn_params: *ParamInfo = 0
var g_fn_param_cap: i64 = 0
var g_fn_param_cnt: i64 = 0

var g_all_slots: *LocalSlot = 0
var g_all_slot_cap: i64 = 0
var g_all_slot_cnt: i64 = 0

var g_mem_contracts: *MemContract = 0
var g_mem_contract_cap: i64 = 0
var g_mem_contract_cnt: i64 = 0

var g_ir: *IRInst = 0
var g_ir_cap: i64 = 0
var g_ir_cnt: i64 = 0
var g_ir_old_ptrs: [64]*u8 = 0
var g_ir_old_bytes: [64]i64 = 0
var g_ir_old_cnt: i64 = 0

// Per-vreg type table (reset per function during lowering & codegen)
var g_vreg_tid: *i64 = 0
var g_vreg_cap: i64 = 0
var g_cur_vreg_cnt: i64 = 0
var g_cur_label_cnt: i64 = 0

// Read-only data buffer (string literals + float/SIMD constants)
var g_rodata: Buf

// Code buffer & Relocations produced by backend_x64.fs / backend_arm64.fs
enum RelocKind {
    FnCall   = 0,  // rel32 in code -> g_funcs[target].code_off
    Rodata   = 1,  // rel32 in code -> rodata_vaddr + target
    GlobalBss = 2, // abs64 or rel32 -> bss_vaddr + target
    GlobalData = 3,// rel32 -> data_vaddr + target
    ImportSlot = 4,// rel32 in `call [rip+disp32]` -> got_or_iat_vaddr + target*8
    FnAddr   = 5,  // rel32 in `lea reg, [rip+disp32]` -> g_funcs[target].code_off
}

enum RelocFmt {
    X64Rel32       = 0, // 4-byte RIP-relative disp32 at code_off
    Arm64Bl26      = 1, // 26-bit signed word branch disp in BL at code_off
    Arm64AdrpAdd   = 2, // ADRP (code_off) + ADD imm12 (code_off+4)
    Arm64AdrpLdr64 = 3, // ADRP (code_off) + 8-byte-scaled LDR imm12 (code_off+4)
}

struct Reloc {
    kind: i64,
    fmt: i64,
    code_off: i64, // offset inside g_code of the patch site
    target: i64,
}

var g_code: Buf
var g_relocs: *Reloc = 0
var g_reloc_cap: i64 = 0
var g_reloc_cnt: i64 = 0

// Auto-rehashing O(1) open-addressing symbol hash tables (-1 = empty)
var g_ht_const: *i64 = 0
var g_ht_const_mask: i64 = 0
var g_ht_global: *i64 = 0
var g_ht_global_mask: i64 = 0
var g_ht_func: *i64 = 0
var g_ht_func_mask: i64 = 0
var g_ht_extfn: *i64 = 0
var g_ht_extfn_mask: i64 = 0

// Growable call-argument buffers (no arbitrary per-call argument cap)
var g_call_arg_v: *i64 = 0     // Frontend recursive call-arg stack (vregs)
var g_call_arg_t: *i64 = 0     // Frontend recursive call-arg stack (tids)
var g_call_arg_cap: i64 = 0
var g_call_arg_top: i64 = 0

var g_pass_arg_a: *i64 = 0     // Shared per-pass non-recursive Arg scratch (vreg or IR idx)
var g_pass_arg_b: *i64 = 0     // Shared per-pass non-recursive Arg scratch (tid)
var g_pass_arg_cap: i64 = 0

fn ir_init() {
    g_const_cap    = 8192
    g_global_cap   = 4096
    g_ext_lib_cap  = 256
    g_ext_fn_cap   = 2048
    g_func_cap     = 4096
    g_fn_param_cap = 16384
    g_all_slot_cap = 32768
    g_mem_contract_cap = 512
    g_ir_cap       = 262144
    g_vreg_cap     = 16384
    g_reloc_cap    = 65536

    g_ht_const_mask  = 16383
    g_ht_global_mask = 8191
    g_ht_func_mask   = 8191
    g_ht_extfn_mask  = 4095

    g_consts    = mmap_alloc_buf(g_const_cap, sizeof(ConstSym)) as *ConstSym
    g_globals   = mmap_alloc_buf(g_global_cap, sizeof(GlobalSym)) as *GlobalSym
    g_ext_libs  = mmap_alloc_buf(g_ext_lib_cap, sizeof(ExternLib)) as *ExternLib
    g_ext_fns   = mmap_alloc_buf(g_ext_fn_cap, sizeof(ExternFn)) as *ExternFn
    g_funcs     = mmap_alloc_buf(g_func_cap, sizeof(FuncInfo)) as *FuncInfo
    g_fn_params = mmap_alloc_buf(g_fn_param_cap, sizeof(ParamInfo)) as *ParamInfo
    g_all_slots = mmap_alloc_buf(g_all_slot_cap, sizeof(LocalSlot)) as *LocalSlot
    g_mem_contracts = mmap_alloc_buf(g_mem_contract_cap, sizeof(MemContract)) as *MemContract
    g_ir        = mmap_alloc_buf(g_ir_cap, sizeof(IRInst)) as *IRInst
    g_vreg_tid  = mmap_alloc_buf(g_vreg_cap, sizeof(i64)) as *i64
    g_relocs    = mmap_alloc_buf(g_reloc_cap, sizeof(Reloc)) as *Reloc

    g_ht_const  = mmap_alloc_buf(g_ht_const_mask + 1, sizeof(i64)) as *i64
    g_ht_global = mmap_alloc_buf(g_ht_global_mask + 1, sizeof(i64)) as *i64
    g_ht_func   = mmap_alloc_buf(g_ht_func_mask + 1, sizeof(i64)) as *i64
    g_ht_extfn  = mmap_alloc_buf(g_ht_extfn_mask + 1, sizeof(i64)) as *i64
    var hi: i64 = 0
    while hi <= g_ht_const_mask  { g_ht_const[hi]  = -1; hi += 1 }
    hi = 0
    while hi <= g_ht_global_mask { g_ht_global[hi] = -1; hi += 1 }
    hi = 0
    while hi <= g_ht_func_mask   { g_ht_func[hi]   = -1; hi += 1 }
    hi = 0
    while hi <= g_ht_extfn_mask  { g_ht_extfn[hi]  = -1; hi += 1 }

    buf_init(&g_rodata, 4 * 1024 * 1024)
    buf_init(&g_data_buf, 1 * 1024 * 1024)
    buf_init(&g_code, 8 * 1024 * 1024)

    g_const_cnt = 0
    g_global_cnt = 0
    g_bss_size = 0
    g_ext_lib_cnt = 0
    g_ext_fn_cnt = 0
    g_func_cnt = 0
    g_main_fn_idx = -1
    g_fn_param_cnt = 0
    g_all_slot_cnt = 0
    g_mem_contract_cnt = 0
    g_ir_cnt = 0
    g_ir_old_cnt = 0
    g_reloc_cnt = 0

    g_call_arg_cap = 256
    g_call_arg_v = arena_alloc(g_call_arg_cap * sizeof(i64)) as *i64
    g_call_arg_t = arena_alloc(g_call_arg_cap * sizeof(i64)) as *i64
    g_call_arg_top = 0

    g_pass_arg_cap = 256
    g_pass_arg_a = arena_alloc(g_pass_arg_cap * sizeof(i64)) as *i64
    g_pass_arg_b = arena_alloc(g_pass_arg_cap * sizeof(i64)) as *i64
}

fn consts_ensure_cap(need: i64) {
    if need <= g_const_cap { return }
    g_consts = mmap_grow_buf(g_consts as *u8, g_const_cap, sizeof(ConstSym), need, &g_const_cap) as *ConstSym
}

fn globals_ensure_cap(need: i64) {
    if need <= g_global_cap { return }
    g_globals = mmap_grow_buf(g_globals as *u8, g_global_cap, sizeof(GlobalSym), need, &g_global_cap) as *GlobalSym
}

fn funcs_ensure_cap(need: i64) {
    if need <= g_func_cap { return }
    g_funcs = mmap_grow_buf(g_funcs as *u8, g_func_cap, sizeof(FuncInfo), need, &g_func_cap) as *FuncInfo
}

fn fn_param_push(nh: u64, tid: i64) {
    if g_fn_param_cnt >= g_fn_param_cap {
        g_fn_params = mmap_grow_buf(g_fn_params as *u8, g_fn_param_cap, sizeof(ParamInfo), g_fn_param_cnt + 1, &g_fn_param_cap) as *ParamInfo
    }
    let pi = g_fn_param_cnt
    g_fn_param_cnt += 1
    g_fn_params[pi].name_hash = nh
    g_fn_params[pi].type_id = tid
}

fn all_slots_ensure_cap(need: i64) {
    if need <= g_all_slot_cap { return }
    g_all_slots = mmap_grow_buf(g_all_slots as *u8, g_all_slot_cap, sizeof(LocalSlot), need, &g_all_slot_cap) as *LocalSlot
}

fn ir_reclaim_old() {
    var i: i64 = 0
    while i < g_ir_old_cnt {
        sys_munmap(g_ir_old_ptrs[i], g_ir_old_bytes[i])
        i += 1
    }
    g_ir_old_cnt = 0
}

fn ir_grow() {
    let old_ptr = g_ir as *u8
    let old_cap = g_ir_cap
    let old_bytes = align_up(old_cap * sizeof(IRInst), 4096)
    let ncap = old_cap * 2
    let new_bytes = align_up(ncap * sizeof(IRInst), 4096)
    let np = sys_mmap(new_bytes)
    mem_copy(np, old_ptr, old_cap * sizeof(IRInst))
    g_ir = np as *IRInst
    g_ir_cap = ncap
    if g_ir_old_cnt < 64 {
        g_ir_old_ptrs[g_ir_old_cnt] = old_ptr
        g_ir_old_bytes[g_ir_old_cnt] = old_bytes
        g_ir_old_cnt += 1
    }
}

fn call_arg_push(v: i64, tid: i64) {
    if g_call_arg_top >= g_call_arg_cap {
        let ncap = g_call_arg_cap * 2
        let nv = arena_alloc(ncap * sizeof(i64)) as *i64
        let nt = arena_alloc(ncap * sizeof(i64)) as *i64
        mem_copy(nv as *u8, g_call_arg_v as *u8, g_call_arg_top * sizeof(i64))
        mem_copy(nt as *u8, g_call_arg_t as *u8, g_call_arg_top * sizeof(i64))
        g_call_arg_v = nv
        g_call_arg_t = nt
        g_call_arg_cap = ncap
    }
    g_call_arg_v[g_call_arg_top] = v
    g_call_arg_t[g_call_arg_top] = tid
    g_call_arg_top += 1
}

fn pass_arg_reserve(need: i64) {
    if need <= g_pass_arg_cap { return }
    var ncap = g_pass_arg_cap * 2
    while ncap < need { ncap = ncap * 2 }
    let na = arena_alloc(ncap * sizeof(i64)) as *i64
    let nb = arena_alloc(ncap * sizeof(i64)) as *i64
    mem_copy(na as *u8, g_pass_arg_a as *u8, g_pass_arg_cap * sizeof(i64))
    mem_copy(nb as *u8, g_pass_arg_b as *u8, g_pass_arg_cap * sizeof(i64))
    g_pass_arg_a = na
    g_pass_arg_b = nb
    g_pass_arg_cap = ncap
}

fn add_reloc_fmt(kind: i64, fmt: i64, code_off: i64, target: i64) {
    if g_reloc_cnt >= g_reloc_cap {
        g_relocs = mmap_grow_buf(g_relocs as *u8, g_reloc_cap, sizeof(Reloc), g_reloc_cnt + 1, &g_reloc_cap) as *Reloc
    }
    let idx = g_reloc_cnt
    g_reloc_cnt += 1
    g_relocs[idx].kind = kind
    g_relocs[idx].fmt = fmt
    g_relocs[idx].code_off = code_off
    g_relocs[idx].target = target
}

fn add_reloc(kind: i64, code_off: i64, target: i64) {
    add_reloc_fmt(kind, RelocFmt.X64Rel32, code_off, target)
}

fn ir_new_vreg(tid: i64) -> i64 {
    let v = g_cur_vreg_cnt
    g_cur_vreg_cnt += 1
    if v >= g_vreg_cap {
        g_vreg_tid = mmap_grow_buf(g_vreg_tid as *u8, g_vreg_cap, sizeof(i64), v + 1, &g_vreg_cap) as *i64
    }
    g_vreg_tid[v] = tid
    return v
}

fn ir_new_label() -> i64 {
    let l = g_cur_label_cnt
    g_cur_label_cnt += 1
    return l
}

fn cfi_type_class(tid: i64) -> u64 {
    if tid <= 0 || tid == TID_VOID { return 0 as u64 }
    let k = g_types[tid].kind
    if k == TypeKind.F32 || k == TypeKind.F64 { return 2 as u64 }
    if type_is_simd(tid) { return 3 as u64 }
    if type_is_aggregate(tid) { return (4 + (type_sizeof(tid) & 0xFFFF)) as u64 }
    return 1 as u64 // scalar int / bool / ptr / fnptr (1 GPR)
}

fn cfi_sig_hash_fn(fi: i64) -> i64 {
    var h: u64 = 0x9E3779B9 as u64
    let pcnt = g_funcs[fi].param_cnt
    let pstart = g_funcs[fi].param_start
    h = (h ^ (pcnt as u64)) * (0x01000193 as u64)
    h = (h ^ cfi_type_class(g_funcs[fi].ret_tid)) * (0x01000193 as u64)
    var k: i64 = 0
    while k < pcnt {
        h = (h ^ cfi_type_class(g_fn_params[pstart + k].type_id)) * (0x01000193 as u64)
        k += 1
    }
    let m: u64 = ((h ^ (h >> 16)) & (0xFFFFFFFF as u64)) | (0x80000001 as u64)
    return (m & (0xFFFFFFFF as u64)) as i64
}

fn cfi_sig_hash_fnptr(tid: i64) -> i64 {
    if tid < 0 || g_types[tid].kind != TypeKind.FnPtr { return 0 }
    var h: u64 = 0x9E3779B9 as u64
    let pcnt = g_types[tid].count
    let pstart = g_types[tid].param_start
    h = (h ^ (pcnt as u64)) * (0x01000193 as u64)
    h = (h ^ cfi_type_class(g_types[tid].inner)) * (0x01000193 as u64)
    var k: i64 = 0
    while k < pcnt {
        h = (h ^ cfi_type_class(g_fnptr_params[pstart + k])) * (0x01000193 as u64)
        k += 1
    }
    let m: u64 = ((h ^ (h >> 16)) & (0xFFFFFFFF as u64)) | (0x80000001 as u64)
    return (m & (0xFFFFFFFF as u64)) as i64
}

fn mem_contract_push(kind: i64, ptr_arg: i64, len_arg: i64) -> i64 {
    if g_mem_contract_cnt >= g_mem_contract_cap {
        g_mem_contracts = mmap_grow_buf(g_mem_contracts as *u8, g_mem_contract_cap, sizeof(MemContract), g_mem_contract_cnt + 1, &g_mem_contract_cap) as *MemContract
    }
    let idx = g_mem_contract_cnt
    g_mem_contract_cnt += 1
    g_mem_contracts[idx].kind = kind
    g_mem_contracts[idx].ptr_arg = ptr_arg
    g_mem_contracts[idx].len_arg = len_arg
    return idx
}

fn ir_emit(op: i64, dst: i64, a: i64, b: i64, imm: i64, tid: i64) -> i64 {
    if g_ir_cnt >= g_ir_cap {
        ir_grow()
    }
    let idx = g_ir_cnt
    g_ir_cnt += 1
    g_ir[idx].op = op
    g_ir[idx].dst = dst
    g_ir[idx].a = a
    g_ir[idx].b = b
    g_ir[idx].imm = imm
    g_ir[idx].aux = 0
    g_ir[idx].sret = -1
    g_ir[idx].tid = tid
    // IR for a construct is emitted once its last token has been consumed, so the line is that token's.
    // The lookahead token can already be on the next line (a call statement ending its line), which made
    // traps and audit diagnostics name the following line.
    if g_tok_pos > 0 && g_tok_pos <= g_tok_cnt {
        g_ir[idx].line = g_toks[g_tok_pos - 1].line
    } else if g_tok_pos < g_tok_cnt {
        g_ir[idx].line = g_toks[g_tok_pos].line
    } else {
        g_ir[idx].line = 0
    }
    g_ir[idx].proof = 0
    return idx
}

fn ir_emit_aux(op: i64, dst: i64, a: i64, b: i64, imm: i64, aux: i64) -> i64 {
    let idx = ir_emit(op, dst, a, b, imm, TID_I64)
    g_ir[idx].aux = aux
    return idx
}

fn rodata_add_str(raw: *u8, len: i64) -> i64 {
    let start = g_rodata.len
    var i: i64 = 0
    while i < len {
        var ch = raw[i]
        i += 1
        if ch == '\\' && i < len {
            let e = raw[i]
            i += 1
            if e == 'n'      { ch = 10 as u8 }
            else if e == 't' { ch = 9 as u8 }
            else if e == 'r' { ch = 13 as u8 }
            else if e == '0' { ch = 0 as u8 }
            else             { ch = e }
        }
        buf_u8(&g_rodata, ch as i64)
    }
    buf_u8(&g_rodata, 0)
    return start
}

fn rodata_add_f64(bits: i64) -> i64 {
    buf_align(&g_rodata, 8)
    let off = g_rodata.len
    buf_u64(&g_rodata, bits)
    return off
}

fn rodata_add_f32(bits32: i64) -> i64 {
    buf_align(&g_rodata, 4)
    let off = g_rodata.len
    buf_u32(&g_rodata, bits32)
    return off
}

fn rodata_add_u128(lo: i64, hi: i64) -> i64 {
    buf_align(&g_rodata, 16)
    let off = g_rodata.len
    buf_u64(&g_rodata, lo)
    buf_u64(&g_rodata, hi)
    return off
}

// --- Auto-Rehashing O(1) Hash-Table Symbol Helpers ---
fn const_ht_rehash() {
    let old_len = g_ht_const_mask + 1
    let new_len = old_len * 2
    let new_mask = new_len - 1
    let nht = mmap_alloc_buf(new_len, sizeof(i64)) as *i64
    var hi: i64 = 0
    while hi < new_len { nht[hi] = -1; hi += 1 }
    let old_ht = g_ht_const
    g_ht_const = nht
    g_ht_const_mask = new_mask
    var i: i64 = 0
    while i < g_const_cnt {
        var slot = (g_consts[i].name_hash as i64) & g_ht_const_mask
        while g_ht_const[slot] >= 0 { slot = (slot + 1) & g_ht_const_mask }
        g_ht_const[slot] = i
        i += 1
    }
    sys_munmap(old_ht as *u8, align_up(old_len * sizeof(i64), 4096))
}

fn const_ht_put(h: u64, idx: i64) {
    var slot = (h as i64) & g_ht_const_mask
    while g_ht_const[slot] >= 0 { slot = (slot + 1) & g_ht_const_mask }
    g_ht_const[slot] = idx
    if g_const_cnt * 2 >= g_ht_const_mask + 1 { const_ht_rehash() }
}

fn const_find(h: u64) -> i64 {
    var slot = (h as i64) & g_ht_const_mask
    while true {
        let idx = g_ht_const[slot]
        if idx < 0 { return -1 }
        if g_consts[idx].name_hash == h { return idx }
        slot = (slot + 1) & g_ht_const_mask
    }
    return -1
}

fn global_ht_rehash() {
    let old_len = g_ht_global_mask + 1
    let new_len = old_len * 2
    let new_mask = new_len - 1
    let nht = mmap_alloc_buf(new_len, sizeof(i64)) as *i64
    var hi: i64 = 0
    while hi < new_len { nht[hi] = -1; hi += 1 }
    let old_ht = g_ht_global
    g_ht_global = nht
    g_ht_global_mask = new_mask
    var i: i64 = 0
    while i < g_global_cnt {
        var slot = (g_globals[i].name_hash as i64) & g_ht_global_mask
        while g_ht_global[slot] >= 0 { slot = (slot + 1) & g_ht_global_mask }
        g_ht_global[slot] = i
        i += 1
    }
    sys_munmap(old_ht as *u8, align_up(old_len * sizeof(i64), 4096))
}

fn global_ht_put(h: u64, idx: i64) {
    var slot = (h as i64) & g_ht_global_mask
    while g_ht_global[slot] >= 0 { slot = (slot + 1) & g_ht_global_mask }
    g_ht_global[slot] = idx
    if g_global_cnt * 2 >= g_ht_global_mask + 1 { global_ht_rehash() }
}

fn global_find(h: u64) -> i64 {
    var slot = (h as i64) & g_ht_global_mask
    while true {
        let idx = g_ht_global[slot]
        if idx < 0 { return -1 }
        if g_globals[idx].name_hash == h { return idx }
        slot = (slot + 1) & g_ht_global_mask
    }
    return -1
}

fn func_ht_rehash() {
    let old_len = g_ht_func_mask + 1
    let new_len = old_len * 2
    let new_mask = new_len - 1
    let nht = mmap_alloc_buf(new_len, sizeof(i64)) as *i64
    var hi: i64 = 0
    while hi < new_len { nht[hi] = -1; hi += 1 }
    let old_ht = g_ht_func
    g_ht_func = nht
    g_ht_func_mask = new_mask
    var i: i64 = 0
    while i < g_func_cnt {
        var slot = (g_funcs[i].name_hash as i64) & g_ht_func_mask
        while g_ht_func[slot] >= 0 { slot = (slot + 1) & g_ht_func_mask }
        g_ht_func[slot] = i
        i += 1
    }
    sys_munmap(old_ht as *u8, align_up(old_len * sizeof(i64), 4096))
}

fn func_ht_put(h: u64, idx: i64) {
    var slot = (h as i64) & g_ht_func_mask
    while g_ht_func[slot] >= 0 { slot = (slot + 1) & g_ht_func_mask }
    g_ht_func[slot] = idx
    if g_func_cnt * 2 >= g_ht_func_mask + 1 { func_ht_rehash() }
}

fn func_find(h: u64) -> i64 {
    var slot = (h as i64) & g_ht_func_mask
    while true {
        let idx = g_ht_func[slot]
        if idx < 0 { return -1 }
        if g_funcs[idx].name_hash == h { return idx }
        slot = (slot + 1) & g_ht_func_mask
    }
    return -1
}

fn extern_lib_intern(name: *u8) -> i64 {
    let h = fnv1a_cstr(name)
    var i: i64 = 0
    while i < g_ext_lib_cnt {
        if g_ext_libs[i].name_hash == h {
            return i
        }
        i += 1
    }
    if g_ext_lib_cnt >= g_ext_lib_cap {
        g_ext_libs = mmap_grow_buf(g_ext_libs as *u8, g_ext_lib_cap, sizeof(ExternLib), g_ext_lib_cnt + 1, &g_ext_lib_cap) as *ExternLib
    }
    let idx = g_ext_lib_cnt
    g_ext_lib_cnt += 1
    g_ext_libs[idx].name = name
    g_ext_libs[idx].name_hash = h
    g_ext_libs[idx].dynstr_off = 0
    return idx
}

fn extern_fn_ht_rehash() {
    let old_len = g_ht_extfn_mask + 1
    let new_len = old_len * 2
    let new_mask = new_len - 1
    let nht = mmap_alloc_buf(new_len, sizeof(i64)) as *i64
    var hi: i64 = 0
    while hi < new_len { nht[hi] = -1; hi += 1 }
    let old_ht = g_ht_extfn
    g_ht_extfn = nht
    g_ht_extfn_mask = new_mask
    var i: i64 = 0
    while i < g_ext_fn_cnt {
        var slot = (g_ext_fns[i].name_hash as i64) & g_ht_extfn_mask
        while g_ht_extfn[slot] >= 0 { slot = (slot + 1) & g_ht_extfn_mask }
        g_ht_extfn[slot] = i
        i += 1
    }
    sys_munmap(old_ht as *u8, align_up(old_len * sizeof(i64), 4096))
}

fn extern_fn_ht_put(h: u64, idx: i64) {
    var slot = (h as i64) & g_ht_extfn_mask
    while g_ht_extfn[slot] >= 0 { slot = (slot + 1) & g_ht_extfn_mask }
    g_ht_extfn[slot] = idx
    if g_ext_fn_cnt * 2 >= g_ht_extfn_mask + 1 { extern_fn_ht_rehash() }
}

fn extern_fn_find(h: u64) -> i64 {
    var slot = (h as i64) & g_ht_extfn_mask
    while true {
        let idx = g_ht_extfn[slot]
        if idx < 0 { return -1 }
        if g_ext_fns[idx].name_hash == h { return idx }
        slot = (slot + 1) & g_ht_extfn_mask
    }
    return -1
}

fn extern_fn_add_mod(mh: u64, name_hash: u64, sym_name: *u8, lib_name: *u8, ret_tid: i64, abi: i64) -> i64 {
    var slot = (name_hash as i64) & g_ht_extfn_mask
    while true {
        let cur = g_ht_extfn[slot]
        if cur < 0 { break }
        if g_ext_fns[cur].mod_hash == mh && g_ext_fns[cur].name_hash == name_hash {
            return cur
        }
        slot = (slot + 1) & g_ht_extfn_mask
    }
    let lib_idx = extern_lib_intern(lib_name)
    if g_ext_fn_cnt >= g_ext_fn_cap {
        g_ext_fns = mmap_grow_buf(g_ext_fns as *u8, g_ext_fn_cap, sizeof(ExternFn), g_ext_fn_cnt + 1, &g_ext_fn_cap) as *ExternFn
    }
    let idx = g_ext_fn_cnt
    g_ext_fn_cnt += 1
    g_ext_fns[idx].name_hash = name_hash
    g_ext_fns[idx].mod_hash = mh
    g_ext_fns[idx].sym_name = sym_name
    g_ext_fns[idx].lib_idx = lib_idx
    g_ext_fns[idx].ret_tid = ret_tid
    g_ext_fns[idx].abi = abi
    g_ext_fns[idx].param_start = 0
    g_ext_fns[idx].param_cnt = 0
    g_ext_fns[idx].got_slot_idx = idx
    extern_fn_ht_put(name_hash, idx)
    return idx
}

fn extern_fn_add(name_hash: u64, sym_name: *u8, lib_name: *u8, ret_tid: i64, abi: i64) -> i64 {
    let existing = extern_fn_find(name_hash)
    if existing >= 0 {
        return existing
    }
    return extern_fn_add_mod(0 as u64, name_hash, sym_name, lib_name, ret_tid, abi)
}

fn ir_op_name(op: i64) -> *u8 {
    if op == IROp.Nop        { return "nop" }
    if op == IROp.Label      { return "label" }
    if op == IROp.ConstI     { return "const_i" }
    if op == IROp.ConstF     { return "const_f" }
    if op == IROp.Mov        { return "mov" }
    if op == IROp.SlotLoad   { return "slot_load" }
    if op == IROp.SlotStore  { return "slot_store" }
    if op == IROp.LeaLocal   { return "lea_local" }
    if op == IROp.LeaGlobal  { return "lea_global" }
    if op == IROp.LeaRodata  { return "lea_rodata" }
    if op == IROp.LeaFn      { return "lea_fn" }
    if op == IROp.Load       { return "load" }
    if op == IROp.Store      { return "store" }
    if op == IROp.Memcpy     { return "memcpy" }
    if op == IROp.Memzero    { return "memzero" }
    if op == IROp.LoadIdx    { return "load_idx" }
    if op == IROp.StoreIdx   { return "store_idx" }
    if op == IROp.Add        { return "add" }
    if op == IROp.Sub        { return "sub" }
    if op == IROp.Mul        { return "mul" }
    if op == IROp.SDiv       { return "sdiv" }
    if op == IROp.UDiv       { return "udiv" }
    if op == IROp.SRem       { return "srem" }
    if op == IROp.URem       { return "urem" }
    if op == IROp.And        { return "and" }
    if op == IROp.Or         { return "or" }
    if op == IROp.Xor        { return "xor" }
    if op == IROp.Shl        { return "shl" }
    if op == IROp.Sar        { return "sar" }
    if op == IROp.Shr        { return "shr" }
    if op == IROp.UMulHi     { return "umulhi" }
    if op == IROp.SMulHi     { return "smulhi" }
    if op == IROp.Neg        { return "neg" }
    if op == IROp.BitNot     { return "bitnot" }
    if op == IROp.LNot       { return "lnot" }
    if op == IROp.Eq         { return "eq" }
    if op == IROp.Ne         { return "ne" }
    if op == IROp.SLt        { return "slt" }
    if op == IROp.SLe        { return "sle" }
    if op == IROp.SGt        { return "sgt" }
    if op == IROp.SGe        { return "sge" }
    if op == IROp.ULt        { return "ult" }
    if op == IROp.ULe        { return "ule" }
    if op == IROp.UGt        { return "ugt" }
    if op == IROp.UGe        { return "uge" }
    if op == IROp.FAdd       { return "fadd" }
    if op == IROp.FSub       { return "fsub" }
    if op == IROp.FMul       { return "fmul" }
    if op == IROp.FDiv       { return "fdiv" }
    if op == IROp.FNeg       { return "fneg" }
    if op == IROp.FSqrt      { return "fsqrt" }
    if op == IROp.FEq        { return "feq" }
    if op == IROp.FNe        { return "fne" }
    if op == IROp.FLt        { return "flt" }
    if op == IROp.FLe        { return "fle" }
    if op == IROp.FGt        { return "fgt" }
    if op == IROp.FGe        { return "fge" }
    if op == IROp.VSplat     { return "vsplat" }
    if op == IROp.VAdd       { return "vadd" }
    if op == IROp.VSub       { return "vsub" }
    if op == IROp.VMul       { return "vmul" }
    if op == IROp.VDiv       { return "vdiv" }
    if op == IROp.VSqrt      { return "vsqrt" }
    if op == IROp.VAnd       { return "vand" }
    if op == IROp.VOr        { return "vor" }
    if op == IROp.VXor       { return "vxor" }
    if op == IROp.VExtract   { return "vextract" }
    if op == IROp.VInsert    { return "vinsert" }
    if op == IROp.VHAdd      { return "vhadd" }
    if op == IROp.VFma       { return "vfma" }
    if op == IROp.Cast       { return "cast" }
    if op == IROp.Select     { return "select" }
    if op == IROp.Jmp        { return "jmp" }
    if op == IROp.BrZ        { return "brz" }
    if op == IROp.BrNZ       { return "brnz" }
    if op == IROp.Arg        { return "arg" }
    if op == IROp.Call       { return "call" }
    if op == IROp.CallExtern { return "call_ext" }
    if op == IROp.CallInd    { return "call_ind" }
    if op == IROp.Syscall    { return "syscall" }
    if op == IROp.Asm        { return "asm" }
    if op == IROp.Ret        { return "ret" }
    if op == IROp.BoundsTrap { return "bounds_trap" }
    if op == IROp.NullTrap   { return "null_trap" }
    if op == IROp.MemCheck       { return "mem_check" }
    if op == IROp.ProvCheck      { return "prov_check" }
    if op == IROp.AddOvfTrap     { return "add_ovf" }
    if op == IROp.SubOvfTrap     { return "sub_ovf" }
    if op == IROp.MulOvfTrap     { return "mul_ovf" }
    if op == IROp.ShlOvfTrap     { return "shl_ovf" }
    if op == IROp.AtomicLoad     { return "atomic_load" }
    if op == IROp.AtomicStore    { return "atomic_store" }
    if op == IROp.AtomicXchg     { return "atomic_xchg" }
    if op == IROp.AtomicCas      { return "atomic_cas" }
    if op == IROp.AtomicFetchAdd { return "atomic_fadd" }
    if op == IROp.AtomicFetchSub { return "atomic_fsub" }
    if op == IROp.AtomicFetchAnd { return "atomic_fand" }
    if op == IROp.AtomicFetchOr  { return "atomic_for" }
    if op == IROp.AtomicFetchXor { return "atomic_fxor" }
    if op == IROp.AtomicFence    { return "atomic_fence" }
    if op == IROp.MemCheckRange  { return "mem_check_range" }
    if op == IROp.CfiCheck       { return "cfi_check" }
    if op == IROp.ProvExpose     { return "prov_expose" }
    if op == IROp.ProvFromInt    { return "prov_from_int" }
    if op == IROp.StackObjPush   { return "stack_obj_push" }
    if op == IROp.StackObjPop    { return "stack_obj_pop" }
    if op == IROp.RaceCheck      { return "race_check" }
    return "op?"
}

fn ir_count_live_insts() -> i64 {
    var total: i64 = 0
    var fi: i64 = 0
    while fi < g_func_cnt {
        if g_funcs[fi].defined != 0 && g_funcs[fi].is_runtime_fn == 0 {
            let s = g_funcs[fi].ir_start
            let n = g_funcs[fi].ir_count
            var i: i64 = 0
            while i < n {
                if g_ir[s + i].op != IROp.Nop { total += 1 }
                i += 1
            }
        }
        fi += 1
    }
    return total
}

fn ir_dump_program(tag: *u8) {
    eprint_cstr("=== IR DUMP (")
    eprint_cstr(tag)
    eprint_cstr(") ===\n")
    var fi: i64 = 0
    while fi < g_func_cnt {
        if g_funcs[fi].defined != 0 && g_funcs[fi].is_runtime_fn == 0 {
            eprint_cstr("fn ")
            if g_funcs[fi].name_ptr != null && g_funcs[fi].name_len > 0 {
                eprint_str(g_funcs[fi].name_ptr, g_funcs[fi].name_len)
            } else {
                eprint_cstr("<anon>")
            }
            eprint_cstr(" [vregs="); eprint_i64(g_funcs[fi].vreg_count)
            eprint_cstr(" slots="); eprint_i64(g_funcs[fi].slot_count)
            eprint_cstr(" labels="); eprint_i64(g_funcs[fi].label_count)
            eprint_cstr("]:\n")
            let s = g_funcs[fi].ir_start
            let n = g_funcs[fi].ir_count
            var i: i64 = 0
            while i < n {
                let inst = &g_ir[s + i]
                if inst.op == IROp.Nop { i += 1; continue }
                if inst.op == IROp.Label {
                    eprint_cstr("  L"); eprint_i64(inst.dst); eprint_cstr(":\n")
                    i += 1
                    continue
                }
                eprint_cstr("    "); eprint_i64(i); eprint_cstr(": ")
                if inst.dst >= 0 { eprint_cstr("v"); eprint_i64(inst.dst); eprint_cstr(" = ") }
                eprint_cstr(ir_op_name(inst.op))
                if inst.a >= 0 { eprint_cstr(" v"); eprint_i64(inst.a) }
                if inst.b >= 0 { eprint_cstr(", v"); eprint_i64(inst.b) }
                if inst.sret >= 0 { eprint_cstr(" sret=v"); eprint_i64(inst.sret) }
                if inst.imm != 0 || inst.op == IROp.ConstI || inst.op == IROp.Jmp || inst.op == IROp.BrZ || inst.op == IROp.BrNZ || inst.op == IROp.SlotLoad || inst.op == IROp.SlotStore || inst.op == IROp.LeaLocal {
                    eprint_cstr(" imm="); eprint_i64(inst.imm)
                }
                if inst.aux != 0 { eprint_cstr(" aux="); eprint_i64(inst.aux) }
                eprint_cstr(" (tid="); eprint_i64(inst.tid); eprint_cstr(")\n")
                i += 1
            }
        }
        fi += 1
    }
}
