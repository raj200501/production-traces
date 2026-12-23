# Ghost repos: one failed agent trace gave a grader almost no verdicts on held-out repositories; what the owner discloses gave it verdicts on most patches

[SF Data](https://sfdata.com) works on turning production traces (in its words, "the chronology of
AI working on a real task") into reproducible tasks, starting with coding agents. When a trace comes
from a customer, the repository behind it is private: the trace is all there is. In the public
SWE-agent trajectories studied here, one trace shows a median 1.0% of the repository's bytes (a mean
of 3.7%, and 12% with every trace of a task pooled; [Finding 1](#findings)); agents whose tools
return whole files may show more. On the tasks graded here, one failed trace shows a median 4-7% of
the Python source outside the tests. This project measures, against ground truth, what an
environment built from what a trace shows is worth as a grader. It builds one that says when it does
not know, and counts how often that grader is wrong anyway. It is an independent study on public
data: SWE-agent trajectories (`nebius/SWE-agent-trajectories`) on SWE-bench-extra tasks. Each task
has a base commit, a reference fix (the *gold patch*) and the tests written with it (the *test
patch*), and the real repositories stand in for the private one. It covers Python repositories and
SWE-agent's tool set only, and is not affiliated with SF Data.

Two ways to turn a trace into an environment:

* **complete it**: have a language model write everything the trace did not show (as in Trace2Eval
  and Terminal-Universe; see [related work](docs/related-work.md#related-work));
* **ghost it** (this repository): keep the lines the trace witnessed, at their line numbers, and
  make the rest *loud*: an unwitnessed line inside a function raises if it runs, and a lookup of a
  name only hidden code would bind is logged. The grader gives a verdict only on runs that logged
  nothing of this kind and abstains on the rest. A **silent error** is a verdict that differs from
  the real repository's; an abstention is not a verdict.

Both are checked against the real repositories. The final patches of SWE-agent runs on the same
task, the traced runs' own among them (up to six distinct patches the dataset labels as passing and
six it labels as failing), are graded in the real checkout and in each of 16 reconstructions
(*regimes*), and LLM completions are also checked for recall of the original code.

**Terms.** A *candidate* is an agent's patch for the task; its *real verdict* is pass or fail in the
real checkout. On each candidate the grader gives a *verdict* (it *answers*) or *abstains*. The
*strict grader* gives every run a verdict, pass if every required test (each `FAIL_TO_PASS` and
`PASS_TO_PASS` test that passed with the gold patch in the real checkout) passes and fail otherwise,
even when the run reached hidden code. A *main-tier record* is a log entry that withholds a verdict
by itself (a gap that ran, a name the reconstruction lacks, a module of the repository it lacks when
the test output reports it missing, a read of partly known data). The *filler* is what a
reconstruction holds in place of hidden lines, such as `raise __GhostGap__(13)`. A *regime* is what
a reconstruction is built from ([the 16](docs/method.md#4-regimes)); `control_full` is the whole
repository built the same way. The *verifier* is the test files, `conftest.py` and pytest
configuration, with the test patch applied, given whole in every regime. The *verifier footprint* is
what the tests execute in the real repository, which its owner discloses; *static facts* describe
hidden lines without their code (the names each line binds, every scope's extent, each line's
indentation). The *development tasks* are the 120 the method was debugged on. A *held-out set* takes
one task from each of a number of repositories none of whose tasks the study had built, run or
graded, and is graded under a protocol committed before its run. A *frozen harness* is the audit's
build-and-grade code at the named commit, unchanged during the run.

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
([selection effect](results/selection_effect.md)).

Every run, real and rebuilt, had the task's test patch applied, and the footprint runs ran the test
files that hold the required tests. A failed production trace brings neither the test patch nor the
gold patch that picks the required tests, and `ghostrepo grade` protects no test file: [What this
gives a trace-to-environment pipeline](#what-this-gives-a-trace-to-environment-pipeline) lists the
inputs a pipeline must supply. Every candidate was written by an agent working in the real
repository. A patch written inside a reconstruction, as a policy trained there would write it, was
not measured, and the grader does not yet refuse one that overwrites the filler: on the
[quickstart](examples/quickstart) such a patch passes in the ghost (all 3 tests pass, nothing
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
([method](docs/method.md#5-reward-fidelity-audit)). The regimes built from a footprint leave that
task out ([report](results/heldout2_report.txt)).

² Of the 102 graded tasks; the committed results of that run record neither how many of them were
given a verdict nor an interval for the regimes summed.

³ The development columns are in sample and not paired: the fixes were made on these tasks, and the
two runs can grade different candidates in some of them ([Reproduce](docs/reproduce.md)).

⁴ With static facts (`trace_f0_facts`), set 1 got 20 verdicts, 8 of them wrong, all from one hole
since fixed ([Finding 6](#findings)).

The 95% intervals take tasks as their units, since a task's verdicts are not independent trials
([method](docs/method.md#5-reward-fidelity-audit)). Every column but the first can be recounted from
the committed raw results without running a task ("Check the numbers" under [Try it](#try-it)).

**How it was measured.** There were four runs, one per column above. The development tasks were
graded on the harness before the fixes their audit led to, and again on the harness frozen after
those fixes ([`77d100a`](https://github.com/raj200501/production-traces/commit/77d100a)). Two
held-out sets, one task from each of 115 repositories and then from each of 32 more, none of whose
tasks the study had built, run or graded, were each graded under a protocol committed before its run
([set 1](results/heldout_protocol.md), [set 2](results/heldout2_protocol.md)): the first on that
frozen harness, the second on the harness fixed after the first and frozen again
([`23638ed`](https://github.com/raj200501/production-traces/commit/23638ed)). Those two protocols
fixed what would be reported but set no threshold to meet. `ghostrepo/` and `scripts/dyn_run.py` are
the same in this checkout as at `23638ed`, except `ghostrepo/ask.py`, which no report reads. A
third held-out set, one task from each of 145 repositories none of whose tasks the study had built,
run or graded, was pre-registered before any of its tasks ran, under the first protocol with a
decision rule ([protocol](results/heldout3_protocol.md), [freeze
record](results/heldout3_freeze.txt)), and graded on the same frozen harness (`23638ed`): on its
123 graded tasks the 16 reconstruction regimes made 0 silent errors in 3,479 verdicts, on the 99
tasks given a verdict (exact 95% interval for the share of tasks: 0 to 3.66%), and the control 0 in
643. Out of sample, the reconstructions quietly rejected the gold patch in 0 of 118 tasks (upper end
3.08%), which excludes the first set's 7 of 98 by the rule the protocol fixed in advance. Only 22
of its 649 candidates pass in the real repository, so it bounds false rejects of candidates only
loosely. And 2,098 of its 3,479 verdicts come from reconstructions with a partly rebuilt module; the
runs behind the other 1,381, among them all 190 of the trace and stitch regimes (187 of those in 11
small repositories) and all 988 of the whole-file footprints, ran only modules held whole, so they
do not test missing code. It is reported apart from the table, in its
[summary](results/heldout3_summary.md).

![Second held-out set, every regime: Python source disclosed, correct patches the strict grader
rejects, candidates the abstaining grader answers, silent
errors](results/figures/heldout2_fidelity.png)

*Held-out set 2, every regime. The strict grader gives every run a verdict: pass if every required
test passes, fail otherwise. The same panels for held-out set 1:
[heldout_fidelity.png](results/figures/heldout_fidelity.png). Every regime's numbers:
[development, before the fixes](docs/dev-audit.md#reward-fidelity),
[development, frozen](results/devfrozen_table.md), [set 1](results/heldout_table.md),
[set 2](results/heldout2_table.md).*

Each of the 86 silent errors on held-out set 1 has a traced cause: five holes in the harness (places
where a reconstruction differed from the real repository without logging it) and one flaky test
([causes](results/heldout_causes.md)). The holes were fixed and the harness frozen again; on
held-out set 2 it made none. Twenty-eight tasks with a verdict are too few to show that the fixes
lowered the share of tasks with a silent error: the zero bounds that share below 12.3% (the exact
95% upper bound), which does not exclude set 1's 7% (7 of 97), and set 2's verdicts came almost all
from the footprint regimes, in which the frozen harness erred in only 3 of set 1's 97 tasks
([Finding 7](#findings)). A grader that abstains is only as sound as its last audit against
repositories it has not seen;
[what the numbers do not cover](#what-the-numbers-measure-and-what-they-do-not) follows.

**Completing the trace instead.** On 30 tasks chosen for few unwitnessed lines, a language model's
completion of one failed trace gave the real verdict for 93% of 360 candidate patches, with no false
accept, where the ghost of the same trace, on the harness before the fixes, answered 7% of them (24
verdicts, 6 wrong, all in one task). But the completions partly recite the repository from memory,
and across 23 repositories those with less recall had more wrong verdicts (Spearman ρ = −0.45,
permutation p = 0.03; for the share of test outcomes that differ from the real run's, which the same
script computes, ρ = −0.33, p = 0.12). Neither outcome was fixed in advance, and the first loses
significance when any one of five repositories is left out ([Limitations](#limitations)). A private
repository offers nothing to recall. A ghost names what it needs instead, and the owner can answer
by disclosing it (`ghostrepo disclose`; shown on the [quickstart](examples/quickstart), not measured
at scale).

## What the numbers measure, and what they do not

* **The tests are given whole.** In every reconstruction regime and in the control, the verifier
  (test files, `conftest.py`, pytest configuration), the repository's binary files and the files its
  install generates are given whole, and the LLM completions have the verifier and the binary files
  whole too ([Regimes](docs/method.md#4-regimes)). Only the rest of the repository is rebuilt; a
  pipeline that must also rebuild its tests from a trace is not measured. The verifier includes the
  task's test patch, applied in every run, real and rebuilt, and in both footprint runs. A
  candidate's edits to the test patch's files were discarded (`tp_skip`, `restore_from` in
  `scripts/dyn_run.py`); its edits to other test or configuration files were applied in the real run
  and the reconstruction alike, so a patch that passes by changing such a file is graded as the real
  checkout grades it, and no silent-error count can see it. A failed production trace brings no test
  patch. `ghostrepo grade` takes none and protects nothing: it applies every hunk of a candidate, on
  tests and `conftest.py` too, so a patch that deletes the failing assertion passes. Restore the
  verifier over the patched tree, or refuse patches with hunks on verifier paths, before trusting a
  pass.
* **The gold patch decides which tests count.** A candidate passes, in the real checkout and in a
  reconstruction alike, when every `FAIL_TO_PASS` and `PASS_TO_PASS` test that passed with the gold
  patch in the real checkout passes (`REQ` in `scripts/dyn_run.py`). A task was left out when no
  `FAIL_TO_PASS` test both passed with the gold patch and failed on the base. A pipeline without a
  reference solution must choose its tests another way; that choice is not measured.
* **Most verdicts need the owner.** From one failed trace the grader answered 0-7% of candidates.
  The footprint regimes need the owner to run the tests in the real repository and disclose every
  function they execute and every other file they open, whole (a median 43-55% of the Python source
  outside the tests), plus static facts, which that share does not count and which reveal the code's
  shape (every name each line binds, every scope's extent). In `fp_both_funcs` the facts are a
  median 26-27 KB of JSON per task on the development tasks and held-out set 2 and 39 KB on set 1:
  27-29% of the size of the Python source outside the tests. A file's facts are a median 52% of the
  size of its source (over 5,339 non-test Python files of the development repositories,
  `scripts/facts_size.py`). The verifier, the binary files and the files the install generates are
  given whole and not counted either; the verifier alone is a median 19-22 files per task in the
  first three runs on frozen harnesses, 28-31% of the repository's files. `fp_both_funcs` also needs
  the gold patch; `fp_base_funcs` does not. But both footprints ran the task's test patch and the
  test files that hold the tests its `FAIL_TO_PASS` and `PASS_TO_PASS` lists name, which come with
  the fix and which a failed production trace does not bring. Without facts the same footprint
  answered 44-59%.
* **Abstention is not neutral.** Among the candidates the grader answers, the share of correct
  patches differs from that among all candidates: by −5.0 to −10.6 points with the line-grain
  footprint (`fp_base`), by +1.7 to +2.3 points with `fp_both_funcs` (−0.3 on set 2), and by an
  amount no run tells apart from 0 with `fp_base_funcs` (`answered_pass_shift` in
  `results/reward_fidelity.json`, `devfrozen_fidelity.json`, `heldout_fidelity.json` and
  `heldout2_fidelity.json`), and a reward computed from answered runs alone carries that shift. For
  `fp_base` and `fp_both_funcs`, a percentile bootstrap over tasks excludes 0 in the three larger
  runs. That bootstrap is the only interval computed for the shift, and it can be too narrow where
  few tasks give verdicts. The three larger runs are two samples: the development tasks, graded
  twice on mostly the same candidates, and held-out set 1, whose `fp_both_funcs` interval starts
  at +0.3. As ratios, which do not depend on the share of correct candidates: on the frozen
  development run and held-out sets 1 and 2, `fp_base` answers wrong candidates 1.22, 1.41 and 1.69
  times as often as correct ones, `fp_base_funcs` 1.06, 0.97 and 1.17 times, and `fp_both_funcs`
  0.91, 0.93 and 1.01 times. A trainer that scores an abstention as a failure, instead of dropping
  it, withholds reward from every correct patch the grader does not answer: 11%, 17% and 13% of them
  with `fp_both_funcs` (69 of 624, 80 of 476, 8 of 61 ¹), and 27%, 21% and 26% with `fp_base_funcs`
  (167, 101, 16).
* **The numbers come from the audit's grader, not from `ghostrepo grade`.** The audit's scripts
  (`scripts/dyn_run.py`, `scripts/analyze_dyn.py`) share the builder, the hooks and the patch code
  with the command-line tool, but run the tests differently (Requirements and side effects, under
  [Try it](#try-it), lists how) and decide a verdict over the gold-validated tests above.
  `ghostrepo grade` gives a verdict over the tests you select; the quickstart and the unit tests
  exercise it, and no audit run used it.
* **Every candidate was written in the real repository.** A patch written inside a reconstruction,
  as an agent trained in one would write it, was not measured, and the grader does not refuse a
  patch whose removed or context lines are the filler
  ([third freeze record](results/heldout3_freeze.txt), under "Known open before this run"). On the
  quickstart, a patch made with git inside the ghost that makes `fix.diff`'s change and also
  replaces the filler line `raise __GhostGap__(13)` with its own `median` passes there (all 3 tests
  pass, nothing logged), while `git apply` refuses it on the real checkout.
* **`ghostrepo footprint` writes no static facts.** It records what one run of the tests executes
  (at function grain by default), without facts. Every footprint regime the audit measured carries
  facts except `fp_both_funcs_nofacts`, which answered 44-59%; the footprint of one run without
  facts was not measured. (`ghostrepo disclose` does write the static facts of each file it
  discloses.)
* **Verdicts depend on the grading pytest**, the one in the environment that runs the tests
  ([The grading pytest](docs/soundness.md#the-grading-pytest)). The measured runs used pytest 8.3.2
  or older, which makes a lookup that the grader counts against a verdict: in the first three runs
  on frozen harnesses, 226 candidate runs on the development tasks, 174 on set 1 and 19 on set 2
  abstained for that lookup alone with all their records known, and the verdicts they would have had
  agree with the real ones; 79 more are undecided, their records not all known
  ([third protocol](results/heldout3_protocol.md), item 6). pytest 8.4 to 9.1 do not make it, so
  with them the grader would also answer these runs. No run used those versions, and the agreement
  above was found after the runs; on the third set, out of sample, 95 more runs abstained for that
  lookup alone and none of the verdicts they would have had differs from the real one (16 undecided;
  [summary](results/heldout3_summary.md#6-the-fixture-probe)). pytest 9.2 makes another lookup.

## Try it

**Scope.** Python repositories tested with pytest, on Linux. `ghostrepo world` reads one trace
format, SWE-agent trajectories as `nebius/SWE-agent-trajectories` stores them: a JSON list of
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
traces](docs/own-traces.md) says how to write the converter for another agent's tools, what each
fact claims and what to leave out; [examples/own_traces](examples/own_traces/README.md) runs one
end to end.

Python 3.10 or later (on Debian or Ubuntu, `apt install python3-venv` first). From the repository
root:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e . "pytest<9.2"
python -m pytest -q tests/test_quickstart.py tests/test_cli.py tests/test_ghost.py   # smoke tests
```

Then follow [examples/quickstart](examples/quickstart/README.md): a ten-message trace becomes a ghost;
a correct fix passes, a wrong one fails, and a run that reaches code the trace never showed abstains
and names what it needs (output shortened):

```
$ python -m ghostrepo grade /tmp/qs/ghost --patch fix.diff; echo "exit $?"
{ "verdict": "abstain", "passed": 2, "failed": ["tests/test_stats.py::test_median"],
  "needs": ["calc/stats.py:13"], "hits": {"gap": 1}, ... }
exit 3
```

The owner's `disclose` answers with that function and the file's static facts, and the rebuilt
reconstruction gives every test the real repository's verdict. `grade` prints its verdict as JSON
and exits 0 for pass, 1 for fail and 3 for abstain (2 for a usage error). A crash also exits 1, with
a traceback and no JSON. A run without pytest, or one in which no test was collected or selected,
is a fail too, with `"passed": 0` and nothing in `"failed"` or `"errors"`: check those fields as
well as the verdict, not the exit status alone. [Tests](tests/README.md) says how to run the whole
suite.

**Requirements and side effects.**

* Linux only. The hooks resolve a path opened relative to a directory descriptor through
  `/proc/self/fd` (`ghostrepo/ghost.py`); without `/proc` such an open logs a hook failure, and the
  grader abstains. The audit's harness also reads `/proc` to stop what a run leaves behind: the rest
  of its session and every process whose environment names its hit log (`stop_processes` in
  `ghostrepo/runner.py`); without `/proc` it stops only the run's process group.
* The package uses only the standard library. `grade` and `footprint` run the tests with pytest on
  the interpreter `--python` names (by default the one running `ghostrepo`). For `grade` its
  environment must hold pytest below 9.2 and the repository's dependencies, but not the repository
  itself: an install of the project there can answer an import the reconstruction lacks with the
  real code (an editable install does so for every module of the project), and `grade`, unlike
  the audit (`TaskEnv.scrub_editable` in `ghostrepo/runner.py`), neither removes that install nor
  logs the import. A trace names no dependencies. The audit installed each task's dependencies from
  the real checkout (`TaskEnv.install`, resolved as of 2024-09-01 or the task's creation date) and
  then removed the editable install's import hooks, so a pipeline must get them from the owner (a
  lock file) or guess them. The four runs on frozen harnesses ran their tests on CPython 3.9.25
  (`task_interpreters` in their `results/*_fidelity.json`; the first development run did not record
  its interpreter; [Reproduce](docs/reproduce.md)).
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
  and leave running is not stopped ([Known holes](docs/soundness.md#known-holes), Supervision).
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
  ([The grading pytest](docs/soundness.md#the-grading-pytest)).

**Check the numbers without running a task** (the recount needs only the standard library):

```bash
mkdir -p /tmp/ghost-check && tar -xzf results/data/dyn_heldout2.tar.gz -C /tmp/ghost-check
python -I scripts/recount_dyn.py /tmp/ghost-check/out_heldout2/ results/heldout2_tasks.json
```

It recounts the verdicts and silent errors from the raw results with code that shares nothing with
the harness: 29 tasks done, 186 candidates with a real verdict (62 pass), 1,112 verdicts over the
reconstruction regimes in 28 tasks, and no silent error in any regime. With numpy and scipy,
`python scripts/heldout_report.py /tmp/ghost-check/out_heldout2/ --tasks results/heldout2_tasks.json`
prints [results/heldout2_report.txt](results/heldout2_report.txt), except its first line, which
names the directory. `dyn_heldout.tar.gz` and `dyn_devfrozen.tar.gz` work the same way
([Reproduce](docs/reproduce.md)).

## Findings

1. **A trace is a keyhole.** Over 43,920 SWE-agent trajectories on 1,372 tasks (714 repositories), the
   median trajectory sees **1.0% of the repository's bytes** and 1.2% of its files. Every hunk of the
   real fix is visible in 53% of resolved trajectories and 34% of failed ones (the sample holds 775 of
   the 782 tasks with both outcomes, the 7 others could not be fetched; within a task, resolved
   trajectories see every hunk 14 points more often; [by outcome](results/figures/observability_gap.png)).
   Pooling every trajectory of a task raises the bytes seen from a mean of 3.7% to 12%; the
   [stitching](results/figures/stitching.png) figure shows the gain trajectory by trajectory on the
   897 tasks with at least 17 of them: 3.7% for one, 10.2% for 16.
2. **What a trace shows is exact.** Replaying file views, search hits and the agent's own edits back
   to base-commit line numbers, 421 of the 10,612,185 witnessed lines on files that exist at the
   base commit differ from the real line (99.996% exact, trailing whitespace ignored); lines
   attributed to paths absent at the base commit are not counted.
3. **LLM completion grades public repositories well, and is partly recitation.** On 35 repositories
   where an agent filled in everything a failed trace did not show, **30.2%** of 15,967 phrases from
   messages and docstrings that appear in none of the material the agent was given were written
   verbatim; the same phrases occur in the fills of *other* repositories 0.14% of the time. Among
   the 26 of these 35 with at least 20 such phrases, the median is 24% and the maximum 89% (PEtab:
   668 of 748 phrases, 123 of 138 long ones). The recall holds for long phrases (27% of phrases of
   ten words or more). None of it plants the fix: no fill wrote a long line the fix adds in code the
   trace never showed (0 of 29), while 13 of 24 long lines the fix removes came back verbatim. As
   graders, the completed environments of 30 audit tasks, chosen for few unwitnessed lines (20 to
   2,500, fewest first), gave the real verdict for 93% of 360 candidate patches, with no false
   accepts, where the ghost of the same trace, on the harness before the fixes, answers 7% (24
   verdicts, 6 of them silent errors, all in submitit); and repositories with less recall had more
   wrong verdicts (Spearman ρ = −0.45, permutation p = 0.03; for the share of test outcomes that
   differ from the real run's, ρ = −0.33, p = 0.12; neither outcome was fixed in advance, and the
   first loses significance when any one of five repositories is left out). Validating LLM-completed
   environments on public repositories may therefore measure, in part, the model's memory of those
   repositories, which a customer's private repository does not offer (the evidence is a correlation
   over 23 repositories; see [Limitations](#limitations)).
   ([details](docs/method.md#6-llm-completion-and-the-memorization-test))
4. **A ghost repo grades what its owner disclosed, and abstains on the rest.** In the development
   audit (102 tasks, on the harness before the fixes this audit led to; the frozen harness on the same
   tasks is in 6), disclosing
   the verifier footprint (what the tests execute on the base and the gold-patched repository, whole
   functions at a time: a median 43% of the Python source) with its static facts lets the
   abstaining grader answer 82% of candidate patches, with 8 silent errors in
   1,009 verdicts; without the facts it answers 58%. One failed trace leaves it answering
   7% of the 1,224 candidates, with 6 silent errors in 85 verdicts (all in submitit, as in Finding 3).
   Over the 16 reconstruction
   [regimes](docs/method.md#4-regimes) (what a reconstruction is built from: one trace or all of a
   task's traces, as the lines they showed or as whole files, or the verifier footprint at line,
   function or file grain, alone or with one trace, with or without static facts; the
   whole-repository control is not among them) it made 118 silent errors in 8,458
   verdicts. Every one was a false reject. They come from 8 tasks, and the cause is
   identified in all of them. A pipeline that instead validates its
   environments on the gold patch keeps 12 of the 102 one-trace environments, and in those
   accepts 6% of wrong patches. ([details](docs/dev-audit.md#reward-fidelity))
5. **Hidden code changes the meaning of visible code without running.** In 318 of the 4,246
   trajectories of the 120 audit tasks that partly show a Python file (7.5%), a hidden line changes
   a static property of the visible code: a hidden `yield` makes a function a generator, a hidden
   `@property` line changes what an attribute is, a hidden rebinding changes a module's final value.
   In another 155 (3.7%), a hidden module- or class-level statement has a side effect the
   reconstruction skips. No gap runs, so nothing would be logged. *Static facts* (the names each
   line binds, every scope's extent, each line's indentation) make the loader enforce these
   properties without showing code. The audit ran before they covered hidden class-level code (an
   overriding `__init__`, a missing method whose name another class defines, a hidden subclass that
   registers itself); since then they do, except for the cases listed under [Known
   holes](docs/soundness.md#known-holes). They are still a disclosure: per file, a median 52% of the
   size of the source they describe (in `fp_both_funcs`, 27-29% of the size of the Python source
   outside the tests)
   ([details](docs/method.md#3-static-facts-what-hidden-lines-change-without-running)).
6. **On repositories outside the audit, the frozen grader met holes that had caused no silent error
   on the development tasks.** The harness was frozen (`77d100a`) and run on one task from each of
   115 repositories outside the audit, none of whose tasks had been built, run or graded before (the
   [freeze record](results/heldout_freeze.txt) lists the earlier uses of their trajectories; an
   [addendum](results/heldout_addendum.md) lists four more uses found later: a red team's pattern
   scans read the Python files of every repository of both sets, `git grep` at one commit each,
   keeping only the share of repositories using each pattern, and tests of the builder and a check
   of the parser read files of 51 of this set's repositories and 7 of the second's), under a
   [protocol](results/heldout_protocol.md) committed before the run. Of 100 graded tasks (1,016
   candidate patches), the whole-repository control abstained on 21 candidates, among them all 8 of
   googleapis/python-bigquery-66, whose install made every regime, the control included, load
   modules from the real checkout (caught by the leak record, which logs any use of the real
   checkout; fixed after the run); it made no silent error in the other 995 verdicts. The verifier
   footprint with static facts (`fp_both_funcs`) answered 80% of the candidates with 10 silent
   errors in 816 verdicts (on the development tasks the same frozen code answered 85%, with none in
   1,056). Over all 16 reconstruction regimes the grader made 86 silent errors in 5,848 verdicts
   (1.5%: 85 false rejects and one false accept, in 7 of the 97 tasks given a verdict), where the
   same frozen code made 1 in 8,861 on the development tasks it had been fixed on (104 graded; the
   one was a test that downloads a file, [run](results/devfrozen_run.txt)). Each one has a traced
   cause: five holes in the harness (witnessed code built into a scope not its own, `__init__.py`
   files known only to exist built empty, a file no trace showed, a data file read from C that the
   footprint did not see, a gap that numba compiled) and one flaky test. From one failed trace
   (`trace_f0`) the grader answered none of the candidates, and with static facts its 20 verdicts
   were all the same crash, caused by the first hole: 8 of them wrong, and 12 right only because
   those candidates fail in the real repository too. ([causes](results/heldout_causes.md), [every
   regime](results/heldout_table.md)) After the run, each hole was fixed with regression tests that
   fail before the fix and pass after it, and checked by replaying the runs that showed it; what
   each fix leaves open is listed with it ([fixes](results/heldout_causes.md#fixes)). These numbers
   stay those of the frozen harness. Post hoc, all 85 false rejects fell in the 19 of 1,600
   reconstructions in which the gold patch also failed with nothing logged, which a pipeline that
   has a reference fix can check before grading (a failed production trace brings none, and without
   one the 86 in 5,848 stand; [A check a pipeline can run
   itself](#what-this-gives-a-trace-to-environment-pipeline)).
7. **Frozen again after the fixes, the grader made no silent error on a second held-out set, which
   is too small to show more.** Before the freeze (`23638ed`), the fixed harness graded 17 tasks of
   the first set again (0 silent errors in 1,143 verdicts, where the frozen harness had made 54 in
   884 on the 15 of them it graded); these are the 17 tasks of the [freeze
   record](results/heldout2_freeze.txt)'s Checks, six of them with silent errors in the frozen run,
   so a regression check, not a held-out measurement (porespy, hole E, was not graded again). The
   freeze record registered as open, besides what each fix leaves open, a class of hole found after
   the fixes (a link to a directory is copied only into the control, so in the other regimes the
   directory that holds it can be judged whole and the link's path known absent: a run that uses a
   path through the link, or lists that directory, can then differ from the real run with nothing
   main-tier logged). Under a [protocol](results/heldout2_protocol.md) committed before any of its
   tasks was built or run, it ran on one task from each of 32 repositories none of whose tasks the
   development, the first held-out run or the fixes had built, run or graded (the freeze record
   lists the earlier uses of their trajectories and clones; the
   [addendum](results/heldout_addendum.md) lists four more it missed). Of the 29 graded tasks (186
   candidate patches, 62 of them correct), the whole-repository control made no silent error in 186
   verdicts, the verifier footprint with static facts answered 157 of the 179 candidates in the 28
   tasks whose footprint was usable (88%; 84% of all 186, counting the other task's 7 as
   abstentions; a median 44% of the Python source outside the tests) with no silent error, and the
   16 reconstruction regimes made no silent error (1,112 verdicts summed over regimes, all on the
   179 candidates of those 28 tasks; 335 of them on correct patches, where a false reject could
   show; 95% interval 0-12.3%) ([run](results/heldout2_run.txt),
   [report](results/heldout2_report.txt), [every regime](results/heldout2_table.md)). A recount by a
   separate script ([recount_dyn.py](scripts/recount_dyn.py), which shares no code with the harness
   or its analysis) gives the same counts from the raw results, committed with those of the two runs
   on the frozen harness ([results/data](results/data/)). One failed trace again answered none of
   the candidates. With each task one trial, a zero on the 28 tasks given a verdict puts the share
   of tasks with a silent error below 12.3% (the upper end of the exact 95% interval), which does
   not exclude the 7% of the frozen harness on the first set (7 of 97). This set also exercised
   mostly the footprint regimes: the trace and stitch regimes answered in only 2 of its tasks. In
   the footprint regimes the frozen harness erred in 3 of the first set's 97 tasks (porespy,
   geopandas and the flaky flake8 test). Post hoc, at that rate 28 tasks show no silent error 41% of
   the time, and at the rate of 7 in 97, 12% of the time: chances of seeing a zero, not bounds. The
   fixed harness also runs a quiet disagreement three more times, together with the real run, and
   counts it apart from the silent errors only if most runs of the reconstruction gave the verdict
   most real runs gave (`--recheck 3`, fix F in [causes](results/heldout_causes.md#fixes)); the
   frozen harness of the first set counted the first draw. On this set no candidate's run disagreed
   quietly, so the rule changed no count. The sets also differ: this one holds tasks the eligibility
   rule had left out for their number of distinct patches, and two thirds of its candidates are
   wrong patches
   ([results](results/heldout_causes.md#the-fixed-harness-on-the-second-held-out-set)).
8. **Disclosed at function grain with static facts, most tasks become environments that tell a fix
   from a failure, and for patches written in the real repository the reward they give barely
   tilts.** Counted by task, what one failed trace showed gives the real verdict on a correct and on
   a wrong candidate in 6 of the 104 development tasks and in none of the held-out tasks (0 of 100,
   0 of 29); the base and gold runs' footprints at function grain with their facts
   (`fp_both_funcs`), which hold nothing of a trace, do in 91 of 104, 80 of 100 and 23 of 28 ([task
   yield](results/task_yield.md)). The base run's footprint alone (`fp_base_funcs`, which needs no
   gold patch, though it does need the test patch and the test lists) does in 75 of 104, 77 of 100
   and 21 of 28. Among the candidates `fp_both_funcs` answers, the share of correct patches differs
   from their share among all candidates by +2.3, +1.7 and −0.3 points (it answers wrong candidates
   0.91, 0.93 and 1.01 times as often as correct ones). With the base run's lines alone (`fp_base`)
   the share falls by 5.0 and 8.4 points on the development tasks and held-out set 1, almost all of
   it within tasks, where more of the correct patches' runs logged a gap (53% against 39%, 62%
   against 48%); held-out set 2's −10.6 points (95% interval −23.0 to +1.3) come mostly (−9.7) from
   which tasks are answered ([selection effect](results/selection_effect.md)). From one failed trace
   most abstaining runs never start a test: in 80% to 88% of them no required test had an outcome,
   and in almost all of those an import failed ([why the grader
   abstains](results/abstention_kinds.md)). These counts were read from the published results after
   the runs.

## What this gives a trace-to-environment pipeline

What a pipeline must supply to grade with a ghost, and what the audit used:

| input | who supplies it | in the audit |
|---|---|---|
| the world: the lines a reconstruction holds | from a trace, `ghostrepo world` or your own adapter ([Scope](#try-it)); from the owner, `ghostrepo footprint` (one run, without static facts: not a measured regime) and `disclose` | the SWE-agent parser's worlds (trace regimes) and footprint runs on the base and the gold-patched checkout, with static facts except in `fp_both_funcs_nofacts` (footprint regimes) |
| the verifier: test files, `conftest.py` and pytest configuration, with the test patch | the owner, as a checkout `build --verifier-from` copies it from | given whole in every run, with the task's test patch applied |
| an interpreter with pytest below 9.2 and the repository's dependencies, not the repository | you, with the dependency list from the owner (a lock file) or guessed | a virtualenv per task, installed from the real checkout, the editable install's hooks removed; pytest 8.3.2 or older |
| which tests decide | you | the `FAIL_TO_PASS` and `PASS_TO_PASS` tests that passed with the gold patch in the real checkout |
| the candidate patch | the agent; restore the verifier after applying it (or refuse a patch with a hunk on a verifier path), and refuse a patch with a hunk on the filler | the final patches of SWE-agent runs, written in the real repository |
| a sandbox | you | not part of the harness |

* **A grader that says when it does not know.** Inside a function every unwitnessed line raises when
  it runs; at module level, lookups of names the reconstruction lacks are logged, and so are imports
  of stub modules and reads of partly known data. At class level, with static facts, so is any use
  of a name only hidden lines bind; without them a failed lookup there is caught only after the run,
  from the test output. A run that leaves witnessed code therefore usually says what it needed: a
  file and line, a module or a name. A run that logged none of these gets the real repository's
  verdict if the world is exact (A0: every line the world holds is the base commit's line at that
  number, and every length is the file's; [Finding 2](#findings) finds 99.996% of the SWE-agent
  parser's lines exact, and a world written by another parser must be checked the same way) and
  under three assumptions ([soundness contract](docs/soundness.md#soundness-contract)): A1,
  unwitnessed lines at module and class level hold whole statements that bind names the witnessed
  code does not bind, and do nothing else; A2, files and modules not known to exist do not exist;
  A3, hidden lines do not change the static meaning of witnessed code. The assumptions leak, and the
  harness has known bugs ([Known holes](docs/soundness.md#known-holes)); the audits count what they
  cost: on the development tasks, 118 silent errors in 8,458 verdicts, all false rejects, before the
  fixes they led to, and 1 in 8,861 after; on 100 held-out repositories, 86 in 5,848, before the
  fixes that run led to; after them, on a second held-out set (29 graded tasks), none in 1,112
  (95% interval 0-12.3%).
* **At about the cost of the real repository.** A run the grader answers in a reconstruction built
  from the verifier footprint with static facts (`fp_both_funcs`) takes a median 1.05 to 1.13 times
  as long as the same candidate's run in the real repository, against 1.00 to 1.03 in the
  whole-repository control, and a run from one failed trace, which mostly stops at an import and
  abstains, less ([grading cost](results/grading_cost.md)). These tests are short (the real runs'
  median is 0.7 to 1.3 seconds), and building a reconstruction is not timed.
* **A check a pipeline can run itself.** Before grading candidates in a reconstruction, run the
  task's reference fix and the unpatched code there, and drop the reconstruction if either gets the
  wrong verdict with nothing logged. Post hoc, on held-out set 1 that would have left 1 of the 86
  silent errors (a flaky test's false accept) and kept 97% of the verdicts: all 85 false rejects were
  in the 19 of 1,600 reconstructions where the gold patch failed quietly. On the development tasks
  and set 2 no reference run got a wrong verdict, so it drops nothing there, and the development
  run's one error, from a test that downloads a file, stays ([reference
  check](results/reference_check.md), committed before the third set's results were read).
* **Disclosure on demand.** An abstention names what it needs. `ghostrepo/ask.py` answers it from the
  real repository at a fixed grain: the function around a gap; for code that runs at import, the
  module's skeleton and those of the modules it imports; a data file whole; a directory's entries,
  the directories among them made with their own entries unknown (the listed directory is then
  whole, and a namespace package if no `__init__.py` is among them, unless it holds what no listing
  names and no build makes: a link to a directory, a directory with no file below it, version
  control, a virtual environment, a cache, `PKG-INFO`, or bytecode or package metadata that no build
  copies; or unless a part of its own path is one below which the builder makes nothing, as a
  package directory named `venv`, whose modules a failed import then asks for: `scripts/ask_run.py`
  gives no verdict on a run whose import of a module the world knows exists failed with only an
  any-tier record); whether a module is missing (not one the real repository has as a directory
  with no module file, a namespace package's portion, which it lists); whether a package has an
  `__init__.py`, which a name missing from a package whose `__init__.py` is unknown asks as well as
  for the file; that a file asked for is missing (recorded the first time, also where the world
  implied it); for a gap at a line the reconstruction has but the
  copy a candidate patch made gave up (the patched file did not compile with what is known), the
  whole file; and the static facts of each file it discloses. In `scripts/ask_run.py`, a round after
  one that disclosed nothing a run can act on (only paths the repository lacks) also lists the
  directory above each path found missing anew, so that a test that makes up a new name each run
  (a uuid4) finds the next one known missing. Every disclosed line is listed by number, so what was
  disclosed and why can be audited. The [quickstart](examples/quickstart) shows it end to end; its
  coverage on the audit's tasks is not reported here.
* **The verifier footprint.** The lines the tests execute on the base and the gold-patched
  repository, made syntactically whole, at line or function grain (`ghostrepo/footprint.py`). It is
  a disclosure rule, not a guarantee: at line grain (`fp_gold`) the gold patch passes in 58 of 102,
  65 of 104, 42 of 100 and 15 of 28 reconstructions built from its own footprint (development before
  and after the fixes, held-out sets 1 and 2). Whole functions from the base and gold runs with
  static facts (`fp_both_funcs`) bring that to 97 of 102, 100 of 104, 87 of 100 and 25 of 28.
* **A memorization test** for any LLM-completed environment: phrases a completion could only know by
  recall (`scripts/llmfill_grade.py`, `scripts/llmfill_memo_summary.py`), and a check that the
  completion did not write the fix into the environment (`scripts/llmfill_fixrecall.py`).

## Documentation

* [Data and method](docs/method.md): the trajectories and tasks; how a trace becomes a witnessed
  world and a ghost repo; static facts; the regimes; the audit's design; the LLM-completion arm and
  its memorization test.
* [Reward fidelity on the development tasks](docs/dev-audit.md): every regime's numbers on the
  audit's 102 graded tasks.
* [Held-out validation](results/heldout_protocol.md): the protocol and task list, fixed before the
  run, and the [freeze record](results/heldout_freeze.txt) of the harness it ran; the
  [run](results/heldout_run.txt), its [report](results/heldout_report.txt) and
  [table](results/heldout_table.md), and the [cause of each silent error](results/heldout_causes.md)
  with the [fixes](results/heldout_causes.md#fixes) made after the run.
  The same frozen harness on the development tasks: [run](results/devfrozen_run.txt),
  [table](results/devfrozen_table.md). The second held-out set: its
  [protocol and task list](results/heldout2_protocol.md), committed before any of its tasks was run,
  the [freeze record](results/heldout2_freeze.txt), the [run](results/heldout2_run.txt), its
  [report](results/heldout2_report.txt) and [table](results/heldout2_table.md), and
  [what it shows](results/heldout_causes.md#the-fixed-harness-on-the-second-held-out-set). An
  [addendum](results/heldout_addendum.md) to the first two freeze records lists earlier uses of their
  repositories that the records missed. The third held-out set: its
  [protocol](results/heldout3_protocol.md), [task list](results/heldout3_tasks.json) and [freeze
  record](results/heldout3_freeze.txt), committed before any of its tasks was built, run or graded,
  the [run](results/heldout3_run.txt), its [report](results/heldout3_report.txt) and
  [table](results/heldout3_table.md), and [what the protocol asked,
  answered](results/heldout3_summary.md).
* Post hoc, from the raw results of the four runs on frozen harnesses: [how many tasks get an
  environment that can tell a fix from a failure](results/task_yield.md), [what a learner trained on
  the abstaining grader's verdicts sees](results/selection_effect.md), [why the grader
  abstains](results/abstention_kinds.md), [what a verdict costs](results/grading_cost.md), [what
  checking each reconstruction with the task's reference runs would have
  kept](results/reference_check.md), and, from those results with the extracted tasks and the
  repositories' clones, what the holes known open could have touched
  ([development](results/known_open_devfrozen.json), [held-out set
  1](results/known_open_heldout.json), [held-out set 2](results/known_open_heldout2.json), [held-out
  set 3](results/known_open_heldout3.json)).
* [Rebuilding a repository from your own traces](docs/own-traces.md): the converter for another
  agent's traces, what each fact in a world claims and what to leave out, with
  [an example](examples/own_traces/README.md) run end to end.
* [Soundness contract](docs/soundness.md): what a run that logged nothing guarantees, under which
  assumptions, and the [known holes](docs/soundness.md#known-holes).
* [Self-audit log](docs/self-audit.md): every flaw the reviews found, how, and its fix, or that it
  is still open.
* [Reproduce](docs/reproduce.md): the commands behind every number, and the raw results of the four
  runs on frozen harnesses ([results/data](results/data/)), from which their reports, tables and
  figures regenerate without running a task.
* [Tests](tests/README.md): the smoke tests, the full suite and what it needs.
* [Related work](docs/related-work.md).

## Limitations

* Python repositories and one trace format only: SWE-agent trajectories as
  `nebius/SWE-agent-trajectories` stores them; other traces need an adapter that writes the world
  file ([Scope](#try-it), [your own traces](docs/own-traces.md)).
* One task per repository in the dynamic audit; candidates come from the same agent family.
* A1 and A2 are assumptions, and they leak more than their wording suggests. Hidden import-time side
  effects, hidden class-level code, files nobody mentioned and existence probes can change a verdict
  without a signal ([Known holes](docs/soundness.md#known-holes), [`redteam/`](redteam/README.md)).
* In the development audit, on the harness before its fixes, the builder gave up a witnessed
  definition to make room for a fill (yamlsettings) and turned a file into a directory (ipopo), tools
  that read code instead of running it saw the filler (vector, flake8-bugbear), the whole-file
  baselines were built without tree facts (diff_cover, mkdocs), and the loader's builtins mapping hid
  `getattr` from the C pickler (EZyRB). These caused 88 of its 118 silent errors; 30 (submitit) came
  from an unlogged existence probe (A2). The first freeze (`77d100a`) came after their fixes; on the
  same tasks it made 1 silent error, from another cause (a test that downloads a file).
* The development audit's check for a missing module of the repository used the real repository's
  file list ([Reward-fidelity audit](docs/method.md#5-reward-fidelity-audit)); a grader without it
  would have made 30 more silent errors there. Since `e5eb882`, before the first freeze, the harness
  and `ghostrepo grade` decide it without that list (`RepoTops` in `ghostrepo/runner.py`), so the
  four runs on frozen harnesses were graded without it, and their numbers include what that costs.
* The self-audit log shows that every round of auditing but the second and third held-out runs found
  something, the first held-out run included: five holes that had caused no silent error on the
  development tasks ([causes](results/heldout_causes.md)); the second, on fewer tasks, found none,
  and neither did the third. The red team
  attacked two surfaces, class bodies and the file system (the import system only through
  file-system probes). Introspection of hidden text, control flow around gaps, patch application and
  process boundaries were not attacked, and the audit itself found silent errors in the first of
  these, introspection of hidden text (flake8 and numba reading the filler). Nor were the harness's
  own hooks, which the interpreter sees too: the audit found a silent bug there as well (EZyRB's
  builtins), and a review of its fix found more, some still open ([Known
  holes](docs/soundness.md#known-holes)).
* The second held-out set is small: with no silent error on its 28 tasks given a verdict, it puts
  the share of tasks on which the fixed harness errs silently below 12.3% (the upper end of the
  exact 95% interval), which does not exclude the 7% of the frozen harness on the first set, and its
  verdicts came almost all from the footprint regimes ([Finding 7](#findings)). The third set, on
  99 tasks given a verdict, puts it below 3.66%, and the two pooled below 2.86% (0 of 127), but its
  candidates are lopsided: 22 of 649 pass in the real repository, in 7 tasks
  ([summary](results/heldout3_summary.md)). The first set was
  not run again in full on the fixed harness (17 of its tasks were, before the freeze).
* Besides what each fix leaves open, three holes found after the fixes are open in the frozen
  harness (`23638ed`). A link to a directory is copied only into the control, so in the other
  regimes the directory that holds it can be judged whole and the link's path known absent, and a
  run that uses a path through the link, or lists that directory, can differ from the real run with
  nothing main-tier logged ([freeze record](results/heldout2_freeze.txt)). A candidate is applied to
  a reconstruction by position, without comparing its removed and context lines with what the
  reconstruction knows there, while in the real checkout `git apply` (or GNU patch with fuzz 3, when
  `git apply` refuses the patch) places each hunk by its context, so a patch whose context is not at
  the positions it names is applied at different places in the two runs. And a patch whose removed
  or context lines are the filler is not refused ([third freeze
  record](results/heldout3_freeze.txt), "Known open before this run"; [Known
  holes](docs/soundness.md#known-holes)). Counted post hoc on the first three runs on frozen
  harnesses (`scripts/known_open_counts.py`): 2 of 120, 4 of 115 and 1 of 32 tasks track a link to a
  directory (set 2's one, reframe-hpc__reframe-2656, got no verdict in any reconstruction regime:
  its footprint was unusable and its trace regimes answered nothing, so set 2 did not exercise this
  hole); no candidate of the graded tasks (1,242, 1,018 and 186, 3 of them without a real
  verdict) has a hunk whose removed and context lines are not the base file's at the position it
  names; `git apply` refuses 15, 3 and 8 of them, each for a binary part without a full index line,
  and the 180 runs that answered one of those all gave the real verdict. Every candidate was written
  in a real repository, so these runs do not measure the filler case.
* Held out means that no task of a held-out set was built, run or graded before its run, not that no
  file of its repositories was read: a red team's pattern scans read the Python files of every
  repository of both sets (keeping only the share of repositories using each pattern), and tests of
  the ghost-file builder and a check of the parser read files of 51 of the first set's 115
  repositories and 7 of the second's 32, uses their freeze records do not list
  ([addendum](results/heldout_addendum.md)). Without the tasks of those 51 and 7 repositories, post
  hoc, the first set's share of tasks in which a reconstruction rejected the gold patch with nothing
  logged (a *quiet gold rejection*) is 4/55 (7.3%) against 7/98 (7.1%), and the second set's is
  0/22.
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
  [results/llmfill_fidelity.json](results/llmfill_fidelity.json) (the 23 with at least 20 phrases),
  leaving out one at a time, with `spearman()` of `scripts/llmfill_fidelity.py` and its defaults
  (10,000 permutations, seed 0); [Reproduce](docs/reproduce.md) gives the command.
* Disclosure on demand (`ghostrepo/ask.py`) is shown end to end on the quickstart; its coverage and
  cost on the audit's tasks are not reported here. A protocol for measuring them on the held-out
  sets' graded tasks, written before that run, is [results/ask_protocol.md](results/ask_protocol.md).

## Relation to [trace-contract](https://github.com/raj200501/trace-contract)

`trace-contract` is about the verifier side of a single task: correction-aware verifiers, triage of
false accepts and false rejects, sandboxed grading and Harbor export. This repository is about the
environment side: what a trace alone lets you rebuild, how wrong a grader built on it can be, how to
make it abstain instead of guessing, what an owner must disclose, and whether LLM completion hides the
gap by remembering public code. The code shares nothing with it.
