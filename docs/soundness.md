# Soundness contract and known holes

Part of [Ghost repos](../README.md).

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
  ([Static facts](method.md#3-static-facts-what-hidden-lines-change-without-running)) are logged where they
  would run. A call whose result is only bound to a name (`email = Column()`) is not, so what the
  call does goes unlogged; the 11.1% under A3 counts neither it nor registering definitions.
* **A2**: files and modules not known to exist do not exist. A failed import of an unknown submodule
  of a package the reconstruction has, and a probe, read or listing of a path it lacks, are logged
  at the any tier (`nomodule`, `nofile`), and at the main tier only at or below a path known to
  exist that it does not make, below a name known only to exist, or below a directory whose entries
  are unknown (`pathgap`), and for the `__init__.py` of a package whose `__init__.py` is unknown
  (`nsinit`). Elsewhere a probe of a missing module file (`.py`) is not logged: an unknown module
  of the repository is caught only after the run
  ([Reward-fidelity audit](method.md#5-reward-fidelity-audit)). Listings of a directory the reconstruction
  has but does not know to be complete are logged at the main tier (see below). How often A2 fails
  is not measured.
* **A3**: hidden lines do not change the static meaning of witnessed code. Measured on the real
  repositories (`scripts/static_departures.py`): it fails in 7.5% of the audit tasks' trajectories with a partly seen Python
  file (11.1% counting hidden side effects at module and class level, which A1 covers); static facts
  make the loader enforce the real meaning.

**Known holes.** After the audit, agents were asked to find runs that diverge from the real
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
  [Reward fidelity](dev-audit.md#reward-fidelity)).
* **Paths through a file.** A trace can yield a malformed path that runs through a file. The builder
  takes any path with a child for a directory, so the file becomes a directory and imports of it fail
  with only an any-tier signal (ipopo, under [Reward fidelity](dev-audit.md#reward-fidelity)).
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
  logged at the any tier).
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
audit's sample. The fixes sketched in `redteam/README.md` cost coverage, and only a new audit can
measure how much.

A review of how the harness runs tests, before the held-out run, found eight more, and a review of
those fixes found eight more again; later reviews looked at how it takes patches, follows what a
run moves and reads the programs a test starts. What they found is fixed since but for what this
list names ([self-audit log](self-audit.md#self-audit-log)). What the fixes leave open:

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
