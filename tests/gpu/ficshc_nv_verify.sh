#!/usr/bin/env bash
# Copyright (c) 2026 Gavin
#
# This file is part of the FicshScript compiler and toolchain and is
# licensed under the FicshScript Public License, Version 1.0 (FSPL-1.0).
# A copy of the License is in the LICENSE.md file at the root of this
# repository.

# The compiler the GPU tests call (installed as FICSHC by gpu_nv_verify_install in tests/gpu/gpu_env.sh, and by
# tests/runner.py for declarative cases): runs FICSHC_REAL with the same arguments, and every compile with an NVIDIA
# target (--gpu=...nvidia:... or nvidia-ptx:...) that does not already ask for --debug-gpu=verify runs with it, so the
# backend's MIR verifier (post-RA interference, uninitialized reads, scoreboards) checks every NVIDIA kernel the suite
# builds. Users do not get the verifier by default. The verifier does not change any emitted byte (test_c3_debug_flags);
# the "[gpu-verify] ... ok" lines it adds are dropped again, everything else (and the exit code) is passed through.
real="${FICSHC_REAL:-}"
if [ -z "$real" ]; then
    echo "ficshc_nv_verify.sh: FICSHC_REAL (the compiler to run) is not set" >&2
    exit 2
fi
if [ "$real" -ef "$0" ]; then
    echo "ficshc_nv_verify.sh: FICSHC_REAL names this wrapper, not a compiler" >&2
    exit 2
fi

nv=0
vf=0
prev=""
for a in "$@"; do
    case "$a" in
        --gpu=*nvidia*) nv=1 ;;
        --debug-gpu=*) case ",${a#--debug-gpu=}," in *,verify,*) vf=1 ;; esac ;;
    esac
    if [ "$prev" = "--gpu" ]; then case "$a" in *nvidia*) nv=1 ;; esac; fi
    prev="$a"
done
if [ "$nv" = 0 ] || [ "$vf" = 1 ]; then
    exec "$real" "$@"
fi

# stdout goes straight through (fd 3); stderr goes through the filter
{
    "$real" --debug-gpu=verify "$@" 2>&1 1>&3 3>&- |
        grep -avE '^\[gpu-verify\] fn .*: (MIR ok \(|GPU IR ok \()' >&2
    rc=${PIPESTATUS[0]}
} 3>&1
exit "$rc"
