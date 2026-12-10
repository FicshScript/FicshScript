#!/usr/bin/env python3
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

"""Detect which GPU backends and which offline GPU test tools this machine has.

One implementation for the shell scripts (`eval "$(python3 tests/gpu/gpu_env.py --ficshc F --shell)"`,
see tests/gpu/gpu_env.sh) and for tests/runner.py (`import gpu_env; gpu_env.detect(ficshc)`).

Live backends are probed by compiling and running tests/gpu/gpu_probe.fsc, which calls gpu_init with
FICSH_GPU_BACKEND set, so the answer is exactly what a user program would get. A probe takes ~20 ms.
Tools are probed by capability, not by name: the scripts need `spirv-val --target-env vulkan1.4`
(SPIRV-Tools 2025.1 or newer; checked through `spirv-val --version`) and an LLVM whose AMDGPU backend knows gfx950 and gfx11-generic (LLVM 20+).
"""

import argparse
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BACKENDS = ("amd", "nvidia", "vulkan", "lavapipe")


def _run(cmd, env=None, inp=None, timeout=30):
    try:
        p = subprocess.run(cmd, input=inp, capture_output=True, text=True, env=env, timeout=timeout)
        return p.returncode, p.stdout + p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)


def _is_chardev(path):
    try:
        return stat.S_ISCHR(os.stat(path).st_mode)
    except OSError:
        return False


def find_llvm(name):
    """First existing llvm tool: $FICSH_LLVM_BIN, ROCm's copy, then PATH (the order the scripts always used)."""
    for d in (os.environ.get("FICSH_LLVM_BIN"), "/opt/rocm/llvm/bin"):
        if d and os.access(os.path.join(d, name), os.X_OK):
            return os.path.join(d, name)
    return shutil.which(name)


def probe_tools():
    t = {"spirv": False, "llvm": False, "readelf": False}
    why = {}
    sv, sd = shutil.which("spirv-val"), shutil.which("spirv-dis")
    if not (sv and sd):
        why["spirv"] = "spirv-val/spirv-dis not found (install SPIRV-Tools 2025.1 or newer)"
    else:
        rc, out = _run([sv, "--version"])
        if "Vulkan 1.4" in out:
            t["spirv"] = True
        else:
            why["spirv"] = "spirv-val has no vulkan1.4 target env (needs SPIRV-Tools 2025.1 or newer)"
    mc, od, re_ = find_llvm("llvm-mc"), find_llvm("llvm-objdump"), find_llvm("llvm-readelf")
    t["readelf"] = bool(re_)
    if not re_:
        why["readelf"] = "llvm-readelf not found (install LLVM)"
    if not (mc and od and re_):
        why["llvm"] = "llvm-mc/llvm-objdump/llvm-readelf not found (install LLVM 20 or newer)"
    else:
        rc, _ = _run([mc, "-triple=amdgcn-amd-amdhsa", "-mcpu=gfx950", "-show-encoding"], inp="s_nop 0\n")
        rc2, _ = _run([mc, "-triple=amdgcn-amd-amdhsa", "-mcpu=gfx11-generic", "-show-encoding"], inp="s_nop 0\n")
        if rc != 0 or rc2 != 0:
            why["llvm"] = "LLVM too old for the AMDGPU gfx950 / gfx11-generic targets (needs LLVM 20 or newer)"
        else:
            t["llvm"] = True
    return t, why, {"LLVM_MC": mc or "", "LLVM_OBJDUMP": od or "", "LLVM_READELF": re_ or ""}


# gfx_target_version values (major*10000 + minor*100 + stepping) the native AMD runtime accepts.
AMD_SUPPORTED_GFX_VERSIONS = {
    90008, 90010, 90402, 90500,
    100100, 100101, 100102, 100103,
    100300, 100301, 100302, 100303, 100304, 100305, 100306,
    110000, 110001, 110002, 110003,
    110500, 110501, 110502, 110503,
    120000, 120001,
}


def amd_expected():
    """True when the machine has a GPU the native AMD runtime must be able to open, and ROCr is installed."""
    import glob
    lib = os.path.exists("/opt/rocm/lib/libhsa-runtime64.so.1") or bool(glob.glob("/usr/lib*/libhsa-runtime64.so.1"))
    if not lib or not _is_chardev("/dev/kfd"):
        return False
    for f in glob.glob("/sys/class/kfd/kfd/topology/nodes/*/properties"):
        try:
            for line in open(f):
                if line.startswith("gfx_target_version") and int(line.split()[1]) in AMD_SUPPORTED_GFX_VERSIONS:
                    return True
        except (OSError, ValueError):
            pass
    return False


def probe_backends(ficshc):
    res = {b: False for b in BACKENDS}
    res["vk_validate"] = False
    res["expect_amd"] = amd_expected()
    why = {}
    if not ficshc or not os.access(ficshc, os.X_OK):
        why["gpu"] = "ficshc not found; live GPU steps disabled"
        return res, why
    with tempfile.TemporaryDirectory(prefix="gpu_probe_") as d:
        exe = os.path.join(d, "gpu_probe")
        rc, out = _run([ficshc, "-O2", os.path.join(HERE, "gpu_probe.fsc"), "-o", exe])
        if rc != 0:
            why["gpu"] = "gpu_probe.fsc failed to compile: " + out[:200]
            return res, why
        base = dict(os.environ)
        base.pop("FICSH_GPU_VK_VALIDATE", None)
        for b in BACKENDS:
            rc, out = _run([exe], env={**base, "FICSH_GPU_BACKEND": b})
            res[b] = (rc == 0 and out.strip() == b)
        # the validation layer is separate from the driver: probe it on whichever Vulkan device exists
        for b in ("vulkan", "lavapipe"):
            if res[b]:
                rc, out = _run([exe], env={**base, "FICSH_GPU_BACKEND": b, "FICSH_GPU_VK_VALIDATE": "1"})
                res["vk_validate"] = (rc == 0)
                break
    # Evidence that hardware exists although gpu_init failed: report it, so a skip is never mistaken for "no GPU".
    if not res["amd"] and _is_chardev("/dev/kfd") and os.access("/dev/kfd", os.R_OK | os.W_OK):
        why["amd"] = "/dev/kfd is accessible but gpu_init(amd) failed (unsupported ISA, missing ROCr, or a runtime bug)"
    if not res["nvidia"] and _is_chardev("/dev/nvidiactl"):
        why["nvidia"] = "/dev/nvidiactl exists but gpu_init(nvidia) failed (missing libcuda.so.1?)"
    return res, why


def detect(ficshc):
    tools, twhy, llvm = probe_tools()
    be, bwhy = probe_backends(ficshc)
    return {"tools": tools, "backends": be, "llvm": llvm, "why": {**twhy, **bwhy}}


def to_shell(d):
    out = []
    for k, v in d["tools"].items():
        out.append(f"GPU_TOOL_{k.upper()}={int(v)}")
    for k, v in d["backends"].items():
        out.append(f"GPU_HAVE_{k.upper()}={int(v)}")
    for k, v in d["llvm"].items():
        out.append(f"export {k}={shlex.quote(v)}" if v else f"{k}=")
    for k, v in d["why"].items():
        out.append(f"GPU_WHY_{k.upper()}={shlex.quote(v)}")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ficshc", default=os.environ.get("FICSHC", ""))
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--shell", action="store_true")
    g.add_argument("--json", action="store_true")
    a = ap.parse_args()
    d = detect(a.ficshc)
    if a.shell:
        print(to_shell(d))
    elif a.json:
        print(json.dumps(d, indent=2))
    else:
        be = ", ".join(b for b in BACKENDS if d["backends"][b]) or "none"
        tl = ", ".join(k for k, v in d["tools"].items() if v) or "none"
        print(f"gpu backends: {be}; vulkan validation layer: {'yes' if d['backends']['vk_validate'] else 'no'}; tools: {tl}")
        for k, v in sorted(d["why"].items()):
            print(f"  note: {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
