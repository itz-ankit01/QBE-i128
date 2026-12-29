#!/bin/sh
# Oracle. Applies the reference 128-bit-integer implementation to the QBE
# checkout in /app/qbe, then builds it exactly as the verifier will. Harbor
# runs this as the `oracle` agent; when the reference is complete a correct
# build drives tests/test_outputs.py to reward 1.0.
#
# solution/ is mounted at /solution at oracle time.
set -eu

python3 /solution/solve.py --qbe /app/qbe

make -C /app/qbe clean
make -C /app/qbe
test -x /app/qbe/obj/qbe
