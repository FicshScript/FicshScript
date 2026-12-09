#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Emit a program whose compiler tables are close to a growth threshold when the template check starts.

usage: gen_growth.py <fn|struct|type> <n>

The frontend's hash tables double when they are half full. A template check that adds entries while a table sits just
below that line makes the table grow during the check, and the rollback then cannot undo the table slot by slot: it
has to rebuild it at its old size. run_archetype.sh sweeps n across each threshold so that this path runs.
  fn      n instances of one function template, each at a distinct array type: generic-instance and function tables
  struct  n plain structs: the struct table
  type    n distinct array types in one function: the type table
The unused template `probe[T]` is what the check lowers: it adds an instance of `Box[T]`, a function instance, a
pointer, a slice and an array type.
"""
import sys

kind, n = sys.argv[1], int(sys.argv[2])
out = ["struct Box[T] { v: T }",
       "fn idf[T](x: T) -> T { return x }",
       "fn probe[T](x: T) -> T {",
       "    var b: Box[T]",
       "    var p: *Box[T] = &b",
       "    var a: [3]T",
       "    let q = idf(x)",
       "    return q",
       "}"]
if kind == "fn":
    out.append("fn main() -> i64 {")
    for k in range(1, n + 1):
        out.append(f"    var v{k}: [{k}]u8")
        out.append(f"    idf(v{k})")
    out.append("    return 0\n}")
elif kind == "struct":
    for k in range(n):
        out.append(f"struct S{k} {{ a: i64 }}")
    out.append("fn main() -> i64 { return 0 }")
elif kind == "type":
    out.append("fn main() -> i64 {")
    for k in range(1, n + 1):
        out.append(f"    var v{k}: [{k}]u8")
    out.append("    return 0\n}")
else:
    sys.exit("unknown kind " + kind)
print("\n".join(out))
