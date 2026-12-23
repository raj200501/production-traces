"""Regression tests for a gap that code compiles without running it, whose consequence reaches a
test's outcome and whose record depended on what pytest prints (PMEAL/porespy in the held-out
run). numba compiled a function of the reconstruction whose body holds the filler, refused it
("Encountered unsupported exception constant <class 'sitecustomize.__GhostGap__'>", the filler's
line quoted further down its message) and never ran it. The hooks' numba compile check was never
applied: porespy's python_files = *.py has pytest's assertion rewriter load every module itself,
numba's among them, ahead of the hooks' finder. And the runner reads a gap's exception from the
output only as far as pytest prints it: with --tb=line, the first line of the message."""

import os
import shutil
import subprocess
import sys

import pytest

from _pythons import find_python39
from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo
from ghostrepo.runner import SIGNAL_MAIN, lost_records

# what the runner passes (runner.TaskEnv._run_tests), without --no-header (pytest < 6 lacks it)
PYTEST = ["-m", "pytest", "-rA", "--tb=line", "-p", "no:cacheprovider", "-W", "ignore::DeprecationWarning"]

# A compiler that reads a function's bytecode and never runs it, as numba does: it refuses an
# exception class it does not know. The first line of its message names a pipeline step; the line
# it refused is quoted further down (read through linecache, as numba's error highlighting does).
FAKE_JIT = {"fastjit/__init__.py": (
    "import builtins, dis, linecache\n"
    "class UnsupportedError(Exception):\n"
    "    pass\n"
    "def njit(f):\n"
    "    def compiled(*args):\n"
    "        co = f.__code__\n"
    "        line = co.co_firstlineno\n"
    "        for ins in dis.get_instructions(co):\n"
    "            k = getattr(ins, 'line_number', ins.starts_line)\n"
    "            line = line if k is None else k\n"
    "            if ins.opname != 'LOAD_GLOBAL':\n"
    "                continue\n"
    "            v = f.__globals__.get(ins.argval, getattr(builtins, ins.argval, None))\n"
    "            if isinstance(v, type) and issubclass(v, BaseException) and v.__module__ != 'builtins':\n"
    "                raise UnsupportedError(\n"
    "                    'Failed in nopython mode pipeline (step: nopython rewrites)\\n'\n"
    "                    'Encountered unsupported exception constant %r\\n\\nFile \"%s\", line %d:\\n%s'\n"
    "                    % (v, co.co_filename, line, linecache.getline(co.co_filename, line)))\n"
    "        return f(*args)\n"
    "    return compiled\n")}

# pkg/k.py: line 6 was never witnessed. Line 13 runs the compiled function at import.
K_SRC = ("from fastjit import njit\n"   # 1
         "\n"                          # 2
         "\n"                          # 3
         "@njit\n"                     # 4
         "def scale(x):\n"             # 5
         "    y = x * 2\n"             # 6 (hidden)
         "    return y\n"              # 7
         "\n"                          # 8
         "\n"                          # 9
         "def safe_scale(x):\n"        # 10
         "    \"\"\"\n"                # 11
         "    >>> safe_scale(2)\n"     # 12
         "    4\n"                     # 13
         "    \"\"\"\n"                # 14
         "    try:\n"                  # 15
         "        return scale(x)\n"   # 16
         "    except Exception:\n"     # 17
         "        return x * 2\n")     # 18


def _setup(tmp_path, srcs, hidden, library, files=None):
    """A reconstruction of the modules ``srcs`` ({path: source}) without the lines ``hidden``
    ({path: line numbers}), ``library`` beside it (not part of it), and ``files`` written whole
    into it (the verifier: tests, pytest configuration)."""
    root, site, lib = tmp_path / "root", tmp_path / "site", tmp_path / "lib"
    site.mkdir(parents=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    lines, lengths = {}, {}
    for p, src in srcs.items():
        rl = src.split("\n")[:-1]
        lines[p] = {k: t for k, t in enumerate(rl, 1) if k not in hidden.get(p, ())}
        lengths[p] = len(rl)
    # (numba looks for its configuration file in the working directory: known missing, as a
    # footprint's run finds it, so that its probe is no gap, test_fix12r2_probes)
    GhostRepo.from_world(lines, lengths, set(lines), known_absent={".numba_config.yaml"}).write(str(root))
    for p, text in list(library.items()) + list((files or {}).items()):
        f = (lib if p in library else root) / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    log = tmp_path / "hits.log"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV", "PYTEST_"))}
    env.update(GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log), PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=os.pathsep.join([str(site), str(root), str(lib)]))
    return root, log, env


def _run(py, root, log, env, *args):
    """pytest's output and the run's records as runner.TaskEnv._run_tests counts them: the hit
    log's, then what the output shows that it lacks (runner.lost_records), paths relative to root."""
    if log.exists():
        log.unlink()
    p = subprocess.run([py, *PYTEST, *args], cwd=root, env=env, capture_output=True, text=True, timeout=600)
    out = p.stdout + p.stderr
    recs = [h for h in log.read_text().split("\n") if h] if log.exists() else []
    recs += [k + " " + w for k, w in lost_records(out, {r.split(" ", 1)[0] for r in recs})]
    rr = os.path.realpath(root) + os.sep
    return out, [r.replace(rr, "").replace(str(root) + os.sep, "") for r in recs]


# pytest's own lookup while it collects fixtures: before 8.4, pytest asks every attribute of a test
# module for _pytestfixturefunction, and a partial module the test module imports logs that lookup as
# undef (in a task environment with such a pytest the grader then abstains; the audit installs a
# task's pytest as of the task's date, 8.3.2 at the latest). Which pytest uv's cache gives the 3.9
# environment varies, and what these cases test does not depend on it.
PYTEST_PROBE = "._pytestfixturefunction"


def _main(recs):
    """The main-tier records, less pytest's fixture probe (PYTEST_PROBE)."""
    return [r for r in recs if r.split(" ", 1)[0] in SIGNAL_MAIN
            and not (r.startswith("undef ") and r.endswith(PYTEST_PROBE))]


def _k_run(tmp_path, py, files, *args):
    root, log, env = _setup(tmp_path, {"pkg/__init__.py": "\n", "pkg/k.py": K_SRC}, {"pkg/k.py": {6}}, FAKE_JIT,
                            files)
    assert "raise __GhostGap__(6)" in (root / "pkg" / "k.py").read_text().split("\n")[5]
    return _run(py, root, log, env, *args)


# What of a failure pytest prints depends on its --tb style and its version: with --tb=line, pytest
# before 9 prints the crash line, the first line of the message, and pytest 9 the message too; with
# --tb=no, none of it. The record may depend on neither.
TB = pytest.mark.parametrize("tb", ["--tb=line", "--tb=no"])


@TB
def test_a_test_failing_on_a_compile_error_that_quotes_the_filler_logs_the_gap(tmp_path, py, tb):
    # only the compile error knows the filler was refused, and fastjit is no compiler the hooks know
    out, recs = _k_run(tmp_path, py, {"test_k.py": "from pkg import k\n\ndef test_scale():\n    assert k.scale(2) == 4\n"},
                       tb, "test_k.py")
    assert "FAILED test_k.py::test_scale" in out, out
    assert tb == "--tb=line" or "__GhostGap__(6)" not in out, out
    assert _main(recs) == ["gap pkg/k.py:6"], (recs, out)


@TB
def test_a_collection_error_that_quotes_the_filler_logs_the_gap(tmp_path, py, tb):
    # the module that collection imports runs the compiled function at import
    files = {"test_c.py": "from pkg import k\n\nONE = k.scale(1)\n\ndef test_one():\n    assert ONE == 2\n"}
    out, recs = _k_run(tmp_path, py, files, tb, "test_c.py")
    assert "ERROR test_c.py" in out, out
    assert tb == "--tb=line" or "__GhostGap__(6)" not in out, out
    assert _main(recs) == ["gap pkg/k.py:6"], (recs, out)


@TB
def test_a_doctest_failing_on_a_compile_error_that_quotes_the_filler_logs_the_gap(tmp_path, py, tb):
    # doctest catches the example's exception and pytest reports doctest's own: the compile error
    # is in its exc_info (porespy runs with --doctest-modules)
    src = K_SRC.replace("    >>> safe_scale(2)\n    4\n", "    >>> scale(2)\n    4\n")
    root, log, env = _setup(tmp_path, {"pkg/__init__.py": "\n", "pkg/k.py": src}, {"pkg/k.py": {6}}, FAKE_JIT)
    out, recs = _run(py, root, log, env, tb, "--doctest-modules", "pkg/k.py")
    assert "FAILED pkg/k.py::pkg.k.safe_scale" in out, out
    assert tb == "--tb=line" or "__GhostGap__(6)" not in out, out
    # named on the command line, the module is collected as a test module too: pytest looks up its
    # pytestmark, setup_module and the like, which a hidden line of a partial module without static
    # facts may bind (logged as undefined; see test_fix12_compiled_gap_review.py)
    assert [r for r in _main(recs) if not r.startswith("undef pkg/k.py.")] == ["gap pkg/k.py:6"], (recs, out)


def test_an_exception_the_filler_raised_or_one_that_quotes_none_adds_no_record(tmp_path, py):
    # a gap that ran was logged when its exception was made; a failure that quotes no filler is
    # the program's own
    files = {"test_r.py": ("from pkg import m\n\n"
                           "def test_ran():\n    m.g()\n\n"
                           "def test_wrapped():\n    try:\n        m.g()\n    except BaseException as ex:\n"
                           "        raise RuntimeError('wrapped') from ex\n\n"
                           "def test_other():\n    raise ValueError('__GhostGap__ is in builtins')\n")}
    src = "def g():\n    x = 1\n    return x\n"
    root, log, env = _setup(tmp_path, {"pkg/__init__.py": "\n", "pkg/m.py": src}, {"pkg/m.py": {2}}, {}, files)
    out, recs = _run(py, root, log, env, "test_r.py")
    assert out.count("FAILED test_r.py::") == 3, out
    assert _main(recs) == ["gap pkg/m.py:2", "gap pkg/m.py:2"], (recs, out)


def test_an_exception_whose_message_reaches_a_gap_is_checked_without_changing_the_run(tmp_path, py):
    # the check asks for the message as pytest does, running the program's code again: a gap that
    # code reaches is the program's (logged), and never pytest's internal error
    src = "class Odd(Exception):\n    def __str__(self):\n        return 'odd'\n"
    files = {"test_s.py": "from pkg.e import Odd\n\ndef test_odd():\n    raise Odd()\n"}
    root, log, env = _setup(tmp_path, {"pkg/__init__.py": "\n", "pkg/e.py": src}, {"pkg/e.py": {3}}, {}, files)
    out, recs = _run(py, root, log, env, "test_s.py")
    assert "FAILED test_s.py::test_odd" in out and "INTERNALERROR" not in out, out
    assert set(_main(recs)) == {"gap pkg/e.py:3"}, (recs, out)


# numba's one entry to a function's bytecode (numba.core.bytecode), reduced to what the hook uses,
# and an assert that shows whether pytest rewrote the module
FAKE_NUMBA = {"numba/__init__.py": "", "numba/core/__init__.py": "",
              "numba/core/bytecode.py": ("class FunctionIdentity:\n"
                                         "    @classmethod\n"
                                         "    def from_function(cls, pyfunc):\n"
                                         "        self = cls()\n"
                                         "        self.func = pyfunc\n"
                                         "        self.code = pyfunc.__code__\n"
                                         "        return self\n"
                                         "\n"
                                         "def asserts(x):\n"
                                         "    assert x == 2\n")}
KERNELS = "def known(x):\n    return x + 1\n\ndef hidden(x):\n    x = x * 2\n    return x\n"


def _rewritten_numba(tmp_path, py, *args):
    # python_files = *.py: pytest's assertion rewriter loads every module, numba's among them. The
    # program catches what the compile raises: only the compile check can log the gap
    files = {"pytest.ini": "[pytest]\npython_files = *.py\n",
             "test_n.py": ("import numba.core.bytecode as bc\nfrom pkg import kernels\n\n"
                           "def test_compiled():\n"
                           "    try:\n"
                           "        bc.asserts(1)\n"
                           "    except AssertionError as ex:\n"
                           "        assert '1 == 2' in str(ex)  # rewritten by pytest\n"
                           "    for f in (kernels.known, kernels.hidden):\n"
                           "        try:\n"
                           "            bc.FunctionIdentity.from_function(f)\n"
                           "        except Exception:\n"
                           "            pass\n")}
    root, log, env = _setup(tmp_path, {"pkg/__init__.py": "\n", "pkg/kernels.py": KERNELS}, {"pkg/kernels.py": {5}},
                            FAKE_NUMBA, files)
    out, recs = _run(py, root, log, env, *args, "test_n.py")
    assert "PASSED test_n.py::test_compiled" in out or "1 passed" in out, out
    return recs


def test_numba_loaded_by_pytests_assertion_rewriter_still_has_its_compiles_checked(tmp_path, py):
    assert _main(_rewritten_numba(tmp_path, py)) == ["gap pkg/kernels.py:5"]


def _venv(where, *specs):
    """A CPython 3.9 virtual environment with ``specs`` installed by uv from its cache (nothing is
    downloaded), as a task's; skips the test where there is none."""
    py39, why = find_python39()
    uv = os.environ.get("GHOST_UV") or shutil.which("uv")
    if not py39 or not uv:
        pytest.skip(why or "no uv")
    env = {k: v for k, v in os.environ.items()
           if k not in ("UV_MANAGED_PYTHON", "UV_NO_MANAGED_PYTHON", "UV_PYTHON_PREFERENCE")}
    vpy = os.path.join(where, "venv", "bin", "python")
    for cmd in ([uv, "venv", "-q", "--python", py39, os.path.join(where, "venv")],
                [uv, "pip", "install", "-q", "--offline", "--python", vpy, *specs]):
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=env)
        if p.returncode:
            pytest.skip(f"{' '.join(specs)} not in uv's cache: {p.stderr.strip()[-200:]}")
    return vpy


@pytest.fixture(scope="session")
def old_pytest(tmp_path_factory):
    # pytest before 5 loads what it rewrites through find_module and load_module
    return _venv(str(tmp_path_factory.mktemp("oldpytest")), "pytest==4.6.5")


def test_with_a_pytest_before_5_both_checks_hold(tmp_path, old_pytest):
    # (its rewriter reads the partial module through py.error, a read of data: datagap)
    assert "gap pkg/kernels.py:5" in _main(_rewritten_numba(tmp_path / "n", old_pytest))
    # (its fixture parsing asks a module the test module imported for _pytestfixturefunction: undef)
    out, recs = _k_run(tmp_path / "k", old_pytest, {"test_k.py": "from pkg.k import scale\n\ndef test_scale():\n"
                                                                 "    assert scale(2) == 4\n"}, "test_k.py")
    assert "__GhostGap__(6)" not in out and _main(recs) == ["gap pkg/k.py:6"], (recs, out)
    files = {"test_c.py": "from pkg import k\n\nONE = k.scale(1)\n\ndef test_one():\n    assert ONE == 2\n"}
    out, recs = _k_run(tmp_path / "c", old_pytest, files, "--tb=no", "test_c.py")
    assert "__GhostGap__(6)" not in out and _main(recs) == ["gap pkg/k.py:6"], (recs, out)


@pytest.fixture(scope="session")
def numba_py(tmp_path_factory):
    """An interpreter with numba and pytest: this one, else a CPython 3.9 environment as porespy's
    (numba 0.60), else the test is skipped."""
    if subprocess.run([sys.executable, "-c", "import numba"], capture_output=True).returncode == 0:
        return sys.executable
    return _venv(str(tmp_path_factory.mktemp("numba")), "pytest>=8", "numba")


NJIT_SRC = K_SRC.replace("from fastjit import njit", "from numba import njit")


@pytest.mark.parametrize("test", ["test_scale", "test_safe_scale"])
def test_a_real_njit_function_holding_the_filler_logs_the_gap(tmp_path, numba_py, test):
    # as porespy's _snows.py under its pytest.ini; test_safe_scale passes, its program having
    # caught the compile error
    files = {"pytest.ini": "[pytest]\npython_files = *.py\n",
             "test_j.py": ("from pkg import k\n\ndef test_scale():\n    assert k.scale(2) == 4\n\n"
                           "def test_safe_scale():\n    assert k.safe_scale(2) == 4\n")}
    root, log, env = _setup(tmp_path, {"pkg/__init__.py": "\n", "pkg/k.py": NJIT_SRC}, {"pkg/k.py": {6}}, {}, files)
    out, recs = _run(numba_py, root, log, env, "test_j.py::" + test)
    assert ("FAILED" if test == "test_scale" else "PASSED") + " test_j.py::" + test in out, out
    assert "__GhostGap__(6)" not in out, out
    # y, which the hidden line binds, is a global of the reconstruction's code, looked up in the
    # partial module as running it would (with the default python_files too)
    assert _main(recs) == ["undef pkg/k.py:y", "gap pkg/k.py:6"], (recs, out)
