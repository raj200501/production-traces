# Third held-out set: protocol

Written and committed before any task of this set was built, run or graded.

## Why

The second held-out set ([heldout2_protocol.md](heldout2_protocol.md)) measured the fixed harness on
29 graded tasks: no silent error in 1,112 verdicts of the reconstruction regimes. With each task one
trial, a zero on the 28 tasks given a verdict puts the share of tasks with a silent error below 12.3%
(the upper end of the exact 95% interval), which does not exclude the 7% the frozen harness showed on
the first set.

That 7% was false rejections. 85 of the first set's 86 silent errors rejected a correct patch, in 6 of
its 7 tasks; its false accepts were 1 task in 96. The same holes made the reconstruction quietly
reject the gold patch, the one patch known to be correct, in 7 of the 98 tasks with a gold verdict
(7.1%; `scripts/recount_dyn.py`, by task), all 7 in runs out of sample (item 4).

This set grades 145 tasks, one from each of 145 repositories new to the study, against the second
set's 32 (29 graded). In 140 of them no agent patch passes, by the dataset's labels: their candidates
are wrong patches, so a silent error on a candidate can only be a false accept, a reward for a wrong
answer. This set therefore bounds false accepts on candidates, and measures false rejections through
the gold patch, which every regime grades in every task, and through its 5 tasks whose agent patches
pass. Item 5 below fixes in advance how the question is answered.

The earlier sets' trace regimes were also built from failed attempts (`trace_f0`, `trace_f1`) and
graded wrong patches as well as right ones, but only in tasks some agent solved. The regimes built
from traces alone gave almost no verdicts there: `trace_f0` gave none in 1,016 candidate runs on the
first set and none in 186 on the second, and 28 of the second set's 1,112 verdicts came from the trace
and stitch regimes; the rest came from the `fp_*` regimes, built from footprints of the real
checkout's base and gold runs (`fp_base+trace_f0` adds the `f0` trace). This set's verdicts are
expected to come mostly from those footprint regimes. `scripts/recount_dyn.py` prints the verdicts,
the silent false accepts and rejects and the tasks with a verdict pooled over `trace_*` and
`stitch_*`, and apart over `fp_*`; these must equal the sums of `scripts/dyn_table.py`'s rows.

## Tasks

`results/heldout3_tasks.json`, written by `python scripts/heldout3_tasks.py
results/heldout3_tasks.json`: every task whose repository was fetched and is in none of
`results/audit_tasks.json`, `results/heldout_tasks.json` and `results/heldout2_tasks.json`, that meets
`scripts/dyn_eligible.py`'s rules on the task (its `FAIL_TO_PASS` tests named with `::`, test and gold
patches that change only `.py` files, created in 2019 or later, at most 400 `PASS_TO_PASS` tests), and
that has at least one distinct non-empty agent patch, of either outcome; one per repository, chosen
with `scripts/dyn_extract.py`'s `choose`. 151 tasks qualify, from 145 repositories, and the list holds
145, one from each. By the dataset's labels, in 140 of them no distinct agent patch passes (105 of the
140 have 7 or more distinct failing patches; the candidate draw takes up to 6) and in 5 none fails; no
task has both. 141 come from the dataset's population stratum and 4 from its mixed stratum
(`results/instances.json`). The selection counts a patch as non-empty when it has any character;
`scripts/dyn_extract.py` gives a trajectory a patch only if it is not blank. A task whose agent
patches all prove blank stays in the list, graded with no candidate and no trace regime, and is listed
as such.

The held-out unit is the repository, by exact name. 15 of the 145 repositories share their owner with
a repository of an earlier list, and some depend on one (the freeze record lists them, under related);
every measure of item 5 is also given without those 15 tasks. Held out means that no task of the set
was built, run or graded before the run, not that no file of its repositories was read: earlier tests
of the ghost-file builder and a check of the parser read files of at least 46 of these repositories
(the freeze record's disclosures, items 2, 3 and 6, and its list touched), and every measure of item 5
is also given without those 46 tasks.

The list is in an order drawn by Python's `random.Random`, seeded with `heldout3`, after the choice.
`scripts/dyn_extract.py` writes the tasks in the list's order to its `order.json`, and
`scripts/dyn_run.py` starts them in that order, so a run that stops before its end has graded the
first tasks of a random order of the set, less those still running.

The static study parsed these tasks' trajectories and read files of their repositories at the base
commit, as it did for the earlier sets (`results/instances.json`; the first protocol's Tasks section).
The freeze record (`results/heldout3_freeze.txt`) lists the other uses of the set's tasks and
repositories before the run that a search found, and says where the search looked.

Tasks are extracted with `python scripts/dyn_extract.py results/heldout3_tasks.json TASKS_HELDOUT3/
--ids results/heldout3_tasks.json` (with `--ids` its first argument is read but not used) and graded
with `python scripts/dyn_run.py TASKS_HELDOUT3/ OUT_HELDOUT3/ --workers 4 --timeout-scale 2`, both run
by `scripts/heldout3_run.sh`, which checks the conditions of the Harness section first. Every rule of
the first protocol's Tasks and Running sections applies as written there (what is left out and
counted, what is run once more after a failure of the machine, and how a run that stopped starts
again), and so do the second protocol's rules for the runs made again (`--recheck 3`, dyn_run's
default) and for counting the disagreements they settle as nondeterministic ground truth or as draws
of the reconstruction. The candidates for a run made once more are found with
`scripts/heldout_rules.py` from the install logs and the disk log, and confirmed by hand.

A regime is built only from what the task has. A task with no passing agent patch has no passing
trace, so no `trace_s0`; one with no failing agent patch has no `trace_f0`, `trace_f0_files`,
`trace_f0_facts`, `trace_f1` or `fp_base+trace_f0`; `trace_f1` needs two failed trajectories with a
patch that is not blank. The number of tasks each regime has is reported (`scripts/dyn_table.py`), and
so are the regimes left out of a task (`scripts/heldout_report.py`).

No task, candidate or regime is left out, and no run is made again, except for the reasons of the
first protocol's Tasks and Running sections, the second protocol's runs made again, and these, which
the frozen harness applies (docs/method.md): a task whose real base or gold run read the real checkout
(`real_leak`) is left out and counted; a candidate whose real run read it has no real verdict and is
left out and counted (`n_candidates_real_leak`); a regime built from a footprint whose run could not
see what C code or another program read (`footprint_atime` false) is left out of that task and counted
(`excluded_atime_footprint`); a regime built from a footprint whose traced run read the real checkout
is left out as degenerate (dyn_run's `footprint_degenerate`, which also covers the first protocol's
three cases) and counted. The second protocol's runs made again include the base and gold pair, run
twice more when the real runs do not tell base from gold. The report lists each by name.

The run is meant to grade every task of the list. After a stop it is started again with the same
command, until every task has a result or until 2026-12-31 00:00 UTC, whichever comes first. Until
then nothing of this set's results is read or analysed beyond the line `scripts/dyn_run.py` prints
when a task ends (its name, stage and duration), the run's log and the disk log; a decision to stop
early is written in the run's log, with its reason, before any result is read; the check of a restart
that each result parses is not a reading. If the results are lost with the machine before anyone has
read them, the run starts again from the beginning, with the same commands and freeze record, on a
machine that meets the Harness section's conditions, from a fresh extraction, and the report says so.
A run that ends at the deadline is reported over the tasks that have a result, and every other task is
listed as not run.

## Harness

The harness is the second set's, frozen at `23638ed`. `results/heldout3_freeze.txt`, committed before
the run starts, records the harness commit, the commit that adds this protocol, and the sha256 of
every file of the harness and of the scripts that choose, extract, run and report; the run uses an
archive of the commit that adds the record, and its log prints that commit's id. Every file the second
set's record lists, other than that set's own task list, protocol and selection script, has the hash
it has there, and so does the second record itself.

The two sets are pooled only if this run also uses the second run's interpreters (harness Python
3.13.18; task Python CPython 3.9.25, managed by uv 0.11.32), the harness's settings at their defaults
(none of `GHOST_PY`, `GHOST_EXCLUDE_NEWER`, `GHOST_UV` or `GHOST_KEEP` set, nor any of uv's settings
for where and as of when it resolves packages: `UV_INDEX_URL`, `UV_EXTRA_INDEX_URL`,
`UV_DEFAULT_INDEX`, `UV_INDEX`, `UV_EXCLUDE_NEWER`, `UV_FIND_LINKS`) and the same dataset files (their
sha256 in the record). `scripts/heldout3_run.sh` checks all of these before it starts, stops if one
differs, and logs the names of the `GHOST_`, `UV_` and `PIP_` variables that are set. Each task's
result records the interpreter it ran on, and the pooled report must show no mixed-interpreter
warning.

Two changes to grading that an audit proposed before this protocol was committed are not made, so that
the set measures the harness the second set measured: comparing a candidate's context lines with what
a reconstruction knows at their positions, and refusing a patch that edits a reconstruction's filler.
The record lists both among the holes known before the run; a silent error that comes from one is
counted like any other. Every candidate is a patch an agent wrote in the real repository: the set
measures grading in a reconstruction, not patches written inside one, as an agent trained there would
write them.

As in the earlier protocols, between freezing and reporting no change is used for this set's numbers
to `ghostrepo/`, to the scripts that choose, extract and run the tasks (`scripts/heldout3_tasks.py`,
`scripts/dyn_eligible.py`, `scripts/common.py`, `scripts/dyn_extract.py`, `scripts/dyn_run.py`), or to
those that compute what is reported (`scripts/analyze_dyn.py`, `scripts/dyn_silent.py`,
`scripts/dyn_table.py`, `scripts/heldout_report.py`, `scripts/recount_dyn.py`,
`scripts/heldout_rules.py`).

## What is reported

1. `python scripts/heldout_report.py OUT_HELDOUT2/ OUT_HELDOUT3/ --tasks results/heldout2_tasks.json
   results/heldout3_tasks.json`, OUT_HELDOUT2 unpacked from `results/data/dyn_heldout2.tar.gz`: the
   first protocol's measures on this set beside the second set's; the table of every regime
   (`scripts/analyze_dyn.py`, `scripts/dyn_table.py`) and every silent error
   (`scripts/dyn_silent.py`). `python -I scripts/recount_dyn.py OUT_HELDOUT3/
   results/heldout3_tasks.json`, which shares no code with the harness or its analysis, must give the
   same counts; a difference is reported and explained. In this set, by the dataset's labels, measure
   3 (the strict grader's false rejects in `trace_f0`) has no passing candidate: the tasks with only
   failing patches have only candidates labelled failing, and those with only passing patches have no
   failed trace. Its denominator is the candidates labelled failing that pass in the real repository
   (8 of 549 on the first set, 0 of 124 on the second); it is reported with its counts, is undefined
   (printed nan) if there is none, and is not compared with the earlier sets' rate. Measure 2
   (coverage) is also given by the real verdict (`analyze_dyn.py`'s `abstain_coverage_pos` and
   `abstain_coverage_neg`), for this set and the second.
2. The second and third sets pooled. OUT_POOLED/ holds the 32 `*.json` results of
   `results/data/dyn_heldout2.tar.gz` and the `*.json` results of OUT_HELDOUT3/ (no task is in both
   lists); POOLED.json is `results/heldout2_tasks.json`'s records followed by
   `results/heldout3_tasks.json`'s. `python scripts/heldout_report.py OUT_POOLED/ --tasks POOLED.json`
   and `python -I scripts/recount_dyn.py OUT_POOLED/ POOLED.json` must give the same counts.
3. Every silent error is listed and its cause investigated, as in the earlier runs. One that comes
   through a hole the freeze record registers as open is counted like every other silent error, in
   every measure, interval and pooled figure, and is also listed as that hole's, with the evidence
   that it came through it. A hole found here may be fixed afterwards, but this set's numbers stay
   those of this harness; any run after a fix is reported separately. No silent error is set apart
   from any measure for its cause; the only quiet disagreements not counted are the second protocol's
   draws of the reconstruction and nondeterministic ground truth.
4. Not a measure of the earlier protocols, and reported beside them, for this set and, from their
   committed raw results, for the development, first and second runs: the reference runs. In every
   regime the reconstruction also runs the unpatched base and the gold patch. `python -I
   scripts/recount_dyn.py` gives, for each, per regime and pooled over the reconstruction regimes, the
   runs, stopped runs, abstentions, verdicts and quiet disagreements, and lists each quiet
   disagreement: a verdict that differs from the real repository's for the same patch, in a run that
   logged no main-tier record. A quiet rejection of the gold patch is a reconstruction in which the
   known fix fails with nothing to say so; a quiet acceptance of the base is one in which the
   unpatched code passes. `control_full` is reported apart, and a regime left out of a task (its
   footprint degenerate, or one whose reads by C code or other programs did not show in access times)
   counts nothing. A quiet disagreement is a verdict that differs from the real repository's for the
   same patch, in a run that logged no main-tier record and was not stopped before every required test
   had an outcome; `analyze_dyn.py`'s `n_gold_wrong_silent` and `n_base_wrong_silent` must equal the
   quiet counts (the verdict counts have no second implementation). Each footprint is traced from the
   real checkout's run of the base or the gold patch: in `fp_base`, `fp_base+trace_f0`,
   `fp_base_funcs` and `fp_base_files` the base is the program whose traced run gave the footprint, in
   `fp_gold` and `fp_gold_files` the gold, and in `fp_both`, `fp_both_funcs` and
   `fp_both_funcs_nofacts` both; the counts are also given over the other runs alone (out of sample).
   `scripts/dyn_run.py` makes no reconstruction run of the base or the gold again (its rechecks are of
   candidates; only the real pair is run again, at validation), so a quiet disagreement of theirs may
   come from a test whose outcome varies: each one is investigated as a silent error is (item 3), and
   one traced to such a test still counts, in item 5 too, and is listed with its cause.
5. Fixed in advance as this set's answer to the question of the Why: by task, each task one trial,
   over the reconstruction regimes, with the exact 95% interval (`scripts/recount_dyn.py`, by task):
   (a) the tasks with a silent false accept, out of the tasks with a verdict on a candidate the real
   repository fails; (b) the tasks with a silent false reject, out of the tasks with a verdict on a
   candidate it passes; (c) the tasks with a quiet rejection of the gold patch, out of the tasks with
   a gold verdict, over the gold runs out of sample (item 4: not `fp_gold`, `fp_gold_files` or
   `fp_both*`, where the gold is the program whose traced run gave the footprint), with (c) over all
   the reconstruction regimes beside it. The verdicts are the real repository's, not the dataset's
   labels (8 of the first set's 549 candidates labelled failing passed in the real repository). Each
   is computed on this set, on the second and third sets pooled (item 2), and, from their committed
   raw results, on the first set (1/96, 6/97, 7/98 out of sample and over all regimes) and the second
   (0/28 each); and on this set and the pooled sets once more without the 15 tasks whose repository
   shares its owner with an earlier list's, and once more without the tasks whose repository's files
   an earlier test of the builder is known to have read (this set's 46 of the record's list touched;
   for the pooled sets also the second set's 7: Sceptre/sceptre, hhursev/recipe-scrapers,
   jmcnamara/XlsxWriter, marcosschroh/dataclasses-avroschema, python-lsp/python-lsp-server,
   reframe-hpc/reframe, titipata/pubmed_parser), with `python -I scripts/recount_dyn.py ... --without
   results/heldout3_cuts.json` (`scripts/heldout3_cuts.py` writes the two lists). The first set's rate
   is taken as excluded if the upper end of the exact 95% interval of (c), out of sample, on this set
   is below 7.1% (the first set's 7/98); the cuts and the pooled sets are reported beside it and
   decide nothing, and so does a one-sided Fisher exact test of this set's (c), out of sample, against
   the first set's 7/98, which takes both as samples (computed from the four counts). (b) is reported
   and decides nothing: its few tasks bound little. (a) bounds the rewards for wrong answers. Measure
   1's share of tasks with any silent error, on this set or pooled, is reported but not compared with
   the 7%. The verdicts and silent errors of the trace and stitch regimes (`trace_*`, `stitch_*`) are
   given apart from those of the `fp_*` regimes.
6. Exploratory, and changing no other number: the candidate runs whose abstention rests only on
   pytest's fixture probe (`scripts/recount_dyn.py`). Before 8.4, pytest looks up
   `_pytestfixturefunction` on every attribute of a test module while it collects fixtures; a partial
   module logs that lookup as undef, and the abstaining grader abstains. On the earlier runs' raw
   results 419 candidate runs abstained for that lookup alone, with all their records known, and the
   verdicts they would have had all agree with the real ones (development 226, first set 174, second
   19; 79 more are undecided, their records not all known). This set gives the same count, and how
   many of those verdicts would differ from the real one: a test, out of sample, of a grader that
   ignores that one lookup.
