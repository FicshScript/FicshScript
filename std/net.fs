// Copyright (c) 2026 Gavin
//
// This file is part of the FicshScript compiler and toolchain and is
// licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
// A copy of the License is in the LICENSE.md file at the root of this
// repository.
//
// This file is a Runtime Component under Section 5.2 of the License.

// =============================================================================
// std/net.fs — Cross-Platform TCP/UDP Sockets (Linux Syscalls / Winsock2)
// =============================================================================

import std.os

const AF_INET     = 2
const SOCK_STREAM = 1
const SOCK_DGRAM  = 2
const SOL_SOCKET  = 1
const SO_REUSEADDR = 2

@packed
struct SockAddrIn {
    sin_family: u16,
    sin_port: u16,
    sin_addr: u32,
    sin_zero: [8]u8,
}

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
    addr.sin_family = AF_INET as u16
    addr.sin_port   = net_htons(port)
    addr.sin_addr   = ip
    return addr
}

fn net_init() {
    comptime if os == "windows" {
        var wsa: [512]u8
        WSAStartup(0x0202 as u16, &wsa[0])
    }
}

fn net_tcp_socket() -> i64 {
    comptime if os == "windows" {
        return socket(AF_INET as i32, SOCK_STREAM as i32, 0 as i32)
    } else {
        return syscall(41, AF_INET, SOCK_STREAM, 0)
    }
}

fn net_tcp_listen(ip: u32, port: u16, backlog: i64) -> i64 {
    let fd = net_tcp_socket()
    if fd < 0 { return -1 }
    var addr = net_make_addr(ip, port)
    comptime if os == "windows" {
        if bind(fd, &addr, sizeof(SockAddrIn) as i32) != 0 { closesocket(fd); return -1 }
        if listen(fd, backlog as i32) != 0 { closesocket(fd); return -1 }
        return fd
    } else {
        var one: i32 = 1 as i32
        syscall(54, fd, SOL_SOCKET, SO_REUSEADDR, &one, 4)
        if syscall(49, fd, &addr, sizeof(SockAddrIn)) < 0 { syscall(3, fd); return -1 }
        if syscall(50, fd, backlog) < 0 { syscall(3, fd); return -1 }
        return fd
    }
}

fn net_tcp_connect(ip: u32, port: u16) -> i64 {
    let fd = net_tcp_socket()
    if fd < 0 { return -1 }
    var addr = net_make_addr(ip, port)
    comptime if os == "windows" {
        if connect(fd, &addr, sizeof(SockAddrIn) as i32) != 0 { closesocket(fd); return -1 }
        return fd
    } else {
        if syscall(42, fd, &addr, sizeof(SockAddrIn)) < 0 { syscall(3, fd); return -1 }
        return fd
    }
}

fn net_tcp_accept(listen_fd: i64) -> i64 {
    comptime if os == "windows" {
        return accept(listen_fd, null as *SockAddrIn, null as *i32)
    } else {
        return syscall(43, listen_fd, null, null)
    }
}

fn net_send(fd: i64, buf: *const u8, len: i64) -> i64 {
    comptime if os == "windows" {
        return send(fd, buf, len as i32, 0 as i32) as i64
    } else {
        return syscall(44, fd, buf, len, 0, null, 0)
    }
}

fn net_recv(fd: i64, buf: *u8, len: i64) -> i64 {
    comptime if os == "windows" {
        return recv(fd, buf, len as i32, 0 as i32) as i64
    } else {
        return syscall(45, fd, buf, len, 0, null, null)
    }
}

fn net_close(fd: i64) {
    comptime if os == "windows" {
        closesocket(fd)
    } else {
        syscall(3, fd)
    }
}
