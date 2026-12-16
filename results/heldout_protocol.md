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
is a task whose real base or gold run the harness stopped (at the timeout, or for a storm of
records), which the audit's harness would have graded: such a run gives no verdict. So is an agent
patch that the real checkout cannot take (neither `git apply` nor `patch` applies it): it has no
real verdict to compare with, so no reconstruction grades it. A task whose verifier footprint is
degenerate (the traced run was stopped or killed, gave no status for a required test that the plain
run gave one, or ran its tests with nothing traced; `dyn_run.py` lists the footprint in
`footprint_degenerate`) is left out of the regimes built from that footprint, and counted
(`scripts/heldout_report.py`). A task whose process dies before it finishes is recorded with stage
`worker_died`, and running the command again runs it again.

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

Every silent error is listed and its cause investigated. A hole found here may be fixed afterwards,
but the held-out numbers stay those of the frozen harness; any re-run after a fix is reported
separately.
