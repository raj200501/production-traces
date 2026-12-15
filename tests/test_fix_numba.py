"""Regression tests for code read without being run: a compiler of bytecode (numba) or a reader of
source (inspect, a linter) gets the reconstruction's filler in place of the real code, and the
filler never runs to log it (scikit-hep/vector and PyCQA/flake8-bugbear in the audit)."""

import json
import os
import subprocess
import sys

import pytest

from ghostrepo.ghost import KNOWN_SIDECAR, PARTIAL_DATA_MANIFEST, SITECUSTOMIZE, GhostRepo, apply_patch_edits
from ghostrepo.scope import scope_facts

_PY39 = "/root/.local/share/uv/python/cpython-3.9-linux-x86_64-gnu/bin/python3.9"
PYS = [sys.executable] + ([_PY39] if os.path.exists(_PY39) else [])

# numba's one entry to a function's bytecode (numba.core.bytecode), reduced to what the hook uses
FAKE_NUMBA_BYTECODE = (
    "class FunctionIdentity:\n"
    "    @classmethod\n"
    "    def from_function(cls, pyfunc):\n"
    "        self = cls()\n"
    "        self.func = pyfunc\n"
    "        self.code = pyfunc.__code__\n"
    "        return self\n")


@pytest.fixture(params=PYS, ids=lambda p: os.path.basename(p))
def py(request):
    return request.param


def _setup(tmp_path, lines, lengths, **world):
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir(parents=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    GhostRepo.from_world(lines, lengths, set(lines), **world).write(str(root))
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root), str(tmp_path / "lib")]),
               PYTHONDONTWRITEBYTECODE="1")
    return root, log, env


def _hits(log):
    return [h for h in log.read_text().split("\n") if h] if log.exists() else []


def _library(tmp_path, files):
    for p, text in files.items():
        f = tmp_path / "lib" / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)


def test_numba_compiling_filler_is_a_gap_and_a_global_it_lacks_is_undefined(tmp_path, py):
    # line 5 (in hidden's body) and line 10 (SCALE = 2) were never witnessed. Python never runs
    # what numba compiles, so only the compile can log: the filler at line 5 never compiles, and
    # numba looks SCALE up in the module's globals, bypassing the partial module's builtins
    lines = {"pkg/__init__.py": {1: ""},
             "pkg/kernels.py": {1: "def known(x):", 2: "    return x + 1", 3: "", 4: "def hidden(x):",
                                6: "    return x", 7: "", 8: "def scaled(x):", 9: "    return x * SCALE"}}
    root, log, env = _setup(tmp_path, lines, {"pkg/__init__.py": 1, "pkg/kernels.py": 10})
    _library(tmp_path, {"numba/__init__.py": "", "numba/core/__init__.py": "",
                        "numba/core/bytecode.py": FAKE_NUMBA_BYTECODE})
    (root / "t.py").write_text(
        "from numba.core.bytecode import FunctionIdentity\n"
        "from pkg import kernels\n"
        "for f in (kernels.known, kernels.hidden, kernels.scaled, kernels.hidden):\n"
        "    assert FunctionIdentity.from_function(f).func is f\n")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True)
    hits = _hits(log)
    assert len(hits) == 2 and hits[1] == "undef pkg/kernels.py:SCALE", hits
    kind, path, line = hits[0].replace(":", " ").split(" ")
    assert kind == "gap" and os.path.realpath(path) == os.path.realpath(root / "pkg" / "kernels.py"), hits
    assert "__GhostGap__" in (root / "pkg" / "kernels.py").read_text().split("\n")[int(line) - 1]


def test_source_handed_to_the_program_is_a_data_gap_where_the_reconstruction_lacks_a_line(tmp_path, py):
    # line 5, in g, was never witnessed. A source compiler (torch.jit.script, taichi) gets g's
    # source through inspect, a linter reads the file through tokenize.open: both are data reads.
    # Source display is not: linecache (tracebacks), and inspect called by a tool (pytest).
    lines = {"pkg/__init__.py": {1: ""},
             "pkg/m.py": {1: "def f():", 2: "    return 1", 3: "", 4: "def g():", 6: "    return 2"}}
    root, log, env = _setup(tmp_path, lines, {"pkg/__init__.py": 1, "pkg/m.py": 6})
    _library(tmp_path, {"_pytest/__init__.py": "",
                        "_pytest/show.py": "import inspect\ndef show(obj):\n    return inspect.getsource(obj)\n"})
    (root / "t.py").write_text(
        "import inspect, linecache, tokenize\n"
        "from _pytest.show import show\n"
        "from pkg import m\n"
        "assert inspect.getsource(m.f) == 'def f():\\n    return 1\\n'\n"
        "linecache.getline(m.__file__, 5)\n"
        "show(m.g)\n"
        "inspect.getsource(m.g)\n"
        "with tokenize.open(m.__file__) as fh:\n"
        "    fh.read()\n")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True)
    assert _hits(log) == ["datagap %s:5" % os.path.realpath(root / "pkg" / "m.py"), "datagap pkg/m.py"], _hits(log)


def test_a_linter_run_as_a_script_logs_its_read_of_the_reconstruction(tmp_path, py):
    # bugbear's selfclean test: flake8, a script whose Python inherits the hooks, reads the
    # package's own source through tokenize.open and reports the filler's lines
    lines = {"pkg/__init__.py": {1: ""}, "pkg/m.py": {1: "def g():", 3: "    return 2"}}
    root, log, env = _setup(tmp_path, lines, {"pkg/__init__.py": 1, "pkg/m.py": 3})
    lint = tmp_path / "lint"
    lint.write_text("#!%s\nimport sys, tokenize\nwith tokenize.open(sys.argv[1]) as fh:\n    fh.read()\n" % py)
    lint.chmod(0o755)
    (root / "t.py").write_text("import subprocess, sys\nsubprocess.run([sys.argv[1], 'pkg/m.py'], check=True)\n")
    subprocess.run([py, "t.py", str(lint)], cwd=root, env=env, check=True)
    assert "datagap pkg/m.py" in _hits(log), _hits(log)


def _rel_hits(log, root):
    return [h.replace(os.path.realpath(root) + os.sep, "").replace(str(root) + os.sep, "") for h in _hits(log)]


# typeguard 4's @typechecked, reduced to its read: instrument(f) parses the whole module's source
# and compiles f alone from that tree
FAKE_TYPEGUARD = {
    "typeguard/__init__.py": "from ._decorators import typechecked\n",
    "typeguard/_decorators.py": ("import inspect, sys\n"
                                 "def instrument(f):\n"
                                 "    return inspect.getsource(sys.modules[f.__module__])\n"
                                 "def typechecked(f):\n"
                                 "    instrument(f)\n"
                                 "    return f\n")}
TYPECHECKED = ("from typeguard import typechecked\n"  # 1
               "\n"
               "\n"
               "def make(flag):\n"                    # 4
               "    @typechecked\n"                   # 5
               "    def inner(x: int) -> int:\n"
               "        return x\n"
               "\n"
               "    def sibling(y):\n"                # 9
               "        z = y + 1\n"
               "        return z\n"
               "\n"
               "    if flag:\n"                       # 13
               "        k = 1\n"
               "    return inner\n"
               "\n"
               "\n"
               "def other(a):\n"                      # 18
               "    b = a * 2\n"
               "    return b\n")


def _typechecked(tmp_path, py, hidden, facts):
    rl = TYPECHECKED.split("\n")[:-1]
    lines = {"pkg/__init__.py": {1: ""}, "pkg/m.py": {k: t for k, t in enumerate(rl, 1) if k not in hidden}}
    root, log, env = _setup(tmp_path, lines, {"pkg/__init__.py": 1, "pkg/m.py": len(rl)},
                            facts={"pkg/m.py": scope_facts(TYPECHECKED)} if facts else None)
    _library(tmp_path, FAKE_TYPEGUARD)
    (root / "t.py").write_text("from pkg import m\ntry:\n    m.make(False)\nexcept BaseException:\n    pass\n")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True)
    return _rel_hits(log, root)


def test_a_function_compiled_alone_from_its_module_needs_only_the_scopes_around_it(tmp_path, py):
    # @typechecked reads the whole module and compiles the function alone: the other definitions'
    # bodies do not matter (spdx-tools), a hidden line of a scope around it does (a binding there
    # makes a name the function uses a closure's). Only the static facts tell the two apart.
    assert _typechecked(tmp_path / "a", py, {10, 11, 19, 20}, True) == []
    assert _typechecked(tmp_path / "b", py, {10, 11, 14, 19, 20}, True) == ["datagap pkg/m.py:14"]
    # without them the filler may also run into the hidden lines (they may be make's own)
    assert _typechecked(tmp_path / "c", py, {10, 11, 19, 20}, False)[0] == "datagap pkg/m.py:10"


COMMENTED = ("# Copyright 2021 Example Corp.\n"  # 1
             "import os\n"
             "\n"
             "\n"
             "# helpers\n"                       # 5
             "def sep():\n"
             "    return os.sep\n")


def test_comments_disclosed_blank_are_text_the_reconstruction_lacks(tmp_path, py):
    # a footprint discloses the comments between top-level statements as blank lines. With every
    # line known the module is built whole, yet a program reading it as text (a license header
    # check, pycodestyle, getsource of the module) reads blanks there
    rl = COMMENTED.split("\n")[:-1]
    lines = {"pkg/__init__.py": {1: ""}, "pkg/m.py": {k: ("" if k in (1, 5) else t) for k, t in enumerate(rl, 1)}}
    root, log, env = _setup(tmp_path, lines, {"pkg/__init__.py": 1, "pkg/m.py": 7}, withheld={"pkg/m.py": [1, 5]})
    assert "pkg/m.py" in (root / PARTIAL_DATA_MANIFEST).read_text().split()
    (root / "t.py").write_text(
        "import inspect, tokenize\n"
        "from pkg import m\n"
        "assert inspect.getsource(m.sep) == 'def sep():\\n    return os.sep\\n'\n"
        "assert not inspect.getsource(m).startswith('#')\n"
        "with tokenize.open(m.__file__) as fh:\n"
        "    fh.read()\n")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True)
    assert _rel_hits(log, root) == ["datagap pkg/m.py:1", "datagap pkg/m.py"]


def test_withheld_comments_move_with_a_patch(tmp_path):
    # the patch edits the text of a file known whole, and the knowledge of one known in part,
    # which is rebuilt: either way the blank stand-ins move with the lines around them
    f_src = "# Copyright\ndef f(x):\n    if x:\n        return 1\n    return 0\n"
    rl_m, rl_f = COMMENTED.split("\n")[:-1], f_src.split("\n")[:-1]
    lines = {"pkg/m.py": {k: ("" if k in (1, 5) else t) for k, t in enumerate(rl_m, 1)},
             "pkg/f.py": {k: ("" if k == 1 else t) for k, t in enumerate(rl_f, 1) if k != 4}}
    GhostRepo.from_world(lines, {"pkg/m.py": 7, "pkg/f.py": 5}, set(lines),
                         withheld={"pkg/m.py": [1, 5], "pkg/f.py": [1]}).write(str(tmp_path))
    patch = ("diff --git a/pkg/m.py b/pkg/m.py\n--- a/pkg/m.py\n+++ b/pkg/m.py\n@@ -1,2 +1,3 @@\n"
             " # Copyright 2021 Example Corp.\n import os\n+import sys\n"
             "diff --git a/pkg/f.py b/pkg/f.py\n--- a/pkg/f.py\n+++ b/pkg/f.py\n@@ -1,2 +1,3 @@\n"
             "+import os\n # Copyright\n def f(x):\n")
    apply_patch_edits(str(tmp_path), patch)
    known = json.loads((tmp_path / KNOWN_SIDECAR).read_text())
    assert known["pkg/m.py"] == {"total": 8, "withheld": [1, 6]}
    assert known["pkg/f.py"]["withheld"] == [2] and 5 not in known["pkg/f.py"]["kept"]
    assert {"pkg/m.py", "pkg/f.py"} <= set((tmp_path / PARTIAL_DATA_MANIFEST).read_text().split())
    assert (tmp_path / "pkg" / "m.py").read_text().split("\n")[:3] == ["", "import os", "import sys"]


def test_a_comment_any_world_shows_is_not_withheld_in_their_union():
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
    from dyn_run import union_worlds

    fp = {"lines": {"m.py": {1: "", 2: "import os"}}, "withheld": {"m.py": [1]}, "lengths": {"m.py": 2},
          "exists": {"m.py"}}
    trace = {"lines": {"m.py": {1: "# Copyright"}}, "lengths": {"m.py": 2}, "exists": {"m.py"}}
    for ws in ([fp, trace], [trace, fp]):
        u = union_worlds(ws)
        assert u["lines"]["m.py"] == {1: "# Copyright", 2: "import os"} and u["withheld"] == {}
    u = union_worlds([fp, fp])
    assert u["lines"]["m.py"][1] == "" and u["withheld"] == {"m.py": {1}}


def test_the_owner_shows_the_comments_of_a_file_a_program_reads_as_text(tmp_path):
    from ghostrepo.ask import Oracle, disclose
    from ghostrepo.cli import _world_json, load_world_extra

    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "m.py").write_text(COMMENTED)
    real_lines = {"pkg/m.py": COMMENTED.split("\n")[:-1]}
    o = Oracle(str(tmp_path), ["pkg/m.py"])
    world = {"lines": {}, "lengths": {}, "exists": set()}
    disclose(world, o, [("line", "pkg/m.py", 7)], real_lines, lambda p: False)
    # the function, and the lines between statements blank: the comments among them withheld
    assert world["lines"]["pkg/m.py"][1] == "" and world["withheld"] == {"pkg/m.py": {1, 5}}
    f = tmp_path / "world.json"
    f.write_text(json.dumps(_world_json(world["lines"], world["lengths"], world["exists"],
                                        {"withheld": world["withheld"]})))
    assert load_world_extra(str(f))["withheld"] == {"pkg/m.py": {1, 5}}
    # a read of the module's text stopped at a withheld line: the owner shows its comments
    got = disclose(world, o, [("line", "pkg/m.py", 1)], real_lines, lambda p: False)
    assert world["withheld"] == {} and got["shown"]["pkg/m.py"] == [1, 2, 5]
    assert world["lines"]["pkg/m.py"][5] == "# helpers"


def test_a_repositorys_own_numba_is_both_reconstructed_and_checked(tmp_path, py):
    # the numba repository's numba/core/bytecode.py: the partial loader logs the name its hidden
    # line binds, and what it compiles is still checked
    bc = FAKE_NUMBA_BYTECODE + "LIMIT = 3\ndef limit():\n    return LIMIT\n"
    rl = bc.split("\n")[:-1]
    lines = {"numba/__init__.py": {1: ""}, "numba/core/__init__.py": {1: ""},
             "numba/core/bytecode.py": {k: t for k, t in enumerate(rl, 1) if t != "LIMIT = 3"},
             "pkg/__init__.py": {1: ""}, "pkg/kernels.py": {1: "def hidden(x):", 3: "    return x"}}
    root, log, env = _setup(tmp_path, lines, {"numba/__init__.py": 1, "numba/core/__init__.py": 1,
                                              "numba/core/bytecode.py": len(rl), "pkg/__init__.py": 1,
                                              "pkg/kernels.py": 3})
    (root / "t.py").write_text(
        "from numba.core import bytecode\n"
        "from pkg import kernels\n"
        "bytecode.FunctionIdentity.from_function(kernels.hidden)\n"
        "try:\n"
        "    bytecode.limit()\n"
        "except NameError:\n"
        "    pass\n")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True)
    hits = _rel_hits(log, root)
    assert len(hits) == 2 and hits[0].startswith("gap pkg/kernels.py:"), hits
    assert hits[1] == "undef numba/core/bytecode.py:LIMIT", hits


M_PARTIAL = {"pkg/__init__.py": {1: ""}, "pkg/m.py": {1: "def f():", 2: "    return 1", 3: "", 4: "def g():",
                                                     6: "    return 2"}}


def test_a_program_reading_a_module_through_its_loader_reads_data(tmp_path, py):
    # loader.get_source (as sphinx's ModuleAnalyzer reads a module) and pkgutil.get_data read in
    # the import system's frames; the import itself, which compiles what it reads, does not count
    root, log, env = _setup(tmp_path, M_PARTIAL, {"pkg/__init__.py": 1, "pkg/m.py": 6})
    (root / "t.py").write_text("import pkgutil\n"
                               "from pkg import m\n"
                               "m.__loader__.get_source('pkg.m')\n"
                               "pkgutil.get_data('pkg', 'm.py')\n")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True)
    assert _hits(log) == ["datagap pkg/m.py", "datagap pkg/m.py"], _hits(log)


def test_the_patched_getsourcelines_pickles_as_the_real_one(tmp_path, py):
    # pickle sends a function by reference (multiprocessing does), so it must answer to its name
    root, log, env = _setup(tmp_path, M_PARTIAL, {"pkg/__init__.py": 1, "pkg/m.py": 6})
    (root / "t.py").write_text("import inspect, pickle\n"
                               "assert inspect.getsourcelines.__code__.co_filename.endswith('sitecustomize.py')\n"
                               "assert pickle.loads(pickle.dumps(inspect.getsourcelines)) is inspect.getsourcelines\n")
    subprocess.run([py, "t.py"], cwd=root, env=env, check=True)


CLASS_PICK = ("import sys\n"
              "if sys.version_info < (3, 0):\n"
              "    class Config:\n"                   # 3
              "        mode = 'legacy'\n"
              "else:\n"
              "    class Config:\n"
              "        mode = 'modern'\n")


def test_a_class_found_by_name_may_be_one_the_reconstruction_lacks(tmp_path, py):
    # before 3.13 inspect finds a class by its qualname in the module text, the first one: here in
    # the branch not taken, which the trace never saw. From 3.13 it goes by the defining line
    rl = CLASS_PICK.split("\n")[:-1]
    lines = {"pkg/__init__.py": {1: ""}, "pkg/m.py": {k: t for k, t in enumerate(rl, 1) if k not in (3, 4)}}
    for sub, facts in (("facts", {"pkg/m.py": scope_facts(CLASS_PICK)}), ("nofacts", None)):
        root, log, env = _setup(tmp_path / sub, lines, {"pkg/__init__.py": 1, "pkg/m.py": 7}, facts=facts)
        (root / "t.py").write_text("import inspect, sys\n"
                                   "from pkg import m\n"
                                   "assert inspect.getsource(m.Config).split()[-1] == \"'modern'\"\n"
                                   "print(sys.version_info >= (3, 13))\n")
        out = subprocess.run([py, "t.py"], cwd=root, env=env, check=True, capture_output=True, text=True).stdout
        assert _rel_hits(log, root) == ([] if out.strip() == "True" else ["datagap pkg/m.py:3"]), sub
