# Held-out validation: protocol

Written and committed before any held-out task was run.

## Why

The harness was developed against the audit's 120 tasks. Every silent error the audit found was
traced to a cause, and the fixes were checked on those same tasks. A silent-error rate measured on
the tasks used to find and fix holes is optimistic. This run measures it on repositories that played
no part in developing the harness.

## Tasks

`results/heldout_tasks.json`: every task that `scripts/dyn_eligible.py` makes eligible and whose
repository is not among the audit's 120 (`results/audit_tasks.json`), one per repository, chosen with
the audit's own rule (`scripts/dyn_extract.py`'s `choose`). That gives 115 tasks from 115
repositories. They are the eligible tasks that ranked below the audit's: most have fewer distinct
agent patches (2 to 6 passing and 2 to 6 failing, against 6 and 6 for most audit tasks).

The static study, before this protocol (2026-12-09 and 2026-12-10), parsed the trajectories of
every task of `results/instances.json` whose repository it fetched (1,372 tasks), these 115 among
them: it compared the lines their agents witnessed with the base commit and with what the gold and
test patches change (`scripts/static_metrics.py`), and its numbers (`results/static_summary.json`)
count them. It built, ran and graded nothing. The freeze record (`results/heldout_freeze.txt`)
lists what else touched held-out data before the run.

Tasks are extracted with `python scripts/dyn_extract.py ELIGIBLE TASKS_HELDOUT/ --ids
results/heldout_tasks.json` and graded with the audit's command:
`python scripts/dyn_run.py TASKS_HELDOUT/ OUT_HELDOUT/ --workers 4 --timeout-scale 2`.
As in the audit, a task that does not install, or whose environment does not reproduce it (no
`FAIL_TO_PASS` test passes with the gold patch and fails on the base), is excluded and counted. So
is a task whose real base or gold run the harness stopped (at the timeout, or for a storm of
records), which the audit's harness would have graded whenever the outcomes before the stop still
made the task reproduce: such a run gives no verdict. The report counts these tasks apart from those
that do not reproduce (`dyn_run.py`'s `real_stopped`). So is an agent
patch that the real checkout cannot take (neither `git apply` nor `patch` applies it): it has no
real verdict to compare with, so no reconstruction grades it. So is an agent patch whose run in the
real checkout was stopped, at the timeout or by the storm guard, before every required test had an
outcome: it has no real verdict either. `dyn_run.py` records that run's rc in the candidate's record
(`rc`); the report grades a candidate whose record holds none, and says how many such candidates
there are. A task whose verifier footprint is degenerate (the traced run was stopped or killed, gave
no status for a required test that the plain run gave one, or ran its tests with nothing traced;
`dyn_run.py` lists the footprint in `footprint_degenerate`) is left out of the regimes built from
that footprint, and counted. A task that stops on a harness error, or whose test patch the real
checkout cannot take, is none of these: the report lists it by name as not covered by this protocol.
`dyn_run.py` writes a task's result when the task ends, so a task with no result was not run, is
still running, or was lost; the report lists every task of `results/heldout_tasks.json` that has
none. A task whose process dies before it finishes is recorded with stage `worker_died`, and
running the command again runs it again; such a record is no result, and the report lists the task
as not finished, with the tasks that have none.

## Harness

The harness is frozen at a commit recorded in `results/heldout_freeze.txt`, committed before the
run starts. Between freezing and reporting, no change is used for the held-out numbers to
`ghostrepo/`, to the scripts that extract and run the tasks (`scripts/common.py`,
`scripts/dyn_extract.py`, `scripts/dyn_run.py`), or to those that compute what is reported
(`scripts/analyze_dyn.py`, `scripts/dyn_silent.py`, `scripts/heldout_report.py`).

## Running

The run starts with no `OUT_HELDOUT/`. `TASKS_HELDOUT/` is extracted once, when the run starts, and
the hashes of its files are kept beside it; every later start of the run uses it as it is, after
checking them. `scripts/dyn_extract.py` keeps a task's trajectories in the dataset's order, so an
extraction of the same tasks again gives the same files. A run started again after it stopped first
deletes each result that does not parse (a file written just before the machine stops can come back
empty, and `dyn_run.py` takes any file there for a result), then runs the same command, which keeps
the other results and runs every task with none.

Fixed in advance, for failures of the machine rather than of the harness:

- A task left out because an install failed (stage `install`, or not reproducing after a reinstall
  that failed), whose install log in its result shows that a request to a package index or a
  download failed (refused, reset, timed out or answered with an HTTP error) or that the disk was
  full (`No space left on device`), is run once more, its result deleted first, after the run. The
  second result stands.
- The free disk space is logged every minute while the run lasts. If it falls below 1 GiB, every
  task that was running then (from its result's time and duration) is run once more, its result
  deleted first, once space is freed after the run. The second result stands.

The results list every task run more than once, with the reason, and its first result.

## What is reported

The same analysis as the audit's (`scripts/analyze_dyn.py`, `scripts/dyn_silent.py`), for every
regime. Fixed in advance as the primary measures:

1. silent errors of the abstaining grader, over all reconstruction regimes, and in `fp_both_funcs`;
2. the abstaining grader's coverage in `fp_both_funcs` and in `trace_f0`;
3. the strict grader's false-reject rate in `trace_f0`;
4. wrong patches accepted by the validated pipeline in `trace_f0`.

`scripts/heldout_report.py` computes them:
`python scripts/heldout_report.py OUT_HELDOUT/ --tasks results/heldout_tasks.json`. Under 3 and 4, a
candidate patch that the reconstruction cannot take (`patchfail`) is rejected, as a pipeline rejects
a patch it cannot apply, and so is a candidate whose run was stopped at the timeout or by the storm
guard (a run that has logged 1,000 core-tier records) before every required test had an outcome.
Under 1 and 2 neither gets a verdict, and neither does a run that touched the real checkout
(`leak`). A run stopped after every required test had an outcome (pytest reports the outcomes when
its session ends; the interpreter can then wait at exit for a thread a test left running) is graded
by its record. Stopped runs are counted apart from the abstentions on a main-tier record; coverage
(2) is the share of graded candidate runs given a verdict, so a stopped run lowers it.

Every rate the report gives (`scripts/heldout_report.py`: the four measures, and each regime's
silent-error rate) carries the audit's task-clustered interval (`boot_ci` in
`scripts/analyze_dyn.py`): the smallest interval that holds two 95% intervals. One is the percentile
bootstrap that resamples tasks whole, 2,000 times with seed 0 (for the pooled rate, a task with
every regime it was graded in). The other is the exact (Clopper-Pearson) interval with each task as
one trial and the rate times the number of tasks as the events. The share of tasks with a silent
error carries the exact interval, each task one trial, out of the tasks given a verdict, whose
number the report gives. The other numbers of `scripts/analyze_dyn.py` are given as in the audit:
its other rates carry the same interval, its selection-effect statistics a bootstrap that resamples
tasks (`boot_stat`), and its shares of tasks whose environment is valid, of the tests kept and of
the repository disclosed none.

The report also lists each regime the analysis leaves out of a task (one built from a degenerate
footprint), each run that touched the real checkout, the candidate runs that were stopped (per
regime), the candidates whose real run was stopped, the candidates whose record holds no rc of their
real run, the tasks whose real base or gold run was stopped, the tasks whose process died, the
listed tasks with no result, and the results of tasks the list does not hold, which it does not
grade.

Every silent error is listed and its cause investigated. A hole found here may be fixed afterwards,
but the held-out numbers stay those of the frozen harness; any re-run after a fix is reported
separately.

## Changes since the protocol was first committed

The protocol was first committed in `81b0877`; no held-out task had been run then, and none has
been run since. Reviews of the grading code changed what is reported as follows.

- A candidate patch the real checkout cannot take is left out (`46c1fcf`) and counted (`a12f118`).
- A candidate patch the reconstruction cannot take logs `patchfail`, a core-tier record, so it gets
  no verdict under 1 and 2 (`46c1fcf`), and it is rejected under 3 and 4 (`8c9ca07`). Before, every
  grader graded the program with the part of the patch that applied.
- The main tier, whose records withhold a verdict under 1 and 2, gained `pathgap` (`d749d60`: a
  path known to exist that the reconstruction does not make was probed, read, listed or run),
  `patchfail` (`46c1fcf`), `leak` (`8c9ca07`), and `gap_out` and `stub_out` (`2ec5147`: a gap or a
  stub import whose record the hooks could not write, read from the run's output; core tier, as the
  records they stand for). The any tier is the main tier with the same three kinds as before
  (`nomodule`, `nofile`, `extproc`), so it holds these too.
- A run that touched the real checkout (`leak`) gets no verdict under 1 and 2; before, it was graded.
  The report counts such runs.
- The silent-error rates (1) and the validated pipeline's false accepts (4) carry the audit's
  task-clustered interval, and the pooled rate resamples a task with every regime it was graded in.
  Before, they carried an exact interval that took every verdict as an independent trial.
- The task-clustered interval, which every rate of the report now carries, holds the exact interval
  with each task as one trial and the rate times the number of tasks as the events, as well as the
  percentile bootstrap's. Before, it was the bootstrap's alone, or the exact one when no task had
  an event or every unit was one. The bootstrap had zero width when every task had the same rate, and it
  narrowed when an event was found: on the audit's results, `trace_f0`'s 6 silent errors in 85
  verdicts, all in one of the 8 tasks with a verdict, had 0 to 21%, where no silent error in those
  tasks gives 0 to 37%. They now have 0 to 46%.
- The report accounts for every task attempted, by what became of it, and names those not covered
  by this protocol; before, it printed the count of each stage. It lists the regimes left out of a
  task (degenerate footprint), and `scripts/dyn_silent.py` lists their silent errors apart from the
  counted ones.
- A candidate run stopped at the timeout or by the storm guard before every required test had an
  outcome gets no verdict under 1 and 2 and is counted apart, and is rejected under 3 and 4. Before,
  it was graded by the outcomes it had, a test without one counting as not passed, so the abstaining
  grader answered it unless it had logged a main-tier record. A run stopped after every required
  test had an outcome is graded by its record, as before. A candidate whose real run was stopped
  before then is left out and counted; before, it was graded against a real fail. The report reads
  the real run's rc from the candidate's record, which `dyn_run.py` writes from `2ec5147` on, and
  counts the records without one; those candidates are graded.
- Given the task list (`--tasks`), the report lists the listed tasks that have no result and the
  results of tasks the list does not hold. Before, a task that left no result went unnoticed.
- A task whose real base or gold run was stopped is left out and counted (`2ec5147`), apart from
  the tasks that do not reproduce (`fd9015b`; from `2ec5147` until then the report listed it among
  them). Before, it was graded on the outcomes its runs had before the stop whenever those still
  made it reproduce (as a stopped base run, or a gold run stopped after a `FAIL_TO_PASS` test
  passed, could), and it did not reproduce otherwise.
- A footprint is degenerate also when its traced run was stopped or killed, or gave no status for a
  required test that the plain run gave one (`2ec5147`), and the report counts, per regime, the
  tasks it leaves out for a degenerate footprint (`68789fd`). Before, a footprint was degenerate only
  when its tests ran with nothing traced. `analyze_dyn.py` records that count per regime
  (`excluded_degenerate_footprint`) also for a regime it leaves with no task, which it dropped with
  nothing recorded before, and draws no figure when no regime has a task, where it failed before
  (`fd9015b`).
- A task whose process dies is recorded with stage `worker_died`, and the same command runs it again
  (`2ec5147`). Before, a worker that died left the run waiting for it. The report lists such a task
  as not finished, with the listed tasks that have no result (`fd9015b`); from `2ec5147` until
  then it took the record for a result, and listed the task as stopped on a harness error.
- More runs withhold a verdict under 1 and 2, with records of kinds the main tier already had
  (`fd9015b`): a directory whose entries are unknown (a path known only to exist that a file copied in
  below it made, or one an owner's listing named) is a package whose `__init__.py` is unknown, so a
  lookup of a name it lacks logs `undef` and asking for its file logs `nsinit`; an import that no
  finder could satisfy, at or below a path the reconstruction does not make or below a directory
  whose entries are unknown, logs `pathgap`; and a directory listed through a descriptor
  (`os.fwalk`) logs `dirgap` as one listed by path does, which the footprint now records too. Before,
  each of these could change a verdict with nothing logged.
- A directory that a verifier footprint knows only to exist (`dirs_exist`: one its run probed, or
  one in a directory it listed), that is not known whole and below which nothing is known, is
  unmade, as a directory whose entries are unknown is (`d7bfb2e`): a lookup on it as a package
  logs `undef` or `nsinit`, and a path missing or an import failing below it logs `pathgap`. Git
  tracks no empty directory, so the real one holds files the reconstruction does not know. Before,
  the build made it an empty directory, which imported as an empty namespace package with nothing
  logged, so a lookup or an import that the program caught could change a verdict silently. It
  reaches every footprint regime, `fp_both_funcs` among them.
- Fewer runs withhold a verdict under 1 and 2 where the real run cannot differ, and more where it
  can (`bde926b`). The verifier footprint records the paths its run touches that the tree (the
  checkout and the install's outputs) lacked when the run began: opened, probed, listed, made,
  removed, moved or entered, or not found by `os.lstat` or `os.access` (`known_absent`, kept with
  the footprint's tree facts). Nothing at or below one logs `pathgap`, and a package whose
  `__init__.py` is among them is not one whose `__init__.py` is unknown. A directory with an unknown
  `__init__.py` on `sys.path` logs `nsinit` once an import searches it, not at the next import of
  anything. In `fp_base_files` and `fp_gold_files` a directory with a file given whole below it is
  not unmade (3 directories of 2 development tasks). Before (at `d7bfb2e`), each of these could
  withhold a verdict where the real run cannot differ. A directory unmade because a footprint knows
  it only to exist stays so when a patch writes in it, so a path missing or an import failing below
  it still logs `pathgap`. Removing a directory whose entries are unknown, renaming another onto it
  or moving it logs `pathgap` (`shutil.rmtree`'s own removal does not), and so does an import caught
  below one though a part of its name looks like a test's (`test_*`, `conftest`, a module
  `tests.py`: none of these is a test file, `test_support` for one; only a directory named `tests`,
  `test` or `testing` is one), unless the module is below a test directory, whose files every
  reconstruction has whole. Before, each of these could change a verdict with nothing logged.
- More runs withhold a verdict under 1 and 2, with a record of a kind the main tier already had
  (`3c07292`): a directory that a candidate or the gold patch writes in, and that the
  reconstruction does not make, makes with its entries unknown, or holds as a name known only to
  exist, is one whose other entries are unknown after the patch too, so a path missing or an import
  failing below it logs `pathgap`, as it did before the patch. Before, the patch dropped it from the
  paths the reconstruction does not make: a caught import of a module the real directory holds
  logged only `nomodule` (any tier), and a probe of a file there nothing at the main tier, so either
  could change a verdict with nothing logged. A path the patch deletes or renames away is missing
  from the patched repository too, and a probe or a read that finds it missing logs no `pathgap`;
  before, one did below such a directory when the patch did not also write in it. On the
  development data a graded patch writes in such a directory in 14 of the smoke run's 1,547 trace
  and stitch runs and 8 of its 1,989 footprint-regime runs, and in 40 of out7's 9,282 and 135 of its
  11,934 (a static count). All but 123 of out7's 175 logged another main-tier record then, as did
  all but 9 of the smoke run's 22 (the same 9 runs, of one task), so those could lose no verdict.
  Re-run with `dyn_run.py` on `d7bfb2e` and on `3c07292`'s rule for such directories (none of
  their graded patches removes a path), the 8 tasks of the 123 gave the same verdict and records in
  all 1,904 of their regime runs, and the 123 kept their verdicts, each correct. The rule for
  removed paths can only drop a `pathgap` for a path the patched real repository lacks; 12 of out7's
  1,326 graded patches, in 4 tasks, remove a path.
- More runs withhold a verdict under 1 and 2, and a patch is applied to the reconstruction as the
  real checkout takes it (`378eb30`). A directory that a patch writes in whose entries are unknown
  is a package whose `__init__.py` is unknown whatever the patch put there (before, only where it
  put a module, so a directory the reconstruction did not make that a patch filled with data files
  alone imported as an empty namespace package, on which a lookup logged nothing), unless known to
  have none. A directory known whole stays whole when a patch writes in it (before, a file missing
  there became a `pathgap` after the patch). A directory a patch empties is removed, as `git apply`
  removes it: gone if it was known whole, otherwise unmade, so whether it is there is a gap (before,
  it stayed, and existed where the real one did not, with nothing logged; 8 of out7's 1,326 graded
  patches, all candidates of one task, and none of the smoke run's 221, empty a directory). A binary
  part deletes and creates its file, whose bytes stay unknown, so a read logs `datagap` (before, a
  file it created was missing: 16 of out7's graded patches, in 8 tasks, create 34 binary files, and
  1 of the smoke run's creates one, all with no binary data, which GNU `patch`, the fallback when
  `git apply` refuses a patch, creates empty in the real checkout). In disclosure on demand, an
  owner's answer that a directory has no `__init__.py` now holds for a patched run too (`ask_run.py`
  grades each candidate in a patched copy of the build), which the held-out run does not use.
- More runs withhold a verdict under 1 and 2 where the real run can differ; where it cannot, a read
  of a binary file a patch creates no longer withholds one, but a use of a path two levels below a
  directory the footprint's own run found missing newly did (fixed in the next bullet); and a patch
  is applied to the reconstruction as the real checkout takes it (`ceaced3`). Each
  directory above a path that a patch deletes or renames away and that holds nothing in the
  reconstruction (bytecode caches aside) is removed and unmade, known whole or not, and so is a name
  known only to exist that the patch shows to be a directory: whether it is there is a gap
  (`pathgap`), and the directory above it is no longer whole (listing it logs `dirgap`). `git
  apply` removes a directory it empties, but the real one may hold what the reconstruction never
  saw, or bytecode the install compiled there (a `setup.py` that imports its own package, as 8 of
  out7's 102 valid tasks have), which no regime copies. Before (at `378eb30`), a directory known
  whole was taken for gone, only the deepest emptied directory was removed, one whose only other
  entry was a name known only to exist stayed, and the directory above stayed whole, each with
  nothing logged. A path the verifier footprint's run found missing (`known_absent`) vouches for
  itself only: making, writing or entering a path there logs `pathgap` for the directory above it
  where the reconstruction lacks that directory and the real one may have it (revised in the next
  bullet), and the footprint records every tracked directory above what its run touched
  (`dirs_exist`). Before, such a write
  failed in the reconstruction with nothing logged. A binary part with no data (`Binary files ...
  differ`, which `git apply` refuses) is taken as GNU `patch` then takes it: a file it creates is
  made empty and known whole, one it renames is moved with its bytes, and one it changes is left as
  it is (before, each was a file of unknown bytes, so reading it logged `datagap` where the real run
  cannot differ, and a renamed one was made empty with nothing logged on a size check). Binary data
  (`GIT binary patch`) and copy parts are not applied (`patchfail`). A rename that changes nothing
  moves the file's bytes and what the reconstruction knows of it (before, it was rewritten as text,
  losing a CR, and a partial module was taken for whole), and an edit keeps the bytes of the lines
  it does not touch (before, it dropped their CRs). On the development data, the binary parts of
  graded patches are all new files with no data (34 files in 16 of out7's 1,326 graded patches,
  and 1 file of the smoke run's 221), 8 of out7's graded patches (candidates of one task) and none
  of the smoke run's empty a directory, and none has binary data, a copy part, or a binary rename
  or change.
- More runs withhold a verdict under 1 and 2 where the real run can differ, and fewer where it
  cannot (`46dd605`). A directory a patch empties whose `__init__.py` is unknown keeps it unknown if
  the test patch makes the directory again (before, a package holding only a subpackage the patch
  emptied was removed with it and, made again, imported as an empty namespace package, so a lookup
  on it logged nothing). A candidate's part on a path the test patch deletes is applied, so a
  directory both empty is gone (before, it stayed, empty). Parts the reconstruction does not apply
  fail the patch (`patchfail`): a part whose header git quoted (before, it was merged into the part
  before it) or that ends in a carriage return (GNU `patch` applies such a patch without the
  carriage returns; before, they were kept), a second part from the same old path (before, a copy
  followed by a change of its source was overwritten by it, so the copy was neither made nor
  refused), a rename between a path the test patch writes and one it does not (before, skipped
  whole), and a symbolic link or submodule (before, a link was written through). A file ends as the
  patch ends it (before, every file ended with a newline) and takes the mode the patch gives it,
  keeping its execute bit on a rename (before, no mode was set); a part that changes only the mode
  keeps what is known of the file, a rename with hunks moves the file's partial-module entry, a link
  the patch deletes is removed wherever it points, and a binary rename moves over a file already
  there (before, it failed the patch, which GNU `patch` takes). A verifier footprint discloses every
  tracked path its run used (entered, changed, moved or removed) and every one a successful
  `os.lstat` or `os.access` found (before, its own regime could lack them, so such a use or probe
  failed with nothing logged), and its known-absent path is the topmost one with nothing of the
  repository at or below it, so the directory above it, which a use there asks for, is one the real
  repository has (before, a use two levels below a missing directory logged `pathgap` in the
  footprint's own regime). Any use of a path at or below a known-absent one (making, writing,
  entering, removing, moving or linking it, changing its mode or times) asks for that directory;
  where the reconstruction lacks it and the real repository may have it, the record names the
  nearest path above that is known to exist and not made, or known only by name (the bullet above
  said making, writing or entering, and the directory above). Since `ceaced3`, a use of a directory
  a patch empties logs `pathgap` in the whole-repository control too, which the analysis counts
  there, as it counts `patchfail`: the control lacks the install's bytecode as well. On the
  development data, none of the graded patches of out7 (1,326) or of the smoke run (221) has a
  quoted or carriage-return header, a copy, a link, a submodule or a rename, or deletes or renames a
  path the test patch touches; 27 of out7's and 8 of the smoke run's leave a file without a final
  newline (39 and 17 files), with no silent error among the regime runs recorded for them; 3 of
  out7's create an executable file (agents' scripts that no test runs). How often a run uses a
  tracked path without opening or probing it cannot be counted from the stored footprints.
- More runs withhold a verdict under 1 and 2 where the real run can differ, and fewer where it
  cannot (`b3a7b85`). A verifier footprint holds whole every text file its run opened, probed (its
  size, mode or times) or used otherwise (moved, linked, changed or removed it); of the modules,
  those it opened as files or used otherwise, and those it ran no line of. Its regimes copy those
  files from the checkout, bytes and mode as they are: the footprint regimes disclose more than
  before, and the disclosure the report gives for them counts it. Before, a file its run used
  without opening it, or that a successful `os.lstat` or `os.access` found, was an empty,
  non-executable stand-in, so reading it after a rename, running it after a `chmod`, an `X_OK`
  check and `lstat`'s size and mode answered otherwise than the real checkout with nothing logged;
  and a file it opened was rebuilt from its lines, without carriage returns and with a final
  newline. A file known in part stays so under a name the run moves or links it to, and running it
  or naming it to a program other than a Python with the hooks logs `datagap` (before, nothing;
  both revised in the next bullet). A listing at or below a path the footprint's run found missing
  is no gap (before, `dirgap`; revised in the next bullet). A directory known whole whose child
  directory a patch empties keeps that knowledge (before, made again, it was a package whose
  `__init__.py` is unknown). The whole-repository control has tracked links to directories (before,
  it lacked them). `ghostrepo footprint` takes the repository for the tree before the run; the
  held-out run does not use it. On the development data, no stored footprint holds a file that only
  a use or an `lstat` disclosed; 11 of the 52 non-Python files the footprints opened lack a final
  newline (6 of 119 tasks), all read by parsers that ignore it.
- More runs withhold a verdict under 1 and 2 where the real run can differ, and fewer where it
  cannot (`02adb88`, `0e8d716`, `636c8d6`, `924183a`); and the footprint regimes give the files they make the
  checkout's execute bits (`8f9b81f`; before, a module held as a stub or in part was not
  executable). A file known in part is followed by its device and inode, in the process that moves
  or links it, wherever it goes and while it is what is there: a move counts once its call returns
  (a rename or link that fails onto a name leaves what was there), a link made to such a file is
  followed by a program that reads through it, and a name the run writes anew or removes is
  cleared (before, `b3a7b85` followed names: moved out of the repository or read through a renamed
  directory it logged nothing, and a failed move or a name written anew still counted). A module
  whose top-level code is incomplete logs `datagap` when it is run as a program (`python f.py`,
  `python -m`, `runpy`) or renamed (before, it ran with its gaps unlogged). A program other than a
  Python with the hooks logs `datagap` where its words, as far as the hooks know it, name a file
  known in part it reads, or a directory holding one it reads below: not for a program that uses
  only the name (`rm`, `touch`, `chmod`, `ln -s`; before, `datagap`), an option's value (`cut -d
  /`) or a copy's destination; and now for `.` and `source`, an input redirect, a shell's `-c`
  arguments, `env -C`, `make`'s makefile, `chmod --reference`, `git check-ignore`, and the words a
  pattern, a command substitution or a `for` loop gives (before, nothing). A listing at or below a
  path the footprint's run found missing is no gap until a process of the run renames a directory
  of the repository that may hold what the reconstruction lacks, or starts a program that may put
  such a thing there unseen (`mv` of one, `xargs`, `cpio`, `find -exec`, `awk`, `sed`, `make`, a
  shell script run from a file, a program the hooks do not know); from then on it logs `dirgap`
  (before, `b3a7b85` never logged one there). A directory a shell pattern lists in a footprint's
  run is one the footprint holds whole, as one its run listed. `ghostrepo build` writes a file's
  bytes and execute bit where the world carries them, `ghostrepo footprint` copies what its run
  reads to disk before a patch can change it, and `ghostrepo grade` reads a patch as `git apply`
  does; the held-out run uses none of them.
  Since `636c8d6`, a name the run wrote anew or removed keeps the file it held, so a file known in
  part that another process puts back there is known in part again; a directory counts as made by
  the run only where the reconstruction cannot lack it (so a listing of one the checkout may hold
  is checked); the shell reader reads a command substitution where it runs, gives a subshell its
  own scope, follows `cd` into a directory made fresh, `cd ~` and `cd -`, and takes a word unknown
  only because of a variable that `read` set or a loop over a command's output gave to name any
  file below its literal directory; files named by option values (`tar -X`, `git config -f`,
  `xargs -a`) and directories given to `patch -d` or a compiler's `-I` are read, and so is the
  directory above the root by a program that reads all below it; and `git` where no repository is,
  a version probe and `find -exec rm` neither read anything nor end the listing exemption (before,
  each of these logged nothing where the real run can differ, or logged where it cannot). Since
  `924183a`, a write of a file known in part is followed once it takes place in every regime
  (before, in a regime with a directory known to exist and nothing in it known, the hooks' own
  frame lookups undid it first, so a file the run wrote and read back logged `datagap`), and a file
  made again where nothing was is the run's own; the shell reader returns where the line was from
  a directory made fresh by a way back it cannot evaluate, reads a substitution after a `cd` that
  may not take place where the line was too, scopes a `case` in a subshell, and takes no repository
  to be missing after a program that ran earlier in the line; `find -exec rm` reads nothing, and a
  loop over plain words reads only those words (before, each of these logged nothing where the
  real run can differ, or logged where it cannot). On the 17 development tasks of the smoke run,
  the harness at `924183a` gives the same verdict as at `e532eb4` in each of the 4,046 runs of the
  regimes (17 regimes, each with 204 candidates and the tasks' base and gold runs), with the same
  kinds of main-tier record; the test outcomes differ in 2 runs, of one candidate's retry test
  (failed in `fp_base` and `fp_gold` at `e532eb4`, passed at `924183a`, as in the control; the
  candidate fails either way). The abstaining grader gives the same 1,273 verdicts in the
  reconstructions at both commits, none of them a silent error. `ghostrepo/`, `scripts/dyn_run.py`
  and `scripts/common.py` are the same at the freeze as at `924183a`.
- The report grades only the tasks of the list it is given (`--tasks`) and lists the results of any
  other task as not graded (before, it graded them with the listed ones); it gives the number of
  tasks given a verdict that each share of tasks with a silent error is out of, and lists by name
  each run that touched the real checkout and each candidate whose record holds no rc of its real
  run (before, it counted them); and `scripts/dyn_silent.py` names the run of each such touch it
  lists (`148c096`). `scripts/dyn_extract.py` keeps a task's trajectories in the dataset's order, by
  file and then by row (`148c096`). Before, it kept the order its queries and worker processes
  happened to give, which two extractions of the same tasks need not share, and `dyn_run.py` draws
  the trace sources by their position and the candidates after them. On the 17 tasks of the smoke
  run, two extractions now give the same files, holding the same trajectories as the extraction the
  smoke runs used, in another order in 1 task.
