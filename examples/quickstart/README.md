# Quickstart: grade a patch in a repository rebuilt from one trace

`repo/` is a two-file package with three tests. `trace.json` is a ten-message SWE-agent trace of an
agent working on the issue "`mean([])` raises `ZeroDivisionError`; it should return 0.0". The agent
opened `calc/__init__.py`, opened `calc/stats.py` (the viewer showed lines 1–10 of 21) and searched
the file for `def `, which showed line 12, `def median(xs):`. It never saw the body of `median`.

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
lines above it, so in the patched copy the gap sat at line 15. `ghostrepo/ask.py` answers such
requests from the real repository, one disclosure at a time, and `scripts/ask_run.py` runs that loop
over the audit.

`tests/test_quickstart.py` runs these steps.
