"""A definition the build gives up must neither vanish nor stand in where the real one would not
be: it is put back where the file can keep it, else a stand-in that logs is bound in its own
blocks (branch and class), as a function wherever classes look at their functions. A gap that the
indentation profile places outside every function needs no raise in one."""

import os
import subprocess
import sys

import pytest

from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, _mangled, build_python_file
from ghostrepo.scope import _indent_profile, scope_facts

_PY39 = "/root/.local/share/uv/python/cpython-3.9-linux-x86_64-gnu/bin/python3.9"
PYS = [sys.executable] + ([_PY39] if os.path.exists(_PY39) else [])


@pytest.fixture(params=PYS, ids=lambda p: os.path.basename(p))
def py(request):
    return request.param


def _rows(real: str) -> list[str]:
    return real.split("\n")[:-1]


def _world(tmp_path, files: dict, known: dict, facts: bool = False):
    """A reconstruction of the repository ``files`` (path -> text): the files in ``known`` (path ->
    witnessed lines) in part, with their static facts if ``facts``, the others whole."""
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir(parents=True, exist_ok=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    lines = {p: known.get(p) or {i + 1: t for i, t in enumerate(_rows(s))} for p, s in files.items()}
    lengths = {p: len(_rows(s)) for p, s in files.items()}
    fx = {p: scope_facts(files[p]) for p in known} if facts else None
    GhostRepo.from_world(lines, lengths, set(files), facts=fx).write(str(root))
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")
    return root, log, env


def _run(py, root, env, script, log=None):
    if log is not None:
        log.unlink(missing_ok=True)
    (root / "t.py").write_text(script)
    return subprocess.run([py, "t.py"], cwd=root, env=env, capture_output=True, text=True)


def _hits(log):
    return [h for h in log.read_text().split("\n") if h] if log.exists() else []


def _gap_at(log, where):
    return any(h.startswith("gap ") and h.endswith(where) for h in _hits(log))


def _known(real: str, hidden=(), stale=None) -> dict:
    out = {i + 1: t for i, t in enumerate(_rows(real)) if i + 1 not in hidden}
    out.update(stale or {})
    return out


# __init__ ends in an assignment; the hidden lines hold the next method. The profile shows that
# nothing hidden is in __init__'s body: the fill raised there all the same, and every A() logged.
INIT_TAIL = ("class A:\n"                      # 1
             "    def __init__(self, x):\n"    # 2
             "        self.x = x\n"            # 3
             "\n"                              # 4 hidden
             "    def two(self):\n"            # 5 hidden
             "        return 2\n"              # 6 hidden
             "\n"                              # 7
             "    def three(self):\n"          # 8
             "        return self.x + 2\n")    # 9


def test_a_gap_the_profile_puts_after_a_function_needs_no_raise_in_it(tmp_path, py):
    files = {"pkg/__init__.py": "", "pkg/m.py": INIT_TAIL}
    root, log, env = _world(tmp_path, files, {"pkg/m.py": _known(INIT_TAIL, {4, 5, 6})}, facts=True)
    r = _run(py, root, env, "from pkg.m import A\nprint(A(1).three())\n")
    assert r.stdout == "3\n" and not _hits(log), (r.stdout, r.stderr, _hits(log))
    # where the profile puts a hidden statement in __init__'s body, the fill still raises there
    deeper = INIT_TAIL.replace("\n\n    def two", "\n        self.y = 0\n    def two", 1)
    files = {"pkg/__init__.py": "", "pkg/m.py": deeper}
    root, log, env = _world(tmp_path / "deeper", files, {"pkg/m.py": _known(deeper, {4, 5, 6})}, facts=True)
    r = _run(py, root, env, "from pkg.m import A\nA(1)\n")
    assert "__GhostGap__" in r.stderr and _gap_at(log, "m.py:4"), (r.stderr, _hits(log))


# The closing line of a docstring holds a statement after ';'. The profile listed only where
# logical lines start, so the hidden statement looked like part of the docstring: skipped, silently.
SEMI = ("def f(log):\n"                        # 1
        "    \"\"\"Record a call.\n"           # 2
        "    The log is a list.\n"             # 3 hidden
        "    \"\"\"; log.append('called')\n"   # 4 hidden
        "    return len(log)\n")               # 5


def test_a_statement_after_a_semicolon_on_a_docstrings_last_line_is_in_the_profile(tmp_path, py):
    assert _indent_profile(SEMI) == [0, 4, -1, 4, 4]
    assert _indent_profile("x = (1,\n     2); y = 3\nz = 1;\n") == [0, 0, 0]
    files = {"pkg/__init__.py": "", "pkg/m.py": SEMI}
    root, log, env = _world(tmp_path, files, {"pkg/m.py": _known(SEMI, {3, 4})}, facts=True)
    r = _run(py, root, env, "from pkg.m import f\nprint(f([]))\n")
    assert r.returncode != 0 and _gap_at(log, "m.py:4"), (r.stdout, r.stderr, _hits(log))


# The repair of a file that does not compile gives up the start of the failing segment: here the
# def lines of g and h, for a stale view of g's last line. Without the stale line the file can
# keep them, so they are put back instead of standing in.
REPAIRED = {1: "class A:", 2: "    def f(self):", 3: "        return 1",  # 4 hidden
            5: "    def g(self):",
            6: "        return 2 +",    # stale: no longer the real line
            7: "    def h(self):", 8: "        return 3", 9: "", 10: "x = A().f()"}


def test_definition_lines_the_repair_gave_up_are_put_back(tmp_path, py):
    src, kind = build_python_file(dict(REPAIRED), 10)
    assert kind == "filled" and not build_python_file.last_lost
    assert {5, 7, 8} <= set(build_python_file.last_kept_lines) and 6 not in build_python_file.last_kept_lines
    files = {"pkg/__init__.py": "", "pkg/m.py": "\n" * 10}
    root, log, env = _world(tmp_path, files, {"pkg/m.py": dict(REPAIRED)})
    r = _run(py, root, env, "from pkg.m import A\nprint(A().h())\nA().g()\n")
    assert r.stdout == "3\n" and "__GhostGap__" in r.stderr, (r.stdout, r.stderr)
    assert _gap_at(log, "m.py:6"), _hits(log)


# The try/except ImportError fallback: the class in the except branch never runs where the import
# works. Bound at the end of the module, its stand-in replaced the imported class: an except
# clause naming it raised a TypeError, and nothing was logged.
FALLBACK = ("try:\n"                                                 # 1
            "    from concurrent.futures import TimeoutError\n"      # 2
            "except ImportError:\n"                                  # 3
            "    # Python 2 has no concurrent.futures\n"             # 4 hidden
            "    class TimeoutError(Exception):\n"                   # 5
            "        pass\n"                                         # 6
            "\n"                                                     # 7
            "\n"                                                     # 8
            "def wait(fn):\n"                                        # 9
            "    try:\n"                                             # 10
            "        return fn()\n"                                  # 11
            "    except TimeoutError:\n"                             # 12
            "        return 'timed out'\n")                          # 13


@pytest.mark.parametrize("stale", [{6: "        pass )"}, {5: "    class TimeoutError(Exception): +"}],
                         ids=["body_stale", "class_line_stale"])
def test_a_fallback_definition_stays_in_its_branch(tmp_path, py, stale):
    known = _known(FALLBACK, {4}, stale)
    src, kind = build_python_file(dict(known), 13)
    assert kind == "filled"
    if 5 in stale:  # given up for good: the stand-in is in the except branch, where the class was
        assert src.split("\n")[4] == "    TimeoutError = __ghost_deco__(__file__, 5)(None)"
    else:
        assert 5 in build_python_file.last_kept_lines
    files = {"pkg/__init__.py": "", "pkg/errors.py": FALLBACK}
    root, log, env = _world(tmp_path, files, {"pkg/errors.py": known})
    r = _run(py, root, env, "import concurrent.futures, pkg.errors as e\n"
                            "print(e.TimeoutError is concurrent.futures.TimeoutError)\n"
                            "def boom():\n"
                            "    raise concurrent.futures.TimeoutError()\n"
                            "print(e.wait(boom))\n")
    assert r.stdout == "True\ntimed out\n" and not _hits(log), (r.stdout, r.stderr, _hits(log))


# A method whose def line is a stale view, in classes that look at the functions in their body
# when they are created: a stand-in that raised on every use failed the import (an ABC probes
# __isabstractmethod__); a function raises only when called.
KINDS = {
    "plain": ("", "class K:", "K()"),
    "abc.ABC": ("import abc\n", "class K(abc.ABC):", "K()"),
    "Mapping": ("import collections.abc\n", "class K(collections.abc.Mapping):\n"
                "    def __getitem__(self, k): return 1\n    def __len__(self): return 1\n"
                "    def __iter__(self): return iter('a')", "K()"),
    "Protocol": ("import typing\n", "@typing.runtime_checkable\nclass P(typing.Protocol):\n"
                 "    def ping(self): ...\nclass K(P):", "K()"),
    "Enum": ("import enum\n", "class K(enum.Enum):\n    A = 1", "K.A"),
    "dataclass": ("import dataclasses\n", "@dataclasses.dataclass\nclass K:\n    x: int = 1", "K()"),
    "NamedTuple": ("import typing\n", "class K(typing.NamedTuple):\n    x: int = 1", "K()"),
}


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_a_method_given_up_is_a_function_its_class_can_inspect(tmp_path, py, kind):
    imp, head, make = KINDS[kind]
    real = (imp + "\n\n" + head + "\n"
            "    def first(self):\n"
            "        return 'first'\n"
            "\n"
            "    def second(self):\n"
            "        return 'second'\n")
    L = _rows(real).index("    def second(self):") + 1
    files = {"pkg/__init__.py": "", "pkg/m.py": real}
    known = _known(real, {L - 1}, {L: "    def second(self): +"})  # a stale view of the def line
    root, log, env = _world(tmp_path, files, {"pkg/m.py": known}, facts=True)
    r = _run(py, root, env, f"import pkg.m as m\nprint(m.{make}.first())\n")
    assert r.stdout == "first\n" and not _hits(log), (r.stdout, r.stderr, _hits(log))
    r = _run(py, root, env, f"import pkg.m as m\nm.{make}.second()\n", log)
    assert "__GhostGap__" in r.stderr and _gap_at(log, f"m.py:{L}"), (r.stderr, _hits(log))


# Definitions in a branch that does not run: the stand-in is bound only if the branch runs. At the
# end of the module (`try: Thing.b = ...`) it logged a data gap on every import; the else branch's
# def bound there replaced the if branch's function.
PLATFORM = ("import sys\n"                          # 1
            "\n"                                    # 2
            "\n"                                    # 3
            "if sys.platform == 'never':\n"         # 4
            "    class Thing:\n"                    # 5
            "        def a(self):\n"                # 6
            "            return 1\n"                # 7
            "\n"                                    # 8 hidden
            "        def b(self):\n"                # 9 (seen stale)
            "            return 2\n"                # 10
            "CONST = 5\n")                          # 11
COMPAT = ("import sys\n"                                             # 1
          "\n"                                                       # 2
          "if sys.version_info >= (3,):\n"                           # 3
          "    def to_text(b):\n"                                    # 4
          "        return b.decode('utf-8')\n"                       # 5
          "else:\n"                                                  # 6
          "    # Python 2\n"                                         # 7 hidden
          "    def to_text(b):\n"                                    # 8
          "        return unicode(b, 'utf-8')\n")                    # 9 (seen stale)


@pytest.mark.parametrize("facts", [True, False], ids=["facts", "nofacts"])
def test_a_definition_in_a_branch_that_does_not_run_stands_in_nowhere(tmp_path, py, facts):
    files = {"pkg/__init__.py": "", "pkg/plat.py": PLATFORM, "pkg/compat.py": COMPAT}
    known = {"pkg/plat.py": _known(PLATFORM, {8}, {9: "        def b(self): +"}),
             "pkg/compat.py": _known(COMPAT, {7}, {9: "        return unicode(b, 'utf-8') +"})}
    root, log, env = _world(tmp_path, files, known, facts=facts)
    r = _run(py, root, env, "import pkg.plat as p\nfrom pkg.compat import to_text\n"
                            "print(p.CONST, to_text(b'abc'))\n")
    assert r.stdout == "5 abc\n" and not _hits(log), (r.stdout, r.stderr, _hits(log))


# A private method given up in a class that a module statement follows directly. Bound at the end
# of the module as `Box.__flush`, the stand-in was not name-mangled: `self.__flush()` missed it, and
# the AttributeError was caught.
BOX = ("class Box:\n"                                               # 1
       "    def __init__(self, w):\n"                               # 2
       "        self.w = w\n"                                       # 3
       "\n"                                                         # 4
       "    def close(self):\n"                                     # 5
       "        try:\n"                                             # 6
       "            self.__flush()\n"                               # 7
       "        except AttributeError:\n"                           # 8
       "            pass\n"                                         # 9
       "        return self.w\n"                                    # 10
       "\n"                                                         # 11 hidden
       "    def __flush(self):\n"                                   # 12 (seen stale)
       "        self.w = 0\n"                                       # 13
       "Box.kind = 'box'\n")                                        # 14


def test_a_private_method_given_up_stands_in_under_its_mangled_name(tmp_path, py):
    assert (_mangled("Box", "__flush"), _mangled("_Box", "__x"), _mangled("__", "__x"),
            _mangled("Box", "__init__"), _mangled("Box", "_x")) == ("_Box__flush", "_Box__x", "__x", "__init__", "_x")
    files = {"pkg/__init__.py": "", "pkg/box.py": BOX}
    root, log, env = _world(tmp_path, files, {"pkg/box.py": _known(BOX, {11}, {12: "    def __flush(self): +"})})
    r = _run(py, root, env, "from pkg.box import Box\nprint(Box(5).close())\n")
    assert "__GhostGap__" in r.stderr and _gap_at(log, "box.py:12"), (r.stdout, r.stderr, _hits(log))


def test_the_body_of_a_definition_given_up_does_not_join_the_method_above(tmp_path, py):
    """Left in, ``yield 2`` would follow the raise that ends f's fill: dead code that still made f
    a generator, so ``A().f()`` was a generator object where the real one is 1."""
    known = {1: "class A:", 2: "    def f(self):", 3: "        return 1",  # 4 hidden
             5: "    def g(self): +",    # stale: no longer the real line
             6: "        yield 2", 7: "", 8: "x = 1"}
    _, kind = build_python_file(dict(known), 8)
    assert kind == "filled" and 6 not in build_python_file.last_kept_lines
    files = {"pkg/__init__.py": "", "pkg/m.py": "\n" * 8}
    root, log, env = _world(tmp_path, files, {"pkg/m.py": known})
    r = _run(py, root, env, "from pkg.m import A\nprint(A().f())\nA().g()\n")
    assert r.stdout == "1\n" and "__GhostGap__" in r.stderr, (r.stdout, r.stderr)
    assert _gap_at(log, "m.py:5"), _hits(log)


DECORATED = ("class A:\n"                    # 1
             "    def f(self):\n"            # 2
             "        return 1\n"            # 3
             "\n"                            # 4
             "    @property\n"               # 5
             "    def size(self):\n"         # 6 (seen stale)
             "        return 3\n")           # 7


@pytest.mark.parametrize("deco", ["kept", "hidden"])
def test_a_def_given_up_under_its_decorators_stands_in_decorated(tmp_path, py, deco):
    """Kept, the decorators decorate the stand-in; hidden, the loader of static facts gives the
    stand-in at the def's own line the decorator it may have: a property either way, where an
    undecorated function would be a bound method, used silently."""
    hidden = {4} if deco == "kept" else {5}
    files = {"pkg/__init__.py": "", "pkg/m.py": DECORATED}
    known = _known(DECORATED, hidden, {6: "    def size(self): +"})
    root, log, env = _world(tmp_path, files, {"pkg/m.py": known}, facts=deco == "hidden")
    r = _run(py, root, env, "from pkg.m import A\nprint(A().f())\nA().size\n")
    assert r.stdout == "1\n" and "__GhostGap__" in r.stderr, (r.stdout, r.stderr)
    assert _gap_at(log, "m.py:6" if deco == "kept" else "m.py:5"), _hits(log)


def test_pytest_collects_a_test_class_built_on_one_with_a_method_given_up(tmp_path):
    """pytest probes the attributes of a test class's bases when it collects (``__bases__`` for
    ``issubclass``, ``_pytestfixturefunction``): an object raising on every use as the method's
    stand-in failed the whole class's collection."""
    base = ("class Helper:\n"
            "    def setup_data(self):\n"
            "        return [1, 2]\n"
            "\n"                                       # 4 hidden
            "    def unused(self):\n"                  # 5 (seen stale)
            "        return [3]\n"
            "\n"
            "    def total(self):\n"
            "        return sum(self.setup_data())\n")
    files = {"pkg/__init__.py": "", "pkg/base.py": base, "tests/__init__.py": "",
             "tests/test_x.py": ("from pkg.base import Helper\n\n"
                                 "class TestX(Helper):\n"
                                 "    def test_total(self):\n"
                                 "        assert self.total() == 3\n")}
    root, log, env = _world(tmp_path, files, {"pkg/base.py": _known(base, {4}, {5: "    def unused(self): +"})})
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_x.py"],
                       cwd=root, env=env, capture_output=True, text=True)
    assert r.returncode == 0 and "1 passed" in r.stdout and not _hits(log), (r.stdout[-800:], _hits(log))
