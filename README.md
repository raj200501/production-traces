# Ghost repos: grading agents in environments rebuilt from a trace, without the repository

[SF Data](https://sfdata.com) turns *production traces of agents pushed past their limits* into
reproducible training environments. When a trace comes from a customer, the repository behind it is
private: the trace is all there is, and a coding agent's trace shows about **1% of the repository**.
This project measures, against ground truth, what an environment built from what a trace shows is
worth as a grader, and builds one that does not lie about what it does not know. It is an independent study on
public data (SWE-agent trajectories on open-source repositories, whose real code stands in for the
private repository), not affiliated with SF Data.

Two ways to turn a trace into an environment:

* **complete it**: have a language model write everything the trace did not show (the approach of
  Terminal-Universe and Trace2Eval; SWE-World goes further and has a model stand in for execution
  itself; see [Related work](docs/related-work.md#related-work));
* **ghost it** (this repository): keep the lines the trace witnessed, at their line numbers, and make
  the rest *loud*: inside a function an unwitnessed line raises when it runs, and at module level a
  lookup of a name that hidden code would bind is logged (at class level only with static facts;
  without them such a miss is caught after the run, from the test output). A grader then gives a
  verdict only on runs that logged nothing of this kind, and abstains on the rest.

Both are checked against the real repositories: real agent patches (passing and failing) are graded
in the real checkout and in each reconstruction, and LLM completions are also checked for recall of
the original code.

**In short.** Completed by an LLM, one failed trace makes a good grader of a public repository (right
on 93% of candidate patches, on 30 tasks chosen for few unwitnessed lines), but the completions
recite the repository from memory and grade worse where they recall less; a private repository
offers nothing to recall. A ghost repo built from the same trace answers only 7% of those candidates
(6 of those 24 verdicts are wrong, all in one task, where a file-existence check went unlogged), but
it says why it abstains on the rest, and the owner can answer by disclosing code. Given the
*verifier footprint* (the functions the tests execute in the real repository, on the base and with
the gold patch: a median 43% of the Python source) and its *static facts* (the names each line binds
and every scope's extent, without the code), it answered 82% of the 1,224 candidates of the audit's
102 tasks, with 8 *silent errors* (verdicts that differ from the real repository's; an abstention is
not a verdict) in 1,009 verdicts.

**On repositories it had not been run on.** Frozen after that audit, the harness made 1 silent error
in 8,861 verdicts on the development tasks, and 86 in 5,848 on 100 held-out repositories (10 in 816
from the footprint, which answered 80% of their candidates): those repositories found five holes
that had caused no silent error on the development tasks. The holes were fixed, and the fixed harness
was frozen again and run, under a protocol committed before the run, on a second held-out set of 32
repositories: on the 29 tasks it graded it made **no silent error in 1,112 verdicts**, and answered
88% of candidates from the footprint. Twenty-eight tasks with a verdict are too few to show that the
fixes lowered the share of tasks with a silent error (the frozen harness had one in 7 of 97; at that
rate, 28 tasks would show none 12% of the time), but no new hole showed. A grader that abstains is
only as sound as its last audit against repositories it has not seen.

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
3. **LLM completion grades public repositories well, and is partly recitation.** On 35 repositories where an agent
   filled in everything a failed trace did not show, **30.2%** of 15,967 phrases from messages and
   docstrings that appear in none of the material the agent was given were written verbatim; the same phrases
   occur in the fills of *other* repositories 0.14% of the time. Among the 26 repositories with at least 20
   such phrases, the median is 24% and the maximum 89% (PEtab: 668 of 748 phrases, 123 of 138 long ones). The recall
   holds for long phrases (27% of phrases of ten words or more). None of it plants the fix: no fill
   wrote a long line the fix adds in code the trace never showed (0 of 29), while 13 of 24 long lines
   the fix removes came back verbatim. As graders, the completed environments of 30 audit tasks,
   chosen for few unwitnessed lines (20 to 2,500, fewest first), gave the real verdict for 93% of 360
   candidate patches, with no false accepts, where the ghost of the same trace answers 7%, with 6
   silent errors in those 24 verdicts (all in submitit); and they erred less where the model recalled more
   (Spearman ρ = −0.45, p = 0.03). Validating LLM-completed environments
   on public repositories therefore measures, in part, the model's memory of those repositories, which
   a customer's private repository does not offer. ([details](docs/method.md#6-llm-completion-and-the-memorization-test))
4. **A ghost repo grades what its owner disclosed, and abstains on the rest.** In the development
   audit (102 tasks, on the harness before the fixes this audit led to; the frozen harness on the same
   tasks is in 6), disclosing
   the verifier footprint (what the tests execute on the base and the gold-patched repository, whole
   functions at a time: a median 43% of the Python source) with its static facts lets the
   abstaining grader answer 82% of candidate patches, with 8 silent errors in
   1,009 verdicts; without the facts it answers 58%. One failed trace leaves it answering
   7%, with 6 silent errors in 85 verdicts (all in submitit). Over the 16 reconstruction
   [regimes](docs/method.md#4-regimes) (what a reconstruction is built from: one trace or all of a
   task's traces, as the lines they showed or as whole files, or the verifier footprint at line,
   function or file grain, alone or with one trace, with or without static facts; the
   whole-repository control is not among them) it made 118 silent errors in 8,458
   verdicts. Every one was a false reject. They come from 8 tasks, and the cause is
   identified in all of them. A pipeline that instead validates its
   environments on the gold patch keeps 12 of the 102 one-trace environments, and in those
   accepts 6% of wrong patches. ([details](docs/dev-audit.md#reward-fidelity))
5. **Hidden code changes the meaning of visible code without running.** In 7.5% of the trajectories
   of the 120 audit tasks (318 of 4,246 with a partially seen Python file), a hidden line changes a
   static property of the visible code: a hidden `yield` makes a function a generator, a hidden
   `@property` line changes what an attribute is, a hidden rebinding changes a module's final value.
   In another 155 (3.7%), a hidden module- or class-level statement has a side effect the
   reconstruction skips. No gap runs, so nothing would be logged. *Static facts* (the names each line
   binds, every scope's extent, each line's indentation) make the loader enforce these properties
   without showing code. The audit ran before they covered hidden class-level code (an overriding
   `__init__`, a missing method whose name another class defines, a hidden subclass that registers
   itself); since then they do, except for the cases listed under [Known holes](docs/soundness.md#soundness-contract).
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
   884), and the [freeze record](results/heldout2_freeze.txt) registered as open, besides what each
   fix leaves open, a class of hole found after the fixes (a link to a directory is copied only into
   the control, so in the other regimes the directory that holds it can be judged whole and the link's
   path known absent: a run that uses a path through the link, or lists that directory, can then
   differ from the real run with nothing main-tier logged). Under a
   [protocol](results/heldout2_protocol.md) committed before any of its tasks was built or run, it ran
   on one task from each of 32 repositories none of whose tasks the development, the first held-out
   run or the fixes had built, run or graded (the freeze record lists the earlier uses of their
   trajectories and clones; the [addendum](results/heldout_addendum.md) lists four more it missed). Of the 29 graded tasks (186 candidate patches, 62 of them correct), the
   whole-repository control made no silent error in 186 verdicts, the verifier footprint with static
   facts answered 88% of the candidates (a median 44% of the Python source) with none in 157, and the
   16 reconstruction regimes made **no silent error in 1,112 verdicts**
   ([run](results/heldout2_run.txt), [report](results/heldout2_report.txt),
   [every regime](results/heldout2_table.md)). A recount by a separate script
   ([recount_dyn.py](scripts/recount_dyn.py), which shares no code with the harness or its analysis)
   gives the same counts from the raw results, committed with those of the two runs on the frozen
   harness ([results/data](results/data/)). One failed trace again answered none of the candidates.
   With each task one trial, a zero on the 28 tasks given a verdict puts the share of tasks with a
   silent error below 12.3% (the upper end of the exact 95% interval), which does not exclude the 7% of the frozen harness
   on the first set: at that rate a run of 28 tasks shows no silent error 12% of the time. The sets also
   differ: this one holds tasks the eligibility rule had left out for their number of distinct patches,
   and two thirds of its candidates are wrong patches ([results](results/heldout_causes.md#the-fixed-harness-on-the-second-held-out-set)).

## What this gives a trace-to-environment pipeline

* **A grader that knows when it does not know.** Inside a function every unwitnessed line raises
  when it runs; at module level, lookups of names the reconstruction lacks are logged, and so are
  imports of stub modules and reads of partly known data. At class level, with static facts, so is
  any use of a name only hidden lines bind; without them a failed lookup there is caught only after
  the run, from the test output. A run that leaves witnessed code therefore usually says
  what it needed: a file and line, a module or a name. A run that logged none of these gets the real
  repository's verdict under three assumptions ([soundness contract](docs/soundness.md#soundness-contract)):
  A1, unwitnessed lines at module and class level hold whole statements that bind names the
  witnessed code does not bind, and do nothing else; A2, files and modules not known to exist do not
  exist; A3, hidden lines do not change the static meaning of witnessed code. The assumptions leak, and the harness has
  known bugs ([Known holes](docs/soundness.md#soundness-contract)); the audits count what they cost: on
  the development tasks, 118 silent errors in 8,458 verdicts, all false rejects, before the fixes
  they led to, and 1 in 8,861 after; on 100 held-out repositories, 86 in 5,848, before the fixes
  that run led to; after them, on a second held-out set (29 graded tasks), none in 1,112.
* **Disclosure on demand.** An abstention names what it needs. `ghostrepo/ask.py` answers it from the
  real repository at a fixed grain: the function around a gap; for code that runs at import, the
  module's skeleton and those of the modules it imports; a data file whole; a directory's entries,
  the directories among them made with their own entries unknown (the listed directory is then
  whole, and a namespace package if no `__init__.py` is among them); whether a package has an
  `__init__.py`, which a name missing from a package whose `__init__.py` is unknown asks as well as
  for the file; and the static facts of each file it discloses. Every disclosed line is listed by
  number, so what was disclosed and why can be audited. The [quickstart](examples/quickstart) shows
  it end to end; its coverage on the audit's tasks is not reported here.
* **The verifier footprint.** The lines the tests execute on the base and the gold-patched
  repository, made syntactically whole, at line or function grain (`ghostrepo/footprint.py`). It is a
  disclosure rule, not a guarantee: at line grain the gold patch passes in 58 of 102
  reconstructions built from its own footprint, and whole functions with static facts bring that to
  97 of 102.
* **A memorization test** for any LLM-completed environment: phrases a completion could only know by
  recall (`scripts/llmfill_grade.py`, `scripts/llmfill_memo_summary.py`), and a check that the
  completion did not write the fix into the environment (`scripts/llmfill_fixrecall.py`).

[`examples/quickstart`](examples/quickstart) runs the command-line tool on a ten-message trace: a
correct fix passes, a wrong one fails, and a run that reaches code the trace never showed abstains
with `"needs": ["calc/stats.py:13"]`; the owner's `disclose` answers with that function and the file's
static facts, and the rebuilt reconstruction gives every test the real repository's verdict.
To run it: `pip install -e . "pytest<9.2"` (Python 3.10 or later, while the tests it grades can run
on the task's own interpreter, as they did on Python 3.9 here; the package itself uses only the
standard library, but `grade` and `footprint` run the tests with pytest, and pytest 9.2 makes a lookup
that the grader counts against a verdict: [The grading pytest](docs/soundness.md#soundness-contract)),
then follow [examples/quickstart](examples/quickstart/README.md).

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
  [what it shows](results/heldout_causes.md#the-fixed-harness-on-the-second-held-out-set).
* [Soundness contract](docs/soundness.md): what a run that logged nothing guarantees, under which
  assumptions, and the known holes.
* [Self-audit log](docs/self-audit.md): every flaw the reviews found, how, and its fix, or that it
  is still open.
* [Reproduce](docs/reproduce.md): the commands behind every number, and the raw results of the three
  runs on frozen harnesses ([results/data](results/data/)), from which their reports, tables and
  figures regenerate without running a task.
* [Related work](docs/related-work.md).

## Limitations

* Python repositories and SWE-agent traces only; the parser is specific to SWE-agent's tools.
* One task per repository in the dynamic audit; candidates come from the same agent family.
* A1 and A2 are assumptions, and they leak more than their wording suggests. Hidden import-time side
  effects, hidden class-level code, files nobody mentioned and existence probes can change a verdict
  without a signal ([Known holes](docs/soundness.md#soundness-contract), [`redteam/`](redteam/README.md)).
* Beyond the assumptions, the builder gave up a witnessed definition to make room for a fill
  (yamlsettings) and turned a file into a directory (ipopo), tools that read code instead of running
  it saw the filler (vector, flake8-bugbear), the whole-file baselines were built without tree
  facts (diff_cover, mkdocs), and the loader's builtins mapping hid `getattr` from the C pickler
  (EZyRB). These caused 88 of the 118 silent errors; 30 (submitit) come from an unlogged
  existence probe (A2).
* The audit's check for a missing module of the repository used the real repository's file list
  ([Reward-fidelity audit](docs/method.md#5-reward-fidelity-audit)); a grader that lacks it would have made
  30 more silent errors here.
* The self-audit log shows that every round of auditing but the second held-out run found
  something, the first held-out run included: five holes that had caused no silent error on the development tasks
  ([causes](results/heldout_causes.md)); the second, on fewer tasks, found none. The red team
  attacked two surfaces, class bodies and the file system (the import system only through
  file-system probes). Introspection of hidden text, control flow around gaps, patch application and
  process boundaries were not attacked, and the audit itself found silent errors in the first
  (flake8 and numba reading the filler). Nor were the harness's own hooks, which the interpreter
  sees too: the audit found a silent bug there as well (EZyRB's builtins), and a review of its fix
  found more, some still open ([Known holes](docs/soundness.md#soundness-contract)).
* The second held-out set is small: with no silent error on its 28 tasks given a verdict, it puts the
  share of tasks on which the fixed harness errs silently below 12.3% (the upper end of the exact 95%
  interval), which does not exclude the 7% of the frozen harness on the first set. The first set was not run again in full
  on the fixed harness (17 of its tasks were, before the freeze). Besides what each fix leaves open,
  a hole found after the fixes is open: a link to a directory is copied only into the control, so in
  the other regimes the directory that holds it can be judged whole and the link's path known absent,
  and a run that uses a path through the link, or lists that directory, can differ from the real run
  with nothing main-tier logged ([freeze record](results/heldout2_freeze.txt), [Known holes](docs/soundness.md#soundness-contract)).
* Held out means that no task of a held-out set was built, run or graded before its run, not that no
  file of its repositories was read: tests of the ghost-file builder and a check of the parser read
  files of 51 of the first set's 115 repositories and 7 of the second's 32, uses their freeze records
  do not list ([addendum](results/heldout_addendum.md)). Without those tasks, post hoc, the first set's
  share of quiet gold rejections is 4/55 (7.3%) against 7/98 (7.1%), and the second set's is 0/22.
* The LLM fills come from one model family, and the memorization test uses string literals as the
  probe. The link between recall and grading errors is a correlation across 23 repositories: it
  does not show that recall causes the accuracy (repositories a model knows well may also be easier
  to complete).
* Disclosure on demand (`ghostrepo/ask.py`) is shown end to end on the quickstart; its coverage and
  cost on the audit's tasks are not reported here.

## Relation to [trace-contract](https://github.com/raj200501/trace-contract)

`trace-contract` is about the verifier side of a single task: correction-aware verifiers, triage of
false accepts and false rejects, sandboxed grading and Harbor export. This repository is about the
environment side: what a trace alone lets you rebuild, how wrong a grader built on it can be, how to
make it abstain instead of guessing, what an owner must disclose, and whether LLM completion hides the
gap by remembering public code. The code shares nothing with it.
