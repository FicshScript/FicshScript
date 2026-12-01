// =============================================================================
// std/sync.fs — Hardware Fences, SpinLock & Cross-Platform OS Threads
// =============================================================================

@inline(always)
fn sync_mfence() { asm { "mfence" } }

@inline(always)
fn sync_lfence() { asm { "lfence" } }

@inline(always)
fn sync_sfence() { asm { "sfence" } }

@inline(always)
fn sync_pause()  { asm { "pause" } }

@cfg(os == "linux")
extern "libc.so.6" fn pthread_create(tid: *u64, attr: *void, start: fn(*void) -> *void, arg: *void) -> i32

@cfg(os == "linux")
extern "libc.so.6" fn pthread_join(tid: u64, retval: **void) -> i32

@cfg(os == "windows")
@link_name("CreateThread")
extern "kernel32.dll" fn win_CreateThread(sa: *void, stack: u64, start: fn(*void) -> *void, arg: *void, flags: u32, tid: *u32) -> *void

@cfg(os == "windows")
@link_name("WaitForSingleObject")
extern "kernel32.dll" fn win_WaitForSingleObject(h: *void, ms: u32) -> u32

@cfg(os == "windows")
@link_name("CloseHandle")
extern "kernel32.dll" fn win_SyncCloseHandle(h: *void) -> i32

struct Thread {
    handle: u64,
}

fn thread_spawn(entry: fn(*void) -> *void, arg: *void) -> Thread {
    var t: Thread
    t.handle = 0 as u64
    comptime if os == "windows" {
        var tid: u32 = 0 as u32
        let h = win_CreateThread(null, 0 as u64, entry, arg, 0 as u32, &tid)
        t.handle = h as u64
    } else {
        var tid: u64 = 0 as u64
        pthread_create(&tid, null, entry, arg)
        t.handle = tid
    }
    return t
}

fn thread_join(t: Thread) {
    if t.handle == 0 { return }
    comptime if os == "windows" {
        win_WaitForSingleObject(t.handle as *void, 0xFFFFFFFF as u32)
        win_SyncCloseHandle(t.handle as *void)
    } else {
        pthread_join(t.handle, null as **void)
    }
}
