"""Class statements and class attributes the reconstruction lacks, with static facts (the cases
tests/test_fix_classbody.py does not cover). A hidden class statement is logged where it would
run if its body does more than bind names, or if making it would run code from outside the
standard library; the loader decides that by looking its bases and metaclass up where the
statement runs. A base it subclasses logs when asked for its subclasses. A witnessed decorator
over a hidden definition sees the definition's name and kind. A hidden literal is a value to the
code that tells methods from values (callable, mock, doctest, pytest), and isinstance() on a
stand-in in the repository's own code is a gap. Each case runs on the tasks' Python (3.9) and on
this one, and shows the ghost without facts silently wrong first where it was."""

import os
import shutil
import subprocess
import sys

import pytest

from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, remap_facts
from ghostrepo.runner import SIGNAL_MAIN
from ghostrepo.scope import scope_facts

_PY39 = "/root/.local/share/uv/python/cpython-3.9-linux-x86_64-gnu/bin/python3.9"
PYS = [sys.executable] + ([_PY39] if os.path.exists(_PY39) else [])

# each outcome as its value's repr, or its exception's type name (a gap is a BaseException)
SHOW = ("def show(f):\n"
        "    try:\n"
        "        return repr(f())\n"
        "    except BaseException as ex:\n"
        "        return type(ex.__cause__ or ex).__name__\n")


@pytest.fixture(params=PYS, ids=lambda p: os.path.basename(p))
def py(request):
    return request.param


def _world(tmp_path, files, hidden, with_facts=True, path=()):
    """The real tree of ``files`` (and an empty pkg/__init__.py) and its ghost without the
    ``hidden`` lines of each, as (root, environment) pairs, and the ghost's hit log. ``path`` goes
    on both search paths."""
    real, ghost, site = tmp_path / "real", tmp_path / "ghost", tmp_path / "site"
    site.mkdir(parents=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    files = {"pkg/__init__.py": "\n", **files}
    lines, lengths, facts = {}, {}, {}
    for p, src in files.items():
        (real / p).parent.mkdir(parents=True, exist_ok=True)
        (real / p).write_text(src)
        rl = src.split("\n")[:-1]
        lines[p] = {i + 1: t for i, t in enumerate(rl) if i + 1 not in hidden.get(p, ())}
        lengths[p] = len(rl)
        facts[p] = scope_facts(src)
    GhostRepo.from_world(lines, lengths, set(files), facts=facts if with_facts else None).write(str(ghost))
    log = tmp_path / "hits.log"
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return ((real, dict(env, PYTHONPATH=os.pathsep.join([str(real), *path]))),
            (ghost, dict(env, GHOST_ROOT=str(ghost), GHOST_HIT_LOG=str(log),
                         PYTHONPATH=os.pathsep.join([str(site), str(ghost), *path]))),
            log)


def _run(py, where, script):
    root, env = where
    (root / "t.py").write_text(SHOW + script)
    r = subprocess.run([py, "t.py"], cwd=root, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _drain(log):
    """The main-tier hits logged since the last call, as 'kind file:line' (real code logs the
    others too: pdb looks for a .pdbrc)."""
    hits = [h for h in log.read_text().split("\n") if h] if log.exists() else []
    if log.exists():
        log.unlink()
    return [h.split(" ", 1)[0] + " " + h.rsplit("/", 1)[-1] for h in hits if h.split(" ", 1)[0] in SIGNAL_MAIN]


DISCOVERY = ("import abc\n"                                                  # 1
             "class Plugin:\n"                                               # 2
             "    name = None\n"                                             # 3
             "def available():\n"                                            # 4
             "    return sorted(c.name for c in Plugin.__subclasses__())\n"  # 5
             "class Gzip(Plugin):\n"                                         # 6
             "    name = 'gzip'\n"                                           # 7
             "class Bz2(Plugin):\n"                                          # 8 hidden: discovery would list it
             "    name = 'bz2'\n"                                            # 9 hidden
             "class Store(abc.ABC):\n"                                       # 10
             "    pass\n"                                                    # 11
             "class Memory(Store):\n"                                        # 12 hidden
             "    pass\n")                                                   # 13 hidden


def test_asking_a_base_for_its_subclasses_is_a_gap_at_each_hidden_one(tmp_path, py):
    script = ("from pkg import m\n"
              "print([show(m.available), isinstance(1, m.Store), issubclass(m.Gzip, m.Store),"
              " show(lambda: m.Plugin().__subclasses__), len(m.Store.__subclasses__())])\n")
    files, hidden = {"pkg/m.py": DISCOVERY}, {"pkg/m.py": {8, 9, 12, 13}}
    real, ghost, log = _world(tmp_path / "n", files, hidden, with_facts=False)
    assert _run(py, real, script) == "[\"['bz2', 'gzip']\", False, False, 'AttributeError', 1]"
    assert _run(py, ghost, script) == "[\"['gzip']\", False, False, 'AttributeError', 0]" and _drain(log) == []
    _, ghost, log = _world(tmp_path / "f", files, hidden)
    _run(py, ghost, "from pkg import m\n")
    assert _drain(log) == []  # making the hidden classes runs nothing of the repository's
    # ABCMeta asks for subclasses too, to answer isinstance and issubclass, but a hidden subclass
    # without a __subclasshook__ of its own changes no answer
    assert _run(py, ghost, script) == "[\"['gzip']\", False, False, 'AttributeError', 0]"
    assert _drain(log) == ["gap m.py:8", "gap m.py:12"]


FOLDED = ("REGISTRY = []\n"                      # 1
          "def register(f):\n"                   # 2
          "    REGISTRY.append(f.__name__)\n"    # 3
          "    return f\n"                       # 4
          "class Bot:\n"                         # 5 hidden: its body registers start()
          "    @register\n"                      # 6 hidden
          "    def start(self):\n"               # 7 hidden
          "        return 1\n"                   # 8 hidden
          "class Outer:\n"                       # 9 hidden: so does the class in its body
          "    class Inner:\n"                   # 10 hidden
          "        REGISTRY.append('inner')\n"   # 11 hidden
          "class Plain:\n"                       # 12 hidden: binds names only
          "    def run(self):\n"                 # 13 hidden
          "        return 2\n"                   # 14 hidden
          "class Box:\n"                         # 15
          "    class Lid:\n"                     # 16 hidden
          "        REGISTRY.append('lid')\n"     # 17 hidden
          "    size = 1\n")                      # 18


def test_a_hidden_class_whose_body_does_more_than_bind_names_is_logged_where_it_would_run(tmp_path, py):
    script = "from pkg import m\nprint(m.REGISTRY)\n"
    files, hidden = {"pkg/m.py": FOLDED}, {"pkg/m.py": set(range(5, 15)) | {16, 17}}
    real, ghost, log = _world(tmp_path / "n", files, hidden, with_facts=False)
    assert _run(py, real, script) == "['start', 'inner', 'lid']"
    assert _run(py, ghost, script) == "[]" and _drain(log) == []
    _, ghost, log = _world(tmp_path / "f", files, hidden)
    assert _run(py, ghost, script) == "[]"
    assert _drain(log) == ["gap m.py:5", "gap m.py:9", "gap m.py:16"]


FILLED = ("COMMANDS = {}\n"                                                    # 1
          "def command(f):\n"                                                  # 2
          "    COMMANDS[f.__name__] = f\n"                                     # 3
          "    return f\n"                                                     # 4
          "@command\n"                                                         # 5 (what a grep for '@command' shows)
          "def start(port: int = 80):\n"                                       # 6 hidden
          "    '''Start the server.'''\n"                                      # 7 hidden
          "    return 'started'\n"                                             # 8 hidden
          "@command\n"                                                         # 9
          "async def stop():\n"                                                # 10 hidden
          "    return 'stopped'\n"                                             # 11 hidden
          "class Views:\n"                                                     # 12
          "    @command\n"                                                     # 13
          "    def ping(self):\n"                                              # 14 hidden
          "        return 'pong'\n"                                            # 15 hidden
          "def run(name):\n"                                                   # 16
          "    return COMMANDS[name]() if name in COMMANDS else 'unknown'\n")  # 17
KINDS = ("KINDS = {}\n"                    # 1
         "def kind(c):\n"                  # 2
         "    KINDS[c.__name__] = c\n"     # 3
         "    return c\n"                  # 4
         "@kind\n"                         # 5
         "class Gzip:\n"                   # 6 hidden: what the decorator gets is unknown
         "    pass\n")                     # 7 hidden


def test_a_witnessed_decorator_over_a_hidden_definition_sees_its_name_and_kind(tmp_path, py):
    registry = ("import inspect\nfrom pkg import m\n"
                "print([sorted(m.COMMANDS), show(lambda: m.run('start')),"
                " show(lambda: inspect.iscoroutinefunction(m.COMMANDS['stop'])),"
                " show(lambda: m.COMMANDS['ping'](None)),"
                " show(lambda: sorted(__import__('pkg.k', fromlist=['KINDS']).KINDS))])\n")
    reads = ("import inspect\nfrom pkg import m\n"
             "print([show(lambda: str(inspect.signature(m.start))), show(lambda: inspect.getdoc(m.start)),"
             " show(lambda: m.start.__annotations__['port'])])\n")
    files, hidden = {"pkg/m.py": FILLED, "pkg/k.py": KINDS}, {"pkg/m.py": {6, 7, 8, 10, 11, 14, 15}, "pkg/k.py": {6, 7}}
    real, ghost, log = _world(tmp_path / "n", files, hidden, with_facts=False)
    assert _run(py, real, registry) == "[['ping', 'start', 'stop'], \"'started'\", 'True', \"'pong'\", \"['Gzip']\"]"
    assert _run(py, real, reads) == "[\"'(port: int = 80)'\", \"'Start the server.'\", \"<class 'int'>\"]"
    # the registries have the gap filler's names: run('start') takes its not-found path, silently
    assert _run(py, ghost, registry) == ("[['__ghost_fn_10__', '__ghost_fn_14__', '__ghost_fn_6__'], \"'unknown'\","
                                         " 'KeyError', 'KeyError', \"['__ghost_fn_6__']\"]")
    assert _drain(log) == []
    _, ghost, log = _world(tmp_path / "f", files, hidden)
    # the right names and kinds; a call is a gap, and so is what the decorator would get for a class
    assert _run(py, ghost, registry) == ("[['ping', 'start', 'stop'], '__GhostGap__', 'True', '__GhostGap__',"
                                         " '__GhostGap__']")
    assert _drain(log) == ["gap m.py:6", "gap m.py:14", "gap k.py:6"]
    # and so are the signature, the docstring and the annotations
    assert _run(py, ghost, reads) == "['__GhostGap__', '__GhostGap__', '__GhostGap__']"
    assert _drain(log) == ["gap m.py:6"] * 3


VALUES = ("import inspect\n"                                                                    # 1
          "class Field:\n"                                                                      # 2
          "    pass\n"                                                                          # 3
          "class Job:\n"                                                                        # 4
          "    TIMEOUT = 30\n"                                                                  # 5 hidden: a literal
          "    def start(self):\n"                                                              # 6
          "        return 'go'\n"                                                               # 7
          "class Schema:\n"                                                                     # 8
          "    name = Field()\n"                                                                # 9
          "    email = Field()\n"                                                               # 10 hidden
          "def routines(cls):\n"                                                                # 11
          "    return [sorted(k for k, v in vars(cls).items() if callable(v) and k[0] != '_'),\n"  # 12
          "            sorted(k for k, v in vars(cls).items() if inspect.isroutine(v))]\n"     # 13
          "def fields(cls):\n"                                                                  # 14
          "    return sorted(k for k, v in vars(cls).items() if isinstance(v, Field))\n")      # 15


def test_a_hidden_literal_is_a_value_and_isinstance_on_a_stand_in_is_a_gap(tmp_path, py):
    script = ("from pkg import m\nj = m.Job()\n"
              "print([m.routines(m.Job), show(lambda: m.fields(m.Schema)), show(lambda: m.Job.TIMEOUT),"
              " show(lambda: j.TIMEOUT * 2), show(lambda: vars(m.Job)['TIMEOUT']()),"
              " show(lambda: setattr(j, 'TIMEOUT', 5) or j.TIMEOUT)])\n")
    files, hidden = {"pkg/m.py": VALUES}, {"pkg/m.py": {5, 10}}
    real, ghost, log = _world(tmp_path / "n", files, hidden, with_facts=False)
    assert _run(py, real, script) == "[[['start'], ['start']], \"['email', 'name']\", '30', '60', 'TypeError', '5']"
    assert _run(py, ghost, script) == ("[[['start'], ['start']], \"['name']\", 'AttributeError', 'AttributeError',"
                                       " 'KeyError', '5']")
    assert _drain(log) == []
    _, ghost, log = _world(tmp_path / "f", files, hidden)
    # what tells methods from values sees a value, which calling fails like the literal's; a scan
    # asking what each attribute is (isinstance) and every read are gaps; an instance can shadow it
    assert _run(py, ghost, script) == ("[[['start'], ['start']], '__GhostGap__', '__GhostGap__', '__GhostGap__',"
                                       " 'TypeError', '5']")
    assert _drain(log) == ["gap m.py:10", "gap m.py:5", "gap m.py:5"]


TOOLED = ("class Client:\n"            # 1
          "    RETRIES = 3\n"           # 2 hidden: a literal the tests do not read
          "    def get(self):\n"        # 3
          "        '''\n"               # 4
          "        >>> Client().get()\n"  # 5
          "        'x'\n"               # 6
          "        '''\n"               # 7
          "        return 'x'\n")       # 8


def test_test_tooling_that_scans_a_class_does_not_trip_on_a_hidden_literal(tmp_path, py):
    # mock's spec and autospec and doctest's finder go over every attribute; only reading the
    # literal is a gap (through an autospec, when the test reads it)
    script = ("import doctest\nfrom unittest import mock\nfrom pkg import m\n"
              "c = mock.Mock(spec=m.Client)\nc.get.return_value = 'y'\n"
              "a = mock.create_autospec(m.Client, instance=True)\na.get.return_value = 'z'\n"
              "r = doctest.testmod(m)\n"
              "print([c.get(), a.get(), show(lambda: c.post), type(c.RETRIES).__name__, r.attempted, r.failed])\n"
              "print(show(lambda: type(a.RETRIES).__name__))\n")
    files, hidden = {"pkg/m.py": TOOLED}, {"pkg/m.py": {2}}
    real, ghost, log = _world(tmp_path, files, hidden)
    first = "['y', 'z', 'AttributeError', 'Mock', 1, 0]"
    assert _run(py, real, script).split("\n") == [first, "'NonCallableMagicMock'"]
    assert _run(py, ghost, script).split("\n") == [first, "__GhostGap__"]
    assert _drain(log) == ["gap m.py:2"]


def test_pytest_collecting_doctests_and_a_test_class_on_a_hidden_literal_passes(tmp_path, py):
    if subprocess.run([py, "-c", "import pytest"], capture_output=True).returncode:
        pytest.skip("no pytest for " + py)
    test = ("from pkg.m import Client\n"
            "class TestClient(Client):\n"
            "    def test_get(self):\n"
            "        assert self.get() == 'x'\n")
    files = {"pkg/m.py": TOOLED, "tests/test_client.py": test}
    real, ghost, log = _world(tmp_path, files, {"pkg/m.py": {2}})
    for where in (real, ghost):
        root, env = where
        r = subprocess.run([py, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--doctest-modules", "pkg", "tests"],
                           cwd=root, env=env, capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
        assert r.stdout.strip().split("\n")[-1].startswith("2 passed")
    assert _drain(log) == []


BASES = ("from typing_extensions import Protocol, TypedDict\n"  # 1
         "from .errors import Hooked, StoreError\n"              # 2
         "class Missing(StoreError):\n"                          # 3 hidden: another module's quiet class
         "    pass\n"                                            # 4 hidden
         "class Row(Hooked):\n"                                  # 5 hidden: its __init_subclass__ registers it
         "    pass\n"                                            # 6 hidden
         "class Config(TypedDict):\n"                            # 7 hidden: typing's backport
         "    port: int\n"                                       # 8 hidden
         "class Greeter(Protocol):\n"                            # 9
         "    name: str\n"                                       # 10 hidden
         "    def hello(self) -> str:\n"                         # 11
         "        return 'hello'\n")                             # 12
ERRORS = ("ROWS = []\n"                                   # 1
          "class StoreError(Exception):\n"                # 2
          "    pass\n"                                    # 3
          "class Hooked:\n"                               # 4
          "    def __init_subclass__(cls, **kw):\n"       # 5
          "        ROWS.append(cls.__name__)\n")          # 6


def test_a_hidden_class_statement_is_logged_only_if_its_bases_found_where_it_runs_may_register_it(tmp_path, py):
    te = pytest.importorskip("typing_extensions")
    lib = tmp_path / "lib"
    lib.mkdir()
    shutil.copy(te.__file__, lib / "typing_extensions.py")  # the tasks' environments have it
    # the facts cannot tell another module's quiet class from a hooked one; the loader can
    assert scope_facts(BASES)["effects"] == [3, 5]
    script = "from pkg import m, errors\nprint(errors.ROWS)\n"
    files, hidden = {"pkg/m.py": BASES, "pkg/errors.py": ERRORS}, {"pkg/m.py": {3, 4, 5, 6, 7, 8, 10}}
    real, ghost, log = _world(tmp_path / "n", files, hidden, with_facts=False, path=[str(lib)])
    assert _run(py, real, script) == "['Row']"
    assert _run(py, ghost, script) == "[]" and _drain(log) == []
    _, ghost, log = _world(tmp_path / "f", files, hidden, path=[str(lib)])
    assert _run(py, ghost, script) == "[]"
    assert _drain(log) == ["gap m.py:5"]  # and the Protocol, like typing's, builds nothing on 3.9 either


DECORATED = ("import enum\n"                    # 1
             "from dataclasses import dataclass\n"  # 2
             "from typing import NamedTuple\n"  # 3
             "class Color(enum.Enum):\n"        # 4
             "    RED = 1\n"                    # 5
             "    @classmethod\n"               # 6 hidden
             "    def default(cls):\n"          # 7 hidden
             "        return cls.RED\n"         # 8 hidden
             "@dataclass\n"                     # 9
             "class User:\n"                    # 10
             "    first: str\n"                 # 11
             "    @property\n"                  # 12 hidden
             "    def name(self):\n"            # 13 hidden
             "        return self.first\n"      # 14 hidden
             "class Point(NamedTuple):\n"       # 15
             "    x: int\n"                     # 16
             "    @staticmethod\n"              # 17 hidden
             "    def origin():\n"              # 18 hidden
             "        return 0\n")              # 19 hidden


def test_a_hidden_method_with_pure_decorators_is_no_field_of_a_class_built_from_its_namespace(tmp_path, py):
    script = ("from pkg import m\n"
              "print([list(m.Color.__members__), repr(m.User('a')), repr(m.Point(1)), show(lambda: m.Color.default()),"
              " show(lambda: m.User('a').name)])\n")
    files, hidden = {"pkg/m.py": DECORATED}, {"pkg/m.py": {6, 7, 8, 12, 13, 14, 17, 18, 19}}
    real, ghost, log = _world(tmp_path, files, hidden)
    assert _run(py, real, script) == ("[['RED'], \"User(first='a')\", 'Point(x=1)', '<Color.RED: 1>', \"'a'\"]")
    assert _run(py, ghost, script) == ("[['RED'], \"User(first='a')\", 'Point(x=1)', '__GhostGap__', '__GhostGap__']")
    assert _drain(log) == ["gap m.py:7", "gap m.py:13"]  # the uses, not the classes' creation


DELETED = ("import os\n"                # 1
           "class Square:\n"            # 2
           "    @staticmethod\n"        # 3 hidden
           "    def _scale(x):\n"       # 4 hidden
           "        return 2 * x\n"     # 5 hidden
           "    _sep = os.sep\n"        # 6 hidden
           "    for _i in range(3):\n"  # 7 hidden
           "        pass\n"             # 8 hidden
           "    SIDE = 3\n"             # 9
           "    del _scale, _sep\n"     # 10
           "    if SIDE:\n"             # 11
           "        del _i\n")          # 12


def test_a_name_only_hidden_lines_bind_is_bound_where_they_are_for_a_del_after_them(tmp_path, py):
    # a decorated method, a plain binding and a loop variable: the witnessed del needs them bound
    script = "from pkg import m\nprint([m.Square.SIDE, [hasattr(m.Square, n) for n in ('_scale', '_sep', '_i')]])\n"
    hidden = {"pkg/m.py": {3, 4, 5, 6, 7, 8}}
    real, ghost, log = _world(tmp_path, {"pkg/m.py": DELETED}, hidden)
    assert _run(py, real, script) == "[3, [False, False, False]]"
    assert _run(py, ghost, script) == "[3, [False, False, False]]" and _drain(log) == []
    # a use before the del is still a gap at the hidden line
    used = DELETED.replace("    SIDE = 3\n", "    SIDE = len(_sep) + 2\n")
    real, ghost, log = _world(tmp_path / "used", {"pkg/m.py": used}, hidden)
    script = "import importlib\nprint(show(lambda: importlib.import_module('pkg.m').Square.SIDE))\n"
    assert _run(py, real, script) == "3"
    assert _run(py, ghost, script) == "__GhostGap__" and _drain(log) == ["gap m.py:6"]


def test_the_facts_say_what_the_loader_looks_up_and_a_patch_keeps_only_what_holds():
    src = ("import abc\n"                                   # 1
           "class Base(abc.ABC, metaclass=abc.ABCMeta,\n"   # 2
           "           flag=True):\n"                       # 3 (for an __init_subclass__)
           "    LIMIT = 60 * 60\n"                          # 4 a literal
           "    NAME = 'x'\n"                               # 5 a literal, though not NAME's last binding
           "    NAME = make()\n"                            # 6
           "    @abc.abstractclassmethod\n"                 # 7 pure
           "    def open(cls):\n"                           # 8
           "        pass\n"                                 # 9
           "class Row(dict[str, int]):\n"                   # 10
           "    pass\n")                                    # 11
    f = scope_facts(src)["scopes"]
    assert f["2"]["bases"] == ["abc.ABC"] and f["2"]["head"] == 3
    assert f["2"]["keywords"] == [["metaclass", "abc.ABCMeta"], ["flag", None]]
    assert f["2"]["literals"] == [4, 5] and f["2"]["effects"] == [] and f["2"]["abstract"] == ["open"]
    assert f["10"]["bases"] == ["dict[]"] and "head" not in f["10"]
    facts = scope_facts(src)
    # a line added at the top moves everything; the header's continuation line changed: its bases go
    moved = remap_facts(facts, 11, [(1, 1, [("+", "import os"), (" ", "import abc")])])["scopes"]
    assert moved["3"]["literals"] == [5, 6] and moved["3"]["head"] == 4 and moved["3"]["bases"] == ["abc.ABC"]
    edited = remap_facts(facts, 11, [(3, 3, [("-", "           flag=True):"),
                                             ("+", "           flag=False):")])])["scopes"]
    assert "bases" not in edited["2"] and "keywords" not in edited["2"] and edited["2"]["literals"] == [4, 5]
