# Ghost repos: grading agents in environments rebuilt from a trace, with a grader that abstains on what it was not shown

[SF Data](https://sfdata.com) turns *production traces of agents pushed past their limits* into
reproducible training environments. When a trace comes from a customer, the repository behind it is
private: the trace is all there is, and a coding agent's trace shows about **1% of the repository**.
This project measures, against ground truth, what an environment built from what a trace shows is
worth as a grader. It builds one that says when it does not know, and counts how often that grader
is wrong anyway. It is an independent study on public data (SWE-agent trajectories on open-source
repositories, whose real code stands in for the private repository), not affiliated with SF Data.

Two ways to turn a trace into an environment:

* **complete it**: have a language model write everything the trace did not show (the approach of
  Terminal-Universe and Trace2Eval; SWE-World goes further and has a model stand in for execution
  itself; see [Related work](docs/related-work.md#related-work));
* **ghost it** (this repository): keep the lines the trace witnessed, at their line numbers, and make
  the rest *loud*: inside a function an unwitnessed line raises when it runs, and at module level a
  lookup of a name that hidden code would bind is logged (at class level only with static facts;
  without them such a miss is caught after the run, from the test output). A grader then gives a
  verdict only on runs that logged nothing of this kind, and abstains on the rest. A **silent
  error** is a verdict that differs from the real repository's; an abstention is not a verdict.

Both are checked against the real repositories: real agent patches (passing and failing) are graded
in the real checkout and in each reconstruction, and LLM completions are also checked for recall of
the original code.

**Result.** From one failed trace (`trace_f0`) the grader answered none of the candidate patches on
either held-out set. It answers most of them once the repository's owner runs the tests and
discloses the *verifier footprint*: every function the tests execute in the real repository (on the
base commit: `fp_base_funcs`; on the base and with the gold patch: `fp_both_funcs`), with its
*static facts* (the names each line binds and every scope's extent, without the code). There were
four runs, one per column below. The development tasks were graded on the harness before the fixes
their audit led to, and again on the harness frozen after those fixes (`77d100a`). Two held-out
sets, of one task from each of 115 and of 32 repositories outside the development audit, none of
whose tasks had been built, run or graded before, were each graded under a protocol committed before
the run: the first on that frozen harness, the second on the harness fixed after the first and
frozen again (`23638ed`). A third held-out set, one task from each of 145 repositories none of whose
tasks the study had built, run or graded, was pre-registered before any of its tasks ran
([protocol](results/heldout3_protocol.md), [freeze record](results/heldout3_freeze.txt)), to be
graded on the same frozen harness (`23638ed`) in a run that ends by 2026-12-31 00:00 UTC at the
latest (a task without a result then is listed as not run); no result of it is reported here yet.

| | development, before the fixes | development, frozen `77d100a` | held-out set 1, frozen `77d100a` | held-out set 2, frozen `23638ed` |
|---|---:|---:|---:|---:|
| tasks graded, of the set | 102 of 120 | 104 of 120 | 100 of 115 | 29 of 32 |
| candidate patches graded (correct in the real repository) | 1,224 (614) | 1,241 (624) | 1,016 (476) | 186 (62) |
| one failed trace (`trace_f0`): candidates answered | 7% | 6% | 0% | 0% |
| footprint at function grain (`fp_base_funcs`, `fp_both_funcs`): Python source disclosed (median) | 43% | 43% | 55% | 44% ¹ |
| footprint of the base run, with facts (`fp_base_funcs`): answered; silent errors / verdicts | 73%; 8 / 898 | 76%; 0 / 938 | 77%; 10 / 786 | 82%; 0 / 147 ¹ |
| footprint of the base and gold runs, with facts (`fp_both_funcs`): answered; silent errors / verdicts | 82%; 8 / 1,009 | 85%; 0 / 1,056 | 80%; 10 / 816 | 88%; 0 / 157 ¹ |
| the same without facts (`fp_both_funcs_nofacts`): answered | 58% | 59% | 44% | 48% ¹ |
| all 16 reconstruction regimes: silent errors / verdicts | 118 / 8,458 | 1 / 8,861 | 86 / 5,848 | **0 / 1,112** |
| all 16 reconstruction regimes: tasks with a silent error, of those given a verdict | 8 ² | 1 of 104 | 7 of 97 | 0 of 28 |
| whole-repository control (`control_full`): silent errors / verdicts | 0 / 1,223 | 0 / 1,241 | 0 / 995 | 0 / 186 |

¹ Over 179 candidates in 28 tasks: one task's footprint was degenerate (reframe-2656), and the
regimes built from a footprint leave that task out ([report](results/heldout2_report.txt)).

² Of the 102 graded tasks; the committed results of that run do not record how many of them were
given a verdict.

![Second held-out set, every regime: Python source disclosed, correct patches the strict grader
rejects, candidates the abstaining grader answers, silent
errors](results/figures/heldout2_fidelity.png)

*Held-out set 2, every regime. The same panels for held-out set 1:
[heldout_fidelity.png](results/figures/heldout_fidelity.png). Every regime's numbers:
[development, before the fixes](docs/dev-audit.md#reward-fidelity),
[development, frozen](results/devfrozen_table.md), [set 1](results/heldout_table.md),
[set 2](results/heldout2_table.md).*

Each of the 86 silent errors on held-out set 1 has a traced cause: five holes in the harness and one
flaky test ([causes](results/heldout_causes.md)). The holes were fixed and the harness frozen again;
on held-out set 2 it made none. Twenty-eight tasks with a verdict are too few to show that the fixes
lowered the share of tasks with a silent error: at set 1's rate (7 of the 97 tasks given a verdict),
a run of 28 such tasks shows none 12% of the time. A grader that abstains is only as sound as its
last audit against repositories it has not seen;
[what the numbers do not cover](#what-the-numbers-measure-and-what-they-do-not) follows.

**Completing the trace instead.** On 30 tasks chosen for few unwitnessed lines, a language model's
completion of one failed trace gave the real verdict for 93% of 360 candidate patches, with no false
accept, where the ghost of the same trace, on the harness before the fixes, answered 7% of them (24
verdicts, 6 wrong, all in one task). But the completions partly recite the repository from memory,
and across 23 repositories they graded worse where they recalled less (Spearman ρ = −0.45, p = 0.03,
a correlation: see [Limitations](#limitations)); a private repository offers nothing to recall. A
ghost names what it needs instead, and the owner can answer by disclosing it (`ghostrepo disclose`;
shown on the [quickstart](examples/quickstart), not measured at scale).

## What the numbers measure, and what they do not

* **The tests are given whole.** In every reconstruction regime and in the control, the verifier
  (test files, `conftest.py`, pytest configuration), the repository's binary files and the files its
  install generates are given whole, and the LLM completions have the verifier and the binary files
  whole too ([Regimes](docs/method.md#4-regimes)). Only the rest of the repository is rebuilt; a
  pipeline that must also rebuild its tests from a trace is not measured.
* **The gold patch decides which tests count.** A candidate passes, in the real checkout and in a
  reconstruction alike, when every `FAIL_TO_PASS` and `PASS_TO_PASS` test that passed with the gold
  patch in the real checkout passes (`REQ` in `scripts/dyn_run.py`). A task was left out when no
  `FAIL_TO_PASS` test both passed with the gold patch and failed on the base. A pipeline without a
  reference solution must choose its tests another way; that choice is not measured.
* **Most verdicts need the owner.** From one failed trace the grader answered 0-7% of candidates.
  The footprint regimes need the owner to run the tests in the real repository and disclose every
  function they execute (a median 43-55% of the Python source), plus static facts, which that share
  does not count (on the development tasks a median 26 KB of JSON per task in `fp_both_funcs`, 28%
  of the size of the repository's Python source). `fp_both_funcs` also needs the gold patch;
  `fp_base_funcs` does not. Without facts the same footprint answered 44-59%.
* **Abstention is not neutral.** Among the candidates the grader answers, the share of correct
  patches differs from that among all candidates: by −5.0 to −10.6 points with the line-grain
  footprint (`fp_base`; the task-clustered 95% interval excludes 0 in the three larger runs), by +1.7
  to +2.3 points with `fp_both_funcs` in the three larger runs (the interval excludes 0; −0.3 on
  set 2), and by an amount no run tells apart from 0 with `fp_base_funcs` (`answered_pass_shift` in
  `results/reward_fidelity.json`, `devfrozen_fidelity.json`, `heldout_fidelity.json` and
  `heldout2_fidelity.json`). A reward computed from answered runs alone carries that shift.
* **The numbers come from the audit's grader, not from `ghostrepo grade`.** The audit's scripts
  (`scripts/dyn_run.py`, `scripts/analyze_dyn.py`) share the builder, the hooks and the patch code
  with the command-line tool, but decide a verdict over the gold-validated tests above.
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
  or older, which makes a lookup that the grader counts against a verdict: in the three runs on
  frozen harnesses, 226 candidate runs on the development tasks, 174 on set 1 and 19 on set 2
  abstained for that lookup alone with all their records known, and the verdicts they would have had
  agree with the real ones; 79 more are undecided, their records not all known
  ([third protocol](results/heldout3_protocol.md), item 6). pytest 8.4 to 9.1 do not make it, so
  with them the grader would also answer these runs. No run used those versions, the agreement above
  was found after the runs, and the third set tests it out of sample. pytest 9.2 makes another
  lookup.

**Terms.** A *candidate* is an agent's patch for the task; its *real verdict* is pass or fail in the
real checkout, and the *gold patch* is the task's reference fix. On each candidate the grader gives
a *verdict* (it *answers*) or *abstains*; a *silent error* is a verdict that differs from the real
one. A *main-tier record* is a log entry that withholds a verdict by itself (a gap that ran, a name
the reconstruction lacks, a module of the repository it lacks when the test output reports it
missing, a read of partly known data). A *regime* is what a reconstruction is built from ([the
16](docs/method.md#4-regimes)); `control_full` is the whole repository built the same way. The
*verifier footprint* is what the tests execute in the real repository, which its owner discloses;
*static facts* describe hidden lines without their code (the names each line binds, every scope's
extent, each line's indentation).

## Try it

Linux, Python 3.10 or later (on Debian or Ubuntu, `apt install python3-venv` first). From the
repository root:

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
  the interpreter `--python` names (by default the one running `ghostrepo`), which can be the task's
  own: the three runs on frozen harnesses ran their tests on CPython 3.9.25 (`task_interpreters` in
  their `results/*_fidelity.json`; the first development run did not record its interpreter;
  [Reproduce](docs/reproduce.md)).
* Nothing is sandboxed: `grade` and `footprint` run the patch's and the tests' code with your
  permissions. Use a container. They stop only pytest, at their timeout: a process the tests start
  and leave running is not stopped ([Known holes](docs/soundness.md#known-holes), Supervision).
* `footprint` runs the tests in the checkout it is given, so what they write lands there; in a git
  checkout it first runs `git status` there, which updates git's index. It also sets the access time
  of every file and directory below the checkout to 0 before the run, and after it sets back those
  the run did not read (`AtimeReads` in `ghostrepo/footprint.py`). It sees what C code and other
  programs read only through those access times: on a `noatime`, `nodiratime` or read-only mount it
  warns, prints `"atime": false`, and the world may lack what they read. Give it a disposable copy.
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
2. **What a trace shows is exact.** Replaying file views, search hits and the agent's own edits back to
   base-commit line numbers, 421 of 10,612,185 witnessed lines differ from the real line (99.996%
   exact).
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
   verdicts, 6 of them silent errors, all in submitit); and they erred less where the model recalled
   more (Spearman ρ = −0.45, p = 0.03). Validating LLM-completed environments on public repositories
   may therefore measure, in part, the model's memory of those repositories, which a customer's
   private repository does not offer (the evidence is a correlation over 23 repositories; see
   [Limitations](#limitations)).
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
   trajectories of the 120 audit tasks that partly show a Python file (7.5%), a hidden line changes a
   static property of the visible code: a hidden `yield` makes a function a generator, a hidden
   `@property` line changes what an attribute is, a hidden rebinding changes a module's final value.
   In another 155 (3.7%), a hidden module- or class-level statement has a side effect the
   reconstruction skips. No gap runs, so nothing would be logged. *Static facts* (the names each line
   binds, every scope's extent, each line's indentation) make the loader enforce these properties
   without showing code. The audit ran before they covered hidden class-level code (an overriding
   `__init__`, a missing method whose name another class defines, a hidden subclass that registers
   itself); since then they do, except for the cases listed under [Known holes](docs/soundness.md#known-holes).
   They are still a disclosure, at a median 52% of the size of the source they describe
   ([details](docs/method.md#3-static-facts-what-hidden-lines-change-without-running)).
6. **On repositories outside the audit, the frozen grader met holes that had caused no silent
   error on the development tasks.** The harness was frozen (`77d100a`) and run on one task from each
   of 115 repositories outside the audit, none of whose tasks had been built, run or graded before
   (the [freeze record](results/heldout_freeze.txt) lists the earlier uses of their trajectories; an
   [addendum](results/heldout_addendum.md) lists four more, found later, that read files of some of their
   repositories),
   under a [protocol](results/heldout_protocol.md) committed before the run. Of
   100 graded tasks (1,016 candidate patches), the whole-repository control made no silent error in
   995 verdicts, and the verifier footprint with static facts (`fp_both_funcs`) answered 80% of the
   candidates with 10 silent errors in 816 verdicts (on the development tasks the same frozen code
   answered 85%, with none in 1,056). Over all 16 reconstruction regimes the grader made 86 silent
   errors in 5,848 verdicts (1.5%: 85 false rejects and one false accept, in 7 of the 97 tasks given
   a verdict), where the same frozen code made 1 in 8,861 on the development tasks (104 graded; the one
   was a test that downloads a file, [run](results/devfrozen_run.txt)). Each one has a traced cause:
   five holes in the harness (witnessed code built into a scope not its own, `__init__.py` files
   known only to exist built empty, a file no trace showed, a data file read from C that the
   footprint did not see, a gap that numba compiled) and one flaky test. From one failed trace
   (`trace_f0`) the grader answered none of the candidates, and with static facts its 20 verdicts
   were all the same crash, caused by the first hole: 8 of them wrong, and 12 right only because
   those candidates fail in the real repository too. ([causes](results/heldout_causes.md),
   [every regime](results/heldout_table.md)) After the run, each hole was fixed with regression
   tests that fail before the fix and pass after it, and checked by replaying the runs that showed
   it; what each fix leaves open is listed with it ([fixes](results/heldout_causes.md#fixes)). These
   numbers stay those of the frozen harness.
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
   verdicts, the verifier footprint with static facts answered 88% of the candidates (a median 44%
   of the Python source) with none in 157, and the 16 reconstruction regimes made **no silent error
   in 1,112 verdicts** ([run](results/heldout2_run.txt), [report](results/heldout2_report.txt),
   [every regime](results/heldout2_table.md)). A recount by a separate script
   ([recount_dyn.py](scripts/recount_dyn.py), which shares no code with the harness or its analysis)
   gives the same counts from the raw results, committed with those of the two runs on the frozen
   harness ([results/data](results/data/)). One failed trace again answered none of the candidates.
   With each task one trial, a zero on the 28 tasks given a verdict puts the share of tasks with a
   silent error below 12.3% (the upper end of the exact 95% interval), which does not exclude the 7%
   of the frozen harness on the first set: at that rate a run of 28 tasks shows no silent error 12%
   of the time. The sets also differ: this one holds tasks the eligibility rule had left out for
   their number of distinct patches, and two thirds of its candidates are wrong patches
   ([results](results/heldout_causes.md#the-fixed-harness-on-the-second-held-out-set)).
8. **Disclosed at function grain with static facts, most tasks become environments that tell a fix
   from a failure, and the reward they give barely tilts.** Counted by task, what one failed trace
   showed gives the real verdict on a correct and on a wrong candidate in 6 of the 104 development
   tasks and in none of the held-out tasks (0 of 100, 0 of 29); the base and gold runs' footprints
   at function grain with their facts (`fp_both_funcs`), which hold nothing of a trace, do in 91 of
   104, 80 of 100 and 23 of 28 ([task yield](results/task_yield.md)). Among the candidates that
   grader answers, the share of correct patches differs from their share among all candidates by
   +2.3, +1.7 and −0.3 points. With the base run's lines alone (`fp_base`) it falls by 5.0 and 8.4
   points on the development tasks and held-out set 1, almost all of it within tasks, where more of
   the correct patches' runs logged a gap (53% against 39%, 62% against 48%); held-out set 2's −10.6
   points (95% interval −23.0 to +1.3) come mostly (−9.7) from which tasks are answered ([selection
   effect](results/selection_effect.md)). From one failed trace most abstaining runs never start a
   test: in 80% to 88% of them no required test had an outcome, and in almost all of those an import
   failed ([why the grader abstains](results/abstention_kinds.md)). These counts were read from the
   published results after the runs.

## What this gives a trace-to-environment pipeline

* **A grader that says when it does not know.** Inside a function every unwitnessed line raises when
  it runs; at module level, lookups of names the reconstruction lacks are logged, and so are imports
  of stub modules and reads of partly known data. At class level, with static facts, so is any use
  of a name only hidden lines bind; without them a failed lookup there is caught only after the run,
  from the test output. A run that leaves witnessed code therefore usually says what it needed: a
  file and line, a module or a name. A run that logged none of these gets the real repository's
  verdict under three assumptions ([soundness contract](docs/soundness.md#soundness-contract)): A1,
  unwitnessed lines at module and class level hold whole statements that bind names the witnessed
  code does not bind, and do nothing else; A2, files and modules not known to exist do not exist;
  A3, hidden lines do not change the static meaning of witnessed code. The assumptions leak, and the
  harness has known bugs ([Known holes](docs/soundness.md#known-holes)); the audits count what they
  cost: on the development tasks, 118 silent errors in 8,458 verdicts, all false rejects, before the
  fixes they led to, and 1 in 8,861 after; on 100 held-out repositories, 86 in 5,848, before the
  fixes that run led to; after them, on a second held-out set (29 graded tasks), none in 1,112.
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
  repository, made syntactically whole, at line or function grain (`ghostrepo/footprint.py`). It is a
  disclosure rule, not a guarantee: at line grain the gold patch passes in 58 of 102
  reconstructions built from its own footprint, and whole functions with static facts bring that to
  97 of 102.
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
  repositories that the records missed. The third held-out set, not yet graded: its
  [protocol](results/heldout3_protocol.md), [task list](results/heldout3_tasks.json) and
  [freeze record](results/heldout3_freeze.txt), committed before any of its tasks was built, run or
  graded.
* Post hoc, from the raw results of the three runs on frozen harnesses: [how many tasks get an
  environment that can tell a fix from a failure](results/task_yield.md), [what a learner trained on
  the abstaining grader's verdicts sees](results/selection_effect.md), [why the grader
  abstains](results/abstention_kinds.md), [what a verdict costs](results/grading_cost.md), [what
  checking each reconstruction with the task's reference runs would have
  kept](results/reference_check.md), and, from those results with the extracted tasks and the
  repositories' clones, what the holes known open could have touched
  ([development](results/known_open_devfrozen.json), [held-out set
  1](results/known_open_heldout.json), [held-out set 2](results/known_open_heldout2.json)).
* [Soundness contract](docs/soundness.md): what a run that logged nothing guarantees, under which
  assumptions, and the [known holes](docs/soundness.md#known-holes).
* [Self-audit log](docs/self-audit.md): every flaw the reviews found, how, and its fix, or that it
  is still open.
* [Reproduce](docs/reproduce.md): the commands behind every number, and the raw results of the three
  runs on frozen harnesses ([results/data](results/data/)), from which their reports, tables and
  figures regenerate without running a task.
* [Tests](tests/README.md): the smoke tests, the full suite and what it needs.
* [Related work](docs/related-work.md).

## Limitations

* Python repositories and SWE-agent traces only; the parser is specific to SWE-agent's tools.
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
  three runs on frozen harnesses were graded without it, and their numbers include what that costs.
* The self-audit log shows that every round of auditing but the second held-out run found something,
  the first held-out run included: five holes that had caused no silent error on the development
  tasks ([causes](results/heldout_causes.md)); the second, on fewer tasks, found none. The red team
  attacked two surfaces, class bodies and the file system (the import system only through
  file-system probes). Introspection of hidden text, control flow around gaps, patch application and
  process boundaries were not attacked, and the audit itself found silent errors in the first of
  these, introspection of hidden text (flake8 and numba reading the filler). Nor were the harness's
  own hooks, which the interpreter sees too: the audit found a silent bug there as well (EZyRB's
  builtins), and a review of its fix found more, some still open ([Known
  holes](docs/soundness.md#known-holes)).
* The second held-out set is small: with no silent error on its 28 tasks given a verdict, it puts
  the share of tasks on which the fixed harness errs silently below 12.3% (the upper end of the
  exact 95% interval), which does not exclude the 7% of the frozen harness on the first set. The
  first set was not run again in full on the fixed harness (17 of its tasks were, before the
  freeze).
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
  holes](docs/soundness.md#known-holes)). Counted post hoc on the three runs on frozen harnesses
  (`scripts/known_open_counts.py`): 2 of 120, 4 of 115 and 1 of 32 tasks track a link to a
  directory; no candidate of the graded tasks (1,242, 1,018 and 186, 3 of them without a real
  verdict) has a hunk whose removed and context lines are not the base file's at the position it
  names; `git apply` refuses 15, 3 and 8 of them, each for a binary part without a full index line,
  and the 180 runs that answered one of those all gave the real verdict. Every candidate was written
  in a real repository, so these runs do not measure the filler case.
* Held out means that no task of a held-out set was built, run or graded before its run, not that no
  file of its repositories was read: tests of the ghost-file builder and a check of the parser read
  files of 51 of the first set's 115 repositories and 7 of the second's 32, uses their freeze records
  do not list ([addendum](results/heldout_addendum.md)). Without those tasks, post hoc, the first set's
  share of quiet gold rejections is 4/55 (7.3%) against 7/98 (7.1%), and the second set's is 0/22.
* The LLM fills come from one model family, and the memorization test uses string literals as the
  probe. The link between recall and grading errors is a correlation across 23 repositories: it
  does not show that recall causes the accuracy (repositories a model knows well may also be easier
  to complete). It is also fragile. With any one of the 23 repositories left out, ρ is between
  −0.58 and −0.40, but with any of four of them left out, the permutation test's p is 0.058 to
  0.068, and with a fifth left out it is 0.0505, which 10,000 permutations do not tell apart from
  0.05; with each of the other 18 left out it is 0.047 or less. All five have little recall (4% of
  their phrases or less) and some wrong verdicts (1 to 6 of 12). This was computed post hoc from the
  per-task rows of [results/llmfill_fidelity.json](results/llmfill_fidelity.json) (the 23 with at
  least 20 phrases), leaving out one at a time, with `spearman()` of `scripts/llmfill_fidelity.py`
  and its defaults (10,000 permutations, seed 0); [Reproduce](docs/reproduce.md) gives the command.
* Disclosure on demand (`ghostrepo/ask.py`) is shown end to end on the quickstart; its coverage and
  cost on the audit's tasks are not reported here. A protocol for measuring them on the held-out
  sets' graded tasks, written before that run, is [results/ask_protocol.md](results/ask_protocol.md).

## Relation to [trace-contract](https://github.com/raj200501/trace-contract)

`trace-contract` is about the verifier side of a single task: correction-aware verifiers, triage of
false accepts and false rejects, sandboxed grading and Harbor export. This repository is about the
environment side: what a trace alone lets you rebuild, how wrong a grader built on it can be, how to
make it abstain instead of guessing, what an owner must disclose, and whether LLM completion hides the
gap by remembering public code. The code shares nothing with it.
