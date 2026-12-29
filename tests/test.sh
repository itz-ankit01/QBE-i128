#!/bin/sh
# Verifier bootstrap: install the Python test runner, run the pytest verifier,
# and ALWAYS write /logs/verifier/reward.txt (1 on full pass, 0 otherwise).
#
# gcc / make / binutils are already present in the task image (the verifier
# reuses the agent environment in the default Harbor mode), so only pytest is
# installed here. test_outputs.py itself imports only the Python standard
# library, so no extra `--with` packages are required.
set -u
mkdir -p /logs/verifier

curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null 2>&1 || true
export PATH="$HOME/.local/bin:$PATH"

uvx \
  --with pytest==8.4.1 \
  --with pytest-json-ctrf==0.3.5 \
  pytest --ctrf /logs/verifier/ctrf.json /tests/test_outputs.py -rA
status=$?

if [ "$status" -eq 0 ]; then
  echo 1 > /logs/verifier/reward.txt
else
  echo 0 > /logs/verifier/reward.txt
fi

# Exit 0 regardless: the reward file is the graded artifact, not this exit code.
exit 0
