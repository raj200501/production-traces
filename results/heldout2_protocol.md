# Second held-out set: protocol

Written and committed before any task of this set was built, run or graded.

## Why

The first held-out run ([heldout_protocol.md](heldout_protocol.md)) measured the frozen harness on
100 repositories that played no part in its development, and found five holes
([heldout_causes.md](heldout_causes.md)). They were fixed after that run. Running the first set
again after the fixes shows whether they close the holes on the tasks that showed them, and what
they cost in coverage; it is not a held-out measurement. This set measures the fixed harness on
repositories that neither its development, the first held-out run nor the fixes used.

## Tasks

`results/heldout2_tasks.json`, written by `python scripts/heldout2_tasks.py
results/heldout2_tasks.json`: the tasks that `scripts/dyn_eligible.py`'s rule would admit if it asked
for one distinct non-empty passing and one failing agent patch instead of two of each, that lack two
of one kind (so the rule left them out), and whose repository is in neither
`results/audit_tasks.json` nor `results/heldout_tasks.json`; one per repository, chosen with
`scripts/dyn_extract.py`'s `choose`. That gives 32 tasks from 32 repositories, which the eligibility
rule had left out only for their number of distinct patches. In 21 a single distinct patch passes
and 19 to 48 fail; in 9 a single one fails and 3 to 9 pass; in 2 there is one of each. The candidate
draw takes up to 6 of each kind, so about two thirds of this set's candidates are wrong patches,
where the first set's were about half.

The static study parsed these tasks' trajectories, as it did the first set's
(`results/instances.json`; the first protocol's Tasks section). No other part of the work built, ran
or graded them, or read their repositories, before this protocol: no file of this repository other
than `results/instances.json` names them.

Tasks are extracted with `python scripts/dyn_extract.py ELIGIBLE TASKS_HELDOUT2/ --ids
results/heldout2_tasks.json` and graded with `python scripts/dyn_run.py TASKS_HELDOUT2/
OUT_HELDOUT2/ --workers 4 --timeout-scale 2`. Every rule of the first protocol's Tasks and Running
sections applies as written there: what is left out and counted, what is run once more after a
failure of the machine, and how a run that stopped starts again.

Unlike the first run's harness, this one runs a test again before it counts what one run of it says
(`--recheck 3`, dyn_run's default). A base and gold pair that does not tell base from gold is run
twice more before the environment is rebuilt or the task found not to reproduce. A candidate whose
verdict in a reconstruction differs from its real one with no main-tier record is run three more
times there and three more times in the real checkout. Such a disagreement is counted apart from the
silent errors only if most runs of the reconstruction gave the verdict most real runs gave: as
nondeterministic ground truth if the real verdict varied, or as a draw of the reconstruction if only
the reconstruction's varied and none of its runs made again logged a main-tier record. Every other
one is a silent error. A candidate whose real runs did not mostly give the verdict of the one graded
has no real verdict: like one whose real run was stopped, it is left out and counted. These counts
are reported next to the silent errors.

## Harness

The harness is frozen at a commit recorded in `results/heldout2_freeze.txt`, committed before the
run starts: the first run's harness with the fixes of its holes, each checked by regression tests,
by replays of the runs that showed it and by a run of the first set's tasks that showed them. As in
the first protocol, between freezing and reporting no change is used for this set's numbers to
`ghostrepo/`, to the scripts that choose, extract and run the tasks (`scripts/heldout2_tasks.py`,
`scripts/dyn_eligible.py`, `scripts/common.py`, `scripts/dyn_extract.py`, `scripts/dyn_run.py`), or
to those that compute what is reported (`scripts/analyze_dyn.py`, `scripts/dyn_silent.py`,
`scripts/dyn_table.py`, `scripts/heldout_report.py`).

## What is reported

`python scripts/heldout_report.py OUT_HELDOUT2/ --tasks results/heldout2_tasks.json`, the table of
every regime (`scripts/analyze_dyn.py`, `scripts/dyn_table.py`) and every silent error
(`scripts/dyn_silent.py`), beside the first held-out run's numbers. Every silent error is listed and
its cause investigated, as in the first run. A hole found here may be fixed afterwards, but this
set's numbers stay those of the frozen harness; any run after a fix is reported separately.
