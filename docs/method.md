# Data and method

Part of [Ghost repos](../README.md).

## Data

* Trajectories: `nebius/SWE-agent-trajectories` (SWE-agent runs with outcomes), on SWE-bench-extra tasks
  (gold patch, test patch, `FAIL_TO_PASS`, `PASS_TO_PASS`). Static study: 1,382 instances selected
  (782 with both resolved and unresolved trajectories, plus 600 sampled from the rest); 1,372 of them,
  from 714 repositories, were fetched at their base commits (10 fetches failed), and all 43,920 of
  their trajectories were parsed.
* Reward-fidelity audit: one task per repository, 120 tasks (`results/audit_tasks.json`, chosen by
  `scripts/dyn_eligible.py` and `scripts/dyn_extract.py`): among tasks with at least two distinct
  passing and two distinct failing patches, a creation date of 2019 or later (older dependency stacks
  rarely install) and at most 400 `PASS_TO_PASS` tests, ranked by the number of distinct passing and
  failing patches, counting up to six of each, then by a creation date of 2020 or later, then by
  fewer `PASS_TO_PASS` tests, taking the first task of each repository until there are 120 (`choose`
  in `scripts/dyn_extract.py`; each of the 120 has at least six of each; under the same rule, 46 of
  the first held-out set's 115 do); 102 of them were graded (see
  [Reward fidelity](dev-audit.md#reward-fidelity)).
* Held-out validation: 115 tasks from 115 repositories that are not among the audit's
  (`results/heldout_tasks.json`, chosen by the audit's rule;
  [protocol](../results/heldout_protocol.md)), run on the harness frozen at `77d100a` ([the
  run](../results/heldout_run.txt)), which then ran the 120 development tasks too ([the
  run](../results/devfrozen_run.txt)). A second set of 32 tasks from 32 repositories none of whose
  tasks the development, the first held-out run or the fixes after it had built, run or graded
  (`results/heldout2_tasks.json`; [protocol](../results/heldout2_protocol.md); the [freeze
  record](../results/heldout2_freeze.txt) lists the earlier uses of their trajectories and clones)
  ran on the fixed harness, frozen again at `23638ed` ([the run](../results/heldout2_run.txt)): on
  the 29 tasks graded it made no silent error in the 1,112 verdicts of its 16 reconstruction regimes
  or the 186 of the control, but 28 tasks given a verdict are too few to show that it errs on fewer
  tasks than the frozen harness did, and the two sets differ
  ([results](../results/heldout_causes.md#the-fixed-harness-on-the-second-held-out-set)). An
  [addendum](../results/heldout_addendum.md) lists earlier uses of the first two sets' repositories
  that their freeze records ([first](../results/heldout_freeze.txt),
  [second](../results/heldout2_freeze.txt)) missed; none of them built, ran or graded a task. A
  third held-out set, one task from each of 145 repositories none of whose tasks the study had
  built, run or graded, was pre-registered before any of its tasks ran
  ([protocol](../results/heldout3_protocol.md), [freeze record](../results/heldout3_freeze.txt)) and
  ran on the same frozen harness, `23638ed` ([the run](../results/heldout3_run.txt)): on the 123
  tasks graded it made no silent error in the 3,479 verdicts of its 16 reconstruction regimes or the
  643 of the control, and out of sample the reconstructions quietly rejected the gold patch in none
  of the 118 tasks with a gold verdict, which excludes the first set's 7 of 98 by the rule the
  protocol fixed in advance ([results](../results/heldout3_summary.md)).

## Method

Where the harness has changed since it was frozen for the held-out run (`77d100a`), the text names
the commit that changed it, one of `858f98e` to `9acceae`. The audit and the runs on the frozen
harness predate those changes, and their numbers are those of the harness that made them; runs
after the fixes are reported apart.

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
  a gap has, the filler widens the gap: back over the lines of the function the gap ends, where the
  next witnessed line lies outside that function, else over the witnessed lines after it, which join
  the gap (inside a function they then raise). A def or class line given up this way is put back
  where the file can keep it, else a use of its name logs: its name is bound to a stand-in that logs
  when used, or, at module level where nothing else in the module could answer a lookup of it, the
  partial module logs the failed lookup. In the audit's harness such a definition disappeared (see
  yamlsettings under [Reward fidelity](dev-audit.md#reward-fidelity));
* inside a function, an unwitnessed run of lines (a *gap*) becomes `raise __GhostGap__(n)` at the
  indentation the code needs, and the fill is sound by construction: every path out of the code before
  the gap and every way into the code after it passes a raise, and an open `try` gets a `finally` that
  logs every exit (the gap may hold its handlers);
* inside a list, call or string, the gap becomes a stand-in element that keeps the statement parseable
  and raises when evaluated in a function, or logs a *data gap* when evaluated at import;
* a Python module known to exist but never shown is a stub that raises on import. A known
  `__init__.py` is an *init stub*: the package imports, with no names of its own, and running the
  file logs `stub`, wherever and under whatever name it runs, since what the real file runs (imports
  in an order of its own, registrations, configuration) is unknown; a lookup of a name it lacks logs
  `undef`, and a patch that edits it leaves it a stub (since `858f98e`; before, it was written empty
  and its import logged nothing: cause B in [heldout_causes.md](../results/heldout_causes.md)). A stub
  or an init stub does not have the real file's size (28 and 30 bytes), and a probe of the size alone
  logs nothing. A Python file known to be empty (its length known to be 0) is written empty;
  a known data file is empty and reading it is logged; a known path without an extension is not
  created, see [Known holes](soundness.md#known-holes);
* a package directory whose `__init__.py` was never seen is a namespace package (a *stand-in*) whose
  missing names are logged (`undef`), and importing it is logged too (`nsinit`, since `ffca875`): the
  real file would run at that import. The import stays quiet where the reconstruction knows there is
  no such file: the directory is known whole, the owner or the verifier footprint's run found the
  file missing, or the patch or the run removed it. Every other directory whose `__init__.py` is
  unknown, one with no Python file at or below it outside its tests (data, templates) or a top-level
  `src`, is listed apart (`.ghost_nsimport`), and importing it as a package is logged the same way;
* a path the reconstruction lacks that the real repository may hold (one it does not know to be
  missing: not below a directory it has whole or a regular file, not found missing by the verifier
  footprint's run, not removed by the patch or the run, and since `499e641` not in a directory the
  process made where the real repository has nothing) is logged when the program reads it, probes
  it (whether it exists, its size, mode or times, through `os`, `pathlib`, a literal `glob`,
  `shutil.which`, or `test`, `[`, `[[` or `stat` on a command line), lists it as a directory, or
  probes, reads or runs it as a Python or compiled module (reads since `d7ac49e`, the rest since
  `39258f9`; before, all of these were logged at a lower tier only: cause C in
  [heldout_causes.md](../results/heldout_causes.md)); since `499e641` also when the program loads a
  module from it by its path or uses it otherwise: makes, adds to, changes, moves, links, removes or
  enters it (below, with the forms of probe added since). The import system and
  the tools that look for files of their own (pytest, coverage and its pytest plugin,
  `importlib.metadata`, `traceback` and `linecache`, `pdb`, `imp.find_module`, `pkgutil.extend_path`)
  stay at the lower tier, as they find such paths
  missing in real repositories too, and the verifier's files are given whole wherever they are, so
  finding one missing is no gap;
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
[Known holes](soundness.md#known-holes) (in the audit, 70 of the 118 silent errors left the hit log empty).

Since `9acceae`, which merged `499e641` and its follow-up `f9e0724` (made after a review of the
first), the hooks log four more ways a run can reach a missing path that the real repository may
hold: a module loaded from it by its path, another use of it, the forms uses and probes take on a
shell command line, and a path outside the tree, found leading nowhere, that the run then links into
the tree. Each logs what a probe of the path logs: `datagap`, or `pathgap` or `nsinit` where those
apply, and `nofile` where the reconstruction knows the path to be missing.

A module the program loads by its path (`importlib.util.spec_from_file_location` or
`spec_from_loader` with `exec_module`, a `SourceFileLoader`'s `load_module`, `imp.load_source`) is
the program's read of that file (`499e641`; before, the read of its code counted as the import
system's, whoever named the file, and logged `nofile`). The read of a module's code counts as the
import system's only where an import named the module or the hooks' partial loader runs it, and as a
tool's where a tool loads by path (pytest's `importlib` import mode, loading test modules). Since
`f9e0724`, a missing file read under an import counts for whoever imported it: the import system's
own finders name no file that is not there, so a finder someone else put on `sys.meta_path` named it
(a plugin finder of the program's, say); and a `zipimport.zipimporter` the program makes of a
missing archive is a probe of it.

A use of a missing path whose outcome the real repository decides is logged too (`499e641`): making
it (`os.mkdir`, an exclusive create, a link's new name, a directory renamed onto it: they fail where
something is), adding to it (an append, `os.open` with `O_CREAT` and without `O_TRUNC`, `pathlib`'s
`touch`, `sqlite3.connect`: what is there is kept), changing, moving, linking, removing or entering
it (`os.chmod`, `os.chown`, `os.utime`, `os.truncate`, `os.rename`, `os.link`, `os.remove`,
`os.rmdir`, `os.chdir`, a child's working directory: they fail here, and may not there), and making
anything in a directory missing here. Uses that come out the same whatever is there stay quiet:
making a file anew (`"w"`, `O_TRUNC`, a file renamed onto a name), making a directory where one may
be (`exist_ok`) and the directories above it that `os.makedirs`, or `pathlib`'s `mkdir` with
`parents`, makes, removing what may not be there (`missing_ok`, `shutil.rmtree` with
`ignore_errors`) and a name the standard library's `tempfile` picks; so does a tool's own use. The
probes that `os.makedirs` and `shutil.rmtree` with `ignore_errors` make for themselves decide only
which steps the call takes, and log `nofile`. These rules take it to be implausible that the real
repository holds a file where the run makes a directory that may be there, or a directory where it
makes a file anew or removes a file that may not be there. A directory a process makes where the
real repository has nothing (in a directory the reconstruction has whole, at or below a path the
verifier footprint's run found missing, in a directory it made so, or with `tempfile.mkdtemp`) holds
nothing of the real repository for that process: what it finds missing there is missing from the
real repository too, until a process of the run may have moved there what the reconstruction lacks
(as section 5 describes for listings). Since `f9e0724`, each of these uses of a stand-in's
`__init__.py` logs `nsinit`, as a probe of it does (a Python's removal or renaming of it did
before), and `os.rmdir` of a directory that is empty here is checked as a listing of it is, since it
removes the directory only if it is empty: a gap where the real one may hold more.

A program the run starts, directly or on a shell command line, is held to the same rules as far as
its words tell (`499e641`): `mkdir` without `-p`; `touch` and `truncate`; `rm` without `-f`, `rmdir`
and `unlink`; `chmod`, `chown` and `chgrp`; `tee`; what `mv` (or `git mv`) moves and a hard `ln`
links, and where `mv`, `cp` and `ln` put it (a directory there takes it in); and a file a
redirection adds to (`>>`, `<>`) or makes anew (`>`, `&>`). Since `f9e0724` so are the shell's `cd`
and `pushd`, which enter a directory (`popd` follows `pushd` back), and `rmdir` and `rm -d` of a
directory that is empty as the line leaves it; and a program's use of a path below a directory whose
entries are unknown, or of a stand-in's `__init__.py`, logs `pathgap` or `nsinit` as a Python's
does. A command line is read in order before it runs (`499e641`): what a command tests, reads, lists
or uses is judged as the commands before it leave the tree, past their moves, copies, links, makes
and removals (`mv data out && test -f out/table.csv` probes `data/table.csv`). After a program whose
changes are not followed (one the hooks do not know, a Python, a script, `xargs`, `make`, `tar`,
`unzip`, `rsync`, `git checkout` and the like), a path missing here that a later command in the line
names is a gap, `datagap` even where the reconstruction knows it to be missing. A change holds for
the commands after it in the line, unless the command that makes it may not run: one made after `&&`
holds only to the end of its chain, and one made in a branch, a loop, a `case` or a braced group (a
function's body), in a pipe or in the background, on either side of `||`, or in a subshell that may
not run holds for no command. Where a change does not hold, a name it made or removed is as the line
found it, and what it moved, copied or linked may be at the new name. A removal is taken as made
only where it removes the same in the real repository (`f9e0724`): `rm -r` always; `rm` without
`-r`, and `unlink`, what is there as the line leaves it and is no directory (nor a name a trace
showed only by name, which may be one); `rmdir`, a directory that holds nothing as the line leaves
it. So `rm -f docs; test -d docs` probes `docs`, which may be a directory there that `rm` leaves. A
destination that ends in `/` and is no directory is the new name of a directory moved or copied
there, as GNU `mv` and `cp` take it (`f9e0724`). Each test of `[[ ]]` probes (its `&&`, `||`,
parentheses, `<` and `>` are its own words), as do `readlink` and `realpath` (but with `-m`) and
Python's `os.readlink` (`499e641`), and `ls -d` (`f9e0724`).

A probe of a path in the tree is decided again until it logs a gap (`datagap`, `pathgap` or
`nsinit`), so a move or link later in the run counts (since `39258f9`). A probe of a path outside
the tree that leads nowhere in it is settled at once; since `499e641` a process asks its settled
probes again after it makes a symbolic link or renames something (`os.symlink`, `os.rename`, which
`os.replace` and `shutil.move` call) or starts a program, which may do either. Left open, among
others (see [Known holes](soundness.md#known-holes)): a link or move that another process
makes, or that a program this process started makes later, while it runs on; a compiled module
loaded by its path; and a use that a command line makes through a program the hooks do not follow
into (`sudo rm f`), or of an operand that a command substitution gives (`rm $(echo f)`).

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

That rule holds only while every witnessed statement stands in the scope and branch it has in the
real file. Outside functions the builder places a witnessed line by its indentation in the blocks the
lines before it leave open, so below a hidden `def` or `class` header a line can land in another
body, where its `NameError` was taken for the real module's own (cause A in
[heldout_causes.md](../results/heldout_causes.md): one class's methods built into another's body).
Since `a645e7c` the facts loader checks each witnessed statement against the innermost `def` or
`class` the facts give for its line, and in a module or class body against the compound statements
the facts show; one that stands elsewhere becomes a gap where it stands. The lines a patch adds or
rewrites are checked too. A definition whose line the patch rewrote is placed by the line that took
its place (`a645e7c`). Since `bef5a4c`, a `def` or `class`, the facts' or one the patch adds, ends at
the first later line that may start a statement at or left of its column, a line the build lacks
included; a decorated definition starts at its first decorator; a line added below a filler
definition, or in a definition that has ended, is a gap where the import reaches it; and a name an
added line binds in a module-level compound statement is unsure, so a lookup that misses it is
logged. Left open: an added line in another branch than its own, beyond the names it binds, and
every regime without facts, where no placement is checked.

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

The verifier (test files, `conftest.py`, pytest configuration: `pytest.ini`, `tox.ini`, `setup.cfg`,
`pyproject.toml`, and since `39258f9` `.pytest.ini`, `pytest.toml` and `.pytest.toml`) and the
repository's binary files are given whole in every regime, `llm_fill_f0` included: its agent was
shown the verifier whole, and its grading resets the verifier to the real files and copies the
binary files (`scripts/llmfill_grade.py`). So are the files the repository's install generates
(egg-info, `_version.py`), except in `llm_fill_f0`, which has those only as far as its trace showed
them, completed by the model. They are not counted as disclosed; the regimes differ in how much of
the repository's text files they contain. In the audit's builds the reconstruction was written over
an install's file wherever a regime's world named one (egg-info files, version files like
`_version.py`, a file of pendulum's meson build): in 41 of the 102 graded tasks, in `stitch_all` and
`stitch_files`, and in 7 of them also in regimes built on a single trace. Fixed since (`0ab4c4a`).
Lines a trace showed below `.git`, or below a `<name>.egg-info` directly in the root or in `src/`
(where a setuptools install writes the project's metadata), are not built. Where the real install
writes such metadata, the build has the real files whole; where it writes none, importlib.metadata
would read the trace's version from the trace's lines, with nothing logged. That case was
constructed: in the development data, egg-info lines appear in the traces of 4 of the 120 tasks, all
in the root. A file a trace showed whole below package metadata elsewhere (a vendored package's
`*.dist-info`) is built.

| regime | what the reconstruction contains |
|---|---|
| `trace_f0`, `trace_f1` | lines witnessed by one failed trace (`trace_f1`: a second one; it needs two failed trajectories with a patch that is not blank, which 10 of held-out set 2's 29 tasks lack) |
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
`__init__.py`). A module it only probed is a stub, which logs if it runs, unless it has no statement
(below). Its regimes copy those
files from the checkout, bytes and mode as they are, and give every file they make the execute bits
the checkout's has (since `b3a7b85` and `8f9b81f`; before, a file its run probed or used otherwise
was an empty, non-executable stand-in, one it opened was rebuilt from its lines, without carriage
returns and with a final newline, and no file a regime made was executable). A trace shows neither
bytes nor modes, so the trace regimes hold lines (see [Known holes](soundness.md#known-holes)).

The run's hooks see what Python opens, probes and lists. What C code or another program the tests
start reads or lists of the tree (a C library opening a data file, `cat`, `ls`) they do not see, and
before `1f145d6` a footprint lacked it, so its reconstruction lacked it too and the same read failed
there with nothing logged (cause D in [heldout_causes.md](../results/heldout_causes.md)). Now, before
a footprint run, the access time of every file and directory of the tree is set to 0, modification
times kept; after it, a file whose access time or change time moved, or that is no longer the file it
was, counts as read, and a directory whose access time moved as listed (`footprint.AtimeReads`).
That needs a filesystem that updates access times on reads (Linux's default, `relatime`, does). A
check before the run reads a file and lists a directory on each filesystem of the tree: where one of
them leaves the access time as it was (a `noatime` or `nodiratime` mount), or a time cannot be set (a
read-only mount, another user's file), `dyn_run.py` records `footprint_atime` false for that run, and
since `e455bfd` the analysis leaves the task out of the regimes built from that footprint and counts
it (`excluded_atime_footprint`). Results that do not record `footprint_atime` (the audit's and the
frozen runs') leave nothing out for it. Access times do not show a module the tests both import and
read natively (the import reads it too), a read that does not move the access time (`O_NOATIME`), or
a native probe or open without a read; and in a reconstruction, a native open of a file it lacks is
still not logged.

A Python file the footprint's run listed or probed but did not import, whose source has no statement
(blank and comment lines only), runs nothing, so the footprint discloses it as known: its lines, as
layout lines with the comments' text withheld, and its length (since `858f98e`). Any other file the
run did not import stays unknown, and an `__init__.py` among them is an init stub. For a namespace
package the run imported, the footprint records its `__init__.py` as missing where the run finds
none there, so the regimes built from it know the directory has none, and importing it is no gap
(since `ffca875`).

Every footprint regime except `fp_both_funcs_nofacts` carries static facts. In `fp_both_funcs` they
come to a median 26 KB of JSON per task, 28% of the size of the Python source outside the tests, on
top of the source it discloses; the "Python source disclosed" column under [Reward
fidelity](dev-audit.md#reward-fidelity) does not count them.

Disclosure on demand (`ghostrepo/ask.py`, `scripts/ask_run.py`) is not one of the audit's regimes. It
starts from a world (`empty`: only what every regime has whole; `trace_f0`; `stitch_all`), grades
the base, the gold patch and every candidate in its reconstruction, and answers each run that
abstains with what its records name, from the real checkout (the owner): the function around a gap
(the whole file, for a gap at a line the reconstruction kept that the candidate's patched copy gave
up because the patched file did not compile with what is known), the skeleton of a module run at
import and of the modules it imports, a data file whole, the definitions of a name the
reconstruction defines nowhere, whether a package has an `__init__.py`, a directory's entries (its
files known to exist, its directories made with their entries unknown), and that a file asked for is
missing (from the topmost missing path above it, new the first time, also where the world implies it
already, asked for as that very path in a directory it has whole: the hooks keep a listing of a
directory a run made there quiet only at or below a path known missing, and the copy a candidate's
patch made may not hold that directory whole), with the static facts of each file whose code it
discloses. An answer that makes a file whole without a new line (an empty file, or one whose lines
were all known but not its length) is new too. A listed directory is then known whole, unless it
holds what no listing names and no build makes: a link to a directory, a directory with no file below
it, or a name the builder makes for no listing (version control, caches, virtual environments,
`PKG-INFO`, and bytecode and package metadata too: a listing of the directory that holds them, known
whole, would lack them with nothing logged; not what the install wrote, which `scripts/ask_run.py`'s
builds copy as it is); or unless a part of its own path is one below which the builder makes nothing
(a name it takes for the checkout's state, as a package directory `venv`, or for a file, as a
directory named `conf.py`). Then its names are given and its other entries stay unknown. With each
answer the world is built again, and the runs still without a verdict run again; a probe of a path
the owner said is missing, logged at the any tier, asks nothing again. An answer of only what the
repository lacks changes what the hooks log, not what a run does, so in the round after one that
disclosed nothing a run can act on, a missing path asked about anew is one the runs made up anew (a
name drawn from `uuid4`): in that round the owner also lists the directory above each such path
(unless it holds what no listing names), so that the next name made up there is known missing. The
rounds end when no run is left to ask about (`verdicts`: each has a verdict, or is one that does not
run again), when a round discloses nothing new (`nothing_new`), when a round after one that
disclosed nothing a run can act on discloses nothing a run can act on either (`absent_only`: the next
round's runs would do the same, as long as a run does the same in the same reconstruction; a run
whose names or outcome vary from run to run can be stopped there where a later round would have
graded it), or after 60 rounds (`GHOST_ASK_ROUNDS`; `capped`). A patch the reconstruction cannot
take, and a run stopped before every required test had an outcome with no signal to ask about, get
no verdict and do not run again. A verdict is given only on a run that logged no main-tier record,
so every wrong verdict is silent, but for these rules. Before each round's runs, every path the
world knows exist that a run can import (its last part a module's name, in any directory, since a
test can put any directory on `sys.path`, one whose name has a dot too) and that the build does not
hold is asked for (`ask.ask_unbuilt`), and the world built again: a name known only to exist with no
extension (it may be a package's directory, which the builder does not make), or a module known only
by name below a name the builder takes for the checkout's own state (a package named `venv`), where
it makes nothing so known. An import of such a
module fails in the reconstruction alone, and the hooks log it only at the any tier (`nomodule`),
only for a package directly in the root or `src`, and not for a finder called directly
(`PathFinder.find_spec`, `FileFinder.find_spec`, `imp.find_module`): no run gets a verdict in a
round that leaves such a path (`unbuilt_left`). The runner counts every record of a run and keeps
the first 5,000 distinct ones: a run that reached that number and counted more stub imports, or more
failed imports (`nomodule`), than the records kept show gets none either. Nor does a run whose
missing names reach the 50 the runner reads from its output, by kind, stopping once it holds 50 (a
missing module it reports after them goes unread: `ask.names_capped`; `ghostrepo grade`, which has
the whole output, reads every name). A name a package of the run's tree lacks ("cannot import name
'N' from 'M'") where neither the tree nor the reconstruction before the patch has a module `M.N` is
asked for as the module `M.N` (`ask.submodules_missing`): `from M import N` of a submodule the
reconstruction lacks fails so, the owner asked for the name finds no definition of it, and a
definition of `N` elsewhere in the tree is no answer. A module the real checkout
has as a directory without a module file (a namespace package's portion) is not one the repository
lacks: a request for it is answered with the listing of every portion (`Oracle.module_dirs`), and
the owner finds a module as the run's path orders the roots (the root, `src`, then the environment's
import roots). The real verdict is that of the same patch graded in a copy of the real checkout, in
the same environment, rebuilt as the held-out run built it (with the packages it added that its
environment held; where its distributions cannot be listed, each package must install on its own).
Where those packages are here and the gold patch applies, a pair of base and gold runs whose
outcomes do not tell base from gold (no required fail-to-pass test passes on gold and not on base)
is run twice more, and the first pair that tells them apart is kept if most of the three do, else
the first, as `dyn_run.py` confirms a task (`validation_reruns`): only the outcomes decide which
pair is kept. A real base or gold run that was stopped (its return code not a number) is no ground
truth, even where every test had its outcome. A task it does not reproduce (such a package is
missing, or the pair kept does not reproduce it: the gold patch does not pass, or the base does not
fail a required fail-to-pass test, the held-out run's own condition, each with ground truth) is left
out, and so is a candidate the held-out analysis gives no real verdict. A run in a patched copy (a
candidate's, or the gold patch's) that probes a directory the patch emptied there, or lists the one
above it, where the reconstruction had that directory whole or an earlier answer listed it, asks for
what no answer reaches (the builder leaves the emptied directory unknown): it stays without a
verdict, and is listed apart (`emptied_dir_stalls`) where it has no other record (no missing name to
ask about, no path asked for before the runs that the build lacks, no record past the 5,000 the
runner keeps and no missing name past the 50 it reads). Where neither holds, the directory is asked
for (`ask.emptied_unlisted`), and the run runs again.

### 5. Reward-fidelity audit

For each task, `scripts/dyn_run.py`:

1. checks out the base commit and installs dependencies into one virtualenv, resolved as of
   2024-09-01 (the date of the trajectory logs), or as of the task's creation date when that install
   fails or does not reproduce the task; the project's editable-install hooks are scrubbed so every run
   imports repository code only from the tree it runs in, and the directories they pointed at go on
   every run's path (import roots): a path line's directory, and, of a setuptools finder's mapping,
   the directory that holds each top-level package or module mapped under its own name (since
   `47af89e`; before, the directories that hold a finder's namespace directories and its dotted names
   became roots too, and in two held-out tasks a package `types` in one of them hid the standard
   library's: [heldout_causes.md](../results/heldout_causes.md)). An import line of a `.pth` file that names the
   real checkout, as the lines of setuptools' namespace packages do (`*-nspkg.pth`), is rewritten to
   name the tree the run runs in (since `6881cd5`; before, those packages came from the real checkout,
   the held-out run's leak). Where that tree lacks the directory, the line makes a namespace package
   over it, so an import below it that fails reaches the hooks, and a rewritten line that fails all
   the same logs `hookfail`. Every distribution the environment holds is recorded as `name==version`
   (`dists`, since `e455bfd`): another resolution of the dependencies (another pytest, say) can change
   a verdict by itself, so `compare_runs.py` warns when a task's two results list other
   distributions, and, since `f9cae55`, when one lists none and the other some (results without
   `dists`, written before, are not compared on them);
2. validates the real environment: at least one `FAIL_TO_PASS` test passes with the gold patch and
   fails on the base (in every graded task all of them do), and the tests the gold patch passes become
   the required tests. Since `e455bfd`, a base and gold pair that does not tell base from gold, where
   the gold patch applied, is run twice more, and the environment is rebuilt, or the task found not to
   reproduce, only if most of the three pairs do not tell them apart; otherwise the first pair that
   does is kept (every pair's `FAIL_TO_PASS` outcomes: `validation_reruns`). Since `47af89e`, a real
   base or gold run that read the real
   checkout leaves the task out (`real_leak`), as a stopped one does (below);
3. grades up to 6 distinct agent patches that the trajectory dataset records as resolving the task and
   up to 6 it records as failing, in the real checkout: the ground truth;
4. builds every regime above except `llm_fill_f0` and grades base, gold and every candidate in it with
   the same interpreter. A run that touches the real checkout is logged as a leak; the analysis
   counts such runs (none in this audit), and the abstaining grader gives them no verdict. Since
   `f9cae55`, a run that starts a program given the real checkout (a word of its command line, or the
   directory it starts in), or changes directory into it, is logged as a leak too. The real runs run
   in a copy of the checkout and log leaks the same way: since `47af89e` a candidate whose real run
   leaked has no real verdict (its record's `real_leak`, the number of leak records), and is left out
   of every measure and counted (`n_candidates_real_leak`). Records written before then lack the
   field and keep their real verdicts, as in the held-out run's googleapis/python-bigquery-66, whose
   real runs leaked ([heldout_causes.md](../results/heldout_causes.md));
5. makes every quiet disagreement again (since `e455bfd`): where a candidate's run in a regime gives
   the abstaining grader a verdict other than the candidate's real one (no main-tier record, not
   stopped), that run is made `--recheck` more times (3 by default, 0 for none), and the candidate's
   real run as many more times in the real checkout, once per candidate (`real_again` in its record).
   Every verdict is kept, with the records of each run of the reconstruction (`rechecks`); the
   analysis reads them below.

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
nothing traced, and one whose run read the real checkout (`footprint_leak`, since `47af89e`), and
`analyze_dyn.py` and `heldout_report.py` leave the task out of the regimes built from it and count it
there. `footprint_rc` records how both footprint runs ended. A task whose footprint run could not see
what C code or other programs read (`footprint_atime` false, section 4) is left out of the regimes
built from that footprint too, and counted apart (`excluded_atime_footprint`).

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
one, and they are graded. A candidate whose real run leaked (step 4), or whose real runs, made again,
did not mostly give the verdict of the one graded (below), has no real verdict either, and is left
out the same way.

The hit log has tiers. The main tier holds events that point to code or data the reconstruction
lacks: a gap, a stub module or an init stub was run (`gap`, `stub`), a partial module lacked a name
(`undef`), a name defined nowhere was looked up (`undef_out`, read from the test output; below),
data known only in part was read, run, or named to a program other than a Python with the hooks that
reads it, under its own name or one the run moved or linked it to, a partial module was run as a
program or renamed, or the run, not the import system or a tool, read, probed, listed or ran a
missing path that the real repository may hold, loaded a module from it by its path or used it
otherwise (`datagap`; section 2, since `d7ac49e` and `39258f9`, loads and other uses since
`499e641`), a directory not known to be complete was listed, by path or through a descriptor, or by
a program the run started as far as its words tell (`ls`, `find`, `cp -r`, a shell
pattern), or, since `f9e0724`, removed while empty here (`os.rmdir`, `rmdir`, `rm -d`: they remove
only an empty directory) (`dirgap`; not `shutil.rmtree`'s own listing or removal, which removes
whatever it finds, nor a listing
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
where an import searched it, or was probed for that file, or that file was created exclusively,
added to, changed, moved, linked or removed (since `f9e0724`; removed or moved by a Python before),
or such a package was imported (since
`ffca875`; also a directory listed in `.ghost_nsimport`, section 2) or asked for what that file
gives (`nsinit`; a name it lacks logs `undef`), a path known to exist that the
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
nothing vouches for its verdict) or in which a rewritten `.pth` line failed (`hookfail`: what it
would have done is missing from the run; section 5, step 1), a run that touched the real checkout,
started a program given it or changed directory into it (`leak`, possible only where there is one,
as in the audit), and a candidate patch that the reconstruction cannot take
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
it); any other part is, and a path the test patch deletes is deleted afterwards. So a part that
writes another verifier path is applied in the real run and the reconstruction alike. Of the
candidates of the graded tasks in the three runs on frozen harnesses (1,242, 1,018 and 186), 140,
113 and 19 write a path that `is_verifier` in `scripts/dyn_run.py` matches (a lower bound:
`patch_files` keeps 20 paths). Most write only scratch `test_*.py` files at the root (75, 78 and 10)
or a file holding a `FAIL_TO_PASS` test (42, 15 and 7), which the test patch usually also writes. A
binary part with no data (`Binary files ... differ`), which `git apply` refuses, is taken as GNU
`patch` then takes it: a file it creates is made empty, one it renames is moved with its bytes (over
a file already there), and one it changes is left as it is (GNU `patch` refuses a deletion, and the
real checkout cannot take the patch then). A rename that changes nothing moves the file's bytes and
what the reconstruction knows of it, as does a part that changes only the mode; an edit keeps the
bytes of the lines it does not touch, and the file ends as the patch ends it
(`\ No newline at end of file`). A file takes the mode a part gives it (`new file mode`,
`new mode`), and a renamed one keeps its execute bit. Parts the reconstruction does not apply fail
the patch (`patchfail`): a part with binary data (`GIT binary patch`), which `git apply` writes; a
copy; a symbolic link or a submodule (mode 120000 or 160000); a rename between a path the test patch
writes and one it does not; a part whose header git quoted (as it quotes a path with a byte outside
ASCII) or that ends in a carriage return (GNU `patch` then drops the carriage return of every line);
and a second part from the same old path. In the whole-repository control, the hooks log directory
listings, which the analysis does not count there because every directory of the control is
complete, and a use of a directory a patch empties (`pathgap`), which it counts, as it counts the
parts above (`patchfail`): the control can then withhold a verdict where the real run does not
differ. The *any* tier adds failed imports of an unknown submodule of a package the reconstruction
has (`nomodule`), probes, reads and other uses of missing files (`nofile`; since `d7ac49e`,
`39258f9` and `499e641` only of a path the reconstruction knows to be missing, by the import system
or a tool looking for files of its own, or by `os.makedirs` and `shutil.rmtree` with `ignore_errors`
probing for their own steps, section 2) and other programs a test starts (`extproc`). Real
repositories produce these too (optional dependencies, probes for files), so they do not withhold a
verdict: abstaining on them as well would answer 50% of candidates instead of 82% in
`fp_both_funcs`, and 57% in the whole-repository control.

Main-tier signals are also read from the test output after the run. `gap_out` and `stub_out` are
a gap or stub the run reached whose record the hooks could not write: the output shows
`__GhostGap__` or the stub's message, and the log holds no gap (or stub) record. An error that
quotes a filler line instead of running it (numba refusing to compile a function that holds a gap:
cause E in [heldout_causes.md](../results/heldout_causes.md)) is logged by the hooks since
`a3f7ac8`: every exception pytest reports, with the exceptions chained to it and a doctest's output,
is searched for a quoted filler, which is logged as `gap` at the line it quotes. Since `8bf1c21`
that covers every form of filler the builder writes, `gap_out` matches all of them in the output,
and the quote is logged in a file its message names, else in one its traceback passes through, else
in the partial modules. pytest's assertion rewriter loads modules itself; since `a3f7ac8` a partial
module it loads keeps the partial loader (its `undef` records and static facts), and numba keeps its
compile check. Other import hooks that load modules themselves (typeguard's, `beartype.claw`) still
bypass the partial loader. `undef_out` is a
`NameError`, `ImportError` or `AttributeError` for a name no Python file of the reconstruction
defines, or a `No module named` error for a module of the repository that the reconstruction lacks.
The audit's harness read only `undef_out`. The development
audit decided which modules belong to the repository from the real repository's file list, which a
pipeline without the repository does not have. Since `e5eb882`, before the first freeze, the harness
and `ghostrepo grade` decide it without that list (`RepoTops` in `ghostrepo/runner.py`). A module is
the repository's when the reconstruction has its top-level name at an import root (its root, `src/`,
and in the audit's harness and `scripts/ask_run.py` the task's other import roots) or the trace
showed it. Otherwise it is not, where the reconstruction knows its import roots whole, and elsewhere
it is unless the environment can import it. A package the reconstruction lacks entirely therefore
counts as the repository's unless the reconstruction knows its import roots whole or the environment
can import it. The four runs on frozen harnesses used this check. In the development audit, the
module check alone withheld 1,220 candidate verdicts; in 82 of them the failed import was not logged
at run time (the package was absent from the reconstruction), and answering those would have added
30 silent errors (streamlink, whose package sits under `src/`). A **silent error** is a verdict that
differs from the real repository's on a run that logged no main-tier signal.
A test whose outcome varies from run to run can make such a difference by chance (cause F in
[heldout_causes.md](../results/heldout_causes.md): a pass drawn in the reconstruction against a
failure drawn in the real checkout). In results of a `dyn_run.py` that made these runs again (step
5), a difference is no silent error where most runs of the reconstruction gave the verdict most real
runs gave: it is *nondeterministic ground truth* if the real verdict varied, or a *draw of the
reconstruction* if only the reconstruction's did and none of its runs made again logged a main-tier
record (`analyze_dyn.excused`). Both are counted apart and reported beside the silent errors
(`n_nondeterministic_FR`, `n_nondeterministic_FA`, `n_reconstruction_draw_FR`,
`n_reconstruction_draw_FA`). Every other quiet disagreement is a silent error: one whose two sides
held, one whose reconstruction mostly gave the other verdict or split evenly, and one not made again.
A candidate whose real runs did not mostly give the verdict of the one graded (the other was more
common, or they split evenly) has no real verdict: it is left out of every regime and grader and
counted (`n_candidates_real_unsettled`). Results without rechecks, as the audit's and the frozen
runs' are, have none of these counts. Only candidates' quiet disagreements are made again, not base
and gold runs in the regimes; and `compare_runs.py`, `ask_run.py` and `llmfill_grade.py` compare
with a single real run's verdict.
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
line counts are kept and every file parses; grading resets the test files to their real versions,
and builds a file the agent left as an unseen marker as a stub, an `__init__.py` as an init stub
since `858f98e`, as a reconstruction builds them).
The agents' instructions are in [`scripts/llmfill_agent_workflow.js`](../scripts/llmfill_agent_workflow.js);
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

![Share of unforced phrases and names each repository's own fill writes verbatim, against the share found in other repositories' fills](../results/figures/llm_fill_recall.png)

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
[`results/llmfill_fidelity.json`](../results/llmfill_fidelity.json)). On the
30 LLM-completion tasks the audit graded (360 candidate verdicts), the strict grader in
the completed environment is wrong on 7% of candidates (24 false rejects,
0 false accepts), and 6.2% of individual test outcomes differ from the real
repository's. A pipeline that validates on the gold patch keeps 23 of the 30
environments (in the others no fail-to-pass test passes with the gold patch and fails on the base)
and is wrong on 1.4% of the candidates in them (4 false rejects, 0 false
accepts). A completion logs nothing, so every one of these errors is silent. The ghost of the same
trace, on the harness before the fixes, answers 7% of these candidates, with 6 silent errors in
24 verdicts. Over the 23 repositories with at least 20 unforced phrases, the share
of candidates a completion grades wrongly falls as its recall rises (Spearman ρ = −0.45,
permutation p = 0.03): 5% above the median recall, 11% at or below it. In
2 tasks the grading environment did not reproduce the audit's real verdicts on a few tests
(tldextract, vector). On public repositories completion is the better grader of one trace; how much of
that survives on a repository the model has never read is what this correlation puts in doubt.
