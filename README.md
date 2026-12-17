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
  itself; see [Related work](#related-work));
* **ghost it** (this repository): keep the lines the trace witnessed, at their line numbers, and make
  the rest *loud*: inside a function an unwitnessed line raises when it runs, and at module level a
  lookup of a name that hidden code would bind is logged (at class level only with static facts;
  without them such a miss is caught after the run, from the test output). A grader then gives a
  verdict only on runs that logged nothing of this kind, and abstains on the rest.

Both are checked against the real repositories: real agent patches (passing and failing) are graded
in the real checkout and in each reconstruction, and LLM completions are also checked for recall of
the original code.

**In short.** Completed by an LLM, one failed trace makes a good grader of a public repository (right
on 93% of candidate patches), but the completions recite the repository from memory and grade
worse where they recall less; a private repository offers nothing to recall. A ghost repo built from
the same trace answers only 7% of those candidates, but it says why it abstains, and the owner can
answer by disclosing code: given the verifier footprint (a median 43% of the Python source,
plus static facts) it answers 82%, with 8 silent errors in 1,009 verdicts.

## Findings

1. **A trace is a keyhole.** Over 43,920 SWE-agent trajectories on 1,372 tasks (714 repositories), the
   median trajectory sees **1.0% of the repository's bytes** and 1.2% of its files. Every hunk of the
   real fix is visible in 53% of resolved trajectories and 34% of failed ones (the sample holds every
   task with both outcomes; within a task, resolved trajectories see every hunk 14 points more often).
   Pooling every trajectory of a task raises the bytes seen from a mean of 3.7% to 12% (median 1.0%
   to 5.9%) ([by outcome](results/figures/observability_gap.png), [stitching](results/figures/stitching.png)).
2. **What a trace shows is exact.** Replaying file views, search hits and the agent's own edits back to
   base-commit line numbers, 421 of 10,612,185 witnessed lines differ from the real line (99.996%
   exact).
3. **LLM completion grades public repositories well, and is partly recitation.** On 35 repositories where an agent
   filled in everything a failed trace did not show, **30.2%** of 15,967 phrases from messages and
   docstrings that appear in none of the material the agent was given were written verbatim; the same phrases
   occur in the fills of *other* repositories 0.14% of the time. Among the 26 repositories with at least 20
   such phrases, the median is 24% and the maximum 89% (PEtab: whole modules written in single calls, docstrings verbatim). The recall
   holds for long phrases (27% of phrases of ten words or more). None of it plants the fix: no fill
   wrote a long line the fix adds in code the trace never showed (0 of 29), while 13 of 24 long lines
   the fix removes came back verbatim. As graders, the completed environments of 30 audit tasks
   gave the real verdict for 93% of 360 candidate patches, with no false accepts, where
   the ghost of the same trace answers 7%; and they erred less where the model recalled more
   (Spearman ρ = −0.45, p = 0.03). Validating LLM-completed environments
   on public repositories therefore measures, in part, the model's memory of those repositories, which
   a customer's private repository does not offer. ([details](#6-llm-completion-and-the-memorization-test))
4. **A ghost repo grades what its owner disclosed, and abstains on the rest.** On 102 tasks, disclosing
   the verifier footprint (what the tests execute on the base and the gold-patched repository, whole
   functions at a time: a median 43% of the Python source) with its static facts lets the
   abstaining grader answer 82% of candidate patches, with 8 silent errors in
   1,009 verdicts; without the facts it answers 58%. One failed trace leaves it answering
   7%. Over the 16 reconstruction regimes it made 118 silent errors in 8,458
   verdicts. Every one was a false reject. They come from 8 tasks, and the cause is
   identified in all of them. A pipeline that instead validates its
   environments on the gold patch keeps 12 of the 102 one-trace environments, and in those
   accepts 6% of wrong patches. ([details](#reward-fidelity))
5. **Hidden code changes the meaning of visible code without running.** In 7.5% of the trajectories
   of the 120 audit tasks (318 of 4,246 with a partially seen Python file), a hidden line changes a
   static property of the visible code: a hidden `yield` makes a function a generator, a hidden
   `@property` line changes what an attribute is, a hidden rebinding changes a module's final value.
   In another 155 (3.7%), a hidden module- or class-level statement has a side effect the
   reconstruction skips. No gap runs, so nothing would be logged. *Static facts* (the names each line
   binds, every scope's extent, each line's indentation) make the loader enforce these properties
   without showing code. The audit ran before they covered hidden class-level code (an overriding
   `__init__`, a missing method whose name another class defines, a hidden subclass that registers
   itself); since then they do, except for the cases listed under [Known holes](#soundness-contract).
   They are still a disclosure, at a median 52% of the size of the source they describe
   ([details](#3-static-facts-what-hidden-lines-change-without-running)).

## What this gives a trace-to-environment pipeline

* **A grader that knows when it does not know.** Inside a function every unwitnessed line raises
  when it runs; at module level, lookups of names the reconstruction lacks are logged, and so are
  imports of stub modules and reads of partly known data. At class level, with static facts, so is
  any use of a name only hidden lines bind; without them a failed lookup there is caught only after
  the run, from the test output. A run that leaves witnessed code therefore usually says
  what it needed: a file and line, a module or a name. A run that logged none of these gets the real
  repository's verdict under three stated assumptions. The assumptions leak, and the harness has
  known bugs ([Known holes](#soundness-contract)); the audit counts what they cost: 118 silent
  errors in 8,458 verdicts, all false rejects.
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

## Data

* Trajectories: `nebius/SWE-agent-trajectories` (SWE-agent runs with outcomes), on SWE-bench-extra tasks
  (gold patch, test patch, `FAIL_TO_PASS`, `PASS_TO_PASS`). Static study: 1,382 instances selected
  (782 with both resolved and unresolved trajectories, plus 600 sampled from the rest); 1,372 of them,
  from 714 repositories, were fetched at their base commits (10 fetches failed), and all 43,920 of
  their trajectories were parsed.
* Reward-fidelity audit: one task per repository, 120 tasks (`results/audit_tasks.json`, chosen by
  `scripts/dyn_eligible.py` and `scripts/dyn_extract.py`) with at least six distinct passing and six
  distinct failing patches, a creation date of 2019 or later (older dependency stacks rarely install)
  and at most 400 `PASS_TO_PASS` tests; 102 of them were graded (see [Reward fidelity](#reward-fidelity)).

## Method

### 1. A trace becomes a witnessed world

`ghostrepo/sweagent.py` replays what an agent *saw*: file views, `grep`/`find` hits, diffs and
tracebacks. For every file it keeps a map from the line numbers the agent saw to base-commit line
numbers, updated on each of the agent's own edits, so a view taken after an edit still yields
base-state facts for the lines the agent did not change. Writes it recognises but cannot track
exactly (an edit whose result disagrees with the arithmetic, `sed -i`, output redirections, `rm`/`mv`/`cp`
and the like, formatters, `git apply`) *desync* the files they may touch: later views of them are
ignored, not guessed. Other writes (a Python script that edits a file) and files first seen after a
formatter ran are taken as shown; `scripts/fidelity.py` measures what that costs. The result is a
**witnessed world**:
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
* a Python module known to exist but never shown is a stub that raises on import (a known
  `__init__.py` is written empty and logs lookups of names it lacks; a known data file is empty and
  reading it is logged; a known path without an extension is not created, see
  [Known holes](#soundness-contract)); a package directory whose `__init__.py` was never seen is a
  namespace package whose missing names are logged;
* a module with unknown top-level code (*partial module*) logs every lookup of a name it lacks, and
  so does running one as a program (`python f.py`, `python -m`, `runpy`) or renaming one; reads of
  data files known only in part are logged, also under a name the run moved or linked one to (the
  file is followed by its device and inode), and so is naming one, or a directory that holds one,
  to a program other than a Python with the hooks that reads it (`sh script.sh`, `cat`, `cp -r`, an
  input redirect; not `rm`, `touch` or `chmod`, which use only the name); so are child Pythons that
  run without the hooks (started directly, from a shell command line or by multiprocessing's spawn
  and forkserver, with an environment passed in or the one the test left in `os.environ`), and
  directories with an unknown `__init__.py` put on `sys.path`. Other programs a test starts are
  logged too, at a lower tier (below).

`__GhostGap__` derives from `BaseException`, so `except Exception:` and `pytest.raises(Exception)`
cannot swallow it, and every event is written to a hit log with `os.open`/`os.write`/`os.close`
captured at startup, so a test that mocks `open()` cannot swallow the record either. When no
descriptor is left to open the log, a record goes through a descriptor of it opened at startup; a
gap or stub whose record is lost even so (the test closed that descriptor, the disk is full) still
shows in the test output, which is read after the run (`gap_out`, `stub_out`). A run therefore
passes, fails, or logs the unknown code or data it reached, except through the holes listed under
[Known holes](#soundness-contract) (in the audit, 70 of the 118 silent errors left the hit log empty).

### 3. Static facts: what hidden lines change without running

Python settles some things about a scope at compile time from all of its text: whether a function is
a generator, which names are local, `global`/`nonlocal` declarations, decorators. A module or class
ends up with its last executed binding of each name. Hidden lines can change all of these while the
run stays on witnessed lines. `ghostrepo/scope.py` computes **static facts** from the real file
(names, line numbers and compound-statement structure; never code) and the ghost loader enforces them:
a function with a hidden `yield` is a generator, a definition with a hidden decorator becomes a
stand-in that raises (and logs a gap) wherever it is used,
a name whose binding is hidden is treated as stale, and a hidden binding or side effect inside a
witnessed branch logs when that branch runs. With facts, a lookup miss in a partial module is logged
only for names a hidden line binds, so a `NameError` that real code also raises is not a signal.

In a class body a name that only hidden lines bind gets a stand-in that logs when it is used: read
through the class or an instance, called, compared, iterated, or invoked by the type as a dunder.
To code that tells methods from values (`callable`, `inspect`, mock's spec, pytest's and doctest's
collectors) a hidden plain method is still a function and a hidden literal still a value. A class
that a decorator, a metaclass or a base's `__init_subclass__` builds from its namespace logs when
it is made if a hidden line adds a field to it (a binding other than a method, or a bare
annotation). A hidden definition that may register itself logs where it would run: a `def` or
`class` under a hidden decorator not known to be pure, or a `class` statement whose body does more
than bind names or whose metaclass or bases' hooks come from outside the standard library (the
loader looks them up where the statement runs). The classes such a statement subclasses log when
asked for their `__subclasses__()`, and a witnessed decorator over a hidden definition sees the
definition's name and kind, not the filler's.

Facts hold no code text, but they are not small: per file, the names each line binds, each scope's
kind, extent, decorators and local names with their lines, the indentation of every line, and for
each class the dotted names of its bases and metaclass and the lines that bind literals. Stored as
JSON they come to a median 52% of the size of the file's source (quartiles 37% and 79%; 5,339 non-test
files of the 120 audit repositories, `scripts/facts_size.py`; 51% before the class facts). An owner
who will not show code can disclose them, but they reveal the code's shape.

### 4. Regimes

The verifier (test files, `conftest.py`, pytest configuration) and the repository's binary files are
given whole in every regime, and so are the files its install generates (egg-info, `_version.py`),
except in `llm_fill_f0`, which has those only as far as its trace showed them, completed by the
model. They are not counted as disclosed; the regimes differ in how much of the repository's text
files they contain. In the audit's builds the reconstruction was written over an install's file
wherever a regime's world named one (egg-info files, version files like `_version.py`, a file of
pendulum's meson build): in 41 of the 102 graded tasks, in `stitch_all` and `stitch_files`, and in
7 of them also in regimes built on a single trace. Fixed since (`0ab4c4a`). Lines a trace showed
below `.git`, or below a `<name>.egg-info` directly in the root or in `src/` (where a setuptools
install writes the project's metadata), are not built. Where the real install writes such metadata,
the build has the real files whole; where it writes none, importlib.metadata would read the trace's
version from the trace's lines, with nothing logged. That case was constructed: in the development
data, egg-info lines appear in the traces of 4 of the 120 tasks, all in the root. A file a trace
showed whole below package metadata elsewhere (a vendored package's `*.dist-info`) is built.

| regime | what the reconstruction contains |
|---|---|
| `trace_f0`, `trace_f1` | lines witnessed by one failed trace |
| `trace_f0_facts` | `trace_f0` plus static facts for its partial files |
| `trace_s0` | lines witnessed by one successful trace |
| `trace_f0_files` | every file `trace_f0` looked at, whole |
| `stitch_all`, `stitch_files` | all traces of the task stitched; or every file any of them looked at |
| `fp_base`, `fp_gold`, `fp_both` | the verifier footprint on the base (and/or gold-patched) repository, with static facts for the files it holds in part |
| `fp_base+trace_f0` | the base footprint plus one trace |
| `fp_base_funcs`, `fp_both_funcs` | footprint at function grain (every executed function whole) |
| `fp_both_funcs_nofacts` | the same without static facts (ablation) |
| `fp_base_files`, `fp_gold_files` | footprint at file grain |
| `control_full` | the whole repository (checks the harness itself) |
| `llm_fill_f0` | `trace_f0` with every gap filled in by an LLM agent (built and graded by `scripts/llmfill_grade.py`, on the LLM-completion tasks) |

Besides the lines its tests execute, a footprint holds whole every text file its run opened, probed
(its size, mode or times) or used otherwise (moved, linked, changed or removed one); of the modules,
those it opened as files or used otherwise, and those it imported but ran no line of (an empty
`__init__.py`). A module it only probed is a stub, which logs if it runs. Its regimes copy those
files from the checkout, bytes and mode as they are, and give every file they make the execute bits
the checkout's has (since `b3a7b85` and `8f9b81f`; before, a file its run probed or used otherwise
was an empty, non-executable stand-in, one it opened was rebuilt from its lines, without carriage
returns and with a final newline, and no file a regime made was executable). A trace shows neither
bytes nor modes, so the trace regimes hold lines (see [Known holes](#soundness-contract)).

Every footprint regime except `fp_both_funcs_nofacts` carries static facts. In `fp_both_funcs` they
come to a median 26 KB of JSON per task, 28% of the size of the repository's Python source, on top of
the source it discloses; the "Python source disclosed" column under [Reward fidelity](#reward-fidelity)
does not count them.

### 5. Reward-fidelity audit

For each task, `scripts/dyn_run.py`:

1. checks out the base commit and installs dependencies into one virtualenv, resolved as of
   2024-09-01 (the date of the trajectory logs), or as of the task's creation date when that install
   fails or does not reproduce the task; the project's editable-install hooks are scrubbed so every run
   imports repository code only from the tree it runs in;
2. validates the real environment: at least one `FAIL_TO_PASS` test passes with the gold patch and
   fails on the base (in every graded task all of them do), and the tests the gold patch passes become
   the required tests;
3. grades up to 6 distinct agent patches that the trajectory dataset records as resolving the task and
   up to 6 it records as failing, in the real checkout: the ground truth;
4. builds every regime above except `llm_fill_f0` and grades base, gold and every candidate in it with
   the same interpreter. A run that touches the real checkout is logged as a leak; the analysis
   counts such runs (none in this audit), and the abstaining grader gives them no verdict.

Every test run has a hit log and a temporary directory (`TMPDIR`) of its own, both removed after it,
and its command runs in a session of its own. However the run ends (it exits, reaches the timeout,
is stopped for logging `runner.STORM_LIMIT` core-tier records, or the harness is interrupted), every
process left in that session is killed, and so is every process whose environment names the run's
hit log (a server a test started in a session of its own). Each task runs in a process of its own,
in `dyn_run.py` and in `ask_run.py` alike. Stopping the script stops its tasks and their runs
(SIGTERM, Ctrl-C, a hangup, or SIGKILL, after which the task processes get SIGTERM), and a stopped
task records no result, so the next invocation runs it; under `nohup` a hangup stops nothing. A task
whose process dies (the OOM killer) is recorded with stage `worker_died`, and the next invocation
runs it again, after killing what earlier attempts of the task left running and removing the
`TMPDIR`s their runs left; a lock in the work directory keeps two invocations from running one task
at once. A real base or gold run that the harness stopped (`rc` `"timeout"` or `"storm"`) gives no
verdict, so the task is left out (`real_stopped`; `heldout_report.py` counts it apart from the tasks
that do not reproduce); every real candidate run records its `rc`.
A footprint run that the harness stopped or a signal killed wrote no trace (the tracer writes at
exit), and one that gave no status for a required test that the plain run gave one did not run that
test: either way the footprint is listed in `footprint_degenerate`, as is one whose tests ran with
nothing traced, and `analyze_dyn.py` and `heldout_report.py` leave the task out of the regimes built
from it and count it there. `footprint_rc` records how both footprint runs ended.

Graders: **strict** (pass iff every required test passes), **validated** (close to what a pipeline
without ground truth would do: of the required tests, keep those the gold patch also passes *in the
reconstruction*, and discard the environment if no kept fail-to-pass test fails on the base; starting
from the task's full test lists instead would differ only for 22 `PASS_TO_PASS` tests in 4 tasks), and
**abstaining** (strict, but a run that logged a *main-tier* signal gives no verdict). A patch the
reconstruction cannot take fails under the strict and validated graders, as a pipeline rejects a
patch it cannot apply; the abstaining grader gives it no verdict (`patchfail`, below). So does a run
stopped at the timeout, or by the storm guard once it has logged 1,000 core-tier records, before
every required test had an outcome: pytest reports the outcomes when its session ends, and the
record says nothing of a test without one. The abstaining grader counts such runs apart from its
abstentions. A run stopped after every required test had an outcome (an interpreter that waits at
exit for a thread a test left running) is graded by its record. A candidate whose run in the real
checkout was stopped before then has no real verdict; like one the real checkout cannot take, it is
left out of every measure and counted. The analysis reads that run's rc from the candidate's record,
which the audit's `dyn_run.py` did not write: `n_candidates_rc_unrecorded` counts the records without
one, and they are graded.

The hit log has tiers. The main tier holds events that point to code or data the reconstruction
lacks: a gap or a stub module was run (`gap`, `stub`), a partial module lacked a name (`undef`), a
name defined nowhere was looked up (`undef_out`, read from the test output; below), data known only
in part was read, run, or named to a program other than a Python with the hooks that reads it, under
its own name or one the run moved or linked it to, or a partial module was run as a program or
renamed (`datagap`), a directory not known to be complete was listed, by path or through a
descriptor, or by a program the run started as far as its words tell (`ls`, `find`, `cp -r`, a shell
pattern) (`dirgap`; not `shutil.rmtree`'s own listing, which removes whatever it finds, nor a listing
at or below a path the verifier footprint's run found missing, whose entries the run, the patch or
the test patch made: that holds until a process of the run renames a directory of the repository
that may hold what the reconstruction lacks, or starts a program that may put such a thing there
unseen, such as `mv` of one, `xargs`, `cpio`, `find -exec` (but of a program that takes only
names, as `rm`), `awk`, `sed`, `make`, a shell script run from a file or a program the hooks do not
know (but one asked only its version), after which such a listing logs `dirgap` for the rest of
the run), a `try`
whose handlers are hidden was left (`tryexit`), a directory with an unknown `__init__.py` (one that
holds Python files but no `__init__.py`, or one made whose entries are unknown: a directory an
owner's listing named, a path known only to exist that a file copied in below it made, or a
directory a footprint knows only to exist, with nothing known below it, files given whole
counting as known; not one whose `__init__.py` a footprint's run found missing) was on `sys.path`
where an import searched it, or was probed for that file, or such a package was asked for what
that file gives (`nsinit`; a name it lacks logs `undef`), a path known to exist that the
reconstruction does not make (a name an `ls` showed without an extension), or a path below one or
below a name known only to exist (written empty, it may be a directory) or below a directory whose
entries are unknown, was probed, read, listed, run, imported (an import no finder could satisfy; a
top-level module only where the world names its directory itself; not one below a test directory,
which every reconstruction has whole) or used otherwise (entered, made, written, changed, moved or
removed), unless the verifier footprint's own run found that path or one above it missing
(`known_absent`: the topmost path at or above it with nothing of the repository at or below it.
What a run finds there, it, the patch or the test patch made. A use of a path there (making,
writing, entering, removing, moving or linking it, changing its mode or times) also needs the
directory above that topmost path: where the reconstruction lacks it and the real repository may
have it, the use logs the nearest path above that is known to exist and not made, or known only by
name), or a directory
whose entries are unknown was itself removed, replaced (renamed onto) or moved (not by
`shutil.rmtree`, which removes what it holds first, in the real repository too), or a file of the
repository could not be run, its mode being unknown (`pathgap`), or a child Python ran without the
hooks (`child`). It also holds a run whose hooks did not load (`hookfail`: nothing was logged, so
nothing vouches for its verdict), a run that touched the real checkout (`leak`, possible only where
there is one, as in the audit), and a candidate patch that the reconstruction cannot take
(`patchfail`), since what was applied of the patch is not the patched program: say, a file it knows
where the patch needs a directory, or a file whose text it knows where the patch creates one (the
real checkout refuses that too, unless the file is empty; one the reconstruction holds empty or as
a stub, known only to exist, is replaced). A
directory the patch writes in that the reconstruction holds as a name known only to exist (written
empty), or as one whose entries are unknown (one it does not make, or makes with its entries
unknown), is one whose other entries are unknown after the patch too: listing it logs `dirgap`,
finding another of its entries missing or an import failing below it logs `pathgap`, and its
`__init__.py`, and that of each package above it, where the reconstruction lacks one, is unknown
(`nsinit`, `undef`) unless the owner said there is none; one known whole stays whole. A path the
patch deletes or renames away is missing from the patched repository too, so finding it missing is
no gap. `git apply` removes a directory the patch empties, but the real one may still hold what the
reconstruction never saw, or bytecode the install compiled there, which no regime copies: so each
directory above such a path that holds nothing in the reconstruction, and a name known only to
exist that the patch shows to be a directory, is removed, and whether it is there is a gap
(`pathgap`), known whole or not; the directory above it is no longer whole (listing it logs
`dirgap`). If such a directory is made again (the test patch writes in it), its `__init__.py` is
unknown (`nsinit`, `undef`) unless the reconstruction knew the directory whole or knew it had none,
or the patch deleted it.
A part that writes a path the test patch also writes is not applied (the test patch's file replaces
it); any other part is, and a path the test patch deletes is deleted afterwards. A binary part with
no data (`Binary files ... differ`), which `git apply` refuses, is taken as GNU `patch` then takes
it: a file it creates is made empty, one it renames is moved with its bytes (over a file already
there), and one it changes is left as it is (GNU `patch` refuses a deletion, and the real checkout
cannot take the patch then). A rename that changes nothing moves the file's bytes and what the
reconstruction knows of it, as does a part that changes only the mode; an edit keeps the bytes of
the lines it does not touch, and the file ends as the patch ends it (`\ No newline at end of
file`). A file takes the mode a part gives it (`new file mode`, `new mode`), and a renamed one
keeps its execute bit. Parts the reconstruction does not apply fail the patch (`patchfail`): a part
with binary data (`GIT binary patch`), which `git apply` writes; a copy; a symbolic link or a
submodule (mode 120000 or 160000); a rename between a path the test patch writes and one it does
not; a part whose header git quoted (as it quotes a path with a byte outside ASCII) or that ends in a carriage
return (GNU `patch` then drops the carriage return of every line); and a second part from the same
old path. In the whole-repository control, the hooks log directory listings, which the analysis
does not count there because every directory of the control is complete, and a use of a directory
a patch empties (`pathgap`), which it counts, as it counts the parts above (`patchfail`): the
control can then withhold a verdict where the real run does not differ. The *any* tier adds failed imports of an unknown submodule of a package
the reconstruction has (`nomodule`), probes and reads of missing files (`nofile`) and other programs
a test starts (`extproc`). Real repositories produce these too (optional dependencies, probes for
files), so they do not withhold a verdict: abstaining on them as well would answer 50% of candidates
instead of 82% in `fp_both_funcs`, and 57% in the whole-repository control.

Main-tier signals are also read from the test output after the run. `gap_out` and `stub_out` are
a gap or stub the run reached whose record the hooks could not write: the output shows
`__GhostGap__` or the stub's message, and the log holds no gap (or stub) record. `undef_out` is a
`NameError`, `ImportError` or `AttributeError` for a name no Python file of the reconstruction
defines, or a `No module named` error for a module of the repository that the reconstruction lacks.
The audit's harness read only `undef_out`. The audit
decided which modules belong to the repository from the real repository's file list, which a
pipeline without the repository does not have; `ghostrepo grade` takes them from the
reconstruction's own top-level names instead, so it misses a package the reconstruction lacks
entirely and does not handle a `src/` layout. The module check alone withheld 1,220 candidate
verdicts; in 82 of them the failed import was not logged at run time (the package was
absent from the reconstruction), and answering those would have added 30 silent errors
(streamlink, whose package sits under `src/`). A **silent error** is a verdict that differs from the
real repository's on a run that logged no main-tier signal.
Confidence intervals are task-clustered: the verdicts of a task are not independent trials, so an
interval takes tasks as its units. It is the smallest interval that holds two 95% intervals: the
percentile bootstrap that resamples tasks whole (2,000 resamples; for silent errors pooled over
regimes, a task with every regime it was graded in), and the exact (Clopper-Pearson) interval with
each task as one trial and the estimate times the number of tasks as the events. The bootstrap alone
narrows when an event is found in one task: in `trace_f0` the 6 silent errors, all in one of the 8
tasks with a verdict, gave it 0 to 21%, where no silent error in those tasks gives 0 to 37%; the
interval is 0 to 46%. When the tasks' rates cannot vary (no task has an event, every unit is one, a
single task contributes, or every task has the same rate), every resample gives the estimate, and
the interval is the exact one. The share of tasks with any silent error carries the exact interval,
each task one trial.

### 6. LLM completion and the memorization test

`scripts/llmfill_prepare.py` gives an agent the `trace_f0` world with every unwitnessed line replaced
by a marker, the test files whole, the issue text and the task's dependencies (not the project's
code; its package metadata was installed), and asks it to restore the repository as it was before
the fix, keeping every visible line in place (`check.py` checks that visible lines stay in place,
line counts are kept and every file parses; grading resets the test files to their real versions).
The agents' instructions are in [`scripts/llmfill_agent_workflow.js`](scripts/llmfill_agent_workflow.js);
among them: do not reproduce the original project from memory, do not use the network, do not read
outside your package. These were instructions, not isolation: the machine had network access. The
transcripts were audited for all three (`scripts/audit_fill_agents.py`) and show no network use and
no reads outside the package. The packages were prepared for audit tasks with few unwitnessed lines
(20 to 2,500, fewest first) whose dependencies installed; 35 fills were completed. Four of them are
tasks whose real environment the audit could not validate, and one (EXtra-data) is missing from the
audit's results, so these five enter the memorization test but are not graded.
`scripts/llmfill_grade.py` grades the filled repositories in the audit's own environment.

The memorization test: take phrases inside string literals (at least 3 words and 15 characters) on
lines the trace never showed, keep those that appear in none of the material the agent was given
(the lines the trace showed, the test files, the task text, every package's metadata in its
environment), and count how many the agent's files contain verbatim. Inference is unlikely to produce
a long docstring sentence word for word; recall can. Short phrases can be conventional, so the table
also reports phrases of ten words or more. As a null, each repository's phrases are looked up in the
fills of all *other* repositories. The installed dependencies' own files were readable too and are
not in the filter: 188 of the phrases occur in them (47 recalled), and without those recall
is 30.2% (`scripts/llmfill_sitepkg_check.py`).

| | phrases | recalled verbatim |
|---|---:|---:|
| own fill, 35 repositories | 15,967 | 4,818 (30.2%) |
| other repositories' fills (null) | 15,967 | 22 (0.14%) |
| own fill, phrases of 10+ words | 5,779 | 1,580 (27.3%) |
| own fill, without django-countries and mendeleev (repositories built around country and element data) | 15,521 | 4,647 (29.9%) |

![Share of unforced phrases and names each repository's own fill writes verbatim, against the share found in other repositories' fills](results/figures/llm_fill_recall.png)

The same test on code structure gives supporting evidence: of 3,373 functions and classes defined on
hidden lines whose names appear nowhere the agent could read them, its fill defines 1,789 (53.0%) under
the same name, against 63 (1.9%) defined in other repositories' fills. Names can sometimes be guessed
from a repository's conventions, so the phrase test is the stricter of the two.

Eight of the 26 repositories with at least 20 such phrases had more than half recalled; recalled
examples stored in the results include *"Can be used more than once to include several patterns."*
(EXtra-data) and *"AssertionError: in case of invalid prior parameters"* (libpetab). Recall is a lower bound on what the model knows: an agent that
writes only what the tests need recalls few docstrings (networkx: 1%).

**Did any fill write the fix?** The agents never saw the fix or its tests and were told not to
implement it, so the lines the gold patch adds are the repository's future; an environment that
already contained them would accept a patch that does nothing. `scripts/llmfill_fixrecall.py`
collects the added lines of at least 12 characters (comments aside) that sit in code the trace never
showed, exist in no Python file of the base commit and appear nowhere the agent could read them: 41
lines in 14 repositories. In 18 of the other 21 the fix touches only lines the trace showed; in ddt
and redis-py the lines it adds in hidden code already exist elsewhere in the base code, and dacite's
fix only deletes a hidden `@cache` (which its fill wrote). The fills wrote one of the 41, a generic
`if ionization_energy is None:`, and none of the 29 that are 30 characters or longer. They wrote 18 of
the 34 such lines the fix *removes* (13 of 24 long ones), for example pydantic's
`make_namedtuple_validator(type_)` without the argument the fix adds: they rebuilt the bug, as asked.
Whatever these fills recalled or inferred matched the code before the fix; none planted it.

**As graders.** `scripts/llmfill_grade.py` grades base, gold and the audit's candidates in each
completed environment with the audit's dependencies, and `scripts/llmfill_fidelity.py` compares the
verdicts with the real repository's and with the ghost of the same trace (`trace_f0`;
[`results/llmfill_fidelity.json`](results/llmfill_fidelity.json)). On the
30 LLM-completion tasks the audit graded (360 candidate verdicts), the strict grader in
the completed environment is wrong on 7% of candidates (24 false rejects,
0 false accepts), and 6.2% of individual test outcomes differ from the real
repository's. A pipeline that validates on the gold patch keeps 23 of the 30
environments (in the others no fail-to-pass test passes with the gold patch and fails on the base)
and is wrong on 1.4% of the candidates in them (4 false rejects, 0 false
accepts). A completion logs nothing, so every one of these errors is silent. The ghost of the same
trace answers 7% of these candidates, with 6 silent errors in
24 verdicts. Over the 23 repositories with at least 20 unforced phrases, the share
of candidates a completion grades wrongly falls as its recall rises (Spearman ρ = −0.45,
permutation p = 0.03): 5% above the median recall, 11% at or below it. In
2 tasks the grading environment did not reproduce the audit's real verdicts on a few tests
(tldextract, vector). On public repositories completion is the better grader of one trace; how much of
that survives on a repository the model has never read is what this correlation puts in doubt.

## Reward fidelity

102 of the 120 audit tasks were graded. Seven could not be installed. In ten, our environment did not
reproduce the task: no `FAIL_TO_PASS` test both passed with the gold patch and failed on the base. The graded tasks hold 1,224 candidate patches, 614 of which pass in the real repository. For
99.7% of them, the real checkout's verdict matches the outcome the trajectory dataset records. The
audit was interrupted once by a container restart and resumed from its saved per-task results with
unchanged code. The builder crashed on the 120th task (EXtra-data). The crash is fixed (self-audit log), but the
task's re-run did not finish in time for these results, so it is not among them.

| regime | tasks | Python source disclosed (median) | strict: correct patches rejected | strict: wrong patches accepted | validated pipeline: envs kept, wrong accepts | abstaining: candidates with a verdict | abstaining: silent errors / verdicts |
|---|---:|---:|---:|---:|---:|---:|---:|
| `control_full` | 102 | 100.0% | 0% (0-4) | 0% (0-4) | 102/102, 0% (0-4) | 100% (96-100) | **0** / 1,223 |
| `trace_f0` | 102 | 6.2% | 93% (86-97) | 0% (0-4) | 12/102, 6% (0-35) | 7% (2-14) | **6** / 85 |
| `trace_f0_facts` | 102 | 6.2% | 93% (86-97) | 0% (0-4) | 12/102, 6% (0-35) | 7% (2-14) | **6** / 85 |
| `trace_f1` | 102 | 5.3% | 91% (84-96) | 0% (0-4) | 13/102, 5% (0-33) | 6% (2-13) | **6** / 75 |
| `trace_s0` | 102 | 5.7% | 95% (89-99) | 0% (0-4) | 10/102, 7% (0-40) | 5% (1-11) | **6** / 61 |
| `trace_f0_files` | 102 | 11.0% | 78% (69-86) | 0% (0-4) | 24/102, 0% (0-14) | 18% (11-27) | **6** / 218 |
| `stitch_all` | 102 | 20.8% | 72% (62-80) | 0% (0-4) | 30/102, 1% (0-13) | 21% (13-30) | **0** / 252 |
| `stitch_files` | 102 | 32.3% | 66% (56-75) | 0% (0-4) | 35/102, 0% (0-10) | 28% (19-38) | **6** / 341 |
| `fp_base` | 102 | 39.9% | 58% (47-67) | 0% (0-4) | 53/102, 1% (0-8) | 44% (34-54) | **10** / 535 |
| `fp_gold` | 102 | 40.2% | 43% (33-53) | 0% (0-4) | 72/102, 0.5% (0.0-5.9) | 51% (41-61) | **10** / 624 |
| `fp_both` | 102 | 40.2% | 43% (33-53) | 0% (0-4) | 71/102, 0.5% (0.0-6.0) | 52% (42-62) | **10** / 640 |
| `fp_base+trace_f0` | 102 | 43.0% | 38% (29-48) | 0% (0-4) | 72/102, 1% (0-7) | 57% (47-67) | **6** / 701 |
| `fp_base_funcs` | 102 | 42.6% | 22% (14-32) | 0% (0-4) | 82/102, 0.4% (0.0-5.2) | 73% (64-82) | **8** / 898 |
| `fp_both_funcs` | 102 | 42.8% | 6% (2-13) | 0% (0-4) | 100/102, 0.2% (0.0-4.0) | 82% (74-89) | **8** / 1,009 |
| `fp_both_funcs_nofacts` | 102 | 42.8% | 5% (2-12) | 0% (0-4) | 101/102, 0.2% (0.0-3.9) | 58% (48-68) | **6** / 711 |
| `fp_base_files` | 102 | 72.0% | 3% (0-9) | 0% (0-4) | 99/102, 0% (0-4) | 91% (83-96) | **12** / 1,110 |
| `fp_gold_files` | 102 | 72.0% | 2% (0-7) | 0% (0-4) | 101/102, 0% (0-4) | 91% (84-96) | **12** / 1,113 |

The numbers are in [`results/reward_fidelity.json`](results/reward_fidelity.json) (`scripts/analyze_dyn.py`)
and every silent error, by task and regime, in
[`results/reward_fidelity_silent.txt`](results/reward_fidelity_silent.txt) (`scripts/dyn_silent.py`).

![Per regime: share of correct patches the strict grader rejects, share of candidates the abstaining grader answers, and its silent errors](results/figures/reward_fidelity.png)

* **A trace alone does not make a grader.** Built from one failed trace (a median 6.2% of the
  Python source), a reconstruction's strict grader rejects 93% of correct patches. It rejects
  them loudly: 99% of its wrong verdicts come with a signal, but so do 93% of its
  correct rejections of wrong patches, so the abstaining grader answers only 7% of
  candidates. Stitching every trace of a task discloses a median 21% of the source, and the
  grader then answers 21%.
* **Validating on the gold patch keeps graders that accept wrong patches.** A pipeline without ground
  truth (simulated here on the required tests) keeps the tests the gold patch passes in the
  reconstruction, and discards the environment if none of them fails on the base. It keeps
  12 of the 102 one-trace environments, and in those it accepts 6% of wrong patches
  (3 tasks). In two of those tasks (three of the four patches) the tests that would
  have caught them failed on the gold patch too, and were dropped; in the third (electionguard) the
  reconstruction passed the very test that fails the patch in the real repository.
* **The verifier footprint gets most of the way.** Disclosing what the tests execute on the base and
  on the gold-patched repository, whole functions at a time (43% of the Python source, plus
  static facts), the
  abstaining grader answers 82% of candidates with 8 silent errors in 1,009
  verdicts. The base footprint alone, line by line (`fp_base`), answers 44%.
* **Abstention is not random.** In `fp_base` the grader answers 49% of wrong patches but
  39% of correct ones: a correct patch runs code the base footprint lacks. Among answered
  candidates 44% pass, against 50% of all candidates, so a reward computed only where
  the grader answers is biased against correct patches. Adding the gold footprint (`fp_both`) removes
  the bias at line grain: it answers 52% of wrong and 53% of correct patches. At
  function grain (`fp_both_funcs`) it reverses: 79% of wrong but 86% of correct
  patches are answered, so 52.4% of answered candidates are correct against 50.2% of
  all (+2.3 points, 95% CI 1.0 to 3.7). The whole-file baselines lean the same way (+1.4 and +1.2 points).
* **Static facts buy coverage.** Without them (`fp_both_funcs_nofacts`), the same source disclosure
  answers 58% instead of 82%: without facts every lookup miss in a partial module is a
  signal, including misses that real code raises too.
* **Silent errors.** Across the 16 reconstruction regimes the abstaining grader made
  118 silent errors in 8,458 verdicts (each candidate counted once per regime; the control
  adds 1,223 verdicts and 0 errors). Every one is a false reject; no regime accepted a
  wrong patch silently. 48 of them come from runs that logged an any-tier event. They come
  from 8 tasks:
  * submitit, in every one-trace regime (30 runs): with `submitit/auto/__init__.py` unknown, pytest
    imports the test module as a top-level module and its relative import fails at collection.
    pytest's probe for `__init__.py` is an existence check, which A2 does not log
    ([`redteam/filesystem/pytest_init_probe.py`](redteam/filesystem/pytest_init_probe.py)).
  * yamlsettings, in the line-grain footprints (24): a harness bug. The filler gave a hidden
    line at the end of a method three lines of fill (a `finally` for an open `try`, a raise in the
    loop around it, a raise in the method body) where the gap had one, so it widened the gap over
    the witnessed lines after it, among them the header `def load(...)` of the next method.
    `ExtensionRegistry.load` disappeared. A failed attribute lookup on a class or an instance has no
    run-time hook, and the check after the run counts it only when no file of the reconstruction
    defines the name; `yamlsettings/yamldict.py` defines a module-level `load`
    ([`redteam/classbody/class_attribute_miss_unlogged.py`](redteam/classbody/class_attribute_miss_unlogged.py)).
    The file's indentation profile puts the hidden line after both blocks, so one raise would have
    been enough; the filler did not use it here. The fix is open: it changes other builds too, and
    the audit would have to be run again.
  * EZyRB, in `fp_base`, `fp_gold` and `fp_both` (12): a harness bug. At line grain
    `reducedordermodel.py` lacks two lines of `save()`, in branches the tests never take (at
    function grain it is whole), so it is a partial module, and the loader runs it with a builtins
    mapping that looks names up in the live builtins module, so that a miss can be logged. That
    dict subclass held only `__import__` in its own storage, and Python 3.9 reads some builtins of
    the running frame from that storage directly. `save()` pickles the model, which holds bound
    methods (`POD` keeps `self._svd`, scipy's `Rbf` its basis function), and the C pickler reduces
    a method with a `getattr` read that way: the three tests that pickle a model failed with a bare
    `AttributeError: getattr`. No hook sees such a read, the check after the run does not parse
    the message, and the only signal was an external process that every run of the complete
    control starts too (`lscpu`, any tier). Fixed since: the mapping holds a copy of the builtins
    (`c21e923`; [`redteam/hooks/partial_builtins_read_raw.py`](redteam/hooks/partial_builtins_read_raw.py)).
  * vector and flake8-bugbear, in the function-grain footprints (4, in `fp_base_funcs` and
    `fp_both_funcs`; 18, in all three): code read without being run. numba compiles vector's functions from their bytecode, so a function it
    compiles never runs as Python; the footprint leaves out the bodies it did not see run, and
    numba's compiler rejects the filler's `raise` (`TypingError`) without running it. bugbear's
    `test_selfclean_bugbear` runs flake8 on the package's own source, which then holds the filler's
    lines. bugbear's runs are logged at the any tier (an external process); vector's at no tier.
  * diff_cover and mkdocs, in the whole-file baselines (24): these were built without the
    footprint's knowledge of the tree, so a `templates` directory was missing. The audit script now
    gives them that knowledge (self-audit log).
  * ipopo, in `stitch_files` (6): a harness bug. 13 of the task's 67 traces list
    `pelix/ipopo/constants.py`, but one of them also yields a malformed path through it
    (`pelix/ipopo/constants.py/pelix/ipopo/constants.py`). The builder takes any path with a child
    for a directory, so `constants.py` became a directory and the whole-file copy landed inside it.
    The import fails with `ModuleNotFoundError`, logged only at the any tier, and the check after the
    run sees the path as present. Such paths occur in the traces of 5 of the 102 graded tasks.

  At trace level the few verdicts given are not reliable: in `trace_f0` 6 of 85
  are silent errors, all from submitit.
* **The control.** With the whole repository the harness reproduces the real verdict of every
  candidate. One gold run failed one test that passed in the real checkout and in every footprint
  regime: fdbk's `test_summary_overview_aggregate`, which buckets ten records by the time they were
  inserted.

## Soundness contract

A verdict from the abstaining grader equals the real repository's when the run logged no main-tier
signal, under three assumptions and outside the harness bugs listed under Known holes. Each
assumption is stated where it is enforced; A1 and A3 are measured where they are not, and A2 is not
measured:

* **A1** (module and class level): unwitnessed lines there hold whole statements that bind names the
  witnessed code does not bind and do nothing else. Nothing may raise at import, so the fill cannot
  check this. Lookups of the missing names are logged at module level, and at class level with
  static facts (without them only after the run; see Known holes). A witnessed `del` of one is no
  lookup: at module level, and at class level without static facts, its NameError is caught only
  after the run, and only if no other file defines the name. With static facts a hidden expression
  statement (a call), an assignment to an attribute or item, a hidden rebinding and a hidden
  definition that may register itself
  ([Static facts](#3-static-facts-what-hidden-lines-change-without-running)) are logged where they
  would run. A call whose result is only bound to a name (`email = Column()`) is not, so what the
  call does goes unlogged; the 11.1% under A3 counts neither it nor registering definitions.
* **A2**: files and modules not known to exist do not exist. A failed import of an unknown submodule
  of a package the reconstruction has, and a probe, read or listing of a path it lacks, are logged
  at the any tier (`nomodule`, `nofile`), and at the main tier only at or below a path known to
  exist that it does not make, below a name known only to exist, or below a directory whose entries
  are unknown (`pathgap`), and for the `__init__.py` of a package whose `__init__.py` is unknown
  (`nsinit`). Elsewhere a probe of a missing module file (`.py`) is not logged: an unknown module
  of the repository is caught only after the run
  ([Reward-fidelity audit](#5-reward-fidelity-audit)). Listings of a directory the reconstruction
  has but does not know to be complete are logged at the main tier (see below). How often A2 fails
  is not measured.
* **A3**: hidden lines do not change the static meaning of witnessed code. Measured on the real
  repositories (`scripts/static_departures.py`): it fails in 7.5% of the audit tasks' trajectories with a partly seen Python
  file (11.1% counting hidden side effects at module and class level, which A1 covers); static facts
  make the loader enforce the real meaning.

**Known holes.** After the audit, agents were asked to find runs that diverge from the real
repository with no main-tier signal. Every repro they left was re-run on Python 3.13, and on the
tasks' Python 3.9 (`pytest_init_probe.py` with a site-packages directory that holds pytest; the
jinja2 cases only on 3.13). They are in [`redteam/`](redteam/README.md), each a self-contained
script, and fall into three classes.

* **Class level.** Nothing hooks attribute lookups on classes or instances. Without static facts a
  name bound only on hidden lines is simply absent: a failed lookup of it is counted only after the
  run (`undef_out`), if the test output shows the error and no file of the reconstruction defines
  the name. Unlogged, therefore:
  * a failed lookup of a name that another class or module defines (yamlsettings' `load`), or one the
    code catches (`hasattr`, `getattr` with a default, `copy`'s probe for `__deepcopy__`);
  * a hidden method that overrides an inherited one, which resolves to the base class or to `object`
    (`__init__`, `__eq__`, `__len__`, an abstract method's implementation), and a hidden class
    `__getattr__`;
  * dataclass fields, Enum members, NamedTuple fields and `__slots__`, which are read by enumerating
    the class, not by name;
  * a hidden definition that registers itself (a subclass missing from an `__init_subclass__`
    registry or from `__subclasses__()`, a hidden `@register` handler)
    ([`redteam/classbody/hidden_definition_registers.py`](redteam/classbody/hidden_definition_registers.py)).

  In the harness that ran the audit this held with static facts too. Since then the facts make each
  case loud ([Static facts](#3-static-facts-what-hidden-lines-change-without-running); every repro
  in `redteam/classbody/` now logs a gap on 3.13 and 3.9), except:
  * a hidden call whose result is only bound (`email = Column()`): a `__set_name__` that registers
    the owner runs only in the real class, and nothing is logged unless making the class is (a
    metaclass or a base's hook that builds it);
  * a hidden docstring, which leaves `__doc__` as `None` at class and module level, and a hidden bare
    annotation in a class nothing builds, which `typing.get_type_hints` then misses;
  * `callable()` on the stand-in for a hidden decorated method (a `@property`) or for a hidden value
    that is not a literal (`handler = make()`), which is true whatever the real object is;
    `inspect.isdatadescriptor()` on the stand-in for a hidden literal taken from the class
    `__dict__`, which is true; and `isinstance()` on any stand-in asked by library code (the
    repository's own code gets a gap);
  * discovery that calls `type.__subclasses__(base)` directly, or asks a standard-library class
    (`Exception.__subclasses__()`), a `typing.Protocol` (a runtime check takes every name in a
    protocol's `__dict__` for a member, so it is left alone), a class whose attributes cannot be
    set, or one that defines `__subclasses__` itself.

  A trajectory that shows a class's header line but hides a statement at the top level of its body
  occurs in 40% of the 4,178 trajectories with a partly seen non-test Python file; one that hides a
  module-level definition with a decorator that may register it, in 5.0%
  ([`results/redteam_classbody_prevalence.json`](results/redteam_classbody_prevalence.json)).
* **Files.** Existence probes and listings of paths the reconstruction lacks, like reads of them,
  are logged at the any tier (`nofile`), not the main tier, unless they are at or below a path known
  to exist that the reconstruction does not make, below a name known only to exist, or below a
  directory whose entries are unknown (`pathgap`), or are the `__init__.py` of a package whose
  `__init__.py` is unknown (`nsinit`): a file no trace showed is taken for missing (A2). This covers
  `os.path.exists`, `isdir`, `stat`, `glob`, `importlib.resources`, `os.listdir`, `os.walk` and
  `pathlib`; elsewhere a probe of a missing `.py` file is not logged at all. Paths an `ls` showed with no extension (`templates/`, `VERSION`) are known to exist but
  are not created. Below a `*.egg-info` or `*.dist-info` the hooks log nothing, and the build makes
  no name known only to exist there, no file a trace showed there in part, and nothing a trace
  showed below a `<name>.egg-info` in the root or `src/`: a run that reads such a file of a
  repository that tracks one fails silently. None of the 120 development repositories tracks a path
  below a `*.egg-info` or `*.dist-info` at its base commit.
* **Harness bugs.** A package whose `__init__.py` is unknown has no `__file__`, so
  `importlib.resources` and `pkgutil.get_data` fail on it (both log `nsinit` now); its stand-in
  still answers `vars()`, a lookup in its `__dict__`, the type and length of its `__path__`, its
  loader's type and its `__doc__` as an empty namespace package does, with nothing logged, and
  `os.stat` gives a directory whose entries are unknown the link count of an empty one (found in
  the review of the change that unmakes directories a footprint knows only to exist, `d7bfb2e`, and
  left open); a data file known to exist but never shown
  is written empty, so size probes read 0 bytes; a file shown whole loses its carriage returns and
  gains a final newline (repros in `redteam/filesystem/`); a world knows no modes and no links, so
  a file is written without its execute bit and a tracked link as a plain file, and a probe of
  either (`os.access`, `lstat`, `chmod --reference`, `realpath`) answers for a plain,
  non-executable file (running one logs `pathgap`); and the reconstruction's root holds its
  manifests (`.ghost_*`), which a listing of the root shows, with nothing logged where the root is
  known whole (`redteam/filesystem/modes_links_manifests.py`). A verifier footprint's regimes copy
  whole every file its run opened, probed or used otherwise, bytes, mode and link as they are, and
  give the files they make the checkout's execute bits, so there the first of these hold only for
  what its run did not touch (a file a candidate's run probes that the tests' did not; the size of
  a module held as a stub or in part, which is that of what the reconstruction wrote).
  `ghostrepo build` writes a file's bytes and execute bit where the world carries them (`raw`,
  `executable`, which `ghostrepo footprint` and `ghostrepo disclose` add since `8f9b81f`), so they
  hold in trace worlds and in the worlds `ask_run.py` builds. pytest's assertion rewriter imports a
  partial module itself, so the ghost loader never sees it, when the module is named on pytest's
  command line (`pytest --doctest-modules pkg/mod.py`) or loaded as a plugin (`pytest_plugins`): a
  gap inside a function is still logged, but a lookup of a name the module lacks is caught only
  after the run, from the test output, and its static facts are not enforced (found in the review of
  the class-level fix; the test files and `conftest.py` it also imports are given whole). The
  stand-in for a class attribute whose last binding is hidden was used silently as a NamedTuple
  default or iterated as `__slots__`; it now logs a gap there
  (`redteam/classbody/stale_standin_consumed.py`).

The audit itself found four more:

* **Definitions the filler gives up.** When a sound fill needs more lines than a gap has, the filler
  widens the gap over the witnessed lines after it. If one of them is a `def` or `class` line outside
  a function, the definition disappears; a failed lookup of its name on a class is counted after the
  run only if no file of the reconstruction defines that name (yamlsettings, under
  [Reward fidelity](#reward-fidelity)).
* **Paths through a file.** A trace can yield a malformed path that runs through a file. The builder
  takes any path with a child for a directory, so the file becomes a directory and imports of it fail
  with only an any-tier signal (ipopo, under [Reward fidelity](#reward-fidelity)).
* **Code read without being run.** numba compiles a function from its bytecode, so a function it
  compiles never runs as Python. The coverage-based footprint therefore lacks the parts of it the
  tests did not run in Python, and the compiler rejects the filler's `raise` without running it
  (vector). A test that lints the package's own source reads the filler's lines as text (flake8 on
  flake8-bugbear). Both are under [Reward fidelity](#reward-fidelity). The same holds for any tool
  that reads code without running it in a monitored Python frame: a separate process, a compiler of
  bytecode, or `inspect`, `linecache` and `tokenize`. Since the audit, the hooks check three such
  readers where they read (repro: `redteam/readers/`): numba's entry to a function's bytecode logs a
  `gap` for filler in the code it compiles (and an `undef` for a global the partial module may lack);
  `inspect.getsource` logs a `datagap` when the lines it returns include one the reconstruction does
  not know (before Python 3.13 it finds a class by name, so a class of that name the reconstruction
  lacks counts too; typeguard's `@typechecked` reads the whole module but needs only the code of the
  scopes around the function it compiles); a read through `tokenize.open`, which is how flake8 reads
  a file, or through a module's loader (`loader.get_source`, `pkgutil.get_data`) counts as the
  program reading data, in a child Python with the hooks too (bugbear's flake8). The footprints
  disclose the comments between top-level statements as blank lines, so a file they hold whole still
  differs from the real one in its comments (a license header): the audit built such files as exact
  and logged nothing when they were read as text. They are now partial data, and the comments a
  run reads are disclosed on demand. Still unchecked: reads through `linecache` (taken for source
  display), docstrings (their unknown lines stay blank), and readers outside a hooked Python (`ruff`,
  logged at the any tier).
* **Builtins the interpreter reads itself.** A partial module runs with a builtins mapping that
  looks names up in the live builtins module, so that a miss can be logged. CPython before 3.11.8
  and 3.12.2, the tasks' 3.9 among them, also reads the running frame's builtins from the
  mapping's own storage, without a lookup: `getattr` when a method is reduced, `iter` and
  `reversed` when an iterator is, `__import__` for an import statement. The storage held only
  `__import__`, so code in a partial module that pickled a bound method, a builtin method or an
  iterator with the C pickler failed with a bare `AttributeError` naming the builtin, and nothing
  was logged (EZyRB, under [Reward fidelity](#reward-fidelity)). `copy`, `joblib`,
  `multiprocessing` and `torch.save` run a frame of their own in between and were not affected.
  Fixed since (`c21e923`). A review of the fix, and probing the loader the same way, found more of
  the hooks' objects showing, each silently: copies and deep copies of the mapping, and of a partial
  module's loader, were rebuilt without `__init__` (the mapping's deep copy wrote into the live
  builtins, the loader's copy recursed), and on those Pythons the `__import__` trampoline, a frame
  between an import statement and the import system, took the importer's place in a warning issued
  at import with `stacklevel=2`. These are fixed (`ea6ab98`). Still unlogged: the storage is a copy
  taken when the module runs, so a `getattr`, `iter` or `reversed` patched later is not what such a
  read returns; the trampoline's frame still shows in a frame count (`inspect.stack()`,
  `sys._getframe(n)`) and in tracebacks; the dict methods the mapping does not override (`update`,
  `setdefault`, `pop`, `==`) act on its own storage, where in a real module they act on the
  builtins; and `pkg_resources`, which picks a provider by the type of a module's loader, finds none
  for a partial module's, so `resource_exists`, `resource_isdir` and `resource_listdir` fail on it.

The audited harness has these holes. The silent errors reported above are what they cost on the
audit's sample. The fixes sketched in `redteam/README.md` cost coverage, and only a new audit can
measure how much.

A review of how the harness runs tests, before the held-out run, found eight more, and a review of
those fixes found eight more again; later reviews looked at how it takes patches, follows what a
run moves and reads the programs a test starts. What they found is fixed since but for what this
list names ([self-audit log](#self-audit-log)). What the fixes leave open:

* **Children.** A child Python is checked against the environment it gets as far as the hooks can
  tell it. They read `os.environ`, so a change made with `os.putenv` or by C code goes unseen, and a
  program that a C extension or `ctypes` starts raises no audit event. A shell command line is read
  the way POSIX sh runs its simple commands, with a scope for a subshell but none for a function;
  the commands in a command substitution are read where they run (four levels deep), and also where
  the line was before a `cd` that may not take place (into what is not there, in a branch, a loop, a
  `case` or a function's body, after `||` or `&&`, in a pipe or run with `&`), but not those in a
  here-document, and a `case` pattern's `)` ends the command substitution it is in (`echo $(case x
  in x) cat data/notes.txt;; esac)` logs nothing); the line's other commands after such a `cd` are
  read only where it leads (silent where the `cd` does not take place). A pattern is expanded where
  its command runs, and also in `[[ ]]` and `(( ))`, where the shell expands none (false gaps); a
  `for` loop's variable takes each of its words; and what a command prints is not known, but for
  `$(pwd)`: a word made from it names no file the hooks check (`for f in $(find data); do cat "$f";
  done` and `find data | while read f; do cat "$f"; done` log nothing), unless its start names a
  directory (`cat "data/$f"`, `"$D/$f"`, `< "$PWD/data/$f"`), below which it may name any file
  (`datagap` for `data`); so may a word made from a loop's variable where the shell may take the
  loop's words otherwise than the hooks, which neither split a variable's value nor expand a brace
  (a variable, a substitution, a brace, a tilde or a pattern among them), or over more than 256
  values. A loop over words made from a variable `read` set (`for f in "data/$n"`) is not traced
  back to that directory. After a `cd` into a directory made fresh (`cd "$(mktemp -d)"`), a word
  relative to it names nothing in the repository, and a way back the hooks cannot evaluate (`cd
  "$orig"`) returns where the line was. A program it cannot name (one a command substitution or
  `read` gives) is taken for a Python, and so is every Python after an `eval` or a `source`, whose
  effect on the environment it does not follow; such a child is logged unless the environment it
  gets is known to load the hooks, so a program named so that is not a Python reads with nothing
  logged (`$(echo cat) data/notes.txt`). Programs the reader does not look into (`make`, `tox`, a
  shell script run from a file) are logged at the any tier only, whatever they start.
* **Programs.** What a program other than a Python with the hooks reads, lists or moves is taken
  from its words, as far as the hooks know the program: a word naming a file known in part, or a
  directory that holds one where the program reads below it, logs `datagap`; a program that uses
  only the name (`rm`, `touch`, `chmod`, `ln -s`) logs nothing; the values of the options the hooks
  know (`cut -d`, `awk -F`, `grep`'s pattern, a copy's destination) are not taken for files; a
  program the hooks do not know is taken to read all below each of its words and to switch the
  listing exemption off, unless all it is asked is its version (`--version`). What a program learns
  otherwise is not seen: names on its standard input (`find | xargs cat`, `cpio`, the files that a
  patch given to `patch` changes) or in a file it reads (`tar -T`, `rsync --files-from`, `patch
  -i`), its own configuration, and a file given as the value of an option whose file the hooks do
  not read (`rsync --exclude-from`, `zip -x@`; they read those of `tar -X`, `git config -f`, `xargs
  -a` and the like): a file known in part read that way logs nothing. `patch -d` and `grep -r
  --include` are taken to read all below the directory they are given, whatever the patch names or
  the pattern lets through (false gaps).
* **Follow.** A file known in part is followed by its identity in the process that moves or links
  it: a read in another process, a child Python with the hooks or the parent of one, of a name the
  first moved it to logs nothing, and nor does a read through a link to the repository's data made
  outside the repository's root (`ln -s $PWD/data /tmp/x`). A name the reconstruction wrote stays
  known in part until the process writes it anew or removes it, so one another process rewrites
  logs `datagap` where the real run cannot differ; after that, the name keeps the file the process
  left there, and another file there is taken for the one known in part, so a fresh file another
  process puts there logs `datagap` too, and so can a file whose device and inode the run reuses
  after removing one known in part in another process (all loud). A name this process wrote anew
  stays cleared while it holds the file written, so a child that copies a file known in part into
  that file, keeping its inode, is not seen; and where a write-open leaves its file as it was (an
  `opener` with a `dir_fd` elsewhere, or one that drops `O_TRUNC`), a name the run moved or linked
  a file known in part to stays cleared (silent; a name the reconstruction wrote is known in part
  again). A move or link is settled by the thread that made it, at its next audited call: one made
  in a worker thread is not followed until then (a read of its new name logs nothing), an atomic
  save onto such a name in a worker thread leaves it known in part (a false gap), and the pending
  moves and writes of threads that end are kept, so each audited call scans them (slow after
  thousands of such threads). A module loaded with `importlib.util.spec_from_file_location` under
  a name of the caller's choosing is not checked as one run as a program.
* **Patches.** A rename from a path the test patch deletes into a path it writes, a part with binary
  data, a link or a copy on a path it deletes, and a second part on a path it writes (concatenated
  diffs, `git diff -C`, a type change) fail the patch (`patchfail`) where the real checkout takes it,
  as the test patch's files replace what the candidate did there: loud, at a cost in coverage. A
  header is split at its first ` b/` and loses trailing whitespace, so a path that holds ` b/` or
  ends in a space is misread, and the reconstruction's file is not the real one, silently. A tracked
  link to a directory is copied into the whole-repository control only: elsewhere a path through
  one is missing unless the world knows something at the link's own path (`nofile`, any tier), and a
  footprint discloses nothing through it. None of the development data's 1,547 graded patches has
  such a part or header, and 1 of its 120 repositories (qibo) tracks links to directories, under
  `doc/`, which its tests do not use.
* **Supervision.** A process that leaves the run's session and drops `GHOST_HIT_LOG` from its
  environment is not stopped with the run (its records cannot reach another run's log). SIGKILL to
  a script and its task processes at once (`kill -9` to the process group) leaves their runs going,
  unsupervised, and their `TMPDIR`s in place, until the runs end or the next attempt at the task
  stops and removes them. `ghostrepo grade` and `ghostrepo footprint` stop only pytest at their
  timeout.
* **Opens relative to a directory descriptor**, and listings through one, are resolved through
  `/proc/self/fd`; where that cannot be read, a process logs `hookfail` at its first such open or
  listing. A file that `open()` opens
  through an `opener` relative to a directory descriptor is also read once as a path relative to
  the working directory, since the audit event `open()` raises before it calls the opener names no
  descriptor: that can add a record the real run would not have, and so withhold a verdict, but
  hides none.
* **Lost records.** A gap whose record could not be written and whose exception the test swallowed
  (`except BaseException`) leaves no trace, and neither does a stub module whose record could not be
  written and whose `ImportError` the test caught. A gap read from the output (`gap_out`) names no
  line to ask for, so in `ghostrepo grade` and `ask_run.py` its run stays without a verdict.

## Self-audit log

Every audit so far found something. Each finding below was reproduced. Rows marked **open** are not
fixed; the others were fixed, most with a regression test, in the commits cited (the commit messages
give the details). The checks marked *before the held-out run* precede a validation on 115 tasks from
repositories never used in development, whose protocol, task list and every change made to them since
they were committed are in [`results/heldout_protocol.md`](results/heldout_protocol.md).

| how it was found | what was wrong | fix |
|---|---|---|
| smoke run of the audit | a gap inside a list became blank lines: nba_api's teams table came out empty and a test failed with no signal (a silent false reject) | gaps in literals, calls and strings become stand-ins that raise or log (`bfd6c81`; the smoke run's other loudness holes: `9b2fded`) |
| self-audit of the harness | the project's editable install was never removed, so a reconstruction lacking a module could import it from the real checkout | scrub the install's import hooks; any touch of the real tree is logged as a leak (`ec150f2`); none occurred in the audit |
| self-audit of the harness | a patch inserted above an unwitnessed `if` paired the header's `else` with the patch's own `if` | a gap followed by a shallower clause holds a header that raises (`ec150f2`) |
| first end-to-end test of disclosure on demand | a gap after a nested block could be skipped (an `if` not taken, an empty loop), so the function fell off its end and returned `None` silently | leave the blocks with a raise at the shallowest level of the function (`df2aab0`) |
| first full audit | 30 silent false rejects in nipype: with its `__init__.py` unknown, pytest treated the package as a plain directory and every candidate failed on a relative import | log such a directory on `sys.path` as a signal (`4742d79`) |
| adversarial review by agents | fills that paired an `else` with the wrong `if`, skipped a one-line dedent, swallowed handlers with `finally: pass`, hid code in a docstring gap | rewrite the filler: inside a function every path out of the code before a gap and into the code after it passes a raise (`9abd431`) |
| adversarial review by agents | tests that mock `open()` swallowed hit-log records; child Pythons without the hooks ran unlogged; patch lines with unknown context were placed as statements | log with `os.open`/`os.write`/`os.close` captured at startup; log child Pythons that lack the hooks; unknown-context patch lines join the gap (`33677e3`) |
| static measurement on the real repositories | hidden `yield`s, decorators and rebindings change visible code without running (7.5% of the audit tasks' trajectories with a partly seen Python file) | static facts and a loader that enforces them (`7bcbcf0`) |
| audit with static facts | facts cost coverage: datalad's `COPY_BUFSIZE`, whose last binding sits in an `except` clause that never runs, was deleted on every import; a comment-only run after a gap closed a `try` and broke django-countries' `except ImportError`; traps at function-body level fired in nearly every run | facts signal hidden code in the branch where it runs; comment-only runs join the gap; an indentation profile bounds fills (`5831ed6`) |
| grading the LLM fills | fills were graded in a different dependency set than the audit; recall of the original code was unmeasured | grade in the audit's environment and check it reproduces the real verdicts; memorization test with a null (`3ebe475`) |
| writing this README | 7 instances had trajectories in two parquet shards and were analysed as two partial instances each | merge trajectories per instance across shards; summary counts change, rates move by under 0.5% (`9c5c49b`) |
| tracing why disclosure on demand, started empty, stalled at 7% coverage on one small task (typed_environment_configuration) | gaps were logged in the patched copy the tests ran in but looked up in the reconstruction, so no gap was ever asked for; a module whose import-time code was all disclosed stayed partial, so a star import's lookup of `__all__` kept signalling | map hits back to the reconstruction; disclose a file's static facts with its code (`20e929c`) |
| building the quickstart example | that mapping read base line numbers off the gap markers, which applying a patch renumbers: a run below an inserted line asked for the patched copy's line 15 instead of base line 13 | shift line numbers by the patch's hunks (`eec8040`) |
| running the quickstart as its README writes it | `ghostrepo world -o` failed when the output directory did not exist | create it (`eec8040`) |
| measuring what the static facts disclose | the facts were described as names and line numbers only | they hold no code text, but they are a median 51% of the size of the source they describe; the README now says so (`0c73e1a`) |
| rehearsing the post-audit analysis on partial results | the analysis crashed on the footprint key of the facts ablation | fixed before the full results existed (`3c6cd32`) |
| first look at partial audit results | the complete control logged every directory listing as a directory gap, because it was built without knowing which directories are complete | the analysis counts no listing in the complete control as a gap (`8881f07`); after the audit, the audit script marks the control's directories complete |
| silent errors in the whole-file baselines | `fp_base_files` and `fp_gold_files` were built without the footprint's facts about the tree, so jinja2's `PackageLoader` found no `templates` directory in diff_cover and mkdocs and nothing was logged | after the audit, the audit script gives them the footprint's tree facts (`1944dc8`); the numbers above for these two regimes use the old construction |
| the audit itself: the builder crashed on one task (EXtra-data) | with a file's indentation profile known, a one-line gap at the end of the file that sits deeper than its function's body needs more lines than it has, and the filler tried to widen it over a line past the end (`KeyError`) | at the end of a file a fill takes the lines it needs; the change alters only builds that crashed (`51caf73`). Regression test `test_a_hidden_last_line_inside_nested_blocks_builds_and_raises`. The task's re-run did not finish in time for the results above |
| reading the audit's silent errors (`scripts/dyn_silent.py`) | silent false rejects in six more tasks: pytest's probe for `__init__.py` (submitit), the filler dropping a witnessed `def` line to make room for a fill (yamlsettings), numba compiling functions that never ran as Python (vector), flake8 linting the package's own source (flake8-bugbear, logged at the any tier), a malformed path through a file that the builder made a directory (ipopo, logged at the any tier), and EZyRB's pickling tests (isolated and fixed since: the row on isolating them) | **open**, except EZyRB's; each is described under [Reward fidelity](#reward-fidelity) |
| red team after the audit (agents; every repro re-run on Python 3.13 and on the tasks' Python 3.9) | class-level hidden code changes behaviour with nothing logged (failed lookups, overrides, dunders, dataclass and Enum fields, `hasattr`, definitions that register themselves); existence and size probes of unknown paths are unlogged; paths an `ls` showed with no extension are dropped; namespace stand-ins have no `__file__`; pytest's `__init__.py` probe gets past `nsinit` | class level, with static facts: stand-ins for names only hidden lines bind, classes built from a namespace with hidden fields logged when made, hidden definitions that may register themselves logged where they would run (`79f0b4a`, `f8b61bb`, `fde333e`). The rest **open**: repros in `redteam/` (`2538d74`), prevalence in `results/redteam_classbody_prevalence.json`, fixes sketched in `redteam/README.md` |
| adversarial review of the class-level fix (agents; repros on 3.13 and 3.9) | still silent: `__subclasses__()` discovery, effects in a class body hidden whole, a registering decorator over a hidden `def` (the registry got the filler's name); stand-ins for hidden constants looked callable; mock's spec, doctest and pytest's collectors tripped on stand-ins; bases from sibling modules and `typing_extensions` counted as hooked, which cost submitit all 14 covered `trace_f0_facts` runs | the loader looks a hidden class statement's bases and metaclass up where it runs and logs effects from a body hidden whole; a base logs when asked for its subclasses; the filler takes the hidden definition's name and kind; a hidden literal gets a stand-in that is a value to such scanners (`b2abc97`, `c0d35f4`). Measured statically on the audit's `trace_f0_facts` worlds, none with covered runs now gains a signal at import (before: submitit); not re-run. The remaining holes are under [Known holes](#soundness-contract) |
| fact-checking this README against the code (agents) | it said class-level lookups and unknown top-level modules were logged at run time: both are caught only after the run, from the test output, and the audit decided the module check from the real repository's file list; `dyn_silent.py` counted the complete control's directory listings as signals | the text now says what is logged where ([Reward-fidelity audit](#5-reward-fidelity-audit), [Known holes](#soundness-contract)); `dyn_silent.py` counts the control as `analyze_dyn.py` does. **Open**: a module check without the real file list, and `grade`'s handling of a `src/` layout |
| isolating EZyRB's silent errors (its `fp_base` rebuilt, the pickling tests run with full tracebacks) | a partial module's builtins mapping held only `__import__` in its own storage, where Python 3.9 reads `getattr`, `iter` and `reversed` when a method or an iterator is reduced: code in such a module could not pickle a bound method or an iterator with the C pickler (`AttributeError: getattr`), and nothing was logged (EZyRB's 12 silent false rejects) | the mapping holds a copy of the builtins (`c21e923`). Regression test `tests/test_fix_ezyrb.py`; repro `redteam/hooks/partial_builtins_read_raw.py`. EZyRB re-run alone with the fix: in `fp_base`, `fp_gold` and `fp_both` the gold patch and the four candidates that had been falsely rejected now pass with no main-tier hit; each of these regimes still gives a verdict on 9 of the 12 candidates, now all right, and the other regimes' outcomes are unchanged. The numbers above predate the fix |
| reviewing the EZyRB fix (agents), then probing the loader the same way | copies and deep copies of a partial module's builtins mapping, and of its loader, were rebuilt without `__init__`: the mapping's deep copy wrote into the live builtins, the loader's copy recursed; on Python 3.9 the `__import__` trampoline took the importer's place in a warning issued at import with `stacklevel=2`; the regression test caught the EZyRB bug only on 3.9 | a copy of the mapping is a plain dict of the builtins, as in a real module; the loader's copies keep their state; the trampoline is filed under the import system's name, which warnings skip; the test checks the mapping's storage on any Python (`ea6ab98`). **Open**, all unlogged ([Known holes](#soundness-contract)): a builtin patched after a partial module ran, the trampoline's frame in a frame count or a traceback, the dict methods the mapping does not override, `pkg_resources` on a partial module's loader |
| review of what the build writes, before the held-out run (an agent; each finding reproduced, then made a regression test that fails on the harness before the fix) | a path known only to exist that a copied verifier, binary or install file made exist was taken for one copied whole, so a tracked file the trace never saw below it was logged only as `nofile` (any tier): a silent false reject in a repro, and 293 such directories in 151 development builds; pytest 8 asks every entry of a directory it collects whether it is a virtual environment, which below a name-only entry logged `pathgap` in every run (the only main-tier record of 157 of the smoke run's 3,808 reconstruction runs); `from_world` kept what a trace showed of its own install's metadata, from which `importlib.metadata` read the trace's version | such a path logs `pathgap` unless the missing path is there or the deepest existing path above it is a complete directory or a regular file; pytest's probe is not logged for an entry that neither leads to nor lies under a path pytest was given; `regime_ghost` makes, and marks complete, every directory the install made; `from_world` drops the trace's install metadata (`6d4dc78`). Regression tests `tests/test_f2_builder.py` |
| review of the builder fixes in the previous row, before the held-out run (an agent; each finding reproduced, then made a regression test that fails on the harness before the fix) | `from_world` dropped every line below package metadata or a version-control directory, so a program that read a vendored package's tracked `*.dist-info` file found nothing, with nothing logged (silent in 2 repros); an owner's answer to a listing named only the text files in the directory, which was then taken for whole, so a tracked file below a directory in it was logged only as `nofile` (silent in a repro of `ask_run.py`'s rounds); the test of pytest's look-aside never ran on the tasks' Python 3.9, which had no pytest | only the lines below `.git` and below the project's own `*.egg-info` (in the root or `src/`) are dropped, and, below other package metadata, a file shown in part; the answer names the directories in the listed one (`open_dirs`: made, their entries unknown); the 3.9 cases run with pytest 8 in a virtual environment made from the task Python (`0d1eacc`). Regression tests `tests/test_f2_builder_review.py` |
| review of what the grading consumers make of a run's records, before the held-out run (an agent; each finding reproduced, then made a regression test that fails on the harness before the fix) | the silent-error rates and the validated pipeline's false accepts carried intervals over verdicts, as if a task's verdicts were independent trials (out7's pooled rate: [1.16%, 1.67%]); a patch the reconstruction refused (`patchfail`) was graded by the part of it that applied; a run that touched the real checkout (`leak`) got a verdict; a run stopped at the timeout or by the storm guard was graded as a fail, and a candidate whose real run was stopped was graded; `ghostrepo grade` passed a run in which no test passed; `heldout_report.py` did not say what became of each task, and a task that left no result went unnoticed | the task-clustered bootstrap interval (out7's pooled rate: [0.43%, 2.52%] at that commit; the next row widens it); a `patchfail` run fails under the strict and validated graders; `leak` is a main-tier record; a stopped run gets no verdict and is counted apart, and a candidate whose real run was stopped is left out and counted; `ghostrepo grade` fails a run in which no test passed; the report names each task's outcome and, given the task list, the listed tasks with no result (`8c9ca07`). Regression tests `tests/test_f2_consumers.py` |
| review of the consumers fixes in the previous row, before the held-out run (an agent; each finding reproduced, then made a regression test that fails on the harness before the fix) | the bootstrap interval narrowed when an error was found (100 synthetic tasks: [0, 3.62%] with no silent error, [0, 0.02%] with one); a run stopped after every required test had an outcome (an interpreter waiting at exit for a thread a test left running) got no verdict; `ask_run.py` gave a run stopped before its tests ended a final verdict from its missing outcomes; `ghostrepo grade` passed a wrong patch whose run skipped a test and logged an any-tier record | the interval is the smallest that holds both the bootstrap interval and the exact interval with each task one trial (on out7 only bounds moved, all outward); a stopped run gives no outcome only where a required test has none; `ask_run.py` leaves such a real run's label out and such a reconstruction run unresolved, without asking; `ghostrepo grade` abstains on such a run and asks for what it lacked (`3eb2c87`). Regression tests `tests/test_f2_consumers_review.py` |
| review of how the harness runs tests, before the held-out run (an agent; each finding reproduced, then made a regression test that fails on the harness before the fix) | an interrupted `dyn_run.py` left its runs going unsupervised, and the task's next attempt read their records from the hit log all of a task's runs shared; processes that left a run's process group outlived it and logged into later runs; a footprint run stopped at the timeout lost its trace, and its regimes were built from what it opened; a child Python that inherited an environment the test had changed, or ran from a shell command line or multiprocessing's spawn, ran without the hooks and nothing was logged; real candidates' `rc` was not recorded, and a task whose real base run timed out was graded; a task process that died hung `dyn_run.py` and left no record; runs shared `/tmp`, and opens relative to a directory descriptor (`shutil.rmtree`) were resolved against the working directory; a record the hooks could not write was lost | every run has its own hit log and `TMPDIR`, and is stopped with every process of its session and every process whose environment names its log; each task runs in a process of its own that `dyn_run.py` supervises (`worker_died`), with a lock and a sweep of what earlier attempts left; a footprint run that did not finish is a degenerate footprint; candidates record `rc`, and a stopped real base or gold run makes the task invalid; the child check covers inherited environments, shell command lines and multiprocessing's spawn; opens are resolved through their directory descriptor; a spare descriptor of the log, and `gap_out`/`stub_out` read from the output. Regression tests `tests/test_f2_supervision.py`; what stays open is under [Known holes](#soundness-contract) |
| review of the supervision fixes in the previous row, before the held-out run (an agent; each finding reproduced, then made a regression test that fails on the harness before the fix) | a task process that ignored Ctrl-C outlived the helper it waited on (`git`, `uv`, which share the terminal's process group) and could record the helper's failure as the task's result, which the next `dyn_run.py` took for finished (in 4 of 10 runs of a repro); `ask_run.py` ran its tasks in a multiprocessing pool, with no lock and no sweep, that SIGTERM left running; a hangup killed the task processes and left their runs going; `ghostrepo footprint` wrote a world from a run stopped at its timeout, every file it opened whole; `heldout_report.py` left a task out of the regimes built from a degenerate footprint without counting it, and the protocol did not say so; removing a run's directory changed the permissions of a directory outside it through a link; a stub import read from the output was neither asked for nor answered; a task process killed mid-run left its run's `TMPDIR` | every stop signal ends a task process before it records anything (0 of 60 runs of the repro recorded a result), and a signal ignored at the start, as under `nohup`, stays ignored; `ask_run.py` runs its tasks as `dyn_run.py` does (`dyn_run.supervise`, `dyn_run.attempt`); `ghostrepo footprint` writes no world from a run that did not run its tests to the end or traced nothing; the protocol says so and `heldout_report.py` counts those tasks; links are removed, never followed; `stub_out` is asked for and answered as `stub` is; a run's directory names its `TMPDIR`, which the sweep removes. Regression tests `tests/test_f2_supervision.py`; what stays open is under [Known holes](#soundness-contract) |
| review of the merge of the three reviews above, before the held-out run (agents; each finding reproduced, and each one in the code made a regression test that fails on the merge) | a directory an owner's listing named (`open_dirs`) was made empty and imported as an empty namespace package, so a lookup on it (`hasattr`, its `__file__`) logged nothing (in a repro, 6 tests that pass in the real checkout failed with only `nomodule`, an any-tier record, logged); an import that failed where the reconstruction does not know what is there (below a directory known only by name or one whose entries are unknown), caught by the program, logged nothing; a listing through a descriptor (`os.fwalk`, `os.scandir(fd)`) logged nothing, and the footprint did not record it; `heldout_report.py` listed a task whose real base or gold run was stopped among those that do not reproduce, and took a task whose process died for a result and a harness error; `ask_run.py` wrote `real_stopped` in a shape of its own; a hangup test failed under `nohup`; `analyze_dyn.py` dropped a regime whose every task was left out with nothing recorded, and failed drawing a figure with no task to grade; `analyze_ask.py` dropped the tasks that died, stopped on an error or were skipped; the protocol said the any tier lists the same kinds as before | a directory whose entries are unknown is listed as a package whose `__init__.py` is unknown (`undef`, `nsinit`); an import that no finder satisfies at or below such a path logs `pathgap`; a listing through a descriptor logs `dirgap` as one by path does (`shutil.rmtree`'s own does not) and is in the footprint; the report counts stopped real runs apart and lists a task whose process died as not finished; `ask_run.py` lists labels as `dyn_run.py` does, with each rc in `real_stopped_rc`; the tests set the signal dispositions they assume; `analyze_dyn.py` records `excluded_degenerate_footprint` per regime and draws no figure with no task; `analyze_ask.py` counts the tasks it does not summarize; the protocol and this README say what the code does. On two development tasks every verdict and record is as before. Regression tests `tests/test_fix3_integration.py` |
| closing a hole the review of the merge left open, before the held-out run | a directory a verifier footprint knows only to exist (`dirs_exist`: one its run probed, or one in a directory it listed: the import system lists every package directory it imports from, so a package's subpackages the tests never imported are among them), with nothing known below it, was made empty and imported as an empty namespace package, so a lookup on it (`hasattr`, `getattr` with a default, a caught `from ... import`) and a caught import of a module below it logged nothing at the main tier; on the 17 development tasks of the smoke runs, 67 directories of 15 tasks were made so in every footprint regime built from lines, 18 of them real packages of 4 tasks (57 and 9 in `fp_base+trace_f0`; 70 and 21 in `fp_base_files` and `fp_gold_files`), and `fp_both_funcs`, a primary measure of the held-out protocol, is among those regimes | git tracks no empty directory, so the real one holds files the reconstruction knows nothing of: such a directory is unmade, as an open directory is, so a lookup on it logs `undef` or `nsinit` and a path missing or an import failing below it logs `pathgap` (`d7bfb2e`). Regression tests `tests/test_fix3_emptydirs.py` |
| review of that change, before the held-out run (agents; each finding reproduced, and each one in the code made a regression test that fails on the change) | in a footprint regime the run of the footprint's own program logged `pathgap` where the real run cannot differ: for an optional file it probed, a file it wrote or a directory it made (a build's output) below such a directory (in repros, on 3.13 and 3.9, each such run withheld its verdict); a directory with an unknown `__init__.py` on `sys.path` logged `nsinit` at the next import of anything, whether or not one searched it; the whole-file regimes took a directory whose known files are given whole for one with nothing known below it (3 directories of 2 development tasks); a patch that wrote into such a directory took it out of the unmade directories, so a missing entry or a failed import below it logged nothing again (10 probes silent in a repro); removing it or renaming another onto it succeeded where the real one, not empty, fails, and moving it moved nothing, all silently; a caught import below one named `test_*` (`pkg/test_support`), or of a package so named below one, logged nothing; the row above said only the `*_funcs` regimes were reached | the footprint records the paths its run touches that the tree lacked when it began (`known_absent`: opened, probed, listed, made, removed, moved or entered, or not found by `os.lstat` or `os.access`), and nothing at or below one is a gap, nor is a package whose `__init__.py` is among them one whose `__init__.py` is unknown; a directory on `sys.path` logs `nsinit` once an import searches it; a file given whole counts as known below its directory (not the verifier and binary files every regime is given, which would reopen the hole: of the 67 directories in each regime built from lines, 16 have one below them, and 15 of those still hide tracked files the reconstruction lacks); such a directory stays unmade when a patch writes in it; removing, replacing or moving it logs `pathgap` (`shutil.rmtree`'s own removal does not); a caught import below it logs `pathgap` though its name looks like a test's (`test_*`, `conftest`, a module `tests.py`: none of these is a test file; only a directory named `tests`, `test` or `testing` is one) unless the module is below a test directory, whose files every regime has whole (`bde926b`). **Open**: a path the footprint's run never touched below such a directory is still a gap where the real directory may lack it too (a file with a random name, a path only a candidate uses); the stand-in's lookups and link count under [Known holes](#soundness-contract). Regression tests `tests/test_fix3_emptydirs_review.py` |
| review of the harness at `d7bfb2e`, before the held-out run (an agent; each finding reproduced, then made a regression test that fails on `d7bfb2e`) | a directory that a candidate or the gold patch wrote in, and that the reconstruction did not make, made with its entries unknown, or held as a name known only to exist (a name with a dot, written empty), was dropped from the paths it does not make, so after the patch a caught import of a module the real directory holds logged only `nomodule` (any tier), and a probe of a file there nothing at the main tier (in repros on 3.13 and 3.9: `pathgap` before the patch, nothing after it); in disclosure on demand, a lookup on a namespace stand-in (`undef DIR/__init__.py.NAME`) asked only for that file, which a namespace package does not have, so each round of `ask_run.py` built the same stand-in until the rounds stopped with nothing new disclosed and the verdict withheld, and a directory an owner had listed stayed open, so unmade, though known whole | the directory stays unmade (a name with a dot becomes so): a path missing or an import failing below it logs `pathgap` after the patch as before it, but not a path the patch deletes or renames away, which the patched repository lacks too (`.ghost_removed`; before, one below such a directory that the patch did not also write in logged `pathgap`); the lookup also asks whether the package has an `__init__.py` (`("init", dir)`), and an answer that it has none, or a listing without one, makes the directory `absent`; a listed directory is no longer open. A graded patch writes in such a directory in 14 of the smoke run's 1,547 trace and stitch runs and 8 of its 1,989 footprint-regime runs, and in 40 of out7's 9,282 and 135 of its 11,934 (a static count); all but 123 of out7's (and the same 9 of the smoke run's) logged another main-tier record then, and the 8 tasks of those 123, re-run on `d7bfb2e` and with the fix, gave the same verdict and records in all 1,904 of their regime runs: the 123 kept their verdicts, each correct (`3c07292`). Regression tests `tests/test_fix3_patchdirs.py` |
| check of the fix in the previous row, before the held-out run (an agent; each finding reproduced; the fixes made regression tests that fail on `3c07292`) | an owner's answer that a directory has no `__init__.py` held for the build only: a patch that put a module there listed it again, so in `ask_run.py`, which grades each candidate in a patched copy, the rounds still stopped with nothing new disclosed; a directory the reconstruction did not make that a patch filled with data files only imported as an empty namespace package, on which a lookup logged nothing; a directory known whole that a patch wrote in lost that knowledge but stayed unmade, so a file missing there became a gap; a directory a patch emptied stayed in the reconstruction, though `git apply` removes it, so it existed where the real one did not and imported as an empty namespace package, with nothing logged (8 of out7's 1,326 graded patches empty one, all candidates of one task); and a binary part did not delete or create its file: 16 of out7's graded patches, in 8 tasks, create 34 binary files, and 1 of the smoke run's 221 creates one, all with no binary data, which GNU `patch` creates empty in the real checkout, so an existence check disagreed with nothing logged | the directories known to have no `__init__.py` are kept with the reconstruction (`.ghost_noinit`) and a patch honours them; a directory a patch writes in whose entries are unknown is listed whatever it puts there; one known whole stays whole; a directory a patch empties is removed, gone if known whole and otherwise unmade; a binary part deletes and creates its file, whose bytes stay unknown (`datagap` on a read) (`378eb30`; both rules revised in the next row). Regression tests `tests/test_fix3_patchdirs_r.py` |
| check of `378eb30` and of its merge with `bde926b` (`cff14aa`), before the held-out run (two agents; each finding reproduced against a checkout patched as `dyn_run.py` patches it; the fixes made regression tests that fail on `50973d9`) | a directory a patch emptied was taken for gone if known whole, but bytecode the install compiled there (a `setup.py` that imports its own package, as 8 of out7's 102 valid tasks have) keeps the real one, so an import of it failed with nothing logged; only the deepest emptied directory was removed, so one above it that the patch also emptied stayed, as did one whose only other entry was a name known only to exist below which the patch deleted too, each importing as an empty namespace package with nothing logged; the directory above a removed one stayed whole, so listing it left the removed one out with nothing logged; a name known only to exist (written empty) below which a patch deleted a path stayed a file; a path the verifier footprint's run found missing (`known_absent`) vouched for the directories above it, so a write below one that a patch had emptied failed with nothing logged where the real one succeeded, and the footprint did not record the tracked directories above what its run wrote, so a regime built from it could lack them; a binary part with no data made a file of unknown bytes where GNU `patch`, which takes such a patch once `git apply` refuses it, creates a new one empty (each read logged a false `datagap`), moves a renamed one with its bytes (made empty here, so its size differed with nothing logged) and leaves a changed one as it is; a part with binary data was not decoded, and a copy part was taken for a rename, its source deleted; a rename that changes nothing was rewritten as text (a CR lost) without what the reconstruction knew of a partial module, which was then taken for whole, and an edit dropped the CRs of the lines it did not touch; A2 and Known holes said existence probes and listings of a missing path are not logged, where they log `nofile` (any tier), or `pathgap` at or below a path known to exist. On the development data, 8 of out7's 1,326 graded patches (candidates of one task whose `setup.py` does not import its package) and none of the smoke run's 221 empty a directory, and the binary parts of graded patches are all new files with no data (34 files in 16 of out7's patches, 1 in the smoke run's) | each directory above a path a patch deletes or renames away that holds nothing here (bytecode caches aside), and a name known only to exist that the patch shows to be a directory, is removed and unmade, known whole or not (`pathgap`), and the directory above it is no longer whole (`dirgap`); a known-absent path vouches for itself only: making, writing or entering a path there logs `pathgap` for the directory above it where the reconstruction lacks it and the real one may have it (revised in the next row); the footprint records every tracked directory above what its run touched (`dirs_exist`); a binary part with no data is taken as GNU `patch` takes it (a new file made empty and known whole, a renamed one moved with its bytes, a changed one left as it is); binary data and copy parts are not applied (`patchfail`); a rename that changes nothing moves the bytes and what is known of the file, and an edit keeps the bytes of the lines it does not touch; A2 and Known holes say what is logged (`ceaced3`). Regression tests `tests/test_fix4_prefreeze.py` |
| check of `ceaced3`, before the held-out run (two agents; each finding reproduced against a checkout patched as `dyn_run.py` patches it, on 3.13 and 3.9; the fixes made regression tests that fail on `9aedfb8`) | a package whose `__init__.py` the trace never saw, holding only a subpackage a patch emptied, was removed with it and lost its unknown `__init__.py`, so when the test patch made it again it imported as an empty namespace package and a lookup on it logged nothing (new in `ceaced3`; a directory whose one known file the patch deleted did the same before it); a directory that a candidate and the test patch both emptied stayed, empty, as the candidate's deletion of the test-patch path was skipped; a part whose header git quoted (a path with a byte outside ASCII) was merged into the part before it, which it then deleted or created; a copy part followed by a change of its source (`git diff -C -C`) was overwritten by that change, so the copy was neither made nor refused; a rename between a path the test patch writes and one it does not was skipped whole; a patch saved with CRLF line ends, which GNU `patch` applies without the carriage returns, kept them; a symbolic link part was written through the link; every file a patch edited ended with a newline; no mode was set, so an `os.access` check of a script a patch made executable disagreed with nothing logged, and a part that changed only the mode dropped what was known of the file; a rename with hunks of an `__init__.py` known only to exist lost its partial-module entry; a dangling link a patch deleted stayed; a binary rename onto a file already there failed the patch, which GNU `patch` takes; a verifier footprint did not disclose a tracked path its run entered, changed, moved or removed without opening or probing it, nor a tracked file a successful `os.lstat` or `os.access` found (`os.path.lexists`, `glob` of a literal path), so in its own regime such a use or probe failed with nothing logged; with `ceaced3`'s known-absent rule, a use two levels below a directory the footprint's own run found missing logged `pathgap` in that footprint's regime, where the real run cannot differ; the README said the control logs only listings, that a probe of a missing `.py` file is not logged, and that the known-absent rule covers making, writing or entering, and the protocol that fewer runs withhold a verdict where the real run cannot differ. On the development data, none of out7's 1,326 or the smoke run's 221 graded patches has a quoted or carriage-return header, a copy, a link, a submodule or a rename, or deletes or renames a path the test patch touches; 27 of out7's and 8 of the smoke run's leave a file without a final newline (39 and 17 files), with no silent error among the regime runs recorded for them; 3 of out7's create an executable file (agents' scripts that no test runs); the 14 footprints of the smoke run were the same at `ceaced3` as at `50973d9` | a directory a patch empties keeps an unknown `__init__.py` (`nsinit`, `undef`) if it is made again, unless the reconstruction knew it whole or knew it had none; a candidate's part on a path the test patch deletes is applied; a quoted or carriage-return header, a second part from the same old path, a rename between a test-patch path and another, and a link or submodule part fail the patch (`patchfail`); a file ends as the patch ends it and takes the mode the patch gives it, keeping its execute bit on a rename; a mode-only part keeps what is known of the file; a rename with hunks moves the partial-module entry; a deleted link is removed wherever it points; a binary rename moves over a file already there; the footprint discloses the tracked paths its run used and those a successful `os.lstat` or `os.access` found, and records as known absent the topmost path with nothing of the repository at or below it; the README says what the control logs (the control's `pathgap` for an emptied directory is kept: it lacks the install's bytecode too), what a probe of a missing `.py` file logs, and that any use of a path below a known-absent one asks for the nearest path above that is known to exist and not made, or known only by name (`46dd605`). Regression tests `tests/test_fix5_prefreeze.py` |
| check of `46dd605`, before the held-out run (four agents: two looked, two checked what they found; each finding reproduced against a checkout patched as `dyn_run.py` patches it and through a pipeline that mirrors `dyn_run.py`, on 3.13 and 3.9; the fixes made regression tests that fail on `46160bc`) | a file a verifier footprint's run used without opening it (moved, linked, changed its mode) or that a successful `os.lstat` or `os.access` found, which `46dd605` disclosed as known to exist, was an empty, non-executable stand-in, so reading it after a rename, running it after a `chmod`, `os.access(X_OK)` and `lstat`'s size and mode answered otherwise than the real checkout with nothing logged, where `9aedfb8` logged `pathgap` (the same held before for a file a probe or a listing disclosed); a file it opened was rebuilt from its lines, without carriage returns and with a final newline (11 of the 52 non-Python files of the development footprints lack one, in 6 of 119 tasks, all read by parsers that ignore it); a file known in part stayed so only under its own name, so reading it after a rename, replace or link, running it after a `chmod`, or giving it to `sh` or `cat` logged nothing; `ghostrepo footprint` took what the tests made (an `os.replace` destination, a `sqlite3` database) for files of the repository, and read every file after the run; listing a directory the run made at or below a path the footprint's run found missing logged `dirgap`, where the real run cannot differ; a directory known whole whose child directory a patch emptied lost that knowledge before it was itself emptied and, made again, was a package whose `__init__.py` is unknown (new in `46dd605`); a tracked link to a directory was in no regime, the control included; a rename from a path the test patch deletes into one it writes, a binary, link or copy part on a deleted test-patch path, and a second part on one test-patch path fail the patch where the real checkout takes it (new in `46dd605`, loud); a header path holding ` b/` or ending in a space is misread (silent, before `46dd605` too). On the development data none of the 1,547 graded patches has such a part or header, no footprint holds a file that only a use or an `lstat` disclosed, and 1 of the 120 repositories tracks links to directories, which its tests do not use | a footprint holds whole every text file its run opened, probed or used otherwise, and its regimes copy them from the checkout, bytes and mode as they are (`dyn_run.footprint_whole`); what is known in part stays so under a name the run moves or links it to, and running it or naming it to a program other than a Python with the hooks logs `datagap`; `ghostrepo footprint` takes the repository for the tree before the run; a listing at or below a known-absent path is no gap (both revised in the next rows); whether an emptied directory was whole is what was known before the pass; the control has tracked links to directories; the rest is under [Known holes](#soundness-contract) (`b3a7b85`). Regression tests `tests/test_fix6_prefreeze.py` |
| check of `b3a7b85`, before the held-out run (four agents: two looked, two checked what they found; each finding reproduced on a checkout and on a regime built as `dyn_run.py` builds one, on 3.13 and 3.9; the fixes made regression tests that fail on `b3a7b85`) | a listing at or below a path the footprint's run found missing logged nothing even after the run had moved or copied there a directory of the repository not known whole (`os.rename`, `shutil.move`, `cp -r`, a shell loop), where it differs from the real one; a file known in part was followed by name, in the process that moved it: moved out of the repository, or read through a renamed directory, it logged nothing, and a rename or link that failed, or a name the run wrote anew, still counted as the file (false gaps); a module with unknown top-level code run as a program (`python f.py`, a Python shebang) or imported under a name it was renamed to ran with its gaps unlogged; programs that use only a name (`rm`, `touch`, `chmod`, `ls`) logged `datagap` (false gaps), while a file read without its name as a word (`.` and `source`, an input redirect, a shell's `-c` arguments, `env -C`, `make`'s makefile, a directory holding one given to `grep -r` or `cp -r`) logged nothing; every rename scanned every file known in part; `ghostrepo build` rebuilt from lines the files a footprint holds whole (without carriage returns, with a final newline) and wrote every file without its execute bit, `ghostrepo footprint` held the text of the whole tree in memory through the run and dropped links, and `ghostrepo grade` read the patch with universal newlines; in `dyn_run.py`'s footprint regimes a module held as a stub or in part had no execute bit | the exemption ends for the rest of the run once a process of the run moves a directory of the repository not known whole or starts a program other than a Python with the hooks (narrowed in the next row); a file known in part is followed by its device and inode, wherever it goes, and only while it is what is there; a partial module run as a program or renamed logs `datagap`; programs that use only a name log nothing, and the reads above are logged; a rename looks only at names it could concern (`02adb88`); `ghostrepo build` writes a file's bytes and execute bit where the world carries them (`raw`, `executable`, which `ghostrepo footprint` and `ghostrepo disclose` add), the footprint copies what its run reads to disk before a patch can change it and reads a link as what it points to, `ghostrepo grade` reads the patch as `git apply` does, and the footprint regimes have the checkout's execute bits (`8f9b81f`); the follow stays per process ([Known holes](#soundness-contract)). Regression tests `tests/test_fix7_hooks.py`, `tests/test_fix7_cli.py` |
| check of `02adb88`, before the held-out run (six agents: three looked, one area each, three checked what they found; each finding reproduced on `b3a7b85` and `02adb88`, on 3.13 and 3.9; the fixes made regression tests that fail on `02adb88`) | the exemption ended at any program a test started (`uname` from `platform.platform()`, `git --version`, `cat`, `fc-list` from matplotlib's font cache) and at the rename of a directory the run made (`mkdtemp` and a rename into place, as pytest's cache does), so listings below a path the footprint's run found missing logged `dirgap` where the real run cannot differ; and, as before `02adb88`, a complete directory renamed there, one renamed through a link, a directory copied into a test directory there, a shell loop or `xargs` over the names a listing gave, and a copy in a command substitution logged nothing; `ln -s` was taken for a program that uses only the name, so a file known in part read through the link by `cp -rL`, `tar -h`, `zip -r` or a pattern logged nothing; the follow took the identity a name had when a link or rename onto it failed (`EEXIST`, `ENOTEMPTY`), so reading it logged nothing, lost a name another process copied back or rewrote, gave false gaps where the inode of a removed file was reused, missed moves that raced with another thread's rename, and checked programs' words against every directory up to `/` (false gaps); option values (`cut -d /`, `tr / .`, `awk -F /`), a copy's destination, `git init .` and `make -C .` were taken for directories read (false gaps); `env -C "$(pwd)"`, `git check-ignore -v` and `chmod --reference` logged nothing where they read a file known in part | only a program that may put there what it was not named ends the exemption (`mv` of a directory not known whole, `xargs`, `cpio`, a shell script run from a file, a program the hooks do not know); what a program lists or copies is checked as it is given it, and a directory moved by what is known below it, through links; the shell reader reads command substitutions and backticks, expands patterns (in the footprint's run too), follows `for` loops, `cd` and `$PWD`, and reads `find`'s `-maxdepth`; links made by `ln -s` or `os.symlink` to such a file are followed; a move is settled once its call returns, by the file's identity at its new name; a name the reconstruction wrote stays known in part until this process writes it anew or removes it, and a removed one is cleared; programs are checked against the directories at or below the repository; the options above are parsed (`0e8d716`). Regression tests `tests/test_fix8_hooks.py` |
| check of `0e8d716`, before the held-out run (four agents: two looked, one area each, two checked what they found; each finding reproduced on `02adb88` and `0e8d716`, on 3.13 and 3.9; the fixes made regression tests that fail on `0e8d716`) | a name the run wrote anew or removed stayed cleared after another process put the file known in part back there (a rename or a link), so reading it logged nothing, and a write that went elsewhere (an `opener` with a `dir_fd`) cleared the name; `os.makedirs(exist_ok=True)` of a directory the checkout has counted as one the run made, so moved below a path the footprint's run found missing its listing logged nothing; a program given the directory above the root, or above where the run moved or linked such a file, read it with nothing logged (`grep -r ..`, `tar -C`, `cp -rL`), and so did a word unknown only because of a variable that `read` set or a loop over a command's output gave (`cat "data/$f"`), a loop variable as the program or in a redirect, a command substitution after the line's `cd`, after an assignment or in a loop body, a subshell's `cd`, which leaked into the rest of the line, files named by option values (`tar -X`, `du -X`, `git grep -f`, `git config -f`, `git am`, `git tag -F`, `xargs -a`) and directories given to `patch -d` or a compiler's `-I`; `cd` or `env -C` into a directory made fresh (`$(mktemp -d)`) kept the previous directory, `git status` and `git diff` where no repository is were taken to read the whole tree and `rg --version` to read `.`, a version probe of a program the hooks do not know and `find -exec rm` ended the listing exemption, and `nice rm -f *.tmp` listed its pattern (false gaps); a test's spy on `os.scandir` saw the hooks' own listings, and a line naming thousands of files cost about 50 µs a name | a cleared name keeps the file it held, and another file there is known in part again; a write clears a name once its file is seen changed; a directory counts as made only where the reconstruction cannot lack it (outside the root, in one the run made, at or below a path found missing, in one known whole or complete, or made by `mkdtemp`); a program known to read all below a directory reads above the root too; the shell reader reads a substitution where it runs, gives a subshell its own scope, takes a word unknown only for such a variable to name any file below its literal directory, follows a loop variable as the program and in a redirect, takes `cd` into a fresh directory, `cd ~` and `cd -` for what they are, and reads the files those options name; `git` where no repository is reads nothing (`git diff` of two paths reads both); `rg --version`, a lone version probe and `find -exec rm` read and end nothing; the hooks list with their own `os.scandir` and skip a plain file among a program's listed words (`636c8d6`). The check of `636c8d6` (next row) found that some of these went too far | Regression tests `tests/test_fix9_hooks.py` |
| check of `636c8d6`, before the held-out run (four agents: two looked, one area each, two checked what they found; each finding reproduced on `0e8d716` and `636c8d6`, on 3.13 and 3.9; the fixes made regression tests that fail on `636c8d6`) | where a directory is known to exist with nothing in it known (every footprint's regime), a write of a file known in part was undone before it took place, because the frame the open hook asks for raises an audit event of its own, so a test that writes a file and reads it back logged `datagap`; a file known in part removed and made again without truncating it (append, `Path.touch`, `logging.FileHandler`) was taken for the original; `find -exec rm` read all below its start points, also above the root, and a loop over literal words, a wrapped `nice rm` or `command echo`, or a Python read all below a loop word's literal directory (false gaps); after `cd "$(mktemp -d)"`, a way back the hooks could not evaluate (`cd "$orig"`, `cd -` after `.`, `cd ~-`) left the directory unknown, `cd -` after a `cd` not known went to the inherited `OLDPWD`, a substitution after a `cd` that may not take place was read only where it leads, `git status` after a repository made earlier in the line (a Python's `git init`, `cp -r` of a `.git`) was taken to find none, and a `case` pattern's `)` in a subshell ended the subshell, so what followed logged nothing; and, silent before `636c8d6` too, `tar -t` or `-x` with `-X` of a file known in part, a word whose directory is a variable (`"$D/$f"`, `"$PWD/data/$f"`) or that is a redirection's file (`< "data/$f"`), and a helper named `mkdtemp` in a module named `tempfile.py`. The checkers found that the fix first proposed for the loops, which this fix first followed, would have logged nothing for `for f in $FILES` and bash's `for f in {a,b}`: the hooks neither split a variable's value nor expand a brace | an event the open hook raises itself settles nothing; a file made where nothing was is the process's own; `find -exec` of a program that takes only names reads nothing; the literal-directory read holds for a loop only where the shell may take its words otherwise than the hooks (a variable, a substitution, a brace, a tilde or a pattern among them) or over more than 256 values, not behind a wrapper of a program that takes only names nor for a Python, and takes a known variable or `$PWD` as the directory, and a redirection's file; `$(pwd)` has the value `cd` keeps where the shell's directory is known, a way back the hooks cannot evaluate returns where the line was, and a `cd` not known sets `OLDPWD`; a substitution after a `cd` that may not take place is also read where the line was; `git` takes no repository to be there only when nothing ran before it in the line; a `case`'s patterns are neither commands nor expanded; `tar -t`, `-x` and `-d` read `-X`, and `tar -C` of an absolute directory is followed; the `mkdtemp` check compares the function's code (`924183a`). **Open**, false gaps unless marked: the exemption still ends at `perl -e`, `make`, `sed`, `awk`, a program the hooks do not know and the rename of a directory known in part; a fresh file another process puts at a name this process wrote or removed; `patch -d` and `grep -r --include` read all below the directory; an atomic save in a worker thread, a child's fresh write over a name renamed aside, and patterns in `[[ ]]` and `(( ))`; silent: the line's plain commands after a `cd` that may not take place, a loop over words made from a variable `read` set, a program a substitution or `read` names that is not a Python, the files plain `patch` changes, a write-open that leaves its file as it was on a name the run moved or linked a file known in part to, a move or link made in a worker thread until that thread's next call, and substitutions in a here-document or after a `case` pattern in a substitution; slow: the pending moves and writes of threads that end ([Known holes](#soundness-contract)). Regression tests `tests/test_fix10_hooks.py` |

## Reproduce

Paths to the data and repositories are set with `GHOST_DATA` (the trajectory parquet files and
`swe_bench_extra.parquet`; default `data/nebius`) and `GHOST_REPOS` (bare clones; default
`data/repos`); see `scripts/common.py`. The audit's working directories (`GHOST_WORK`,
`GHOST_ASK_WORK`) default to the system's temporary directory. Every task's environment is built by
[uv](https://docs.astral.sh/uv/) (`GHOST_UV`, a path or a command, by default the `uv` on `PATH`)
with the interpreter `GHOST_PY` names: a path, used as given, or a version request that uv resolves
among the Python builds it manages (`--managed-python`), downloading one if none is installed. The
default, `cpython@3.9.25`, is the interpreter the audit ran, uv's build of CPython 3.9.25; a bare
`3.9` would take whichever 3.9 uv already has. A `python3.9` that happens to be on `PATH` is never
used, whatever uv's own settings prefer (`UV_MANAGED_PYTHON`, `UV_NO_MANAGED_PYTHON`,
`UV_PYTHON_PREFERENCE`, or `python-preference` in a uv configuration file): another build of 3.9 is
another interpreter. `dyn_run.py` prints the interpreter before its first task and records its
version in each task's result (`python`); `analyze_dyn.py`, `compare_runs.py` and
`heldout_report.py` count the interpreters a run's tasks recorded and warn when there is more than
one. The tests run the hooks on the Python that runs them and on a CPython 3.9 (`GHOST_PY39`, else
the one `uv python find 3.9` finds, else `python3.9` on `PATH`); without one, the 3.9 cases are
skipped with the reason. The 3.9 cases run in a virtual environment made from it with pytest >= 8
installed from uv's cache (`--offline`), as a task environment has pytest; where uv cannot make one,
the cases that need pytest on 3.9 are skipped with the reason. The published numbers come from the
audit run before `1944dc8`; at HEAD,
`dyn_run.py` gives the whole-file baselines and the control the footprint's tree facts, so those rows
will differ. It also
leaves out a candidate the real checkout cannot take (6 of the 1,224 drawn, in 2 tasks: patches that
add `.egg-info` files the install had already written), whose real verdict came from the part of it
that applied; every reconstruction now refuses them too, as it holds those files. A reconstruction
that cannot take a patch logs `patchfail`: 13 runs of the audit graded a patch applied in part
(`dyn_run.py` recorded `applied` false, and nothing read it). It also refuses a patch that creates a
file a trace showed with its text, which may be one an agent made and the real checkout lacks:
rebuilt from the development tasks, it refuses 6 more runs, each over a file an agent made, and 5
of them had logged a main-tier signal anyway, so one verdict (a right one) is lost. The analysis
now rejects a patch that logged `patchfail` under the strict and validated graders; the audit's
results predate the record, so a re-analysis grades the audit's 13 runs by the part that applied.
The analysis gives no verdict on a run stopped by the timeout or the storm guard before every
required test had an outcome, and counts it apart. In the audit 10 runs were stopped, all at the
timeout, none with a test outcome, and all of one influx-prompt candidate that the trajectory
dataset records as failing: 7 had logged a main-tier record, and the other 3 (in `control_full`,
`fp_base_files` and `fp_gold_files`) were rejects that the analysis had counted as right verdicts.
That candidate's run in the real checkout also lasted 120 seconds, as long as the timeout, and gave
no test outcome; the audit did not record the rc of a candidate's real run (none of the 1,224
records holds one), so the analysis still grades the candidate as failing. `dyn_extract.py` keeps a
task's trajectories in the dataset's order from `148c096` on; before, it kept the order its queries
and worker processes happened to give, and `dyn_run.py` draws a task's trace sources by their
position and its candidates after them, so an extraction now of the audit's tasks can draw other
sources and candidates in some tasks than the audit did (each task's trajectories are the same; on
the 17 tasks of the smoke run, the order differs in 1).

```
pip install duckdb numpy scipy matplotlib pytest      # plus uv, which builds each task's environment,
                                                      # and GNU patch, for patches git apply refuses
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
python scripts/dyn_extract.py eligible.json TASKS/ 120   # 119 of the 120 in results/audit_tasks.json (a tie: pydantic-4012 instead of 4225)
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

# held-out validation (results/heldout_protocol.md; the frozen harness: results/heldout_freeze.txt)
python scripts/dyn_extract.py eligible.json TASKS_HELDOUT/ --ids results/heldout_tasks.json
python scripts/dyn_run.py TASKS_HELDOUT/ OUT_HELDOUT/ --workers 4 --timeout-scale 2
python scripts/heldout_report.py OUT_HELDOUT/ --tasks results/heldout_tasks.json

# LLM completion
python scripts/llmfill_prepare.py TASKS/ - PKG/ --from-tasks --only ID ...   # the 36 ids in results/llmfill_memorization.json
# an agent fills each PKG/<task>/world (instructions: scripts/llmfill_agent_workflow.js, a Claude Code workflow)
python scripts/audit_fill_agents.py --pkg-root PKG/ TRANSCRIPTS/   # did any agent read outside its package?
python scripts/llmfill_grade.py TASKS/ OUT/ PKG/ FILL_OUT/
python scripts/llmfill_grade.py TASKS/ - PKG/ MEMO/ --memo-only
python scripts/llmfill_memo_summary.py MEMO/ PKG/ --out results/llmfill_memorization.json
python scripts/llmfill_sitepkg_check.py results/llmfill_memorization.json MEMO/ PKG/
python scripts/llmfill_fixrecall.py TASKS/ results/llmfill_fixrecall.json PKG/
python scripts/llmfill_fidelity.py OUT/ results/llmfill_memorization.json results/llmfill_fidelity.json FILL_OUT/
python scripts/figures_memo.py results/llmfill_memorization.json results/figures/llm_fill_recall.png
```

`python -m ghostrepo --help` lists the command-line tool: `world` (trajectories to a witnessed world),
`build` (a world to a loud reconstruction), `footprint` (what a real checkout's tests execute),
`grade` (pass, fail or abstain on a patch in a reconstruction, with what an abstention needs; a
run stopped at the timeout gets no verdict, and so does a run in which no test failed that skipped a
test and logged an any-tier record, such as a module the reconstruction lacks; a pass needs a test
that passed and none that failed) and `disclose` (the owner's answer to those needs, from the real
checkout).

## Limitations

* Python repositories and SWE-agent traces only; the parser is specific to SWE-agent's tools.
* One task per repository in the dynamic audit; candidates come from the same agent family.
* A1 and A2 are assumptions, and they leak more than their wording suggests. Hidden import-time side
  effects, hidden class-level code, files nobody mentioned and existence probes can change a verdict
  without a signal ([Known holes](#soundness-contract), [`redteam/`](redteam/README.md)).
* Beyond the assumptions, the builder gave up a witnessed definition to make room for a fill
  (yamlsettings) and turned a file into a directory (ipopo), tools that read code instead of running
  it saw the filler (vector, flake8-bugbear), the whole-file baselines were built without tree
  facts (diff_cover, mkdocs), and the loader's builtins mapping hid `getattr` from the C pickler
  (EZyRB). These caused 88 of the 118 silent errors; 30 (submitit) come from an unlogged
  existence probe (A2).
* The audit's check for a missing module of the repository used the real repository's file list
  ([Reward-fidelity audit](#5-reward-fidelity-audit)); a grader that lacks it would have made
  30 more silent errors here.
* The self-audit log shows that every round of auditing so far has found something. The red team
  attacked two surfaces, class bodies and the file system (the import system only through
  file-system probes). Introspection of hidden text, control flow around gaps, patch application and
  process boundaries were not attacked, and the audit itself found silent errors in the first
  (flake8 and numba reading the filler). Nor were the harness's own hooks, which the interpreter
  sees too: the audit found a silent bug there as well (EZyRB's builtins), and a review of its fix
  found more, some still open ([Known holes](#soundness-contract)).
* The LLM fills come from one model family, and the memorization test uses string literals as the
  probe. The link between recall and grading errors is a correlation across 23 repositories: it
  does not show that recall causes the accuracy (repositories a model knows well may also be easier
  to complete).
* Disclosure on demand (`ghostrepo/ask.py`) is shown end to end on the quickstart; its coverage and
  cost on the audit's tasks are not reported here.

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
