"""Regression tests for what a review of how the hooks compose found: with each other, and with the
programs they watch. In each case a run that touched nothing the reconstruction lacks behaved
otherwise than the real one (a test's mock saw the hooks' own calls, and in the real run too; a
warning named the loader; an import needed a working directory; a copy recursed; a protocol or a
finder of the program saw the hooks; os.stat stopped looking like itself; the footprint changed
the run), or a run that touched something unknown was quiet on one Python and loud on the other.

Each case runs on the tasks' Python (3.9) and on this one, as runner.TaskEnv.run_tests runs it:
"bare" is the real tree without hooks (what the repository does), "real" the real tree with the
hooks a real run has, "ghost" the reconstruction."""

import json
import os
import subprocess
import sys

import pytest

from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, write_unknown_inits
from ghostrepo.runner import SIGNAL_MAIN, SITE_EXTRA, TaskEnv
from ghostrepo.scope import scope_facts

_PY39 = "/root/.local/share/uv/python/cpython-3.9-linux-x86_64-gnu/bin/python3.9"
PYS = [sys.executable] + ([_PY39] if os.path.exists(_PY39) else [])


@pytest.fixture(params=PYS, ids=lambda p: os.path.basename(p))
def py(request):
    return request.param


def _world(tmp_path, files, hidden=None, whole=(), exists=(), facts=True):
    """The real tree of ``files`` and its reconstruction, which never saw the lines ``hidden``
    names, holds the files of ``whole`` as the build copies tests in, and knows the paths of
    ``exists`` exist; with the hooks (SITECUSTOMIZE and SITE_EXTRA) in a site directory. Returns
    {"bare" | "real" | "ghost": (root, environment)}."""
    real, ghost, site = tmp_path / "real", tmp_path / "ghost", tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE + SITE_EXTRA)
    lines, lengths = {}, {}
    for p, src in files.items():
        (real / p).parent.mkdir(parents=True, exist_ok=True)
        (real / p).write_text(src)
        if p in whole:
            continue
        ls = src.split("\n")
        if ls[-1] == "":
            ls = ls[:-1]
        lines[p] = {i + 1: t for i, t in enumerate(ls) if i + 1 not in (hidden or {}).get(p, ())}
        lengths[p] = len(ls)
    fx = {p: scope_facts(files[p]) for p in lines if p.endswith(".py")} if facts else None
    GhostRepo.from_world(lines, lengths, set(lines) | set(exists), facts=fx).write(str(ghost))
    for p in whole:
        (ghost / p).parent.mkdir(parents=True, exist_ok=True)
        (ghost / p).write_text(files[p])
    write_unknown_inits(str(ghost))
    base = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "GHOST_", "VIRTUAL_ENV"))}
    base.update(PYTHONDONTWRITEBYTECODE="1", PYTHONHASHSEED="0")

    def hooked(root, log):
        return dict(base, PYTHONPATH=os.pathsep.join([str(site), str(root)]), GHOST_ROOT=str(root),
                    GHOST_HIT_LOG=str(tmp_path / log))
    return {"bare": (real, dict(base, PYTHONPATH=str(real))),
            "real": (real, hooked(real, "real_hits.log")),
            "ghost": (ghost, dict(hooked(ghost, "hits.log"), GHOST_FORBID=str(real)))}


def _run(py, where, script, *args, cwd=None):
    """What the script printed last, as JSON."""
    root, env = where
    (root / "t.py").write_text(script)
    r = subprocess.run([py, str(root / "t.py"), *args], cwd=str(cwd or root), env=env,
                       capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr[-3000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def _hits(tmp_path, log="hits.log"):
    """The records logged since the last call, paths relative to the reconstruction."""
    f = tmp_path / log
    if not f.exists():
        return []
    recs = f.read_text(errors="replace").splitlines()
    f.unlink()
    return [r.replace(str(tmp_path / "ghost") + os.sep, "") for r in recs]


def _main(recs):
    return [r for r in recs if r.split(" ", 1)[0] in SIGNAL_MAIN]


PARTIAL = "X = 1\n\n\ndef f():\n    return X\n"  # with line 2 hidden: a partial module

# --- R4: the hooks worked through the live os and os.path, which a test's mock replaces ---------

TOOLS = ("import os\n"
         "import subprocess\n"
         "\n"
         "\n"
         "def run_tool(cfg):\n"
         "    subprocess.run(['true'], check=True)\n"
         "    return os.path.isfile(cfg)\n")
COUNTS = r'''
import json, os, subprocess
from unittest import mock
import pkg.mod  # a partial module: every hook is in place
from pkg import tools
out = {}
for target, what, action in (
        ("os.path.isfile", "subprocess.run(['true'])", lambda: subprocess.run(["true"])),
        ("os.read", "subprocess.run(['true'])", lambda: subprocess.run(["true"])),
        ("os.path.realpath", "subprocess.run(['true'])", lambda: subprocess.run(["true"])),
        ("os.getcwd", "open('data.txt')", lambda: open("data.txt").close()),
        ("os.path.realpath", "open('data.txt')", lambda: open("data.txt").close()),
        ("os.path.isdir", "os.listdir('tests/data')", lambda: os.listdir("tests/data")),
        ("os.path.realpath", "os.listdir('/')", lambda: os.listdir("/")),
        ("os.getcwd", "os.path.exists('nope.cfg')", lambda: os.path.exists("nope.cfg")),
        ("os.path.realpath", "import json.tool", lambda: __import__("json.tool"))):
    with mock.patch(target, wraps=eval(target)) as m:
        action()
    out[target + " during " + what] = m.call_count
# the code under test calls isfile once, and the test scripts that answer
with mock.patch("os.path.isfile", side_effect=[True]):
    try:
        out["run_tool, its isfile scripted"] = tools.run_tool("setup.cfg")
    except BaseException as ex:
        out["run_tool, its isfile scripted"] = type(ex).__name__
print(json.dumps(out))
'''


def test_a_mock_of_os_sees_only_the_calls_of_the_program(tmp_path, py):
    # mock.patch("os.path.isfile", wraps=... or side_effect=...) and the like saw the hooks' own
    # calls: the probe, open, list and import hooks' in the reconstruction, and in the real run
    # too the child hook's, which looked for the script a subprocess runs (14 isfile calls for
    # subprocess.run(["true"]), so a side_effect list was used up before the code under test ran)
    files = {"pkg/__init__.py": "", "pkg/mod.py": PARTIAL, "pkg/tools.py": TOOLS,
             "tests/data/a/x.txt": "x\n", "tests/data/b.txt": "b\n", "data.txt": "hello\n"}
    w = _world(tmp_path, files, {"pkg/mod.py": {2}}, whole=("tests/data/a/x.txt", "tests/data/b.txt"))
    bare = _run(py, w["bare"], COUNTS)
    assert bare["run_tool, its isfile scripted"] is True
    assert _run(py, w["real"], COUNTS) == bare
    assert _run(py, w["ghost"], COUNTS) == bare


def test_a_mock_of_os_does_not_change_what_the_hooks_log(tmp_path, py):
    # listing a directory the reconstruction holds only in part is a gap; with os.path.isdir
    # mocked to answer False, the list hook took the directory for a file and logged nothing
    files = {"pkg/__init__.py": "", "pkg/plugins/__init__.py": "", "pkg/plugins/a.py": "A = 1\n"}
    w = _world(tmp_path, files)
    (tmp_path / "real" / "pkg" / "plugins" / "b.py").write_text("B = 2\n")  # the trace never saw it
    script = ("import json, os\n"
              "from unittest import mock\n"
              "with mock.patch('os.path.isdir', return_value=False):\n"
              "    print(json.dumps(sorted(n for n in os.listdir('pkg/plugins') if n.endswith('.py'))))\n")
    assert _run(py, w["real"], script) == ["__init__.py", "a.py", "b.py"]
    assert _run(py, w["ghost"], script) == ["__init__.py", "a.py"]
    assert _main(_hits(tmp_path)) == ["dirgap pkg/plugins"]


def test_the_real_run_reads_none_of_the_scripts_it_starts(tmp_path, py):
    # the child hook reads the first line of a script a run starts, to tell a Python one, and in
    # the real checkout it did too: a verifier footprint (dyn_run's, on the real checkout) then
    # counted bin/tool.sh as a file the tests read
    w = _world(tmp_path, {"pkg/__init__.py": "", "bin/tool.sh": "#!/bin/sh\nexit 0\n"})
    os.chmod(tmp_path / "real" / "bin" / "tool.sh", 0o755)
    root, env = w["real"]
    log = tmp_path / "open.log"
    footprint = (root, dict(env, GHOST_OPEN_LOG=str(log)))
    script = ("import json, subprocess\n"
              "open('pkg/__init__.py').close()\n"
              "print(json.dumps(subprocess.run(['bin/tool.sh']).returncode))\n")
    assert _run(py, footprint, script) == 0
    recs = TaskEnv.open_records(str(log))
    assert "pkg/__init__.py" in recs and not [r for r in recs if "bin/" in r]


# --- R5: the note on a base that a hidden class statement subclasses joined a Protocol's members --

PROTO = ("from typing import Protocol, runtime_checkable\n"
         "\n"
         "\n"
         "@runtime_checkable\n"
         "class Runner(Protocol):\n"
         "    def run(self):\n"
         "        ...\n"
         "\n"
         "\n"
         "class Impl(Runner):\n"
         "    def run(self):\n"
         "        return 'impl'\n"
         "\n"
         "\n"
         "@runtime_checkable\n"
         "class NamedRunner(Runner, Protocol):\n"
         "    def name(self):\n"
         "        ...\n")


def test_a_hidden_subclass_of_a_protocol_leaves_its_members_alone(tmp_path, py):
    # typing takes every name in a protocol's __dict__ for a member: with the note on Runner,
    # __subclasses__ was one, no duck has it, and isinstance answered False with nothing logged
    # (on 3.9 against Runner and NamedRunner, on 3.12+ against NamedRunner, made after the note)
    w = _world(tmp_path, {"pkg/__init__.py": "", "pkg/proto.py": PROTO}, {"pkg/proto.py": {10, 11, 12}})
    script = ("import json\n"
              "from pkg.proto import Runner, NamedRunner\n"
              "class Duck:\n"
              "    def run(self):\n"
              "        return 'quack'\n"
              "    def name(self):\n"
              "        return 'duck'\n"
              "print(json.dumps([isinstance(Duck(), Runner), isinstance(Duck(), NamedRunner)]))\n")
    assert _run(py, w["real"], script) == [True, True]
    assert _run(py, w["ghost"], script) == [True, True]
    assert _main(_hits(tmp_path)) == []


# --- R6: isinstance() against an ABC was judged by abc's frame, not by the caller's -------------

MODELS = ("import abc\n"
          "\n"
          "\n"
          "class Field(abc.ABC):\n"
          "    def __init__(self, default=0):\n"
          "        self.default = default\n"
          "\n"
          "\n"
          "class Plain:\n"
          "    pass\n"
          "\n"
          "\n"
          "class Model:\n"
          "    name = 'm'\n"
          "    size = Field.register(type('IntField', (), {}))()\n"
          "    other = 1\n"
          "\n"
          "\n"
          "def fields_of(cls, kind):\n"
          "    return sorted(k for k, v in vars(cls).items() if isinstance(v, kind))\n")
SCAN = ("def scan(cls, kind):\n"
        "    return sorted(k for k, v in vars(cls).items() if isinstance(v, kind))\n"
        "SRC = 'def scan_str(cls, kind):\\n    return sorted(k for k, v in vars(cls).items() if isinstance(v, kind))\\n'\n"
        "ns = {}\n"
        "exec(compile(SRC, '<string>', 'exec'), ns)\n"
        "scan_str = ns['scan_str']\n")
FIELDS = r'''
import json, sys
from pkg.models import Model, Field, Plain, fields_of
import scanlib
out = {}
for who, fn in (("repository", fields_of), ("library", scanlib.scan), ("<string>", scanlib.scan_str)):
    for name, kind in (("abc", Field), ("plain", Plain)):
        try:
            out[who + " " + name] = fn(Model, kind)
        except BaseException as ex:
            out[who + " " + name] = type(ex).__name__
print(json.dumps(out))
'''


def test_isinstance_of_a_stand_in_is_judged_by_its_caller_on_every_python(tmp_path, py):
    # the repository's own isinstance() on a stand-in is a gap and a library's is answered with
    # the stand-in's class (a known hole). Against an ABC the frame that asks for the class is
    # abc's __instancecheck__: on 3.9 a file outside the root (taken for a library, silently
    # wrong), on 3.11+ "<frozen abc>", which counted as the repository's own code whenever the
    # working directory was the root (a library's check became a gap, but only there)
    w = _world(tmp_path, {"pkg/__init__.py": "", "pkg/models.py": MODELS}, {"pkg/models.py": {15}})
    lib, elsewhere = tmp_path / "lib", tmp_path / "elsewhere"
    lib.mkdir()
    elsewhere.mkdir()
    (lib / "scanlib.py").write_text(SCAN)
    for where in ("real", "ghost"):
        root, env = w[where]
        w[where] = (root, dict(env, PYTHONPATH=env["PYTHONPATH"] + os.pathsep + str(lib)))
    real = _run(py, w["real"], FIELDS)
    assert real == {"repository abc": ["size"], "repository plain": [], "library abc": ["size"],
                    "library plain": [], "<string> abc": ["size"], "<string> plain": []}
    for cwd in (None, elsewhere):
        assert _run(py, w["ghost"], FIELDS, cwd=cwd) == dict(
            real, **{"repository abc": "__GhostGap__", "repository plain": "__GhostGap__",
                     "library abc": [], "<string> abc": []})
        assert sorted(set(_main(_hits(tmp_path)))) == ["gap pkg/models.py:15"]


# --- R1: the partial loader's frame stood between a module's warning and its importer -----------

OLD = ("import warnings\n"
       "\n"
       "warnings.warn('pkg.old is deprecated; use pkg.new', DeprecationWarning, stacklevel=2)\n"
       "\n"
       "\n"
       "def helper():\n"
       "    return 41 + 1\n")
WARNS = r'''
import json, sys, warnings
out = {}
with warnings.catch_warnings(record=True) as rec:
    warnings.simplefilter("always")
    import pkg.old
out["where"] = [rec[0].filename.rsplit("/", 1)[-1], rec[0].lineno] if rec else None
for m in [m for m in sys.modules if m.startswith("pkg")]:
    del sys.modules[m]
# a project's filters: warnings are errors, but for the deprecation its own shim's user triggers
warnings.resetwarnings()
warnings.simplefilter("error")
warnings.filterwarnings("ignore", category=DeprecationWarning, module=r"pkg\.user")
try:
    import pkg.user
    out["import pkg.user"] = pkg.user.answer()
except BaseException as ex:
    out["import pkg.user"] = type(ex).__name__
print(json.dumps(out))
'''


@pytest.mark.parametrize("facts", [True, False], ids=["facts", "nofacts"])
def test_a_partial_module_warning_at_import_names_its_importer(tmp_path, py, facts):
    # warnings.warn(..., stacklevel=2) in a partial module named sitecustomize.py (the loader's
    # exec_module), so a filter keyed on the importer's module stopped matching
    files = {"pkg/__init__.py": "", "pkg/old.py": OLD,
             "pkg/user.py": "from pkg import old\n\n\ndef answer():\n    return old.helper()\n"}
    w = _world(tmp_path, files, {"pkg/old.py": {4}}, facts=facts)
    expect = {"where": ["t.py", 6], "import pkg.user": 42}
    assert _run(py, w["real"], WARNS) == expect
    assert _run(py, w["ghost"], WARNS) == expect


# --- R2: the patch loader (inspect's in a reconstruction) recursed when copied ------------------

COPIES = r'''
import copy, inspect, json, pickle
import pkg.mod
out = {"loader": type(inspect.__spec__.loader).__name__}
for name, fn in (("copy.copy(inspect.__loader__)", lambda: copy.copy(inspect.__loader__)),
                 ("copy.deepcopy(inspect.__spec__)", lambda: copy.deepcopy(inspect.__spec__)),
                 ("pickle round trip of inspect.__spec__", lambda: pickle.loads(pickle.dumps(inspect.__spec__)))):
    try:
        out[name] = "ok " + type(fn()).__name__
    except BaseException as ex:
        out[name] = type(ex).__name__
print(json.dumps(out))
'''


def test_the_loader_of_a_patched_standard_module_copies_and_pickles(tmp_path, py):
    w = _world(tmp_path, {"pkg/__init__.py": "", "pkg/mod.py": PARTIAL}, {"pkg/mod.py": {2}})
    real, ghost = _run(py, w["real"], COPIES), _run(py, w["ghost"], COPIES)
    assert ghost.pop("loader") == "_GhostPatchLoader"  # the case: the hooks patch inspect
    real.pop("loader")
    assert ghost == dict(real, **{"copy.copy(inspect.__loader__)": "ok _GhostPatchLoader"})
    assert real == {"copy.copy(inspect.__loader__)": "ok SourceFileLoader",
                    "copy.deepcopy(inspect.__spec__)": "ok ModuleSpec",
                    "pickle round trip of inspect.__spec__": "ok ModuleSpec"}


# --- R3: the partial finder took a built-in module's origin for a path ---------------------------

NO_CWD = r'''
import json, os, tempfile
import pkg.mod
d = tempfile.mkdtemp()
os.chdir(d)
os.rmdir(d)  # a test that removes the directory it is still in
out = {}
for name in ("csv", "queue", "pickle", "hashlib"):
    try:
        __import__(name)
        out[name] = "ok"
    except BaseException as ex:
        out[name] = type(ex).__name__
print(json.dumps(out))
'''


def test_a_built_in_module_imports_without_a_working_directory(tmp_path, py):
    # realpath("built-in") asks for the working directory: once it was gone, importing _csv,
    # _queue, _pickle or _hashlib raised FileNotFoundError, in the reconstruction only
    w = _world(tmp_path, {"pkg/__init__.py": "", "pkg/mod.py": PARTIAL}, {"pkg/mod.py": {2}})
    ok = dict.fromkeys(("csv", "queue", "pickle", "hashlib"), "ok")
    assert _run(py, w["real"], NO_CWD) == ok
    assert _run(py, w["ghost"], NO_CWD) == ok


# --- R9: the partial finder asked the finders the import system asks anyway ---------------------

ASKED = r'''
import json, sys
import pkg.mod
class Recorder:
    def __init__(self):
        self.asked = []
    def find_spec(self, name, path=None, target=None):
        self.asked.append(name)
        return None
rec = Recorder()
sys.meta_path.insert(0, rec)
import colorsys     # the standard library's, not imported yet
import pkg.extra    # the repository's
try:
    import no_such_module_xyz
except ImportError:
    pass
print(json.dumps(rec.asked))
'''


def test_a_finder_of_the_program_is_asked_once_per_import(tmp_path, py):
    files = {"pkg/__init__.py": "", "pkg/mod.py": PARTIAL, "pkg/extra.py": "Y = 2\n"}
    w = _world(tmp_path, files, {"pkg/mod.py": {2}})
    expect = ["colorsys", "pkg.extra", "no_such_module_xyz"]
    assert _run(py, w["real"], ASKED) == expect
    assert _run(py, w["ghost"], ASKED) == expect


# --- R7: os.stat, os.lstat and os.access, wrapped in a reconstruction, stopped looking like builtins

STAT = r'''
import copy, inspect, json, os, pickle, shutil, sys, tempfile
import pkg.mod
out = {}
def probe(name, fn):
    try:
        out[name] = repr(fn())
    except BaseException as ex:
        out[name] = "EXC " + type(ex).__name__ + ": " + str(ex)
probe("names", lambda: (os.stat.__name__, os.lstat.__qualname__, os.access.__module__))
probe("doc", lambda: os.stat.__doc__)
probe("isbuiltin, isroutine", lambda: (inspect.isbuiltin(os.stat), inspect.isroutine(os.lstat)))
probe("signature", lambda: str(inspect.signature(os.access)))
probe("pickle", lambda: [pickle.loads(pickle.dumps(os.stat, p)) is os.stat for p in range(pickle.HIGHEST_PROTOCOL + 1)])
probe("copy", lambda: (copy.copy(os.stat) is os.stat, copy.deepcopy(os.lstat) is os.lstat))
probe("os.stat()", lambda: os.stat())
probe("supports", lambda: (os.stat in os.supports_follow_symlinks, os.stat in os.supports_dir_fd,
                           os.lstat in os.supports_dir_fd, os.access in os.supports_dir_fd))
probe("rmtree is safe", lambda: shutil.rmtree.avoids_symlink_attacks)
def cleanup():
    names = []
    d = tempfile.mkdtemp()
    shutil.rmtree(os.path.join(d, "gone"), onerror=lambda func, path, exc: names.append(func.__name__))
    os.rmdir(d)
    return names
probe("rmtree's onerror names func", cleanup)
class Cache:
    stat = os.stat  # a builtin does not bind as a method
probe("in a class body", lambda: Cache().stat(sys.executable).st_size == os.stat(sys.executable).st_size)
print(json.dumps(out))
'''


def test_the_wrapped_stat_family_looks_like_the_builtins(tmp_path, py):
    # what still shows (see _GhostOsFunc): its type, and its frame in a traceback and against the
    # recursion limit
    w = _world(tmp_path, {"pkg/__init__.py": "", "pkg/mod.py": PARTIAL}, {"pkg/mod.py": {2}})
    real = _run(py, w["real"], STAT)
    assert real["names"] == repr(("stat", "lstat", "posix"))
    assert _run(py, w["ghost"], STAT) == real


# --- R8: the footprint (GHOST_OPEN_LOG) changed what the run does ---------------------------------

FOOTPRINT = r'''
import json, os, shutil
out = {}
def probe(name, fn):
    try:
        out[name] = repr(fn())
    except BaseException as ex:
        out[name] = "EXC " + type(ex).__name__ + ": " + str(ex)
name = b"caf\xe9.txt"  # a Latin-1 name, as a test of a file-handling library makes one
def make():
    with open(name, "wb") as fh:
        fh.write(b"x")
probe("create", make)
probe("exists", lambda: os.path.exists(os.fsdecode(name)))
probe("listed", lambda: os.fsdecode(name) in os.listdir("."))
probe("read", lambda: open(name, "rb").read())
probe("remove", lambda: os.remove(name))
probe("supports", lambda: (os.stat in os.supports_follow_symlinks, os.stat in os.supports_dir_fd,
                           os.stat in os.supports_fd))
probe("rmtree is safe", lambda: shutil.rmtree.avoids_symlink_attacks)
class Cache:
    stat = os.stat  # a builtin does not bind as a method
    def size(self, p):
        return self.stat(p).st_size
probe("in a class body", lambda: Cache().size("pkg/mod.py"))
print(json.dumps(out))
'''


def test_the_footprint_changes_nothing_the_run_does(tmp_path, py):
    # the open log was strict UTF-8, so its write raised out of open() for a name that is not;
    # os.stat became a plain function: out of os.supports_*, a method in a class body
    w = _world(tmp_path, {"pkg/__init__.py": "", "pkg/mod.py": "X = 1\n"})
    root, env = w["real"]
    log = tmp_path / "open.log"
    footprint = (root, dict(env, GHOST_OPEN_LOG=str(log), GHOST_TRACE_OUT=str(tmp_path / "trace.json")))
    bare = _run(py, w["bare"], FOOTPRINT)
    assert bare["create"] == "None" and bare["in a class body"] == "6"
    assert _run(py, footprint, FOOTPRINT) == bare
    recs = TaskEnv.open_records(str(log))
    assert os.fsdecode(b"caf\xe9.txt") in recs and "S pkg/mod.py" in recs


# --- P1: a probe of a missing path redid all its work each time ---------------------------------

PROBES = r'''
import json, os
import sitecustomize as sc
classified = []
absent = sc._ghost_absent
def counted(rel):
    classified.append(rel)
    return absent(rel)
sc._ghost_absent = counted
for _ in range(50):
    os.path.exists("nope.cfg")                          # missing under the root: noted once
    os.path.exists(os.path.join(os.getcwd(), "nope.cfg"))
    os.path.exists("/nonexistent-dir/x.cfg")            # outside the root
    os.path.exists("pkg/templates/a.txt")               # under a directory the run may make
os.makedirs("pkg/templates")
os.path.exists("pkg/templates/a.txt")                   # now in a real directory: not unknown
print(json.dumps({rel: classified.count(rel) for rel in sorted(set(classified))}))
'''


def test_a_path_probed_again_and_again_is_classified_once(tmp_path, py):
    # what a probe logs is settled once a path is outside the root, or noted, or not unknown,
    # unless it is under a directory known to exist that the run could make or remove: there
    # every probe asks again
    w = _world(tmp_path, {"pkg/__init__.py": ""}, exists={"pkg/templates"})
    assert _run(py, w["ghost"], PROBES) == {"nope.cfg": 1, "pkg/templates/a.txt": 51}
    assert _hits(tmp_path) == ["nofile nope.cfg", "pathgap pkg/templates", "nofile pkg/templates/a.txt"]
