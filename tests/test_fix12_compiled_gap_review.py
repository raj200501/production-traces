"""Regression tests for the review of the change that logs a gap a compiler refuses
(``test_fix12_compiled_gap.py``). Each test of a finding fails on that change.

pytest's assertion rewriter finds and loads the modules it rewrites itself, from ahead of the hooks'
finders: python_files = *.py (porespy's pytest.ini) has it load every module the run imports, and it
loads a module registered for rewriting, a plugin and a module named on the command line too. The
change gave numba's module the patching loader there, but a partial module of the reconstruction
still went past the partial loader: a name a hidden line binds was looked up with nothing logged,
in plain code or by numba compiling a function; its static facts were not enforced, so a binding a
hidden line replaces was used; the stand-in for a definition the build gave up had no signature of
its own, and numba refused it with nothing logged; and a top-level import it loaded did not note
the directory on sys.path it searched first. In the real run the rewriter rewrites the module's
asserts: so it still does here.

And a doctest that documents the exception the real code raises, where a compiler refused the
filler with another exception, failed with the refusal's quote of the filler only in the doctest's
output (DocTestFailure.got), which was not read."""

import os
import subprocess

import pytest

from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, write_unknown_inits
from ghostrepo.scope import scope_facts
from test_fix12_compiled_gap import FAKE_JIT, K_SRC, PYTEST, _main, _run  # noqa: E402
from test_fix12_compiled_gap import numba_py, old_pytest  # noqa: E402,F401 (fixtures)


def _ghost(tmp_path, real, hidden, library=None, files=None, stale=None, facts=False, dirs=()):
    """As ``test_fix12_compiled_gap._setup``: a reconstruction of the modules ``real`` ({path:
    source}) without the lines ``hidden`` ({path: line numbers}), with the lines ``stale`` ({path:
    {line: text}}) as a trace saw them in an older version, the modules' static facts if ``facts``,
    and the directories ``dirs`` known to exist; ``library`` beside it, ``files`` written whole into
    it (the verifier: tests, pytest configuration)."""
    root, site, lib = tmp_path / "root", tmp_path / "site", tmp_path / "lib"
    site.mkdir(parents=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    lines, lengths = {}, {}
    for p, src in real.items():
        rl = src.split("\n")[:-1]
        lines[p] = {k: t for k, t in enumerate(rl, 1) if k not in hidden.get(p, ())}
        lines[p].update((stale or {}).get(p, {}))
        lengths[p] = len(rl)
    fx = {p: scope_facts(src) for p, src in real.items()} if facts else None
    # (numba's configuration file known missing, as in that _setup)
    GhostRepo.from_world(lines, lengths, set(lines), dirs_exist=set(dirs), facts=fx,
                         known_absent={".numba_config.yaml"}).write(str(root))
    if dirs:
        write_unknown_inits(str(root))
    library = library or {}
    for p, text in list(library.items()) + list((files or {}).items()):
        f = (lib if p in library else root) / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    log = tmp_path / "hits.log"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV", "PYTEST_"))}
    env.update(GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log), PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=os.pathsep.join([str(site), str(root), str(lib)]))
    return root, log, env


def _real(py, tmp_path, real, library=None, files=None, *args):
    """pytest's output in the real tree (``real`` and ``files`` whole, ``library`` beside it), without
    the hooks."""
    root, lib = tmp_path / "real", tmp_path / "real_lib"
    for base, items in ((root, list(real.items()) + list((files or {}).items())), (lib, list((library or {}).items()))):
        for p, text in items:
            (base / p).parent.mkdir(parents=True, exist_ok=True)
            (base / p).write_text(text)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV", "PYTEST_", "GHOST_"))}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=os.pathsep.join([str(root), str(lib)]))
    p = subprocess.run([py, *PYTEST, *args], cwd=root, env=env, capture_output=True, text=True, timeout=600)
    return p.stdout + p.stderr


# --- a partial module that pytest's assertion rewriter loads ----------------------------------------

PY_FILES = {"pytest.ini": "[pytest]\npython_files = *.py\n"}  # porespy's: the rewriter loads every module
REGISTERED = {"conftest.py": "import pytest\n\npytest.register_assert_rewrite('pkg')\n"}

# pkg/k.py: line 3 never witnessed. pytest rewrites check's assert in the real run.
UNDEF = ("import math\n"            # 1
         "\n"                       # 2
         "FACTOR = 2\n"             # 3 (hidden)
         "\n"                       # 4
         "\n"                       # 5
         "def scale(x):\n"          # 6
         "    return x * FACTOR\n"  # 7
         "\n"                       # 8
         "\n"                       # 9
         "def check(x):\n"          # 10
         "    assert x == 3\n")     # 11
REWRITTEN = ("def test_rewritten():\n    with pytest.raises(AssertionError) as e:\n        k.check(1)\n"
             "    assert 'assert 1 == 3' in str(e.value)\n")


@pytest.mark.parametrize("config", [PY_FILES, REGISTERED], ids=["python_files", "registered"])
def test_a_partial_module_pytest_rewrites_logs_a_name_a_hidden_line_binds(tmp_path, py, config):
    real = {"pkg/__init__.py": "\n", "pkg/k.py": UNDEF}
    files = dict(config, **{"test_k.py": "import pytest\nfrom pkg import k\n\n"
                                         "def test_scale():\n    assert k.scale(2) == 4\n\n" + REWRITTEN})
    out = _real(py, tmp_path, real, {}, files, "test_k.py")
    assert "PASSED test_k.py::test_scale" in out and "PASSED test_k.py::test_rewritten" in out, out
    root, log, env = _ghost(tmp_path, real, {"pkg/k.py": {3}}, files=files)
    out, recs = _run(py, root, log, env, "test_k.py")
    assert "FAILED test_k.py::test_scale" in out and "PASSED test_k.py::test_rewritten" in out, out
    assert _main(recs) == ["undef pkg/k.py:FACTOR"], (recs, out)


# pkg/m.py: X's last binding (line 3) never witnessed, its first one is
STALE = ("X = 1\n"             # 1
         "\n"                  # 2
         "X = 2\n"             # 3 (hidden)
         "\n"                  # 4
         "\n"                  # 5
         "def check(x):\n"     # 6
         "    assert x == 3\n")  # 7


def test_a_partial_module_pytest_rewrites_has_its_static_facts_enforced(tmp_path, py):
    # the facts drop the stale binding (a lookup of X is logged), in code the partial loader
    # compiles itself, where the asserts are rewritten still
    real = {"pkg/__init__.py": "\n", "pkg/m.py": STALE}
    files = dict(PY_FILES, **{"test_m.py": "import pytest\nfrom pkg import m as k\n\n"
                                           "def test_x():\n    assert k.X == 2\n\n" + REWRITTEN})
    out = _real(py, tmp_path, real, {}, files, "test_m.py")
    assert "PASSED test_m.py::test_x" in out and "PASSED test_m.py::test_rewritten" in out, out
    root, log, env = _ghost(tmp_path, real, {"pkg/m.py": {3}}, files=files, facts=True)
    out, recs = _run(py, root, log, env, "test_m.py")
    assert "FAILED test_m.py::test_x" in out and "PASSED test_m.py::test_rewritten" in out, out
    assert _main(recs) == ["undef pkg/m.py.X"], (recs, out)


# pkg/m.py: line 4 never witnessed, and line 6 seen in an older version: the build gives h's
# definition up under the decorator it keeps (`def h(*a, **k): __ghost_gap_at__(__file__, 6)`),
# whose signature numba reads before it compiles anything
LOST = ("from numba import njit\n"  # 1
        "def h(x):\n"               # 2
        "    return 1\n"            # 3
        "    pass\n"                # 4 (hidden)
        "@njit\n"                   # 5
        "def h(x):\n"               # 6 (seen stale)
        "    return x * 2\n"        # 7
        "y = 1\n")                  # 8
# pkg/k.py: line 3 never witnessed; numba looks scale's global FACTOR up when it compiles it, and
# safe_scale's program catches what the compile raises
NJIT_UNDEF = UNDEF.replace("import math\n", "from numba import njit\n").replace(
    "def scale(x):\n", "@njit\ndef scale(x):\n").replace(
    "def check(x):\n    assert x == 3\n", "def safe_scale(x):\n    try:\n        return scale(x)\n"
                                          "    except Exception:\n        return x * 2\n")


@pytest.mark.parametrize("case", ["lost", "undef", "undef_caught"])
def test_a_function_numba_compiles_in_a_partial_module_pytest_rewrites_is_checked(tmp_path, numba_py, case):
    if case == "lost":
        real, hidden = {"pkg/__init__.py": "\n", "pkg/m.py": LOST}, {"pkg/m.py": {4}}
        stale = {"pkg/m.py": {6: "def h(x): +"}}
        test, want = "from pkg import m\n\ndef test_it():\n    assert m.h(2) == 4\n", ["gap pkg/m.py:6"]
    else:
        real, hidden, stale = {"pkg/__init__.py": "\n", "pkg/k.py": NJIT_UNDEF}, {"pkg/k.py": {3}}, None
        call = "k.scale(2)" if case == "undef" else "k.safe_scale(2)"
        test, want = f"from pkg import k\n\ndef test_it():\n    assert {call} == 4\n", ["undef pkg/k.py:FACTOR"]
    files = dict(PY_FILES, **{"test_n.py": test})
    assert "PASSED test_n.py::test_it" in _real(numba_py, tmp_path, real, {}, files, "test_n.py")
    root, log, env = _ghost(tmp_path, real, hidden, files=files, stale=stale)
    if case == "lost":
        assert "def h(*a, **k): __ghost_gap_at__(__file__, 6)" in (root / "pkg" / "m.py").read_text().split("\n")
    out, recs = _run(numba_py, root, log, env, "test_n.py")
    assert ("PASSED test_n.py::test_it" in out) == (case == "undef_caught"), out
    assert _main(recs) == want, (recs, out)


def test_with_a_pytest_before_5_a_partial_module_it_would_rewrite_is_left_to_the_partial_loader(tmp_path, old_pytest):
    # its rewriter compiles a module when it finds it: the module is loaded as with any other
    # python_files, its asserts not rewritten (it also logs a read of the module, as data)
    real = {"pkg/__init__.py": "\n", "pkg/k.py": UNDEF}
    files = dict(PY_FILES, **{"test_k.py": "from pkg import k\n\ndef test_scale():\n    assert k.scale(2) == 4\n"})
    root, log, env = _ghost(tmp_path, real, {"pkg/k.py": {3}}, files=files)
    out, recs = _run(old_pytest, root, log, env, "test_k.py")
    assert "FAILED test_k.py::test_scale" in out, out
    assert "undef pkg/k.py:FACTOR" in _main(recs), (recs, out)


# pkg puts scripts/, whose entries the reconstruction does not know, and other/ on sys.path: an
# import that finds tool in other/ searched scripts/ first, where the real tree has one
APPEND = ("import os, sys\n"
          "ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n"
          "sys.path += [os.path.join(ROOT, 'scripts'), os.path.join(ROOT, 'other')]\n")


def test_a_top_level_import_pytest_rewrites_notes_the_directory_on_sys_path_it_searched(tmp_path, py):
    real = {"pkg/__init__.py": APPEND, "other/__init__.py": "\n", "other/tool.py": "X = 1\n"}
    files = dict(PY_FILES, **{"test_t.py": "import pkg\nimport tool\n\ndef test_tool():\n    assert tool.X == 2\n"})
    out = _real(py, tmp_path, dict(real, **{"scripts/tool.py": "X = 2\n"}), {}, files, "test_t.py")
    assert "PASSED test_t.py::test_tool" in out, out
    root, log, env = _ghost(tmp_path, real, {}, files=files, dirs={"pkg", "other", "scripts"})
    assert (root / ".ghost_nsdirs").read_text().split() == ["scripts"]
    out, recs = _run(py, root, log, env, "test_t.py")
    assert "FAILED test_t.py::test_tool" in out, out
    assert _main(recs) == ["nsinit scripts"], (recs, out)


# --- a doctest's output ------------------------------------------------------------------------------

# the docstring documents the error the real scale raises for a bad argument
DOC_SRC = K_SRC.replace("    >>> safe_scale(2)\n    4\n",
                        "    >>> scale(None)\n    Traceback (most recent call last):\n"
                        "    TypeError: unsupported operand type(s) for *: 'NoneType' and 'int'\n")


@pytest.mark.parametrize("tb", ["--tb=line", "--tb=no"])
@pytest.mark.parametrize("arg", ["pkg", "pkg/k.py"], ids=["collected", "named"])
def test_a_doctest_that_documents_an_exception_and_gets_a_refusal_quoting_the_filler_logs_the_gap(
        tmp_path, py, tb, arg):
    # doctest reports the refusal (fastjit's) as a DocTestFailure, its traceback in got. With
    # static facts nothing else is unknown here (named, the module is one pytest rewrites)
    real = {"pkg/__init__.py": "\n", "pkg/k.py": DOC_SRC}
    assert DOC_SRC.split("\n")[5] == "    y = x * 2"
    out = _real(py, tmp_path, real, FAKE_JIT, {}, tb, "--doctest-modules", arg)
    assert "PASSED pkg/k.py::pkg.k.safe_scale" in out, out
    root, log, env = _ghost(tmp_path, real, {"pkg/k.py": {6}}, FAKE_JIT, facts=True)
    out, recs = _run(py, root, log, env, tb, "--doctest-modules", arg)
    assert "FAILED pkg/k.py::pkg.k.safe_scale" in out, out
    assert _main(recs) == ["gap pkg/k.py:6"], (recs, out)


def test_a_doctest_whose_output_shows_the_filler_raised_adds_no_record(tmp_path, py):
    # the gap ran (and was logged then): its line is quoted in got too
    src = DOC_SRC.replace("from fastjit import njit\n", "\n").replace("@njit\n", "\n")
    root, log, env = _ghost(tmp_path, {"pkg/__init__.py": "\n", "pkg/k.py": src}, {"pkg/k.py": {6}}, facts=True)
    out, recs = _run(py, root, log, env, "--doctest-modules", "pkg")
    assert "FAILED pkg/k.py::pkg.k.safe_scale" in out, out
    assert _main(recs) == ["gap pkg/k.py:6"], (recs, out)
