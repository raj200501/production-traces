# Limitations

Part of [Ghost repos](../README.md). This page holds the study's limitations in full: what it
covers, the assumptions behind a verdict, what the development audit and the self-audit found, the
size of the held-out sets, the holes open in the frozen harness, what of the held-out repositories
was read before their runs, the completion arm's recall correlation, and what disclosure on demand
has not measured. This was the README's section of the same name (at `0d22afc`), moved here with its
links fixed and the trace format's dataset named by its section in [Data and
method](method.md#data); notes dated 2026-12-23 add the third held-out set where it changes what a
limitation says. The terms are in the [glossary](glossary.md).

* Python repositories and one trace format only: SWE-agent trajectories as the study's dataset
  stores them ([Data](method.md#data)); other traces need an adapter that writes the world file
  ([Scope](running.md#scope), [your own traces](own-traces.md)).
* One task per repository in the dynamic audit; candidates come from the same agent family.
* A1 and A2 are assumptions, and they leak more than their wording suggests. Hidden import-time side
  effects, hidden class-level code, files nobody mentioned and existence probes can change a verdict
  without a signal ([Known holes](soundness.md#known-holes), [`redteam/`](../redteam/README.md)).
* In the development audit, on the harness before its fixes, the builder gave up a witnessed
  definition to make room for a fill (yamlsettings) and turned a file into a directory (ipopo),
  tools that read code instead of running it saw the filler (vector, flake8-bugbear), the whole-file
  baselines were built without tree facts (diff_cover, mkdocs), and the loader's builtins mapping
  hid `getattr` from the C pickler (EZyRB). These caused 88 of its 118 silent errors; 30 (submitit)
  came from an unlogged existence probe (A2). The first freeze (`77d100a`) came after their fixes;
  on the same tasks it made 1 silent error, from another cause (a test that downloads a file).
* The development audit's check for a missing module of the repository used the real repository's
  file list ([Reward-fidelity audit](method.md#5-reward-fidelity-audit)); a grader without it would
  have made 30 more silent errors there. Since `e5eb882`, before the first freeze, the harness and
  `ghostrepo grade` decide it without that list (`RepoTops` in `ghostrepo/runner.py`), so the four
  runs on frozen harnesses were graded without it, and their numbers include what that costs.
* The self-audit log shows that every round of auditing but the second and third held-out runs found
  something, the first held-out run included: five holes that had caused no silent error on the
  development tasks ([causes](../results/heldout_causes.md)); the second, on fewer tasks, found
  none, and neither did the third. The red team attacked two surfaces, class bodies and the file
  system (the import system only through file-system probes). Introspection of hidden text, control
  flow around gaps, patch application and process boundaries were not attacked, and the audit itself
  found silent errors in the first of these, introspection of hidden text (flake8 and numba reading
  the filler). Nor were the harness's own hooks, which the interpreter sees too: the audit found a
  silent bug there as well (EZyRB's builtins), and a review of its fix found more, some still open
  ([Known holes](soundness.md#known-holes)).
* The second held-out set is small: with no silent error on its 28 tasks given a verdict, it puts
  the share of tasks on which the fixed harness errs silently below 12.3% (the upper end of the
  exact 95% interval), which does not exclude the 7% of the frozen harness on the first set, and its
  verdicts came almost all from the footprint regimes ([Finding 7](findings.md)). The third set, on
  99 tasks given a verdict, puts it below 3.66%, and the two pooled below 2.86% (0 of 127), but its
  candidates are lopsided: 22 of 649 pass in the real repository, in 7 tasks
  ([summary](../results/heldout3_summary.md)). The first set was not run again in full on the fixed
  harness (17 of its tasks were, before the freeze).
* Besides what each fix leaves open, three holes found after the fixes are open in the frozen
  harness (`23638ed`). A link to a directory is copied only into the control, so in the other
  regimes the directory that holds it can be judged whole and the link's path known absent, and a
  run that uses a path through the link, or lists that directory, can differ from the real run with
  nothing main-tier logged ([freeze record](../results/heldout2_freeze.txt)). A candidate is applied
  to a reconstruction by position, without comparing its removed and context lines with what the
  reconstruction knows there, while in the real checkout `git apply` (or GNU patch with fuzz 3, when
  `git apply` refuses the patch) places each hunk by its context, so a patch whose context is not at
  the positions it names is applied at different places in the two runs. And a patch whose removed
  or context lines are the filler is not refused ([third freeze
  record](../results/heldout3_freeze.txt), "Known open before this run"; [Known
  holes](soundness.md#known-holes)). Counted post hoc on the first three runs on frozen harnesses
  (`scripts/known_open_counts.py`): 2 of 120, 4 of 115 and 1 of 32 tasks track a link to a directory
  (set 2's one, reframe-hpc__reframe-2656, got no verdict in any reconstruction regime: its
  footprint was unusable and its trace regimes answered nothing, so set 2 did not exercise this
  hole); no candidate of the graded tasks (1,242, 1,018 and 186, 3 of them without a real verdict)
  has a hunk whose removed and context lines are not the base file's at the position it names;
  `git apply` refuses 15, 3 and 8 of them, each for a binary part without a full index line, and the
  180 runs that answered one of those all gave the real verdict. Every candidate was written in a
  real repository, so these runs do not measure the filler case.

  *Note added 2026-12-23:* on the third set no task tracks a link to a directory, and none of the
  652 candidates that ran in the real checkout has a text hunk whose old lines are not the base
  file's at the position it names; `git apply --check` refuses 24 of them, each for a binary part
  without a full index line, and the 158 runs that gave one of those a verdict all gave the real one
  ([summary](../results/heldout3_summary.md#what-the-run-cannot-tell)).
* Held out means that no task of a held-out set was built, run or graded before its run, not that no
  file of its repositories was read: a red team's pattern scans read the Python files of every
  repository of both sets (keeping only the share of repositories using each pattern), and tests of
  the ghost-file builder and a check of the parser read files of 51 of the first set's 115
  repositories and 7 of the second's 32, uses their freeze records do not list
  ([addendum](../results/heldout_addendum.md)). Without the tasks of those 51 and 7 repositories,
  post hoc, the first set's share of tasks in which a reconstruction rejected the gold patch with
  nothing logged (a *quiet gold rejection*) is 4/55 (7.3%) against 7/98 (7.1%), and the second set's
  is 0/22.

  *Note added 2026-12-23:* the red team's scans also read every Python file of the third set's 145
  repositories, and tests of the builder and a check of the parser read files of at least 46 of them
  (its [freeze record](../results/heldout3_freeze.txt), Disclosures); without those 46 tasks, the
  third set's quiet gold rejections out of sample are 0 of 80 (upper end 4.5%;
  [summary](../results/heldout3_summary.md#5-the-answer-to-the-question-of-the-why-by-task)).
* The LLM fills were written by LLM coding agents of one model family, and recall depends on the
  model and its training data: another model, or a later one, may recall more or less. The
  memorization test uses string literals as the probe. The link between recall and grading errors is
  a correlation across 23 repositories: it does not show that recall causes the accuracy
  (repositories a model knows well may also be easier to complete). It is also fragile. With any one
  of the 23 repositories left out, ρ is between −0.58 and −0.40, but with any of four of them left
  out, the permutation test's p is 0.058 to 0.068, and with a fifth left out it is 0.0505, which
  10,000 permutations do not tell apart from 0.05; with each of the other 18 left out it is 0.047 or
  less. All five have little recall (4% of their phrases or less) and some wrong verdicts (1 to 6 of
  12). This was computed post hoc from the per-task rows of
  [results/llmfill_fidelity.json](../results/llmfill_fidelity.json) (the 23 with at least 20
  phrases), leaving out one at a time, with `spearman()` of `scripts/llmfill_fidelity.py` and its
  defaults (10,000 permutations, seed 0); [Reproduce](reproduce.md) gives the command.
* Disclosure on demand (`ghostrepo/ask.py`) is shown end to end on the quickstart; its coverage and
  cost on the audit's tasks are not reported here. A protocol for measuring them on the held-out
  sets' graded tasks, written before that run, is
  [results/ask_protocol.md](../results/ask_protocol.md).
