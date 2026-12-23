# Soundness contract and known holes

Part of [Ghost repos](../README.md).

## Soundness contract

A verdict from the abstaining grader equals the real repository's when the run logged no main-tier
signal, given an exact world (A0), under three assumptions and outside the harness bugs listed under
Known holes. Each assumption is stated where it is enforced; A1 and A3 are measured where they are
not, and A2 is not measured:

* **A0** (the world, a precondition): every line the world holds is the base commit's line at that
  number, and every length is the file's. For the SWE-agent parser, 421 of the 10,612,185 witnessed
  lines on files that exist at the base commit differ from the real line (trailing whitespace
  ignored; [Finding 2](../README.md#findings)). A world written by another parser must be checked
  the same way.
* **A1** (module and class level): unwitnessed lines there hold whole statements that bind names the
  witnessed code does not bind and do nothing else. Nothing may raise at import, so the fill cannot
  check this. Lookups of the missing names are logged at module level, and at class level with
  static facts (without them only after the run; see Known holes). A witnessed `del` of one is no
  lookup: at module level, and at class level without static facts, its NameError is caught only
  after the run, and only if no other file defines the name. With static facts a hidden expression
  statement (a call), an assignment to an attribute or item, a hidden rebinding and a hidden
  definition that may register itself
  ([Static facts](method.md#3-static-facts-what-hidden-lines-change-without-running)) are logged where they
  would run. A call whose result is only bound to a name (`email = Column()`) is not, so what the
  call does goes unlogged; the 11.1% under A3 counts neither it nor registering definitions.
  With static facts the loader also checks where each witnessed statement stands: one that the build
  put in a def or class not its own, or, in a module or class body, one that binds a name or has an
  effect and that it put in a branch not its own, is a gap there (since `a645e7c`; in the held-out
  run such statements failed with a `NameError` that the facts kept from being logged:
  [cause A](../results/heldout_causes.md#a-witnessed-code-in-another-scope-hidden-by-static-facts-esper-com2ann)),
  and so is a line a patch adds that the build put in a def or class not its own (since `a645e7c`)
  or below a def of the filler's, the gap standing where the real module would run the line (since
  `bef5a4c`). Not checked: a witnessed statement of a module or class body that neither binds a name
  nor has an effect, in a branch not its own (a `raise`, `break` or `continue` there can skip a
  binding, with nothing logged), where an added line sits among the compound statements of its body
  (one that lands in another branch, under a hidden `else`, makes only the names it binds at module
  level unsure), and every regime without static facts, where nothing checks where the build put a
  statement and a misplaced one is logged only if a name it looks up is missing. A file of which no
  line was seen is checked where it runs: a module known only to exist is a stub whose import logs
  `stub`. Since `858f98e` so is an `__init__.py` known only to exist, which the harness frozen for
  the held-out run (`77d100a`) wrote empty, so that the real file's imports, and their order, were
  lost with nothing logged (cause B in [heldout_causes.md](../results/heldout_causes.md)), and a
  patch that edits a stub leaves it a stub. Since `ffca875` importing a package whose `__init__.py`
  is unknown logs `nsinit` (see Harness bugs below).
* **A2**: files and modules not known to exist do not exist. A missing path is logged at the main
  tier at or below a path known to exist that the reconstruction does not make, below a name known
  only to exist, or below a directory whose entries are unknown (`pathgap`), and for the
  `__init__.py` of a package whose `__init__.py` is unknown (`nsinit`). Elsewhere a probe, read,
  listing or other use of a missing path that the real repository may hold, by the program or by a
  library acting for it, logs `datagap` (main tier): reads since `d7ac49e`; probes, listings and the
  program's own module files (`.py` and compiled) since `39258f9`; and since `499e641` a module the
  program loads by its path and a use whose outcome the real repository decides (making it, adding
  to it, removing, moving, linking, changing or entering it) (see Files below). The real repository
  cannot hold a path that the process or the patch removed, one whose nearest path above it that the
  reconstruction has is a regular file or a directory it has whole, or one at or below a path the
  verifier footprint's run found missing (in disclosure on demand, one the owner said is missing,
  but not one through a name the builder takes for the checkout's own state, as `.git` or `venv`,
  which it drops from what is known missing: a miss there is a data gap, and the start stalls on it)
  or (since `499e641`) a directory this process made where
  the real repository has nothing (unless a process of the run may have moved something there): a
  miss there is logged at the any tier (`nofile`). A2 is still assumed for a failed import of an
  unknown submodule of a package the reconstruction has, which is logged at the any tier
  (`nomodule`); an unknown module of the repository is caught only after the run, from the names its
  output reports missing ([Reward-fidelity audit](method.md#5-reward-fidelity-audit)), of which the
  runner reads 50, and `from M import N` of an unknown submodule reports a missing name, not a
  module (Missing names past the 50 the runner reads, and Submodules imported by name, under Known
  holes). A module the world knows may still be missing from the build: one known only by name below
  a name the builder takes for the checkout's
  own state (a package named `venv`), where the builder makes nothing so known, or a name known only
  to exist with no extension (it may be a package's directory, which it does not make). Its import
  fails in the reconstruction alone, and the hooks log that at the any tier (`nomodule`) only for a
  package directly in the root or `src`: nothing below another import root, and nothing for a finder
  called directly (Modules known and not built, under Known holes). `scripts/ask_run.py` asks for
  every such module before each round's runs, in any directory a test may put on `sys.path` (one
  whose name has a dot too, since the check of the third review's fixes), and gives no verdict while
  one is left (`ask.unbuilt_known`, `ask.ask_unbuilt`); `ghostrepo grade`, which reads no world, and
  `scripts/dyn_run.py`'s grader, which does not look for them, give such a run its verdict (open).
  Nor does the owner say that a module the real checkout has as a directory without a module file (a
  namespace package's portion) is missing (it lists the directory instead): before
  `Oracle.module_dir`, a run whose import of one failed in the reconstruction got a verdict once the
  owner had said so. Since the third review of disclosure on demand at scale the owner lists every
  portion (`Oracle.module_dirs`) and looks a module up as the run's path orders the roots (the root,
  `src`, then the environment's import roots), not the deepest root first. A2 is assumed too for
  what tools probe, read and use for their own ends, for the uses that are quiet because they come
  out the same unless the real repository holds a regular file where a directory is made or a
  directory where a file is written or removed (see Files), and for what the hooks do not see (the
  open holes under Files). Listings of a directory the reconstruction has but does not know to be
  complete are logged at the main tier (see below). How often A2 fails is not measured; in the
  held-out run, 35 of the 5,848 verdicts of the frozen harness came from runs that logged `nofile`
  for a path the real repository has, 6 of them silent errors
  ([cause C](../results/heldout_causes.md#c-a-file-no-trace-showed-schema)).
* **A3**: hidden lines do not change the static meaning of witnessed code. Measured on the real
  repositories (`scripts/static_departures.py`): it fails in 7.5% of the audit tasks' trajectories with a partly seen Python
  file (11.1% counting hidden side effects at module and class level, which A1 covers); static facts
  make the loader enforce the real meaning.

### Ground truth

The real verdict that a reconstruction's verdict is compared with comes from one
run of the candidate in a copy of the real checkout, and a test whose outcome varies from run to run
makes it a draw (in the held-out run, a flake8 test that passes only if its worker processes happen
to finish in order: [cause F](../results/heldout_causes.md#f-a-flaky-test-flake8)). Since `e455bfd` a
run of a reconstruction that gives the abstaining grader a verdict other than the real one is made
three more times, and so is the candidate's real run (`scripts/dyn_run.py --recheck`, 3 by default).
The disagreement is counted apart from the silent errors only where most runs of the reconstruction
gave the verdict most real runs gave: as nondeterministic ground truth where the real verdict
varied, and as a draw of the reconstruction where only its own did and none of its runs made again
logged a main-tier record. Any other quiet disagreement stays a silent error: one whose two sides
held, one where the reconstruction mostly gave the other verdict or split evenly, and one not made
again. A candidate whose real runs did not mostly give the verdict of the one graded has no real
verdict, and is left out of every measure and counted (`n_candidates_real_unsettled`). So a
disagreement that a draw explains is not counted as a silent error, and a silent error is not
excused as a draw. Not covered: the real run is made again only where a reconstruction disagreed
with it quietly, so a real run that drew the minority verdict stands where every reconstruction
matched it; the rule asks for a majority of the runs, not a rate; and `compare_runs.py`,
`ask_run.py` and `llmfill_grade.py` still compare with the first real run. The frozen held-out run
made no run again, and counts cause F among its silent errors.

### The grading pytest

pytest 9.2 (released 2026-10-27) looks up `_mock_name` on every object
a test module names while it collects fixtures (`safe_getattr` in
`FixtureManager._find_wrapped_fixture_def`), to skip mocks. On a module of the reconstruction the
lookup is logged (`undef`), since lines the trace did not show could bind the name, so the grader
abstains on every run whose test modules name such a module, where with pytest 9.1 it gave a
verdict: fewer verdicts, not a silent error. pytest 8.3 and older make a lookup of the same kind:
to find fixtures, they read `_pytestfixturefunction` from every name a test module holds, and on a
module of the reconstruction it is logged the same way. The runs measured here used them (each
task's environment installs only packages published before 2024-09-01 at the latest: pytest 8.3.2
or older), so their coverage already pays this cost. On the committed raw results of the three runs
on frozen harnesses, 226 candidate runs on the development tasks, 174 on the first held-out set and
19 on the second abstained for that lookup alone with all their records known, and the verdicts
they would have had agree with the real ones; 79 more are undecided, their records not all known
([third freeze record](../results/heldout3_freeze.txt);
[third protocol](../results/heldout3_protocol.md), item 6). pytest 8.4 to 9.1 make neither lookup.
With them the grader answers runs that abstained in every measured run. No run used those
versions; the agreement above was found after the runs, and the third set tests it out of sample.
The test suite pins pytest below 9.2 (28 of its tests see the extra record with 9.2) and leaves the
older probe out of compared records (`7b3abfb`). Leaving both probes unlogged would end it; no
harness here does.

## Known holes

After the audit, agents were asked to find runs that diverge from the real
repository with no main-tier signal. Every repro they left was re-run on Python 3.13, and on the
tasks' Python 3.9 (`pytest_init_probe.py` with a site-packages directory that holds pytest; the
jinja2 cases only on 3.13). They are in [`redteam/`](../redteam/README.md), each a self-contained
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
    ([`redteam/classbody/hidden_definition_registers.py`](../redteam/classbody/hidden_definition_registers.py)).

  In the harness that ran the audit this held with static facts too. Since then the facts make each
  case loud ([Static facts](method.md#3-static-facts-what-hidden-lines-change-without-running); every repro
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
  ([`results/redteam_classbody_prevalence.json`](../results/redteam_classbody_prevalence.json)).
* **Files.** Before `d7ac49e` and `39258f9`, existence probes and listings of paths the
  reconstruction lacks, like reads of them, were logged at the any tier (`nofile`), not the main
  tier, unless they were at or below a path known to exist that the reconstruction does not make,
  below a name known only to exist, or below a directory whose entries are unknown (`pathgap`), or
  were the `__init__.py` of a package whose `__init__.py` is unknown (`nsinit`): a file no trace
  showed was taken for missing (A2). That covered `os.path.exists`, `isdir`, `stat`, `glob`,
  `importlib.resources`, `os.listdir`, `os.walk` and `pathlib`; elsewhere a probe of a missing
  `.py` file was not logged at all. In the held-out run a test read a file that no trace showed, and
  only `nofile` was logged ([cause C](../results/heldout_causes.md#c-a-file-no-trace-showed-schema)).
  Since `d7ac49e` a read of a missing path that the real repository may hold (see A2) logs
  `datagap`: an open to read (`open`, `os.open`, `io.open_code`, `pathlib`'s and `py.path`'s reads),
  an open to read and write that neither creates nor truncates, a read through a link, judged where
  the link leads, and running a missing script by its path. Since `39258f9` so does a probe
  (`os.path.exists`, `isfile`, `isdir` and `getsize`, `os.stat`, `lstat` and `access`, `pathlib`'s
  `exists`, `is_file`, `is_dir` and `stat`, a `glob` of a literal path, `shutil.which`), a listing
  of a missing directory (`glob`, `os.walk`, `os.listdir`, `os.scandir`, `pathlib`'s `glob` and
  `iterdir`, `ls`, `find`), and the program's own probe, read or run of a missing `.py` or compiled
  module file, a child Python's script included. A library that probes or reads on the program's
  behalf (a plotting library looking for its configuration file, isort for the module an import
  names) counts as the program. Quiet are the tools that probe and read for their own ends, where
  the harness gives the answer or nothing a verdict rests on is decided: the import system (with the
  standard library's `imp.find_module`, which pytest before 5 imports test modules with, and
  `pkgutil.extend_path` looking for a namespace package's `.pkg` file), package-metadata discovery,
  source display (tracebacks, `linecache`), the debugger (the standard library's `pdb` and its
  `.pdbrc`), coverage measuring (`coverage` and its pytest plugin) and the test runner itself. The
  verifier's files (the test runner's `conftest.py` and configuration files, and test modules) are
  given whole wherever they are, so one of them missing is missing from the real repository too, as
  anything in a test directory is; that needs a build that copies them whole, as `dyn_run.py`'s
  regimes and `ghostrepo build --verifier-from` do. A probe is decided again until it is a gap, so a
  move or link later in the run counts. Paths an `ls` showed with no extension (`templates/`,
  `VERSION`) are known to exist but are not created. Below a `*.egg-info` or `*.dist-info` the hooks
  log nothing, and the build makes no name known only to exist there, no file a trace showed there
  in part, and nothing a trace showed below a `<name>.egg-info` in the root or `src/`: a run that
  reads such a file of a repository that tracks one fails silently. None of the 120 development
  repositories tracks a path below a `*.egg-info` or `*.dist-info` at its base commit.

  Since `499e641` (with the findings of its review addressed in `f9e0724`) a module the program
  loads by its path, and a use of a missing path whose outcome the real repository decides, by a
  Python or by another program, are logged as a probe of the path is: `datagap` where the real
  repository may hold it (see A2), else `nofile`. A module loaded by its path is
  `importlib.util.spec_from_file_location` or `spec_from_loader` and `exec_module`, a
  `SourceFileLoader`'s `load_module`, or `imp.load_source`. The read of a module's code to run it is
  the import system's only where an import names the module or the hooks' partial loader runs it;
  otherwise it is the read of whoever made the loader, the program or a tool (pytest's
  `--import-mode=importlib`, quiet). Before, it was the import system's, whoever named the file, and
  a missing file logged only `nofile`. Since `f9e0724` a missing file that a finder put on
  `sys.meta_path` by the program or a library names (a plugin finder that maps a name to its file)
  is read for whoever imported it, as the import system's own finders make no spec for a file that
  is not there, and a `zipimport.zipimporter` that the program makes of a missing archive is a probe
  of it (not the ones the import system's path hooks make for the entries of `sys.path`, nor
  `pkgutil.get_importer`'s, nor the interpreter's look at its own script). `imp.find_module` looks
  for a module as the import system does, and stays quiet.

  The hooks take each use as one of three kinds, and log a missing path once. In the first (`self`)
  the path itself must be there, and the use fails here where it may succeed there: `os.remove`,
  `os.rmdir`, the source of `os.rename` and of `os.link`, `os.truncate`, `os.chmod`, `os.chown`,
  `os.utime`, `os.chdir`, a child's working directory, an `os.open` to write without `O_CREAT`. In
  the second (`made`) what is there decides what comes of it, and the use succeeds here where there
  it may fail or keep what is there: `os.mkdir`, the new name of `os.link` and `os.symlink`, an
  exclusive create (`"x"`, `O_EXCL`), an append (`"a"`, `O_CREAT` without `O_TRUNC`, `Path.touch`),
  `sqlite3.connect`, a directory renamed onto a name. In the third (`put`) the path is made anew and
  only the directory above it counts: `"w"`, `O_TRUNC`, the new name of a file that `os.rename` or
  `os.replace` moves. For the last two a missing directory above the path is the use's gap
  (`open("reports/r.txt", "w")` logs `datagap reports`), unless the call makes it. Quiet are the
  uses that come out the same whatever is there, given the assumption under Still open below:
  making anew; making a directory that may be there already (`os.makedirs` with `exist_ok`, and the
  directories above the one it makes; `Path.mkdir` with `exist_ok`, or with `parents` for those
  above); removing what may not be there (`Path.unlink(missing_ok=True)`,
  `shutil.rmtree(ignore_errors=True)`); a name the standard library's `tempfile` picks (since
  `f9e0724` only that module's, not a repository's module named `tempfile.py`); a temporary database
  (`":memory:"`, `""`) or one a `file:` URI names; and, as for a probe, a tool's own use. The look of
  `os.makedirs` at the directories above the one it makes, and of `shutil.rmtree` with
  `ignore_errors` at what it removes, decides only which steps the call takes, and is noted as
  `nofile` (with `39258f9` it was a `datagap`). `os.rmdir` of a directory empty here that may hold
  more in the real repository is a gap (a `pathgap` where its entries are unknown or the
  reconstruction does not make it, as before; since `f9e0724` elsewhere too, the `dirgap` a listing
  of it logs), and since `f9e0724` a use of a namespace stand-in's `__init__.py` logs `nsinit` once,
  as a probe of it does (an append, an exclusive create or a `chmod` of it logged nothing).

  Another program's uses are read from its words: `mkdir` without `-p`; `touch` and `truncate`
  (`self` with `-c`); `rm` without `-f`, `rmdir` and `unlink`; the sources of `mv` and of `ln`
  without `-s`; the names `mv`, `cp` and `ln` move, copy or link to (`put`, or `made` where the
  command keeps what is there: `ln` without `-f`, `mv` and `cp` with `-n`; `made` too where the last
  of two operands names no directory here, as there it may be one that takes the file in); the
  names `chmod`, `chown` and `chgrp` change; the files `tee` writes (`made` with `-a`); a file a
  redirection adds to (`>>`, `<>`: `made`) or writes anew (`>`, `>|`, `&>`, `>&`: `put`); `git mv`
  as `mv`; and since `f9e0724` the directory `cd` and `pushd` enter (past `cd`'s options; `pushd`
  and `popd` follow the directory stack), `rmdir` and `rm -d` of a directory empty here that may
  hold more there, what `busybox` runs, and a use below a directory whose entries are unknown or of
  a stand-in's `__init__.py` (`pathgap`, `nsinit`). `mkdir -p` and `rm -f` are quiet. Shell probes
  that were missed are logged since `499e641`: `[[ ]]` keeps `&&`, `||`, `(`, `)`, `<` and `>` as
  its own words, so `[[ -f a && -f b ]]` probes both files, and `readlink` and `realpath` (but with
  `-m`) are probes, as `os.readlink` now is; since `f9e0724` so are the operands of `ls -d`.

  A command line is read before it runs, and since `499e641` in order: each command's tests, reads,
  listings and uses are judged on the tree that the commands before it in the line leave, so `mv
  data out && test -f out/table.csv` is judged at `data/table.csv`, not at `out/table.csv`. A name
  something was moved, copied or linked to (`mv`, `cp`, `ln`, `git mv`) is judged where it came
  from, a name a command made (`mkdir`, `touch`, `truncate`, `tee`, a redirection) as there, and a
  name one removed (`rm`, `rmdir`, `unlink`) or moved away as missing from the real repository too.
  A move is noted only where its source, the directory it goes to and, for a command that keeps
  what is there, a free name are all known to be there; where one of them is not known, the new
  name is unknown, and what a later command finds missing there is a `datagap`. A program whose
  changes are not followed (one the hooks do not know, a Python, a script, `xargs`, `make`, `tar`,
  `unzip`, `rsync`, `git checkout` and the like) leaves every name unknown to the commands after
  it. A change by a command that may not run (in a branch, a loop or a function, after `||`, run
  with `&`, in a pipe, in a subshell after `&&`, `||` or `|`, in a command substitution read where
  the line was before a `cd`, and after `&&` for the commands past the end of its chain) is not
  taken as made: what it makes or removes is judged as the line found it, and a name it moves
  something to is unknown. Since `f9e0724` `rm` without `-r`, `unlink` and `rmdir` count as removing
  a name only where it is there as the line leaves it, is no directory (for `rmdir`, a directory
  that holds nothing) and is not a name a trace showed only by name: a name missing here may be a
  directory there, which `rm` leaves, so `rm -f docs; test -d docs` logs `datagap docs`. Since
  `f9e0724` too a destination that ends in `/` and is no directory takes only a directory, where
  nothing is: `mv data/ out/` makes `out` of `data`, and a file, or `ln`, to such a name fails, as
  GNU coreutils 9.4 does.

  A probe of a path outside the tree that leads nowhere in it is still settled at once, but since
  `499e641` `os.symlink`, `os.rename` (which `os.replace` and `shutil.move` call) and starting a
  program (`subprocess.Popen`, `os.system`, the `exec`, `spawn` and `posix_spawn` functions)
  unsettle what this process had settled, so a polling loop's probe after the run links or moves
  the path into the tree is judged where it now leads (`datagap` where the real repository may hold
  what is missing there).

  The hooks do not see what C code reads, nor what another program reads beyond what its words name
  (see Programs below). Since `1f145d6` a footprint learns that too, from the access and change times
  of the checkout's files and directories (in the held-out run GDAL read a data file that the
  footprint never saw: [cause D](../results/heldout_causes.md#d-a-data-file-read-from-c-geopandas));
  a footprint whose file system cannot show them says so (`footprint_atime` false), and since
  `e455bfd` the analysis leaves out the regimes built from it. It still misses a module the tests
  both import and read from C code (the module stays partial, with nothing logged), a reader that
  opens with `O_NOATIME`, and a lister that sets a directory's access time back. Still open:
  * A probe or read that C code makes in a reconstruction's run (a C extension's `stat`, `access` or
    `fopen`) raises no audit event, so a path the reconstruction lacks or holds in part is reached
    there with nothing logged.
  * An extension module that the program loads by its path from a missing file
    (`importlib.machinery.ExtensionFileLoader`) logs nothing. `runpy.run_module` of a missing module
    logs what an import of that name logs (`nomodule` below a package the reconstruction has,
    nothing for an unknown top-level name: A2), not what a load by path logs (found in the review of
    `499e641` and left so: it finds the module through the import system, as an import does).
  * `os.mkfifo` and `os.mknod` raise no audit event, so their use of a missing path is not seen, and
    `sqlite3.connect` of a `file:` URI is passed over, as its audit event does not say whether the
    name is a URI.
  * The quiet uses assume that the real repository holds no regular file where a directory is made
    that may be there already (`os.makedirs` with `exist_ok` or above the directory it makes,
    `Path.mkdir` with `exist_ok` or `parents`, `mkdir -p`), and no directory where a file is written
    anew (`"w"`, `O_TRUNC`, `>`, `tee`, a file that `os.rename` or `os.replace` moves onto a name) or
    removed if it is there (`rm -f`, `Path.unlink(missing_ok=True)`): there such a use fails, and
    here nothing is logged. The review of `499e641` found the rename case, and it was left so, as it
    rests on the same assumption as a `"w"` open. A shell's `mv` or `cp` onto a name that is no
    directory here is a `made` use instead, as there the file would go into a directory of that
    name with no error, as `shutil.move` does, whose look at its destination was a data gap already;
    on the 13 tasks replayed after `f9e0724` that rule added no record.
  * A name a trace showed only by name, with a dot in it (`changelog.d`), is made here as an empty
    file, though it may be a directory there: `os.path.isdir` of it, and removing it (`os.remove`,
    `rm`), log nothing.
  * In a shell line, a deep or sized listing (`ls -R`, `ls -l`, `du`) of a directory above a name
    the line moved or copied content known in part to is judged on the tree as it was before the
    line; `git mv -n`, which moves nothing, is taken as a move; an operand the hooks cannot read
    (`rm $(echo f)`) is passed over for uses and probes (reading it would need the substitution
    evaluated, and a main-tier record for each such operand would withhold a verdict from every line
    like `rm -f "$(...)"`, at a cost not measured); `sudo`, like other programs that run a command
    the hooks do not read as one, logs only `extproc` (any tier), and the uses and probes of the
    command it runs are not followed (`sudo` is left so because it resets the environment, so that a
    Python under it runs without the hooks, and its `-i` and `-D` change the directory); the value of
    `realpath --relative-to` or `--relative-base` is not probed; and where the line is after a `cd`
    that may not take place is a guess (see Children).
  * A link or move made by a process this one did not start, by a forked child, or later by a child
    still running does not unsettle the probes outside the tree that this process settled.
  * A real `.pkg` file that `pkgutil.extend_path` would read, and a coverage configuration that
    pytest-cov uses (its `fail_under`), are the tools' own business and are not seen.

  Some of the rules above log a gap where the real run may not differ, which withholds a verdict but
  hides nothing: a move or copy by a command that may not run leaves its new name unknown, even for
  a file the reconstruction has whole; after `rm -f` of a name missing here a test of the name is a
  data gap, though the run differs only where the name is a directory there; `rmdir` of a directory
  empty here is a gap, though it differs only where the real one holds more; and a child that
  renames into a directory the parent made makes the parent's misses below it data gaps. A
  directory that this process made where the real repository has nothing (in a directory the
  reconstruction has whole, at or below a path the footprint's run found missing, in another it
  made so, or a name `tempfile.mkdtemp` picked) holds nothing of the real repository since
  `499e641`: what is missing below it is `nofile`, until a process of the run may have moved there
  what the reconstruction lacks (once one is made, a marker beside the run's log has every process
  of the run note such a move). Any other directory the run makes is not known whole, so a probe or
  read below it logs `datagap` where the real repository cannot differ, which withholds a verdict
  but hides nothing.
* **Harness bugs.** A package whose `__init__.py` is unknown has no `__file__`, so
  `importlib.resources` and `pkgutil.get_data` fail on it (both log `nsinit` now); its stand-in
  answers `vars()`, a lookup in its `__dict__`, the type and length of its `__path__`, its loader's
  type and its `__doc__` as an empty namespace package does, with nothing logged, but since
  `ffca875` importing it logs `nsinit`, as the real `__init__.py` runs at that import, and so does
  importing a directory with no Python file at or below it outside its tests, or a top-level `src`,
  whose `__init__.py` is unknown. A stand-in that a namespace line of a `.pth` file made at
  interpreter start is not imported so (the real line makes its package without running the file):
  making it logs nothing, and only what is asked of it is logged (its file, location, source, data
  and resources, `dir()`, a reload), so there the answers above are still given with nothing logged.
  `os.stat` gives a directory whose entries are unknown the link count of an empty one (found in
  the review of the change that unmakes directories a footprint knows only to exist, `d7bfb2e`, and
  left open); a data file known to exist but never shown is written empty, so size probes read 0
  bytes, and a module known only to exist is a one-line stub of 28 bytes, an `__init__.py` one of 30
  (`858f98e`), whose size a probe reads with nothing logged. So is each file an owner's listing names
  in disclosure on demand that the world knew nothing else of, and `scripts/ask_run.py` asks for
  listings no run's listing asked for: the directory above a path found missing, in a round after one
  that disclosed nothing a run can act on, so that a test that makes up a new name each run finds the
  next one known missing (the review of that change found the reach; it is open, as the fix belongs
  in the hooks), and the root, listed so above a name made up there, is then whole, so that a listing
  of it shows the reconstruction's own manifests (`.ghost_*`, below) with nothing logged; a file
  shown whole loses its carriage
  returns and gains a final newline (repros in `redteam/filesystem/`); a world knows no modes and
  no links, so a file is written without its execute bit and a tracked link as a plain file, and a
  probe of either (`os.access`, `lstat`, `chmod --reference`, `realpath`) answers for a plain,
  non-executable file (running one logs `pathgap`); and the reconstruction's root holds its
  manifests (`.ghost_*`), which a listing of the root shows, with nothing logged where the root is
  known whole (`redteam/filesystem/modes_links_manifests.py`). A verifier footprint's regimes copy
  whole every file its run opened, probed or used otherwise, bytes, mode and link as they are, and
  give the files they make the checkout's execute bits, so there the first of these hold only for
  what its run did not touch (a file a candidate's run probes that the tests' did not; the size of
  a module held as a stub or in part, which is that of what the reconstruction wrote).
  `ghostrepo build` writes a file's bytes and execute bit where the world carries them (`raw`,
  `executable`, which `ghostrepo footprint` and `ghostrepo disclose` add since `8f9b81f`), so they
  hold in trace worlds and in the worlds `ask_run.py` builds. pytest's assertion rewriter imported a
  partial module itself, so the ghost loader never saw it, when the module was named on pytest's
  command line (`pytest --doctest-modules pkg/mod.py`), loaded as a plugin (`pytest_plugins`),
  registered for rewriting, or matched `python_files` (porespy's `*.py`, held-out cause E): a gap
  inside a function was still logged, but a lookup of a name the module lacks was caught only after
  the run, from the test output, and its static facts were not enforced (the first two found in the
  review of the class-level fix, the other two in the review of the fix for held-out cause E; the
  test files and `conftest.py` it also imports are given whole). Since `a3f7ac8` the rewriter's
  loader of such a module is wrapped in the partial loader, so those lookups are logged and the
  facts enforced, with the module's asserts rewritten as in the real run. Before pytest 5, whose
  rewriter compiles a module when it finds it, a partial module is left to the hooks' finders and
  its asserts are not rewritten, so a failing assert's message differs from the real run's. Other
  import hooks that load modules themselves still bypass the partial loader: typeguard's
  `install_import_hook` and `--typeguard-packages`, and `beartype.claw`. The
  stand-in for a class attribute whose last binding is hidden was used silently as a NamedTuple
  default or iterated as `__slots__`; it now logs a gap there
  (`redteam/classbody/stale_standin_consumed.py`).

The audit itself found four more:

* **Definitions the filler gives up.** When a sound fill needed more lines than a gap had, the
  filler widened the gap over the witnessed lines after it. If one of them was a `def` or `class`
  line outside a function, the definition disappeared; a failed lookup of its name on a class is
  counted after the run only if no file of the reconstruction defines that name (yamlsettings, under
  [Reward fidelity](dev-audit.md#reward-fidelity)). Since `8a3e6df`, `2f74e29` and `c9e936b`, before
  the held-out run, a gap that ends a function grows back over the function's own lines instead,
  where the next witnessed line lies outside that function. A def, class or decorator line still
  given up is put back where the file can keep it, else its name is bound to a stand-in that logs
  when used (at module level only where something else in the module could answer a lookup of it;
  otherwise the partial module logs the failed lookup). Still open: a kept decorator that reads the
  stand-in's code object and fails without quoting it (under Code read without being run).
* **Paths through a file.** A trace can yield a malformed path that runs through a file. The builder
  took any path with a child for a directory, so the file became a directory and imports of it
  failed with only an any-tier signal (ipopo, under [Reward fidelity](dev-audit.md#reward-fidelity)).
  Since `b258276`, before the held-out run, a path through a `.py` name, or through a file the world
  has lines of or knows to be a file, is dropped (`through_file`), and so is one through a file a
  regime copies whole. A path through any other name known only to exist can still make that name a
  directory, as such a name may be one (`changelog.d`).
* **Code read without being run.** numba compiles a function from its bytecode, so a function it
  compiles never runs as Python. The coverage-based footprint therefore lacks the parts of it the
  tests did not run in Python, and the compiler rejects the filler's `raise` without running it
  (vector). A test that lints the package's own source reads the filler's lines as text (flake8 on
  flake8-bugbear). Both are under [Reward fidelity](dev-audit.md#reward-fidelity). The same holds for any tool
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
  logged at the any tier). In the held-out run numba's check was never applied
  ([cause E](../results/heldout_causes.md#e-a-gap-that-numba-compiles-porespy)): with
  `python_files = *.py` pytest's assertion rewriter loaded every module itself, numba's included,
  ahead of the importer that applies the hooks' patches, and the runner, which runs pytest with
  `--tb=line`, saw only the first line of numba's refusal, not the later one that quotes the gap.
  Since `a3f7ac8` a module the rewriter loads gets the hooks' patches, and a partial one the partial
  loader (see Harness bugs), and every exception pytest reports, in a test's setup, call or teardown
  or in collecting, is searched for a quote of the filler whatever `--tb` shows, as is the output a
  doctest got: a quote logs a `gap`. Since `8bf1c21` every form of filler the build writes is a
  quote (`ghostrepo.ghost.FILLER_QUOTE`: `raise __GhostGap__(n)`, `__ghost_gap__(n)`,
  `__ghost_datagap__(n)`, `__ghost_reraise__(n)`, `__ghost_tryexit__(n)`,
  `__ghost_gap_at__(__file__, n)`, `__ghost_deco__(__file__, n)`, `def __ghost_fn_n__`, a parameter
  `__ghost_pn__`), logged at the line of the file the message names that holds it, else of a file
  the traceback passes through, else of any file known in part; the runner's `gap_out` reads every
  form from the output. Still unseen: a refusal of the filler by a compiler other than numba that
  the program catches or prints instead of raising it to pytest; a refusal of a call the hooks insert
  only in the code they compile (`__ghost_sig__`, `__ghost_attr__`), which only numba's check sees;
  a message that names a file and line but quotes no filler; a quote that reaches no exception
  pytest reports (in a child process's output, a warning, an exception a test catches), which is
  read only from the test output, where it shows there (`gap_out`); and a kept decorator that reads
  the code object of the stand-in for a definition the build gave up and fails without quoting it,
  which is logged on 3.9 only because the failing frame's line holds the stand-in, and not on 3.13.
* **Builtins the interpreter reads itself.** A partial module runs with a builtins mapping that
  looks names up in the live builtins module, so that a miss can be logged. CPython before 3.11.8
  and 3.12.2, the tasks' 3.9 among them, also reads the running frame's builtins from the
  mapping's own storage, without a lookup: `getattr` when a method is reduced, `iter` and
  `reversed` when an iterator is, `__import__` for an import statement. The storage held only
  `__import__`, so code in a partial module that pickled a bound method, a builtin method or an
  iterator with the C pickler failed with a bare `AttributeError` naming the builtin, and nothing
  was logged (EZyRB, under [Reward fidelity](dev-audit.md#reward-fidelity)). `copy`, `joblib`,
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
audit's sample. The fixes listed in `redteam/README.md` cost coverage, and only a new audit can
measure how much.

A review of how the harness runs tests, before the held-out run, found eight more, and a review of
those fixes found eight more again; later reviews looked at how it takes patches, follows what a
run moves and reads the programs a test starts. What they found is fixed since but for what this
list names ([self-audit log](self-audit.md#self-audit-log)). What the fixes leave open:

* **Children.** A child Python is checked against the environment it gets as far as the hooks can
  tell it. They read `os.environ`, so a change made with `os.putenv` or by C code goes unseen, and a
  program that a C extension or `ctypes` starts raises no audit event. A shell command line is read
  the way POSIX sh runs its simple commands, with a scope for a subshell but none for a function,
  and since `499e641` in order, each command on the tree the commands before it leave (see Files);
  the commands in a command substitution are read where they run (four levels deep), and also where
  the line was before a `cd` (since `f9e0724` a `pushd` or `popd` too) that may not take place (into
  what is not there, in a branch, a loop, a `case` or a function's body, after `||` or `&&`, in a
  pipe or run with `&`), but not those in a here-document, and a `case` pattern's `)` ends the
  command substitution it is in (`echo $(case x in x) cat data/notes.txt;; esac)` logs nothing);
  the line's other commands after such a `cd` are read only where it leads (silent where the `cd`
  does not take place, but for a `cd` into a directory missing here that the real repository may
  hold, a use that logs `datagap` since `f9e0724`). A pattern is expanded where its command runs,
  and also in `[[ ]]` and `(( ))`, where the shell expands none (false gaps); a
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
  directory that holds one where the program reads below it, logs `datagap`; so, since `d7ac49e`,
  does a word naming a missing path that the real repository may hold where the program opens it to
  read (`cat`'s, `grep`'s and `diff`'s operands, the script and input files of `sed` and `awk`, a
  shell's script, what `<` gives it, `make`'s makefile), since `39258f9` where it probes it (the
  file tests of `test`, `[` and `[[`, `stat`'s operands; since `499e641` both sides of `&&` and `||`
  in `[[ ]]`, and `readlink` and `realpath` but with `-m`; since `f9e0724` the operands of `ls -d`),
  and since `499e641` where it makes, adds to, removes, moves, links or changes it, and since
  `f9e0724` where `cd` or `pushd` enters it (see Files); a missing path named in the words of a
  program outside those (`xxd`, `jq`, `unzip`, `patch`, a compiler, a program the hooks do not know)
  logs only the program, at the any tier (`extproc`); a program that uses only the name (`rm`,
  `touch`, `chmod`, `ln -s`) logs nothing for a file known in part, and since `39258f9` what `rm`
  and `unlink` remove is taken to be missing from the real repository afterwards too; the values of
  the options the hooks know (`cut -d`, `awk -F`, `grep`'s pattern, a copy's destination) are not
  taken for files it reads; a program the hooks do not know is taken to read all below each of its
  words and to switch the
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
  thousands of such threads). A module known in part that the program loads by its path under a
  name of its choosing (`importlib.util.spec_from_file_location` and `exec_module`, a
  `SourceFileLoader`) logs `datagap` since `499e641`, as the read of its code is the program's (see
  Files); one that a finder the program put on `sys.meta_path` loads so is still not checked as one
  run as a program.
* **Patches.** A rename from a path the test patch deletes into a path it writes, a part with binary
  data, a link or a copy on a path it deletes, and a second part on a path it writes (concatenated
  diffs, `git diff -C`, a type change) fail the patch (`patchfail`) where the real checkout takes
  it, as the test patch's files replace what the candidate did there: loud, at a cost in coverage. A
  header is split at its first ` b/` and loses trailing whitespace, so a path that holds ` b/` or
  ends in a space is misread, and the reconstruction's file is not the real one, silently. None of
  the development data's 1,547 graded patches has such a part or header. A candidate is applied to a
  reconstruction by position (`apply_patch_edits` in `ghostrepo/ghost.py`): its removed and context
  lines are not compared with what the reconstruction knows there, while in the real checkout `git
  apply`, or GNU patch with fuzz 3 when `git apply` refuses the patch (`git_apply` in
  `scripts/dyn_run.py`), places each hunk by its context. A patch whose context is not at the
  positions it names is then applied at different places in the two runs, silently. A patch whose
  removed or context lines are the filler (`raise __GhostGap__`, or a quoted filler call) is not
  refused, so a patch written inside a reconstruction, as an agent trained there could write it, can
  be graded on a program the real repository never runs. Both were found by an audit of the
  repository for its readers on 2026-12-23 and are open in the frozen harness (`23638ed`)
  ([`results/heldout3_freeze.txt`](../results/heldout3_freeze.txt)). Counted post hoc on the three
  runs on frozen harnesses (`scripts/known_open_counts.py`): no candidate of the graded tasks
  (1,242, 1,018 and 186, 3 of them without a real verdict) has a hunk whose removed and context
  lines are not the base file's at the position it names; `git apply` refuses 15, 3 and 8 of them,
  each for a binary part without a full index line, and the 180 runs that answered one of those all
  gave the real verdict. Every candidate was written in a real repository, so no run measures the
  filler case. A tracked link to a directory is copied into the whole-repository control only
  (`scripts/dyn_run.py`, `write_regime`): elsewhere a path through one is missing unless the world
  knows something at the link's own path (`datagap` where the real repository may hold it, since
  `d7ac49e` and `39258f9`, else `nofile`, any tier), and a footprint discloses nothing through it. A
  footprint's complete directories omit the link, so in a footprint regime the directory that holds
  it can be judged whole and the link's path known absent, as a test directory that holds one is in
  every regime but the control: a use of a path through the link then logs `nofile` (any tier) at
  most, and a listing of that directory lacks the link with nothing logged, so a run that does
  either can differ from the real run with no main-tier record. (An owner's listing in disclosure on
  demand does not take a directory that holds such a link for whole, nor one that holds a directory
  with no file below it, version control, a virtual environment, a cache, `PKG-INFO`, or bytecode or
  package metadata that no build copies, which no build makes either, nor one whose own path has a
  name below which the builder makes nothing: `Oracle.holds_unlisted` in `ghostrepo/ask.py`.) This
  hole was found after the held-out holes were fixed and is open: the harness frozen for the second
  held-out set (`23638ed`) does not fix it. A fix, written before the second held-out run and not
  part of its harness, was reviewed after it; the review found uses of a path through a left-out
  link that its hooks still missed and directories its build did not make or made wrongly, so it is
  not merged
  ([`results/heldout2_freeze.txt`](../results/heldout2_freeze.txt), [self-audit](self-audit.md)). 2
  of the development data's 120 repositories track links to directories: qibo, under `doc/`, which
  its tests do not use, and toil (`examples` -> `src/toil/test/docs/scripts/`), whose task never
  installed and was not graded; 4 of the first held-out set's 115 tasks track such a link: in three
  of them the reconstruction regimes gave 191 verdicts in the first held-out run, none a silent
  error, and in the fourth (`googleapis__python-bigquery-66`, whose runs touched the real checkout)
  none; 1 of the second set's 32 does (`reframe-hpc__reframe-2656`), where no reconstruction regime
  gave a verdict (its footprint regimes were left out as degenerate), so that run does not test the
  hole ([`results/known_open_heldout2.json`](../results/known_open_heldout2.json) and the two
  others).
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

The held-out run, on 100 repositories that played no part in development, found six more causes of
silent errors: the frozen harness (`77d100a`) made 86 in the 5,848 verdicts of its 16
reconstruction regimes, 85 false rejects and one false accept, in 7 of the 97 tasks given a
verdict, and none in the 995 verdicts of the whole-repository control
([heldout_causes.md](../results/heldout_causes.md)). Those numbers are the frozen harness's; runs of
the harness since are reported apart. Each cause is described above, with the change made since
and what it leaves open: A and B under A1, C under A2 and Files, D under Files, E under Code read
without being run and Harness bugs, and F under Ground truth. The held-out run, the changes and
their reviews also found these:

* **Leaks.** In the audit every run, real or not, runs in a copy of the checkout or in a
  reconstruction, and logs `leak` (main tier) where it touches the real checkout: a module loaded
  from it, a file opened below it, and since `f9cae55` a program started with a word of its command
  line, or the directory it starts in, naming the checkout, and a change of directory into it (a
  directory whose name only begins as the checkout's is another). In the held-out run all 170 runs
  of googleapis/python-bigquery-66 logged `leak`: the task's install wrote a `.pth` line of
  setuptools' namespace packages that names the checkout, and since `6881cd5` such a line is made to
  name the tree the run runs in. A real run that leaks ran or read what is not the patched copy, so
  since `47af89e` its candidate has no real verdict and is left out of every measure and counted
  (`n_candidates_real_leak`), a base or gold run that leaks does not validate the task, and a
  footprint whose run leaked is degenerate (the regimes built from it are left out). Still unseen:
  what C code reads of the checkout, a library loaded through an RPATH that names it, and a path a
  program reads from a file. `ghostrepo grade` names no checkout to the hooks and removes no
  editable install's hooks from the interpreter it is given, so where that environment's
  namespace-package `.pth` lines name the owner's checkout, they put it into those packages' path,
  with nothing logged.
* **Environment fidelity.** In the audit an editable install's import hooks are removed so that
  every run imports the repository's code only from the tree it runs in, and the directories they
  pointed at go on every run's import path: since `47af89e` only a path line's directory and the
  directory that holds each top-level package or module the install's finder maps under its own
  name (before, the directories of its namespace packages and dotted names went there too, and in the
  held-out tasks googleapis/python-datastore-115 and python-spanner-316 a package `types` in one of
  them hid the standard library's, so the gold patch's run failed at import and both tasks were left
  out as not reproducing). These directories go on `PYTHONPATH`, ahead of the standard library,
  where the real install's finder comes after the path finder and maps only the package: a module
  beside the package in such a directory (`lib/types.py`) shadows the standard library's module of
  that name, in the runs in a copy of the real checkout and in the reconstructions alike. The two
  sides then agree with each other but not with the real install; this has been seen only as a crash
  at startup, which fails the task's validation.
* **Modules known and not built.** The builder makes nothing known only by name below a name it
  takes for the checkout's own state (`ghost._checkout_state`: `venv`, `.git`, caches, package
  metadata), nor a name known only to exist with no extension (it may be a directory). A module so
  known is missing from the reconstruction alone, and its import fails there. The hooks log that
  failed import as `nomodule`, at the any tier, and only for a dotted name whose top-level package
  is directly in the root or `src`; below another import root of the environment (`lib`) they log
  nothing, and a finder called directly (`importlib.machinery.PathFinder.find_spec`,
  `FileFinder.find_spec`, `imp.find_module`) logs nothing anywhere. Where the test catches the
  `ImportError`, or takes the finder's `None` for an answer, the run gets its verdict, the wrong one
  where the real run finds the module. The third review of disclosure on demand at scale found this
  in `scripts/ask_run.py`, which since asks for every such module before each round's runs (A2).
  `scripts/dyn_run.py`'s grader asks nothing, and its footprint and trace regimes are exposed. In
  `tests/test_ask_scale_review3.py` (`test_dyn_runs_grader_*`, on Python 3.13 and 3.9), regimes
  built by `write_regime` and graded as `dyn_run.py` grades (the records counted as the runner
  counts them, `undef_out` from `RepoTops` with the import roots and `unresolved`, and
  `analyze_dyn.has_signal` at the main tier) give the run its verdict, the wrong one: for a
  footprint whose run imported `mypkg` and listed `mypkg/venv` without importing from it (its files
  known to exist), and a caught import of `mypkg.venv.utils`, below `lib` (nothing logged) and in
  the root (`nomodule` alone); for a footprint whose run imported `pkg.venv` and listed `pkg/venv`
  (`utils.py` known to exist), in the root, and `PathFinder.find_spec`, `FileFinder.find_spec` or
  `imp.find_module` (on 3.9) of `pkg.venv.utils` (nothing logged); and for a trace regime whose
  trace listed `lib` (`mypkg` known only by name) and a caught `import mypkg` (nothing logged).
  The check of those fixes found the same below a directory a test puts on `sys.path` whose name
  has a dot (`vendor/attrs-21.4.0`, `pkg/venv/plugins.d`), which `ask.importable_path` took for no
  directory a run imports from (V3-C4): `scripts/ask_run.py` since asks for a path whose last part
  is a module's name in any directory, and `dyn_run.py`'s grader gives such a run its verdict, the
  wrong one, for a trace regime whose trace listed `vendor/attrs-21.4.0` (`vattr` known only by
  name) and a caught `import vattr` after the test put that directory on `sys.path` (nothing
  logged). `ghostrepo grade` reads no world and is exposed alike. Open: the cause is in the builder
  and the hooks, the frozen harness of the held-out sets.
* **Missing names past the 50 the runner reads.** The runner reads at most 50 missing names from a
  run's output (`runner.missing_names`), by kind (names, then names a module lacks, then names a
  class lacks, then missing modules), and stops once it holds 50: a missing module that the output
  reports after 50 names of the earlier kinds goes unread. Where those names are answered (a file of
  the tree defines them, or the owner said they are defined nowhere) and the failed import of the
  module logged nothing (below another import root) or only `nomodule` (any tier), the run gets its
  verdict, the wrong one where the real run finds the module. The check of the third review's fixes
  found this in `scripts/ask_run.py` (V3-C1), which since gives no verdict on a run whose names
  reach 50 (`ask.names_capped`; it has the names alone, and the last 3,000 characters of the
  output), and in `ghostrepo grade`, which since reads every name of the whole output.
  `scripts/dyn_run.py`'s grader reads the runner's 50: in `tests/test_ask_scale_review3.py`
  (`test_dyn_runs_grader_gives_a_verdict_on_a_run_whose_missing_module_comes_after_50_names`, on
  Python 3.13 and 3.9) a regime whose run prints 60 names a file of the regime defines, then fails
  to import a module the regime lacks, gets its verdict, and the same run without the names gets
  none. Open in `dyn_run.py`: the cause is the runner's cap, in the frozen harness.
* **Submodules imported by name.** `from M import N` of a submodule `M.N` that the reconstruction
  lacks fails with "cannot import name 'N' from 'M'", a missing name, and the hooks log the failed
  import (`nomodule`, any tier) only for a package directly in the root or `src`. Asked for the
  name, the owner finds no definition of it and says it is gone, and `runner.unresolved` takes a
  definition of a name `N` anywhere in the tree for an answer: either way the run got its verdict,
  the wrong one where the real repository has the module. The check of the third review's fixes
  found this in `scripts/ask_run.py` (V3-C7), which since asks for `M.N` as a module where the run's
  tree has the package `M` and neither it nor the reconstruction before the patch has a module `M.N`
  (`ask.submodules_missing`). `ghostrepo grade` does the same for a package below the root or `src`,
  the only import roots it knows: one below a directory a test puts on `sys.path` is still exposed
  there. `scripts/dyn_run.py`'s grader asks nothing: where no file of the regime defines `N`, the
  name is unresolved (`undef_out`) and the run gets no verdict, but where one does the run gets its
  verdict, the wrong one, below `lib` and in the root alike
  (`test_dyn_runs_grader_gives_a_verdict_on_from_import_of_a_submodule_whose_name_is_defined`, on
  Python 3.13 and 3.9). Open in `dyn_run.py`: the cause is in the runner's `unresolved` and the
  hooks, the frozen harness.
