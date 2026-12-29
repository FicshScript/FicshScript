#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Measure user-space hardware retired instructions for a command via Linux perf_event_open.

Zero external tool or C compiler dependencies. Falls back gracefully (prints
INSTS=-1) on non-Linux hosts or VMs where perf_event_open is unavailable.

Usage:
  python3 tests/tools/count_insts.py [--runs N] -- cmd [args...]

Prints one summary line on stdout:
  INSTS=<min_insts_or_-1> WALL_MS=<min_wall_ms:.2f> RC=<last_rc>
and exits with the command's return code.
"""

import argparse
import ctypes
import os
import platform
import struct
import sys
import time


PERF_TYPE_HARDWARE = 0
PERF_COUNT_HW_INSTRUCTIONS = 1
PERF_FORMAT_TOTAL_TIME_ENABLED = 1 << 0
PERF_FORMAT_TOTAL_TIME_RUNNING = 1 << 1

# SYS_perf_event_open syscall numbers on Linux
SYS_PERF_EVENT_OPEN = {
    "x86_64": 298,
    "amd64": 298,
    "aarch64": 241,
    "arm64": 241,
}


def open_inst_counter(pid: int) -> int:
    if sys.platform != "linux":
        return -1
    nr = SYS_PERF_EVENT_OPEN.get(platform.machine().lower())
    if nr is None:
        return -1
    try:
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
    except OSError:
        return -1

    # struct perf_event_attr (136 bytes covers Linux >= 6.x; kernel accepts any
    # >= 64 byte struct matching its size field).
    # Layout: u32 type, u32 size, u64 config, u64 sample_period, u64 sample_type,
    # u64 read_format, u64 flags, ...
    # Flags bit offsets (little-endian):
    #   bit 0: disabled = 1
    #   bit 1: inherit = 1
    #   bit 5: exclude_kernel = 1
    #   bit 6: exclude_hv = 1
    #   bit 12: enable_on_exec = 1
    attr_size = 136
    flags = (1 << 0) | (1 << 1) | (1 << 5) | (1 << 6) | (1 << 12)
    read_format = PERF_FORMAT_TOTAL_TIME_ENABLED | PERF_FORMAT_TOTAL_TIME_RUNNING
    buf = bytearray(attr_size)
    struct.pack_into(
        "<IIQQQQQ",
        buf,
        0,
        PERF_TYPE_HARDWARE,
        attr_size,
        PERF_COUNT_HW_INSTRUCTIONS,
        0,
        0,
        read_format,
        flags,
    )
    c_buf = (ctypes.c_char * attr_size).from_buffer(buf)
    syscall_fn = libc.syscall
    syscall_fn.restype = ctypes.c_long
    fd = syscall_fn(
        ctypes.c_long(nr),
        ctypes.byref(c_buf),
        ctypes.c_int(pid),
        ctypes.c_int(-1),
        ctypes.c_int(-1),
        ctypes.c_ulong(0),
    )
    return int(fd)


def run_once(cmd, quiet: bool):
    r_fd, w_fd = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(w_fd)
        try:
            os.read(r_fd, 1)
        except OSError:
            os._exit(126)
        os.close(r_fd)
        if quiet:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, 1)
            os.dup2(devnull, 2)
            os.close(devnull)
        try:
            os.execvp(cmd[0], cmd)
        except OSError:
            os._exit(127)

    os.close(r_fd)
    pfd = open_inst_counter(pid)
    t0 = time.monotonic()
    os.write(w_fd, b"x")
    os.close(w_fd)
    _, status = os.waitpid(pid, 0)
    wall_ms = (time.monotonic() - t0) * 1000.0
    if os.WIFEXITED(status):
        rc = os.WEXITSTATUS(status)
    elif os.WIFSIGNALED(status):
        rc = 128 + os.WTERMSIG(status)
    else:
        rc = 1

    insts = -1
    if pfd >= 0:
        try:
            raw = os.read(pfd, 24)
            if len(raw) == 24:
                val, ena, run = struct.unpack("<QQQ", raw)
                if run > 0:
                    insts = int(round(val * (ena / run)))
                else:
                    insts = int(val)
        except OSError:
            insts = -1
        finally:
            os.close(pfd)
    return rc, insts, wall_ms


def main() -> int:
    ap = argparse.ArgumentParser(description="Count user-space retired instructions via perf_event_open")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--quiet", action="store_true", help="Redirect child stdout/stderr to /dev/null")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    args = ap.parse_args()
    cmd = args.cmd
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        ap.error("missing command after --")

    best_insts = None
    best_ms = None
    last_rc = 0
    for _ in range(max(1, args.runs)):
        rc, insts, wall_ms = run_once(cmd, args.quiet)
        last_rc = rc
        if rc != 0:
            break
        if insts > 0 and (best_insts is None or insts < best_insts):
            best_insts = insts
        if best_ms is None or wall_ms < best_ms:
            best_ms = wall_ms

    out_insts = best_insts if best_insts is not None else -1
    out_ms = best_ms if best_ms is not None else 0.0
    print(f"INSTS={out_insts} WALL_MS={out_ms:.2f} RC={last_rc}")
    return last_rc


if __name__ == "__main__":
    sys.exit(main())
