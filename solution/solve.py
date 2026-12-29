#!/usr/bin/env python3
"""
Reference implementation ("oracle") for the qbe-i128 task.

It adds a genuine first-class 128-bit two's-complement integer type `o` to QBE
and makes the amd64 backend emit code that is ABI-compatible with C `__int128`.

Strategy: LEGALIZATION. QBE's `struct Ins { uint cls:2; }` cannot hold a fifth
type class, so `o` is never a real machine class. The parser instead marks each
`o` temporary (Tmp.iso) and emits dedicated 128-bit opcodes; a new pass,
legalize() — scheduled first in func(), before ssa()/abi()/isel()/rega()/emit()
— rewrites every `o` value into a low/high pair of ordinary 64-bit (Kl)
temporaries and expands each 128-bit operation into standard multi-precision
64-bit sequences (add/adc via carry compares, the three-multiply truncated
128x128, branch-free cross-boundary shifts, lexicographic comparisons, sign/zero
extensions, 16-byte split load/store). Parameters, arguments and returns of type
`o` are routed through QBE's existing System V __int128 aggregate ABI (a 16-byte,
16-aligned two-INTEGER-eightbyte object), which already implements register
pairing, all-or-nothing stack passing and rax:rdx returns.

The complete, working source lives beside this file under ./qbe. This script
applies the changed files onto the QBE checkout the task ships to the agent.
"""
import argparse
import os
import shutil
import sys

# Files that differ from the vendored seed. legalize.c is new; the rest are
# edited in place. Copying exactly these onto the seed reproduces the reference.
CHANGED = [
    "all.h",
    "ops.h",
    "parse.c",
    "main.c",
    "Makefile",
    "legalize.c",
]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--qbe", required=True, help="path to the QBE checkout to patch")
    args = ap.parse_args()

    if not os.path.isdir(args.qbe):
        sys.exit(f"error: {args.qbe} is not a directory")

    src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "qbe")
    if not os.path.isdir(src):
        sys.exit(f"error: reference source {src} is missing")

    for name in CHANGED:
        s = os.path.join(src, name)
        d = os.path.join(args.qbe, name)
        if not os.path.isfile(s):
            sys.exit(f"error: reference file {s} is missing")
        shutil.copyfile(s, d)
        print(f"applied {name}")

    print(f"i128 reference applied to {args.qbe}")


if __name__ == "__main__":
    main()
