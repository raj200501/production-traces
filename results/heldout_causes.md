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
real runs leaked too (28 records each, which the frozen harness's analysis does not read): no
candidate patch changes a module they read from the checkout, so their verdicts stand. Two other
held-out tasks, googleapis/python-datastore-115 and python-spanner-316, have the same pin and were
left out as not reproducing because of a related defect of the same set-up code: it adds the
directories of `google/cloud/<package>_v1` to the import path, and their package `types` hides the
standard library's, so the gold patch's run fails at import. 2 of the 10 tasks left out as not
reproducing thus failed because of the harness, not the task (with the defect fixed, both reproduce
in a replay: see [Fixes](#fixes)).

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

## Fixes

The sections above describe the frozen harness, and their numbers stay its numbers. After the run
each cause, the leak and the set-up defect behind datastore-115 and spanner-316 got a fix on a
branch of its own, with regression tests; each fix was reviewed independently, and what the review
found was fixed on the same branch, fixed by a later one, or left open. For each, this section gives
what the fix does, its merge commits (and `f9cae55`, committed directly), its tests, the replays
that checked it, and cases it leaves open. A test case counted as failing before a fix fails on the
commit named, and passes after the fix; "the frozen code" is `8f9a90d`, whose `ghostrepo/` and
`scripts/` are those of `77d100a`. The cases that pass on both are guards: they hold what the fix
must not change. A replay with the fixed harness takes the task's extracted inputs and the frozen
run's random draws, runs only the regimes and candidates named, and is compared run by run with the
frozen run (return code, verdict, records). It checks a fix on one task and measures nothing.

**A (esper, com2ann): `a645e7c`, `bef5a4c`.** The facts loader now checks where each witnessed
statement stands. It finds the `def` or `class` that the facts put the statement in and, in a module
or class body, the branch the facts record, and compares them with where the build put it; a
statement that stands elsewhere is replaced, where it stands, by a gap (`__ghost_gap_at__`), which
logs `gap` (main tier) and raises when it runs. A `def` or `class` line that the patch rewrote keeps
the scope the facts give it, and every name on a line the patch adds that the rebuild lacks is taken
as one a hidden line may bind, so a failed lookup of it is logged. `bef5a4c` closes the ways a line
the patch adds escaped the check: a `def` or `class` ends at a later line the build lacks that may
start a statement at or left of its column, a decorated `def` is placed from its first decorator,
and a line added below a filler `def`, or in a `def` or `class` that ended before it, is a gap where
the import reaches it. The builder is unchanged: it still builds these lines into the wrong scope,
and the loader makes that loud.

Tests: `tests/test_fix12_facts_scope.py` (26 cases, 18 of which fail on the frozen code),
`tests/test_fix12_facts_scope_review.py` (37; 25 fail on `b38f4e2`, the fix's first commit),
`tests/test_fix12_facts_scope_r3.py` (12; 8 fail on `2641dce`) and
`tests/test_fix12_facts_scope_r4.py` (30; 24 fail on `1eea6d0`). Replays of `trace_f0_facts`, for
esper-81 with candidates `041ecd53` and `49ccdaf7` and for com2ann-21 with `09e2be2c` and
`2cddc33d`: the base, gold and candidate runs, which logged nothing in the frozen run, each log one
`gap`, at `esper/__init__.py:176` and at `src/com2ann.py:423`, with the same return code (2) and
verdict, so the grader abstains; `trace_f0` is unchanged (`undef`). The replays of `041ecd53` and
`09e2be2c` with `bef5a4c`'s commits log the same gap.

Regimes without facts are still not checked, so there a misplaced definition that fails no lookup
binds in the wrong class with nothing logged. A witnessed `raise`, `break` or `continue`, which
binds nothing, is still not checked for its branch, so one the build put in another branch can skip
a binding with nothing logged. A line the patch adds in another branch than its own is still checked
only for the names it binds at module level.

**B (planet, build-339): `858f98e`, `ffca875`.** An `__init__.py` that the reconstruction knows only
to exist (a listing named it, the lines a trace showed of it did not build, or a footprint run
listed or probed its directory) is no longer written empty. It holds one call,
`__ghost_init_stub__(__name__)`, which logs `stub <package>` (main tier) wherever the file runs,
through the hooks' loaders or not; a stub run under a name not its own (`spec_from_file_location`,
`runpy.run_path`) is recorded by its file. A Python file whose length is known to be 0 is built
exact and empty, and a footprint discloses a file it listed or probed that has no statements as
known. A patch that edits such a stub leaves it a stub, so build-339's gold patch no longer writes
its lines alone into an empty file. `ffca875` closes the case of a package whose `__init__.py` no
trace listed: importing a namespace stand-in, a directory whose `__init__.py` the reconstruction
does not know, logs `nsinit <dir>` (main tier), and so does importing a directory with no Python
file at or below it outside its tests, or a top-level `src`, whose `__init__.py` is unknown. The
import stays quiet where the reconstruction knows the directory has no `__init__.py` (it is known
whole, its `__init__.py` is known absent, or the patch or the run removed it), and footprints record
the namespace packages their run imports, so the footprint regimes build them as namespace packages.

Tests: `tests/test_fix12_init_stub.py` (52 cases: of the first commit's 34, 26 fail on the frozen
code; of the 18 the review added, 12 fail on `19c48cc`), with planet's shape in
`test_two_modules_made_to_import_each_other_by_their_init_s_order_log_instead_of_failing_silently`
and build-339's in `test_a_patch_that_edits_an_init_stub_leaves_it_loud`;
`tests/test_fix12r2_ns_standin.py` (22; 20 fail on `6881cd5`), with planet's shape and its
`__init__.py` unknown in `test_the_planet_shape_with_its_init_unknown_is_not_graded`, which grades
`fail` before the fix, where the real run passes, and abstains after it; and
`tests/test_fix12r2_ns_standin_review.py` (32; 18 fail on `42e3537`). Replays of planet-768's
`stitch_all` and `stitch_files`, with candidates `3f9c3d1c` and `59e11f86` (both pass in the real
repository): the base, gold and candidate runs, which logged nothing in the frozen run, log `stub
planet`, with the same return code (4) and verdict, so the grader abstains; `control_full` and
`fp_both_funcs` are identical to the frozen run. The test named above checks build-339's shape; no
replay of build-339 is given here.

A stub (28 bytes) or an init stub (30 bytes) still differs in size from the real file, and a probe
of its size alone logs nothing (reading it logs `datagap`).

**C (schema): `d7ac49e`, `39258f9`, `9acceae`.** A read of a missing path that the real repository may hold
(one the reconstruction does not know to be missing) now logs `datagap` (main tier), not `nofile`:
an `open`, `os.open` or `io.open_code`, a read through pathlib or py.path, an open for reading and
writing without create or truncate, a read through a link (judged where the link leads), running a
missing script by its path, and the operands of programs that read them (`cat`, `head`, a shell's
script, a file given on standard input, `make -f` and others in a table). A path stays `nofile`
where the reconstruction knows it is missing: the patch or the run removed it, it lies below a
regular file or a directory known whole, or a footprint found it absent. Disclosure answers such a
record from the owner's checkout with the file or, where the checkout lacks it, by recording the
topmost missing path as known absent. `39258f9` applies the same rule to probes (`os.path.exists`
and the stat family, pathlib's, a glob of a literal name, `shutil.which`, and the file tests of
`test`, `[` and `[[` and `stat` in shell lines), to a listing of a missing directory, and to the
program's own probe, read or run of a missing `.py` or compiled file, a Python child's script
included. Tools that probe for their own ends stay quiet: the import system, pytest, coverage and
its pytest plugin, linecache, and the standard library's `imp.find_module` and
`pkgutil.extend_path`. The verifier's files are given whole wherever they are, so one missing from
the reconstruction is missing from the real repository too. A probe is decided again until it is a
gap, so a move or link later in the run counts, and a data gap asks the owner for a file and for a
directory.

Tests: `tests/test_fix12_unseen_open.py` (11 cases; 10 fail on the frozen code),
`tests/test_fix12_unseen_open_r2.py` (11; all fail on `110c58d`, the fix's first commit),
`tests/test_fix12r2_probes.py` (19; all fail on `d7ac49e`) and `tests/test_fix12r2_probes_review.py`
(15; all fail on `f819254`). Replays of schema-247's `trace_f0_files`, with candidates `0a3a5fdc`
and `4eb44332` (both pass in the real repository): the base, gold and candidate runs logged only
`nofile` in the frozen run; with `d7ac49e` they log `datagap LICENSE-MIT` and `datagap hai`, and
`nofile hai` from a probe (`os.path.exists`), with the same return code (1) and verdict, so the
grader abstains; with `39258f9` the probe of `hai` logs `datagap` too, and only `datagap` is logged.
`trace_f0` is unchanged (`undef`, `undef_out`).

`9acceae` merges `499e641`, which closes holes that `39258f9` left open, and `f9e0724`, which
addresses the review of `499e641`. A module file that the program names, by loading it by its path
(`importlib.util.spec_from_file_location` and `exec_module`, a `SourceFileLoader`,
`imp.load_source`) or, since `f9e0724`, by importing a name that a finder other than the import
system's maps to it, is now the program's read, not the import system's, so a missing one that the
real repository may hold logs `datagap`, not `nofile`; pytest's `--import-mode=importlib` is a
tool's, and stays quiet. A use of a missing path whose outcome the real repository decides now logs
what a probe of it logs (`datagap` where the real repository may hold the path, else `nofile`):
making or adding to it (`os.mkdir`, an exclusive create, an append, a link's new name,
`sqlite3.connect`), removing, moving, changing or entering it (`os.remove`, `os.rename`, `os.chmod`,
`os.chdir`, a child's working directory), and the same in a shell line (`mkdir`, `rm`, `mv`, `ln`,
`chmod`, `>>`, and, since `f9e0724`, `cd` and `pushd`). Uses taken to come out the same whatever is
there log no gap (a file written anew in a directory that exists here, `os.makedirs` with
`exist_ok`, `rm -f`, `mkdir -p`, a name `tempfile` picks), and the look of `os.makedirs` at the
directories above the one it makes, which decides only which steps it takes, is now `nofile`, not
`datagap`. A missing path below a directory that the process made where the real repository has
nothing is `nofile`, until a process of the run may have moved something there. A shell line is now
read in order, each command on the tree that the commands before it leave, so where the root is
known whole `mv data out && test -f out/table.csv` logs `datagap data/table.csv`, not
`nofile out/table.csv`; a change by a command that may not run (in a branch, a loop or a pipe, after
`||`) is not taken as made, and after a program whose changes are not followed (`make`, `tar`, a
Python, one the hooks do not know) a missing path later in the line is a `datagap`. `[[ ]]` keeps
its `&&` and `||`; `os.readlink`, `readlink` and `realpath` (but with `-m`) are probes, and since
`f9e0724` so is `ls -d`. A probe outside the tree that was settled as leading nowhere is asked again
after its process makes a link, renames or starts a program.

The review of `499e641` reported eight findings, one of them a regression: with `499e641`,
`rm -f docs; test -d docs` logged nothing, where `39258f9` logged `datagap docs` (`docs` may be a
directory there, which `rm -f` leaves). `f9e0724` counts `rm` without `-r`, `unlink` and `rmdir`
as removing a name only where it is here as the line leaves it and is no directory (for `rmdir`, an
empty one), so a name missing here is judged afterwards as the line found it. It also takes
`mv data/ out/`, where nothing is at `out`, to make `out` of `data`, as GNU `mv` does; logs
`pathgap` and `nsinit` for a shell's uses, and `nsinit` for a Python's use of a namespace
stand-in's `__init__.py`, as for a probe; takes a `zipimport.zipimporter` that the program makes of
a missing archive as a probe of it; makes `rmdir` of a directory empty here that may hold more
there a gap; and counts only the standard library's `tempfile`, not a repository's `tempfile.py`,
as picking its own names.

Tests: `tests/test_fix12r2c_holes.py` (32 cases, 16 tests each run under Python 3.13 and 3.9: the
first commit's 18 all fail on `39258f9`, the commit it was made on, and the 14 that `f9e0724` added
and the 2 it changed fail on `499e641`); cases of seven earlier test files that pinned what the fix
changes on purpose were updated, each with a comment saying why. Replays with `499e641` and again
with `f9e0724` of schema-247's `trace_f0_files` with candidates `0a3a5fdc` and `4eb44332`,
porespy-809's `control_full` and `fp_base_files` with `43b1c6dd`, and, with every candidate,
openeo-pg-parser-python-7's `control_full` and `stitch_all`, isort-1995's and statick-436's
`control_full` and `fp_base_files`, operator-860's `fp_base_files`, promnesia-277's `control_full`,
`fp_base_files` and `trace_f1`, and the `control_full` of git-machete-330, filesystem_spec-1452,
edk2-pytool-extensions-41, ubelt-64 and build-339: every run gives the return code, verdict and
records of the same run replayed before the fix (on `39258f9` where such a replay was made, else
with `39258f9`'s probes fix on its branch), and with `f9e0724` those of `499e641`'s replay.
Replayed with `f9e0724` and with `499e641`, dnry-config-4's `control_full` and `trace_f0` give the
same runs but for the random file names in their `nofile` records. Return codes, verdicts and real
verdicts are the frozen run's throughout. Of the records that differ from the frozen run's, those
that withhold a verdict it gave come from earlier fixes: schema-247's `datagap` (above),
`datagap process_graphs/does_not_exist.json` in openeo-pg-parser-python-7's `stitch_all` (a probe,
`39258f9`; in the gold patch's run, which opens the file instead, a read, `d7ac49e`), and
`nsinit src/promnesia` in promnesia-277's `trace_f1` (`ffca875`, which the probes fix's branch
lacks), for candidate `7e693d94`, which the frozen run and that branch's replay graded right.

An extension module that the program loads by its path from a missing file still logs nothing, as
do `os.mkfifo` and `os.mknod`, which raise no audit event, and `sqlite3.connect` of a `file:` URI.
The uses that log no gap assume that the real repository holds no regular file where a directory is
made that may be there already (`os.makedirs` with `exist_ok`, `mkdir -p`), and no directory where a
file is written anew, moved onto a name (`os.rename`, which the review raised and which was left
so) or removed if it is there (`rm -f`). `runpy.run_module` of a missing module logs what an import
of that name logs (nothing for an unknown top-level name), as it finds the module as an import does;
this too was left so after the review. In a shell line, an operand the hooks cannot read
(`rm $(echo f)`) is passed over, the command that `sudo` runs is not followed, `git mv -n` is taken
as a move, and a deep or sized listing (`ls -R`, `du`) of a directory above a name the line moved
or copied content known in part to is judged on the tree before the line. A link or move made by a
process this one did not start, by a forked child, or later by a child still running does not
unsettle a probe outside the tree. Programs outside the table (`xxd`, `jq`, `unzip`, `patch`,
compilers) still log only `extproc` (any tier). A real `.pkg` file that `pkgutil.extend_path` would
read, and a coverage configuration that pytest-cov uses, count as the tools' own reads and are not
seen. The full list is under Known holes in the
[soundness contract](../docs/soundness.md#soundness-contract).

**D (geopandas): `1f145d6`.** A footprint now also learns, from access times, the reads its hooks
cannot see. Before the footprint run, the access time of every file and directory in the run's tree
is set to 0 (modification times are kept) and change times are recorded; after it, a file whose
access or change time moved, or which was replaced, counts as read and is disclosed as a
Python-level open is, and a directory whose access time moved counts as listed. A check on each file
system makes sure that access times move there; where they do not (a `noatime`, `nodiratime` or
read-only mount), the result records `footprint_atime` false, and since `e455bfd` the analysis
leaves out the regimes built from such a footprint. In the command-line tool, git started by the
tests is told not to compare change times, and two footprints of one checkout take turns.

Tests: `tests/test_fix12_native_reads.py` (23 cases): 10 of the first commit's 11 fail on the frozen
code, and 13 of the 23 fail on `6ae86df`, the fix's first commit. Replays of geopandas-1336's
`fp_base_files` and `fp_both_funcs`, with candidates `9f87f7c0` and `ce90d86a` (both pass in the
real repository): both footprints record `footprint_atime` true, and the access times add exactly
two files to what the hooks logged, `examples/null_geom.geojson` and
`geopandas/datasets/nybb_16a.zip`; the regimes now hold the first (the second, a binary file, they
held whole already). Where every run of both regimes failed in the frozen run, with only `nofile
.git` logged, the base now fails and the gold patch and both candidates pass, as in the real
repository, with the same record. The review's replay of `fp_gold_files`, `fp_base_funcs` and
`fp_both_funcs_nofacts` gives the same.

A reconstruction's own run still does not see what C code opens or probes, so where the footprint
did not disclose a file (a trace or stitch regime, or a candidate patch that makes the code read
another file), that open still fails with nothing logged. A module that the tests both import and
read from C is still left partial, with nothing logged. A reader that opens with `O_NOATIME`, a
lister that sets a directory's access time back, and a native access that reads nothing (`stat`,
`access`, an open without a read) still leave no trace in the footprint.

**E (porespy): `a3f7ac8`, `8bf1c21`.** Every exception pytest reports, in setup, call, teardown or
collection, is searched for a quoted filler line, with its causes, its context, the members of a
group and a doctest's exception and output, whatever `--tb` prints; a quote logs `gap` (main tier)
at the reconstruction's line. pytest's assertion rewriter no longer bypasses the hooks: a module the
hooks patch (numba's bytecode module among them) gets their patch, so numba's compile check holds,
and a partial module goes through the partial loader (a failed lookup is logged, static facts are
used) with its asserts still rewritten; before pytest 5, a partial module is left to the hooks'
loader. `8bf1c21` makes one pattern match every filler form the builder writes, the stand-ins for
definitions it gave up and the names it makes up included; it logs a quote in the file the message
names, else in one its traceback passes through, else in any file held in part, and makes the
runner's scan of the output (`gap_out`) read every form. Matching takes time linear in the length of
the message.

Tests: `tests/test_fix12_compiled_gap.py` (21 cases; 17 fail on the frozen code),
`tests/test_fix12_compiled_gap_review.py` (22; 20 fail on `5c39834`, the fix's first commit, as do 2
updated cases of the first file), `tests/test_fix12r2_quotes.py` (59; 41 fail on `d7ac49e`) and
`tests/test_fix12r2_quotes_review.py` (6; all fail on `6c16ce5`, by taking too long on long text).
Replays of porespy-809's `fp_base` with candidate `43b1c6dd` (passes in the real repository), with
the harness's `--tb=line`: the base, gold and candidate runs, which logged only `extproc` and
`nofile` in the frozen run, also log `gap porespy/filters/_snows.py:965`, with the same return
codes, verdicts and test statuses, so the grader abstains. The review's replay of `fp_gold` and
`fp_both_funcs_nofacts` logs the same gap. With `a3f7ac8`'s second commit the task's partial modules
go through the partial loader with no other new record, and with `8bf1c21` it is still the only gap
logged.

A refusal of a filler by a compiler other than numba that the program catches is still not seen. A
message that quotes only a location (a file and a line), not the filler's text, is still not
matched. Import hooks other than pytest's that load modules themselves (typeguard's, beartype's)
still bypass the partial loader. Before pytest 5, a partial module's asserts are still not
rewritten, so its assertion messages differ from the real run's.

**F (flake8): `e455bfd`.** Where a regime's run gives a verdict other than the real one, with no
main-tier record and without being stopped (a quiet disagreement), both runs are now made three more
times (`dyn_run --recheck`, default 3). The disagreement is counted apart from the silent errors
only if most runs of the reconstruction gave the verdict that most real runs gave: as
nondeterministic ground truth if the real verdict varied, or as a draw of the reconstruction if only
its own varied and no rerun logged a main-tier record. Any other disagreement stays a silent error.
A candidate whose real runs did not mostly give the graded verdict has no real verdict, and is left
out and counted (`n_candidates_real_unsettled`). A validation pair that does not tell the base from
the gold patch is run twice more before the environment is rebuilt, and each result records the
environment's distributions (`dists`; since `f9cae55` a malformed one no longer empties the list).
On the frozen results, which hold no reruns, `heldout_report`, `analyze_dyn`, `dyn_table` and
`dyn_silent` print exactly what they printed before.

Tests: `tests/test_fix12r2_flaky.py` (24 cases): the first commit's 16 all fail on `6881cd5`; of the
23 after the review, 11 fail on `d6f8794`, the first commit, and all 23 on `6881cd5`; the 24th,
which `f9cae55` added, fails on `e455bfd`, as does the case it changed. Replay of flake8-1726's
`fp_gold_files` with candidate `26dd0b5c`: the first validation pair told the base from the gold
patch; the real run failed `test_errors_sorted`, as in the frozen run, and the reconstruction's run
failed it too, with nothing logged, so the two agreed and nothing was run again. The frozen run's
draw did not recur, so this replay does not exercise the recheck. A replay of esper-81's
`trace_f0_facts` with candidate `041ecd53`, on a harness without A's fix, does: the real runs passed
four times out of four and the reconstruction's runs failed four times out of four with nothing
logged, so the disagreement held and stays a silent error.

Real runs are still run again only where a regime disagrees quietly, so a candidate whose first real
run drew the rarer verdict, and whose reconstruction runs all agreed with it, is never run again.
The rule still takes the verdict most runs give, not the rate: a reconstruction that shifts a test's
pass rate but keeps the real repository's majority verdict is excused. Base and gold runs are still
not run again, and `compare_runs`, `ask_run` and `llmfill_grade` still grade against the first real
run.

**The leak (bigquery): `6881cd5`, `47af89e`, `f9cae55`.** The set-up now rewrites every literal path
to the real checkout, or below it, in a `.pth` import line (setuptools' namespace-package lines) to
the same path below `os.environ['GHOST_ROOT']`, the tree each run runs in, so every run, real or
reconstruction, builds such a namespace package from its own tree. Where the tree lacks a directory
such a line names, the package still gets it on its path, so a failed import below it logs
`pathgap`; a package such a line makes without a known `__init__.py` is the namespace stand-in; a
rewritten line that fails logs `hookfail pth`. Since `47af89e` a candidate whose real run, in a copy
of the checkout, read the checkout itself (a `leak` record) has no real verdict, and is left out and
counted (`n_candidates_real_leak`); a base or gold run that leaked does not validate the task, and a
footprint whose run leaked is degenerate. The frozen results lack the field this reads
(`real_leak`), so their numbers are unchanged. Since `f9cae55` a run that starts a program whose
command line or starting directory names the real checkout, or that changes directory into it, logs
`leak` too; before, only `extproc` (any tier) recorded it.

Tests: `tests/test_fix12_nspkg.py` (13 cases; all fail on the frozen code),
`tests/test_fix12_nspkg_review.py` (16; all fail on `1710e1a`, the fix's first commit),
`tests/test_fix12r2_roots_leak.py` (14; all fail on `6881cd5`) and
`tests/test_fix12r2_leak_child.py` (12; 6 fail on `e455bfd`, and the others are guards). Replays of
bigquery-66's `control_full` and `fp_both_funcs`, with candidates `10b02482` (fails in the real
repository) and `e5ab1753` (passes): no run logs `leak`, the real runs included, and every regime
run logs only any-tier records (`nomodule`, `nofile`) and gets the real verdict (the base and
`10b02482` fail, the gold patch and `e5ab1753` pass). The review replayed all 17 regimes with all 8
candidates on `1710e1a`: no run logged `leak`, every run of the control and the footprint regimes
got the real verdict, and every run of the trace and stitch regimes abstained (`nsinit google`, from
an import root, and `undef_out` for `google.cloud.bigquery_v2`, which no trace showed). With
`47af89e` that import root is gone, and `trace_f0` and `stitch_all` abstain on `undef_out` alone.

A read of the checkout that no hook sees is still not caught: one from C code, a library loaded
through an RPATH that names the checkout, or a path a program reads from a file. The command-line
tool does not install into or clean the user's environment, so an editable install there with such
lines still reaches the owner's checkout with nothing logged. An import root is still a whole
directory put on the path ahead of the standard library, so a module beside the package in it (a
`lib/types.py`) hides the standard library's in real and reconstruction runs alike; where that does
not crash at start-up, it changes the ground truth with nothing logged.

**datastore-115 and spanner-316 (the set-up code): `47af89e`.** Import roots are now taken from the
editable install's finder only for its top-level names mapped under their own name, so from it no
namespace directory, no directory of a dotted name and no directory mapped under another name goes
on the import path; a path line in a `.pth` file still gives the directory it names, as before. In
these two tasks the roots were directories `google/cloud/<package>_v1`, taken from the finder's
namespace entries; now there are none, and their package `types` no longer hides the standard
library's. Two tests of `tests/test_fix12r2_roots_leak.py` above,
`test_a_subpackage_named_like_a_standard_module_does_not_hide_it` and
`test_an_editable_install_of_a_namespace_project_puts_no_directory_of_its_packages_on_the_path`,
fail on `6881cd5` with the crash at start-up these tasks had (`cannot import name 'MappingProxyType'
from partially initialized module 'types'`). Replays of `control_full` and `fp_both_funcs`:
datastore-115, with candidates `077cd4da` (passes in the real repository) and `03b23d88` (fails),
now validates at its first install, on the fail-to-pass test
`test_key.py::TestKey::test_id_or_name_w_id_zero`; spanner-316, with `1a2ce79b` (passes) and
`3bea33e7` (fails), validates on `test_parse_utils.py::TestParseUtils::test_get_param_types`. In
both, every run gets the real verdict and none logs `leak`. The review replayed every trace and
stitch regime of both tasks: every run abstains (`undef`, `undef_out` or `stub`). The import-root
limit named under the leak still holds.

The second held-out set ([heldout2_protocol.md](heldout2_protocol.md)) has since been run on the
fixed harness, and is reported separately below. The first held-out set has not been run again in
full on that harness: 17 of its tasks were graded again before the harness was frozen (below).

<!-- POSTFIX RESULTS -->

## The fixed harness on the second held-out set

The harness with the fixes above, frozen again at `23638ed`
([heldout2_freeze.txt](heldout2_freeze.txt), committed in `352ea62`), ran on one task from each of 32
repositories none of whose tasks the development, the first held-out run or the fixes had built, run
or graded (the freeze record lists the earlier uses of their trajectories and clones), under a
protocol committed before any of its tasks was built, run or graded
([heldout2_protocol.md](heldout2_protocol.md)). The run, from an archive of `352ea62` whose files
matched the record's hashes: [heldout2_run.txt](heldout2_run.txt); its numbers:
[heldout2_report.txt](heldout2_report.txt) and [heldout2_table.md](heldout2_table.md); every silent
error and every stopped candidate run: [heldout2_silent.txt](heldout2_silent.txt).

Of the 32 tasks, 29 were graded, with 186 candidate patches, 62 of which pass in the real repository.
The 16 reconstruction regimes made 0 silent errors in 1,112 verdicts, in the 28 tasks given a verdict
(task-clustered 95% interval 0 to 12.3%), and the whole-repository control 0 in 186. No run logged a
read of the real checkout (`leak`), and no regime disagreed quietly with a real run, so the recheck
(`--recheck 3`, fix F) ran no candidate again. With no silent error there is nothing to trace: the
protocol's investigation reduces to checking the count. A recount from the raw result files
([data/dyn_heldout2.tar.gz](data/dyn_heldout2.tar.gz)), by a script that imports nothing of the
harness or of the analysis ([recount_dyn.py](../scripts/recount_dyn.py)), found the same counts as
the report, the table and [heldout2_fidelity.json](heldout2_fidelity.json), and no quiet
disagreement in any run of any regime; on the raw results of the first held-out set and of the
development tasks on the frozen harness it gives their reports' counts too
([test_recount_dyn.py](../tests/test_recount_dyn.py)).

The verifier footprint with static facts (`fp_both_funcs`, a median 44.2% of the Python source
disclosed) answered 157 of its 179 candidates (88%); on the first set it answered 816 of 1,016 (80%),
with 10 silent errors (the sets differ: below). From one failed trace (`trace_f0`) the grader again
answered none of the 186. It answered none in `trace_f0_facts` (186 candidates), `trace_f1` (133, in
19 tasks) or `trace_s0` (186) either; on the first set these gave 20 verdicts (8 of them the silent
errors of A), 8 and 1. The whole-file baselines, `fp_base_files` and `fp_gold_files` (the footprint
at file grain, a median 76.6% of the Python source disclosed), answered 177 of the 179 each; on the
first set they made 6 silent errors in 963 verdicts and 7 in 961.

Left out, as the protocol allows, with no re-run rule applied: sphinx-click-94 and
duo_client_python-86 did not install, each on the task itself (the first's build takes its version
from pbr, which needs an sdist or a git repository, and the checkout has no `.git`; the second's
`setup.py` imports the package, which imports `six`, which the build does not install), and
commitizen-497 did not reproduce (with the packages published by `dyn_run.py`'s default cutoff, its
base and gold gave the same outcome in three runs; with those published before the task's date, its
dependencies do not resolve). reframe-2656's footprint is degenerate, so the task is left out of the
9 regimes built from it (63 candidate runs, none a silent error). Not left out, but given no
verdict: python-lsp-server-454's 6 candidates were stopped by the timeout in `fp_base`, `fp_gold` and
`fp_both` (18 runs, counted among those regimes' 179 candidates), each after logging `gap` and
`tryexit` (main tier), so had they ended they would have got no verdict either.

A zero on 28 tasks does not show that no hole is left. The frozen harness made a silent error in 7 of
the 97 tasks of the first set given a verdict. If the fixed harness still erred on that share of
tasks, a run of 28 would show none 12% of the time ((90/97)^28 = 0.123); a one-sided Fisher exact
test of 0 of 28 against 7 of 97 gives p = 0.16. So the run found no hole, but it is too small to show
that the fixed harness errs on fewer tasks than the frozen one did. The sets also differ: this one
holds tasks the eligibility rule had left out for their number of distinct patches, and 124 of its
186 candidates are wrong patches, where 540 of the first set's 1,016 were.

Before the freeze, this harness graded 17 tasks of the first set again, from the frozen run's
extracted inputs ([heldout2_freeze.txt](heldout2_freeze.txt), Checks), among them the six that
showed causes A, B, C, D and F, the two whose set-up defect was fixed (datastore-115, spanner-316)
and bigquery-66, whose runs read the real checkout in the frozen run. All 17 were graded, with 0
silent errors in the 1,143 verdicts of the reconstruction regimes, 0 in the 162 of the control
and no run that logged a read of the real checkout; on these tasks the frozen harness had graded
15, with 54 silent errors in 884 verdicts and 170 runs that read the real checkout. porespy-809
(hole E) was not graded again. This is not a held-out measurement, and the first set as a whole
has not been run again.

Besides the cases each fix leaves open, one class of hole, found after the fixes, was registered as
open in the freeze record before the run: a link to a directory that the checkout tracks is copied
only into the whole-repository control, so in the other regimes a run that uses a path through the
link, or lists the directory that holds it, can differ from the real run with no main-tier record; a
fix is written but not reviewed, and is not part of this harness. This run made no silent error, so
none came through such a link. The hole is open, as are the cases each fix leaves open (above, and
[Known holes](../docs/soundness.md#soundness-contract)).

## The same harness on the third held-out set

The harness frozen at `23638ed` ran again, unchanged, on one task from each of 145 repositories in
none of the earlier task lists, under a protocol committed before any of its tasks was built, run or
graded ([heldout3_protocol.md](heldout3_protocol.md); the freeze record,
[heldout3_freeze.txt](heldout3_freeze.txt), lists the earlier uses of their files). The run, from an
archive of `8002183` whose files matched the record's hashes: [heldout3_run.txt](heldout3_run.txt);
the protocol's questions, answered item by item: [heldout3_summary.md](heldout3_summary.md).

There was nothing to investigate. Of the 145 tasks, 123 were graded, with 649 candidate patches that
have a real verdict, 22 of which pass in the real repository. The 16 reconstruction regimes made 0
silent errors in 3,479 verdicts, in the 99 tasks given a verdict (exact 95% interval for the share
of tasks 0 to 3.66%), and the control 0 in 643 ([heldout3_silent.txt](heldout3_silent.txt)). No run
of any regime disagreed quietly with the real repository, the reference runs of the base and the
gold patch included, and no run logged a read of the real checkout
([heldout3_recount.txt](heldout3_recount.txt)), so the recheck ran no candidate again. So no silent
error came through a hole the freeze record registers as open. No task of the set tracks a link to a
directory, and `git apply` refuses 24 candidates, each for a binary part
([known_open_heldout3.json](known_open_heldout3.json)); every run that gave a verdict on one of them
gave the real one ([heldout3_summary.md](heldout3_summary.md)). The holes stay open, as above.
