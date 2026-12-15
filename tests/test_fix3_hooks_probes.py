"""Where one fix's hooks meet another's (a review of the merged hooks):

* the class-level facts ask the package of a hidden class statement's base for its file, to tell
  the standard library from the repository. When the package is a namespace stand-in (its
  __init__.py never seen), its module __getattr__ took that for the program asking for the
  package's file and logged "nsinit": every run that imported such a module abstained;
* the stand-in for a def the build gave up raises a gap when called, but its signature,
  annotations and docstring were a plain function's, where the filler's function for a hidden def
  has __ghost_sig__'s: a kept decorator that reads them (functools.singledispatch's register)
  failed the import with nothing logged, and inspect.signature, getdoc and get_type_hints answered
  wrongly, silently, with static facts or without;
* a path below a dotted name known only to exist (written as an empty file, it may be a directory:
  changelog.d) was a missing path like any other ("nofile", any tier), where one below an undotted
  name is a gap ("pathgap"); a write there was not logged at all.

Each case runs on the tasks' Python (3.9) and on this one."""

import os
import subprocess
import sys

import pytest

from ghostrepo.ghost import NAME_ONLY_MANIFEST, SITECUSTOMIZE, UNKNOWN_INIT_MANIFEST, GhostRepo, build_python_file, \
    write_unknown_inits
from ghostrepo.scope import scope_facts

_PY39 = "/root/.local/share/uv/python/cpython-3.9-linux-x86_64-gnu/bin/python3.9"
PYS = [sys.executable] + ([_PY39] if os.path.exists(_PY39) else [])

# each outcome as its value's repr, or its exception's type name (a gap is a BaseException)
SHOW = ("def show(f):\n"
        "    try:\n"
        "        return repr(f())\n"
        "    except BaseException as ex:\n"
        "        return type(ex).__name__\n")


@pytest.fixture(params=PYS, ids=lambda p: os.path.basename(p))
def py(request):
    return request.param


def _rows(src: str) -> list:
    return src.split("\n")[:-1]


def _all(src: str, hidden=(), stale=None) -> dict:
    out = {i + 1: t for i, t in enumerate(_rows(src)) if i + 1 not in hidden}
    out.update(stale or {})
    return out


def _trees(tmp_path, files: dict, lines: dict, exists=(), facts=True, nsdirs=False):
    """The real tree of ``files`` (path -> text) and its reconstruction from ``lines`` (path ->
    witnessed lines; a file not in it is unknown) and ``exists`` (more names known to exist), with
    the static facts of its Python files if ``facts``: (root, environment) for each, and the
    ghost's hit log."""
    real, ghost, site = tmp_path / "real", tmp_path / "ghost", tmp_path / "site"
    site.mkdir(parents=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    for p, src in files.items():
        (real / p).parent.mkdir(parents=True, exist_ok=True)
        (real / p).write_text(src)
    lengths = {p: len(_rows(files[p])) for p in lines}
    fx = {p: scope_facts(files[p]) for p in lines if p.endswith(".py")} if facts else None
    GhostRepo.from_world(lines, lengths, set(lines) | set(exists), facts=fx).write(str(ghost))
    if nsdirs:
        write_unknown_inits(str(ghost))
    log = tmp_path / "hits.log"
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return ((real, dict(env, PYTHONPATH=str(real))),
            (ghost, dict(env, GHOST_ROOT=str(ghost), GHOST_HIT_LOG=str(log),
                         PYTHONPATH=os.pathsep.join([str(site), str(ghost)]))),
            log)


def _run(py, where, script):
    root, env = where
    (root / "t.py").write_text(SHOW + script)
    r = subprocess.run([py, "t.py"], cwd=root, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip().split("\n")


def _drain(log, where):
    """The hits logged since the last call, with paths relative to the ghost's root."""
    hits = log.read_text().splitlines() if log.exists() else []
    if log.exists():
        log.unlink()
    for r in {str(where[0]), os.path.realpath(where[0])}:
        hits = [h.replace(r + os.sep, "") for h in hits]
    return hits


# mypkg's __init__.py was never seen, so mypkg is a namespace stand-in; models.py hides a class
# statement on a class of the package
BASE = "class Base:\n    pass\n"
MODELS = ("from mypkg.base import Base\n"   # 1
          "\n"                              # 2
          "\n"                              # 3
          "class Seen(Base):\n"             # 4
          "    def f(self):\n"              # 5
          "        return 1\n"              # 6
          "\n"                              # 7
          "\n"                              # 8
          "class Hidden(Base):\n"           # 9 hidden
          "    x = 1\n")                    # 10 hidden


def test_the_class_facts_asking_a_namespace_stand_in_for_its_file_are_not_the_program_asking(tmp_path, py):
    """Where the hidden class statement would run, the facts' hook asks whether Base's package
    comes with Python, by the package's file: the answer is the same with the real (empty)
    __init__.py, and the program asked nothing. The program asking still logs."""
    files = {"mypkg/__init__.py": "", "mypkg/base.py": BASE, "mypkg/models.py": MODELS}
    lines = {"mypkg/base.py": _all(BASE), "mypkg/models.py": _all(MODELS, {9, 10})}
    real, ghost, log = _trees(tmp_path, files, lines, nsdirs=True)
    assert (ghost[0] / UNKNOWN_INIT_MANIFEST).read_text() == "mypkg\n"
    use = "from mypkg.models import Seen\nprint(Seen().f())\n"
    assert _run(py, real, use) == _run(py, ghost, use) == ["1"]
    assert _drain(log, ghost) == []
    ask = "import mypkg.models, mypkg\nprint(show(lambda: mypkg.__file__ is None))\n"
    assert _run(py, real, ask) == ["False"]
    assert _run(py, ghost, ask) == ["AttributeError"]
    assert _drain(log, ghost) == ["nsinit mypkg"]


# functools.singledispatch's register reads the annotation of the function it decorates; the
# trace showed line 10 stale, so the build gives the def up under its kept decorator
FMT = ("import functools\n"             # 1
       "\n"                             # 2
       "\n"                             # 3
       "@functools.singledispatch\n"    # 4
       "def fmt(x):\n"                  # 5
       "    return 'obj'\n"             # 6
       "\n"                             # 7
       "\n"                             # 8 hidden
       "@fmt.register\n"                # 9
       "def _(x: int):\n"               # 10 seen stale
       "    return 'int'\n")            # 11


@pytest.mark.parametrize("facts", [True, False], ids=["facts", "nofacts"])
def test_a_def_given_up_under_a_decorator_that_reads_its_annotations_is_a_gap(tmp_path, py, facts):
    known = _all(FMT, {8}, {10: "def _(x: int): +"})
    src, kind = build_python_file(dict(known), len(_rows(FMT)))
    assert kind == "filled" and src.split("\n")[8:10] == ["@fmt.register",
                                                          "def _(*a, **k): __ghost_gap_at__(__file__, 10)"]
    files = {"pkg/__init__.py": "", "pkg/fmt.py": FMT}
    real, ghost, log = _trees(tmp_path, files, {"pkg/__init__.py": {}, "pkg/fmt.py": known}, facts=facts)
    use = "print(show(lambda: __import__('pkg.fmt', fromlist=['fmt']).fmt('a')))\n"
    assert _run(py, real, use) == ["'obj'"]
    # the stand-in's annotations are the given-up def's: reading them is a gap (it was a TypeError)
    assert _run(py, ghost, use) == ["__GhostGap__"]
    assert _drain(log, ghost) == ["gap pkg/fmt.py:10"]


LOST = ("class K:\n"                               # 1
        "    def first(self):\n"                   # 2
        "        return 'first'\n"                 # 3
        "\n"                                       # 4 hidden
        "    def second(self, n: int) -> str:\n"   # 5 seen stale: the build gives it up
        "        '''Second.'''\n"                  # 6
        "        return 'second' * n\n")           # 7
READS = ("str(inspect.signature(m.K.second))", "inspect.getdoc(m.K.second)",
         "typing.get_type_hints(m.K.second)", "dict(m.K.second.__annotations__)")


@pytest.mark.parametrize("facts", [True, False], ids=["facts", "nofacts"])
def test_what_a_def_given_up_says_of_itself_is_a_gap(tmp_path, py, facts):
    """Its signature, docstring and annotations were (*a, **k), None and {}, silently."""
    known = _all(LOST, {4}, {5: "    def second(self, n: int) -> str: +"})
    files = {"pkg/__init__.py": "", "pkg/m.py": LOST}
    real, ghost, log = _trees(tmp_path, files, {"pkg/__init__.py": {}, "pkg/m.py": known}, facts=facts)
    reads = "import inspect, typing\nimport pkg.m as m\n" + "".join(f"print(show(lambda: {r}))\n" for r in READS)
    assert _run(py, real, reads) == ["'(self, n: int) -> str'", "'Second.'"] + [
        "{'n': <class 'int'>, 'return': <class 'str'>}"] * 2
    assert _run(py, ghost, reads) == ["__GhostGap__"] * 4
    assert _drain(log, ghost) == ["gap pkg/m.py:5"] * 4
    # the witnessed method beside it is untouched, and nothing is logged
    use = "import inspect\nimport pkg.m as m\nprint(m.K().first(), inspect.signature(m.K.first), m.K.first.__doc__)\n"
    assert _run(py, real, use) == _run(py, ghost, use) == ["first (self) None"]
    assert _drain(log, ghost) == []


@pytest.mark.parametrize("code, hits", [
    # below the dotted name: it may be a directory, whose contents are unknown
    ("os.path.exists('changelog.d/123.bugfix.md')", ["pathgap changelog.d"]),
    ("pathlib.Path('changelog.d/sub/x.md').is_file()", ["pathgap changelog.d"]),
    ("open('changelog.d/123.bugfix.md').read()", ["pathgap changelog.d"]),
    ("os.listdir('changelog.d/sub')", ["pathgap changelog.d"]),
    ("open('changelog.d/124.feature.md', 'w')", ["pathgap changelog.d"]),
    ("os.makedirs('changelog.d/sub', exist_ok=True)", ["pathgap changelog.d"]),
    # the name itself, as before: present, as in the real repository; listing it and reading it
    # are gaps
    ("os.path.exists('changelog.d')", []),
    ("os.listdir('changelog.d')", ["dirgap changelog.d"]),
    ("open('changelog.d').read()", ["datagap changelog.d"]),
    ("os.path.exists('pkg/missing.txt')", ["nofile pkg/missing.txt"]),
])
def test_a_path_below_a_dotted_name_known_only_to_exist_is_a_gap(tmp_path, py, code, hits):
    # an ls showed changelog.d and nothing in it: no name without a dot is known only to exist
    _, ghost, log = _trees(tmp_path, {"pkg/__init__.py": ""}, {"pkg/__init__.py": {}}, exists={"changelog.d"})
    assert (ghost[0] / NAME_ONLY_MANIFEST).read_text() == "changelog.d\n" and (ghost[0] / "changelog.d").is_file()
    _run(py, ghost, f"import os, pathlib\ntry:\n    {code}\nexcept OSError:\n    pass\n")
    assert _drain(log, ghost) == hits


NEWS = ("import os\n"
        "\n"
        "\n"
        "def read(d):\n"
        "    try:\n"
        "        with open(os.path.join(d, '123.bugfix.md')) as fh:\n"
        "            return fh.read().strip()\n"
        "    except OSError as ex:\n"
        "        return type(ex).__name__\n"
        "\n"
        "\n"
        "def has(d):\n"
        "    return os.path.exists(os.path.join(d, '123.bugfix.md'))\n")


@pytest.mark.parametrize("d", ["changelog.d", "templates"])
def test_a_dotted_name_known_only_to_exist_is_as_loud_below_as_one_without_a_dot(tmp_path, py, d):
    """The review's case: an ls at the root showed changelog.d (with a dot: an empty file) and
    templates (without: not made); the real repository has a fragment in each."""
    files = {"pkg/__init__.py": "", "pkg/news.py": NEWS, "changelog.d/123.bugfix.md": "Fix a bug.\n",
             "templates/123.bugfix.md": "Fix a bug.\n"}
    lines = {"pkg/__init__.py": {}, "pkg/news.py": _all(NEWS)}
    real, ghost, log = _trees(tmp_path, files, lines, exists={"changelog.d", "templates"})
    script = f"from pkg import news\nprint(news.read({d!r}))\nprint(news.has({d!r}))\n"
    assert _run(py, real, script) == ["Fix a bug.", "True"]
    assert _run(py, ghost, script)[1] == "False"
    assert _drain(log, ghost) == [f"pathgap {d}"] * 2
