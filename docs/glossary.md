# Glossary

Part of [Ghost repos](../README.md). This page defines the words the study coins or uses in a
narrow sense, and every regime identifier with a one-line description, in one list sorted for
lookup. The entries for candidate, real verdict, verdict, strict grader, main-tier record, filler,
regime, `control_full`, verifier, verifier footprint, static facts, development tasks, held-out set
and frozen harness hold the README's "Terms" (at `0d22afc`) word for word, some with more added
from its text; the other entries come from the README's text and from the docs and results files
they link. [Data and method](method.md#4-regimes) tabulates the 16 regimes.

* **A0, A1, A2, A3**: what a run that logged nothing needs to get the real repository's verdict
  ([soundness contract](soundness.md#soundness-contract)). A0, the world is exact: every line the
  world holds is the base commit's line at that number, and every length is the file's. A1,
  unwitnessed lines at module and class level hold whole statements that bind names the witnessed
  code does not bind, and do nothing else. A2, files and modules not known to exist do not exist.
  A3, hidden lines do not change the static meaning of witnessed code. The assumptions leak
  ([pipeline](pipeline.md)).
* **abstains**: gives no verdict on a candidate; see *verdict*. The grader gives a verdict only on
  runs that logged no main-tier record, and abstains on the rest; an abstention is not a verdict.
* **answers**: gives a verdict on a candidate; see *verdict*.
* **any-tier record**: a log entry that does not by itself withhold a verdict: a failed import of an
  unknown submodule of a package the reconstruction has (`nomodule`), a probe, read or other use of
  a missing file (`nofile`), or another program a test starts (`extproc`). Real repositories produce
  these too ([method](method.md#5-reward-fidelity-audit)). Compare *main-tier record*.
* **base commit**: the commit a task starts from. Each task has a base commit, a reference fix (the
  *gold patch*) and the tests written with it (the *test patch*).
* **candidate**: an agent's patch for the task; its *real verdict* is pass or fail in the real
  checkout. The audit grades up to 6 distinct final patches of SWE-agent runs on the same task that
  the dataset records as resolving it and up to 6 it records as failing, the traced runs' own among
  them ([method](method.md#5-reward-fidelity-audit)). A *correct* candidate passes in the real
  checkout; a *wrong* one fails there.
* **completion** (*complete it*): have a language model write everything the trace did not show (as
  in Trace2Eval and Terminal-Universe; see [related work](related-work.md#related-work)). The
  study's completed environments are `llm_fill_f0`.
* **`control_full`**: the whole repository built the same way as the reconstructions; it checks the
  harness itself and is not one of the 16 regimes.
* **development tasks**: the 120 the method was debugged on, one task per repository
  ([Data and method](method.md#data)). They are in sample; see *in sample*.
* **disclosure on demand**: an abstention names what it needs (a file and line, a module or a name),
  and the owner answers it from the real repository at a fixed grain (`ghostrepo disclose`,
  `ghostrepo/ask.py`). The quickstart shows it end to end; it is not measured at scale: its coverage
  on the audit's tasks is not reported ([pipeline](pipeline.md)).
* **`FAIL_TO_PASS`, `PASS_TO_PASS`**: a task's two lists of tests, from SWE-bench-extra: those the
  dataset lists as failing on the base and passing with the gold patch, and those it lists as
  passing on both. See *required tests*.
* **failed trace, successful trace**: a trajectory whose run did not resolve the task, or did, as
  the dataset records it.
* **false accept, false reject**: a silent error on a wrong candidate (graded pass) or on a correct
  one (graded fail).
* **filler**: what a reconstruction holds in place of hidden lines, such as
  `raise __GhostGap__(13)`.
* **footprint**: what one run of the tests executes in a checkout, at line grain (the executed
  lines, made syntactically whole), function grain (every executed function whole; the default of
  `ghostrepo footprint`, which writes no static facts) or file grain (every module it ran, whole).
  Every footprint the audit used ran the task's test patch and the test files its `FAIL_TO_PASS` and
  `PASS_TO_PASS` lists name, which come with the fix and which a failed production trace does not
  bring ([what the numbers measure](measurement.md)). See *verifier footprint*.
* **`fp_base`**: the lines the tests execute on the base commit, with static facts for the files it
  holds in part.
* **`fp_base+trace_f0`**: `fp_base` plus the lines one failed trace showed.
* **`fp_base_files`**: the base run's footprint at file grain: every module it ran, whole.
* **`fp_base_funcs`**: every function the tests execute on the base commit, whole, with static
  facts; it does not need the gold patch.
* **`fp_both`**: the lines the tests execute on the base commit and with the gold patch, with static
  facts.
* **`fp_both_funcs`**: every function the tests execute on the base commit and with the gold patch,
  whole, with static facts; it needs the gold patch's run.
* **`fp_both_funcs_nofacts`**: `fp_both_funcs` without static facts (an ablation).
* **`fp_gold`**: the lines the tests execute with the gold patch applied, with static facts.
* **`fp_gold_files`**: the gold-patched run's footprint at file grain: every module it ran, whole.
* **frozen harness**: the audit's build-and-grade code at the named commit, unchanged during the
  run: `77d100a` for the second run on the development tasks and for held-out set 1, `23638ed` for
  held-out sets 2 and 3 ([results](results.md)).
* **gap**: an unwitnessed line inside a function. Its filler raises if it runs, and the run logs a
  `gap` record, which withholds a verdict.
* **ghost repo** (*ghost it*): a reconstruction that keeps the lines the trace witnessed, at their
  line numbers, and makes the rest *loud*: an unwitnessed line inside a function raises if it runs,
  and a lookup of a name only hidden code would bind is logged. The grader gives a verdict only on
  runs that logged nothing of this kind and abstains on the rest.
* **gold patch**: a task's reference fix, from SWE-bench-extra.
* **held-out set**: takes one task from each of a number of repositories none of whose tasks the
  study had built, run or graded, and is graded under a protocol committed before its run. Set 1
  took one task from each of 115 repositories, set 2 from 32 more and set 3 from 145 more
  ([Data and method](method.md#data)). Held out means that no task of a set was built, run or graded
  before its run, not that no file of its repositories was read
  ([addendum](../results/heldout_addendum.md)).
* **hole**: a way a run in a reconstruction can diverge from the real repository's with no
  main-tier record logged; the harness's known ones are listed under
  [Known holes](soundness.md#known-holes).
* **in sample, out of sample**: the development tasks are in sample: the fixes were made on these
  tasks ([Results](results.md), note ³). A reference run is in sample in a regime built from its
  own footprint (the base run in the `fp_base*` and `fp_both*` regimes, the gold patch's run in the
  `fp_gold*` and `fp_both*` ones) and out of sample in the others
  ([set 3 summary](../results/heldout3_summary.md#4-the-reference-runs)).
* **`llm_fill_f0`**: `trace_f0` with every gap filled in by an LLM agent: the LLM-completion arm,
  graded on its own tasks (`scripts/llmfill_grade.py`), not one of the 16 regimes.
* **main-tier record**: a log entry that withholds a verdict by itself (a gap that ran, a name the
  reconstruction lacks, a module of the repository it lacks when the test output reports it missing,
  a read of partly known data). Compare *any-tier record*.
* **partly rebuilt module**: a module a reconstruction holds in part, with filler for the lines it
  lacks (a `filled` file in the regime's build record). A run with a verdict ran no module the
  reconstruction knows only to exist, so a verdict from a reconstruction without a partly rebuilt
  module comes from a run of modules held whole
  ([set 3 summary](../results/heldout3_summary.md#what-the-run-cannot-tell)).
* **quiet disagreement**: a run that gets a verdict (no main-tier record logged, not stopped) other
  than the real one. A candidate's is a silent error unless, in results that made such runs again,
  most runs of the reconstruction gave the verdict most real runs gave
  ([method](method.md#5-reward-fidelity-audit)).
* **quiet gold rejection**: a reconstruction rejects the gold patch with nothing logged. The third
  set's protocol fixed in advance a rule on the share of tasks with one, out of sample
  ([summary](../results/heldout3_summary.md#5-the-answer-to-the-question-of-the-why-by-task)).
* **real verdict**: pass or fail in the real checkout; see *candidate*.
* **reconstruction**: a repository rebuilt from what a regime holds: the lines it knows, at their
  line numbers, and filler in place of hidden lines. Each candidate is graded in the real checkout
  and in each of 16 reconstructions.
* **recount**: the verdicts and silent errors counted again from the committed raw results by
  `scripts/recount_dyn.py`, which shares no code with the harness or its analysis
  ([Findings](findings.md), 7).
* **reference check** (*the check*, *the strict check*): before grading candidates in a
  reconstruction (a task in a regime), run the task's gold patch and its unpatched base there. *The
  check* drops the reconstruction if either got a verdict and the wrong one (the base passed, or the
  gold patch failed, with nothing logged); *the strict check* keeps it only if both got a verdict
  and both were right. A candidate's verdict in a dropped reconstruction becomes an abstention
  ([reference check](../results/reference_check.md)).
* **reference runs**: the runs of the unpatched base and of the gold patch, which the audit makes in
  every regime besides the candidates' runs.
* **regime**: what a reconstruction is built from ([the 16](method.md#4-regimes)); each regime
  identifier has its own entry in this list.
* **required tests**: each `FAIL_TO_PASS` and `PASS_TO_PASS` test that passed with the gold patch in
  the real checkout (`REQ` in `scripts/dyn_run.py`). A candidate passes, in the real checkout and in
  a reconstruction alike, when every one passes.
* **shift**: the share of correct patches among the candidates a regime answers minus their share
  among all candidates, in percentage points. A reward computed from answered runs alone carries it
  ([selection effect](../results/selection_effect.md)).
* **silent error**: a verdict that differs from the real repository's; an abstention is not a
  verdict.
* **static facts**: describe hidden lines without their code (the names each line binds, every
  scope's extent, each line's indentation). They reveal the code's shape: a file's facts are a
  median 52% of the size of its source ([what the numbers measure](measurement.md)).
* **`stitch_all`**: all traces of the task stitched together: every line any of them showed.
* **`stitch_files`**: every file any trace of the task looked at, whole.
* **strict false reject**: a correct candidate that the strict grader fails.
* **strict grader**: gives every run a verdict, pass if every required test (each `FAIL_TO_PASS` and
  `PASS_TO_PASS` test that passed with the gold patch in the real checkout) passes and fail
  otherwise, even when the run reached hidden code.
* **stub**: what a reconstruction holds for a Python module known to exist but never shown;
  importing it is logged (`stub`), which withholds a verdict
  ([your own traces](own-traces.md#exists)).
* **task-clustered 95% interval**: the study's intervals take tasks as their units, since a task's
  verdicts are not independent trials: the smallest interval that holds both the percentile
  bootstrap over tasks and the exact (Clopper-Pearson) interval with each task one trial, and the
  exact one where no task has an event ([method](method.md#5-reward-fidelity-audit)).
* **test patch**: the tests written with the gold patch, from SWE-bench-extra. Every measured run,
  real and rebuilt, had it applied.
* **trace**: the record of one agent run on a task. Here a SWE-agent trajectory in the format of
  the study's dataset: a JSON list of messages, each with a role and a text
  ([Scope](running.md#scope)).
* **`trace_f0`**: the lines one failed trace showed.
* **`trace_f0_facts`**: `trace_f0` plus static facts for its partial files.
* **`trace_f0_files`**: every file that `trace_f0`'s trace looked at, whole.
* **`trace_f1`**: the lines a second failed trace showed; it needs two failed trajectories with a
  patch that is not blank.
* **`trace_s0`**: the lines one successful trace showed.
* **validated pipeline** (*validated grader*): the strict grader over the required tests that the
  gold patch also passes in the reconstruction, with the environment discarded if no kept
  `FAIL_TO_PASS` test fails on the base: close to what a pipeline without ground truth would do. The
  tables count the environments it keeps and the wrong patches it accepts
  ([method](method.md#5-reward-fidelity-audit)).
* **verdict**: on each candidate the grader gives a *verdict* (it *answers*) or *abstains*.
* **verifier**: the test files, `conftest.py` and pytest configuration, with the test patch applied,
  given whole in every regime.
* **verifier footprint**: what the tests execute in the real repository, which its owner discloses.
  Besides the lines its tests execute, a footprint holds whole every text file its run opened,
  probed or used otherwise, and the modules it opened as files, used otherwise or imported without
  running a line of; a module it only probed is a stub ([method](method.md#4-regimes)). See
  *footprint*.
* **witnessed line**: a line a trace showed, mapped back to its base-commit line number. Of the
  SWE-agent parser's witnessed lines on files that exist at the base commit, 99.996% are the real
  line, trailing whitespace ignored ([Findings](findings.md), 2).
* **world**: what is known of the base commit, as one JSON object that `build` reads: `lines` maps
  each path to its line numbers and the text there, `lengths` gives each file's number of lines,
  `exists` lists paths known to exist, and optional facts say which paths are files or directories,
  which directories the world lists whole and which paths the base lacks
  ([your own traces](own-traces.md#what-a-world-claims)).
