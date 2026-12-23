# Results

Part of [Ghost repos](../README.md). This page holds the study's result in full: what one failed
trace and what the owner discloses each give a grader, the table of the four runs on the development
tasks and the first two held-out sets with every footnote, how those runs were measured, the second
set's figure, where the first set's silent errors came from, and how completing a trace with an LLM
agent compared. That text was the README's (at `0d22afc`), moved here with its words unchanged and
its links fixed, and a note dated 2026-12-23 adds the third held-out set where it changes a
conclusion. The section [the third held-out set](#the-third-held-out-set) gives that set's table
beside the second's and what it shows; its full report is
[heldout3_summary.md](../results/heldout3_summary.md). The last,
[the documents and results files](#the-documents-and-results-files), is the README's list of
documents, moved here too. The terms are in the [glossary](glossary.md).

**Result.** From one failed trace alone the grader gave almost no verdicts on the held-out sets: in
`trace_f0` it answered none of the first two sets' 1,202 candidate patches, and 16 of the third
set's 630, in 3 of its 118 tasks. What makes it answer is the
repository's owner, not the trace. The function-grain footprint regimes are rebuilt from the source
of every function the tests execute in the real repository, and every other file they open, whole
(the verifier footprint: on the base commit, `fp_base_funcs`; on the base and with the gold patch,
`fp_both_funcs`), a median 44-55% of the held-out repositories' Python source outside the tests,
plus static facts about the lines they still hide, and they hold no line of any trace.
`fp_both_funcs` answered 80% of held-out set 1's candidates, 88% of set 2's ¹ and 66% of set 3's,
`fp_base_funcs` 77%, 82% ¹ and 65%. Whole files instead of functions (`fp_base_files`) answered
95%, 99% ¹ and 76%, at a median 79%, 77% and 75% of that source, with 6 silent errors in 963
verdicts on set 1 and none in 177 on set 2 or in 494 on set 3. Among the candidates `fp_both_funcs`
answers, the share of correct patches is within 2.3 points of the share among all candidates in
every run; with the line-grain footprint (`fp_base`) it is 5 to 11 points lower on the first three
runs, and 2.6 points higher on set 3, where 3.4% of the candidates are correct
([selection effect](../results/selection_effect.md)).

Every run, real and rebuilt, had the task's test patch applied, and the footprint runs ran the test
files that hold the required tests. A failed production trace brings neither the test patch nor the
gold patch that picks the required tests, and `ghostrepo grade` protects no test file: [What this
gives a trace-to-environment pipeline](pipeline.md) lists the
inputs a pipeline must supply. Every candidate was written by an agent working in the real
repository. A patch written inside a reconstruction, as a policy trained there would write it, was
not measured, and the grader does not yet refuse one that overwrites the filler: on the
[quickstart](../examples/quickstart) such a patch passes in the ghost (all 3 tests pass, nothing
logged) while `git apply` refuses it on the real checkout. So these counts do not bound reward
hacking by a policy trained in a reconstruction.

| | development, before the fixes ³ | development, frozen `77d100a` (in sample) ³ | held-out set 1, frozen `77d100a` | held-out set 2, frozen `23638ed` |
|---|---:|---:|---:|---:|
| tasks graded, of the set | 102 of 120 | 104 of 120 | 100 of 115 | 29 of 32 |
| candidate patches graded (correct in the real repository) | 1,224 (614) | 1,241 (624) | 1,016 (476) | 186 (62) |
| one failed trace (`trace_f0`): answered; silent errors / verdicts ⁴ | 7%; 6 / 85 | 6%; 0 / 72 | 0%; 0 / 0 | 0%; 0 / 0 |
| footprint at function grain (`fp_base_funcs`, `fp_both_funcs`): Python source outside the tests disclosed (median) | 43% | 43% | 55% | 44% ¹ |
| static facts (`fp_both_funcs`): median size as a share of that Python source | 28% | 29% | 29% | 27% ¹ |
| footprint of the base run, with facts (`fp_base_funcs`): answered; silent errors / verdicts | 73%; 8 / 898 | 76%; 0 / 938 | 77%; 10 / 786 | 82%; 0 / 147 ¹ |
| footprint of the base and gold runs, with facts (`fp_both_funcs`): answered; silent errors / verdicts (95% interval) | 82%; 8 / 1,009 (0-5.5%) | 85%; 0 / 1,056 (0-3.8%) | 80%; 10 / 816 (0-6.4%) | 88%; 0 / 157 (0-13.2%) ¹ |
| the same without facts (`fp_both_funcs_nofacts`): answered | 58% | 59% | 44% | 48% ¹ |
| all 16 reconstruction regimes, summed (a candidate counts once per regime): silent errors / verdicts (95% interval) | 118 / 8,458 ² | 1 / 8,861 (0-3.5%) | 86 / 5,848 (0.1-6.3%) | 0 / 1,112 (0-12.3%) |
| of which false rejects / verdicts on correct patches; false accepts / verdicts on wrong patches | 118 / 4,277; 0 / 4,181 | 1 / 4,507; 0 / 4,354 | 85 / 2,690; 1 / 3,158 | 0 / 335; 0 / 777 |
| all 16 reconstruction regimes: tasks with a silent error, of those given a verdict (exact 95% interval) | 8 ² | 1 of 104 (0.02-5.2%) | 7 of 97 (3.0-14.3%) | 0 of 28 (0-12.3%) |
| whole-repository control (`control_full`): silent errors / verdicts | 0 / 1,223 | 0 / 1,241 | 0 / 995 | 0 / 186 |

¹ Over 179 candidates in 28 tasks: the footprint run of one task (reframe-hpc__reframe-2656) was
unusable, and it is listed in `footprint_degenerate`, which covers a footprint run that was stopped,
missed a required test, traced nothing or read the real checkout
([method](method.md#5-reward-fidelity-audit)). The regimes built from a footprint leave that
task out ([report](../results/heldout2_report.txt)).

² Of the 102 graded tasks; the committed results of that run record neither how many of them were
given a verdict nor an interval for the regimes summed.

³ The development columns are in sample and not paired: the fixes were made on these tasks, and the
two runs can grade different candidates in some of them ([Reproduce](reproduce.md)).

⁴ With static facts (`trace_f0_facts`), set 1 got 20 verdicts, 8 of them wrong, all from one hole
since fixed ([Finding 6](findings.md)).

The 95% intervals take tasks as their units, since a task's verdicts are not independent trials
([method](method.md#5-reward-fidelity-audit)). Every column but the first can be recounted from
the committed raw results without running a task
([Check the numbers](../README.md#check-the-numbers)).

**How it was measured.** There were four runs, one per column above. The development tasks were
graded on the harness before the fixes their audit led to, and again on the harness frozen after
those fixes ([`77d100a`](https://github.com/raj200501/production-traces/commit/77d100a)). Two
held-out sets, one task from each of 115 repositories and then from each of 32 more, none of whose
tasks the study had built, run or graded, were each graded under a protocol committed before its run
([set 1](../results/heldout_protocol.md), [set 2](../results/heldout2_protocol.md)): the first on
that frozen harness, the second on the harness fixed after the first and frozen again
([`23638ed`](https://github.com/raj200501/production-traces/commit/23638ed)). Those two protocols
fixed what would be reported but set no threshold to meet. `ghostrepo/` and `scripts/dyn_run.py` are
the same in this checkout as at `23638ed`, except `ghostrepo/ask.py`, which no report reads. A third
held-out set, one task from each of 145 repositories none of whose tasks the study had built, run or
graded, was pre-registered before any of its tasks ran, under the first protocol with a decision
rule ([protocol](../results/heldout3_protocol.md), [freeze record](../results/heldout3_freeze.txt)),
and graded on the same frozen harness (`23638ed`): on its 123 graded tasks the 16 reconstruction
regimes made 0 silent errors in 3,479 verdicts, on the 99 tasks given a verdict (exact 95% interval
for the share of tasks: 0 to 3.66%), and the control 0 in 643. Out of sample, the reconstructions
quietly rejected the gold patch in 0 of 118 tasks (upper end 3.08%), which excludes the first set's
7 of 98 by the rule the protocol fixed in advance. Only 22 of its 649 candidates pass in the real
repository, so it bounds false rejects of candidates only loosely. And 2,098 of its 3,479 verdicts
come from reconstructions with a partly rebuilt module; the runs behind the other 1,381, among them
all 190 of the trace and stitch regimes (187 of those in 11 small repositories) and all 988 of the
whole-file footprints, ran only modules held whole, so they do not test missing code. It is reported
apart from the table, in its [summary](../results/heldout3_summary.md).

![Second held-out set, every regime: Python source disclosed, correct patches the strict grader
rejects, candidates the abstaining grader answers, silent
errors](../results/figures/heldout2_fidelity.png)

*Held-out set 2, every regime. The strict grader gives every run a verdict: pass if every required
test passes, fail otherwise. The same panels for held-out set 1:
[heldout_fidelity.png](../results/figures/heldout_fidelity.png). Every regime's numbers:
[development, before the fixes](dev-audit.md#reward-fidelity),
[development, frozen](../results/devfrozen_table.md), [set 1](../results/heldout_table.md),
[set 2](../results/heldout2_table.md).*

Each of the 86 silent errors on held-out set 1 has a traced cause: five holes in the harness (places
where a reconstruction differed from the real repository without logging it) and one flaky test
([causes](../results/heldout_causes.md)). The holes were fixed and the harness frozen again; on
held-out set 2 it made none. Twenty-eight tasks with a verdict are too few to show that the fixes
lowered the share of tasks with a silent error: the zero bounds that share below 12.3% (the exact
95% upper bound), which does not exclude set 1's 7% (7 of 97), and set 2's verdicts came almost all
from the footprint regimes, in which the frozen harness erred in only 3 of set 1's 97 tasks
([Finding 7](findings.md)). A grader that abstains is only as sound as its last audit against
repositories it has not seen;
[what the numbers do not cover](measurement.md) follows.

*Note added 2026-12-23:* on the third held-out set the same frozen harness made no silent error in
3,479 verdicts, on the 99 tasks given a verdict, which bounds that share below 3.66% (its protocol
does not compare that share with set 1's 7%). The comparison it fixed in advance, of the tasks in
which a reconstruction quietly rejected the gold patch out of sample, gives 0 of 118 (upper end
3.08%), which excludes set 1's 7 of 98. Its verdicts too came mostly from the footprint regimes: the
trace and stitch regimes gave 190 of them, in 12 tasks, none from a reconstruction with a partly
rebuilt module ([summary](../results/heldout3_summary.md); [below](#the-third-held-out-set)).

**Completing the trace instead.** On 30 tasks chosen for few unwitnessed lines, a language model's
completion of one failed trace gave the real verdict for 93% of 360 candidate patches, with no false
accept, where the ghost of the same trace, on the harness before the fixes, answered 7% of them (24
verdicts, 6 wrong, all in one task). But the completions partly recite the repository from memory,
and across 23 repositories those with less recall had more wrong verdicts (Spearman ρ = −0.45,
permutation p = 0.03; for the share of test outcomes that differ from the real run's, which the same
script computes, ρ = −0.33, p = 0.12). Neither outcome was fixed in advance, and the first loses
significance when any one of five repositories is left out
([Limitations](limitations.md)). A private repository offers nothing to recall. A ghost
names what it needs instead, and the owner can answer by disclosing it (`ghostrepo disclose`; shown
on the [quickstart](../examples/quickstart), not measured at scale).

## The third held-out set

The third held-out set takes one task from each of 145 repositories none of whose tasks the study
had built, run or graded. Its protocol, which has a decision rule, was committed before any of its
tasks was built, run or graded ([protocol](../results/heldout3_protocol.md)), and the set was graded
on the second set's harness, frozen at `23638ed` ([freeze record](../results/heldout3_freeze.txt),
[run](../results/heldout3_run.txt)). [heldout3_summary.md](../results/heldout3_summary.md) answers
the protocol item by item; every regime's numbers are in
[heldout3_table.md](../results/heldout3_table.md) and
[figures/heldout3_fidelity.png](../results/figures/heldout3_fidelity.png). Beside the second set,
with the report's task-clustered 95% intervals (the numbers 1 to 4 are the protocol's measures;
[summary](../results/heldout3_summary.md#1-this-set-beside-the-second)):

| | held-out set 2 | held-out set 3 |
|---|---|---|
| tasks graded, of those attempted | 29 of 32 | 123 of 145 |
| candidates with a real verdict (passing in the real repository) | 186 (62) | 649 (22) |
| 1. silent errors, 16 reconstruction regimes | 0 of 1,112 verdicts | 0 of 3,479 verdicts |
| tasks with a silent error, of those given a verdict | 0 of 28 (0 to 12.3%) | 0 of 99 (0 to 3.66%) |
| silent errors, `control_full` | 0 of 186 | 0 of 643 |
| silent errors, `fp_both_funcs` | 0 of 157; 26 of 28 tasks given a verdict | 0 of 425; 86 of 122 tasks |
| silent errors, `trace_f0` | 0 of 0; no task given a verdict | 0 of 16; 3 of 118 tasks |
| 2. coverage, `fp_both_funcs` | 157 of 179, 87.7% (69.8 to 97.0) | 425 of 643, 66.1% (56.8 to 74.6) |
| of candidates that pass | 53 of 61, 86.9% (66.7 to 100) | 17 of 22, 77.3% (34.1 to 100) |
| of candidates that fail | 104 of 118, 88.1% (70.3 to 97.2) | 408 of 621, 65.7% (56.1 to 74.4) |
| 2. coverage, `trace_f0` | 0 of 186 (0 to 11.9%) | 16 of 630, 2.5% (0 to 7.4) |
| of candidates that pass | 0 of 62 (0 to 11.9%) | 0 of 3 (0 to 84.2%) |
| of candidates that fail | 0 of 124 (0 to 11.9%) | 16 of 627, 2.6% (0 to 7.4) |
| 3. strict false rejects, `trace_f0` | 58 of 62, 93.5% (77.9 to 100) | 3 of 3 (15.8 to 100%) |
| 4. validated pipeline, `trace_f0`: environments kept; wrong patches accepted | 2; 0 of 7 | 8; 0 of 46 |

No candidate of this set labelled passing is in `trace_f0`, so measure 3's 3 of 3 are candidates
labelled failing that pass in the real repository; by the protocol, that rate is not compared with
the earlier sets'. Pooled with the second set, the 16 reconstruction regimes made 0 silent errors in
4,591 verdicts, on the 127 tasks given a verdict (0 to 2.86%)
([summary](../results/heldout3_summary.md#2-the-second-and-third-sets-pooled)).

What it shows:

* **No silent error.** The 16 reconstruction regimes made 0 silent errors in 3,479 verdicts, on the
  99 tasks given a verdict (exact 95% interval for the share of tasks: 0 to 3.66%), and the
  whole-repository control 0 in 643. No run of any regime disagreed quietly with the real
  repository, the reference runs of the base and the gold patch included.
* **The first set's rate is excluded, by the rule fixed in advance.** The tasks in which a
  reconstruction quietly rejected the gold patch, out of sample, are 0 of 118 (upper end 3.08%),
  below the first set's 7 of 98 (7.1%).
* **Few correct candidates.** 22 of the 649 graded candidates pass in the real repository, in 7
  tasks, 6 of them with a verdict on one, so this set bounds false rejects of candidates only
  loosely, and mostly through the gold patch.

What it does not show ([summary](../results/heldout3_summary.md#what-the-run-cannot-tell)):

* **Missing code, in the trace and stitch regimes and the two footprint regimes of whole files.**
  Their 0 silent errors do not test a reconstruction that lacks code the tests run. None of the
  trace and stitch regimes' 190 candidate verdicts comes from a reconstruction with a partly rebuilt
  module: every module of the repository those runs ran was held whole, and 187 of the 190 are in 11
  small repositories (3.6 to 40 KB of Python outside the tests). The runs behind the two whole-file
  footprints' 988 candidate verdicts also ran only modules copied whole. The seven regimes built
  from executed lines or functions do test missing code: 2,098 of their 2,301 candidate verdicts,
  and 371 of `fp_both_funcs`' 425, come from reconstructions with a partly rebuilt module.
* **A grader from a trace alone, or without the task's tests.** As on the earlier sets, one failed
  trace (`trace_f0`) answered almost nothing: 16 of 630 candidates, in 3 of 118 tasks, and none of
  the 3 that pass. The regimes that answer are built from what the owner discloses; every run had
  the task's test patch applied, and `fp_both_funcs` also needs the gold patch's run
  ([what the numbers measure](measurement.md)).
* **What was not measured on any set:** patches a policy writes inside a reconstruction (every
  candidate was written in the real repository, and a patch whose removed or context lines are the
  filler is not refused), disclosure on demand at scale, a setting with no test patch, and
  languages other than Python ([what the numbers measure](measurement.md),
  [pipeline](pipeline.md), [Limitations](limitations.md)).

## The documents and results files

The README's list of documents (at `0d22afc`), with its words unchanged and its links fixed. The
README's other sections moved to [what the numbers measure](measurement.md),
[findings](findings.md), [pipeline needs](pipeline.md), [limitations](limitations.md),
[running the tool](running.md), the [glossary](glossary.md) and this page.

* [Data and method](method.md): the trajectories and tasks; how a trace becomes a witnessed
  world and a ghost repo; static facts; the regimes; the audit's design; the LLM-completion arm and
  its memorization test.
* [Reward fidelity on the development tasks](dev-audit.md): every regime's numbers on the
  audit's 102 graded tasks.
* [Held-out validation](../results/heldout_protocol.md): the protocol and task list, fixed before
  the run, and the [freeze record](../results/heldout_freeze.txt) of the harness it ran; the
  [run](../results/heldout_run.txt), its [report](../results/heldout_report.txt) and
  [table](../results/heldout_table.md), and the
  [cause of each silent error](../results/heldout_causes.md) with the
  [fixes](../results/heldout_causes.md#fixes) made after the run.
  The same frozen harness on the development tasks: [run](../results/devfrozen_run.txt),
  [table](../results/devfrozen_table.md). The second held-out set: its
  [protocol and task list](../results/heldout2_protocol.md), committed before any of its tasks was
  run, the [freeze record](../results/heldout2_freeze.txt), the [run](../results/heldout2_run.txt),
  its [report](../results/heldout2_report.txt) and [table](../results/heldout2_table.md), and
  [what it shows](../results/heldout_causes.md#the-fixed-harness-on-the-second-held-out-set). An
  [addendum](../results/heldout_addendum.md) to the first two freeze records lists earlier uses of
  their repositories that the records missed. The third held-out set: its
  [protocol](../results/heldout3_protocol.md), [task list](../results/heldout3_tasks.json) and
  [freeze record](../results/heldout3_freeze.txt), committed before any of its tasks was built, run
  or graded, the [run](../results/heldout3_run.txt), its [report](../results/heldout3_report.txt)
  and [table](../results/heldout3_table.md), and
  [what the protocol asked, answered](../results/heldout3_summary.md).
* Post hoc, from the raw results of the four runs on frozen harnesses:
  [how many tasks get an environment that can tell a fix from a failure](../results/task_yield.md),
  [what a learner trained on the abstaining grader's verdicts sees](../results/selection_effect.md),
  [why the grader abstains](../results/abstention_kinds.md),
  [what a verdict costs](../results/grading_cost.md),
  [what checking each reconstruction with the task's reference runs would have
  kept](../results/reference_check.md), and, from those results with the extracted tasks and the
  repositories' clones, what the holes known open could have touched
  ([development](../results/known_open_devfrozen.json),
  [held-out set 1](../results/known_open_heldout.json),
  [held-out set 2](../results/known_open_heldout2.json),
  [held-out set 3](../results/known_open_heldout3.json)).
* [Rebuilding a repository from your own traces](own-traces.md): the converter for another
  agent's traces, what each fact in a world claims and what to leave out, with
  [an example](../examples/own_traces/README.md) run end to end.
* [Soundness contract](soundness.md): what a run that logged nothing guarantees, under which
  assumptions, and the [known holes](soundness.md#known-holes).
* [Self-audit log](self-audit.md): every flaw the reviews found, how, and its fix, or that it
  is still open.
* [Reproduce](reproduce.md): the commands behind every number, and the raw results of the four
  runs on frozen harnesses ([results/data](../results/data/)), from which their reports, tables and
  figures regenerate without running a task.
* [Tests](../tests/README.md): the smoke tests, the full suite and what it needs.
* [Related work](related-work.md).
