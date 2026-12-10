# Ghost repos: grading agents in environments rebuilt from a trace, without the repository

[SF Data](https://sfdata.com) turns *production traces of agents pushed past their limits* into
reproducible training environments. When a trace comes from a customer, the repository behind it is
private: the trace is all there is, and a coding agent's trace shows about **1% of the repository**.
This project measures, against ground truth, what an environment built from that 1% is worth as a
grader, and builds one that does not lie about what it does not know. It is an independent study on
public data (SWE-agent trajectories on open-source repositories, whose real code stands in for the
private repository), not affiliated with SF Data.

Two ways to turn a trace into an environment:

* **complete it**: have a language model write everything the trace did not show (the approach of
  Terminal-Universe and Trace2Eval; SWE-World goes further and has a model stand in for execution
  itself; see [Related work](#related-work));
* **ghost it** (this repository): keep exactly the lines the trace witnessed, at their line numbers,
  and make every unwitnessed line *loud*: running it raises or logs. A grader then gives a verdict
  only on runs that touched nothing unknown, and abstains on the rest.

Ghost repos are checked against the real repositories by grading real agent patches (passing and
failing) in the real checkout and in each reconstruction. LLM completions are checked for recall of
the original code.

## Findings

1. **A trace is a keyhole.** Over 43,920 SWE-agent trajectories on 1,372 tasks (714 repositories), the
   median trajectory sees **1.0% of the repository's bytes** and 1.2% of its files. Every hunk of the
   real fix is visible in 53% of resolved trajectories and 34% of failed ones; pooling every trajectory
   of a task raises the bytes seen to 12% on average
   ([by outcome](results/figures/observability_gap.png), [stitching](results/figures/stitching.png)).
2. **What a trace shows is exact.** Replaying file views, search hits and the agent's own edits back to
   base-commit line numbers, 10,611,764 witnessed lines contain 421 that differ from the real line
   (99.996%).
3. **LLM completion of public repositories is partly recitation.** On 35 repositories where an agent
   filled in everything a failed trace did not show, **30.2%** of 15,967 phrases from messages and
   docstrings that appear nowhere the agent could read them were written verbatim; the same phrases
   occur in the fills of *other* repositories 0.14% of the time. Per repository the median is 24% and
   the maximum 89% (PEtab: whole modules written in single calls, docstrings verbatim). The recall
   holds for long phrases (27% of phrases of ten words or more). None of it plants the fix: no fill
   wrote a long line the fix adds in code the trace never showed (0 of 29), while 13 of 24 long lines
   the fix removes came back verbatim. Validating LLM-completed environments
   on public repositories therefore measures, in part, the model's memory of those repositories, which
   a customer's private repository does not offer. ([details](#llm-completion-and-the-memorization-test))
4. **A ghost repo grades what its owner disclosed, and abstains on the rest.** On 102 tasks, disclosing
   the verifier footprint (what the tests execute, whole functions at a time: a median 43% of
   the Python source) lets the abstaining grader answer 82% of candidate patches, with 8
   silent errors in 1,009 verdicts. One failed trace leaves it answering 7%. Over every
   regime it made 118 silent errors in 9,684 verdicts. Every one was a false reject. They come
   from 8 tasks, and the cause is identified in all but one. A pipeline that instead validates its
   environments on the gold patch keeps 12 of the 102 one-trace environments, and in those
   accepts 6% of wrong patches. ([details](#reward-fidelity))
5. **Hidden code changes the meaning of visible code without running.** In 11.1% of trajectories
   (472 of 4,245 with a partially seen Python file), a hidden line changes a static property of the
   visible code: a hidden `yield` makes a function a generator, a hidden `@property` line changes what
   an attribute is, a hidden rebinding changes a module's final value. No gap runs, so nothing would be
   logged. *Static facts* close this hole without showing code: the names each line binds, every
   scope's extent, each line's indentation. They are still a disclosure, at a median 51% of the size
   of the source they describe ([details](#3-static-facts-what-hidden-lines-change-without-running)).

## What this gives a trace-to-environment pipeline

* **A grader that knows when it does not know.** Every unwitnessed line is executable and loud, so a
  run either stays on witnessed code or names the exact file and line it needed. A run that logged
  nothing gets the real repository's verdict under three stated assumptions. The assumptions leak
  ([Known holes](#soundness-contract)), and the audit counts what the leaks cost: 118 silent errors
  in 9,684 verdicts, all false rejects.
* **Disclosure on demand.** An abstention names what it needs: a function, a module skeleton, a data
  file. `ghostrepo/ask.py` answers it with exactly that code from the real repository, so an owner
  discloses only what a verdict requires, and every disclosure is a set of line numbers you can audit.
* **The verifier footprint.** The smallest disclosure that makes the tests run as on the real
  repository: the lines the tests execute, made syntactically whole (`ghostrepo/footprint.py`).
* **A memorization test** for any LLM-completed environment: phrases a completion could only know by
  recall (`scripts/llmfill_grade.py`, `scripts/llmfill_memo_summary.py`), and a check that the
  completion did not write the fix into the environment (`scripts/llmfill_fixrecall.py`).

[`examples/quickstart`](examples/quickstart) runs the command-line tool on a ten-message trace: a
correct fix passes, a wrong one fails, and a run that reaches code the trace never showed abstains
with `"needs": ["calc/stats.py:13"]`; the owner's `disclose` answers with that function, and the
rebuilt reconstruction gives every test the real repository's verdict.

## Data

* Trajectories: `nebius/SWE-agent-trajectories` (SWE-agent runs with outcomes), on SWE-bench-extra tasks
  (gold patch, test patch, `FAIL_TO_PASS`, `PASS_TO_PASS`). Static study: 1,382 instances selected
  (782 with both resolved and unresolved trajectories, plus 600 sampled from the rest), every repository
  fetched at its base commit; 1,372 of them, from 714 repositories, have parsed trajectories (43,920).
* Reward-fidelity audit: one task per repository, 120 tasks, chosen for several distinct passing and
  failing patches, installable dependencies and fast tests (`scripts/dyn_extract.py`); 102 of them
  were graded (see [Reward fidelity](#reward-fidelity)).

## Method

### 1. A trace becomes a witnessed world

`ghostrepo/sweagent.py` replays what an agent *saw*: file views, `grep`/`find` hits, diffs and
tracebacks. For every file it keeps a map from the line numbers the agent saw to base-commit line
numbers, updated on each of the agent's own edits, so a view taken after an edit still yields
base-state facts for the lines the agent did not change. Anything it cannot track exactly (a shell
command that may write the file, an edit whose result disagrees with the arithmetic) *desyncs* the
file: later views of it are ignored, not guessed. The result is a **witnessed world**:
`{path: {line_no: text}}`, file lengths where a view showed them, and files known to exist
(`scripts/fidelity.py` checks it against the real base commits).

### 2. A world becomes a ghost repo, loud where it is ignorant

`ghostrepo/ghost.py` writes an executable repository without inventing code:

* every witnessed line is written verbatim at its original line number, so tracebacks, coverage and
  line-addressed patches line up with the real repository. When a sound fill needs more lines than
  a gap has, the filler gives up the witnessed lines after it, which join the gap (inside a function
  they then raise; a definition given up this way disappears, see yamlsettings under
  [Reward fidelity](#reward-fidelity));
* inside a function, an unwitnessed run of lines (a *gap*) becomes `raise __GhostGap__(n)` at the
  indentation the code needs, and the fill is sound by construction: every path out of the code before
  the gap and every way into the code after it passes a raise, and an open `try` gets a `finally` that
  logs every exit (the gap may hold its handlers);
* inside a list, call or string, the gap becomes a stand-in element that keeps the statement parseable
  and raises when evaluated in a function, or logs a *data gap* when evaluated at import;
* a file known to exist but never shown is a stub that raises on import; a package directory whose
  `__init__.py` was never seen is a namespace package whose missing names are logged;
* a module with unknown top-level code (*partial module*) logs every lookup of a name it lacks; reads
  of data files known only in part are logged; so are child Python processes, and directories with an
  unknown `__init__.py` put on `sys.path`.

`__GhostGap__` derives from `BaseException`, so `except Exception:` and `pytest.raises(Exception)`
cannot swallow it, and every event is written to a hit log through file descriptors bound at
startup, so a test that mocks `open()` cannot swallow the record either. A run therefore passes,
fails without touching anything unknown, or touched something unknown and says so.

### 3. Static facts: what hidden lines change without running

Python settles some things about a scope at compile time from all of its text: whether a function is
a generator, which names are local, `global`/`nonlocal` declarations, decorators. A module or class
ends up with its last executed binding of each name. Hidden lines can change all of these while the
run stays on witnessed lines. `ghostrepo/scope.py` computes **static facts** from the real file
(names, line numbers and compound-statement structure; never code) and the ghost loader enforces them:
a function with a hidden `yield` is a generator, a hidden decorator raises when the definition runs,
a name whose binding is hidden is treated as stale, and a hidden binding or side effect inside a
witnessed branch logs when that branch runs. With facts, a lookup miss in a partial module is logged
only for names a hidden line binds, so a `NameError` that real code also raises is not a signal.

Facts hold no code text, but they are not small: per file, the names each line binds, each scope's
kind, extent, decorators and local names with their lines, and the indentation of every line. Stored as
JSON they come to a median 51% of the size of the file's source (quartiles 37% and 77%; 5,339 non-test
files of the 120 audit repositories, `scripts/facts_size.py`). An owner who will not show code can
disclose them, but they reveal the code's shape.

### 4. Regimes

The verifier (test files, `conftest.py`, pytest configuration) is given whole in every regime; the
regimes differ in how much of the rest they contain.

| regime | what the reconstruction contains |
|---|---|
| `trace_f0`, `trace_f1` | lines witnessed by one failed trace |
| `trace_f0_facts` | `trace_f0` plus static facts for its partial files |
| `trace_s0` | lines witnessed by one successful trace |
| `trace_f0_files` | every file `trace_f0` looked at, whole |
| `stitch_all`, `stitch_files` | all traces of the task stitched; or every file any of them looked at |
| `fp_base`, `fp_gold`, `fp_both` | the verifier footprint on the base (and/or gold-patched) repository |
| `fp_base+trace_f0` | the base footprint plus one trace |
| `fp_base_funcs`, `fp_both_funcs` | footprint at function grain (every executed function whole) |
| `fp_both_funcs_nofacts` | the same without static facts (ablation) |
| `fp_base_files`, `fp_gold_files` | footprint at file grain |
| `control_full` | the whole repository (checks the harness itself) |
| `llm_fill_f0` | `trace_f0` with every gap filled in by an LLM agent |

### 5. Reward-fidelity audit

For each task, `scripts/dyn_run.py`:

1. checks out the base commit and installs dependencies into one virtualenv (resolved as of the task's
   date when current releases break it); the project's editable-install hooks are scrubbed so every run
   imports repository code only from the tree it runs in;
2. validates the real environment: the gold patch passes the `FAIL_TO_PASS` tests and the base fails;
3. grades up to 6 distinct passing and 6 distinct failing agent patches in the real checkout: the
   ground truth;
4. builds every regime and grades base, gold and every candidate in it with the same interpreter. A run
   that touches the real checkout is logged as a leak and stops the audit.

Graders: **strict** (pass iff every test the gold patch passes in the real repository passes),
**validated** (what a pipeline without ground truth would do: keep the tests the gold patch passes *in
the reconstruction*, discard the environment if no kept fail-to-pass test fails on the base), and
**abstaining** (strict, but a run that logged a signal gives no verdict). A **silent error** is a
verdict that differs from the real repository's on a run that logged no signal. Confidence intervals
are task-clustered bootstrap intervals, and exact (Clopper-Pearson) when no event occurs.

### 6. LLM completion and the memorization test

`scripts/llmfill_prepare.py` gives an agent the `trace_f0` world with every unwitnessed line replaced
by a marker, the test files whole, the issue text and the task's dependencies (not the project), and
asks it to restore the repository as it was before the fix, keeping every visible line in place
(`check.py` enforces the rules). Agents were told not to reproduce the original project from memory,
had no network, and were audited for reads outside their package (`scripts/audit_fill_agents.py`).
`scripts/llmfill_grade.py` grades the filled repositories in the audit's own environment.

The memorization test: take phrases inside string literals (at least 3 words and 15 characters) on
lines the trace never showed, keep those that appear nowhere the agent could read them (the lines the
trace showed, the test files, the task text, every package's metadata in its environment), and count
how many the agent's files contain verbatim. Inference cannot produce a docstring sentence word for
word; recall can. As a null, each repository's phrases are looked up in the fills of all *other*
repositories.

| | phrases | recalled verbatim |
|---|---:|---:|
| own fill, 35 repositories | 15,967 | 4,818 (30.2%) |
| other repositories' fills (null) | 15,967 | 22 (0.14%) |
| own fill, phrases of 10+ words | 5,779 | 1,580 (27.3%) |
| own fill, without the two data-heavy repositories (country and element names) | 15,521 | 4,647 (29.9%) |

![Share of unforced phrases and names each repository's own fill writes verbatim, against the share found in other repositories' fills](results/figures/llm_fill_recall.png)

The same test on code structure gives supporting evidence: of 3,373 functions and classes defined on
hidden lines whose names appear nowhere the agent could read them, its fill defines 1,789 (53.0%) under
the same name, against 63 (1.9%) defined in other repositories' fills. Names can sometimes be guessed
from a repository's conventions, so the phrase test is the stricter of the two.

Eight of the 26 repositories with at least 20 such phrases had more than half recalled; examples
include *"If you don't do this, Dask uses threads by default, which is not"* (EXtra-data) and *"Read
PEtab COMBINE archive (http://co.mbine.org/documents/archive)."* (libpetab). The transcripts show no
reads outside each agent's package. Recall is a lower bound on what the model knows: an agent that
writes only what the tests need recalls few docstrings (networkx: 1%).

**Did any fill write the fix?** The agents never saw the fix or its tests and were told not to
implement it, so the lines the gold patch adds are the repository's future; an environment that
already contained them would accept a patch that does nothing. `scripts/llmfill_fixrecall.py`
collects the added lines that sit in code the trace never showed, exist in no Python file of the base
commit and appear nowhere the agent could read them: 41 lines in 14 repositories (in the other 21 the
failed trace had seen every line the fix changes). The fills wrote one of them, a generic
`if ionization_energy is None:`, and none of the 29 that are 30 characters or longer. They wrote 18 of
the 34 hidden lines the fix *removes* (13 of 24 long ones), for example pydantic's
`make_namedtuple_validator(type_)` without the argument the fix adds: they rebuilt the bug, as asked.
Whatever these fills recalled or inferred matched the code before the fix; none planted it.

## Reward fidelity

102 of the 120 audit tasks were graded. Seven could not be installed. In ten, our environment did not
reproduce the task: the gold patch did not pass its `FAIL_TO_PASS` tests, or the base commit did not
fail them. The graded tasks hold 1,224 candidate patches, 614 of which pass in the real repository. For
99.7% of them, the real checkout's verdict matches the outcome the trajectory dataset records. The
audit was interrupted once by a container restart and resumed from its saved per-task results with
unchanged code. One task (EXtra-data), on which the builder crashed, was re-run alone after the fix
in the self-audit log, with the current audit script; that script also gives the whole-file
baselines the footprint's knowledge of the tree, which the other tasks' baselines lacked.

| regime | tasks | Python source disclosed (median) | strict: correct patches rejected | strict: wrong patches accepted | validated pipeline: envs kept, wrong accepts | abstaining: candidates with a verdict | abstaining: silent errors / verdicts |
|---|---:|---:|---:|---:|---:|---:|---:|
| `control_full` | 102 | 100.0% | 0% (0-4) | 0% (0-4) | 102/102, 0% (0-4) | 100% (96-100) | **0** / 1,224 |
| `trace_f0` | 102 | 6.2% | 93% (87-97) | 0% (0-4) | 12/102, 6% (0-11) | 7% (2-12) | **6** / 85 |
| `trace_f0_facts` | 102 | 6.2% | 93% (87-97) | 0% (0-4) | 12/102, 6% (0-11) | 7% (2-12) | **6** / 85 |
| `trace_f1` | 102 | 5.3% | 91% (85-96) | 0% (0-4) | 13/102, 5% (0-11) | 6% (2-11) | **6** / 75 |
| `trace_s0` | 102 | 5.7% | 95% (90-99) | 0% (0-4) | 10/102, 7% (0-15) | 5% (1-10) | **6** / 61 |
| `trace_f0_files` | 102 | 11.0% | 78% (70-86) | 0% (0-4) | 24/102, 0% (0-14) | 18% (11-25) | **6** / 218 |
| `stitch_all` | 102 | 20.8% | 72% (63-80) | 0% (0-4) | 30/102, 1% (0-2) | 21% (13-29) | **0** / 252 |
| `stitch_files` | 102 | 32.3% | 66% (57-75) | 0% (0-4) | 35/102, 0% (0-10) | 28% (19-36) | **6** / 341 |
| `fp_base` | 102 | 39.9% | 58% (48-67) | 0% (0-4) | 53/102, 1% (0-2) | 44% (35-52) | **10** / 535 |
| `fp_gold` | 102 | 40.2% | 43% (34-52) | 0% (0-4) | 72/102, 0% (0-1) | 51% (43-59) | **10** / 624 |
| `fp_both` | 102 | 40.2% | 43% (34-52) | 0% (0-4) | 71/102, 0% (0-1) | 52% (44-61) | **10** / 640 |
| `fp_base+trace_f0` | 102 | 43.0% | 38% (29-48) | 0% (0-4) | 72/102, 1% (0-3) | 57% (49-65) | **6** / 701 |
| `fp_base_funcs` | 102 | 42.6% | 22% (14-30) | 0% (0-4) | 82/102, 0% (0-1) | 73% (66-80) | **8** / 898 |
| `fp_both_funcs` | 102 | 42.8% | 6% (2-11) | 0% (0-4) | 100/102, 0.2% (0.0-0.5) | 82% (76-88) | **8** / 1,009 |
| `fp_both_funcs_nofacts` | 102 | 42.8% | 5% (2-10) | 0% (0-4) | 101/102, 0.2% (0.0-0.5) | 58% (49-67) | **6** / 711 |
| `fp_base_files` | 102 | 72.0% | 3% (0-7) | 0% (0-4) | 99/102, 0% (0-4) | 91% (85-95) | **12** / 1,111 |
| `fp_gold_files` | 102 | 72.0% | 2% (0-5) | 0% (0-4) | 101/102, 0% (0-4) | 91% (86-95) | **12** / 1,114 |

The numbers are in [`results/reward_fidelity.json`](results/reward_fidelity.json) (`scripts/analyze_dyn.py`)
and every silent error, by task and regime, in
[`results/reward_fidelity_silent.txt`](results/reward_fidelity_silent.txt) (`scripts/dyn_silent.py`).

![Per regime: share of correct patches the strict grader rejects, share of candidates the abstaining grader answers, and its silent errors](results/figures/reward_fidelity.png)

* **A trace alone does not make a grader.** Built from one failed trace (a median 6.2% of the
  Python source), a reconstruction's strict grader rejects 93% of correct patches. It rejects
  them loudly: 99% of its wrong verdicts come with a signal. The abstaining grader therefore
  answers only 7% of candidates. Stitching every trace of a task discloses a median 21%
  of the source, and the grader then answers 21%.
* **Validating on the gold patch keeps graders that accept wrong patches.** A pipeline without ground
  truth keeps the tests the gold patch passes in the reconstruction, and discards the environment if
  none of them fails on the base. It keeps 12 of the 102 one-trace environments, and in those
  it accepts 6% of wrong patches (3 tasks). The tests that would have caught
  them failed on the gold patch too, and were dropped.
* **The verifier footprint is what grading needs.** Disclosing what the tests execute on the base and
  on the gold-patched repository, whole functions at a time (43% of the Python source), the
  abstaining grader answers 82% of candidates with 8 silent errors in 1,009
  verdicts. The base footprint alone, line by line (`fp_base`), answers 44%.
* **Abstention is not random.** In `fp_base` the grader answers 49% of wrong patches but
  39% of correct ones: a correct patch runs code the base footprint lacks. Among answered
  candidates 44% pass, against 50% of all candidates, so a reward computed only where
  the grader answers is biased against correct patches. Adding the gold footprint (`fp_both`) removes
  the bias (52% and 53%).
* **Static facts buy coverage.** Without them (`fp_both_funcs_nofacts`) the same disclosure answers
  58% instead of 82%: without facts every lookup miss in a partial module is a signal,
  including misses that real code raises too.
* **Silent errors.** Across all regimes the abstaining grader made 118 silent errors in
  9,684 verdicts. Every one is a false reject; no regime accepted a wrong patch silently. They come
  from 8 tasks:
  * submitit, in every one-trace regime (30 runs): with `submitit/auto/__init__.py` unknown, pytest
    imports the test module as a top-level module and its relative import fails at collection.
    pytest's probe for `__init__.py` is an existence check, which A2 does not log
    ([`redteam/filesystem/pytest_init_probe.py`](redteam/filesystem/pytest_init_probe.py)).
  * yamlsettings, in the line-grain footprints (24): a harness bug. A hidden line at the end
    of a method needed three lines of fill (a `finally` for an open `try`, a raise in the loop around
    it, a raise in the method body) and had one, so the filler widened the gap over the witnessed
    lines after it, among them the header `def load(...)` of the next method. `ExtensionRegistry.load`
    disappeared, and a failed attribute lookup on a class or an instance is not logged
    ([`redteam/classbody/class_attribute_miss_unlogged.py`](redteam/classbody/class_attribute_miss_unlogged.py)).
    The file's indentation profile shows that the hidden line sits after both blocks, so one raise
    would have been enough. The fix is open: it changes other builds too, and the audit would have to
    be run again.
  * EZyRB, in the line-grain footprints (12): the three tests that pickle a model fail with an
    `AttributeError`; the only signal is an unrelated external process (`lscpu`, any tier). Not
    isolated.
  * vector and flake8-bugbear, in the function-grain footprints (4 and 18): code read
    without being run. numba compiles vector's functions from their bytecode, so a function it
    compiles never runs as Python; the footprint leaves out the bodies it did not see run, and
    numba's compiler rejects the filler's `raise` (`TypingError`) without running it. bugbear's
    `test_selfclean_bugbear` runs flake8 on the package's own source, which then holds the filler's
    lines. bugbear's runs are logged at the any tier (an external process); vector's at no tier.
  * diff_cover and mkdocs, in the whole-file baselines (24): these were built without the
    footprint's knowledge of the tree, so a `templates` directory was missing. The audit script now
    gives them that knowledge (self-audit log).
  * ipopo, in `stitch_files` (6): a module no trace mentioned exists, against A2. It is logged at
    the any tier.

  At trace level the few verdicts given are not reliable: in `trace_f0` 6 of 85
  are silent errors, all from submitit.
* **The control.** With the whole repository the harness reproduces the real verdict of every
  candidate. One gold run failed one test that passed in the real checkout and in every footprint
  regime: fdbk's `test_summary_overview_aggregate`, which buckets ten records by the time they were
  inserted.

## Soundness contract

A verdict from the abstaining grader equals the real repository's when the run logged no signal, under
three assumptions; each is stated where it is enforced and measured where it is not:

* **A1** (module and class level): unwitnessed lines there hold whole statements that bind names the
  witnessed code does not bind and do nothing else. Nothing may raise at import, so the fill cannot
  check this; lookups of the missing names are logged, and with static facts a hidden side effect or
  rebinding is logged where it would run.
* **A2**: files and modules not known to exist do not exist. Imports of unknown modules and reads of
  unknown files are logged at the any tier. Listings of directories with unknown entries are logged
  at the main tier. Existence probes are not logged (see below).
* **A3**: hidden lines do not change the static meaning of witnessed code. Measured on the real
  repositories (`scripts/static_departures.py`): it fails in 11.1% of trajectories; static facts make
  the loader enforce the real meaning.

**Known holes.** After the audit, agents were asked to find runs that diverge from the real
repository with nothing logged. Every repro they left was re-run on Python 3.9 and 3.13. They are in
[`redteam/`](redteam/README.md), each a self-contained script, and fall into two classes.

* **Class level.** A1's mechanism logs a lookup of a name that a hidden line binds. It misses every
  use that does not go through such a lookup:
  * a hidden method that overrides an inherited one resolves to the base class or to `object`
    (`__init__`, `__eq__`, `__len__`, an abstract method's implementation);
  * dataclass fields, Enum members, NamedTuple fields and `__slots__` are read by enumerating the
    class, not by name;
  * `hasattr` probes and a hidden class `__getattr__` are never logged.

  A trajectory that shows a class's header line but hides a statement that binds a name in its body
  occurs in 40% of the trajectories with a partly seen Python file.
* **Files.** Existence probes on paths the reconstruction lacks are logged at no tier; only reads
  are. This covers `os.path.exists`, `isdir`, `stat`, `glob` and `importlib.resources`. Paths an
  `ls` showed with no extension (`templates/`, `VERSION`) are known to exist but are not created.

The audit itself found two more:

* **Definitions the filler gives up.** When a sound fill needs more lines than a gap has, the filler
  widens the gap over the witnessed lines after it. If one of them is a `def` or `class` line outside
  a function, the definition disappears, and lookups of its name on a class are not logged
  (yamlsettings, under [Reward fidelity](#reward-fidelity)).
* **Code read without being run.** numba compiles a function from its bytecode, so a function it
  compiles never runs as Python. The coverage-based footprint therefore lacks the parts of it the
  tests did not run in Python, and the compiler rejects the filler's `raise` without running it
  (vector). A test that lints the package's own source reads the filler's lines as text (flake8 on
  flake8-bugbear). Both are under [Reward fidelity](#reward-fidelity). The same holds for any tool
  that reads code instead of running it.

The audited harness has these holes. The silent errors reported above are what they cost on the
audit's sample. The fixes sketched in `redteam/README.md` cost coverage, and only a new audit can
measure how much.

## Self-audit log

Every audit so far found something. Each finding below was reproduced, fixed and covered by a test;
the commit messages give the details.

| how it was found | what was wrong | fix |
|---|---|---|
| smoke run of the audit | a gap inside a list became blank lines: nba_api's teams table came out empty and a test failed with no signal (a silent false reject) | gaps in literals, calls and strings become stand-ins that raise or log (`bfd6c81`, `9b2fded`) |
| self-audit of the harness | the project's editable install was never removed, so a reconstruction lacking a module could import it from the real checkout | scrub the install's import hooks; any touch of the real tree is a leak that stops the audit (`ec150f2`) |
| self-audit of the harness | a patch inserted above an unwitnessed `if` paired the header's `else` with the patch's own `if` | a gap followed by a shallower clause holds a header that raises (`ec150f2`) |
| first end-to-end test of disclosure on demand | a gap after a nested block could be skipped (an `if` not taken, an empty loop), so the function fell off its end and returned `None` silently | leave the blocks with a raise at the shallowest level of the function (`df2aab0`) |
| first full audit | 30 silent false rejects in nipype: with its `__init__.py` unknown, pytest treated the package as a plain directory and every candidate failed on a relative import | log such a directory on `sys.path` as a signal (`4742d79`) |
| adversarial review by agents | fills that paired an `else` with the wrong `if`, skipped a one-line dedent, swallowed handlers with `finally: pass`, hid code in a docstring gap | rewrite the filler: inside a function every path out of the code before a gap and into the code after it passes a raise (`9abd431`) |
| adversarial review by agents | tests that mock `open()` swallowed hit-log records; child Pythons without the hooks ran unlogged; patch lines with unknown context were placed as statements | log through file descriptors bound at startup; log child processes; unknown-context patch lines join the gap (`33677e3`) |
| static measurement on the real repositories | hidden `yield`s, decorators and rebindings change visible code without running (11.1% of trajectories) | static facts and a loader that enforces them (`7bcbcf0`) |
| audit with static facts | facts cost coverage: datalad's `COPY_BUFSIZE`, whose last binding sits in an `except` clause that never runs, was deleted on every import; a comment-only run after a gap closed a `try` and broke django-countries' `except ImportError`; traps at function-body level fired in nearly every run | facts signal hidden code in the branch where it runs; comment-only runs join the gap; an indentation profile bounds fills (`5831ed6`) |
| grading the LLM fills | fills were graded in a different dependency set than the audit; recall of the original code was unmeasured | grade in the audit's environment and check it reproduces the real verdicts; memorization test with a null (`3ebe475`) |
| writing this README | 7 instances had trajectories in two parquet shards and were analysed as two partial instances each | merge trajectories per instance across shards; summary counts change, rates move by under 0.5% |
| tracing why disclosure on demand stalled at 7% coverage from an empty start | gaps were logged in the patched copy the tests ran in but looked up in the reconstruction, so no gap was ever asked for; a module whose import-time code was all disclosed stayed partial, so a star import's lookup of `__all__` kept signalling | map hits back to the reconstruction; disclose a file's static facts with its code (`20e929c`) |
| building the quickstart example | that mapping read base line numbers off the gap markers, which applying a patch renumbers: a run below an inserted line asked for the patched copy's line 15 instead of base line 13 | shift line numbers by the patch's hunks (`eec8040`) |
| running the quickstart as its README writes it | `ghostrepo world -o` failed when the output directory did not exist | create it (`eec8040`) |
| measuring what the static facts disclose | the facts were described as names and line numbers only | they hold no code text, but they are a median 51% of the size of the source they describe; the README now says so (`0c73e1a`) |
| rehearsing the post-audit analysis on partial results | the analysis crashed on the footprint key of the facts ablation | fixed before the full results existed (`3c6cd32`) |
| first look at partial audit results | the complete control logged every directory listing as a directory gap, because it was built without knowing which directories are complete | the analysis counts no listing in the complete control as a gap (`8881f07`); after the audit, the audit script marks the control's directories complete |
| silent errors in the whole-file baselines | `fp_base_files` and `fp_gold_files` were built without the footprint's facts about the tree, so jinja2's `PackageLoader` found no `templates` directory in diff_cover and nothing was logged | after the audit, the audit script gives them the footprint's tree facts; the numbers above for these two regimes use the old construction |
| the audit itself: the builder crashed on one task (EXtra-data) | with a file's indentation profile known, a one-line gap at the end of the file that sits deeper than its function's body needs more lines than it has, and the filler tried to widen it over a line past the end (`KeyError`) | at the end of a file a fill takes the lines it needs. The change alters only builds that crashed, so the task was re-run alone; regression test `test_a_hidden_last_line_inside_nested_blocks_builds_and_raises` |
| reading the audit's silent errors (`scripts/dyn_silent.py`) | silent false rejects in six more tasks: pytest's probe for `__init__.py` (submitit), the filler dropping a witnessed `def` line to make room for a fill (yamlsettings), numba compiling functions that never ran as Python (vector), flake8 linting the package's own source (flake8-bugbear, logged at the any tier), a module no trace mentioned (ipopo, logged at the any tier), and EZyRB's pickling tests (not isolated) | **open**; each is described under [Reward fidelity](#reward-fidelity) |
| red team after the audit (agents; every repro re-run on Python 3.9 and 3.13) | class-level hidden code changes behaviour without a missed lookup (overrides, dunders, dataclass and Enum fields, `hasattr`); existence and size probes of unknown paths are unlogged; paths an `ls` showed with no extension are dropped; namespace stand-ins have no `__file__`; pytest's `__init__.py` probe gets past `nsinit` | **open**: repros in `redteam/`, prevalence in `results/redteam_classbody_prevalence.json`, fixes sketched in `redteam/README.md` |

## Reproduce

Paths to the data and repositories are set with `GHOST_DATA` (the trajectory parquet files and
`swe_bench_extra.parquet`) and `GHOST_REPOS` (bare clones); see `scripts/common.py`.

```
pip install duckdb numpy scipy matplotlib pytest      # plus uv, which builds each task's environment
python -m pytest -q                                   # unit and soundness tests

# static study
python scripts/select_and_fetch.py                    # results/instances.json, repositories at base commits
python scripts/parse_all.py PARSED/                   # trajectories -> witnessed worlds, one shard per parquet file
python scripts/static_metrics.py PARSED/ static.jsonl
python scripts/analyze_static.py static.jsonl         # results/static_summary.json
python scripts/figures_static.py static.jsonl results/figures
python scripts/fidelity.py 150                        # witnessed lines vs real lines, on a sample

# reward-fidelity audit (tasks: results/audit_tasks.json)
python scripts/dyn_eligible.py eligible.json
python scripts/dyn_extract.py eligible.json TASKS/ 120
python scripts/dyn_run.py TASKS/ OUT/ --workers 4 --timeout-scale 2
python scripts/analyze_dyn.py OUT/ results.json --fig FIG/
python scripts/dyn_table.py results.json              # the table under Reward fidelity
python scripts/dyn_silent.py OUT/                     # every silent error, by task and regime
python scripts/static_departures.py TASKS/ results/static_departures.json
python scripts/facts_size.py TASKS/ results/facts_size.json
python scripts/ask_run.py TASKS/ OUT/ ASK_OUT/        # disclosure on demand
python scripts/analyze_ask.py ASK_OUT/ ask_results.json

# red team: each repro prints the real run, the reconstruction's run and the signals it logged
for f in redteam/*/*.py; do python "$f"; done
python scripts/redteam_classbody_prevalence.py TASKS/ results/redteam_classbody_prevalence.json

# LLM completion
python scripts/llmfill_prepare.py TASKS/ OUT/ PKG/ 40  # then an agent fills each PKG/<task>/world
python scripts/audit_fill_agents.py TRANSCRIPTS/       # did any agent read outside its package?
python scripts/llmfill_grade.py TASKS/ OUT/ PKG/ FILL_OUT/
python scripts/llmfill_grade.py TASKS/ - PKG/ MEMO/ --memo-only
python scripts/llmfill_memo_summary.py MEMO/ PKG/ --out results/llmfill_memorization.json
python scripts/llmfill_fixrecall.py TASKS/ results/llmfill_fixrecall.json PKG/
```

`python -m ghostrepo --help` lists the command-line tool: `world` (trajectories to a witnessed world),
`build` (a world to a loud reconstruction), `footprint` (what a real checkout's tests execute),
`grade` (pass, fail or abstain on a patch in a reconstruction, with what an abstention needs) and
`disclose` (the owner's answer to those needs, from the real checkout).

## Limitations

* Python repositories and SWE-agent traces only; the parser is specific to SWE-agent's tools.
* One task per repository in the dynamic audit; candidates come from the same agent family.
* A1 and A2 are assumptions, and they leak more than their wording suggests. Hidden import-time side
  effects, hidden class-level code, files nobody mentioned and existence probes can change a verdict
  without a signal ([Known holes](#soundness-contract), [`redteam/`](redteam/README.md)).
* The self-audit log shows that every round of auditing so far has found something. The red team ran
  out of budget before every surface had been attacked: introspection of hidden text, the import
  system, control flow around gaps, patch application, and process boundaries were not reached.
* The memorization test uses one model family as the filler, and string literals as the probe: it
  shows recall, it does not measure how much of a fill's *behaviour* depends on it.

## Related work

* **Trace to environment.** Terminal-Universe (arXiv 2609.04148) replays the file operations of
  359,593 public CLI and software-engineering trajectories into partial workspaces, and a completion
  agent supplies the missing files and dependencies (68,263 environments, their Table 12). An agentic
  judge with read-only tools found replay-only workspaces sufficient for 20.1% of SWE repositories and
  77.1% after completion (40.2% and 93.5% for terminal environments, their Table 2); a manual check of
  30 terminal completions found no task solutions (their Appendix B.1). Those SWE repositories are
  public, the setting in which Finding 3 shows that completion can be recitation.
  SWE-World (arXiv 2602.03419) replaces Docker with models trained on real rollouts. Its reward model,
  which sees the gold patch and the tests, agrees with Docker at accuracy 0.754 to 0.770 and precision
  0.779 to 0.780 (their Table 4): about one run in five that it scores as correct fails in Docker. With
  a reward model that does not reason first, the RL policy learned to submit "short, invalid solutions
  that are mistakenly flagged as correct" (their Section 7.2).
  Trace2Eval (arXiv 2611.06506) recovers workspaces for 129 tasks from 20,000 online coding-agent
  traces: a mocker agent fills partly seen files, and recovery is judged by replaying the recorded tool
  calls (mean score 0.9175) and by human review (82.6% accepted). SWE-Together (arXiv 2606.29957) turns
  11,260 recorded sessions into 109 tasks after an LLM screen rejects sessions whose deliverable
  depends on external state.
  Of the four, only SWE-World compares its rewards with real execution. Trace2Eval leaves unavailable
  private inputs as "explicit gaps" and Terminal-Universe rejects tasks whose workspace is broken, but
  both do so while building; no grader abstains on a run that touched what its environment lacks, so
  none can separate the errors an environment could have flagged from silent ones. None tests
  completed code for recall of the original repository.
* **Simulated environments and their fidelity.** ToolEmu (arXiv 2309.15817), StableToolBench (arXiv
  2403.07714), DreamGym (arXiv 2511.03773), WebWorld (arXiv 2602.14721) report gains from simulated
  environments; world-model fidelity on state changes is limited (arXiv 2406.06485).
* **Benchmark and grader validity.** SWE-bench Verified annotations, ImpossibleBench (arXiv 2510.20270)
  on tests that contradict the specification, and analyses of SWE-bench trajectories (arXiv
  2503.12374) show that graders, not just agents, fail.

## Relation to [trace-contract](https://github.com/raj200501/trace-contract)

`trace-contract` is about the verifier side of a single task: correction-aware verifiers, triage of
false accepts and false rejects, sandboxed grading and Harbor export. This repository is about the
environment side: what a trace alone lets you rebuild, how wrong a grader built on it can be, how to
make it abstain instead of guessing, what an owner must disclose, and whether LLM completion hides the
gap by remembering public code. The code shares nothing with it.
