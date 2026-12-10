#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Generate or verify compiler/spirv/spv_asm.fsc spv_asm_op_info against spv_defs.fsc."""

import argparse
import json
import os
import re
import sys

GRAMMAR_PATH = "/usr/include/spirv/unified1/spirv.core.grammar.json"
KIND = {
    "IdResultType": "T",
    "IdResult": "R",
    "IdRef": "I",
    "IdScope": "I",
    "IdMemorySemantics": "I",
    "LiteralInteger": "L",
    "LiteralContextDependentNumber": "L",
    "LiteralExtInstInteger": "L",
    "LiteralSpecConstantOpInteger": "L",
    "LiteralString": "S",
    "Capability": "C",
    "StorageClass": "K",
    "Decoration": "D",
    "ExecutionModel": "E",
    "ExecutionMode": "M",
    "AddressingModel": "A",
    "MemoryModel": "Y",
    "FunctionControl": "X",
    "LoopControl": "X",
    "SelectionControl": "X",
    "MemoryAccess": "X",
    "GroupOperation": "G",
    "PairLiteralIntegerIdRef": "P",
    "PairIdRefIdRef": "I",
    "PairIdRefLiteralInteger": "I",
    "CooperativeMatrixOperands": "X",
    "PackedVectorFormat": "L",
    "CooperativeMatrixReduce": "X",
}


def load_defs_ops(defs_path: str) -> dict[int, str]:
    text = open(defs_path, encoding="utf-8").read()
    ops: dict[int, str] = {}
    for name, val in re.findall(r"^const (SPV_OP_\w+)\s*=\s*(\w+)", text, re.M):
        ops[int(val, 0)] = name
    return ops


def load_asm_table(asm_path: str) -> dict[int, str]:
    text = open(asm_path, encoding="utf-8").read()
    m = re.search(r"fn spv_asm_op_info\(op: i64\) -> \*const u8 \{(.*?)\n\}", text, re.S)
    if not m:
        raise RuntimeError(f"cannot find spv_asm_op_info in {asm_path}")
    table: dict[int, str] = {}
    for op_s, val in re.findall(r"^\s*(\d+)\s*=>\s*\{\s*return\s+\"([^\"]+)\"\s*\}", m.group(1), re.M):
        op = int(op_s, 0)
        opname = val.split(" ", 1)[0]
        table[op] = opname
    return table


def generate_table(defs_path: str, grammar_path: str) -> str:
    ops = sorted(load_defs_ops(defs_path).keys())
    g = json.load(open(grammar_path, encoding="utf-8"))
    by_op = {}
    for ins in g["instructions"]:
        by_op.setdefault(ins["opcode"], ins)
    out = ["fn spv_asm_op_info(op: i64) -> *const u8 {", "    match op {"]
    for o in ops:
        ins = by_op.get(o)
        if ins is None:
            print(f"no grammar for {o}", file=sys.stderr)
            continue
        pat = ""
        for opnd in ins.get("operands", []):
            k = KIND.get(opnd["kind"])
            if k is None:
                print(f"unknown kind {opnd['kind']} {ins['opname']}", file=sys.stderr)
                k = "L"
            q = opnd.get("quantifier", "")
            pat += k + ("*" if q == "*" else "")
            if k == "X":
                pat += "W*"
                break
        out.append(f'        {o} => {{ return "{ins["opname"]} {pat}" }}')
    out += ["        _ => { }", "    }", '    return ""', "}"]
    return "\n".join(out)


def check_tables(defs_path: str, asm_path: str, grammar_path: str) -> int:
    defs_ops = load_defs_ops(defs_path)
    asm_ops = load_asm_table(asm_path)
    missing = [f"{op} ({name})" for op, name in sorted(defs_ops.items()) if op not in asm_ops]
    if missing:
        print(f"FAIL: spv_asm_op_info missing {len(missing)} SPV_OP_* entries: {', '.join(missing[:10])}", file=sys.stderr)
        return 1
    if os.path.isfile(grammar_path):
        g = json.load(open(grammar_path, encoding="utf-8"))
        by_op = {}
        for ins in g["instructions"]:
            by_op.setdefault(ins["opcode"], ins["opname"])
        mismatches = []
        for op, asm_name in sorted(asm_ops.items()):
            gram_name = by_op.get(op)
            if gram_name is None:
                mismatches.append(f"{op}: {asm_name} not in grammar")
            elif gram_name != asm_name:
                mismatches.append(f"{op}: spv_asm has {asm_name}, grammar has {gram_name}")
        if mismatches:
            print(f"FAIL: spv_asm_op_info grammar mismatch: {'; '.join(mismatches[:10])}", file=sys.stderr)
            return 1
        print(f"gen_spv_asm_tab check OK ({len(defs_ops)} SPV_OP_* constants covered; {len(asm_ops)} grammar names verified)")
    else:
        print(f"gen_spv_asm_tab check OK ({len(defs_ops)} SPV_OP_* constants covered; grammar JSON absent, skipped name check)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--defs", default="compiler/spirv/spv_defs.fsc")
    ap.add_argument("--asm", default="compiler/spirv/spv_asm.fsc")
    ap.add_argument("--grammar", default=GRAMMAR_PATH)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    if args.check:
        return check_tables(args.defs, args.asm, args.grammar)
    print(generate_table(args.defs, args.grammar))
    return 0


if __name__ == "__main__":
    sys.exit(main())
