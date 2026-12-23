# Quickstart: grade a patch in a repository rebuilt from one trace

`repo/` is a two-file package with three tests. `trace.json` is a ten-message SWE-agent trace of an
agent working on the issue "`mean([])` raises `ZeroDivisionError`; it should return 0.0". The agent
opened `calc/__init__.py`, opened `calc/stats.py` (the viewer showed lines 1–10 of 21) and searched
the file for `def `, which showed line 12, `def median(xs):`. It never saw the body of `median`.

You need Python 3.10 or later with pytest installed for the same interpreter: `grade` runs the tests
with `python -m pytest` on the interpreter `--python` names (by default the one running ghostrepo),
and without pytest every grade below comes out `"verdict": "fail"`. Install it with
`pip install "pytest<9.2"`, or from the repository root install the package with it
(`pip install -e . "pytest<9.2"`), after which the `PYTHONPATH` export below is not needed. (This
example grades the same with pytest 9.2, but other tests may not:
[The grading pytest](../../docs/soundness.md#the-grading-pytest).) Either way,
run every command below from this directory.

From this directory:

```bash
export PYTHONPATH=$PWD/../..
```

```bash
python -m ghostrepo world trace.json --root /repo -o /tmp/qs/world.json
```

prints `12 lines in 2 files; 2 paths known to exist; 0 conflicts`.

```bash
python -m ghostrepo build /tmp/qs/world.json /tmp/qs/ghost --verifier-from repo
```

`build` keeps the twelve witnessed lines at their line numbers and copies the tests from `repo/`.
Every line the trace did not show is loud: in `/tmp/qs/ghost/calc/stats.py` the body of `median` is
`raise __GhostGap__(13)`.

Grade a correct fix and a wrong one on the tests the issue is about:

```bash
python -m ghostrepo grade /tmp/qs/ghost --patch fix.diff -- -k mean
```

```bash
python -m ghostrepo grade /tmp/qs/ghost --patch wrong.diff -- -k mean
```

The first prints `"verdict": "pass"` (exit status 0); the second prints `"verdict": "fail"` with
`test_mean_empty` failing (exit status 1). Both are the verdicts the real repository gives: these
tests ran only code the trace showed.

Now run every test:

```bash
python -m ghostrepo grade /tmp/qs/ghost --patch fix.diff
```

`test_median` calls `median`, whose body the trace never showed. The run reached the gap, so the
grader abstains (exit status 3) instead of reporting `test_median`'s failure, and names what a
verdict needs, in the base file's line numbers: `"needs": ["calc/stats.py:13"]`. The fix added two
lines above it, so in the patched copy the gap sat at line 15.

The repository's owner answers that from the real checkout, `repo/`:

```bash
python -m ghostrepo grade /tmp/qs/ghost --patch fix.diff > /tmp/qs/grade.json
```

```bash
python -m ghostrepo disclose repo /tmp/qs/world.json --needs /tmp/qs/grade.json -o /tmp/qs/world2.json
```

prints `"disclosed": {"calc/stats.py": "11,13-21"}`: the body of `median` and one blank separator
line, nothing else. The file's static facts go with it: no code text, but the names each line binds,
every scope's extent and each line's indentation. Rebuild and grade every test again:

```bash
python -m ghostrepo build /tmp/qs/world2.json /tmp/qs/ghost2 --verifier-from repo
```

```bash
python -m ghostrepo grade /tmp/qs/ghost2 --patch fix.diff
```

The fix now passes all three tests, and `wrong.diff` fails `test_mean_empty`: the real repository's
verdicts. `disclose` is the step the audit's disclosure-on-demand loop runs (`scripts/ask_run.py`).

`tests/test_quickstart.py` runs these steps.
