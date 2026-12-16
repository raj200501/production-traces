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

Tasks are extracted with `python scripts/dyn_extract.py ELIGIBLE TASKS_HELDOUT/ --ids
results/heldout_tasks.json` and graded with the audit's command:
`python scripts/dyn_run.py TASKS_HELDOUT/ OUT_HELDOUT/ --workers 4 --timeout-scale 2`.
As in the audit, a task that does not install, or whose environment does not reproduce it (no
`FAIL_TO_PASS` test passes with the gold patch and fails on the base), is excluded and counted. So
is an agent patch that the real checkout cannot take (neither `git apply` nor `patch` applies it):
it has no real verdict to compare with, so no reconstruction grades it. So is an agent patch whose
run in the real checkout was stopped, at the timeout or by the storm guard (`dyn_run.py` records
that run's rc in the candidate's record): it has no real verdict either. A task that stops on a
harness error, or whose test patch the real checkout cannot take, is none of these: the report
lists it by name as not covered by this protocol. `dyn_run.py` writes a task's result when the task
ends, so a task with no result was not run, is still running, or was lost (a worker killed
mid-task); the report lists every task of `results/heldout_tasks.json` that has none.

## Harness

The harness is frozen at a commit recorded in `results/heldout_freeze.txt`, committed before the
run starts. Between freezing and reporting, no change to `ghostrepo/` or `scripts/dyn_run.py` is
used for the held-out numbers.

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
guard (a run that has logged 1,000 core-tier records), which gave no test outcome. Under 1 and 2
neither gets a verdict, and neither does a run that touched the real checkout (`leak`). Stopped runs
are counted apart from the abstentions on a main-tier record; coverage (2) is the share of graded
candidate runs given a verdict, so a stopped run lowers it. Every rate carries the audit's
task-clustered interval; the share of tasks with a silent error carries the exact one, each task one
trial. The report also lists each regime the analysis leaves out of a task (one built from a
degenerate footprint), each run that touched the real checkout, the candidate runs that were stopped
(per regime), the candidates whose real run was stopped, and the listed tasks with no result.

Every silent error is listed and its cause investigated. A hole found here may be fixed afterwards,
but the held-out numbers stay those of the frozen harness; any re-run after a fix is reported
separately.

## Changes since the protocol was first committed

The protocol was first committed in `81b0877`; no held-out task had been run then, and none has
been run since. Reviews of the grading code changed what is reported as follows.

- A candidate patch the real checkout cannot take is left out and counted (`a12f118`).
- A candidate patch the reconstruction cannot take (`patchfail`) is rejected under 3 and 4 and gets
  no verdict under 1 and 2. Before, 3 and 4 graded the program with the part of the patch that
  applied.
- A run that touched the real checkout (`leak`) gets no verdict under 1 and 2; before, it was graded.
  The report counts such runs.
- The silent-error rates (1) and the validated pipeline's false accepts (4) carry the audit's
  task-clustered interval, and the pooled rate resamples a task with every regime it was graded in.
  Before, they carried an exact interval that took every verdict as an independent trial. When every
  task has the same rate, the interval is the exact one with each task as one trial, as it already
  was when no task has an event; before, it had zero width.
- The report accounts for every task attempted, by what became of it, and names those not covered
  by this protocol; before, it printed the count of each stage. It lists the regimes left out of a
  task (degenerate footprint), and `scripts/dyn_silent.py` lists their silent errors apart from the
  counted ones.
- A candidate run stopped at the timeout or by the storm guard gets no verdict under 1 and 2 and is
  counted apart, and is rejected under 3 and 4. Before, it was graded as a run in which no test
  passed, so the abstaining grader answered it unless it had logged a main-tier record. A candidate
  whose real run was stopped is left out and counted; before, it was graded against a real fail.
- Given the task list (`--tasks`), the report lists the listed tasks that have no result and the
  results of tasks the list does not hold. Before, a task that left no result went unnoticed.
