# Tests

Run every command from the repository root. `pytest.ini` points pytest at this directory.

## Smoke tests

With the package and pytest installed (`pip install -e . "pytest<9.2"`):

```bash
python -m pytest -q tests/test_quickstart.py tests/test_cli.py tests/test_ghost.py
```

These 29 tests run the [quickstart](../examples/quickstart/README.md) end to end, run the
command-line tool's `footprint`, `build` and `grade` on a small repository, and check the ghost
builder. They need neither numpy nor a CPython 3.9.

## The whole suite

```bash
pip install -e ".[test]"    # pytest below 9.2, numpy, scipy, duckdb
python -m pytest -q -rs     # -rs prints the reason for each skipped test
```

It builds and grades many small reconstructions, so it takes far longer than the smoke tests. Run
one file with `python -m pytest -q tests/<file>.py`.

## CPython 3.9

Many tests take the `py` fixture (`conftest.py`): they run the hooks on the Python that runs pytest
and again on a CPython 3.9, the interpreter of the audit's tasks. The 3.9 is `GHOST_PY39` if it is
set, else the one `uv python find 3.9` finds (uv from `GHOST_UV` or `PATH`), else `python3.9` on
`PATH` (`_pythons.py`). Its cases need pytest 8 or later on it: the 3.9's own, else one that uv
installs from its package cache into a virtual environment made from it, without downloading
anything. Without a CPython 3.9, or where uv cannot make that environment, the 3.9 cases are
skipped with the reason; `-rs` shows it.

## Why pytest is pinned below 9.2

pytest 9.2 looks up `_mock_name` on every object a test module names while it collects fixtures,
and a module of a reconstruction logs that lookup, so 28 of the suite's tests see a record they do
not expect ([The grading pytest](../docs/soundness.md#the-grading-pytest)). pytest before 8.4,
which the 3.9 cases may get from uv's cache, makes a lookup of the same kind
(`_pytestfixturefunction`); the cases that compare records leave that one out.

## File names

Test files keep the name of the review or fix round that added them (`test_f2_*.py`,
`test_fix12_*.py`, ...), because the [self-audit log](../docs/self-audit.md) and
[results/heldout_causes.md](../results/heldout_causes.md) cite them by name. Two files read the
docs: `test_f2_consumers.py` checks that section 5 of `docs/method.md` names every main-tier record,
and `test_fix2_portable.py` fails on a machine-specific path anywhere in the code, the tests, the
docs or the results.
