// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// This file is a Runtime Component under Section 5.2 of the License.

// std/net.fs - Cross-Platform TCP/UDP Sockets
// Linux (syscalls), Android (libc.so for netd/VPN hooks), macOS (libSystem), Win64

import std.os

const AF_INET     = 2
const SOCK_STREAM = 1
const SOCK_DGRAM  = 2

@cfg(os == "macos")
const SOL_SOCKET   = 0xFFFF
@cfg(os == "macos")
const SO_REUSEADDR = 4

@cfg(os != "macos")
const SOL_SOCKET   = 1
@cfg(os != "macos")
const SO_REUSEADDR = 2

@cfg(os == "macos")
@packed
struct SockAddrIn {
    sin_len: u8,
    sin_family: u8,
    sin_port: u16,
    sin_addr: u32,
    sin_zero: [8]u8,
}

@cfg(os != "macos")
@packed
struct SockAddrIn {
    sin_family: u16,
    sin_port: u16,
    sin_addr: u32,
    sin_zero: [8]u8,
}

// --- Windows ws2_32.dll externs ---
@cfg(os == "windows")
extern "ws2_32.dll" fn WSAStartup(ver: u16, data: *u8) -> i32
@cfg(os == "windows")
extern "ws2_32.dll" fn socket(af: i32, stype: i32, proto: i32) -> i64
@cfg(os == "windows")
extern "ws2_32.dll" fn bind(s: i64, addr: *SockAddrIn, len: i32) -> i32
@cfg(os == "windows")
extern "ws2_32.dll" fn listen(s: i64, backlog: i32) -> i32
@cfg(os == "windows")
extern "ws2_32.dll" fn accept(s: i64, addr: *SockAddrIn, len: *i32) -> i64
@cfg(os == "windows")
extern "ws2_32.dll" fn connect(s: i64, addr: *SockAddrIn, len: i32) -> i32
@cfg(os == "windows")
extern "ws2_32.dll" fn send(s: i64, buf: *const u8, len: i32, flags: i32) -> i32
@cfg(os == "windows")
extern "ws2_32.dll" fn recv(s: i64, buf: *u8, len: i32, flags: i32) -> i32
@cfg(os == "windows")
extern "ws2_32.dll" fn closesocket(s: i64) -> i32

// --- macOS libSystem.B.dylib externs ---
@cfg(os == "macos")
@link_name("socket")
extern "libSystem.B.dylib" fn posix_socket(af: i32, stype: i32, proto: i32) -> i32
@cfg(os == "macos")
@link_name("bind")
extern "libSystem.B.dylib" fn posix_bind(fd: i32, addr: *SockAddrIn, len: u32) -> i32
@cfg(os == "macos")
@link_name("listen")
extern "libSystem.B.dylib" fn posix_listen(fd: i32, backlog: i32) -> i32
@cfg(os == "macos")
@link_name("accept")
extern "libSystem.B.dylib" fn posix_accept(fd: i32, addr: *SockAddrIn, len: *u32) -> i32
@cfg(os == "macos")
@link_name("connect")
extern "libSystem.B.dylib" fn posix_connect(fd: i32, addr: *SockAddrIn, len: u32) -> i32
@cfg(os == "macos")
@link_name("setsockopt")
extern "libSystem.B.dylib" fn posix_setsockopt(fd: i32, level: i32, optname: i32, optval: *void, optlen: u32) -> i32
@cfg(os == "macos")
@link_name("send")
extern "libSystem.B.dylib" fn posix_send(fd: i32, buf: *const u8, len: u64, flags: i32) -> i64
@cfg(os == "macos")
@link_name("recv")
extern "libSystem.B.dylib" fn posix_recv(fd: i32, buf: *u8, len: u64, flags: i32) -> i64
@cfg(os == "macos")
@link_name("close")
extern "libSystem.B.dylib" fn posix_close(fd: i32) -> i32

// --- Android Bionic libc.so externs (triggers libnetd_client.so VPN & per-app routing hooks) ---
@cfg(os == "android")
@link_name("socket")
extern "libc.so" fn posix_socket(af: i32, stype: i32, proto: i32) -> i32
@cfg(os == "android")
@link_name("bind")
extern "libc.so" fn posix_bind(fd: i32, addr: *SockAddrIn, len: u32) -> i32
@cfg(os == "android")
@link_name("listen")
extern "libc.so" fn posix_listen(fd: i32, backlog: i32) -> i32
@cfg(os == "android")
@link_name("accept")
extern "libc.so" fn posix_accept(fd: i32, addr: *SockAddrIn, len: *u32) -> i32
@cfg(os == "android")
@link_name("connect")
extern "libc.so" fn posix_connect(fd: i32, addr: *SockAddrIn, len: u32) -> i32
@cfg(os == "android")
@link_name("setsockopt")
extern "libc.so" fn posix_setsockopt(fd: i32, level: i32, optname: i32, optval: *void, optlen: u32) -> i32
@cfg(os == "android")
@link_name("send")
extern "libc.so" fn posix_send(fd: i32, buf: *const u8, len: u64, flags: i32) -> i64
@cfg(os == "android")
@link_name("recv")
extern "libc.so" fn posix_recv(fd: i32, buf: *u8, len: u64, flags: i32) -> i64
@cfg(os == "android")
@link_name("close")
extern "libc.so" fn posix_close(fd: i32) -> i32

@inline(always)
fn net_htons(v: u16) -> u16 {
    let x = v as u64
    return (((x & 0xFF) << 8) | ((x >> 8) & 0xFF)) as u16
}

fn net_ipv4(a: u8, b: u8, c: u8, d: u8) -> u32 {
    return ((a as u32) | ((b as u32) << 8) | ((c as u32) << 16) | ((d as u32) << 24)) as u32
}

fn net_make_addr(ip: u32, port: u16) -> SockAddrIn {
    var addr: SockAddrIn
    comptime if os == "macos" {
        addr.sin_len    = 16 as u8
        addr.sin_family = AF_INET as u8
    } else {
        addr.sin_family = AF_INET as u16
    }
    addr.sin_port = net_htons(port)
    addr.sin_addr = ip
    var i: i64 = 0
    while i < 8 {
        addr.sin_zero[i] = 0 as u8
        i += 1
    }
    return addr
}

fn net_init() {
    comptime if os == "windows" {
        var wsa: [512]u8
        WSAStartup(0x0202 as u16, &wsa[0])
    }
}

@resource_acquire(kind="socket", fail="<0")
fn net_tcp_socket() -> i64 {
    comptime if os == "windows" {
        return socket(AF_INET as i32, SOCK_STREAM as i32, 0 as i32)
    } else if os == "macos" || os == "android" {
        return posix_socket(AF_INET as i32, SOCK_STREAM as i32, 0 as i32) as i64
    } else if arch == "aarch64" {
        return syscall(198, AF_INET, SOCK_STREAM, 0)
    } else {
        return syscall(41, AF_INET, SOCK_STREAM, 0)
    }
}

@resource_acquire(kind="socket", fail="<0")
@allow(mem_resource)
fn net_tcp_listen(ip: u32, port: u16, backlog: i64) -> i64 {
    let fd = net_tcp_socket()
    if fd < 0 { return -1 }
    var addr = net_make_addr(ip, port)
    comptime if os == "windows" {
        if bind(fd, &addr, sizeof(SockAddrIn) as i32) != 0 { closesocket(fd); return -1 }
        if listen(fd, backlog as i32) != 0 { closesocket(fd); return -1 }
        return fd
    } else if os == "macos" || os == "android" {
        var one: i32 = 1 as i32
        posix_setsockopt(fd as i32, SOL_SOCKET as i32, SO_REUSEADDR as i32, (&one) as *void, 4 as u32)
        if posix_bind(fd as i32, &addr, sizeof(SockAddrIn) as u32) < 0 { posix_close(fd as i32); return -1 }
        if posix_listen(fd as i32, backlog as i32) < 0 { posix_close(fd as i32); return -1 }
        return fd
    } else if arch == "aarch64" {
        var one: i32 = 1 as i32
        syscall(208, fd, SOL_SOCKET, SO_REUSEADDR, &one, 4)
        if syscall(200, fd, &addr, sizeof(SockAddrIn)) < 0 { syscall(57, fd); return -1 }
        if syscall(201, fd, backlog) < 0 { syscall(57, fd); return -1 }
        return fd
    } else {
        var one: i32 = 1 as i32
        syscall(54, fd, SOL_SOCKET, SO_REUSEADDR, &one, 4)
        if syscall(49, fd, &addr, sizeof(SockAddrIn)) < 0 { syscall(3, fd); return -1 }
        if syscall(50, fd, backlog) < 0 { syscall(3, fd); return -1 }
        return fd
    }
}

@resource_acquire(kind="socket", fail="<0")
@allow(mem_resource)
fn net_tcp_connect(ip: u32, port: u16) -> i64 {
    let fd = net_tcp_socket()
    if fd < 0 { return -1 }
    var addr = net_make_addr(ip, port)
    comptime if os == "windows" {
        if connect(fd, &addr, sizeof(SockAddrIn) as i32) != 0 { closesocket(fd); return -1 }
        return fd
    } else if os == "macos" || os == "android" {
        if posix_connect(fd as i32, &addr, sizeof(SockAddrIn) as u32) < 0 { posix_close(fd as i32); return -1 }
        return fd
    } else if arch == "aarch64" {
        if syscall(203, fd, &addr, sizeof(SockAddrIn)) < 0 { syscall(57, fd); return -1 }
        return fd
    } else {
        if syscall(42, fd, &addr, sizeof(SockAddrIn)) < 0 { syscall(3, fd); return -1 }
        return fd
    }
}

@resource_acquire(kind="socket", fail="<0")
fn net_tcp_accept(listen_fd: i64) -> i64 {
    comptime if os == "windows" {
        return accept(listen_fd, null as *SockAddrIn, null as *i32)
    } else if os == "macos" || os == "android" {
        return posix_accept(listen_fd as i32, null as *SockAddrIn, null as *u32) as i64
    } else if arch == "aarch64" {
        return syscall(202, listen_fd, null, null)
    } else {
        return syscall(43, listen_fd, null, null)
    }
}

@resource_use(kind="socket", arg=0)
@reads(ptr=1, len=2)
fn net_send(fd: i64, buf: *const u8, len: i64) -> i64 {
    comptime if os == "windows" {
        return send(fd, buf, len as i32, 0 as i32) as i64
    } else if os == "macos" || os == "android" {
        return posix_send(fd as i32, buf, len as u64, 0 as i32)
    } else if arch == "aarch64" {
        return syscall(206, fd, buf, len, 0, null, 0)
    } else {
        return syscall(44, fd, buf, len, 0, null, 0)
    }
}

@resource_use(kind="socket", arg=0)
@writes(ptr=1, len=2)
fn net_recv(fd: i64, buf: *u8, len: i64) -> i64 {
    var n: i64 = 0
    comptime if os == "windows" {
        n = recv(fd, buf, len as i32, 0 as i32) as i64
    } else if os == "macos" || os == "android" {
        n = posix_recv(fd as i32, buf, len as u64, 0 as i32)
    } else if arch == "aarch64" {
        n = syscall(207, fd, buf, len, 0, null, null)
    } else {
        n = syscall(45, fd, buf, len, 0, null, null)
    }
    comptime if memory != "off" && memory != "fast" {
        if n > 0 { rt_mark_init(buf, n) }
    }
    return n
}

@resource_release(kind="socket", arg=0)
fn net_close(fd: i64) {
    comptime if os == "windows" {
        closesocket(fd)
    } else if os == "macos" || os == "android" {
        posix_close(fd as i32)
    } else if arch == "aarch64" {
        syscall(57, fd)
    } else {
        syscall(3, fd)
    }
}
