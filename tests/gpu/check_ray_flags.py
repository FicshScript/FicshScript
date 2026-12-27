# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.
"""check_ray_flags.py module.spv flags...: the ray flags of each OpRayQueryInitializeKHR, in order."""
import struct
import sys

data = open(sys.argv[1], "rb").read()
words = struct.unpack("<%dI" % (len(data) // 4), data)
constants, flags, pos = {}, [], 5
while pos < len(words):
    count, op = words[pos] >> 16, words[pos] & 0xFFFF
    if op == 43:  # OpConstant
        constants[words[pos + 2]] = words[pos + 3]
    if op == 4473:  # OpRayQueryInitializeKHR
        flags.append(constants[words[pos + 3]])
    pos += count
want = [int(a) for a in sys.argv[2:]]
if flags != want:
    sys.exit(f"{sys.argv[1]}: ray flags {flags}, expected {want}")
