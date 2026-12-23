# Running the tool: scope, requirements and side effects

Part of [Ghost repos](../README.md). This page holds what to know before running the command-line
tool, `python -m ghostrepo`: which traces and repositories it reads, how to install it and read what
`grade` prints, what it needs and what it changes on the machine, and the holes a hands-on review of
it reproduced. The first three sections were the README's "Try it" (at `0d22afc`), moved here with
their links fixed and the trace format's dataset named by its section in [Data and
method](method.md#data); the last was added on 2026-12-23. The terms are in the
[glossary](glossary.md).

## Scope

Python repositories tested with pytest, on Linux. `ghostrepo world` reads one trace format,
SWE-agent trajectories as the study's dataset stores them ([Data](method.md#data)): a JSON list of
messages, each with a `role` (`system`, `user` or `ai`) and a `text`. A JSON trace in any other
format, SWE-agent's own `.traj` files included, gives an empty world, and `world` still exits 0; a
file that is not one JSON document (JSONL, a plain-text log), or a JSON list of anything but
objects, stops `world` with a traceback (exit 1). For any other format, write the world file `build`
reads yourself: a JSON object whose `lines` maps each path, relative to the repository root, to its
base-commit line numbers (as strings) and the text the trace showed verbatim there; `lengths` gives
a file's number of lines where the trace shows it, and `exists` lists the paths known to exist.
Lines the trace showed after the agent's own edits must be mapped back to base-commit numbers, or
left out. Optional keys such as `files_exist`, `dirs_exist`, `complete_dirs` and `known_absent`
assert what exists or is absent, and a wrong one can turn into silent errors: emit them only where
the trace proves them. `build` ignores the world's lines on verifier paths (test files,
`conftest.py`, pytest configuration) and takes the verifier only from the checkout `--verifier-from`
names: without that flag the ghost holds no test files. [Rebuilding a repository from your own
traces](own-traces.md) says how to write the converter for another agent's tools, what each fact
claims and what to leave out; [examples/own_traces](../examples/own_traces/README.md) runs one end
to end.

## Install and a first run

Python 3.10 or later (on Debian or Ubuntu, `apt install python3-venv` first). From the repository
root:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e . "pytest<9.2"
python -m pytest -q tests/test_quickstart.py tests/test_cli.py tests/test_ghost.py   # smoke tests
```

Then follow [examples/quickstart](../examples/quickstart/README.md): a ten-message trace becomes a
ghost; a correct fix passes, a wrong one fails, and a run that reaches code the trace never showed
abstains and names what it needs (output shortened):

```
$ python -m ghostrepo grade $QS/ghost --patch fix.diff; echo "exit $?"
{ "verdict": "abstain", "passed": 2, "failed": ["tests/test_stats.py::test_median"],
  "needs": ["calc/stats.py:13"], "hits": {"gap": 1}, ... }
exit 3
```

The owner's `disclose` answers with that function and the file's static facts, and the rebuilt
reconstruction gives every test the real repository's verdict. `grade` prints its verdict as JSON
and exits 0 for pass, 1 for fail and 3 for abstain (2 for a usage error). A crash also exits 1, with
a traceback and no JSON. A run without pytest, or one in which no test was collected or selected, is
a fail too, with `"passed": 0` and nothing in `"failed"` or `"errors"`: check those fields as well
as the verdict, not the exit status alone. [Tests](../tests/README.md) says how to run the whole
suite.

## Requirements and side effects

* Linux only. The hooks resolve a path opened relative to a directory descriptor through
  `/proc/self/fd` (`ghostrepo/ghost.py`); without `/proc` such an open logs a hook failure, and the
  grader abstains. The audit's harness also reads `/proc` to stop what a run leaves behind: the rest
  of its session and every process whose environment names its hit log (`stop_processes` in
  `ghostrepo/runner.py`); without `/proc` it stops only the run's process group.
* The package uses only the standard library. `grade` and `footprint` run the tests with pytest on
  the interpreter `--python` names (by default the one running `ghostrepo`). For `grade` its
  environment must hold pytest below 9.2 and the repository's dependencies, but not the repository
  itself: an install of the project there can answer an import the reconstruction lacks with the
  real code (an editable install does so for every module of the project), and `grade`, unlike the
  audit (`TaskEnv.scrub_editable` in `ghostrepo/runner.py`), neither removes that install nor logs
  the import. A trace names no dependencies. The audit installed each task's dependencies from the
  real checkout (`TaskEnv.install`, resolved as of 2024-09-01 or the task's creation date) and then
  removed the editable install's import hooks, so a pipeline must get them from the owner (a lock
  file) or guess them. The four runs on frozen harnesses ran their tests on CPython 3.9.25
  (`task_interpreters` in their `results/*_fidelity.json`; the first development run did not record
  its interpreter; [Reproduce](reproduce.md)).
* `grade` runs the tests differently from the audit. The audit applied the task's test patch and
  kept candidates off its files; set `PYTHONHASHSEED=0`, a `TMPDIR` per run and
  `-W ignore::DeprecationWarning`; logged any read of the real checkout (`GHOST_FORBID`); removed
  the editable install's hooks; and stopped every process a run left (`TaskEnv` in
  `ghostrepo/runner.py`; the test patch in `scripts/dyn_run.py`). `grade` does none of this
  (`run_pytest` in `ghostrepo/cli.py`). A repository whose pytest configuration turns warnings into
  errors, or whose tests depend on hash order or a shared temporary directory, can get other
  outcomes under `grade` than the audit's.
* Nothing is sandboxed: `grade` and `footprint` run the patch's and the tests' code with your
  permissions. Use a container. They stop only pytest, at their timeout: a process the tests start
  and leave running is not stopped ([Known holes](soundness.md#known-holes), Supervision).
* `footprint` runs the tests in the checkout it is given, so what they write lands there; in a git
  checkout it first runs `git status` there, which updates git's index. It also sets the access time
  of every file and directory below the checkout to 0 before the run, and after it sets back those
  the run did not read (`AtimeReads` in `ghostrepo/footprint.py`). It sees what C code and other
  programs read only through those access times: on a `noatime`, `nodiratime` or read-only mount it
  warns, prints `"atime": false`, and the world may lack what they read. Give it a disposable copy.
* Review what leaves the owner's machine. `footprint` writes the functions the tests ran and, whole,
  every other file they opened, used otherwise or, unless it is a `.py` file, only probed.
  `disclose` answers the requests in a grade's JSON, and those come from running the candidate's
  code: a patch that opens any path in the checkout gets that file disclosed whole, a binary file as
  raw bytes. Read the requests before running `disclose`, and read the world before sending it.
* `build` does not empty its output directory, and files an earlier build left there are graded as
  part of the new one: an empty world built over the quickstart's disclosed build passes `fix.diff`
  (3 tests passed, nothing logged), where a fresh directory abstains. Build into a new directory
  each time.
* The grading pytest is the one in the environment `--python` names. pytest 8.3 and older, and 9.2,
  make a lookup the grader counts against a verdict; the measured runs used pytest 8.3.2 or older
  ([The grading pytest](soundness.md#the-grading-pytest)).

## Holes a hands-on review reproduced

*Added 2026-12-23.* A review that followed the README in a fresh clone of `7940cd2`, whose
command-line tool is the one at `0d22afc`, reproduced the holes below, and each was run again on the
quickstart for this page. None is fixed. The audit's numbers do not depend on them: no audit run
used the command-line tool ([what the numbers measure](measurement.md)).

* **`build` does not check a world's paths.** An absolute path in `lines` or `exists` makes it run
  without end, its memory growing, and a path with `..` writes a file outside the output directory.
  `world` and `examples/own_traces/to_world.py` drop such paths, so they come from a converter you
  write: keep every path relative to the repository root, without `..` ([what a world
  claims](own-traces.md#what-a-world-claims)).
* **`build` says nothing when the ghost has no tests.** With `--verifier-from` left out, or naming a
  checkout that does not exist, it builds a ghost without test files and exits 0; a correct fix then
  fails with `"passed": 0`. It also keeps what an earlier build left in its output directory, and
  `grade` grades it (above).
* **`grade` protects nothing and places hunks by position.** It applies every hunk, on test files
  and `conftest.py` too: a patch that only weakens the failing assertion passes. It places each hunk
  at the lines its header names without comparing them with what the ghost knows there: on the
  quickstart's disclosed ghost, which knows every line, `fix.diff` with its header two lines off
  fails with nothing logged, while `git apply` places it by its context and all 3 tests pass. It
  does not refuse a hunk on the filler: a patch made inside the ghost that also replaces the filler
  line `raise __GhostGap__(13)` passes there, and `git apply` refuses it on the real checkout.
* **A file that is not a patch grades the unpatched tree.** Text that is not a diff, an empty file,
  paths without the `a/` and `b/` prefixes or a cut-off hunk apply nothing, with nothing on stderr:
  such a file passes whenever the selected tests pass on the base.
* **A run in which no test ran is a fail.** An interpreter without pytest, a pytest argument it does
  not know after `--`, or a `-k` that selects nothing gives `"verdict": "fail"` and `"passed": 0`,
  exit 1, with no message.
* **`footprint` writes, whole, files the tests never open.** pytest's collection probes `pyvenv.cfg`
  and `conda-meta/history` below each entry it walks, and `footprint` counts that as the tests
  probing the entry: on a copy of the quickstart's repository with a `.env` at its root and a
  `docs/secret.txt`, the world holds both, whole.
* **`world` gives an empty world, exit 0,** for JSON in another format (a SWE-agent `.traj` file, a
  chat-format list) and for a wrong `--root`; without `--root` it leaves out the lines of absolute
  paths, without a word. JSONL or a plain-text log stops it with a traceback (exit 1).
* **`disclose` does not check the checkout it is given:** one that does not exist gives exit 0 and
  discloses nothing.
* A missing input file or interpreter gives a traceback and exit 1, which for `grade` is also the
  exit status of a fail, and `grade` leaves its temporary copy of the ghost behind.
