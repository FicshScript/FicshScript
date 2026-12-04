// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// This file is a Runtime Component under Section 5.2 of the License.

// Atomics, OS threads, and synchronization primitives.
// Supports Linux/Android (pthreads + futex), macOS 14.4+ (libSystem
// pthreads + os_sync_wait_on_address), and Windows (CreateThread + SRWLOCK /
// CONDITION_VARIABLE).

import std.mem

// --- Memory Ordering Constants (match compiler & docs/concurrency.md) ---
const ORDER_RELAXED = 0
const ORDER_ACQUIRE = 1
const ORDER_RELEASE = 2
const ORDER_ACQ_REL = 3
const ORDER_SEQ_CST = 4

// --- Low-Level Hardware Fences & Spin Hint ---
@inline(always)
fn sync_mfence() { asm { "mfence" } }

@inline(always)
fn sync_lfence() { asm { "lfence" } }

@inline(always)
fn sync_sfence() { asm { "sfence" } }

@inline(always)
fn sync_pause()  { asm { "pause" } }

// 1. Zero-Cost Typed Atomic Wrappers (default seq_cst + explicit orderings)
struct AtomicBool { val: bool }
struct AtomicI32  { val: i32 }
struct AtomicU32  { val: u32 }
struct AtomicI64  { val: i64 }
struct AtomicU64  { val: u64 }
struct AtomicPtr[T] { val: *T }

// --- AtomicBool ---
@inline(always) fn abool_load(a: *AtomicBool) -> bool { return atomic_load(&a.val) }
@inline(always) fn abool_load_relaxed(a: *AtomicBool) -> bool { return atomic_load_ord(&a.val, ORDER_RELAXED) }
@inline(always) fn abool_load_acquire(a: *AtomicBool) -> bool { return atomic_load_ord(&a.val, ORDER_ACQUIRE) }
@inline(always) fn abool_store(a: *AtomicBool, v: bool) { atomic_store(&a.val, v) }
@inline(always) fn abool_store_relaxed(a: *AtomicBool, v: bool) { atomic_store_ord(&a.val, v, ORDER_RELAXED) }
@inline(always) fn abool_store_release(a: *AtomicBool, v: bool) { atomic_store_ord(&a.val, v, ORDER_RELEASE) }
@inline(always) fn abool_xchg(a: *AtomicBool, v: bool) -> bool { return atomic_xchg(&a.val, v) }
@inline(always) fn abool_cas(a: *AtomicBool, exp: *bool, des: bool) -> bool { return atomic_cas(&a.val, exp, des) }

// --- AtomicI32 ---
@inline(always) fn ai32_load(a: *AtomicI32) -> i32 { return atomic_load(&a.val) }
@inline(always) fn ai32_load_relaxed(a: *AtomicI32) -> i32 { return atomic_load_ord(&a.val, ORDER_RELAXED) }
@inline(always) fn ai32_load_acquire(a: *AtomicI32) -> i32 { return atomic_load_ord(&a.val, ORDER_ACQUIRE) }
@inline(always) fn ai32_store(a: *AtomicI32, v: i32) { atomic_store(&a.val, v) }
@inline(always) fn ai32_store_relaxed(a: *AtomicI32, v: i32) { atomic_store_ord(&a.val, v, ORDER_RELAXED) }
@inline(always) fn ai32_store_release(a: *AtomicI32, v: i32) { atomic_store_ord(&a.val, v, ORDER_RELEASE) }
@inline(always) fn ai32_xchg(a: *AtomicI32, v: i32) -> i32 { return atomic_xchg(&a.val, v) }
@inline(always) fn ai32_cas(a: *AtomicI32, exp: *i32, des: i32) -> bool { return atomic_cas(&a.val, exp, des) }
@inline(always) fn ai32_fetch_add(a: *AtomicI32, v: i32) -> i32 { return atomic_fetch_add(&a.val, v) }
@inline(always) fn ai32_fetch_add_relaxed(a: *AtomicI32, v: i32) -> i32 { return atomic_fetch_add_ord(&a.val, v, ORDER_RELAXED) }
@inline(always) fn ai32_fetch_sub(a: *AtomicI32, v: i32) -> i32 { return atomic_fetch_sub(&a.val, v) }
@inline(always) fn ai32_fetch_and(a: *AtomicI32, v: i32) -> i32 { return atomic_fetch_and(&a.val, v) }
@inline(always) fn ai32_fetch_or(a: *AtomicI32, v: i32) -> i32 { return atomic_fetch_or(&a.val, v) }
@inline(always) fn ai32_fetch_xor(a: *AtomicI32, v: i32) -> i32 { return atomic_fetch_xor(&a.val, v) }

// --- AtomicU32 ---
@inline(always) fn au32_load(a: *AtomicU32) -> u32 { return atomic_load(&a.val) }
@inline(always) fn au32_load_relaxed(a: *AtomicU32) -> u32 { return atomic_load_ord(&a.val, ORDER_RELAXED) }
@inline(always) fn au32_load_acquire(a: *AtomicU32) -> u32 { return atomic_load_ord(&a.val, ORDER_ACQUIRE) }
@inline(always) fn au32_store(a: *AtomicU32, v: u32) { atomic_store(&a.val, v) }
@inline(always) fn au32_store_relaxed(a: *AtomicU32, v: u32) { atomic_store_ord(&a.val, v, ORDER_RELAXED) }
@inline(always) fn au32_store_release(a: *AtomicU32, v: u32) { atomic_store_ord(&a.val, v, ORDER_RELEASE) }
@inline(always) fn au32_xchg(a: *AtomicU32, v: u32) -> u32 { return atomic_xchg(&a.val, v) }
@inline(always) fn au32_cas(a: *AtomicU32, exp: *u32, des: u32) -> bool { return atomic_cas(&a.val, exp, des) }
@inline(always) fn au32_fetch_add(a: *AtomicU32, v: u32) -> u32 { return atomic_fetch_add(&a.val, v) }
@inline(always) fn au32_fetch_add_relaxed(a: *AtomicU32, v: u32) -> u32 { return atomic_fetch_add_ord(&a.val, v, ORDER_RELAXED) }
@inline(always) fn au32_fetch_sub(a: *AtomicU32, v: u32) -> u32 { return atomic_fetch_sub(&a.val, v) }
@inline(always) fn au32_fetch_and(a: *AtomicU32, v: u32) -> u32 { return atomic_fetch_and(&a.val, v) }
@inline(always) fn au32_fetch_or(a: *AtomicU32, v: u32) -> u32 { return atomic_fetch_or(&a.val, v) }
@inline(always) fn au32_fetch_xor(a: *AtomicU32, v: u32) -> u32 { return atomic_fetch_xor(&a.val, v) }

// --- AtomicI64 ---
@inline(always) fn ai64_load(a: *AtomicI64) -> i64 { return atomic_load(&a.val) }
@inline(always) fn ai64_load_relaxed(a: *AtomicI64) -> i64 { return atomic_load_ord(&a.val, ORDER_RELAXED) }
@inline(always) fn ai64_load_acquire(a: *AtomicI64) -> i64 { return atomic_load_ord(&a.val, ORDER_ACQUIRE) }
@inline(always) fn ai64_store(a: *AtomicI64, v: i64) { atomic_store(&a.val, v) }
@inline(always) fn ai64_store_relaxed(a: *AtomicI64, v: i64) { atomic_store_ord(&a.val, v, ORDER_RELAXED) }
@inline(always) fn ai64_store_release(a: *AtomicI64, v: i64) { atomic_store_ord(&a.val, v, ORDER_RELEASE) }
@inline(always) fn ai64_xchg(a: *AtomicI64, v: i64) -> i64 { return atomic_xchg(&a.val, v) }
@inline(always) fn ai64_cas(a: *AtomicI64, exp: *i64, des: i64) -> bool { return atomic_cas(&a.val, exp, des) }
@inline(always) fn ai64_fetch_add(a: *AtomicI64, v: i64) -> i64 { return atomic_fetch_add(&a.val, v) }
@inline(always) fn ai64_fetch_add_relaxed(a: *AtomicI64, v: i64) -> i64 { return atomic_fetch_add_ord(&a.val, v, ORDER_RELAXED) }
@inline(always) fn ai64_fetch_sub(a: *AtomicI64, v: i64) -> i64 { return atomic_fetch_sub(&a.val, v) }
@inline(always) fn ai64_fetch_and(a: *AtomicI64, v: i64) -> i64 { return atomic_fetch_and(&a.val, v) }
@inline(always) fn ai64_fetch_or(a: *AtomicI64, v: i64) -> i64 { return atomic_fetch_or(&a.val, v) }
@inline(always) fn ai64_fetch_xor(a: *AtomicI64, v: i64) -> i64 { return atomic_fetch_xor(&a.val, v) }

// --- AtomicU64 ---
@inline(always) fn au64_load(a: *AtomicU64) -> u64 { return atomic_load(&a.val) }
@inline(always) fn au64_load_relaxed(a: *AtomicU64) -> u64 { return atomic_load_ord(&a.val, ORDER_RELAXED) }
@inline(always) fn au64_load_acquire(a: *AtomicU64) -> u64 { return atomic_load_ord(&a.val, ORDER_ACQUIRE) }
@inline(always) fn au64_store(a: *AtomicU64, v: u64) { atomic_store(&a.val, v) }
@inline(always) fn au64_store_relaxed(a: *AtomicU64, v: u64) { atomic_store_ord(&a.val, v, ORDER_RELAXED) }
@inline(always) fn au64_store_release(a: *AtomicU64, v: u64) { atomic_store_ord(&a.val, v, ORDER_RELEASE) }
@inline(always) fn au64_xchg(a: *AtomicU64, v: u64) -> u64 { return atomic_xchg(&a.val, v) }
@inline(always) fn au64_cas(a: *AtomicU64, exp: *u64, des: u64) -> bool { return atomic_cas(&a.val, exp, des) }
@inline(always) fn au64_fetch_add(a: *AtomicU64, v: u64) -> u64 { return atomic_fetch_add(&a.val, v) }
@inline(always) fn au64_fetch_add_relaxed(a: *AtomicU64, v: u64) -> u64 { return atomic_fetch_add_ord(&a.val, v, ORDER_RELAXED) }
@inline(always) fn au64_fetch_sub(a: *AtomicU64, v: u64) -> u64 { return atomic_fetch_sub(&a.val, v) }
@inline(always) fn au64_fetch_and(a: *AtomicU64, v: u64) -> u64 { return atomic_fetch_and(&a.val, v) }
@inline(always) fn au64_fetch_or(a: *AtomicU64, v: u64) -> u64 { return atomic_fetch_or(&a.val, v) }
@inline(always) fn au64_fetch_xor(a: *AtomicU64, v: u64) -> u64 { return atomic_fetch_xor(&a.val, v) }

// --- Generic AtomicPtr[T] ---
@inline(always) fn aptr_load[T](a: *AtomicPtr[T]) -> *T { return atomic_load(&a.val) }
@inline(always) fn aptr_load_relaxed[T](a: *AtomicPtr[T]) -> *T { return atomic_load_ord(&a.val, ORDER_RELAXED) }
@inline(always) fn aptr_load_acquire[T](a: *AtomicPtr[T]) -> *T { return atomic_load_ord(&a.val, ORDER_ACQUIRE) }
@inline(always) fn aptr_store[T](a: *AtomicPtr[T], v: *T) { atomic_store(&a.val, v) }
@inline(always) fn aptr_store_relaxed[T](a: *AtomicPtr[T], v: *T) { atomic_store_ord(&a.val, v, ORDER_RELAXED) }
@inline(always) fn aptr_store_release[T](a: *AtomicPtr[T], v: *T) { atomic_store_ord(&a.val, v, ORDER_RELEASE) }
@inline(always) fn aptr_xchg[T](a: *AtomicPtr[T], v: *T) -> *T { return atomic_xchg(&a.val, v) }
@inline(always) fn aptr_cas[T](a: *AtomicPtr[T], exp: **T, des: *T) -> bool { return atomic_cas(&a.val, exp, des) }

// 2. Platform Externs & Kernel Futex Helpers
@cfg(os == "linux")
extern "libc.so.6" fn pthread_create(tid: *u64, attr: *void, start: fn(*void) -> *void, arg: *void) -> i32

@cfg(os == "linux")
extern "libc.so.6" fn pthread_join(tid: u64, retval: **void) -> i32

@cfg(os == "linux")
extern "libc.so.6" fn pthread_detach(tid: u64) -> i32

@cfg(os == "android")
extern "libc.so" fn pthread_create(tid: *u64, attr: *void, start: fn(*void) -> *void, arg: *void) -> i32

@cfg(os == "android")
extern "libc.so" fn pthread_join(tid: u64, retval: **void) -> i32

@cfg(os == "android")
extern "libc.so" fn pthread_detach(tid: u64) -> i32

// macOS 14.4+ public libSystem.B.dylib pthreads & os_sync_wait_on_address (100% App Store safe)
@cfg(os == "macos")
extern "libSystem.B.dylib" fn pthread_create(tid: *u64, attr: *void, start: fn(*void) -> *void, arg: *void) -> i32

@cfg(os == "macos")
extern "libSystem.B.dylib" fn pthread_join(tid: u64, retval: **void) -> i32

@cfg(os == "macos")
extern "libSystem.B.dylib" fn pthread_detach(tid: u64) -> i32

@cfg(os == "macos")
@link_name("sched_yield")
extern "libSystem.B.dylib" fn mac_sched_yield() -> i32

@cfg(os == "macos")
@link_name("pthread_threadid_np")
extern "libSystem.B.dylib" fn mac_pthread_threadid_np(th: *void, tid: *u64) -> i32

@cfg(os == "macos")
@link_name("sysconf")
extern "libSystem.B.dylib" fn mac_sysconf(name: i32) -> i64

@cfg(os == "macos")
@link_name("os_sync_wait_on_address")
extern "libSystem.B.dylib" fn mac_os_sync_wait_on_address(addr: *void, value: u64, size: u64, flags: u32) -> i32

@cfg(os == "macos")
@link_name("os_sync_wake_by_address_any")
extern "libSystem.B.dylib" fn mac_os_sync_wake_by_address_any(addr: *void, size: u64, flags: u32) -> i32

@cfg(os == "macos")
@link_name("os_sync_wake_by_address_all")
extern "libSystem.B.dylib" fn mac_os_sync_wake_by_address_all(addr: *void, size: u64, flags: u32) -> i32

@cfg(os == "windows")
@link_name("CreateThread")
extern "kernel32.dll" fn win_CreateThread(sa: *void, stack: u64, start: fn(*void) -> *void, arg: *void, flags: u32, tid: *u32) -> *void

@cfg(os == "windows")
@link_name("WaitForSingleObject")
extern "kernel32.dll" fn win_WaitForSingleObject(h: *void, ms: u32) -> u32

@cfg(os == "windows")
@link_name("CloseHandle")
extern "kernel32.dll" fn win_SyncCloseHandle(h: *void) -> i32

@cfg(os == "windows")
@link_name("SwitchToThread")
extern "kernel32.dll" fn win_SwitchToThread() -> i32

@cfg(os == "windows")
@link_name("GetCurrentThreadId")
extern "kernel32.dll" fn win_GetCurrentThreadId() -> u32

@cfg(os == "windows")
@link_name("GetSystemInfo")
extern "kernel32.dll" fn win_GetSystemInfo(info: *u8)

@cfg(os == "windows")
@link_name("AcquireSRWLockExclusive")
extern "kernel32.dll" fn win_AcquireSRWLockExclusive(lock: *u64)

@cfg(os == "windows")
@link_name("TryAcquireSRWLockExclusive")
extern "kernel32.dll" fn win_TryAcquireSRWLockExclusive(lock: *u64) -> u8

@cfg(os == "windows")
@link_name("ReleaseSRWLockExclusive")
extern "kernel32.dll" fn win_ReleaseSRWLockExclusive(lock: *u64)

@cfg(os == "windows")
@link_name("AcquireSRWLockShared")
extern "kernel32.dll" fn win_AcquireSRWLockShared(lock: *u64)

@cfg(os == "windows")
@link_name("TryAcquireSRWLockShared")
extern "kernel32.dll" fn win_TryAcquireSRWLockShared(lock: *u64) -> u8

@cfg(os == "windows")
@link_name("ReleaseSRWLockShared")
extern "kernel32.dll" fn win_ReleaseSRWLockShared(lock: *u64)

@cfg(os == "windows")
@link_name("SleepConditionVariableSRW")
extern "kernel32.dll" fn win_SleepConditionVariableSRW(cv: *u64, lock: *u64, ms: u32, flags: u32) -> i32

@cfg(os == "windows")
@link_name("WakeConditionVariable")
extern "kernel32.dll" fn win_WakeConditionVariable(cv: *u64)

@cfg(os == "windows")
@link_name("WakeAllConditionVariable")
extern "kernel32.dll" fn win_WakeAllConditionVariable(cv: *u64)

// Cross-platform futex / os_sync_wait_on_address wrappers (Linux/Android futex, macOS 14.4+ public API)
@cfg(os != "windows")
@inline(always)
fn sync_futex_wait(addr: *u32, expected: u32) -> i64 {
    comptime if os == "macos" {
        return mac_os_sync_wait_on_address(addr as *void, expected as u64, 4 as u64, 0 as u32) as i64
    } else if arch == "aarch64" {
        return syscall(98, addr, 128, expected as i64, 0, 0, 0)
    } else {
        return syscall(202, addr, 128, expected as i64, 0, 0, 0)
    }
}

@cfg(os != "windows")
@inline(always)
fn sync_futex_wake(addr: *u32, count: i64) -> i64 {
    comptime if os == "macos" {
        if count <= 1 {
            return mac_os_sync_wake_by_address_any(addr as *void, 4 as u64, 0 as u32) as i64
        }
        return mac_os_sync_wake_by_address_all(addr as *void, 4 as u64, 0 as u32) as i64
    } else if arch == "aarch64" {
        return syscall(98, addr, 129, count, 0, 0, 0)
    } else {
        return syscall(202, addr, 129, count, 0, 0, 0)
    }
}

// 3. Native OS Threads & Hardware Queries
struct Thread {
    handle: u64,
    valid: bool,
}

fn thread_valid(t: Thread) -> bool {
    return t.valid && t.handle != 0
}

@cfg(memory == "tsan" || memory == "full")
struct SyncTsanWrap {
    entry: fn(*void) -> *void,
    arg: *void,
    slot: i64,
    used: i32,
}

@cfg(memory == "tsan" || memory == "full")
var g_sync_tsan_wraps: [64]SyncTsanWrap
@cfg(memory == "tsan" || memory == "full")
var g_sync_tsan_wlock: u32 = 0 as u32

@cfg(memory == "tsan" || memory == "full")
@allow(mem_all)
fn sync_tsan_trampoline(raw: *void) -> *void {
    let w = raw as *SyncTsanWrap
    let e = w.entry
    let a = w.arg
    let sl = w.slot
    atomic_store_ord(&w.used, 0 as i32, ORDER_RELEASE)
    rt_tsan_thread(2, sl as u64, 0 as u64)
    let ret = e(a)
    rt_tsan_thread(3, sl as u64, 0 as u64)
    return ret
}

@thread_spawn(entry=0, ctx=1)
fn thread_spawn_raw(entry: fn(*void) -> *void, arg: *void) -> Thread {
    // Publish multithreaded mode BEFORE spawning any worker thread
    mem_enable_mt()
    var t: Thread
    t.handle = 0 as u64
    t.valid = false
    var spawn_entry = entry
    var spawn_arg = arg
    var tsan_slot: i64 = -1
    var tsan_wi: i64 = -1
    comptime if memory == "tsan" || memory == "full" {
        tsan_slot = rt_tsan_thread(0, 0 as u64, 0 as u64)
        while atomic_cas_val_ord(&g_sync_tsan_wlock, 0 as u32, 1 as u32, ORDER_ACQUIRE, ORDER_RELAXED) != 0 {
            while atomic_load_ord(&g_sync_tsan_wlock, ORDER_RELAXED) != 0 { asm { "pause" } }
        }
        var wi: i64 = 0
        while wi < 64 {
            if atomic_load_ord(&g_sync_tsan_wraps[wi].used, ORDER_ACQUIRE) == 0 {
                g_sync_tsan_wraps[wi].entry = entry
                g_sync_tsan_wraps[wi].arg = arg
                g_sync_tsan_wraps[wi].slot = tsan_slot
                atomic_store_ord(&g_sync_tsan_wraps[wi].used, 1 as i32, ORDER_RELEASE)
                tsan_wi = wi
                break
            }
            wi += 1
        }
        atomic_store_ord(&g_sync_tsan_wlock, 0 as u32, ORDER_RELEASE)
        if tsan_wi >= 0 {
            spawn_entry = sync_tsan_trampoline
            spawn_arg = (&g_sync_tsan_wraps[tsan_wi]) as *void
        }
    }
    comptime if os == "windows" {
        var tid: u32 = 0 as u32
        let h = win_CreateThread(null, 0 as u64, spawn_entry, spawn_arg, 0 as u32, &tid)
        if h != null {
            t.handle = h as u64
            t.valid = true
        }
    } else {
        var tid: u64 = 0 as u64
        let rc = pthread_create(&tid, null, spawn_entry, spawn_arg)
        if rc == 0 {
            t.handle = tid
            t.valid = true
        }
    }
    comptime if memory == "tsan" || memory == "full" {
        if t.valid && tsan_slot > 0 {
            rt_tsan_thread(1, tsan_slot as u64, t.handle)
        } else {
            if tsan_wi >= 0 { atomic_store_ord(&g_sync_tsan_wraps[tsan_wi].used, 0 as i32, ORDER_RELEASE) }
            if tsan_slot > 0 { rt_tsan_thread(3, tsan_slot as u64, 0 as u64) }
        }
    }
    return t
}

@thread_spawn(entry=0, ctx=1)
@allow(mem_resource)
fn thread_spawn[T](work: fn(*T), ctx: *T) -> Thread {
    let raw_entry = (work as *void) as fn(*void) -> *void
    return thread_spawn_raw(raw_entry, ctx as *void)
}

@thread_join(handle=0)
fn thread_join(t: *Thread) -> bool {
    if t == null || !t.valid || t.handle == 0 { return false }
    let h = t.handle
    t.handle = 0 as u64
    t.valid = false
    var ok: bool = false
    comptime if os == "windows" {
        let rc = win_WaitForSingleObject(h as *void, 0xFFFFFFFF as u32)
        win_SyncCloseHandle(h as *void)
        ok = (rc == 0)
    } else {
        ok = (pthread_join(h, null as **void) == 0)
    }
    comptime if memory == "tsan" || memory == "full" {
        if ok { rt_tsan_thread(4, h, 0 as u64) }
    }
    return ok
}

@thread_detach(handle=0)
fn thread_detach(t: *Thread) -> bool {
    if t == null || !t.valid || t.handle == 0 { return false }
    let h = t.handle
    t.handle = 0 as u64
    t.valid = false
    var ok: bool = false
    comptime if os == "windows" {
        ok = (win_SyncCloseHandle(h as *void) != 0)
    } else {
        ok = (pthread_detach(h) == 0)
    }
    comptime if memory == "tsan" || memory == "full" {
        rt_tsan_thread(5, h, 0 as u64)
    }
    return ok
}

fn thread_yield() {
    comptime if os == "windows" {
        win_SwitchToThread()
    } else if os == "macos" {
        mac_sched_yield()
    } else if arch == "aarch64" {
        syscall(124) // SYS_sched_yield
    } else {
        syscall(24) // SYS_sched_yield
    }
}

fn thread_id() -> u64 {
    comptime if os == "windows" {
        return win_GetCurrentThreadId() as u64
    } else if os == "macos" {
        var tid: u64 = 0 as u64
        mac_pthread_threadid_np(null, &tid)
        return tid
    } else if arch == "aarch64" {
        return syscall(178) as u64 // SYS_gettid
    } else {
        return syscall(186) as u64 // SYS_gettid
    }
}

fn cpu_count() -> i64 {
    comptime if os == "windows" {
        var info: [64]u8
        var i: i64 = 0
        while i < 64 { info[i] = 0 as u8; i += 1 }
        win_GetSystemInfo(&info[0])
        let n = ((&info[32]) as *u32)[0] as i64
        if n < 1 { return 1 }
        return n
    } else if os == "macos" {
        // _SC_NPROCESSORS_ONLN = 58 on Darwin
        let n = mac_sysconf(58 as i32)
        if n < 1 { return 1 }
        return n
    } else {
        // SYS_sched_getaffinity (204 on x86-64, 123 on AArch64); portable Kernighan bit-count
        var mask: [16]u64
        var i: i64 = 0
        while i < 16 { mask[i] = 0 as u64; i += 1 }
        var rc: i64 = 0
        comptime if arch == "aarch64" {
            rc = syscall(123, 0, 128, &mask[0])
        } else {
            rc = syscall(204, 0, 128, &mask[0])
        }
        if rc <= 0 { return 1 }
        var words = rc / 8
        if words > 16 { words = 16 }
        var cnt: i64 = 0
        i = 0
        while i < words {
            var w = mask[i]
            while w != 0 {
                w = w & (w - (1 as u64))
                cnt += 1
            }
            i += 1
        }
        if cnt < 1 { return 1 }
        return cnt
    }
}

// 4. Foundational Zero-Init Synchronization Primitives

// --- SpinLock (TTAS with PAUSE hint; zero-initialized) ---
struct SpinLock {
    state: u32,
}

@inline(always)
@lock_acquire(kind="spinlock", arg=0)
fn spin_lock(s: *SpinLock) {
    while atomic_cas_val_ord(&s.state, 0 as u32, 1 as u32, ORDER_ACQUIRE, ORDER_RELAXED) != 0 {
        while atomic_load_ord(&s.state, ORDER_RELAXED) != 0 {
            asm { "pause" }
        }
    }
}

@inline(always)
@lock_try_acquire(kind="spinlock", arg=0)
fn spin_try_lock(s: *SpinLock) -> bool {
    return atomic_cas_val_ord(&s.state, 0 as u32, 1 as u32, ORDER_ACQUIRE, ORDER_RELAXED) == 0
}

@inline(always)
@lock_release(kind="spinlock", arg=0)
fn spin_unlock(s: *SpinLock) {
    atomic_store_ord(&s.state, 0 as u32, ORDER_RELEASE)
}

// --- Mutex (zero-init; 3-state futex on Linux, SRWLOCK on Windows) ---
struct Mutex {
    state: u64,
}

@lock_acquire(kind="mutex", arg=0)
fn mutex_lock(m: *Mutex) {
    comptime if os == "windows" {
        win_AcquireSRWLockExclusive(&m.state)
    } else {
        let p = (&m.state) as *u32
        var c = atomic_cas_val_ord(p, 0 as u32, 1 as u32, ORDER_ACQUIRE, ORDER_RELAXED)
        if c == 0 { return }
        // Brief adaptive spin before parking in kernel futex
        var spins: i64 = 0
        while spins < 40 {
            if atomic_load_ord(p, ORDER_RELAXED) == 0 {
                c = atomic_cas_val_ord(p, 0 as u32, 1 as u32, ORDER_ACQUIRE, ORDER_RELAXED)
                if c == 0 { return }
            }
            asm { "pause" }
            spins += 1
        }
        while true {
            if c == 2 || atomic_cas_val_ord(p, 1 as u32, 2 as u32, ORDER_RELAXED, ORDER_RELAXED) != 0 {
                sync_futex_wait(p, 2 as u32)
            }
            c = atomic_cas_val_ord(p, 0 as u32, 2 as u32, ORDER_ACQUIRE, ORDER_RELAXED)
            if c == 0 { return }
        }
    }
}

@lock_try_acquire(kind="mutex", arg=0)
fn mutex_try_lock(m: *Mutex) -> bool {
    comptime if os == "windows" {
        return win_TryAcquireSRWLockExclusive(&m.state) != 0
    } else {
        let p = (&m.state) as *u32
        return atomic_cas_val_ord(p, 0 as u32, 1 as u32, ORDER_ACQUIRE, ORDER_RELAXED) == 0
    }
}

@lock_release(kind="mutex", arg=0)
fn mutex_unlock(m: *Mutex) {
    comptime if os == "windows" {
        win_ReleaseSRWLockExclusive(&m.state)
    } else {
        let p = (&m.state) as *u32
        if atomic_xchg_ord(p, 0 as u32, ORDER_RELEASE) == 2 {
            sync_futex_wake(p, 1)
        }
    }
}

// --- RWLock (zero-init; writer-preferring futex on Linux, SRWLOCK on Windows) ---
// Linux state layout in 8 bytes (two adjacent u32 futex words):
//   st (offset 0): bit 0 = READERS_WAIT, bit 1 = WRITERS_WAIT,
//                  bits 2..31 = reader count (unit 4), 0xFFFFFFFC = WRITER_LOCKED
//   wn (offset 4): writer notification sequence counter
struct RWLock {
    state: u64,
}

const RW_READERS_WAIT = 1
const RW_WRITERS_WAIT = 2
const RW_READER_UNIT  = 4
const RW_READER_MASK  = 0xFFFFFFFC
const RW_WRITER_MASK  = 0xFFFFFFFC

@lock_acquire(kind="rwlock_rd", arg=0)
fn rwlock_rdlock(rw: *RWLock) {
    comptime if os == "windows" {
        win_AcquireSRWLockShared(&rw.state)
    } else {
        let st = (&rw.state) as *u32
        let wmask = RW_WRITER_MASK as u32
        let wwait = RW_WRITERS_WAIT as u32
        let rwait = RW_READERS_WAIT as u32
        let runit = RW_READER_UNIT as u32
        var s = atomic_load_ord(st, ORDER_RELAXED)
        while true {
            if (s & wmask) != wmask && (s & wwait) == 0 {
                let prev = atomic_cas_val_ord(st, s, s + runit, ORDER_ACQUIRE, ORDER_RELAXED)
                if prev == s { return }
                s = prev
                continue
            }
            if (s & rwait) == 0 {
                let prev = atomic_cas_val_ord(st, s, s | rwait, ORDER_RELAXED, ORDER_RELAXED)
                if prev != s { s = prev; continue }
                s = s | rwait
            }
            sync_futex_wait(st, s)
            s = atomic_load_ord(st, ORDER_RELAXED)
        }
    }
}

@lock_try_acquire(kind="rwlock_rd", arg=0)
fn rwlock_try_rdlock(rw: *RWLock) -> bool {
    comptime if os == "windows" {
        return win_TryAcquireSRWLockShared(&rw.state) != 0
    } else {
        let st = (&rw.state) as *u32
        let wmask = RW_WRITER_MASK as u32
        let wwait = RW_WRITERS_WAIT as u32
        let runit = RW_READER_UNIT as u32
        var s = atomic_load_ord(st, ORDER_RELAXED)
        while (s & wmask) != wmask && (s & wwait) == 0 {
            let prev = atomic_cas_val_ord(st, s, s + runit, ORDER_ACQUIRE, ORDER_RELAXED)
            if prev == s { return true }
            s = prev
        }
        return false
    }
}

@lock_release(kind="rwlock_rd", arg=0)
fn rwlock_rdunlock(rw: *RWLock) {
    comptime if os == "windows" {
        win_ReleaseSRWLockShared(&rw.state)
    } else {
        let st = (&rw.state) as *u32
        let wn = st + 1
        let rmask = RW_READER_MASK as u32
        let runit = RW_READER_UNIT as u32
        let wwait = RW_WRITERS_WAIT as u32
        let rwait = RW_READERS_WAIT as u32
        let prev = atomic_fetch_sub_ord(st, runit, ORDER_SEQ_CST)
        if (prev & rmask) == runit {
            if (prev & wwait) != 0 {
                atomic_fetch_add_ord(wn, 1 as u32, ORDER_SEQ_CST)
                sync_futex_wake(wn, 1)
            } else if (prev & rwait) != 0 {
                atomic_fetch_and_ord(st, 0xFFFFFFFE as u32, ORDER_RELAXED)
                sync_futex_wake(st, 0x7FFFFFFF)
            }
        }
    }
}

@lock_acquire(kind="rwlock_wr", arg=0)
fn rwlock_wrlock(rw: *RWLock) {
    comptime if os == "windows" {
        win_AcquireSRWLockExclusive(&rw.state)
    } else {
        let st = (&rw.state) as *u32
        let wn = st + 1
        let rmask = RW_READER_MASK as u32
        let wmask = RW_WRITER_MASK as u32
        let wwait = RW_WRITERS_WAIT as u32
        var s = atomic_load_ord(st, ORDER_RELAXED)
        while true {
            if (s & rmask) == 0 {
                let prev = atomic_cas_val_ord(st, s, s | wmask, ORDER_ACQUIRE, ORDER_RELAXED)
                if prev == s { return }
                s = prev
                continue
            }
            // Capture writer_notify seq BEFORE confirming WRITERS_WAIT is published in st
            let w = atomic_load_ord(wn, ORDER_SEQ_CST)
            s = atomic_load_ord(st, ORDER_SEQ_CST)
            if (s & rmask) == 0 { continue }
            if (s & wwait) == 0 {
                let prev = atomic_cas_val_ord(st, s, s | wwait, ORDER_SEQ_CST, ORDER_RELAXED)
                if prev != s { s = prev; continue }
            }
            sync_futex_wait(wn, w)
            s = atomic_load_ord(st, ORDER_RELAXED)
        }
    }
}

@lock_try_acquire(kind="rwlock_wr", arg=0)
fn rwlock_try_wrlock(rw: *RWLock) -> bool {
    comptime if os == "windows" {
        return win_TryAcquireSRWLockExclusive(&rw.state) != 0
    } else {
        let st = (&rw.state) as *u32
        let rmask = RW_READER_MASK as u32
        let wmask = RW_WRITER_MASK as u32
        var s = atomic_load_ord(st, ORDER_RELAXED)
        while (s & rmask) == 0 {
            let prev = atomic_cas_val_ord(st, s, s | wmask, ORDER_ACQUIRE, ORDER_RELAXED)
            if prev == s { return true }
            s = prev
        }
        return false
    }
}

@lock_release(kind="rwlock_wr", arg=0)
fn rwlock_wrunlock(rw: *RWLock) {
    comptime if os == "windows" {
        win_ReleaseSRWLockExclusive(&rw.state)
    } else {
        let st = (&rw.state) as *u32
        let wn = st + 1
        let wwait = RW_WRITERS_WAIT as u32
        let rwait = RW_READERS_WAIT as u32
        let prev = atomic_xchg_ord(st, 0 as u32, ORDER_SEQ_CST)
        if (prev & wwait) != 0 {
            atomic_fetch_add_ord(wn, 1 as u32, ORDER_SEQ_CST)
            sync_futex_wake(wn, 0x7FFFFFFF)
        }
        if (prev & rwait) != 0 {
            sync_futex_wake(st, 0x7FFFFFFF)
        }
    }
}

// --- CondVar (zero-init; seq + waiter-count futex on Linux/macOS, CONDITION_VARIABLE on Windows) ---
// Layout of `state` on little-endian POSIX/macOS:
//   [0..3] (u32): notification sequence word (futex target)
//   [4..7] (u32): active waiter count (skips SYS_futex(FUTEX_WAKE) completely when 0)
struct CondVar {
    state: u64,
}

@allow(mem_lock)
fn cond_wait(cv: *CondVar, m: *Mutex) {
    comptime if os == "windows" {
        win_SleepConditionVariableSRW(&cv.state, &m.state, 0xFFFFFFFF as u32, 0 as u32)
    } else {
        let seq = (&cv.state) as *u32
        let waiters = seq + 1
        atomic_fetch_add_ord(waiters, 1 as u32, ORDER_SEQ_CST)
        let s = atomic_load_ord(seq, ORDER_SEQ_CST)
        mutex_unlock(m)
        sync_futex_wait(seq, s)
        atomic_fetch_sub_ord(waiters, 1 as u32, ORDER_RELAXED)
        mutex_lock(m)
    }
}

fn cond_notify_one(cv: *CondVar) {
    comptime if os == "windows" {
        win_WakeConditionVariable(&cv.state)
    } else {
        let seq = (&cv.state) as *u32
        let waiters = seq + 1
        atomic_fetch_add_ord(seq, 1 as u32, ORDER_SEQ_CST)
        if atomic_load_ord(waiters, ORDER_SEQ_CST) != 0 {
            sync_futex_wake(seq, 1)
        }
    }
}

fn cond_notify_all(cv: *CondVar) {
    comptime if os == "windows" {
        win_WakeAllConditionVariable(&cv.state)
    } else {
        let seq = (&cv.state) as *u32
        let waiters = seq + 1
        atomic_fetch_add_ord(seq, 1 as u32, ORDER_SEQ_CST)
        if atomic_load_ord(waiters, ORDER_SEQ_CST) != 0 {
            sync_futex_wake(seq, 0x7FFFFFFF)
        }
    }
}

// --- Semaphore ---
struct Semaphore {
    mtx: Mutex,
    cv: CondVar,
    count: i64,
}

fn sem_init(s: *Semaphore, initial: i64) {
    s.mtx.state = 0 as u64
    s.cv.state = 0 as u64
    s.count = initial
}

fn sem_wait(s: *Semaphore) {
    mutex_lock(&s.mtx)
    while s.count <= 0 {
        cond_wait(&s.cv, &s.mtx)
    }
    s.count -= 1
    mutex_unlock(&s.mtx)
}

fn sem_try_wait(s: *Semaphore) -> bool {
    mutex_lock(&s.mtx)
    if s.count > 0 {
        s.count -= 1
        mutex_unlock(&s.mtx)
        return true
    }
    mutex_unlock(&s.mtx)
    return false
}

fn sem_post(s: *Semaphore) {
    mutex_lock(&s.mtx)
    s.count += 1
    cond_notify_one(&s.cv)
    mutex_unlock(&s.mtx)
}

fn sem_post_n(s: *Semaphore, n: i64) {
    if n <= 0 { return }
    mutex_lock(&s.mtx)
    s.count += n
    if n == 1 {
        cond_notify_one(&s.cv)
    } else {
        cond_notify_all(&s.cv)
    }
    mutex_unlock(&s.mtx)
}

// --- Barrier (generation-counted, safe for immediate reuse) ---
struct Barrier {
    mtx: Mutex,
    cv: CondVar,
    target: i64,
    arrived: i64,
    gen: i64,
}

fn barrier_init(b: *Barrier, count: i64) {
    b.mtx.state = 0 as u64
    b.cv.state = 0 as u64
    var c = count
    if c < 1 { c = 1 }
    b.target = c
    b.arrived = 0
    b.gen = 0
}

fn barrier_wait(b: *Barrier) -> bool {
    mutex_lock(&b.mtx)
    let my_gen = b.gen
    b.arrived += 1
    if b.arrived >= b.target {
        b.arrived = 0
        b.gen += 1
        cond_notify_all(&b.cv)
        mutex_unlock(&b.mtx)
        return true
    }
    while b.gen == my_gen {
        cond_wait(&b.cv, &b.mtx)
    }
    mutex_unlock(&b.mtx)
    return false
}

// --- Once (zero-init; wait-free acquire fast-path) ---
struct Once {
    state: u64,
}

fn once_run(o: *Once, f: fn()) {
    let p = (&o.state) as *u32
    if atomic_load_ord(p, ORDER_ACQUIRE) == 2 { return }
    if atomic_cas_val_ord(p, 0 as u32, 1 as u32, ORDER_ACQUIRE, ORDER_RELAXED) == 0 {
        f()
        let prev = atomic_xchg_ord(p, 2 as u32, ORDER_RELEASE)
        comptime if os != "windows" {
            if prev == 3 {
                sync_futex_wake(p, 0x7FFFFFFF)
            }
        }
        return
    }
    while true {
        let s = atomic_load_ord(p, ORDER_ACQUIRE)
        if s == 2 { return }
        comptime if os != "windows" {
            if s == 1 {
                if atomic_cas_val_ord(p, 1 as u32, 3 as u32, ORDER_RELAXED, ORDER_RELAXED) == 2 {
                    if atomic_load_ord(p, ORDER_ACQUIRE) == 2 { return }
                }
            }
            sync_futex_wait(p, 3 as u32)
        } else {
            var k: i64 = 0
            while k < 32 {
                if atomic_load_ord(p, ORDER_ACQUIRE) == 2 { return }
                asm { "pause" }
                k += 1
            }
            win_SwitchToThread()
        }
    }
}

// 5. Higher-Level Concurrency: Bounded Channel[T], ThreadPool & parallel_for
// Zero per-message / per-task heap allocations; zero hidden worker threads.

// --- Bounded Generic MPMC Channel[T] ---
struct Channel[T] {
    buf: *T,
    cap: i64,
    head: i64,
    tail: i64,
    len: i64,
    closed: bool,
    mtx: Mutex,
    not_empty: CondVar,
    not_full: CondVar,
}

fn chan_init[T](ch: *Channel[T], cap: i64) -> bool {
    if ch == null || cap < 1 { return false }
    let mem = heap_alloc(cap * sizeof(T)) as *T
    if mem == null { return false }
    ch.buf = mem
    ch.cap = cap
    ch.head = 0
    ch.tail = 0
    ch.len = 0
    ch.closed = false
    ch.mtx.state = 0 as u64
    ch.not_empty.state = 0 as u64
    ch.not_full.state = 0 as u64
    return true
}

fn chan_free[T](ch: *Channel[T]) {
    if ch == null { return }
    if ch.buf != null {
        heap_free(ch.buf as *u8)
        ch.buf = null as *T
    }
    ch.cap = 0
    ch.head = 0
    ch.tail = 0
    ch.len = 0
    ch.closed = true
}

fn chan_close[T](ch: *Channel[T]) {
    if ch == null { return }
    mutex_lock(&ch.mtx)
    ch.closed = true
    cond_notify_all(&ch.not_empty)
    cond_notify_all(&ch.not_full)
    mutex_unlock(&ch.mtx)
}

fn chan_send[T](ch: *Channel[T], val: T) -> bool {
    if ch == null || ch.buf == null { return false }
    mutex_lock(&ch.mtx)
    while ch.len >= ch.cap && !ch.closed {
        cond_wait(&ch.not_full, &ch.mtx)
    }
    if ch.closed {
        mutex_unlock(&ch.mtx)
        return false
    }
    ch.buf[ch.tail] = val
    ch.tail += 1
    if ch.tail >= ch.cap { ch.tail = 0 }
    ch.len += 1
    cond_notify_one(&ch.not_empty)
    mutex_unlock(&ch.mtx)
    return true
}

fn chan_try_send[T](ch: *Channel[T], val: T) -> bool {
    if ch == null || ch.buf == null { return false }
    mutex_lock(&ch.mtx)
    if ch.closed || ch.len >= ch.cap {
        mutex_unlock(&ch.mtx)
        return false
    }
    ch.buf[ch.tail] = val
    ch.tail += 1
    if ch.tail >= ch.cap { ch.tail = 0 }
    ch.len += 1
    cond_notify_one(&ch.not_empty)
    mutex_unlock(&ch.mtx)
    return true
}

fn chan_recv[T](ch: *Channel[T], out: *T) -> bool {
    if ch == null || ch.buf == null || out == null { return false }
    mutex_lock(&ch.mtx)
    while ch.len == 0 && !ch.closed {
        cond_wait(&ch.not_empty, &ch.mtx)
    }
    if ch.len == 0 {
        mutex_unlock(&ch.mtx)
        return false
    }
    out[0] = ch.buf[ch.head]
    ch.head += 1
    if ch.head >= ch.cap { ch.head = 0 }
    ch.len -= 1
    cond_notify_one(&ch.not_full)
    mutex_unlock(&ch.mtx)
    return true
}

fn chan_try_recv[T](ch: *Channel[T], out: *T) -> bool {
    if ch == null || ch.buf == null || out == null { return false }
    mutex_lock(&ch.mtx)
    if ch.len == 0 {
        mutex_unlock(&ch.mtx)
        return false
    }
    out[0] = ch.buf[ch.head]
    ch.head += 1
    if ch.head >= ch.cap { ch.head = 0 }
    ch.len -= 1
    cond_notify_one(&ch.not_full)
    mutex_unlock(&ch.mtx)
    return true
}

// --- Explicit Fixed-Queue ThreadPool (Zero Per-Task Allocations) ---
struct PoolTask {
    func: fn(*void),
    arg: *void,
}

struct ThreadPool {
    workers: *Thread,
    num_workers: i64,
    queue: *PoolTask,
    qcap: i64,
    qhead: i64,
    qtail: i64,
    qlen: i64,
    active: i64,
    stopping: bool,
    mtx: Mutex,
    has_work: CondVar,
    has_space: CondVar,
    idle_cv: CondVar,
}

fn tpool_worker_main(tp: *ThreadPool) {
    mutex_lock(&tp.mtx)
    while true {
        while tp.qlen == 0 && !tp.stopping {
            cond_wait(&tp.has_work, &tp.mtx)
        }
        if tp.qlen == 0 && tp.stopping {
            mutex_unlock(&tp.mtx)
            return
        }
        let f = tp.queue[tp.qhead].func
        let a = tp.queue[tp.qhead].arg
        tp.qhead += 1
        if tp.qhead >= tp.qcap { tp.qhead = 0 }
        tp.qlen -= 1
        tp.active += 1
        cond_notify_one(&tp.has_space)
        mutex_unlock(&tp.mtx)

        f(a)

        mutex_lock(&tp.mtx)
        tp.active -= 1
        if tp.qlen == 0 && tp.active == 0 {
            cond_notify_all(&tp.idle_cv)
        }
    }
}

fn tpool_init(tp: *ThreadPool, num_workers: i64, queue_cap: i64) -> bool {
    if tp == null { return false }
    var nw = num_workers
    if nw <= 0 { nw = cpu_count() }
    var qc = queue_cap
    if qc < 16 { qc = 16 }

    tp.workers = null as *Thread
    tp.num_workers = 0
    tp.queue = null as *PoolTask
    tp.qcap = 0
    tp.qhead = 0
    tp.qtail = 0
    tp.qlen = 0
    tp.active = 0
    tp.stopping = false
    tp.mtx.state = 0 as u64
    tp.has_work.state = 0 as u64
    tp.has_space.state = 0 as u64
    tp.idle_cv.state = 0 as u64

    let ws = heap_alloc(nw * sizeof(Thread)) as *Thread
    if ws == null { return false }
    let qs = heap_alloc(qc * sizeof(PoolTask)) as *PoolTask
    if qs == null {
        heap_free(ws as *u8)
        return false
    }
    tp.workers = ws
    tp.num_workers = nw
    tp.queue = qs
    tp.qcap = qc

    var i: i64 = 0
    while i < nw {
        tp.workers[i] = thread_spawn[ThreadPool](tpool_worker_main, tp)
        if !thread_valid(tp.workers[i]) {
            // Roll back partial thread creation cleanly
            mutex_lock(&tp.mtx)
            tp.stopping = true
            cond_notify_all(&tp.has_work)
            mutex_unlock(&tp.mtx)
            var j: i64 = 0
            while j < i {
                thread_join(&tp.workers[j])
                j += 1
            }
            heap_free(tp.workers as *u8)
            heap_free(tp.queue as *u8)
            tp.workers = null as *Thread
            tp.queue = null as *PoolTask
            tp.num_workers = 0
            tp.qcap = 0
            return false
        }
        i += 1
    }
    return true
}

fn tpool_submit(tp: *ThreadPool, func: fn(*void), arg: *void) -> bool {
    if tp == null || tp.workers == null { return false }
    mutex_lock(&tp.mtx)
    while tp.qlen >= tp.qcap && !tp.stopping {
        cond_wait(&tp.has_space, &tp.mtx)
    }
    if tp.stopping {
        mutex_unlock(&tp.mtx)
        return false
    }
    tp.queue[tp.qtail].func = func
    tp.queue[tp.qtail].arg = arg
    tp.qtail += 1
    if tp.qtail >= tp.qcap { tp.qtail = 0 }
    tp.qlen += 1
    cond_notify_one(&tp.has_work)
    mutex_unlock(&tp.mtx)
    return true
}

fn tpool_try_submit(tp: *ThreadPool, func: fn(*void), arg: *void) -> bool {
    if tp == null || tp.workers == null { return false }
    mutex_lock(&tp.mtx)
    if tp.stopping || tp.qlen >= tp.qcap {
        mutex_unlock(&tp.mtx)
        return false
    }
    tp.queue[tp.qtail].func = func
    tp.queue[tp.qtail].arg = arg
    tp.qtail += 1
    if tp.qtail >= tp.qcap { tp.qtail = 0 }
    tp.qlen += 1
    cond_notify_one(&tp.has_work)
    mutex_unlock(&tp.mtx)
    return true
}

fn tpool_wait_idle(tp: *ThreadPool) {
    if tp == null || tp.workers == null { return }
    mutex_lock(&tp.mtx)
    while tp.qlen > 0 || tp.active > 0 {
        cond_wait(&tp.idle_cv, &tp.mtx)
    }
    mutex_unlock(&tp.mtx)
}

fn tpool_destroy(tp: *ThreadPool) {
    if tp == null || tp.workers == null { return }
    mutex_lock(&tp.mtx)
    tp.stopping = true
    cond_notify_all(&tp.has_work)
    cond_notify_all(&tp.has_space)
    mutex_unlock(&tp.mtx)

    var i: i64 = 0
    while i < tp.num_workers {
        thread_join(&tp.workers[i])
        i += 1
    }
    heap_free(tp.workers as *u8)
    heap_free(tp.queue as *u8)
    tp.workers = null as *Thread
    tp.queue = null as *PoolTask
    tp.num_workers = 0
    tp.qcap = 0
    tp.qhead = 0
    tp.qtail = 0
    tp.qlen = 0
    tp.active = 0
}

// --- Lock-Free Chunk-Claiming parallel_for (Caller Participates; Zero Allocs) ---
// Cache-line-isolated layout prevents false sharing between hot atomic cursor,
// read-only task metadata, and completion synchronization fields.
@align(64)
struct ParForState {
    // Cache line 0: read-only fields during chunk execution
    count: i64,
    chunk: i64,
    work: fn(i64, i64, *void),
    ctx: *void,
    _pad0: [4]u64,
    // Cache line 1: hot atomic work-stealing cursor
    cursor: AtomicI64,
    _pad1: [7]u64,
    // Cache line 2: completion notification fields
    remaining: AtomicI64,
    done: bool,
    mtx: Mutex,
    done_cv: CondVar,
}

fn par_for_run_chunks(st: *ParForState) {
    let n = st.count
    let ch = st.chunk
    let wf = st.work
    let cx = st.ctx
    while true {
        let start = atomic_fetch_add_ord(&st.cursor.val, ch, ORDER_RELAXED)
        if start >= n { break }
        var end = start + ch
        if end > n { end = n }
        wf(start, end, cx)
    }
}

fn par_for_worker(raw: *void) {
    let st = raw as *ParForState
    par_for_run_chunks(st)
    if atomic_fetch_sub_ord(&st.remaining.val, 1, ORDER_ACQ_REL) == 1 {
        mutex_lock(&st.mtx)
        st.done = true
        cond_notify_one(&st.done_cv)
        mutex_unlock(&st.mtx)
    }
}

fn parallel_for(tp: *ThreadPool, count: i64, chunk: i64, work: fn(i64, i64, *void), ctx: *void) {
    if count <= 0 { return }
    var ch = chunk
    if ch <= 0 {
        var parts: i64 = 1
        if tp != null && tp.num_workers > 0 { parts = tp.num_workers + 1 }
        ch = count / (parts * 4)
        if ch < 1 { ch = 1 }
    }
    if tp == null || tp.workers == null || tp.num_workers <= 0 || count <= ch {
        work(0, count, ctx)
        return
    }
    let num_chunks = (count + ch - 1) / ch
    var want = num_chunks - 1
    if want > tp.num_workers { want = tp.num_workers }

    var st: ParForState
    st.cursor.val = 0
    st.remaining.val = 1 // caller holds 1 ref until its own chunks finish
    st.count = count
    st.chunk = ch
    st.work = work
    st.ctx = ctx
    st.done = false
    st.mtx.state = 0 as u64
    st.done_cv.state = 0 as u64

    // Submit all worker tasks under a single mutex acquisition with one batch notify
    if want > 0 {
        mutex_lock(&tp.mtx)
        var submitted: i64 = 0
        if !tp.stopping {
            while submitted < want && tp.qlen < tp.qcap {
                tp.queue[tp.qtail].func = par_for_worker
                tp.queue[tp.qtail].arg = (&st) as *void
                tp.qtail += 1
                if tp.qtail >= tp.qcap { tp.qtail = 0 }
                tp.qlen += 1
                submitted += 1
            }
        }
        if submitted > 0 {
            atomic_fetch_add_ord(&st.remaining.val, submitted, ORDER_RELAXED)
            if submitted == 1 {
                cond_notify_one(&tp.has_work)
            } else {
                cond_notify_all(&tp.has_work)
            }
        }
        mutex_unlock(&tp.mtx)
    }

    // Caller thread participates directly in chunk execution
    par_for_run_chunks(&st)

    // Release caller's ref; if workers are still active, wait until last worker sets st.done
    if atomic_fetch_sub_ord(&st.remaining.val, 1, ORDER_ACQ_REL) > 1 {
        mutex_lock(&st.mtx)
        while !st.done {
            cond_wait(&st.done_cv, &st.mtx)
        }
        mutex_unlock(&st.mtx)
    }
}
