// =============================================================================
// FicshScript Compiler (ficshc) — Tiered Runtime Memory Verification
// =============================================================================
// Implements all 4 runtime memory tiers:
//   --memory=off        (0): Zero checks, zero hooks, bare-metal speed
//   --memory=fast       (1): DEFAULT (even in -O2!). Slice bounds checks,
//                            null-deref traps, O(1) alloc/free double-free &
//                            invalid-free traps, and exit leak summary
//   --memory=strict     (2): Adds compiler-emitted MemCheck on heap accesses,
//                            fast [min,max) external FFI bypass, 0xDD poison +
//                            quarantine UAF & heap buffer overflow detection
//   --memory=provenance (3): Adds spatial+temporal pointer-arithmetic provenance
//                            verification (catches cross-object overflow!)
// =============================================================================

var g_rt_fn_trap: i64 = -1
var g_rt_fn_on_alloc: i64 = -1
var g_rt_fn_on_free: i64 = -1
var g_rt_fn_pre_realloc: i64 = -1
var g_rt_fn_on_realloc: i64 = -1
var g_rt_fn_on_exit: i64 = -1
var g_rt_fn_check_access: i64 = -1
var g_rt_fn_check_prov: i64 = -1
var g_rt_gl_min_addr: i64 = -1
var g_rt_gl_max_addr: i64 = -1
var g_rt_program_has_allocs: i64 = 0

var g_rt_v_nonnull: *i64 = 0
var g_rt_v_static: *i64 = 0
var g_rt_v_pbase: *i64 = 0
var g_rt_v_slot: *i64 = 0
var g_rt_s_static: *i64 = 0
var g_rt_s_nonnull: *i64 = 0
var g_rt_s_pbase: *i64 = 0

fn mem_rt_init() {
    g_rt_v_nonnull  = arena_alloc(MAX_VREGS * sizeof(i64)) as *i64
    g_rt_v_static   = arena_alloc(MAX_VREGS * sizeof(i64)) as *i64
    g_rt_v_pbase    = arena_alloc(MAX_VREGS * sizeof(i64)) as *i64
    g_rt_v_slot     = arena_alloc(MAX_VREGS * sizeof(i64)) as *i64
    g_rt_s_static   = arena_alloc(4096 * sizeof(i64)) as *i64
    g_rt_s_nonnull  = arena_alloc(4096 * sizeof(i64)) as *i64
    g_rt_s_pbase    = arena_alloc(4096 * sizeof(i64)) as *i64
    g_rt_fn_trap = -1
    g_rt_fn_on_alloc = -1
    g_rt_fn_on_free = -1
    g_rt_fn_pre_realloc = -1
    g_rt_fn_on_realloc = -1
    g_rt_fn_on_exit = -1
    g_rt_fn_check_access = -1
    g_rt_fn_check_prov = -1
    g_rt_gl_min_addr = -1
    g_rt_gl_max_addr = -1
    g_rt_program_has_allocs = 0
}

fn rt_emit_line(b: *Buf, s: *u8) {
    let n = cstr_len(s)
    buf_bytes(b, s, n)
    buf_u8(b, 10)
}

// Inject self-contained cross-platform (Linux + Windows) FicshScript runtime when g_mem_mode >= 1
fn mem_rt_inject_source() {
    if g_mem_mode == 0 {
        return
    }
    var src: Buf
    buf_init(&src, 32768)

    // Platform stderr write & abort helpers (Linux syscalls / Windows kernel32)
    rt_emit_line(&src, "@cfg(os == \"windows\")")
    rt_emit_line(&src, "@link_name(\"GetStdHandle\")")
    rt_emit_line(&src, "extern \"kernel32.dll\" fn __ficsh_rt_win_stdh(n: i32) -> *void")
    rt_emit_line(&src, "@cfg(os == \"windows\")")
    rt_emit_line(&src, "@link_name(\"WriteFile\")")
    rt_emit_line(&src, "extern \"kernel32.dll\" fn __ficsh_rt_win_write(h: *void, p: *u8, n: u32, w: *u32, ov: *void) -> i32")
    rt_emit_line(&src, "@cfg(os == \"windows\")")
    rt_emit_line(&src, "@link_name(\"ExitProcess\")")
    rt_emit_line(&src, "extern \"kernel32.dll\" fn __ficsh_rt_win_exit(code: u32)")

    rt_emit_line(&src, "fn __ficsh_rt_ewrite(p: *u8, n: i64) {")
    rt_emit_line(&src, "    comptime if os == \"windows\" {")
    rt_emit_line(&src, "        let h = __ficsh_rt_win_stdh(-12 as i32)")
    rt_emit_line(&src, "        var wr: u32 = 0 as u32")
    rt_emit_line(&src, "        __ficsh_rt_win_write(h, p, n as u32, &wr, null)")
    rt_emit_line(&src, "    } else {")
    rt_emit_line(&src, "        syscall(1, 2, p, n)")
    rt_emit_line(&src, "    }")
    rt_emit_line(&src, "}")

    rt_emit_line(&src, "fn __ficsh_rt_abort() {")
    rt_emit_line(&src, "    comptime if os == \"windows\" {")
    rt_emit_line(&src, "        __ficsh_rt_win_exit(134 as u32)")
    rt_emit_line(&src, "    } else {")
    rt_emit_line(&src, "        syscall(231, 134)")
    rt_emit_line(&src, "    }")
    rt_emit_line(&src, "}")

    rt_emit_line(&src, "fn __ficsh_rt_ecstr(s: *u8) {")
    rt_emit_line(&src, "    var n: i64 = 0")
    rt_emit_line(&src, "    while s[n] != 0 { n += 1 }")
    rt_emit_line(&src, "    __ficsh_rt_ewrite(s, n)")
    rt_emit_line(&src, "}")

    rt_emit_line(&src, "fn __ficsh_rt_ei64(v: i64) {")
    rt_emit_line(&src, "    var tmp: [24]u8")
    rt_emit_line(&src, "    var n = v")
    rt_emit_line(&src, "    if n == 0 { __ficsh_rt_ewrite(\"0\", 1); return }")
    rt_emit_line(&src, "    if n < 0 { __ficsh_rt_ewrite(\"-\", 1); n = -n }")
    rt_emit_line(&src, "    var idx: i64 = 23")
    rt_emit_line(&src, "    while n > 0 { tmp[idx] = ((n % 10) + 48) as u8; n = n / 10; idx -= 1 }")
    rt_emit_line(&src, "    __ficsh_rt_ewrite(&tmp[idx + 1], 23 - idx)")
    rt_emit_line(&src, "}")

    // Trap dispatcher: kind 1=OOB, 2=NULL, 3=DOUBLE_FREE, 4=INVALID_FREE, 5=UAF, 6=OVERFLOW, 7=PROV
    rt_emit_line(&src, "@inline(never)")
    rt_emit_line(&src, "fn __ficsh_rt_trap(kind: i64, line: i64) {")
    rt_emit_line(&src, "    __ficsh_rt_ecstr(\"ficsh runtime trap [line \")")
    rt_emit_line(&src, "    __ficsh_rt_ei64(line)")
    rt_emit_line(&src, "    __ficsh_rt_ecstr(\"]: \")")
    rt_emit_line(&src, "    if kind == 1 { __ficsh_rt_ecstr(\"slice index out of bounds\\n\") }")
    rt_emit_line(&src, "    else if kind == 2 { __ficsh_rt_ecstr(\"null pointer dereference\\n\") }")
    rt_emit_line(&src, "    else if kind == 3 { __ficsh_rt_ecstr(\"double-free detected\\n\") }")
    rt_emit_line(&src, "    else if kind == 4 { __ficsh_rt_ecstr(\"invalid free of unallocated pointer\\n\") }")
    rt_emit_line(&src, "    else if kind == 5 { __ficsh_rt_ecstr(\"strict use-after-free detected\\n\") }")
    rt_emit_line(&src, "    else if kind == 6 { __ficsh_rt_ecstr(\"strict heap buffer overflow detected\\n\") }")
    rt_emit_line(&src, "    else { __ficsh_rt_ecstr(\"provenance out-of-bounds pointer escape detected\\n\") }")
    rt_emit_line(&src, "    __ficsh_rt_abort()")
    rt_emit_line(&src, "}")

    // Cache-friendly 32-byte AoS allocation registry (1 cache line per slot!)
    rt_emit_line(&src, "const __RT_HT_MASK = 8191")
    rt_emit_line(&src, "const __RT_REC_MAX = 4096")
    rt_emit_line(&src, "struct __FicshRtEnt {")
    rt_emit_line(&src, "    ptr: u64,")
    rt_emit_line(&src, "    sz: i64,")
    rt_emit_line(&src, "    line: i32,")
    rt_emit_line(&src, "    fline: i32,")
    rt_emit_line(&src, "    st: i32,")
    rt_emit_line(&src, "    _pad: i32,")
    rt_emit_line(&src, "}")
    rt_emit_line(&src, "var __ficsh_rt_min_addr: u64 = 0")
    rt_emit_line(&src, "var __ficsh_rt_max_addr: u64 = 0")
    rt_emit_line(&src, "var __ficsh_rt_live_cnt: i64 = 0")

    rt_emit_line(&src, "@inline(never)")
    rt_emit_line(&src, "fn __ficsh_rt_trap_dfree(line: i64, fline: i64) {")
    rt_emit_line(&src, "    __ficsh_rt_ecstr(\"ficsh runtime trap [line \")")
    rt_emit_line(&src, "    __ficsh_rt_ei64(line)")
    rt_emit_line(&src, "    __ficsh_rt_ecstr(\"]: double-free detected (previously freed at line \")")
    rt_emit_line(&src, "    __ficsh_rt_ei64(fline)")
    rt_emit_line(&src, "    __ficsh_rt_ecstr(\")\\n\")")
    rt_emit_line(&src, "    __ficsh_rt_abort()")
    rt_emit_line(&src, "}")

    if g_mem_mode == 1 {
        // --memory=fast: Single 32-byte AoS open-addressed table (1 cache line per alloc/free!),
        // zero min/max envelope traffic, leaf hot paths with zero callee-saved spills!
        rt_emit_line(&src, "var __ficsh_rt_ht: [8192]__FicshRtEnt")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_alloc_slow(p: u64, asz: i64, line: i64, start_slot: i64) {")
        rt_emit_line(&src, "    var slot = (start_slot + 1) & __RT_HT_MASK")
        rt_emit_line(&src, "    var probes: i64 = 1")
        rt_emit_line(&src, "    while probes < 64 {")
        rt_emit_line(&src, "        let e = &__ficsh_rt_ht[slot]")
        rt_emit_line(&src, "        let cur = e.ptr")
        rt_emit_line(&src, "        if cur == p || cur == (0 as u64) {")
        rt_emit_line(&src, "            let was_alive = (cur == p && e.st == (1 as i32))")
        rt_emit_line(&src, "            e.ptr = p")
        rt_emit_line(&src, "            e.sz = asz")
        rt_emit_line(&src, "            e.line = line as i32")
        rt_emit_line(&src, "            e.fline = 0 as i32")
        rt_emit_line(&src, "            e.st = 1 as i32")
        rt_emit_line(&src, "            if !was_alive { __ficsh_rt_live_cnt += 1 }")
        rt_emit_line(&src, "            return")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        slot = (slot + 1) & __RT_HT_MASK")
        rt_emit_line(&src, "        probes += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_alloc(ptr: *u8, sz: i64, line: i64) {")
        rt_emit_line(&src, "    let p = ptr as u64")
        rt_emit_line(&src, "    if p == (0 as u64) { return }")
        rt_emit_line(&src, "    var asz = sz")
        rt_emit_line(&src, "    if asz < 0 { asz = 0 }")
        rt_emit_line(&src, "    let x = (p >> 4) ^ (p >> 17)")
        rt_emit_line(&src, "    let slot = ((x * (2654435761 as u64)) as i64) & __RT_HT_MASK")
        rt_emit_line(&src, "    let e = &__ficsh_rt_ht[slot]")
        rt_emit_line(&src, "    let cur = e.ptr")
        rt_emit_line(&src, "    if cur == p {")
        rt_emit_line(&src, "        let old_st = e.st")
        rt_emit_line(&src, "        e.sz = asz")
        rt_emit_line(&src, "        e.line = line as i32")
        rt_emit_line(&src, "        e.fline = 0 as i32")
        rt_emit_line(&src, "        e.st = 1 as i32")
        rt_emit_line(&src, "        if old_st != (1 as i32) { __ficsh_rt_live_cnt += 1 }")
        rt_emit_line(&src, "        return")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    if cur == (0 as u64) {")
        rt_emit_line(&src, "        e.ptr = p")
        rt_emit_line(&src, "        e.sz = asz")
        rt_emit_line(&src, "        e.line = line as i32")
        rt_emit_line(&src, "        e.fline = 0 as i32")
        rt_emit_line(&src, "        e.st = 1 as i32")
        rt_emit_line(&src, "        __ficsh_rt_live_cnt += 1")
        rt_emit_line(&src, "        return")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    __ficsh_rt_on_alloc_slow(p, asz, line, slot)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_free_slow(p: u64, start_slot: i64, line: i64) {")
        rt_emit_line(&src, "    var slot = start_slot")
        rt_emit_line(&src, "    var probes: i64 = 0")
        rt_emit_line(&src, "    while probes < 64 {")
        rt_emit_line(&src, "        let e = &__ficsh_rt_ht[slot]")
        rt_emit_line(&src, "        let cur = e.ptr")
        rt_emit_line(&src, "        if cur == (0 as u64) { break }")
        rt_emit_line(&src, "        if cur == p {")
        rt_emit_line(&src, "            if e.st == (2 as i32) { __ficsh_rt_trap_dfree(line, e.fline as i64) }")
        rt_emit_line(&src, "            e.st = 2 as i32")
        rt_emit_line(&src, "            e.fline = line as i32")
        rt_emit_line(&src, "            __ficsh_rt_live_cnt -= 1")
        rt_emit_line(&src, "            return")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        slot = (slot + 1) & __RT_HT_MASK")
        rt_emit_line(&src, "        probes += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    __ficsh_rt_trap(4, line)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_free(ptr: *u8, line: i64) {")
        rt_emit_line(&src, "    let p = ptr as u64")
        rt_emit_line(&src, "    if p == (0 as u64) { return }")
        rt_emit_line(&src, "    let x = (p >> 4) ^ (p >> 17)")
        rt_emit_line(&src, "    let slot = ((x * (2654435761 as u64)) as i64) & __RT_HT_MASK")
        rt_emit_line(&src, "    let e = &__ficsh_rt_ht[slot]")
        rt_emit_line(&src, "    if e.ptr == p && e.st == (1 as i32) {")
        rt_emit_line(&src, "        e.st = 2 as i32")
        rt_emit_line(&src, "        e.fline = line as i32")
        rt_emit_line(&src, "        __ficsh_rt_live_cnt -= 1")
        rt_emit_line(&src, "        return")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    __ficsh_rt_on_free_slow(p, slot, line)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_pre_realloc(ptr: *u8, line: i64) {")
        rt_emit_line(&src, "    let p = ptr as u64")
        rt_emit_line(&src, "    if p == (0 as u64) { return }")
        rt_emit_line(&src, "    let x = (p >> 4) ^ (p >> 17)")
        rt_emit_line(&src, "    var slot = ((x * (2654435761 as u64)) as i64) & __RT_HT_MASK")
        rt_emit_line(&src, "    var probes: i64 = 0")
        rt_emit_line(&src, "    while probes < 64 {")
        rt_emit_line(&src, "        let e = &__ficsh_rt_ht[slot]")
        rt_emit_line(&src, "        let cur = e.ptr")
        rt_emit_line(&src, "        if cur == (0 as u64) { break }")
        rt_emit_line(&src, "        if cur == p {")
        rt_emit_line(&src, "            if e.st == (2 as i32) { __ficsh_rt_trap_dfree(line, e.fline as i64) }")
        rt_emit_line(&src, "            return")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        slot = (slot + 1) & __RT_HT_MASK")
        rt_emit_line(&src, "        probes += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    __ficsh_rt_trap(4, line)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_realloc(old_ptr: *u8, new_ptr: *u8, sz: i64, line: i64) {")
        rt_emit_line(&src, "    if new_ptr == null { return }")
        rt_emit_line(&src, "    let op = old_ptr as u64")
        rt_emit_line(&src, "    let np = new_ptr as u64")
        rt_emit_line(&src, "    if op != (0 as u64) && op != np {")
        rt_emit_line(&src, "        let x = (op >> 4) ^ (op >> 17)")
        rt_emit_line(&src, "        var slot = ((x * (2654435761 as u64)) as i64) & __RT_HT_MASK")
        rt_emit_line(&src, "        var probes: i64 = 0")
        rt_emit_line(&src, "        while probes < 64 {")
        rt_emit_line(&src, "            let e = &__ficsh_rt_ht[slot]")
        rt_emit_line(&src, "            let cur = e.ptr")
        rt_emit_line(&src, "            if cur == (0 as u64) { break }")
        rt_emit_line(&src, "            if cur == op {")
        rt_emit_line(&src, "                if e.st == (1 as i32) {")
        rt_emit_line(&src, "                    e.st = 2 as i32")
        rt_emit_line(&src, "                    e.fline = line as i32")
        rt_emit_line(&src, "                    __ficsh_rt_live_cnt -= 1")
        rt_emit_line(&src, "                }")
        rt_emit_line(&src, "                break")
        rt_emit_line(&src, "            }")
        rt_emit_line(&src, "            slot = (slot + 1) & __RT_HT_MASK")
        rt_emit_line(&src, "            probes += 1")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    __ficsh_rt_on_alloc(new_ptr, sz, line)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_exit(code: i64) -> i64 {")
        rt_emit_line(&src, "    if __ficsh_rt_live_cnt <= 0 { return code }")
        rt_emit_line(&src, "    __ficsh_rt_ecstr(\"ficsh runtime memory leak report: \")")
        rt_emit_line(&src, "    __ficsh_rt_ei64(__ficsh_rt_live_cnt)")
        rt_emit_line(&src, "    __ficsh_rt_ecstr(\" unfreed allocation(s):\\n\")")
        rt_emit_line(&src, "    var shown: i64 = 0")
        rt_emit_line(&src, "    var i: i64 = 0")
        rt_emit_line(&src, "    while i < 8192 && shown < 16 {")
        rt_emit_line(&src, "        let e = &__ficsh_rt_ht[i]")
        rt_emit_line(&src, "        if e.st == (1 as i32) {")
        rt_emit_line(&src, "            __ficsh_rt_ecstr(\"  - leaked \")")
        rt_emit_line(&src, "            __ficsh_rt_ei64(e.sz)")
        rt_emit_line(&src, "            __ficsh_rt_ecstr(\" bytes allocated at line \")")
        rt_emit_line(&src, "            __ficsh_rt_ei64(e.line as i64)")
        rt_emit_line(&src, "            __ficsh_rt_ecstr(\"\\n\")")
        rt_emit_line(&src, "            shown += 1")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        i += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    if code == 0 { return 134 }")
        rt_emit_line(&src, "    return code")
        rt_emit_line(&src, "}")
    } else {
        // --memory=strict & --memory=provenance: compact AoS interval records + MRU live-block cache!
        rt_emit_line(&src, "var __ficsh_rt_mru_base: u64 = 0")
        rt_emit_line(&src, "var __ficsh_rt_mru_end: u64 = 0")
        rt_emit_line(&src, "var __ficsh_rt_rec_cnt: i64 = 0")
        rt_emit_line(&src, "var __ficsh_rt_ht_ptr: [8192]u64")
        rt_emit_line(&src, "var __ficsh_rt_ht_rec: [8192]i32")
        rt_emit_line(&src, "var __ficsh_rt_rec: [4096]__FicshRtEnt")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_alloc(ptr: *u8, sz: i64, line: i64) {")
        rt_emit_line(&src, "    let p = ptr as u64")
        rt_emit_line(&src, "    if p == (0 as u64) { return }")
        rt_emit_line(&src, "    var asz = sz")
        rt_emit_line(&src, "    if asz < 0 { asz = 0 }")
        rt_emit_line(&src, "    var lo = p")
        rt_emit_line(&src, "    if lo > 4096 { lo = lo - 4096 }")
        rt_emit_line(&src, "    let hi = p + (asz as u64) + 4096")
        rt_emit_line(&src, "    if __ficsh_rt_max_addr == (0 as u64) {")
        rt_emit_line(&src, "        __ficsh_rt_min_addr = lo")
        rt_emit_line(&src, "        __ficsh_rt_max_addr = hi")
        rt_emit_line(&src, "    } else {")
        rt_emit_line(&src, "        if lo < __ficsh_rt_min_addr { __ficsh_rt_min_addr = lo }")
        rt_emit_line(&src, "        if hi > __ficsh_rt_max_addr { __ficsh_rt_max_addr = hi }")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    let x = (p >> 4) ^ (p >> 17)")
        rt_emit_line(&src, "    var slot = ((x * (2654435761 as u64)) as i64) & __RT_HT_MASK")
        rt_emit_line(&src, "    var probes: i64 = 0")
        rt_emit_line(&src, "    while probes < 64 {")
        rt_emit_line(&src, "        let cur = __ficsh_rt_ht_ptr[slot]")
        rt_emit_line(&src, "        if cur == (0 as u64) || cur == p {")
        rt_emit_line(&src, "            var ri: i64 = __ficsh_rt_ht_rec[slot] as i64")
        rt_emit_line(&src, "            var was_alive: bool = false")
        rt_emit_line(&src, "            if cur == (0 as u64) {")
        rt_emit_line(&src, "                ri = __ficsh_rt_rec_cnt & 4095")
        rt_emit_line(&src, "                __ficsh_rt_rec_cnt += 1")
        rt_emit_line(&src, "                __ficsh_rt_ht_ptr[slot] = p")
        rt_emit_line(&src, "                __ficsh_rt_ht_rec[slot] = ri as i32")
        rt_emit_line(&src, "            } else if __ficsh_rt_rec[ri].st == (1 as i32) {")
        rt_emit_line(&src, "                was_alive = true")
        rt_emit_line(&src, "            }")
        rt_emit_line(&src, "            let r = &__ficsh_rt_rec[ri]")
        rt_emit_line(&src, "            r.ptr = p")
        rt_emit_line(&src, "            r.sz = asz")
        rt_emit_line(&src, "            r.line = line as i32")
        rt_emit_line(&src, "            r.fline = 0 as i32")
        rt_emit_line(&src, "            r.st = 1 as i32")
        rt_emit_line(&src, "            if asz > 0 { __ficsh_rt_mru_base = p; __ficsh_rt_mru_end = p + (asz as u64) }")
        rt_emit_line(&src, "            if !was_alive { __ficsh_rt_live_cnt += 1 }")
        rt_emit_line(&src, "            return")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        slot = (slot + 1) & __RT_HT_MASK")
        rt_emit_line(&src, "        probes += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_free(ptr: *u8, line: i64) {")
        rt_emit_line(&src, "    let p = ptr as u64")
        rt_emit_line(&src, "    if p == (0 as u64) { return }")
        rt_emit_line(&src, "    __ficsh_rt_mru_base = 0 as u64")
        rt_emit_line(&src, "    __ficsh_rt_mru_end = 0 as u64")
        rt_emit_line(&src, "    let x = (p >> 4) ^ (p >> 17)")
        rt_emit_line(&src, "    var slot = ((x * (2654435761 as u64)) as i64) & __RT_HT_MASK")
        rt_emit_line(&src, "    var probes: i64 = 0")
        rt_emit_line(&src, "    while probes < 64 {")
        rt_emit_line(&src, "        let cur = __ficsh_rt_ht_ptr[slot]")
        rt_emit_line(&src, "        if cur == (0 as u64) { break }")
        rt_emit_line(&src, "        if cur == p {")
        rt_emit_line(&src, "            let ri: i64 = __ficsh_rt_ht_rec[slot] as i64")
        rt_emit_line(&src, "            let r = &__ficsh_rt_rec[ri]")
        rt_emit_line(&src, "            if r.st == (2 as i32) { __ficsh_rt_trap_dfree(line, r.fline as i64) }")
        rt_emit_line(&src, "            r.st = 2 as i32")
        rt_emit_line(&src, "            r.fline = line as i32")
        rt_emit_line(&src, "            __ficsh_rt_live_cnt -= 1")
        rt_emit_line(&src, "            let psz = r.sz")
        rt_emit_line(&src, "            var pi: i64 = 0")
        rt_emit_line(&src, "            while pi < psz && pi < 4096 { ptr[pi] = 0xDD as u8; pi += 1 }")
        rt_emit_line(&src, "            return")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        slot = (slot + 1) & __RT_HT_MASK")
        rt_emit_line(&src, "        probes += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    __ficsh_rt_trap(4, line)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_pre_realloc(ptr: *u8, line: i64) {")
        rt_emit_line(&src, "    let p = ptr as u64")
        rt_emit_line(&src, "    if p == (0 as u64) { return }")
        rt_emit_line(&src, "    let x = (p >> 4) ^ (p >> 17)")
        rt_emit_line(&src, "    var slot = ((x * (2654435761 as u64)) as i64) & __RT_HT_MASK")
        rt_emit_line(&src, "    var probes: i64 = 0")
        rt_emit_line(&src, "    while probes < 64 {")
        rt_emit_line(&src, "        let cur = __ficsh_rt_ht_ptr[slot]")
        rt_emit_line(&src, "        if cur == (0 as u64) { break }")
        rt_emit_line(&src, "        if cur == p {")
        rt_emit_line(&src, "            let ri: i64 = __ficsh_rt_ht_rec[slot] as i64")
        rt_emit_line(&src, "            let r = &__ficsh_rt_rec[ri]")
        rt_emit_line(&src, "            if r.st == (2 as i32) { __ficsh_rt_trap_dfree(line, r.fline as i64) }")
        rt_emit_line(&src, "            return")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        slot = (slot + 1) & __RT_HT_MASK")
        rt_emit_line(&src, "        probes += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    __ficsh_rt_trap(4, line)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_realloc(old_ptr: *u8, new_ptr: *u8, sz: i64, line: i64) {")
        rt_emit_line(&src, "    if new_ptr == null { return }")
        rt_emit_line(&src, "    __ficsh_rt_mru_base = 0 as u64")
        rt_emit_line(&src, "    __ficsh_rt_mru_end = 0 as u64")
        rt_emit_line(&src, "    let op = old_ptr as u64")
        rt_emit_line(&src, "    let np = new_ptr as u64")
        rt_emit_line(&src, "    if op != (0 as u64) && op != np {")
        rt_emit_line(&src, "        let x = (op >> 4) ^ (op >> 17)")
        rt_emit_line(&src, "        var slot = ((x * (2654435761 as u64)) as i64) & __RT_HT_MASK")
        rt_emit_line(&src, "        var probes: i64 = 0")
        rt_emit_line(&src, "        while probes < 64 {")
        rt_emit_line(&src, "            let cur = __ficsh_rt_ht_ptr[slot]")
        rt_emit_line(&src, "            if cur == (0 as u64) { break }")
        rt_emit_line(&src, "            if cur == op {")
        rt_emit_line(&src, "                let ri: i64 = __ficsh_rt_ht_rec[slot] as i64")
        rt_emit_line(&src, "                let r = &__ficsh_rt_rec[ri]")
        rt_emit_line(&src, "                if r.st == (1 as i32) {")
        rt_emit_line(&src, "                    r.st = 2 as i32")
        rt_emit_line(&src, "                    r.fline = line as i32")
        rt_emit_line(&src, "                    __ficsh_rt_live_cnt -= 1")
        rt_emit_line(&src, "                }")
        rt_emit_line(&src, "                break")
        rt_emit_line(&src, "            }")
        rt_emit_line(&src, "            slot = (slot + 1) & __RT_HT_MASK")
        rt_emit_line(&src, "            probes += 1")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    __ficsh_rt_on_alloc(new_ptr, sz, line)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_on_exit(code: i64) -> i64 {")
        rt_emit_line(&src, "    if __ficsh_rt_live_cnt <= 0 { return code }")
        rt_emit_line(&src, "    __ficsh_rt_ecstr(\"ficsh runtime memory leak report: \")")
        rt_emit_line(&src, "    __ficsh_rt_ei64(__ficsh_rt_live_cnt)")
        rt_emit_line(&src, "    __ficsh_rt_ecstr(\" unfreed allocation(s):\\n\")")
        rt_emit_line(&src, "    var n = __ficsh_rt_rec_cnt")
        rt_emit_line(&src, "    if n > __RT_REC_MAX { n = __RT_REC_MAX }")
        rt_emit_line(&src, "    var shown: i64 = 0")
        rt_emit_line(&src, "    var i: i64 = 0")
        rt_emit_line(&src, "    while i < n && shown < 16 {")
        rt_emit_line(&src, "        let r = &__ficsh_rt_rec[i]")
        rt_emit_line(&src, "        if r.st == (1 as i32) {")
        rt_emit_line(&src, "            __ficsh_rt_ecstr(\"  - leaked \")")
        rt_emit_line(&src, "            __ficsh_rt_ei64(r.sz)")
        rt_emit_line(&src, "            __ficsh_rt_ecstr(\" bytes allocated at line \")")
        rt_emit_line(&src, "            __ficsh_rt_ei64(r.line as i64)")
        rt_emit_line(&src, "            __ficsh_rt_ecstr(\"\\n\")")
        rt_emit_line(&src, "            shown += 1")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        i += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    if code == 0 { return 134 }")
        rt_emit_line(&src, "    return code")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_check_access_slow(p: u64, asz: i64, line: i64) {")
        rt_emit_line(&src, "    let x = (p >> 4) ^ (p >> 17)")
        rt_emit_line(&src, "    var slot = ((x * (2654435761 as u64)) as i64) & __RT_HT_MASK")
        rt_emit_line(&src, "    var pr: i64 = 0")
        rt_emit_line(&src, "    while pr < 16 {")
        rt_emit_line(&src, "        let cur = __ficsh_rt_ht_ptr[slot]")
        rt_emit_line(&src, "        if cur == (0 as u64) { break }")
        rt_emit_line(&src, "        if cur == p {")
        rt_emit_line(&src, "            let ri: i64 = __ficsh_rt_ht_rec[slot] as i64")
        rt_emit_line(&src, "            let r = &__ficsh_rt_rec[ri]")
        rt_emit_line(&src, "            if r.st == (2 as i32) { __ficsh_rt_trap(5, line) }")
        rt_emit_line(&src, "            let rsz = r.sz")
        rt_emit_line(&src, "            if rsz > 0 && asz > rsz { __ficsh_rt_trap(6, line) }")
        rt_emit_line(&src, "            if r.st == (1 as i32) && rsz > 0 { __ficsh_rt_mru_base = p; __ficsh_rt_mru_end = p + (rsz as u64) }")
        rt_emit_line(&src, "            return")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        slot = (slot + 1) & __RT_HT_MASK")
        rt_emit_line(&src, "        pr += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    var n = __ficsh_rt_rec_cnt")
        rt_emit_line(&src, "    if n > __RT_REC_MAX { n = __RT_REC_MAX }")
        rt_emit_line(&src, "    var i: i64 = 0")
        rt_emit_line(&src, "    var saw_freed: bool = false")
        rt_emit_line(&src, "    var saw_oob: bool = false")
        rt_emit_line(&src, "    while i < n {")
        rt_emit_line(&src, "        let r = &__ficsh_rt_rec[i]")
        rt_emit_line(&src, "        let base = r.ptr")
        rt_emit_line(&src, "        let rsz = r.sz")
        rt_emit_line(&src, "        var span: u64 = rsz as u64")
        rt_emit_line(&src, "        if span == (0 as u64) { span = 64 as u64 }")
        rt_emit_line(&src, "        let st = r.st")
        rt_emit_line(&src, "        if p >= base && p < base + span {")
        rt_emit_line(&src, "            if st == (1 as i32) {")
        rt_emit_line(&src, "                if rsz > 0 && p + (asz as u64) > base + (rsz as u64) { __ficsh_rt_trap(6, line) }")
        rt_emit_line(&src, "                if rsz > 0 { __ficsh_rt_mru_base = base; __ficsh_rt_mru_end = base + (rsz as u64) }")
        rt_emit_line(&src, "                return")
        rt_emit_line(&src, "            }")
        rt_emit_line(&src, "            if st == (2 as i32) { saw_freed = true }")
        rt_emit_line(&src, "        } else if st == (1 as i32) && rsz > 0 && p >= base + (rsz as u64) && p < base + (rsz as u64) + 256 {")
        rt_emit_line(&src, "            saw_oob = true")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        i += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    if saw_freed { __ficsh_rt_trap(5, line) }")
        rt_emit_line(&src, "    if saw_oob   { __ficsh_rt_trap(6, line) }")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_check_access(ptr: *u8, asz: i64, line: i64) {")
        rt_emit_line(&src, "    let p = ptr as u64")
        rt_emit_line(&src, "    let pe = p + (asz as u64)")
        rt_emit_line(&src, "    if __ficsh_rt_mru_end != (0 as u64) && pe >= p && p >= __ficsh_rt_mru_base && pe <= __ficsh_rt_mru_end { return }")
        rt_emit_line(&src, "    __ficsh_rt_check_access_slow(p, asz, line)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_check_prov_slow(bp: u64, dp: u64, der_p: *u8, asz: i64, line: i64) {")
        rt_emit_line(&src, "    var n = __ficsh_rt_rec_cnt")
        rt_emit_line(&src, "    if n > __RT_REC_MAX { n = __RT_REC_MAX }")
        rt_emit_line(&src, "    var i: i64 = 0")
        rt_emit_line(&src, "    while i < n {")
        rt_emit_line(&src, "        let r = &__ficsh_rt_rec[i]")
        rt_emit_line(&src, "        let ab = r.ptr")
        rt_emit_line(&src, "        let rsz = r.sz")
        rt_emit_line(&src, "        var span: u64 = rsz as u64")
        rt_emit_line(&src, "        if span == (0 as u64) { span = 64 as u64 }")
        rt_emit_line(&src, "        if bp >= ab && bp < ab + span {")
        rt_emit_line(&src, "            if r.st == (2 as i32) { __ficsh_rt_trap(5, line) }")
        rt_emit_line(&src, "            if rsz > 0 && (dp < ab || dp + (asz as u64) > ab + (rsz as u64)) {")
        rt_emit_line(&src, "                __ficsh_rt_trap(7, line)")
        rt_emit_line(&src, "            }")
        rt_emit_line(&src, "            if r.st == (1 as i32) && rsz > 0 { __ficsh_rt_mru_base = ab; __ficsh_rt_mru_end = ab + (rsz as u64) }")
        rt_emit_line(&src, "            return")
        rt_emit_line(&src, "        }")
        rt_emit_line(&src, "        i += 1")
        rt_emit_line(&src, "    }")
        rt_emit_line(&src, "    __ficsh_rt_check_access(der_p, asz, line)")
        rt_emit_line(&src, "}")

        rt_emit_line(&src, "@inline(never)")
        rt_emit_line(&src, "fn __ficsh_rt_check_prov(base_p: *u8, der_p: *u8, asz: i64, line: i64) {")
        rt_emit_line(&src, "    let bp = base_p as u64")
        rt_emit_line(&src, "    let dp = der_p as u64")
        rt_emit_line(&src, "    let de = dp + (asz as u64)")
        rt_emit_line(&src, "    if __ficsh_rt_mru_end != (0 as u64) && bp >= __ficsh_rt_mru_base && bp < __ficsh_rt_mru_end && de >= dp && dp >= __ficsh_rt_mru_base && de <= __ficsh_rt_mru_end { return }")
        rt_emit_line(&src, "    __ficsh_rt_check_prov_slow(bp, dp, der_p, asz, line)")
        rt_emit_line(&src, "}")
    }

    lex_source(src.data, src.len, "<ficsh_rt>")
}

fn mem_rt_resolve_symbols() {
    g_rt_fn_trap         = func_find(fnv1a_cstr("__ficsh_rt_trap"))
    g_rt_fn_on_alloc     = func_find(fnv1a_cstr("__ficsh_rt_on_alloc"))
    g_rt_fn_on_free      = func_find(fnv1a_cstr("__ficsh_rt_on_free"))
    g_rt_fn_pre_realloc  = func_find(fnv1a_cstr("__ficsh_rt_pre_realloc"))
    g_rt_fn_on_realloc   = func_find(fnv1a_cstr("__ficsh_rt_on_realloc"))
    g_rt_fn_on_exit      = func_find(fnv1a_cstr("__ficsh_rt_on_exit"))
    g_rt_fn_check_access = func_find(fnv1a_cstr("__ficsh_rt_check_access"))
    g_rt_fn_check_prov   = func_find(fnv1a_cstr("__ficsh_rt_check_prov"))
    g_rt_gl_min_addr     = global_find(fnv1a_cstr("__ficsh_rt_min_addr"))
    g_rt_gl_max_addr     = global_find(fnv1a_cstr("__ficsh_rt_max_addr"))
}

fn mem_rt_instrument_fn(fi: i64) {
    let start = g_funcs[fi].ir_start
    let cnt   = g_funcs[fi].ir_count
    if cnt <= 0 { return }
    let is_alloc_impl = (g_funcs[fi].alloc_role != AllocRole.None)
    var vc = g_funcs[fi].vreg_count
    let scnt = g_funcs[fi].slot_count

    var v: i64 = 0
    while v < vc {
        g_rt_v_nonnull[v] = 0
        g_rt_v_static[v] = 0
        g_rt_v_pbase[v] = -1
        g_rt_v_slot[v] = -1
        v += 1
    }
    var si: i64 = 0
    while si < scnt && si < 4096 {
        g_rt_s_static[si] = 0
        g_rt_s_nonnull[si] = 0
        g_rt_s_pbase[si] = -1
        si += 1
    }

    let new_start = g_ir_cnt
    var pend_args: [16]i64
    var pend_cnt: i64 = 0

    var i: i64 = 0
    while i < cnt {
        let inst = &g_ir[start + i]
        let op = inst.op

        if op == IROp.Label || op == IROp.Jmp || op == IROp.BrZ || op == IROp.BrNZ {
            // Reset per-BB non-null & intra-block provenance base on control-flow boundaries!
            if op == IROp.Label {
                v = 0
                while v < vc {
                    if g_rt_v_static[v] == 0 { g_rt_v_nonnull[v] = 0 }
                    g_rt_v_pbase[v] = -1
                    v += 1
                }
                si = 0
                while si < scnt && si < 4096 {
                    g_rt_s_nonnull[si] = g_rt_s_static[si]
                    g_rt_s_pbase[si] = -1
                    si += 1
                }
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].aux = inst.aux
            g_ir[ni].sret = inst.sret
            g_ir[ni].line = inst.line
            i += 1
            continue
        }

        if op == IROp.LeaLocal || op == IROp.LeaGlobal || op == IROp.LeaRodata || op == IROp.LeaFn {
            if inst.dst >= 0 {
                g_rt_v_nonnull[inst.dst] = 1
                g_rt_v_static[inst.dst] = 1
                g_rt_v_pbase[inst.dst] = -1
                g_rt_v_slot[inst.dst] = -1
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].line = inst.line
            i += 1
            continue
        }

        if op == IROp.SlotStore {
            if inst.imm >= 0 && inst.imm < 4096 && inst.a >= 0 {
                g_rt_s_static[inst.imm] = g_rt_v_static[inst.a]
                g_rt_s_nonnull[inst.imm] = g_rt_v_nonnull[inst.a]
                g_rt_s_pbase[inst.imm] = g_rt_v_pbase[inst.a]
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].line = inst.line
            i += 1
            continue
        }
        if op == IROp.SlotLoad {
            if inst.dst >= 0 && inst.imm >= 0 && inst.imm < 4096 {
                g_rt_v_static[inst.dst] = g_rt_s_static[inst.imm]
                g_rt_v_nonnull[inst.dst] = g_rt_s_nonnull[inst.imm]
                g_rt_v_pbase[inst.dst] = g_rt_s_pbase[inst.imm]
                g_rt_v_slot[inst.dst] = inst.imm
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].line = inst.line
            i += 1
            continue
        }
        if op == IROp.Mov || op == IROp.Cast || op == IROp.Add || op == IROp.Sub {
            if inst.dst >= 0 && inst.a >= 0 {
                g_rt_v_static[inst.dst] = g_rt_v_static[inst.a]
                if g_rt_v_static[inst.a] != 0 { g_rt_v_nonnull[inst.dst] = 1 }
                if op == IROp.Mov || op == IROp.Cast {
                    g_rt_v_nonnull[inst.dst] = g_rt_v_nonnull[inst.a]
                    g_rt_v_slot[inst.dst] = g_rt_v_slot[inst.a]
                }
                if g_rt_v_pbase[inst.a] >= 0 {
                    g_rt_v_pbase[inst.dst] = g_rt_v_pbase[inst.a]
                } else if (op == IROp.Add || op == IROp.Sub) && g_rt_v_static[inst.a] == 0 {
                    g_rt_v_pbase[inst.dst] = inst.a
                }
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].aux = inst.aux
            g_ir[ni].line = inst.line
            i += 1
            continue
        }

        // Memory loads & stores: emit NullTrap (on base ptr so SIB folding stays intact!)
        // plus MemCheck (strict) or ProvCheck (provenance)
        if op == IROp.Load || op == IROp.Store {
            if inst.a >= 0 && g_rt_v_static[inst.a] == 0 {
                var null_chk_v = inst.a
                if g_rt_v_pbase[inst.a] >= 0 { null_chk_v = g_rt_v_pbase[inst.a] }
                let nslot = g_rt_v_slot[null_chk_v]
                if g_rt_v_nonnull[null_chk_v] == 0 && (nslot < 0 || g_rt_s_nonnull[nslot] == 0) {
                    let nt = ir_emit(IROp.NullTrap, -1, null_chk_v, -1, inst.line, TID_VOID)
                    g_ir[nt].line = inst.line
                    g_rt_v_nonnull[null_chk_v] = 1
                    if nslot >= 0 && nslot < 4096 { g_rt_s_nonnull[nslot] = 1 }
                    g_stat_null_emitted += 1
                } else {
                    g_stat_null_elim += 1
                }
                if !is_alloc_impl {
                    if g_mem_mode == 2 {
                        let asz = type_sizeof(inst.tid)
                        let mc = ir_emit(IROp.MemCheck, -1, inst.a, -1, asz, TID_VOID)
                        g_ir[mc].aux = inst.line
                        g_ir[mc].line = inst.line
                        g_stat_memchk_emitted += 1
                    } else if g_mem_mode >= 3 {
                        let asz = type_sizeof(inst.tid)
                        let pb = g_rt_v_pbase[inst.a]
                        if pb >= 0 && pb != inst.a {
                            let pc = ir_emit(IROp.ProvCheck, -1, pb, inst.a, asz, TID_VOID)
                            g_ir[pc].aux = inst.line
                            g_ir[pc].line = inst.line
                        } else {
                            let mc = ir_emit(IROp.MemCheck, -1, inst.a, -1, asz, TID_VOID)
                            g_ir[mc].aux = inst.line
                            g_ir[mc].line = inst.line
                        }
                        g_stat_memchk_emitted += 1
                    }
                }
            }
            let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[ni].line = inst.line
            i += 1
            continue
        }

        // Buffer Arg instructions so we can inspect/hook @alloc, @free, @realloc!
        if op == IROp.Arg {
            if pend_cnt < 16 {
                pend_args[pend_cnt] = start + i
                pend_cnt += 1
            }
            i += 1
            continue
        }

        if op == IROp.Call || op == IROp.CallExtern || op == IROp.CallInd || op == IROp.Syscall {
            var role_arg: i64 = 0
            let role = audit_call_role(inst, &role_arg)
            if role == AllocRole.Alloc || role == AllocRole.Free || role == AllocRole.Realloc {
                g_rt_program_has_allocs = 1
            }

            // Capture size arg & free ptr arg BEFORE flushing args
            var free_ptr_v: i64 = -1
            if (role == AllocRole.Free || role == AllocRole.Realloc) && role_arg >= 0 && role_arg < pend_cnt {
                free_ptr_v = g_ir[pend_args[role_arg]].a
            }
            var alloc_sz_v: i64 = -1
            if role == AllocRole.Alloc && pend_cnt >= 1 {
                let a0 = &g_ir[pend_args[0]]
                if type_is_int(a0.tid) { alloc_sz_v = a0.a }
            } else if role == AllocRole.Realloc && pend_cnt >= 2 {
                let a1 = &g_ir[pend_args[1]]
                if type_is_int(a1.tid) { alloc_sz_v = a1.a }
            }

            // Pre-call hook for @free (checks + poisons) or @realloc (validates alive without poisoning!)
            if role == AllocRole.Free && free_ptr_v >= 0 && g_rt_fn_on_free >= 0 {
                let line_v = vc; vc += 1
                ir_emit(IROp.ConstI, line_v, -1, -1, inst.line, TID_I64)
                ir_emit(IROp.Arg, -1, free_ptr_v, -1, 0, TID_PTR_U8)
                ir_emit(IROp.Arg, -1, line_v, -1, 1, TID_I64)
                let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_on_free, TID_VOID)
                g_ir[hc].aux = 2
            } else if role == AllocRole.Realloc && free_ptr_v >= 0 && g_rt_fn_pre_realloc >= 0 {
                let line_v = vc; vc += 1
                ir_emit(IROp.ConstI, line_v, -1, -1, inst.line, TID_I64)
                ir_emit(IROp.Arg, -1, free_ptr_v, -1, 0, TID_PTR_U8)
                ir_emit(IROp.Arg, -1, line_v, -1, 1, TID_I64)
                let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_pre_realloc, TID_VOID)
                g_ir[hc].aux = 2
            }

            // Emit original call args + call
            var pa: i64 = 0
            while pa < pend_cnt {
                let ai = &g_ir[pend_args[pa]]
                let ni = ir_emit(ai.op, ai.dst, ai.a, ai.b, ai.imm, ai.tid)
                g_ir[ni].aux = ai.aux
                g_ir[ni].line = ai.line
                pa += 1
            }
            pend_cnt = 0

            let orig = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
            g_ir[orig].aux = inst.aux
            g_ir[orig].sret = inst.sret
            g_ir[orig].line = inst.line

            // Post-call hook for @alloc or @realloc (registers pointer, size & source line!)
            if role == AllocRole.Alloc && inst.dst >= 0 && g_rt_fn_on_alloc >= 0 {
                var sz_v = alloc_sz_v
                if sz_v < 0 {
                    sz_v = vc; vc += 1
                    ir_emit(IROp.ConstI, sz_v, -1, -1, 0, TID_I64)
                }
                let line_v = vc; vc += 1
                ir_emit(IROp.ConstI, line_v, -1, -1, inst.line, TID_I64)
                ir_emit(IROp.Arg, -1, inst.dst, -1, 0, TID_PTR_U8)
                ir_emit(IROp.Arg, -1, sz_v, -1, 1, TID_I64)
                ir_emit(IROp.Arg, -1, line_v, -1, 2, TID_I64)
                let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_on_alloc, TID_VOID)
                g_ir[hc].aux = 3
                g_rt_v_pbase[inst.dst] = inst.dst
            } else if role == AllocRole.Realloc && inst.dst >= 0 && g_rt_fn_on_realloc >= 0 {
                var sz_v = alloc_sz_v
                if sz_v < 0 {
                    sz_v = vc; vc += 1
                    ir_emit(IROp.ConstI, sz_v, -1, -1, 0, TID_I64)
                }
                var old_v = free_ptr_v
                if old_v < 0 {
                    old_v = vc; vc += 1
                    ir_emit(IROp.ConstI, old_v, -1, -1, 0, TID_PTR_U8)
                }
                let line_v = vc; vc += 1
                ir_emit(IROp.ConstI, line_v, -1, -1, inst.line, TID_I64)
                ir_emit(IROp.Arg, -1, old_v, -1, 0, TID_PTR_U8)
                ir_emit(IROp.Arg, -1, inst.dst, -1, 1, TID_PTR_U8)
                ir_emit(IROp.Arg, -1, sz_v, -1, 2, TID_I64)
                ir_emit(IROp.Arg, -1, line_v, -1, 3, TID_I64)
                let hc = ir_emit(IROp.Call, -1, -1, -1, g_rt_fn_on_realloc, TID_VOID)
                g_ir[hc].aux = 4
                g_rt_v_pbase[inst.dst] = inst.dst
            }
            i += 1
            continue
        }

        // Flush any dangling buffered Args (defensive)
        var pa: i64 = 0
        while pa < pend_cnt {
            let ai = &g_ir[pend_args[pa]]
            let ni = ir_emit(ai.op, ai.dst, ai.a, ai.b, ai.imm, ai.tid)
            g_ir[ni].aux = ai.aux
            g_ir[ni].line = ai.line
            pa += 1
        }
        pend_cnt = 0

        let ni = ir_emit(op, inst.dst, inst.a, inst.b, inst.imm, inst.tid)
        g_ir[ni].aux = inst.aux
        g_ir[ni].sret = inst.sret
        g_ir[ni].line = inst.line
        i += 1
    }

    g_funcs[fi].ir_start = new_start
    g_funcs[fi].ir_count = g_ir_cnt - new_start
    g_funcs[fi].vreg_count = vc
}

fn mem_rt_instrument_program() {
    if g_mem_mode == 0 {
        return
    }
    mem_rt_resolve_symbols()
    g_rt_program_has_allocs = 0
    var fi: i64 = 0
    while fi < g_func_cnt {
        if g_funcs[fi].defined != 0 && g_funcs[fi].is_runtime_fn == 0 {
            mem_rt_instrument_fn(fi)
        }
        fi += 1
    }
}
