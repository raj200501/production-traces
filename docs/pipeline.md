# What this gives a trace-to-environment pipeline

Part of [Ghost repos](../README.md). This page lists what a pipeline that turns traces into
environments must supply to grade with a ghost repo, and what the audit used instead, then what the
study gives such a pipeline: a grader that says when it does not know, what grading costs, a check
the pipeline can run with the task's reference fix, disclosure on demand, the verifier footprint,
and a memorization test for environments an LLM agent completed. This was the README's section of
the same name (at `0d22afc`), moved here with its words unchanged and its links fixed; notes dated
2026-12-23 add the third held-out set's figures where they change what it says. The terms are in the
[glossary](glossary.md).

What a pipeline must supply to grade with a ghost, and what the audit used:

| input | who supplies it | in the audit |
|---|---|---|
| the world: the lines a reconstruction holds | from a trace, `ghostrepo world` or your own adapter ([Scope](running.md#scope)); from the owner, `ghostrepo footprint` (one run, without static facts: not a measured regime) and `disclose` | the SWE-agent parser's worlds (trace regimes) and footprint runs on the base and the gold-patched checkout, with static facts except in `fp_both_funcs_nofacts` (footprint regimes) |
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
  number, and every length is the file's; [Finding 2](findings.md) finds 99.996% of the SWE-agent
  parser's lines exact, and a world written by another parser must be checked the same way) and
  under three assumptions ([soundness contract](soundness.md#soundness-contract)): A1,
  unwitnessed lines at module and class level hold whole statements that bind names the witnessed
  code does not bind, and do nothing else; A2, files and modules not known to exist do not exist;
  A3, hidden lines do not change the static meaning of witnessed code. The assumptions leak, and the
  harness has known bugs ([Known holes](soundness.md#known-holes)); the audits count what they
  cost: on the development tasks, 118 silent errors in 8,458 verdicts, all false rejects, before the
  fixes they led to, and 1 in 8,861 after; on 100 held-out repositories, 86 in 5,848, before the
  fixes that run led to; after them, on a second held-out set (29 graded tasks), none in 1,112
  (95% interval 0-12.3%).

  *Note added 2026-12-23:* on a third held-out set (123 graded tasks), the same frozen harness made
  no silent error in 3,479 verdicts (exact 95% interval for the share of the 99 tasks given a
  verdict: 0 to 3.66%; [summary](../results/heldout3_summary.md)).

* **At about the cost of the real repository.** A run the grader answers in a reconstruction built
  from the verifier footprint with static facts (`fp_both_funcs`) takes a median 1.05 to 1.13 times
  as long as the same candidate's run in the real repository, against 1.00 to 1.03 in the
  whole-repository control, and a run from one failed trace, which mostly stops at an import and
  abstains, less ([grading cost](../results/grading_cost.md)). These tests are short (the real runs'
  median is 0.7 to 1.3 seconds), and building a reconstruction is not timed.

  *Note added 2026-12-23:* on the third held-out set the median is 1.14 with `fp_both_funcs` and
  1.06 in the control ([grading cost](../results/grading_cost.md)).

* **A check a pipeline can run itself.** Before grading candidates in a reconstruction, run the
  task's reference fix and the unpatched code there, and drop the reconstruction if either gets the
  wrong verdict with nothing logged. Post hoc, on held-out set 1 that would have left 1 of the 86
  silent errors (a flaky test's false accept) and kept 97% of the verdicts: all 85 false rejects
  were in the 19 of 1,600 reconstructions where the gold patch failed quietly. On the development
  tasks and set 2 no reference run got a wrong verdict, so it drops nothing there, and the
  development run's one error, from a test that downloads a file, stays ([reference
  check](../results/reference_check.md), committed before the third set's results were read).

  *Note added 2026-12-23:* on the third held-out set, on which the check was fixed in advance, no
  reference run got a wrong verdict either, so it drops nothing and keeps all 3,479 verdicts; with
  no silent error to remove, that set cannot show whether the check removes one
  ([summary](../results/heldout3_summary.md#the-reference-check-fixed-before-this-set-was-read)).

* **Disclosure on demand.** An abstention names what it needs. `ghostrepo/ask.py` answers it from
  the real repository at a fixed grain: the function around a gap; for code that runs at import, the
  module's skeleton and those of the modules it imports; a data file whole; a directory's entries,
  the directories among them made with their own entries unknown (the listed directory is then
  whole, and a namespace package if no `__init__.py` is among them, unless it holds what no listing
  names and no build makes: a link to a directory, a directory with no file below it, version
  control, a virtual environment, a cache, `PKG-INFO`, or bytecode or package metadata that no build
  copies; or unless a part of its own path is one below which the builder makes nothing, as a
  package directory named `venv`: `scripts/ask_run.py` asks for every path the world knows exists
  that a run can import and the build lacks before each round's runs, and gives no verdict while one
  is left); whether a module is missing (not one the real repository has as a directory with
  no module file, a namespace package's portion, which it lists); whether a package has an
  `__init__.py`, which a name missing from a package whose `__init__.py` is unknown asks as well as
  for the file; that a file asked for is missing (recorded the first time, also where the world
  implied it); for a gap at a line the reconstruction has but the copy a candidate patch made gave
  up (the patched file did not compile with what is known), the whole file; and the static facts of
  each file it discloses. In `scripts/ask_run.py`, a round after one that disclosed nothing a run
  can act on (only paths the repository lacks) also lists the directory above each path found
  missing anew, so that a test that makes up a new name each run (a uuid4) finds the next one known
  missing. Every disclosed line is listed by number, so what was disclosed and why can be audited.
  The [quickstart](../examples/quickstart) shows it end to end; its coverage on the audit's tasks is
  not reported here.
* **The verifier footprint.** The lines the tests execute on the base and the gold-patched
  repository, made syntactically whole, at line or function grain (`ghostrepo/footprint.py`). It is
  a disclosure rule, not a guarantee: at line grain (`fp_gold`) the gold patch passes in 58 of 102,
  65 of 104, 42 of 100 and 15 of 28 reconstructions built from its own footprint (development before
  and after the fixes, held-out sets 1 and 2). Whole functions from the base and gold runs with
  static facts (`fp_both_funcs`) bring that to 97 of 102, 100 of 104, 87 of 100 and 25 of 28.
* **A memorization test** for any LLM-completed environment: phrases a completion could only know by
  recall (`scripts/llmfill_grade.py`, `scripts/llmfill_memo_summary.py`), and a check that the
  completion did not write the fix into the environment (`scripts/llmfill_fixrecall.py`).
