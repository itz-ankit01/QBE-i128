"""
Verifier for the qbe-i128 task.

Grades the agent's extended QBE compiler by BEHAVIOUR, never by inspecting its
source:

  1. Clean-rebuild the compiler the agent left in /app/qbe.
  2. For every hidden program under /tests/corpus/, compile it with the agent's
     `qbe -t amd64_sysv`, assemble + link the result with gcc against a C driver
     that exchanges `__int128` values across the call boundary, run it, and
     compare stdout to a pre-computed expected output. Expected outputs are
     produced independently by gcc `__int128` (see gen_corpus.py), so a correct
     verdict does not depend on the reference solution being correct.
  3. Regression: the programs QBE already compiled must still behave identically
     (the new type must not disturb the existing language).

Every corpus program is one the agent never saw, so a stub compiler that only
handles the visible instruction.md examples cannot pass. All difficulty is in
producing a genuinely general 128-bit backend; the verifier is deterministic.
"""
import glob
import os
import subprocess

import pytest

QBE_DIR = "/app/qbe"
QBE_BIN = os.path.join(QBE_DIR, "obj", "qbe")
CORPUS = "/tests/corpus"
TARGET = "amd64_sysv"


def _run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


@pytest.fixture(scope="session")
def qbe():
    """Clean-rebuild the agent's compiler; fail loudly if it does not build.

    Rebuilding from the agent's own source (rather than trusting any binary
    left in the tree) is the first anti-cheat gate: the only way to pass is a
    compiler that is actually correct on inputs it has never seen.
    """
    assert os.path.isdir(QBE_DIR), f"{QBE_DIR} is missing"
    _run(["make", "-C", QBE_DIR, "clean"])
    build = _run(["make", "-C", QBE_DIR])
    assert build.returncode == 0, (
        f"agent's QBE failed to build:\n{build.stdout}\n{build.stderr}"
    )
    assert os.access(QBE_BIN, os.X_OK), f"{QBE_BIN} was not produced by the build"
    return QBE_BIN


def _corpus_cases():
    return sorted(
        d
        for d in glob.glob(os.path.join(CORPUS, "*"))
        if os.path.isfile(os.path.join(d, "prog.ssa"))
    )


def _compile_and_run(qbe_bin, case, tmp):
    """qbe -> .s -> (gcc assemble+link with driver) -> run -> stdout."""
    ssa = os.path.join(case, "prog.ssa")
    driver = os.path.join(case, "driver.c")
    asm = os.path.join(tmp, "prog.s")
    exe = os.path.join(tmp, "prog.exe")

    c = _run([qbe_bin, "-t", TARGET, "-o", asm, ssa])
    assert c.returncode == 0, f"qbe failed to compile {os.path.basename(case)}:\n{c.stderr}"

    link = _run(["gcc", asm, driver, "-o", exe])
    assert link.returncode == 0, (
        f"assemble/link failed for {os.path.basename(case)}:\n{link.stderr}"
    )

    r = _run([exe])
    assert r.returncode == 0, (
        f"program crashed for {os.path.basename(case)} (rc={r.returncode}):\n{r.stderr}"
    )
    return r.stdout.strip()


@pytest.mark.parametrize(
    "case", _corpus_cases(), ids=lambda d: os.path.basename(d)
)
def test_corpus_program(qbe, case, tmp_path):
    """A hidden i128 program compiles with the agent's build and produces the
    gcc-`__int128`-verified expected output.

    Collectively the corpus covers every requirement in instruction.md:
    add/sub/mul, and/or/xor, shl/shr/sar across the 64-bit boundary, the full
    signed/unsigned comparison family, extsw/extuw/extsl/extul, w/l truncation,
    loado/storeo, cross-language `__int128` calls in both directions, and heavy
    register pressure.
    """
    expected = open(os.path.join(case, "expected.txt")).read().strip()
    got = _compile_and_run(qbe, case, str(tmp_path))
    assert got == expected, (
        f"{os.path.basename(case)}: expected {expected!r}, got {got!r}"
    )


def test_existing_language_regression(qbe):
    """Programs QBE compiled before the change must still compile and run
    identically (instruction.md: 'Every program QBE compiles today must still
    compile and behave identically').

    Uses QBE's own test harness, which compiles and diffs every test/*.ssa.
    """
    harness = os.path.join(QBE_DIR, "tools", "test.sh")
    if not os.path.isfile(harness):
        pytest.skip("QBE test harness not present in the checkout")
    r = _run(["sh", harness, "all"], cwd=QBE_DIR)
    assert r.returncode == 0, (
        f"existing QBE language regressed:\n{r.stdout}\n{r.stderr}"
    )
