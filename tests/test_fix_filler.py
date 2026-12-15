"""The gap filler must not make witnessed definitions disappear: the indentation profile bounds a
gap's fill (a fill that needs fewer lines gives up fewer witnessed ones), and a witnessed def,
class or decorator line outside a function is never given up silently."""

import os
import subprocess
import sys

import pytest

from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, build_python_file
from ghostrepo.scope import scope_facts

_PY39 = "/root/.local/share/uv/python/cpython-3.9-linux-x86_64-gnu/bin/python3.9"
PYS = [sys.executable] + ([_PY39] if os.path.exists(_PY39) else [])


@pytest.fixture(params=PYS, ids=lambda p: os.path.basename(p))
def py(request):
    return request.param


def _lines(real: str) -> list[str]:
    return real.split("\n")[:-1] if real.endswith("\n") else real.split("\n")


def _known(real: str, hidden: set) -> dict:
    return {i + 1: t for i, t in enumerate(_lines(real)) if i + 1 not in hidden}


def _ghost(tmp_path, real: str, hidden: set, with_facts: bool = True, path: str = "pkg/m.py"):
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir(parents=True, exist_ok=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    lines = {"pkg/__init__.py": {1: ""}, path: _known(real, hidden)}
    lengths = {"pkg/__init__.py": 1, path: len(_lines(real))}
    facts = {path: scope_facts(real)} if with_facts else None
    GhostRepo.from_world(lines, lengths, set(lines), facts=facts).write(str(root))
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")
    return root, log, env


def _run(py, root, env, script):
    (root / "t.py").write_text(script)
    return subprocess.run([py, "t.py"], cwd=root, env=env, capture_output=True, text=True)


def _hits(log):
    return [h for h in log.read_text().split("\n") if h] if log.exists() else []


# The audit's yamlsettings task: the last line of a method that ends in a loop around an open try
# is hidden, and the next method's def follows. Closing the try and the loop as well as the method
# took three lines where the gap had one, so the filler gave up the def: ``load`` was missing from
# the class and every test calling it failed with an AttributeError that nothing logged.
REGISTRY = ("class Registry(object):\n"                  # 1
            "    def _load_first(self, uris):\n"          # 2
            "        for uri in uris:\n"                  # 3
            "            try:\n"                          # 4
            "                return self.fetch(uri)\n"    # 5
            "            except KeyError:\n"              # 6
            "                pass\n"                      # 7
            "\n"                                          # 8
            "        raise IOError('unable to load')\n"   # 9 hidden
            "\n"                                          # 10
            "    def load(self, uris):\n"                 # 11
            "        return self._load_first(uris)\n"     # 12
            "\n"                                          # 13
            "    def fetch(self, uri):\n"                 # 14
            "        return {'a': 1}[uri]\n")             # 15


def test_the_profile_bounds_the_closers_of_a_one_line_gap():
    """With the profile, the hidden line is known to sit in the method body: the try and the loop
    end as witnessed (nothing hidden sits in them), so one ``raise`` at the method body is the
    whole fill and every witnessed line stays."""
    known = _known(REGISTRY, {9})
    src, kind = build_python_file(known, 15, scope_facts(REGISTRY)["indent"])
    assert kind == "filled" and build_python_file.last_kept_lines == sorted(known)
    assert src.split("\n")[8] == "        raise __GhostGap__(9)"


def test_a_method_after_a_hidden_method_tail_stays_callable_and_the_gap_is_loud(tmp_path, py):
    root, log, env = _ghost(tmp_path, REGISTRY, {9})
    r = _run(py, root, env, "from pkg.m import Registry\n"
                            "print(Registry().load(['b', 'a']))\n"
                            "Registry().load(['b'])\n")
    assert r.stdout.split("\n")[0] == "1", r.stderr
    assert "__GhostGap__" in r.stderr and "AttributeError" not in r.stderr
    assert any(h.startswith("gap ") for h in _hits(log)), _hits(log)


def test_a_profile_that_does_not_fit_the_open_blocks_bounds_nothing():
    """A profile low that is no open block's width (the prefix's blocks are not the real file's)
    falls back to closing every open block."""
    from ghostrepo.ghost import _reach
    levels = [[0, "module", False], [4, "def", False], [8, "loop", False], [12, "try", False]]
    assert _reach([8, 12, 4], levels) == {8, 4}
    assert _reach([6], levels) is None


# The audit's RayTracing and pyTenable tasks: a tab-indented file whose profile counted a tab as
# one column (the filler counts 8), and space-indented files with a few docstring lines that start
# with a tab, which switched every fill to tabs. Both made fills Python rejects; the repair that
# followed gave up hundreds of witnessed lines, definitions among them.
TABBED = ("class Axicon(object):\n"           # 1
          "\tdef __init__(self, alpha):\n"     # 2
          "\t\tself.alpha = alpha\n"           # 3
          "\t\tif alpha > 1:\n"                # 4
          "\t\t\talpha = 1\n"                  # 5 hidden
          "\t\tself.n = 1.5\n"                 # 6
          "\n"                                 # 7
          "\tdef deviation(self):\n"           # 8
          "\t\treturn self.alpha * self.n\n")  # 9

DOCTAB = ("def area(w, h):\n"                  # 1
          '    """Area of a rectangle.\n'       # 2
          "\n"                                  # 3
          "\tw: width\n"                        # 4 a docstring line that starts with a tab
          "\th: height\n"                       # 5
          '    """\n'                           # 6
          "    if w < 0:\n"                     # 7
          "        raise ValueError(w)\n"       # 8 hidden
          "    return w * h\n")                 # 9


def test_the_profile_counts_a_tab_as_the_filler_does():
    assert scope_facts(TABBED)["indent"][:6] == [0, 8, 16, 16, 24, 16]
    known = _known(TABBED, {5})
    src, kind = build_python_file(known, 9, scope_facts(TABBED)["indent"])
    assert kind == "filled" and build_python_file.last_kept_lines == sorted(known)
    assert src.split("\n")[4] == "\t\t\traise __GhostGap__(5)"


@pytest.mark.parametrize("with_profile", [True, False])
def test_tab_led_docstring_lines_leave_a_space_indented_file_spaces(with_profile):
    known = _known(DOCTAB, {8})
    src, kind = build_python_file(known, 9, scope_facts(DOCTAB)["indent"] if with_profile else None)
    assert kind == "filled" and build_python_file.last_kept_lines == sorted(known)
    assert src.split("\n")[7] == "        raise __GhostGap__(8)"


# Without the profile (no static facts, or below a patch's first edit) the filler cannot know how
# far out the hidden code reaches, and the fill closes every open block. When that does not fit and
# the next witnessed line lies outside the function, the gap grows back into the function instead:
# over the blank lines before it, then one statement at a time. The fill raises in place of the
# function's lines; in place of the next method it could not.
TIGHT = ("class Registry(object):\n"                  # 1
         "    def _load_first(self, uris):\n"          # 2
         "        for uri in uris:\n"                  # 3
         "            try:\n"                          # 4
         "                return self.fetch(uri)\n"    # 5
         "            except KeyError:\n"              # 6
         "                pass\n"                      # 7
         "        raise IOError('unable to load')\n"   # 8 hidden
         "    def load(self, uris):\n"                 # 9
         "        return self._load_first(uris)\n"     # 10
         "    def fetch(self, uri):\n"                 # 11
         "        return {'a': 1}[uri]\n")             # 12


def test_without_the_profile_a_gap_grows_over_blank_lines_before_it():
    known = _known(REGISTRY, {9})
    src, kind = build_python_file(known, 15)
    kept = build_python_file.last_kept_lines
    assert kind == "filled" and set(known) - set(kept) == {8, 10}  # the blank lines around it
    assert src.split("\n")[10] == REGISTRY.split("\n")[10]


def test_without_the_profile_a_gap_grows_into_the_function_not_over_the_next_method():
    known = _known(TIGHT, {8})
    _, kind = build_python_file(known, 12)
    assert kind == "filled" and set(known) - set(build_python_file.last_kept_lines) == {6, 7}


@pytest.mark.parametrize("real,hidden", [(REGISTRY, {9}), (TIGHT, {8})], ids=["blank", "tight"])
def test_without_facts_the_next_method_stays_and_the_gap_is_loud(tmp_path, py, real, hidden):
    root, log, env = _ghost(tmp_path, real, hidden, with_facts=False)
    r = _run(py, root, env, "from pkg.m import Registry\n"
                            "print(Registry().load(['a']))\n"
                            "Registry().load(['b'])\n")
    assert r.stdout.split("\n")[0] == "1", r.stderr
    assert "AttributeError" not in r.stderr and r.returncode != 0
    assert any(h.split(" ", 1)[0] in ("gap", "tryexit") for h in _hits(log)), _hits(log)


# The general case: whatever makes the filler give up a witnessed definition outside a function
# for good (here a stale view of its def line, which the file cannot compile with), the name it
# binds is a stand-in that logs when used, in the class or module that the definition is in.
def _ghost_known(tmp_path, known: dict, total: int, path: str = "pkg/m.py"):
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir(parents=True, exist_ok=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    lines = {"pkg/__init__.py": {1: ""}, path: known}
    GhostRepo.from_world(lines, {"pkg/__init__.py": 1, path: total}, set(lines)).write(str(root))
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")
    return root, log, env


STALE = {1: "class A:",
         2: "    def f(self):",
         3: "        return 1",
         5: "    def g(self):",          # the start of a segment that does not compile
         6: "        return 2",
         7: "    def h(self): +",        # stale: no longer the real line
         8: "        return 3",
         9: "",
         10: "x = A().f()"}


@pytest.mark.parametrize("blank", [True, False], ids=["in_class", "module_end"])
def test_a_definition_the_filler_gives_up_is_a_stand_in_that_logs(tmp_path, py, blank):
    known = dict(STALE) if blank else {k: t for k, t in STALE.items() if k != 9}
    _, kind = build_python_file(known, 10)
    assert kind == "filled" and 7 in set(known) - set(build_python_file.last_kept_lines)
    assert sorted(build_python_file.last_lost) == [7]  # the repair gave up g's line too: put back
    root, log, env = _ghost_known(tmp_path, known, 10)
    r = _run(py, root, env, "from pkg.m import A, x\n"
                            "print(x, hasattr(A, 'f'))\n"
                            "A().h()\n")
    assert r.stdout.split("\n")[0] == "1 True", r.stderr
    assert "__GhostGap__" in r.stderr and "AttributeError" not in r.stderr
    assert any(h.startswith("gap ") and h.endswith("m.py:7") for h in _hits(log)), _hits(log)


def test_each_class_gets_the_stand_ins_of_its_own_definitions(tmp_path, py):
    known = {1: "class Outer:", 2: "    class Inner:", 3: "        def a(self):", 4: "            return 1",
             6: "        def b(self): +",    # stale: no longer the real line
             7: "            return 2",
             8: "    def c(self): +",        # stale too
             9: "        return 3"}
    _, kind = build_python_file(known, 9)
    assert kind == "filled" and sorted(build_python_file.last_lost) == [6, 8]
    root, log, env = _ghost_known(tmp_path, known, 9)
    for call, line in (("Outer.Inner().b()", 6), ("Outer().c()", 8)):
        log.unlink(missing_ok=True)
        r = _run(py, root, env, f"from pkg.m import Outer\nprint(Outer.Inner().a())\n{call}\n")
        assert r.stdout.split("\n")[0] == "1" and "__GhostGap__" in r.stderr, (r.stdout, r.stderr)
        assert any(h.startswith("gap ") and h.endswith(f"m.py:{line}") for h in _hits(log)), _hits(log)


def test_a_decorator_the_filler_gives_up_makes_its_definition_a_stand_in(tmp_path, py):
    """Kept, the def alone would bind the undecorated function: ``A().size`` a bound method
    where the real one is 3, and nothing logged."""
    known = {1: "class A:", 2: "    def f(self):", 3: "        return 1",  # 4 hidden
             5: "    @property)",            # stale: no longer the real line
             6: "    def size(self):", 7: "        return 3"}
    _, kind = build_python_file(known, 7)
    assert kind == "filled" and set(known) - set(build_python_file.last_kept_lines) == {5}
    root, log, env = _ghost_known(tmp_path, known, 7)
    r = _run(py, root, env, "from pkg.m import A\nprint(A().f())\nprint(A().size)\n")
    assert r.stdout.split("\n")[0] == "1" and "__GhostGap__" in r.stderr, (r.stdout, r.stderr)
    assert any(h.startswith("gap ") and h.endswith("m.py:5") for h in _hits(log)), _hits(log)


def test_a_given_up_decorator_stands_in_where_it_was(tmp_path, py):
    """A setter decorates the property later in the class body: had the def been bound
    undecorated until the class ends, ``size.setter`` would fail the import with an
    AttributeError that nothing logs."""
    known = {1: "class A:", 2: "    def f(self):", 3: "        return 1",  # 4 hidden
             5: "    @property)",            # stale: no longer the real line
             6: "    def size(self):", 7: "        return 3",
             8: "    @size.setter", 9: "    def size(self, v):", 10: "        pass"}
    src, kind = build_python_file(known, 10)
    assert kind == "filled" and src.split("\n")[4] == "    @__ghost_deco__(__file__, 5)"
    root, log, env = _ghost_known(tmp_path, known, 10)
    r = _run(py, root, env, "from pkg.m import A\n")
    assert "__GhostGap__" in r.stderr and "AttributeError" not in r.stderr, r.stderr
    assert any(h.startswith("gap ") and h.endswith("m.py:5") for h in _hits(log)), _hits(log)


def test_the_stand_ins_survive_a_patch_to_the_file(tmp_path, py):
    import json
    from ghostrepo.ghost import KNOWN_SIDECAR, apply_patch_edits
    root, log, env = _ghost_known(tmp_path, dict(STALE), 10)
    assert json.loads((root / KNOWN_SIDECAR).read_text())["pkg/m.py"]["lost"] == {"7": STALE[7]}
    patch = ("diff --git a/pkg/m.py b/pkg/m.py\n--- a/pkg/m.py\n+++ b/pkg/m.py\n"
             "@@ -1,3 +1,3 @@\n class A:\n     def f(self):\n-        return 1\n+        return 10\n")
    assert apply_patch_edits(str(root), patch) == ["pkg/m.py"]
    # the rebuild has the given-up def line back, gives it up again, and stands in for it again
    assert (root / "pkg/m.py").read_text().split("\n")[4] == STALE[5]
    for call, line in (("A().g()", 6), ("A().h()", 7)):
        log.unlink(missing_ok=True)
        r = _run(py, root, env, f"from pkg.m import A, x\nprint(x)\n{call}\n")
        assert r.stdout.split("\n")[0] == "10" and "__GhostGap__" in r.stderr, (r.stdout, r.stderr)
        assert any(h.startswith("gap ") and h.endswith(f"m.py:{line}") for h in _hits(log)), _hits(log)


# At module level the partial-module hooks log a lookup of a missing name, which a stand-in would
# not get from an ``except`` clause or an ``is`` test: a module-level definition given up gets one
# only where another binding would answer the lookup instead (here the stale first ``h``).
MODULE = {1: "import os",
          2: "def h():", 3: "    return 1",
          5: "def h(): +",                   # the real one; stale: no longer the real line
          6: "    return 2",
          7: "x = 1"}


@pytest.mark.parametrize("redefined", [True, False], ids=["redefined", "only"])
def test_a_module_level_definition_given_up_is_loud_when_looked_up(tmp_path, py, redefined):
    known = dict(MODULE) if redefined else {k: t for k, t in MODULE.items() if k not in (2, 3)}
    src, kind = build_python_file(known, 7)
    assert kind == "filled" and sorted(build_python_file.last_lost) == [5]
    assert ("def h(*a, **k): __ghost_gap_at__(__file__, 5)" in src.split("\n")) == redefined
    root, log, env = _ghost_known(tmp_path, known, 7)
    r = _run(py, root, env, "import pkg.m\nprint(pkg.m.h())\n")
    assert r.returncode != 0 and r.stdout == "", (r.stdout, r.stderr)
    want = ("gap ", "m.py:5") if redefined else ("undef ", "m.py.h")
    assert any(h.startswith(want[0]) and h.endswith(want[1]) for h in _hits(log)), _hits(log)
