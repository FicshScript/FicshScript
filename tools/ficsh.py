#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Queries, checked rename, safe repairs and cached single-output compilation for ficshc."""
import argparse
import bisect
import difflib
import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def fingerprint(path):
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"cannot cache non-file {path}")
    return digest(path)


def publish(path, data, mode):
    """Replace a single file atomically, keeping other readers on the old version."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            if isinstance(data, Path):
                with data.open("rb") as src:
                    shutil.copyfileobj(src, f)
            else:
                f.write(data)
            f.close()
            tmp.chmod(mode)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def valid(inputs):
    return bool(inputs) and all(fingerprint(p) == h for p, h in inputs.items())


def compile_unit(args, work, overlays=()):
    # Cache successful checks, semantic streams and executables independently.
    # Probe failures matter too. A new file earlier in the search path wins.
    build = args.command == "build"
    flags = [] if build else ["--check" if args.command == "check" else "--semantic-index"]
    if build:
        flags += ["-o", str(args.output)]
    cmd = [str(args.compiler), *args.flags, *flags, args.root]
    cache = args.cache_dir if not overlays else None
    result = args.output if build else work / "index"
    if cache:
        compiler_hash = digest(args.compiler)
        key = hashlib.sha256(json.dumps([1, os.getcwd(), compiler_hash, cmd]).encode()).hexdigest()
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        meta = cache / (key + ".json")
        blob = cache / (key + ".data")
        try:
            m = json.loads(meta.read_bytes())
            if m["key"] == key and valid(m["inputs"]) and digest(blob) == m["digest"]:
                if build and (not result.is_file() or digest(result) != m["digest"]
                              or not os.access(result, os.X_OK)):
                    publish(result, blob, m["mode"] & 0o777)
                sys.stderr.buffer.write(bytes.fromhex(m["stderr"]))
                print("ficsh: cache hit", file=sys.stderr)
                return blob, m["inputs"]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        cmd.insert(1, "--trace-inputs")
        if args.tokens:
            cmd[1:1] = ["--token-cache", str(cache / compiler_hash)]
    cmd[1:1] = overlays
    started = time.time_ns()
    inputs = {}
    cacheable = bool(cache)
    # Keep large indexes off the Python heap.
    with tempfile.TemporaryFile() as stdout:
        proc = subprocess.run(cmd, stdout=stdout, stderr=subprocess.PIPE)
        sys.stderr.buffer.write(proc.stderr)
        if proc.returncode:
            raise SystemExit(proc.returncode)
        stdout.seek(0)
        with (work / "index").open("wb") as index:
            if not cache:
                shutil.copyfileobj(stdout, index)
            else:
                for line in stdout:
                    if not line.startswith(b'{"input":'):
                        index.write(line)
                        continue
                    probe = json.loads(line)
                    path = probe["input"]
                    try:
                        h = fingerprint(path)
                        if bool(probe["opened"]) != (h is not None):
                            cacheable = False
                        if h is not None and os.stat(path).st_ctime_ns >= started:
                            cacheable = False
                        inputs[path] = h
                    except (OSError, ValueError):
                        cacheable = False
    if cacheable and inputs:
        m = dict(key=key, digest=digest(result), inputs=inputs,
                 mode=stat.S_IMODE(result.stat().st_mode), stderr=proc.stderr.hex())
        publish(blob, result, 0o600)
        publish(meta, json.dumps(m).encode(), 0o600)
        print("ficsh: cache miss", file=sys.stderr)
    return result, inputs


def records(index, *, line_number=None, target=None):
    # Filter by numeric location before decoding large project indexes.
    # The caller still compares the full position, including the file.
    needle = b""
    if line_number is not None:
        needle = f',"line":{line_number},'.encode()
    if target:
        needle = f',"defLine":{target[1]},"defCol":{target[2]}'.encode()
    with index.open("rb") as f:
        for line in f:
            if needle in line:
                yield json.loads(line)


def at(r):
    return r["file"], r["line"], r["col"]


def definition(r):
    return r["defFile"], r["defLine"], r["defCol"]


def emit(rows):
    for row in sorted({json.dumps(r, sort_keys=True) for r in rows}):
        print(row)


def completion(index, point):
    ends = {}
    names = {}
    for r in records(index):
        if r["file"] != point[0]:
            continue
        if r["kind"] == "scope end":
            ends[definition(r)] = at(r)
        elif at(r) == definition(r) and r["kind"] != "field":
            names[at(r)] = r
    visible = {}
    for p, r in sorted(names.items()):
        if r["kind"] in ("local", "parameter"):
            if p <= point <= ends.get(p, p):
                visible[r["name"]] = r
        else:
            visible.setdefault(r["name"], r)
    emit(visible.values())


def show(edits):
    for path, (before, after, _) in edits.items():
        sys.stdout.writelines(difflib.unified_diff(before.decode().splitlines(True),
                                                   after.decode().splitlines(True), str(path), str(path)))


def store(edits):
    done = []
    try:
        for path, (before, after, mode) in edits.items():
            if path.read_bytes() != before:
                raise ValueError(f"{path} changed in the meantime")
            publish(path, after, mode)
            done.append(path)
    except BaseException:
        for path in reversed(done):
            before, _, mode = edits[path]
            publish(path, before, mode)
        raise


def rename(args, index, target, refs, work, inputs):
    old = refs[0]["name"]
    new = args.name
    if not new or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", new) or new == old:
        raise ValueError("supply a different identifier with --name")
    if refs[0]["kind"] not in {"local", "parameter", "fn", "field", "const", "global var",
                               "generic fn", "struct", "generic struct", "type alias", "enum", "union"}:
        raise ValueError("unsupported declaration")
    if not any(at(r) == target for r in refs):
        raise ValueError("missing declaration in index")
    if old == "main" and refs[0]["kind"] == "fn":
        raise ValueError("cannot rename the entry point")
    changes = {}
    for file, line, col in sorted(set(map(at, refs))):
        changes.setdefault(file, {}).setdefault(line, []).append(col)
    edits = {}
    overlays = []
    for file, positions in changes.items():
        path = Path(file)
        if path.is_symlink() or path.stat().st_nlink != 1:
            raise ValueError(f"refusing to replace linked file {path}")
        before = path.read_bytes()
        lines = before.split(b"\n")
        for line, cols in positions.items():
            for col in reversed(cols):
                text = lines[line - 1]
                start = col - 1
                if text[start:start + len(old)] != old.encode():
                    raise ValueError("stale or unsupported source location")
                lines[line - 1] = text[:start] + new.encode() + text[start + len(old):]
        after = b"\n".join(lines)
        scratch = work / f"overlay-{len(edits)}"
        scratch.write_bytes(after)
        overlays.extend(["--overlay", file, str(scratch)])
        edits[path] = before, after, stat.S_IMODE(path.stat().st_mode)

    def remap(p):
        file, line, col = p
        count = bisect.bisect_left(changes.get(file, {}).get(line, []), col)
        return file, line, col + count * (len(new) - len(old))

    # Re-resolve every observation including unedited names. A rename that
    # still compiles can silently capture an unrelated reference.
    checked, _ = compile_unit(args, work / "check", overlays)
    for a, b in itertools.zip_longest(records(index), records(checked)):
        if (not a or not b or remap(at(a)) != at(b) or remap(definition(a)) != definition(b)
                or a["kind"] != b["kind"] or (new if definition(a) == target else a["name"]) != b["name"]):
            raise ValueError("rename would change other bindings or leave unresolved uses")
    show(edits)
    if args.apply:
        if inputs and not valid(inputs):
            raise ValueError("inputs changed since indexing")
        store(edits)


NEW_KEYWORDS = "try", "errdefer"    # Words that were ordinary names in earlier releases.
TOKEN = re.compile(rb'''//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[A-Za-z_][A-Za-z_0-9]*|\d[A-Za-z_0-9.]*|\s+|.''', re.S)


def tokens(text):
    """(offset, token) for everything but spaces and comments."""
    for m in TOKEN.finditer(text):
        t = m[0]
        if not t.isspace() and not t.startswith((b"//", b"/*")):
            yield m.start(), t


def linked_name(toks, i):
    """Is the declaration whose `fn` follows token `i` an `extern` or `@export` function?"""
    if i >= 0 and toks[i][1].startswith(b'"'):
        return True
    while i >= 0 and toks[i][1] not in (b"}", b";"):
        if toks[i][1] == b"export":
            return True
        i -= 1
    return False


def rename_keyword(word, files):
    """Give every `word` in the project a name that is still free."""
    old = word.encode()
    found = {}
    names = set()
    for path, text in files.items():
        toks = list(tokens(text))
        names.update(t for _, t in toks)
        for i, (pos, t) in enumerate(toks):
            if t != old:
                continue
            after = toks[i + 1] if i + 1 < len(toks) else (len(text), b"")
            before = toks[i - 1][1] if i else b""
            line = text.count(b"\n", 0, pos) + 1
            same_line = b"\n" not in text[pos:after[0]]
            # A name is never followed by another word or by '{' unless a condition or type ends there.
            if before != b"." and same_line and (re.match(rb"[A-Za-z_]", after[1]) and after[1] not in (b"as", b"in", b"by", b"rev", b"else")
                                                 or after[1] == b"{"):
                raise ValueError(f"{path}:{line}: '{word}' may be the keyword here; rename the others by hand")
            if before == b"fn" and linked_name(toks, i - 2):
                raise ValueError(f"{path}:{line}: other libraries know this function as '{word}'; rename it by hand")
            found.setdefault(path, []).append(pos)
    new = old + b"_"
    while new in names:
        new += b"_"
    for path, places in found.items():
        text = files[path]
        for pos in reversed(places):
            text = text[:pos] + new + text[pos + len(old):]
        files[path] = text
    return sum(map(len, found.values()))


def apply_fixes(errors, files):
    """Apply the edits the compiler suggests. An edit that overlaps an earlier one waits for the next round."""
    edits = {}
    for d in errors:
        fix = d.get("fix")
        if fix and d["file"] in files:
            place = (fix["line"], fix["col"]), (fix["endLine"], fix["endCol"])
            edits.setdefault(d["file"], set()).add((place, fix["text"].encode()))
    count = 0
    for path, wanted in edits.items():
        text = files[path]
        starts = [0] + [m.end() for m in re.finditer(b"\n", text)] + [len(text)]
        spans = sorted((starts[a[0] - 1] + a[1] - 1, starts[b[0] - 1] + b[1] - 1, new) for (a, b), new in wanted)
        out = []
        done = 0
        last = None
        for start, end, new in spans:
            if start < done or last and start == last[0] and (end > start or last[1] > last[0]):
                continue
            out += [text[done:start], new]
            done = end
            last = start, end
            count += 1
        files[path] = b"".join(out) + text[done:]
    return count


def in_std(path):
    folder = Path(path).resolve().parent
    return folder.name == "std" and (folder / "mem.fsc").exists()


def fix(args, work):
    original = {}
    files = {}
    total = 0
    seen = set()
    while True:
        overlays = []
        for i, (path, text) in enumerate(files.items()):
            if text != original[path]:
                scratch = work / f"overlay-{i}"
                scratch.write_bytes(text)
                overlays += ["--overlay", path, str(scratch)]
        cmd = [str(args.compiler), *overlays, "--trace-inputs", *args.flags, "--check", "--diagnostics=json", "--max-errors=0", args.root]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        errors = []
        for line in proc.stdout.splitlines():
            r = json.loads(line)
            if "input" in r:
                path = r["input"]
                if r["opened"] and path.endswith((".fsc", ".fs")) and path not in files and not in_std(path):
                    original[path] = files[path] = Path(path).read_bytes()
            elif r["severity"] == "error":
                errors.append(r)
        if proc.returncode not in (0, 1) or proc.returncode and not errors:
            sys.stderr.buffer.write(proc.stderr)
            raise ValueError(f"the compiler stopped with status {proc.returncode}")
        state = hashlib.sha256(repr(sorted(files.items())).encode()).digest()
        if state in seen:
            break
        seen.add(state)
        count = 0
        for word in sorted({d["near"] for d in errors if d["code"] == "reserved_word" and d["near"] in NEW_KEYWORDS}):
            try:
                count += rename_keyword(word, files)
            except ValueError as error:
                print(f"ficsh: {error}", file=sys.stderr)
        # Positions are only right for the text the compiler saw.
        count = count or apply_fixes(errors, files)
        if not count:
            break
        total += count
    edits = {}
    for path, text in files.items():
        if text != original[path]:
            p = Path(path)
            if p.is_symlink() or p.stat().st_nlink != 1:
                raise ValueError(f"refusing to replace linked file {p}")
            edits[p] = original[path], text, stat.S_IMODE(p.stat().st_mode)
    show(edits)
    if args.apply:
        store(edits)
    sys.stdout.flush()
    for d in errors:
        where = f"{d['file']}:{d['line']}:{d['col']}" if d.get("file") else args.root
        near = f" (near '{d['near']}')" if d.get("near") else ""
        print(f"{where}: {d['message']}{near}", file=sys.stderr)
        for part in ("note", "help"):
            if d.get(part):
                print(f"  {part}: {d[part]}", file=sys.stderr)
    if edits:
        done = f"{total} edit{'s' * (total != 1)} " + ("made" if args.apply else "found; write them with --apply")
    else:
        done = "nothing to edit"
    after = " after them" if errors and edits else ""
    print(f"ficsh: {done}. {len(errors) or 'No'} error{'s' * (len(errors) != 1)} left{after}.", file=sys.stderr)
    return 1 if errors else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog="Pass compiler options after --")
    parser.add_argument("command", choices="index definition references hover callers completion rename fix check build".split())
    parser.add_argument("root")
    parser.add_argument("position", nargs="?", help="[FILE:]LINE:BYTE_COLUMN, one-based")
    parser.add_argument("--name")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--compiler", type=Path, default=Path(__file__).resolve().parents[1] / "build/ficshc")
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--tokens", action="store_true")
    parser.add_argument("-o", dest="output", type=Path)
    argv = sys.argv[1:]
    split = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:split])
    args.compiler = args.compiler.resolve(strict=True)
    args.flags = argv[split + 1:]
    flags = iter(args.flags)
    for flag in flags:
        if flag == "-I" and next(flags, None):
            continue
        if not re.fullmatch(r"-O[0123sz]|-g[12]?|--shared|--(?:cpu|memory|target|gpu|sanitize|threading)=.+", flag):
            parser.error(f"unsupported single-output compiler option {flag}")
    if args.command == "build" and not args.output:
        parser.error("build requires -o PATH")
    if args.command == "build" and args.output.resolve() in (args.compiler, Path(args.root).resolve()):
        parser.error("choose an output separate from the source and compiler")
    if args.apply and args.command not in ("rename", "fix"):
        parser.error("--apply is only valid for rename and fix")
    if args.tokens and not args.cache_dir:
        parser.error("--tokens requires --cache-dir")
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        if args.command == "fix":
            return fix(args, work)
        index, inputs = compile_unit(args, work)
        if args.command in ("check", "build"):
            return
        if args.command == "index":
            with index.open("rb") as stream:
                shutil.copyfileobj(stream, sys.stdout.buffer)
            return
        parts = (args.position or "").rsplit(":", 2)
        if len(parts) < 2:
            parser.error("expected [FILE:]LINE:COLUMN")
        file = parts[0] if len(parts) == 3 else args.root
        line, col = map(int, parts[-2:])
        point = file, line, col
        if args.command == "completion":
            return completion(index, point)
        selected = [r for r in records(index, line_number=line) if r["kind"] != "scope end" and at(r)[:2] == point[:2]
                    and r["col"] <= col < r["col"] + len(r["name"])]
        targets = set(map(definition, selected))
        if len(targets) != 1:
            raise ValueError("no unique binding at this location")
        target = targets.pop()
        refs = [r for r in records(index, target=target)
                if definition(r) == target and r["kind"] != "scope end"]
        if args.command == "hover":
            types = {r["type"] for r in refs if at(r) == target and "type" in r}
            if len(types) == 1:
                for r in selected:
                    r.setdefault("type", next(iter(types)))
            return emit(selected)
        if args.command == "rename":
            (work / "check").mkdir()
            return rename(args, index, target, refs, work, inputs)
        if args.command == "definition":
            refs = [r for r in refs if at(r) == target]
        if args.command == "callers":
            refs = [r for r in refs if r.get("call") and r["kind"].endswith("fn")]
        emit(refs)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError) as error:
        sys.exit(f"ficsh: {error}")
