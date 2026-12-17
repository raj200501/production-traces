"""Regression tests for the review of the change that logs every filler a reader quotes, in the file
its message names (``test_fix12r2_quotes.py``). Each fails on that change.

The pattern that finds the paths a message names (a linter's path.py:N) took a path from anywhere
in a word: in a long word with no space, quote or bracket in it (a literal's repr, a blob) it was
tried from each character to the word's end, a time that grows with the square of the word's
length (3.5 s for 40 kB), in pytest's report of the exception: a quote beside a word of 1 MB held
the run for half an hour. And the filler pattern (ghost.FILLER_QUOTE), whose hook names the change
let hold an underscore anywhere, did the same over a run of names with nothing between them
(``__ghost___ghost_...``), in the hooks and in the runner's scan of a run's output."""

import os
import subprocess
import time

import pytest

from ghostrepo.runner import lost_records
from test_fix12_compiled_gap import PYTEST, _main  # noqa: E402
from test_fix12_compiled_gap_review import _ghost  # noqa: E402
from test_fix12r2_quotes import FASTCHECK, K_SRC  # noqa: E402

# How long a run of the test below may take: under a second, and half an hour before.
BOUND = 120

# The compile error of k.scale (numba's format: 'File "pkg/k.py", line 6:' and the line, which holds
# the filler), wrapped by the test in an error of its own whose message carries it and a long word
# after it, as numba's own message carries a long literal's type.
LONG_TEST = ("from pkg import k\n\n"
             "def test_it():\n"
             "    try:\n"
             "        k.scale(2)\n"
             "    except Exception as ex:\n"
             "        raise RuntimeError('compile failed\\n%s\\nDuring: typing of argument Literal[str](%s)'\n"
             "                           % (ex, {word})) from None\n")
WORDS = {"word": "'ACGT' * 250000", "names": "'__ghost_' * 125000"}


@pytest.mark.parametrize("word", list(WORDS))
def test_a_quote_beside_a_long_word_is_logged_without_holding_the_run(tmp_path, py, word):
    root, log, env = _ghost(tmp_path, {"pkg/__init__.py": "\n", "pkg/k.py": K_SRC}, {"pkg/k.py": {6}}, FASTCHECK,
                            {"test_l.py": LONG_TEST.format(word=WORDS[word])})
    assert (root / "pkg" / "k.py").read_text().split("\n")[5] == "    raise __GhostGap__(6)"
    t0 = time.monotonic()
    try:
        p = subprocess.run([py, *PYTEST, "--tb=no", "test_l.py"], cwd=root, env=env, capture_output=True, text=True,
                           timeout=BOUND)
    except subprocess.TimeoutExpired:
        pytest.fail("the run was not done after %d s" % BOUND)
    out = p.stdout + p.stderr
    assert "FAILED test_l.py::test_it" in out, out
    recs = [h for h in log.read_text().split("\n") if h] if log.exists() else []
    recs += [k + " " + w for k, w in lost_records(out, {r.split(" ", 1)[0] for r in recs})]
    rr = os.path.realpath(root) + os.sep
    recs = [r.replace(rr, "").replace(str(root) + os.sep, "") for r in recs]
    assert _main(recs) == ["gap pkg/k.py:6"], (recs, out[-2000:], time.monotonic() - t0)


@pytest.mark.parametrize("name", ["__ghost_", "__ghost_fn_"])
def test_the_runner_reads_a_run_of_names_with_nothing_between_them_in_linear_time(name):
    # 400 kB of names (about a minute before), and a quote on the line after them
    out = name * (400000 // len(name)) + "\nE   raise __GhostGap__(6)\n"
    t0 = time.monotonic()
    recs = lost_records(out, set())
    assert time.monotonic() - t0 < 5
    assert recs == [("gap_out", "E   raise __GhostGap__(6)")]
