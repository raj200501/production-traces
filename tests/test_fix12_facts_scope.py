"""Witnessed statements in a scope that is not theirs, with static facts. The build places a
witnessed line by its indentation in the blocks the lines before it leave open: under a def or
class header it never saw, a line can land in another body at the same depth (a class's methods
in the class above it, a function's lines in a class body) and run there on import. With static
facts a global miss is logged only for a name a hidden line binds, so a NameError there was
silent (benmoran56__esper-81, ilevkivskyi__com2ann-21: pytest collection failed, rc 2, nothing
logged). A statement the facts put in another def or class is now a gap where it stands. Each case
runs on the tasks' Python (3.9) and on this one, and shows the ghost silently wrong first."""

import json
import os
import subprocess

import pytest

from ghostrepo.ghost import FACTS_MANIFEST, KNOWN_SIDECAR, SITECUSTOMIZE, GhostRepo, apply_patch_edits
from ghostrepo.scope import scope_facts


def _ghost(tmp_path, real, hidden, with_facts=True, profile=True):
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir(parents=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    rl = real.split("\n")[:-1]
    lines = {"pkg/__init__.py": {1: ""}, "pkg/m.py": {i + 1: t for i, t in enumerate(rl) if i + 1 not in hidden}}
    facts = {"pkg/m.py": dict(scope_facts(real), **({} if profile else {"indent": None}))} if with_facts else None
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
    (root / "t.py").write_text(script)
    return subprocess.run([py, "t.py"], cwd=root, env=env, capture_output=True, text=True)


def _drain(log):
    """The hits logged since the last call, as 'kind file:line'."""
    hits = [h for h in log.read_text().split("\n") if h] if log.exists() else []
    if log.exists():
        log.unlink()
    return [h.split(" ", 1)[0] + " " + h.rsplit("/", 1)[-1] for h in hits]


def _source(root):
    return (root / "pkg" / "m.py").read_text().split("\n")


ESPER = ("from typing import Type as _Type\n"                                      # 1
         "\n"                                                                      # 2
         "\n"                                                                      # 3
         "class Processor:\n"                                                      # 4
         '    """Base class for all Processors.\n'                                 # 5
         "\n"                                                                      # 6
         "    Processors are added to a World.\n"                                  # 7
         "    The World calls them in turn.\n"                                     # 8 hidden: the docstring is cut
         '    """\n'                                                               # 9 hidden
         "\n"                                                                      # 10 hidden
         "    priority = 0\n"                                                      # 11 hidden
         "\n"                                                                      # 12 hidden
         "    def process(self):\n"                                                # 13 hidden
         "        raise NotImplementedError\n"                                     # 14 hidden
         "\n"                                                                      # 15 hidden
         "\n"                                                                      # 16 hidden
         "class World:\n"                                                          # 17 hidden: never witnessed
         '    """A world."""\n'                                                    # 18 hidden
         "\n"                                                                      # 19 hidden
         "    def __init__(self):\n"                                               # 20 hidden
         "        self._processors = []\n"                                         # 21 hidden
         "\n"                                                                      # 22 hidden
         "    def add_processor(self, processor_instance: Processor, priority=0):\n"  # 23 hidden
         '        """Add a Processor."""\n'                                        # 24: its body, without its def
         "        processor_instance.priority = priority\n"                        # 25
         "        self._processors.append(processor_instance)\n"                   # 26
         "\n"                                                                      # 27
         "    def remove_processor(self, processor_type: _Type[Processor]):\n"     # 28: lands in Processor
         "        for processor in self._processors:\n"                            # 29
         "            if type(processor) is processor_type:\n"                     # 30
         "                self._processors.remove(processor)\n")                   # 31
ESPER_HIDDEN = set(range(8, 24))


def test_a_method_whose_class_header_is_hidden_does_not_run_in_the_class_above(tmp_path, py):
    script = "from pkg import m\nw = m.World()\nw.add_processor(m.Processor())\nprint(len(w._processors))\n"
    root, env = _real(tmp_path, ESPER)
    r = _run(py, root, env, script)
    assert r.stdout.strip() == "1", r.stderr
    # the build puts remove_processor (line 28) in Processor's body, the body of add_processor in a
    # function of the filler's there; without facts the miss of Processor is logged, as any is
    root, log, env = _ghost(tmp_path / "n", ESPER, ESPER_HIDDEN, with_facts=False)
    assert _source(root)[27].startswith("    def remove_processor")
    r = _run(py, root, env, script)
    assert "NameError" in r.stderr and _drain(log) == ["undef m.py:Processor"]
    # with facts only a name a hidden line binds was logged: Processor is bound by a witnessed line,
    # so its miss, which only the misplaced annotation makes, was taken for the real module's own
    root, log, env = _ghost(tmp_path / "f", ESPER, ESPER_HIDDEN)
    r = _run(py, root, env, script)
    assert "__GhostGap__" in r.stderr and "NameError" not in r.stderr, r.stderr
    assert _drain(log) == ["gap m.py:28"]
    # raised where the method stands in the ghost, as Processor's body runs
    assert 'line 28, in Processor' in r.stderr, r.stderr


COM2ANN = ("import re\n"                                        # 1
           "\n"                                                 # 2
           "\n"                                                 # 3
           "class FileData:\n"                                  # 4
           '    """Global data on a file."""\n'                 # 5
           "    def __init__(self, lines):\n"                   # 6
           "        self.lines = lines\n"                       # 7
           "        self.seen = set()\n"                        # 8 hidden
           "\n"                                                 # 9 hidden
           "\n"                                                 # 10 hidden
           "def process_assign(comment, data):\n"               # 11 hidden
           "    lines = data.lines\n"                           # 12 hidden
           "    lvalue_line = lines[comment]\n"                 # 13: lands in FileData's body
           "    data.seen.add(lvalue_line)\n"                   # 14
           "    return lvalue_line\n")                          # 15 hidden


def test_a_function_local_name_used_in_a_class_body_it_lands_in_is_a_gap(tmp_path, py):
    script = "from pkg import m\nd = m.FileData(['a = 1'])\nprint(m.process_assign(0, d), sorted(d.seen))\n"
    root, env = _real(tmp_path, COM2ANN)
    r = _run(py, root, env, script)
    assert r.stdout.strip() == "a = 1 ['a = 1']", r.stderr
    root, log, env = _ghost(tmp_path / "n", COM2ANN, {8, 9, 10, 11, 12, 15}, with_facts=False)
    assert _source(root)[12] == "    lvalue_line = lines[comment]"
    r = _run(py, root, env, script)
    assert "NameError" in r.stderr and _drain(log) == ["undef m.py:lines"]
    # with facts `lines`, local to a function in the real file, is no name of the module's
    root, log, env = _ghost(tmp_path / "f", COM2ANN, {8, 9, 10, 11, 12, 15})
    r = _run(py, root, env, script)
    assert "__GhostGap__" in r.stderr and "NameError" not in r.stderr, r.stderr
    assert _drain(log) == ["gap m.py:13"]


MOVED = ("class Config:\n"                  # 1
         "    debug = False\n"              # 2
         "    level = 1\n"                  # 3 hidden
         "class Cache:\n"                   # 4 hidden
         "    size = 10\n"                  # 5 hidden
         "    def clear(self):\n"           # 6: lands in Config, and binds there without failing
         "        return 'cleared'\n")      # 7


def test_a_misplaced_definition_that_fails_nothing_is_a_gap_too(tmp_path, py):
    # nothing misses a name here: the reconstruction's Config just has a method the real one lacks
    script = "from pkg import m\nprint(hasattr(m.Config, 'clear'))\n"
    root, env = _real(tmp_path, MOVED)
    assert _run(py, root, env, script).stdout.strip() == "False"
    root, log, env = _ghost(tmp_path / "n", MOVED, {3, 4, 5}, with_facts=False)
    assert _run(py, root, env, script).stdout.strip() == "True" and _drain(log) == []  # silently
    root, log, env = _ghost(tmp_path / "f", MOVED, {3, 4, 5})
    r = _run(py, root, env, script)
    assert "__GhostGap__" in r.stderr, r.stdout + r.stderr
    assert _drain(log) == ["gap m.py:6"]


PLACED = ("import os\n"                          # 1
          "\n"                                   # 2
          "class Shape:\n"                       # 3
          '    """A shape."""\n'                 # 4
          "    sides = 0\n"                      # 5
          "    def area(self):\n"                # 6
          "        return 0\n"                   # 7 hidden: a method's body
          "    def name(self):\n"                # 8
          "        return 'shape'\n"             # 9
          "    def scale(self, k):\n"            # 10 hidden: a whole method
          "        return k * self.area()\n"     # 11 hidden
          "\n"                                   # 12
          "class Square(Shape):\n"               # 13
          "    sides = 4\n"                      # 14
          "    def area(self):\n"                # 15
          "        s = self.side\n"              # 16 hidden
          "        return s ** 2\n"              # 17
          "\n"                                   # 18
          "def make(n):\n"                       # 19
          "    s = Square()\n"                   # 20
          "    s.side = n\n"                     # 21
          "    return s\n"                       # 22
          "\n"                                   # 23
          "def sep():\n"                         # 24 hidden: a function, its body seen
          "    return os.sep\n")                 # 25
PLACED_HIDDEN = {7, 10, 11, 16, 24}


def test_where_the_facts_place_every_witnessed_statement_as_built_nothing_is_logged(tmp_path, py):
    # no coverage is lost where the build put each witnessed line in its real scope, and a
    # witnessed body whose def line is hidden goes into the filler's function, which never runs
    script = ("from pkg import m\ns = m.make(3)\n"
              "print(s.name(), m.Square.sides, m.Shape.sides, hasattr(m.Shape, 'sep'), hasattr(m, 'make'))\n")
    root, env = _real(tmp_path, PLACED)
    assert _run(py, root, env, script).stdout.strip() == "shape 4 0 False True"
    root, log, env = _ghost(tmp_path, PLACED, PLACED_HIDDEN)
    assert _source(root)[23] == "def __ghost_fn_24__():"
    r = _run(py, root, env, script)
    assert r.stdout.strip() == "shape 4 0 False True", r.stderr
    assert _drain(log) == []
    # what the hidden lines hold is still a gap where it runs
    r = _run(py, root, env, "from pkg import m\nm.make(3).area()\n")
    assert "__GhostGap__" in r.stderr and _drain(log) == ["gap m.py:16"]


def test_lines_a_patch_adds_are_placed_as_the_patch_places_them(tmp_path, py):
    # the patch rewrites a def line (what its header decides is dropped: the facts list the def
    # the patch put there, over the body's lines) and adds a method after the last line of a class
    # (past the class's span in the facts): none of it, nor the witnessed lines around it, is out
    # of place
    root, log, env = _ghost(tmp_path, PLACED, PLACED_HIDDEN)
    patch = ("diff --git a/pkg/m.py b/pkg/m.py\n--- a/pkg/m.py\n+++ b/pkg/m.py\n"
             "@@ -12,10 +12,12 @@\n"
             " \n class Square(Shape):\n     sides = 4\n-    def area(self):\n+    def area(self, unit=1):\n"
             "         s = self.side\n         return s ** 2\n"
             "+    def corners(self):\n+        return self.sides\n"
             " \n def make(n):\n     s = Square()\n     s.side = n\n")
    apply_patch_edits(str(root), patch)
    facts = json.loads((root / FACTS_MANIFEST).read_text())["pkg/m.py"]
    assert facts["patched"] == [15, 18, 19] and facts["scopes"]["13"]["end"] == 17
    assert facts["scopes"]["15"] == {"kind": "def", "name": "area", "end": 17, "decorators": [], "rewritten": True}
    assert set(range(13, 20)) <= set(json.loads((root / KNOWN_SIDECAR).read_text())["pkg/m.py"]["kept"])
    r = _run(py, root, env, "from pkg import m\ns = m.make(3)\nprint(s.name(), s.corners(), s.area())\n")
    assert r.stdout.strip() == "shape 4 9", r.stderr
    assert _drain(log) == []


SPLIT = ("import os\n"                    # 1 hidden
         "\n"                             # 2
         "class Pop:\n"                   # 3
         "    n = 0\n"                    # 4
         "    def mutate(self):\n"        # 5
         "        self.n = 1\n"           # 6
         "        return self\n"          # 7
         "\n"                             # 8
         "    def size(self):\n"          # 9
         "        return self.n\n")       # 10


def test_lines_a_patch_moves_into_a_def_it_adds_are_where_it_puts_them(tmp_path, py):
    # a def the patch adds in the middle of mutate ends mutate there and takes its last line,
    # which the facts, carried through the patch by line, still put in mutate
    patch = ("diff --git a/pkg/m.py b/pkg/m.py\n--- a/pkg/m.py\n+++ b/pkg/m.py\n"
             "@@ -5,3 +5,6 @@\n     def mutate(self):\n         self.n = 1\n"
             "+    def update(self):\n+        self.n = 2\n+\n         return self\n")
    script = "from pkg import m\np = m.Pop()\nprint(p.mutate(), p.update() is p, p.n, p.size())\n"
    root, env = _real(tmp_path, SPLIT)
    assert subprocess.run(["git", "apply", "-"], input=patch, cwd=root, text=True).returncode == 0
    assert _run(py, root, env, script).stdout.strip() == "None True 2 2"
    root, log, env = _ghost(tmp_path / "g", SPLIT, {1})
    apply_patch_edits(str(root), patch)
    assert _source(root)[6:10] == ["    def update(self):", "        self.n = 2", "", "        return self"]
    r = _run(py, root, env, script)
    assert r.stdout.strip() == "None True 2 2", r.stderr
    assert _drain(log) == []


@pytest.mark.parametrize("hunk, at", [
    # between two of its methods, where the facts show World
    ("@@ -26,2 +26,4 @@\n         self._processors.append(processor_instance)\n \n"
     "+    def count(self):\n+        return len(self._processors)\n", 28),
    # after its last line, where they show no class: World's header comes after the end of Processor
    ("@@ -29,3 +29,6 @@\n         for processor in self._processors:\n"
     "             if type(processor) is processor_type:\n                 self._processors.remove(processor)\n"
     "+\n+    def count(self):\n+        return len(self._processors)\n", 33)], ids=["between", "after"])
def test_a_line_a_patch_adds_in_a_class_whose_header_is_hidden_is_a_gap(tmp_path, py, hunk, at):
    # only the bodies of World's methods were seen, each in a function of the filler's that never
    # runs; a method the patch adds to World lands in Processor's body, where it would bind
    root, log, env = _ghost(tmp_path, ESPER, ESPER_HIDDEN | {28})
    r = _run(py, root, env, "from pkg import m\nprint(hasattr(m.Processor, 'count'))\n")
    assert r.stdout.strip() == "False" and _drain(log) == []
    apply_patch_edits(str(root), "diff --git a/pkg/m.py b/pkg/m.py\n--- a/pkg/m.py\n+++ b/pkg/m.py\n" + hunk)
    assert _source(root)[at - 1] == "    def count(self):"
    r = _run(py, root, env, "from pkg import m\nprint(hasattr(m.Processor, 'count'))\n")
    assert "__GhostGap__" in r.stderr, r.stdout + r.stderr
    assert _drain(log) == ["gap m.py:%d" % at]


STANDIN = {  # a definition whose header is cut, which the build gives up and stands in for
    "def": ("    def clear(self,\n              a,\n              b):\n        return a\n", "clear"),
    "class": ("    class Meta(dict,\n               object):\n        x = 1\n", "Meta"),
    "decorated": ("    @staticmethod\n    def clear(a,\n              b):\n        return a\n", "clear"),
}


@pytest.mark.parametrize("kind", sorted(STANDIN))
def test_a_stand_in_for_a_definition_the_build_gave_up_stands_where_its_line_is(tmp_path, py, kind):
    # a def the build cannot keep becomes a function whose call is a gap, a class an object every
    # use of which is, a def under a kept decorator the filler's function (ghostrepo.ghost
    # _stand_in_lost); each is bound in the blocks that the definition's line lands in
    body, name = STANDIN[kind]
    real = "class Config:\n    debug = False\nclass Cache:\n    size = 10\n" + body
    script = f"from pkg import m\nprint({name!r} in vars(m.Config), {name!r} in vars(m.Cache))\n"
    root, env = _real(tmp_path, real)
    assert _run(py, root, env, script).stdout.strip() == "False True"
    # with Cache's header seen it is bound in Cache, and nothing is logged
    root, log, env = _ghost(tmp_path / "in", real, {4, 6})
    r = _run(py, root, env, script)
    assert r.stdout.strip() == "False True" and _drain(log) == [], r.stderr
    # without, it lands in Config, where it was bound silently
    root, log, env = _ghost(tmp_path / "out", real, {3, 4, 6})
    r = _run(py, root, env, f"from pkg import m\nprint({name!r} in vars(m.Config))\n")
    assert "__GhostGap__" in r.stderr and _drain(log) == ["gap m.py:5"], r.stdout + r.stderr


TAIL = "class Config:\n    debug = False\n    def clear(self,\n              a):\n        return a\nx = 1\n"


@pytest.mark.parametrize("cls, hidden, want, hits", [
    ("", {4}, "True", []), ("class Cache:\n", {3, 5}, "False", ["gap m.py:4", "datagap m.py:9"])])
def test_a_stand_in_bound_after_the_last_line_is_placed_by_the_classes_it_names(tmp_path, py, cls, hidden, want, hits):
    # without a profile of the file's indentation (it does not tokenize, or a patch edited the
    # lines above) the build may bind its stand-in for a method only after the module's last
    # line, through the class it takes the method to be in: that is in place if it is the class
    # the facts name, and else a gap, which the stand-in's own except logs again
    real = TAIL.replace("    def clear", cls + "    def clear")
    script = "from pkg import m\nprint('clear' in vars(m.Config))\n"
    root, env = _real(tmp_path, real)
    assert _run(py, root, env, script).stdout.strip() == want
    root, log, env = _ghost(tmp_path / "g", real, hidden, profile=False)
    assert "try: Config.clear = __ghost_deco__(__file__, %d)(None)" % (2 + len(hidden)) in _source(root)
    r = _run(py, root, env, script)
    assert r.stdout.strip() == want, r.stderr
    assert _drain(log) == hits
