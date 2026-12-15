"""Regression tests for code read without being run: a compiler of bytecode (numba) or a reader of
source (inspect, a linter) gets the reconstruction's filler in place of the real code, and the
filler never runs to log it (scikit-hep/vector and PyCQA/flake8-bugbear in the audit)."""

import os
import subprocess
import sys

import pytest

from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo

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


def _setup(tmp_path, lines, lengths):
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    GhostRepo.from_world(lines, lengths, set(lines)).write(str(root))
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
