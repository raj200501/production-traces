# Red team: where the soundness contract leaks

After the audit, agents were asked to break the soundness contract: find a run in which a
reconstruction behaves unlike the real repository while the hit log holds no main-tier signal. Each
file here is a self-contained reproduction. It does four things:

1. writes a small real repository;
2. builds its reconstruction the way the audit does (`GhostRepo.from_world` over the witnessed lines,
   static facts on, unknown `__init__.py` files listed);
3. runs the same driver in both trees;
4. prints one JSON line with both outcomes and the signals logged.

```
python redteam/classbody/override_resolves_via_mro.py [INTERPRETER]
```

The agents attacked two surfaces, class bodies and the file system, and ran out of budget before
their findings were cross-examined. Every repro in the next two sections was then re-run from this directory on Python
3.13, and on the tasks' Python 3.9 (`pytest_init_probe.py` with a site-packages directory that holds
pytest; the jinja2 cases only on 3.13). Each still shows a divergence with no main-tier signal (`"differs": true,
"main_hits": []`).

None of these holes is fixed in the harness that ran the audit. Since then, with static facts, every
class-level repro below logs a gap on both Pythons; the class-level cases that stay silent are listed
under Known holes in the [soundness contract](../docs/soundness.md#soundness-contract). The file-system fixes made since
are listed under [Fixes](#fixes). The one under [The harness's own hooks](#the-harnesss-own-hooks) was
found by the audit and is fixed.

## Class level

| repro | what diverges, with nothing logged | why | against the contract |
|---|---|---|---|
| `classbody/override_resolves_via_mro.py` | hidden methods that override an inherited name: `describe`, `__init__`, `__eq__`/`__hash__`, `__len__`, `__iter__`, `__enter__`/`__exit__`, an abstract method's implementation, `__init_subclass__`; a hidden `@abstractmethod` in a base | the lookup never misses: it finds the base class's definition or `object`'s | A1 says lookups of names a hidden line binds are logged (at module level at run time); these lookups succeed |
| `classbody/namespace_enumerated_not_looked_up.py` | hidden dataclass fields and `__post_init__`, Enum and Flag members, NamedTuple fields, `__slots__`, fields a metaclass collects, members of a runtime `Protocol` | the class machinery enumerates the namespace or its annotations; no name is looked up | as above |
| `classbody/class_attribute_miss_unlogged.py` | `hasattr` and `getattr(obj, name, default)` on a hidden method or a hidden class `__getattr__`; `copy.deepcopy` probing a hidden `__deepcopy__` | a missed attribute lookup on a class or an instance has no run-time hook; the check after the run counts it only when the error reaches the test output and no file of the reconstruction defines the name | these lookups miss, and nothing logs the miss |
| `classbody/hidden_definition_registers.py` | a hidden class or function whose creation registers it: `__init_subclass__` registries, `__subclasses__()` discovery, registering decorators, `singledispatchmethod.register` | creating a class or decorating a function is a side effect | an instance of A1 ("bind names and do nothing else"), and a frequent one |
| `classbody/stale_standin_consumed.py` | the stand-in for a class attribute whose last binding is hidden becomes a NamedTuple default, or is iterated as `__slots__` | the stand-in raises only when read as an attribute | a harness bug |

`scripts/redteam_classbody_prevalence.py` measures how often the shape occurs in the audit's 120
tasks; the results are in `results/redteam_classbody_prevalence.json`. It compares each
trajectory's witnessed lines with the real file.

Of the 4,178 trajectories that show part of a non-test Python file, **40%** show a class's header
line but hide a statement that binds a name at the top level of its body. That covers 81 of the 120
tasks. By kind:

| what the trajectory hides | share of those trajectories |
|---|---:|
| in a class whose header it shows: a protocol dunder other than `__init__` and `__new__` (`__eq__`, `__hash__`, `__len__`, ...) | 8.4% |
| in such a class: `__init__` | 6.5% |
| in such a class: a name a base class in the same file also defines | 3.9% |
| in such a class, if decorated: any binding | 4.3% |
| in such a class, if its namespace is enumerated (Enum, dataclass-like, NamedTuple and TypedDict, Protocol, model bases, metaclass keyword): a field | 0.8% |
| in such a class: `__getattr__` or `__getattribute__` | 0.8% |
| at module level: a whole function or class with a decorator that may register it (one not on a list of pure ones such as `property` or `dataclass`) | 5.0% |

These counts say how often the code shape occurs. They do not say how often it changes a verdict; the
audit measures that, and it counts only verdict changes that went unsignalled.

## Files and directories

| repro | what diverges, with nothing logged | why | against the contract |
|---|---|---|---|
| `filesystem/absent_path_probes.py` | `os.path.exists`/`isdir`/`isfile`/`getsize`, `os.stat`, `pathlib`, `glob`, `importlib.resources` and jinja2's loaders, on a path the trace never saw; listings of a directory the reconstruction lacks | `stat` raises no audit event and is not wrapped; the listing hook ignores directories that do not exist | an instance of A2: a wrapper on the `stat` family could see these, but none is installed. Only reads log (`nofile`, any tier) |
| `filesystem/lsname_paths_dropped.py` | a path an `ls` showed whose name has no extension (`templates/`, `VERSION`) is known to exist but is not created | `from_world` creates only names with an extension, and nothing makes the rest directories | a harness bug: the path is known to exist |
| `filesystem/nsinit_standin_no_file.py` | a package whose `__init__.py` is unknown has no `__file__`, and `importlib.resources` and `pkgutil.get_data` fail on it | the namespace stand-in logs missing names but not dunders | a harness bug |
| `filesystem/present_file_bytes.py` | a data file known to exist but never shown is written empty, so size probes read 0 and code that skips empty files never reads it; a file shown whole loses its carriage returns and gains a final newline | size probes are not reads; witnessed lines carry no line endings | a harness bug |
| `filesystem/pytest_init_probe.py` (needs pytest) | pytest imports a test in a package directory not named `tests/` as a top-level module when its `__init__.py` is unknown, and its relative import fails | pytest finds `__init__.py` with `Path.is_file`; the `nsinit` hook, fixed for nipype, sits in a meta-path finder that this import never reaches | a harness bug, a variant of a case the self-audit log lists as fixed |
| `filesystem/modes_links_manifests.py` | `os.access(..., X_OK)` on a script the trace showed whole, `os.path.islink` and `realpath` on a tracked link the trace read through, and a listing of a root known whole, which shows the `.ghost_*` manifests | a trace shows no modes and no links, so the script is written without its execute bit and the link as a plain file; the reconstruction keeps its manifests in its root | a harness bug, listed under Known holes in the [soundness contract](../docs/soundness.md#soundness-contract) (a verifier footprint's regimes copy the mode and link of every file its run touched) |

`modes_links_manifests.py` is not the red team's: it was added in `f62d526`, with the Known holes
entry on modes, links and the root's manifests, and run then on Python 3.13 and 3.9, where all three
cases answered otherwise than in the real checkout with nothing logged. It prints its JSON
indented, with `"differs"` the list of the probes that differ.

## The harness's own hooks

Not the red team's: the audit found this one (EZyRB's 12 silent false rejects), and it is fixed.
On the tasks' Python 3.9 the repro printed `"differs": true, "main_hits": []` before the fix and
prints `"differs": false` since; on Python 3.11.18, 3.12.3 and 3.13 it never diverged.

| repro | what diverged, with nothing logged | why | against the contract |
|---|---|---|---|
| `hooks/partial_builtins_read_raw.py` | code in a module with a hidden line pickles a bound method, a builtin method or an iterator with the C pickler (`pickle.dump`, `pickle.dumps`, `Pickler.dump`), or calls such an object's `__reduce_ex__`: `AttributeError: getattr` (`iter` or `reversed` for an iterator). `copy`, `joblib`, `multiprocessing` and `torch.save` run a frame of their own in between and were not affected | a partial module runs with a dict subclass as `__builtins__` that looks names up in the live builtins module, so that misses can be logged; CPython before 3.11.8 and 3.12.2 (3.9 and 3.10 included) reads `getattr`, `iter`, `reversed` and `__import__` of the running frame from the dict itself, which held only `__import__` | a harness bug: the hooks changed what the interpreter saw. Fixed: the dict holds a copy of the builtins, and `__import__` stays a trampoline that tests can patch |

A review of the fix, and probing a partial module's loader the same way, found more ways the hooks
show, each unlogged: the dict's copy of the builtins is taken when the module runs, dict methods it
does not override act on that copy, copies of the dict and of the loader were rebuilt without
`__init__`, the `__import__` trampoline is a frame of its own, and the loader's type is the
harness's. Those fixed since (`ea6ab98`, checked by `tests/test_fix_ezyrb.py`, no repro here) and
those still open are listed under Known holes in the [soundness contract](../docs/soundness.md#soundness-contract).

## Code readers

Not from the red team: the audit's silent errors in vector and flake8-bugbear, reduced to one repro.
On the audit's harness it shows `"differs": true, "main_hits": []`; the hooks now log all three
cases (`gap` for (a), `datagap` for (b) and (c)).

| repro | what diverges, with nothing logged | why | against the contract |
|---|---|---|---|
| `readers/code_read_not_run.py` (case (a) needs numba) | (a) numba compiling a function whose body the trace never saw; (b) a source compiler parsing it from `inspect.getsource`; (c) a linter reading the module through `tokenize.open` | the filler logs only when it runs; numba reads bytecode, and the open hook counted reads through `tokenize` and `linecache` (which `inspect` reads through) as source display | a harness bug: the filler stands for unknown code wherever it is read |

## Fixes

Each fix below costs coverage, and only a re-run of the audit can measure how much.

Made since the audit, for class bodies with static facts: a stand-in for every name only hidden
lines bind, which logs a gap on any use (attribute read, call, comparison, iteration, hashing); a log
when a decorator, a metaclass or a base's hook builds a class from a namespace in which a hidden line
binds a field; a log where a hidden definition that may register itself would run, and on a base
asked for its `__subclasses__()`.

Made since the audit, for the file system: `os.stat`, `os.lstat` and `os.access` are wrapped (and
pathlib's accessor on Python 3.9 and 3.10). A probe of a path the reconstruction lacks logs `nofile`
(any tier); since `39258f9`, a probe of one that the real repository may hold logs `datagap` (main
tier), and so does a listing of a missing directory that it may hold, as a read of such a path has
since `d7ac49e`; a probe, read, listing or run of a path known to exist but not written (`.ghost_unmade`:
names an `ls` showed without an extension, and directories only above them) logs `pathgap` (main
tier), and so does a probe, read, listing, run or other use of a path below a name with a dot known
only to exist (`.ghost_name_only`: written empty, it may be a directory, `changelog.d`). A namespace
stand-in logs `nsinit` when its `__file__`, `__cached__`, `spec.origin` or its loader's data is asked
for, and so does a probe of its unknown `__init__.py` (pytest's). With these, `lsname_paths_dropped`,
`nsinit_standin_no_file` and `pytest_init_probe` log at the main tier on both Pythons.
`absent_path_probes` logged `nofile` only; since `39258f9` its probes and listings log `datagap`
(main tier), and since `d7ac49e` its read does: the trace never listed `mypkg/`, so the real
repository may hold `mypkg/data` and `mypkg/templates`.

A path known to exist but not written exists after all once the build copies a file in below it (a
verifier's, a binary one, one the install wrote) or makes an empty directory the install made there.
Its other entries are as unknown as before: a missing path below it logs `pathgap`, unless the path
it is missing from is a directory the reconstruction has whole (`.ghost_complete_dirs`) or a regular
file. The hooks took such a path for whole before, so a tracked file the trace never saw there was
logged as `nofile` only. pytest >= 8 asks every entry of a directory it collects whether it is a
virtual environment (pytest 8.0.0 looks for activate scripts in a `bin/` below it; 8.3.2 and 8.4.2
look for a `pyvenv.cfg` or `conda-meta/history` below it): for an entry that neither leads to nor
lies under a path it was given, the probe is not logged, as its probe for an `__init__.py` already
was not.

A directory that an owner's answer to a listing request names (`ghostrepo/ask.py`'s `disclose`) is
made, with its own entries unknown (`open_dirs`): a missing path below it logs `pathgap`. The answer
named only the text files directly in the directory before, and the directory was then taken for
whole, so its listing lacked the directories in it, and a tracked file below one of them was logged
as `nofile` only.

Not yet made: `present_file_bytes` and `modes_links_manifests`. A file known to exist but never shown
is still written empty and its size probes read 0; a file shown whole still loses its carriage returns
and gains a final newline; a script a trace showed whole is still written without its execute bit and
a tracked link as a plain file (a verifier footprint's regimes copy the mode and link of every file
its run touched), and a listing of a root known whole still shows the `.ghost_*` manifests.
