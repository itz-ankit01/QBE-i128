# The task's ABI contract is System V AMD64 __int128 and QBE emits amd64_sysv
# assembly, so the image is pinned to amd64. On an arm64 build/trial host this
# runs under emulation; correctness (not timing) is what is graded, so that is
# acceptable.
FROM --platform=linux/amd64 ubuntu:24.04

WORKDIR /app

# Toolchain the agent needs to build QBE and to assemble + link the assembly it
# emits, plus python3 (the reference oracle's solve.py) and curl/ca-certificates
# (the verifier's test.sh bootstraps its pytest runner with uv, which is fetched
# over the network at grade time). No pinned apt versions: Ubuntu repositories
# rotate and version pins break the build over time (deterministic_reproducible).
RUN apt-get update && apt-get install -y \
        build-essential \
        binutils \
        make \
        git \
        python3 \
        curl \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# The QBE source the agent must extend, vendored at pinned commit d62b154 for
# reproducibility. tests/ and solution/ are deliberately NOT copied in; Harbor
# mounts them only at grading time so the agent cannot read the corpus or the
# reference solution.
COPY qbe /app/qbe

# Fail the image build early if the baseline compiler does not build cleanly,
# then leave a clean tree for the agent.
RUN make -C /app/qbe && test -x /app/qbe/obj/qbe && make -C /app/qbe clean
