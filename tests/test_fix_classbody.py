"""Class bodies with static facts. A class name that only hidden lines bind gets a stand-in, so a
use of it is a gap where it happens (not on import) instead of an inherited value; class machinery
that builds the class from its namespace (a decorator, a metaclass, a base's __init_subclass__)
logs the class when it is made; and a hidden definition that may register itself (a decorator
outside the pure ones, a class statement whose bases may run a hook) is a hidden side effect. Each
case runs on the tasks' Python (3.9) and on this one, and shows the ghost without facts silently
wrong first."""

import os
import subprocess
import sys

import pytest

from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, remap_facts
from ghostrepo.scope import scope_facts

_PY39 = "/root/.local/share/uv/python/cpython-3.9-linux-x86_64-gnu/bin/python3.9"
PYS = [sys.executable] + ([_PY39] if os.path.exists(_PY39) else [])

# each outcome as its value's repr, or its exception's type name (a gap is a BaseException; 3.9
# wraps an error in __set_name__ in a RuntimeError)
SHOW = ("def show(f):\n"
        "    try:\n"
        "        return repr(f())\n"
        "    except BaseException as ex:\n"
        "        return type(ex.__cause__ or ex).__name__\n")


@pytest.fixture(params=PYS, ids=lambda p: os.path.basename(p))
def py(request):
    return request.param


def _ghost(tmp_path, real, hidden, with_facts=True):
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir(parents=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    rl = real.split("\n")[:-1]
    lines = {"pkg/__init__.py": {1: ""}, "pkg/m.py": {i + 1: t for i, t in enumerate(rl) if i + 1 not in hidden}}
    facts = {"pkg/m.py": scope_facts(real)} if with_facts else None
    GhostRepo.from_world(lines, {"pkg/__init__.py": 1, "pkg/m.py": len(rl)}, set(lines), facts=facts).write(str(root))
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")
    return root, log, env


def _real(tmp_path, real):
    root = tmp_path / "real"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "m.py").write_text(real)
    return root, dict(os.environ, PYTHONPATH=str(root), PYTHONDONTWRITEBYTECODE="1")


def _run(py, root, env, script):
    (root / "t.py").write_text(SHOW + script)
    r = subprocess.run([py, "t.py"], cwd=root, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _drain(log):
    """The hits logged since the last call, as 'kind file:line'."""
    hits = [h for h in log.read_text().split("\n") if h] if log.exists() else []
    if log.exists():
        log.unlink()
    return [h.split(" ", 1)[0] + " " + h.rsplit("/", 1)[-1] for h in hits]


OVERRIDE = ("class Shape:\n"               # 1
            "    sides = 0\n"              # 2
            "    def describe(self):\n"    # 3
            "        return 'shape'\n"     # 4
            "class Square(Shape):\n"       # 5
            "    sides = 4\n"              # 6 hidden: Square.sides would be Shape's
            "    def describe(self):\n"    # 7 hidden: so would describe()
            "        return 'square'\n"    # 8 hidden
            "    def area(self):\n"        # 9
            "        return 1\n")          # 10


def test_a_class_name_only_hidden_lines_bind_is_a_gap_on_use_not_on_import(tmp_path, py):
    script = ("import inspect\nfrom pkg import m\n"
              "print([show(lambda: m.Square.sides), show(lambda: m.Square().sides), show(lambda: m.Square().describe()),"
              " inspect.isfunction(m.Square.describe), show(lambda: m.Square().area())])\n")
    root, env = _real(tmp_path, OVERRIDE)
    assert _run(py, root, env, script) == "['4', '4', \"'square'\", True, '1']"
    root, log, env = _ghost(tmp_path / "n", OVERRIDE, {6, 7, 8}, with_facts=False)
    assert _run(py, root, env, script) == "['0', '0', \"'shape'\", True, '1']"  # Shape's, silently
    assert _drain(log) == []
    root, log, env = _ghost(tmp_path / "f", OVERRIDE, {6, 7, 8})
    _run(py, root, env, "from pkg import m\n")
    assert _drain(log) == []  # making the class runs nothing hidden
    # a hidden plain def stays a function (what tells functions apart still does), but calling it is a gap
    assert _run(py, root, env, script) == "['__GhostGap__', '__GhostGap__', '__GhostGap__', True, '1']"
    assert _drain(log) == ["gap m.py:6", "gap m.py:6", "gap m.py:7"]


DUNDER = ("class Version:\n"                    # 1
          "    def __eq__(self, other):\n"      # 2 hidden
          "        return self.n == other.n\n"  # 3 hidden
          "    def __len__(self):\n"            # 4 hidden
          "        return self.n\n"             # 5 hidden
          "    def __init__(self, n):\n"        # 6
          "        self.n = n\n")               # 7


def test_a_hidden_special_method_is_a_gap_when_the_operation_runs(tmp_path, py):
    script = ("from pkg import m\n"
              "print([show(lambda: m.Version(1) == m.Version(1)), show(lambda: len(m.Version(2))),"
              " show(lambda: bool(m.Version(0))), show(lambda: type(hash(m.Version(1))).__name__)])\n")
    root, env = _real(tmp_path, DUNDER)
    assert _run(py, root, env, script) == "['True', '2', 'False', 'TypeError']"
    root, log, env = _ghost(tmp_path / "n", DUNDER, {2, 3, 4, 5}, with_facts=False)
    assert _run(py, root, env, script) == "['False', 'TypeError', 'True', \"'int'\"]" and _drain(log) == []
    root, log, env = _ghost(tmp_path / "f", DUNDER, {2, 3, 4, 5})
    # the type's slots call the stand-ins; and with __eq__ defined the class is unhashable, as it is
    assert _run(py, root, env, script) == "['__GhostGap__', '__GhostGap__', '__GhostGap__', 'TypeError']"
    assert _drain(log) == ["gap m.py:2", "gap m.py:4", "gap m.py:4"]


OPS = ("class C:\n"                 # 1
       "    @property\n"            # 2 hidden
       "    def size(self):\n"      # 3 hidden
       "        return 1\n"         # 4 hidden
       "    limit = 10\n"           # 5 hidden
       "    name = 'c'\n")          # 6


def test_every_use_of_a_stand_in_is_a_gap(tmp_path, py):
    # code may take the object from the class __dict__ (and skip the descriptor): what it then
    # does with it is a gap too; setting a hidden property on an instance is one
    script = ("from pkg import m\nc = m.C()\nraw = vars(m.C).get('limit')\n"
              "def put():\n    c.size = 5\n"
              "print([show(put), show(lambda: raw + 1), show(lambda: raw == 10), show(lambda: str(raw)[:8]),"
              " show(lambda: m.C.name)])\n")
    root, env = _real(tmp_path, OPS)
    assert _run(py, root, env, script) == "['AttributeError', '11', 'True', \"'10'\", \"'c'\"]"
    root, log, env = _ghost(tmp_path / "n", OPS, {2, 3, 4, 5}, with_facts=False)
    assert _run(py, root, env, script) == "['None', 'TypeError', 'False', \"'None'\", \"'c'\"]" and _drain(log) == []
    root, log, env = _ghost(tmp_path / "f", OPS, {2, 3, 4, 5})
    assert _run(py, root, env, script) == "['__GhostGap__', '__GhostGap__', '__GhostGap__', \"'<ghost o'\", \"'c'\"]"
    assert _drain(log) == ["gap m.py:3", "gap m.py:5", "gap m.py:5", "gap m.py:5"]


KINDS = ("class Base:\n"                    # 1
         "    def rows(self):\n"            # 2
         "        return [0]\n"             # 3
         "    def fetch(self):\n"           # 4
         "        return 0\n"               # 5
         "class Client(Base):\n"            # 6
         "    def rows(self):\n"            # 7 hidden: a generator
         "        yield 1\n"                # 8 hidden
         "    async def fetch(self):\n"     # 9 hidden: a coroutine function
         "        return 1\n"               # 10 hidden
         "    def close(self):\n"           # 11
         "        return None\n")           # 12


def test_a_hidden_method_keeps_its_kind_for_code_that_inspects_it(tmp_path, py):
    script = ("import inspect\nfrom unittest import mock\nfrom pkg import m\n"
              "p = mock.patch.object(m.Client, 'fetch')\n"
              "print([show(lambda: inspect.isgeneratorfunction(m.Client.rows)),"
              " show(lambda: inspect.iscoroutinefunction(m.Client.fetch)), show(lambda: type(p.start()).__name__),"
              " show(lambda: list(m.Client().rows()))])\n")
    root, env = _real(tmp_path, KINDS)
    assert _run(py, root, env, script) == "['True', 'True', \"'AsyncMock'\", '[1]']"
    root, log, env = _ghost(tmp_path / "n", KINDS, {7, 8, 9, 10}, with_facts=False)
    assert _run(py, root, env, script) == "['False', 'False', \"'MagicMock'\", '[0]']" and _drain(log) == []
    root, log, env = _ghost(tmp_path / "f", KINDS, {7, 8, 9, 10})
    assert _run(py, root, env, script) == "['True', 'True', \"'AsyncMock'\", '__GhostGap__']"
    assert _drain(log) == ["gap m.py:7"]


NEXT = ("import enum\n"                                              # 1
        "class Kind(enum.Enum):\n"                                   # 2
        "    def _generate_next_value_(name, start, count, last):\n"  # 3 hidden: must precede members
        "        return name.lower()\n"                              # 4 hidden
        "    RED = enum.auto()\n")                                   # 5
ALIAS = ("class Money:\n"                       # 1
         "    def __add__(self, other):\n"      # 2 hidden
         "        return self.n + other\n"      # 3 hidden
         "    __radd__ = __add__\n"             # 4
         "    def __init__(self, n):\n"         # 5
         "        self.n = n\n")                # 6


def test_a_hidden_method_is_bound_where_it_is_defined_for_the_class_body_after_it(tmp_path, py):
    script = "def load():\n    from pkg import m\n    return m.Kind.RED.value\nprint(show(load))\n"
    root, env = _real(tmp_path, NEXT)
    assert _run(py, root, env, script) == "'red'"
    root, log, env = _ghost(tmp_path / "n", NEXT, {3, 4}, with_facts=False)
    assert _run(py, root, env, script) == "1" and _drain(log) == []  # the default numbering, silently
    root, log, env = _ghost(tmp_path / "f", NEXT, {3, 4})
    assert _run(py, root, env, script) == "__GhostGap__"  # auto() calls it when the class is made
    assert _drain(log) == ["gap m.py:3"]
    script = "from pkg import m\nprint([show(lambda: m.Money(2).n), show(lambda: 1 + m.Money(2))])\n"
    root, env = _real(tmp_path / "a", ALIAS)
    assert _run(py, root, env, script) == "['2', '3']"
    root, log, env = _ghost(tmp_path / "af", ALIAS, {2, 3})
    assert _run(py, root, env, script) == "['2', '__GhostGap__']"  # the module imports; the call is a gap
    assert _drain(log) == ["gap m.py:2"]


HOOKS = ("class Plugin:\n"                                  # 1
         "    registry = []\n"                              # 2
         "    def __init_subclass__(cls, **kw):\n"          # 3 hidden
         "        Plugin.registry.append(cls.__name__)\n"   # 4 hidden
         "class Field:\n"                                   # 5
         "    def __set_name__(self, owner, name):\n"       # 6 hidden
         "        self.name = name\n")                      # 7 hidden


def test_a_hidden_creation_hook_is_a_gap_where_it_runs_and_never_runs_spuriously(tmp_path, py):
    script = ("from pkg import m\n"
              "def sub():\n    class Gzip(m.Plugin):\n        pass\n    return m.Plugin.registry\n"
              "def model():\n    class Model:\n        f = m.Field()\n    return Model.f.name\n"
              "print([show(sub), show(model)])\n")
    root, env = _real(tmp_path, HOOKS)
    assert _run(py, root, env, script) == "[\"['Gzip']\", \"'f'\"]"
    root, log, env = _ghost(tmp_path / "n", HOOKS, {3, 4, 6, 7}, with_facts=False)
    assert _run(py, root, env, script) == "['[]', 'AttributeError']" and _drain(log) == []
    root, log, env = _ghost(tmp_path / "f", HOOKS, {3, 4, 6, 7})
    _run(py, root, env, "from pkg import m\n")
    assert _drain(log) == []  # a class's own __init_subclass__ runs only for its subclasses
    assert _run(py, root, env, script) == "['__GhostGap__', '__GhostGap__']"
    assert _drain(log) == ["gap m.py:3", "gap m.py:6"]


BUILT = ("import enum\n"                                # 1
         "from dataclasses import dataclass\n"          # 2
         "from typing import NamedTuple\n"              # 3
         "class Color(enum.Enum):\n"                    # 4
         "    RED = 1\n"                                # 5
         "    GREEN = 2\n"                              # 6 hidden: a member
         "@dataclass\n"                                 # 7
         "class Endpoint:\n"                            # 8
         "    host: str\n"                              # 9
         "    port: int\n"                              # 10 hidden: a field (an annotation alone)
         "class Point(NamedTuple):\n"                   # 11
         "    x: int = 0\n"                             # 12 hidden: a field with its default
         "    y: int = 0\n"                             # 13
         "@dataclass\n"                                 # 14
         "class Retry:\n"                               # 15
         "    attempts: int = 3\n"                      # 16
         "    def __post_init__(self):\n"               # 17 hidden: a plain method
         "        assert self.attempts >= 0\n"          # 18 hidden
         "class Plain:\n"                               # 19
         "    limit = 10\n")                            # 20 hidden: nothing builds Plain from it


def test_a_class_built_from_a_namespace_with_hidden_entries_is_logged_when_made(tmp_path, py):
    script = ("from pkg import m\n"
              "print([[c.name for c in m.Color], show(lambda: m.Endpoint('h', 80)), m.Point._fields,"
              " show(lambda: m.Retry().attempts), show(lambda: m.Plain.limit)])\n")
    root, env = _real(tmp_path, BUILT)
    assert _run(py, root, env, script) == (
        "[['RED', 'GREEN'], \"Endpoint(host='h', port=80)\", ('x', 'y'), '3', '10']")
    hidden = {6, 10, 12, 17, 18, 20}
    root, log, env = _ghost(tmp_path / "n", BUILT, hidden, with_facts=False)
    assert _run(py, root, env, script) == "[['RED'], 'TypeError', ('y',), '3', 'AttributeError']"
    assert _drain(log) == []
    root, log, env = _ghost(tmp_path / "f", BUILT, hidden)
    _run(py, root, env, "from pkg import m\n")
    # what the enum, dataclass and NamedTuple machinery built may be wrong: logged as each is made;
    # a hidden plain method (Retry) or a class nothing builds (Plain) logs nothing yet
    assert _drain(log) == ["gap m.py:6", "gap m.py:10", "gap m.py:12"]
    _run(py, root, env, script)
    assert _drain(log)[3:] == ["gap m.py:17", "gap m.py:20"]


GUARDED = ("import os\n"                                 # 1
           "from dataclasses import dataclass\n"         # 2
           "from typing import TYPE_CHECKING\n"          # 3
           "@dataclass\n"                                # 4
           "class Job:\n"                                # 5
           "    name: str\n"                             # 6
           "    if TYPE_CHECKING:\n"                     # 7
           "        owner: str\n"                        # 8 hidden: never runs
           "        size = 0\n"                          # 9 hidden: never runs
           "    if os.environ.get('GX_FLAG'):\n"         # 10
           "        retries: int = 3\n")                 # 11 hidden: a field when the branch runs


def test_a_hidden_field_in_a_branch_counts_only_if_the_branch_ran(tmp_path, py):
    script = "from pkg import m\nprint(sorted(m.Job.__dataclass_fields__))\n"
    root, env = _real(tmp_path, GUARDED)
    assert _run(py, root, env, script) == "['name']"
    assert _run(py, root, dict(env, GX_FLAG="1"), script) == "['name', 'retries']"
    root, log, env = _ghost(tmp_path / "n", GUARDED, {8, 9, 11}, with_facts=False)
    assert _run(py, root, dict(env, GX_FLAG="1"), script) == "['name']" and _drain(log) == []
    root, log, env = _ghost(tmp_path / "f", GUARDED, {8, 9, 11})
    assert _run(py, root, env, script) == "['name']" and _drain(log) == []  # exact: no false alarm
    assert _run(py, root, dict(env, GX_FLAG="1"), script) == "['name']"
    assert _drain(log) == ["gap m.py:11"]


ABSTRACT = ("from abc import ABC, abstractmethod\n"  # 1
            "class Exporter(ABC):\n"                 # 2
            "    @abstractmethod\n"                  # 3 hidden
            "    def close(self):\n"                 # 4 hidden
            "        pass\n"                         # 5 hidden
            "    def name(self):\n"                  # 6
            "        return 'e'\n"                   # 7
            "class Csv(Exporter):\n"                 # 8
            "    def close(self):\n"                 # 9 hidden
            "        return 'closed'\n"              # 10 hidden
            "class Draft(Exporter):\n"               # 11
            "    pass\n")                            # 12


def test_a_hidden_abstract_method_keeps_the_class_abstract_and_a_hidden_implementation_does_not(tmp_path, py):
    script = ("from pkg import m\n"
              "print([show(lambda: m.Draft().name()), show(lambda: m.Csv().name()), show(lambda: m.Csv().close()),"
              " sorted(m.Exporter.__abstractmethods__)])\n")
    root, env = _real(tmp_path, ABSTRACT)
    assert _run(py, root, env, script) == "['TypeError', \"'e'\", \"'closed'\", ['close']]"
    root, log, env = _ghost(tmp_path / "n", ABSTRACT, {3, 4, 5, 9, 10}, with_facts=False)
    assert _run(py, root, env, script) == "[\"'e'\", \"'e'\", 'AttributeError', []]" and _drain(log) == []
    root, log, env = _ghost(tmp_path / "f", ABSTRACT, {3, 4, 5, 9, 10})
    assert _run(py, root, env, script) == "['TypeError', \"'e'\", '__GhostGap__', ['close']]"
    assert _drain(log) == ["gap m.py:9"]


SLOTS = ("class Slotted:\n"                # 1
         "    __slots__ = ('a',)\n"        # 2
         "    __slots__ = ('a', 'b')\n")   # 3 hidden: the last binding
NAMED = ("class Named:\n"                  # 1
         "    __qualname__ = 'Other'\n"    # 2 hidden: it must stay a string
         "    x = 1\n")                    # 3


def test_a_hidden_binding_the_class_statement_consumes_is_a_gap_when_the_class_is_made(tmp_path, py):
    script = "def make():\n    from pkg import m\n    m.Slotted().b = 1\nprint(show(make))\n"
    root, env = _real(tmp_path, SLOTS)
    assert _run(py, root, env, script) == "None"
    root, log, env = _ghost(tmp_path / "n", SLOTS, {3}, with_facts=False)
    assert _run(py, root, env, script) == "AttributeError" and _drain(log) == []
    root, log, env = _ghost(tmp_path / "f", SLOTS, {3})
    assert _run(py, root, env, script) == "__GhostGap__"
    assert _drain(log) == ["gap m.py:3"]
    root, log, env = _ghost(tmp_path / "q", NAMED, {2})
    assert _run(py, root, env, "from pkg import m\nprint(m.Named.__qualname__)\n") == "Named"
    assert _drain(log) == ["gap m.py:2"]


BRANCHED = ("import os\n"                            # 1
            "class Config:\n"                        # 2
            "    if os.environ.get('GX_FLAG'):\n"    # 3
            "        mode = 'fast'\n"                # 4 hidden
            "    else:\n"                            # 5
            "        speed = 1\n")                   # 6


def test_a_class_name_bound_only_in_a_branch_is_a_gap_only_when_the_branch_ran(tmp_path, py):
    script = "from pkg import m\nprint([show(lambda: m.Config.mode), show(lambda: m.Config.speed)])\n"
    root, env = _real(tmp_path, BRANCHED)
    assert _run(py, root, env, script) == "['AttributeError', '1']"
    assert _run(py, root, dict(env, GX_FLAG="1"), script) == "[\"'fast'\", 'AttributeError']"
    root, log, env = _ghost(tmp_path / "n", BRANCHED, {4}, with_facts=False)
    assert _run(py, root, dict(env, GX_FLAG="1"), script) == "['AttributeError', 'AttributeError']"
    assert _drain(log) == []
    root, log, env = _ghost(tmp_path / "f", BRANCHED, {4})
    assert _run(py, root, env, script) == "['AttributeError', '1']" and _drain(log) == []  # exact
    assert _run(py, root, dict(env, GX_FLAG="1"), script) == "['__GhostGap__', 'AttributeError']"
    assert _drain(log) == ["gap m.py:4"]


REGISTERS = ("REGISTRY = {}\n"                               # 1
             "def register(f):\n"                            # 2
             "    REGISTRY[f.__name__] = f\n"                # 3
             "    return f\n"                                # 4
             "class Handler:\n"                              # 5
             "    kinds = []\n"                              # 6
             "    def __init_subclass__(cls, **kw):\n"       # 7
             "        Handler.kinds.append(cls.__name__)\n"  # 8
             "class Json(Handler):\n"                        # 9
             "    pass\n"                                    # 10
             "@register\n"                                   # 11 hidden: registers stop()
             "def stop():\n"                                 # 12 hidden
             "    return 0\n"                                # 13 hidden
             "class Xml(Handler):\n"                         # 14 hidden: Handler's hook registers it
             "    pass\n"                                    # 15 hidden
             "class Quiet(Exception):\n"                     # 16 hidden: making it runs nothing of ours
             "    pass\n"                                    # 17 hidden
             "class Holder:\n"                               # 18
             "    @staticmethod\n"                           # 19 hidden: a pure decorator
             "    def make():\n"                             # 20 hidden
             "        return 1\n")                           # 21 hidden


def test_a_hidden_definition_that_may_register_itself_is_logged_on_import(tmp_path, py):
    assert scope_facts(REGISTERS)["effects"] == [9, 11, 14]
    script = "from pkg import m\nprint([sorted(m.REGISTRY), m.Handler.kinds])\n"
    root, env = _real(tmp_path, REGISTERS)
    assert _run(py, root, env, script) == "[['stop'], ['Json', 'Xml']]"
    hidden = set(range(11, 18)) | {19, 20, 21}
    root, log, env = _ghost(tmp_path / "n", REGISTERS, hidden, with_facts=False)
    assert _run(py, root, env, script) == "[[], ['Json']]" and _drain(log) == []
    root, log, env = _ghost(tmp_path / "f", REGISTERS, hidden)
    assert _run(py, root, env, script) == "[[], ['Json']]"
    assert _drain(log) == ["gap m.py:11", "gap m.py:14"]


STOPPED = ("import os\n"                                         # 1
           "REGISTRY = []\n"                                     # 2
           "def register(f):\n"                                  # 3
           "    REGISTRY.append(f.__name__)\n"                   # 4
           "    return f\n"                                      # 5
           "if os.environ.get('GX_STOP'):\n"                     # 6
           "    raise ImportError('an optional extra is missing')\n"  # 7
           "@register\n"                                         # 8 hidden
           "def handler():\n"                                    # 9 hidden
           "    return 1\n")                                     # 10 hidden


def test_a_hidden_effect_is_logged_where_it_would_run_not_before_a_raise_that_ends_the_import(tmp_path, py):
    script = "def load():\n    from pkg import m\n    return m.REGISTRY\nprint(show(load))\n"
    root, env = _real(tmp_path, STOPPED)
    assert _run(py, root, env, script) == "['handler']"
    assert _run(py, root, dict(env, GX_STOP="1"), script) == "ImportError"
    root, log, env = _ghost(tmp_path / "f", STOPPED, {8, 9, 10})
    assert _run(py, root, env, script) == "[]"
    assert _drain(log) == ["gap m.py:8"]
    # the real module never gets to line 8 either: nothing hidden ran
    assert _run(py, root, dict(env, GX_STOP="1"), script) == "ImportError" and _drain(log) == []


HOOKED = ("import abc\n"                                   # 1
          "import enum\n"                                  # 2
          "from dataclasses import dataclass\n"            # 3
          "from typing import NamedTuple\n"                # 4
          "from .base import Model\n"                      # 5
          "from .web import app, make_base, register\n"    # 6
          "class Local:\n"                                 # 7 quiet: no base
          "    pass\n"                                     # 8
          "class Sub(Local):\n"                            # 9 quiet: a hook-free class of this module
          "    pass\n"                                     # 10
          "class Hooked:\n"                                # 11 quiet itself, but
          "    def __init_subclass__(cls):\n"              # 12
          "        pass\n"                                 # 13
          "class Child(Hooked):\n"                         # 14 its subclasses run the hook
          "    pass\n"                                     # 15
          "class Grandchild(Child):\n"                     # 16 and theirs
          "    pass\n"                                     # 17
          "class Color(enum.Enum):\n"                      # 18 quiet: the standard library's
          "    RED = 1\n"                                  # 19
          "class Row(NamedTuple):\n"                       # 20 quiet: the standard library's
          "    x: int\n"                                   # 21
          "class Base(abc.ABC, metaclass=abc.ABCMeta):\n"  # 22 quiet: a standard metaclass
          "    pass\n"                                     # 23
          "class Meta(type):\n"                            # 24 quiet: a builtin base
          "    pass\n"                                     # 25
          "class Custom(metaclass=Meta):\n"                # 26 a metaclass of this module runs its code
          "    pass\n"                                     # 27
          "class User(Model):\n"                           # 28 another module's class may run a hook
          "    pass\n"                                     # 29
          "class Made(make_base()):\n"                     # 30 so may a computed base
          "    pass\n"                                     # 31
          "@dataclass\n"                                   # 32 pure
          "class Point:\n"                                 # 33
          "    x: int\n"                                   # 34
          "@register\n"                                    # 35 may register the class
          "class Plugin:\n"                                # 36
          "    pass\n"                                     # 37
          "@app.route('/')\n"                              # 38 may register the function
          "def index():\n"                                 # 39
          "    pass\n")                                    # 40


@pytest.mark.skipif(not hasattr(sys, "stdlib_module_names"), reason="the standard library's names need 3.10")
def test_which_definitions_may_register_themselves():
    assert scope_facts(HOOKED)["effects"] == [14, 16, 26, 28, 30, 35, 38]


def test_a_patch_carries_the_class_facts_the_loader_needs():
    real = ("from abc import ABC, abstractmethod\n"  # 1
            "class Base(ABC):\n"                     # 2
            "    port: int\n"                        # 3
            "    def close(self):\n"                 # 4
            "        pass\n"                         # 5
            "    @abstractmethod\n"                  # 6
            "    def close(self):\n"                 # 7
            "        pass\n"                         # 8
            "    @abstractmethod\n"                  # 9
            "    def write(self):\n"                 # 10
            "        pass\n")                        # 11
    f = scope_facts(real)
    assert f["scopes"]["2"]["annotations"] == [3] and f["scopes"]["2"]["abstract"] == ["close", "write"]
    # a line added at the top, and the abstract close (lines 6-8) removed: close's last binding is
    # now the plain one, which is not abstract
    hunks = [(1, 1, [("+", "import os"), (" ", "from abc import ABC, abstractmethod")]),
             (5, 5, [(" ", "        pass"), ("-", "    @abstractmethod"), ("-", "    def close(self):"),
                     ("-", "        pass"), (" ", "    @abstractmethod")])]
    g = remap_facts(f, 11, hunks)["scopes"]["3"]
    assert g["annotations"] == [4] and g["abstract"] == ["write"] and g["names"]["close"] == [5]
