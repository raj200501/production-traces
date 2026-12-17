# Held-out validation: the cause of each silent error

Part of [Ghost repos](../README.md). The protocol: [heldout_protocol.md](heldout_protocol.md); the run:
[heldout_run.txt](heldout_run.txt); its numbers: [heldout_report.txt](heldout_report.txt) and
[heldout_table.md](heldout_table.md); every silent error, by task, regime and candidate:
[heldout_silent.txt](heldout_silent.txt).

The protocol requires every silent error to be listed and its cause investigated. The frozen harness
(`77d100a`) made 86 silent errors in the 5,848 verdicts of its 16 reconstruction regimes, 85 false
rejects and one false accept, in 7 of the 97 tasks given a verdict, and none in the 995 verdicts of the
whole-repository control. They have six causes. Five are holes in the harness, none of which had
caused a silent error on the 120 development tasks; the sixth is a flaky test.

| | cause | task | regimes | silent errors | records of those runs |
|---|---|---|---|---:|---|
| A | the builder put witnessed code in a scope other than its own, and static facts kept the resulting `NameError` from being logged | esper-81, com2ann-21 | `trace_f0_facts` | 8 FR | none |
| B | an `__init__.py` known only to exist was built empty, so the real one's imports, and their order, were lost | planet-client-python-768 | `stitch_all`, `stitch_files` | 12 FR | none |
| C | a test read a file that no trace showed | schema-247 | `trace_f0_files` | 6 FR | `nofile` (any tier) |
| D | a C library read a data file, and the footprint, which sees what Python reads, never saw it | geopandas-1336 | `fp_base_files`, `fp_gold_files`, `fp_base_funcs`, `fp_both_funcs`, `fp_both_funcs_nofacts` | 27 FR | `nofile` (any tier) |
| E | numba refused to compile a function holding a gap; its error names the gap after its first line, and the runner printed only the first | porespy-809 | `fp_base`, `fp_gold`, `fp_both`, `fp_base+trace_f0`, `fp_base_funcs`, `fp_both_funcs`, `fp_both_funcs_nofacts` | 32 FR | `extproc`, `nofile` (any tier) |
| F | a test whose outcome depends on the order in which worker processes finish | flake8-1726 | `fp_gold_files` | 1 FA | none |

FR: a correct patch rejected; FA: a wrong patch accepted. The 10 silent errors of `fp_both_funcs` are
5 of D and 5 of E. B and C are the contract's assumptions failing where it says they may: A1 (hidden
module-level code binds names and does nothing else) for a file of which no line was seen, and A2 (a
file not known to exist does not exist). A, D and E are defects of the builder, the footprint and the
hooks.

## How they were traced

Each run behind a silent error was run again with the frozen harness, the task's extracted inputs and
the same random draws, for two of its candidates and the regimes concerned, keeping the test output
whole (a replay). The replays gave the frozen runs' verdicts, return codes and records, except where E and F say
otherwise. Then one thing was changed at a time (a counterfactual), and the verdict followed it. An
independent review repeated the counterfactuals of A to D, F and the leak, counted each cause's reach
over all 100 graded tasks, and corrected the first account where it was wrong. Re-running a task with the frozen
harness (`python scripts/dyn_run.py TASKS_HELDOUT/ OUT/ --only TASK --workers 4 --timeout-scale 2`
at `77d100a`) gives the same runs.

## A. Witnessed code in another scope, hidden by static facts (esper, com2ann)

The trace behind `trace_f0` showed lines 1-100 and 164-290 of the 457 of `esper/__init__.py`. The
hidden lines 101-163 hold the end of `class Processor` (its body ends at line 125), the header
`class World:` (128), `World.__init__` (136) and the `def` line of `World.add_processor` (163). Outside
functions the builder does not place code by the indentation that static facts record: it closes
`Processor`'s docstring at line 101, puts lines 164-174 (deeper than any open block) into a filler
function that is never called, and leaves `World`'s methods, from line 176 on, in the body of
`class Processor`. Line 176, `def remove_processor(self, processor_type: _Type[Processor]) -> None:`,
then evaluates its annotation while `Processor`'s own body runs, before the name is bound:
`NameError`. In com2ann the trace showed lines 1-100, 422-639 and 711 of the 739 of
`src/com2ann.py`; lines 423-436, the end of `process_assign` (lines 377-436, its header hidden), land
in the body of `class FileData` (whose real body ends at line 107), and line 423 reads `lines`, a local
of `process_assign` bound on hidden line 379: `NameError`. Either way pytest stops at collection
(rc 2), for the base, the gold patch and every candidate.

Without static facts (`trace_f0`), a partial module logs every failed lookup of a global (`undef`,
main tier), and the grader abstains on all these runs. With them, it logs a miss only for a name that
a hidden line of the module binds at module or class level: any other miss is taken for the real
module's own. `Processor` is bound by a witnessed line (96), and a function's locals are never among
those names, so nothing is logged. That rule holds only while every witnessed statement runs in its
own scope, which the loader never checked against the scopes the facts record. Counterfactuals, each
a copy of a frozen run directory: without the facts file, the run logs `undef` for `Processor`; with
the facts naming `Processor` as bound by a hidden line, likewise; with `class World:` restored at line
128, or with the misplaced statements left out, the tests get past collection, reach the
reconstruction's gaps and log them (com2ann likewise).

All 20 verdicts of `trace_f0_facts` are this crash: 8 wrong, and 12 that agree with the real verdict
only because those candidates fail in the real repository too. From one failed trace, with or
without facts, the grader therefore gave no verdict that reflects the candidate. Rebuilding the
`trace_f0` files of every graded task with the frozen builder finds witnessed module- or class-level
statements in another scope in 11 tasks; in the other 9, other records kept the grader from a
verdict. The footprint regimes have none: a footprint holds the class and `def` headers that run at
import.

## B. An `__init__.py` built empty (planet)

The stitched world joins the task's 41 trajectories. 8 of them listed `planet/__init__.py`; none
showed a line of it. The builder writes such a file empty, as a stub whose missing names are logged
when they are looked up. The real file runs `from .http import Session` (line 15) before `from .auth
import Auth` (line 18). `tests/conftest.py` runs `from planet.auth import _SecretFile`: with the empty
stub, `planet.auth` starts first and runs `from . import http`; `http.py` runs `from .auth import Auth,
AuthType` while `planet.auth` is only partly initialized: `ImportError`, and pytest exits while loading
the conftest (rc 4), before any test, for the base, the gold patch and every candidate. Nothing is
logged: no missing name of the stub is looked up, the stub's loader logs nothing when it runs, the
failing lookup is on `planet.auth`, whose file is exact, and the runner's scan of the output for
failed imports does not match this message. With the real `planet/__init__.py` in the same run
directory, the run reaches the stub module `planet.constants` and logs `stub` (main tier); `auth.py`
and `http.py` are the real files in both. A package whose `__init__.py` no trace listed, which the
reconstruction makes a namespace package, loses the same imports with nothing logged either (a
counterfactual without the listing: rc 4, no record).

This is A1 failing for a file of which nothing was seen; the static measurement of A1 covers partly
seen files only. Of the 327 runs with a verdict in the trace and stitch regimes, 94 are in reconstructions
where such a stub stands for a package the tests import: 12 are these silent errors, and 82 got the
real verdict (in 24 the real `__init__.py` is empty, in 48 its imports happened not to matter, and
10 are planet's wrong patches, rejected by the same crash).

A patch that edits such a stub fails silently too. In pypa/build-339's `stitch_all` and `stitch_files`,
`src/build/__init__.py` is a stub known only to exist, and the gold patch replaces a line of it
(441-447). The frozen harness wrote the patch's lines alone into the empty file, at their own line
numbers, inside no class or function: `IndentationError` when the tests import `build` (rc 2), with
nothing logged. These two gold runs are wrong without a record; no candidate patch touched the file,
so no candidate's verdict was affected.

## C. A file no trace showed (schema)

The required tests `test_validate_file` and `test_complex` open `LICENSE-MIT`, in the repository's
root. `trace_f0_files` holds whole the files whose lines the trace showed, and no trajectory of the
task showed this one, nor its name: the open fails, and the test fails with a `SchemaError` that wraps
the `FileNotFoundError`. Had a trace listed the name, the open would have logged `pathgap` (main
tier), as for any path known to exist that the reconstruction does not make. As none did, the miss
logs `nofile LICENSE-MIT`, an any-tier record: a missing path not known to exist is taken to be missing
from the real repository too (A2, which the [soundness contract](../docs/soundness.md#soundness-contract)
names). With the file added, all 12 candidates get the real verdict. The hooks log a probe of a missing
path (`os.path.exists`) and an attempt to read it the same way.

Among the 5,848 verdicts, 35 come from runs that logged `nofile` for a path that exists in the real
repository, all in trace and stitch regimes: these 12 runs of schema (6 of them silent errors) and 23
of openeo-pg-parser-python, whose coverage configuration reader opened `.coveragerc` and got the real
verdict. In the footprint regimes, every `nofile` path of a run with a verdict is known to be absent.

## D. A data file read from C (geopandas)

The failing tests' `setup_method` reads `examples/null_geom.geojson` with fiona, which opens it in
GDAL's C code (GDAL first `stat`s it, then opens it). The footprint learns what a run reads and probes
from Python's audit events and the `os` functions the hooks wrap; neither sees a C library's system
calls, so the footprint never saw the file and did not disclose it. In the reconstruction GDAL's open
fails (`DriverError`), and all 33 required tests of `TestDataFrame` error in setup. The only record is
`nofile .git` (any tier), from elsewhere in the run. The reconstruction would have classified the miss
correctly: a read of the same path from Python logs `pathgap`, since `examples` is a directory known
to exist that it does not make. The gold patch's runs in these regimes fail the same way (5 runs), and
3 more runs of a correct candidate are kept from a verdict only by an unrelated gap. The same
`setup_method` first reads `geopandas/datasets/nybb_16a.zip` through GDAL, equally unseen, but the
footprint regimes copy binary files whole.

In the other 11 reconstruction regimes the file is missing too, but the runs stop earlier, on
main-tier records. With access times reset before a footprint run, the run marks exactly the two files
GDAL read; on the 9 other held-out tasks with a replay, the same check adds no file.

## E. A gap that numba compiles (porespy)

numba compiles `_replace` in `porespy/filters/_snows.py` (`@njit`) from its bytecode, so its body
never runs as Python: the footprint's tracer did not see it run, and the footprint regimes built the
body with a gap, `raise __GhostGap__(965)`. numba refuses to compile that: `UnsupportedError: Failed
in nopython mode pipeline (step: nopython rewrites)`, and the message's later lines quote the gap's
line. The gap never runs, so the hooks write no record of it running. They check what numba compiles
for gaps, by wrapping the function numba takes a function's bytecode with, and that check was never
applied: porespy's `pytest.ini` sets `python_files = *.py`, so pytest's assertion rewriter, which
pytest puts first among the importers after the hooks are in place, loads every module itself,
numba's included, and the importer that applies the hooks' patches never saw numba's module (in the
run directory, numba's module was loaded by the rewriter and the function was not wrapped). The
runner also reads gaps from the test output (`gap_out`), but it runs pytest with `--tb=line`, which
prints the first line of the message only. Run again in the same run directory with `--tb=short`, the
run logs `gap_out` and gets no verdict; with `--tb=line` it logs only `extproc lscpu` and `nofile`
for `matplotlibrc` and `.numba_config.yaml`. The required tests that fail are the four that reach
`_replace` (through `snow_partitioning_parallel`), and the gold patch fails them too, in all seven
regimes.

The same bypass reaches further than numba. Every module pytest's rewriter loads (with porespy's
setting, every module; in any project, `conftest.py` files and modules registered for rewriting) is
loaded without the hooks' importer for partial modules, so a lookup of a name that a hidden line
binds is not logged. No held-out silent error came from that part, which the review of the fix
found.

## F. A flaky test (flake8)

`test_errors_sorted` writes five files, `a.py` to `e.py`, and runs flake8 on them. flake8 lists them
in directory order (on this file system `d, a, e, c, b`), checks them in 4 worker processes and reports
the results in the order the workers finish; the test passes only if they come back sorted. Candidate
`26dd0b5c` adds byte-identical copies of two methods the file already has, so it behaves as the base,
which fails the test except by chance. In the real patched checkout the test passed 4 times in 100
runs, and in the reconstruction once in 100 (in an earlier series, 8 times in 200 and twice in 100;
pooled, 12 of 300 against 3 of 200, Fisher's exact p = 0.18). The frozen run drew a pass in the
reconstruction and a failure in the real checkout. The reconstruction reached nothing it lacked; the
real verdict, taken once, is itself a draw. In this task 18 candidate runs whose patch leaves the
order to chance got a verdict, and this is the one that disagreed; over the 100 tasks the
whole-repository control never disagreed with the real run (995 verdicts).

## Runs that got no verdict

**The leak (bigquery).** All 170 runs of googleapis/python-bigquery-66, in every regime including the
control, logged `leak`. The task's install wrote `google_cloud_bigquery-1.24.0-nspkg.pth`, the hook
of setuptools' legacy namespace packages, which names the real checkout's path; at interpreter start
it builds the `google` namespace packages from the checkout's directories, not the run directory's. In the control and the
footprint regimes `google.cloud.bigquery_v2` then loads from the real checkout, and in the trace and
stitch regimes `google.cloud.bigquery` does too, `model.py`, which the candidates patch, included. The
record withheld every verdict, as it should: no silent error, but the task was lost to the grader. The
real runs leaked too (28 records each, which the analysis does not read): no candidate patch changes a
module they read from the checkout, so their verdicts stand. Two other held-out tasks,
googleapis/python-datastore-115 and python-spanner-316, have the same pin and were left out as not
reproducing because of a related defect of the same set-up code: it adds the directories of
`google/cloud/<package>_v1` to the import path, and their package `types` hides the standard
library's, so the gold patch's run fails at import. 2 of the 10 tasks left out as not reproducing thus
failed because of the harness, not the task (whether they reproduce without the defect is not
tested).

**Stopped runs.** 131 candidate runs were stopped by the timeout or the storm guard before every
required test had an outcome: flake8-1726 33 (storm guard), esda-235 49 and statick-436 49 (timeout).
Every one had logged a main-tier record before it was stopped (flake8 and esda `gap`, statick
`datagap` and `gap`), so had it ended it would have got no verdict either. The 13 runs of the two
candidates left out because their real run was stopped (pyflakes-745 `fc13fc31` and aiostomp-17
`ccc7d438`) were stopped too.

## What this says

The same frozen harness, run on the 120 development tasks after this run, made 1 silent error in
8,861 verdicts ([devfrozen_run.txt](devfrozen_run.txt): a test that downloads a file over the
network, which gave the real verdict when replayed); on these 100 repositories it made 86 in 5,848,
1.5%. In `fp_both_funcs` the counts are 0 in 1,056 and 10 in 816. Every hole the development tasks
showed was closed before the freeze, and 100 repositories that played no part in that showed five
more, each in one or two tasks. The development audit's rate before its own fixes (118 in 8,458,
1.4%, [dev-audit.md](../docs/dev-audit.md#reward-fidelity)) was close to this one; the rate on the
same tasks after them was not. A grader that abstains is as sound as the last audit of it against
real repositories, and that audit has to keep running on repositories it has not seen.

The holes are fixed after the run, each with a regression test. Those fixes, and any run after them,
are reported apart from this run, whose numbers stay those of the frozen harness.
