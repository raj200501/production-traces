"""Witnessed statements out of place with static facts, after the review of the facts-scope fix
(test_fix12_facts_scope.py). Three ways one still ran, or a name went missing, with nothing logged:

* a patch that rewrote a def or class line dropped the definition from the facts, and with it the
  check: a method whose class header is hidden ran in the class above when the patch rewrote that
  class's line, or its own;
* under a clause header the build never saw (an else) a witnessed statement lands in another
  branch of the same module or class body, and ran when that branch did;
* a name bound on a line the patch added, which the rebuild lacks (after a hidden line it joins
  the gap), was in no fact: a miss of it was taken for the real module's own.

Each case runs on the tasks' Python (3.9) and on this one, against the real file first."""

import json
import os
import subprocess

import pytest

from ghostrepo.ghost import FACTS_MANIFEST, SITECUSTOMIZE, GhostRepo, apply_patch_edits, remap_facts, split_patch_ops
from ghostrepo.scope import scope_facts

HEAD = "diff --git a/pkg/m.py b/pkg/m.py\n--- a/pkg/m.py\n+++ b/pkg/m.py\n"


def _ghost(tmp_path, real, hidden, patch=None):
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir(parents=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    rl = real.split("\n")[:-1]
    lines = {"pkg/__init__.py": {1: ""}, "pkg/m.py": {i + 1: t for i, t in enumerate(rl) if i + 1 not in hidden}}
    facts = {"pkg/m.py": scope_facts(real)}
    GhostRepo.from_world(lines, {"pkg/__init__.py": 1, "pkg/m.py": len(rl)}, set(lines), facts=facts).write(str(root))
    if patch:
        apply_patch_edits(str(root), HEAD + patch)
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")
    return root, log, env


def _real(tmp_path, real, patch=None):
    root = tmp_path / "real"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "m.py").write_text(real)
    if patch:
        subprocess.run(["git", "apply", "-"], input=HEAD + patch, cwd=root, text=True, check=True)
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


# 1. A def or class line the patch rewrites still places the lines of its body

CONFIG = ("import sys\n"                       # 1
          "\n"                                 # 2
          "class Config:\n"                    # 3: the patch rewrites it
          "    debug = False\n"                # 4
          "\n"                                 # 5
          "if sys.version_info >= (3, 0):\n"   # 6 hidden
          "    Config.debug = True\n")         # 7: lands in Config's body
CONFIG_PATCH = "@@ -2,3 +2,3 @@\n \n-class Config:\n+class Config(object):\n     debug = False\n"


def test_a_statement_landing_in_a_class_whose_line_the_patch_rewrote_is_a_gap(tmp_path, py):
    script = "from pkg import m\nprint(m.Config.debug)\n"
    root, env = _real(tmp_path, CONFIG, CONFIG_PATCH)
    assert _run(py, root, env, script).stdout.strip() == "True"
    # it ran in Config's body, before Config is bound: a NameError taken for the real module's own
    root, log, env = _ghost(tmp_path / "g", CONFIG, {6}, CONFIG_PATCH)
    r = _run(py, root, env, script)
    assert "__GhostGap__" in r.stderr and "NameError" not in r.stderr, r.stderr
    assert _drain(log) == ["gap m.py:7"]


WORLD = ("class Processor:\n"                      # 1: the patch rewrites it
         "    priority = 0\n"                      # 2
         "    def process(self):\n"                # 3 hidden
         "        return 1\n"                      # 4 hidden
         "class World:\n"                          # 5 hidden: the patch rewrites it too
         "    size = 0\n"                          # 6 hidden
         "    def add(self, p: Processor):\n"      # 7: lands in Processor's body
         "        return p\n")                     # 8
WORLD_PATCH = ("@@ -1,2 +1,2 @@\n-class Processor:\n+class Processor(object):\n     priority = 0\n"
               "@@ -4,3 +4,3 @@\n         return 1\n-class World:\n+class World(object):\n     size = 0\n")


def test_a_method_of_a_class_whose_hidden_line_the_patch_rewrote_is_a_gap_where_it_lands(tmp_path, py):
    # the rewritten World line follows a hidden one: the rebuild lacks it, the facts keep World
    script = "from pkg import m\nprint(m.World().add(m.Processor()) is not None)\n"
    root, env = _real(tmp_path, WORLD, WORLD_PATCH)
    assert _run(py, root, env, script).stdout.strip() == "True"
    root, log, env = _ghost(tmp_path / "g", WORLD, {3, 4, 5, 6}, WORLD_PATCH)
    r = _run(py, root, env, script)
    assert "__GhostGap__" in r.stderr and "NameError" not in r.stderr, r.stderr
    assert _drain(log) == ["gap m.py:7"]
    facts = json.loads((root / FACTS_MANIFEST).read_text())["pkg/m.py"]
    assert {k: (f["name"], f.get("rewritten")) for k, f in facts["scopes"].items() if f["kind"] == "class"} == {
        "1": ("Processor", True), "5": ("World", True)}


ENDED = ("class Processor:\n"     # 1
         "    priority = 0\n"     # 2 hidden
         "    level = 1\n"        # 3 hidden
         "    kind = 'p'\n"       # 4 hidden
         "\n"                     # 5 hidden
         "class World:\n"         # 6 hidden: the patch rewrites it
         "    size = 10\n"        # 7 hidden
         "    name = 'w'\n"       # 8 hidden
         "    # end\n")           # 9
ENDED_PATCH = ("@@ -3,7 +3,9 @@\n     level = 1\n     kind = 'p'\n \n-class World:\n+class World(object):\n"
               "     size = 10\n     name = 'w'\n     # end\n+    def count(self):\n+        return self.size\n")


def test_a_method_the_patch_adds_to_a_class_whose_line_it_rewrote_does_not_run_in_the_class_above(tmp_path, py):
    script = "from pkg import m\nprint(hasattr(m.Processor, 'count'), m.World().count())\n"
    root, env = _real(tmp_path, ENDED, ENDED_PATCH)
    assert _run(py, root, env, script).stdout.strip() == "False 10"
    # count, added after the last line of World, lands in Processor; World's header comes between
    root, log, env = _ghost(tmp_path / "g", ENDED, set(range(2, 9)), ENDED_PATCH)
    r = _run(py, root, env, "from pkg import m\nprint(hasattr(m.Processor, 'count'))\n")
    assert "__GhostGap__" in r.stderr, r.stdout + r.stderr
    assert _drain(log) == ["gap m.py:10"]


MERGED = ("import os\n"        # 1 hidden
          "\n"                 # 2
          "class A:\n"         # 3
          "    x = 1\n"        # 4
          "class B:\n"         # 5: the patch removes it, and puts no def or class there
          "    y = 2\n"        # 6: now in A
          "    def m(self):\n"  # 7
          "        return self.y\n")  # 8
MERGED_PATCH = "@@ -4,3 +4,2 @@\n     x = 1\n-class B:\n     y = 2\n"


def test_lines_whose_class_line_the_patch_removed_are_in_place_below_lines_the_build_all_has(tmp_path, py):
    # the facts no longer say which class B's lines are in (remap_facts: unplaced), but the build
    # has every line from A's header to them, so they are where they run in A
    script = "from pkg import m\nprint(m.A.y, m.A().m())\n"
    root, env = _real(tmp_path, MERGED, MERGED_PATCH)
    assert _run(py, root, env, script).stdout.strip() == "2 2"
    root, log, env = _ghost(tmp_path / "g", MERGED, {1}, MERGED_PATCH)
    r = _run(py, root, env, script)
    assert r.stdout.strip() == "2 2", r.stderr
    assert _drain(log) == []
    facts = json.loads((root / FACTS_MANIFEST).read_text())["pkg/m.py"]
    assert facts["unplaced"] == [[5, 7]] and {"y", "m"} <= set(facts["unsure"])
    # with a line of A hidden above them nothing says they are in A: a gap where they run
    real = MERGED.replace("    x = 1\n", "    x = 1\n    z = 3\n    w = 4\n")
    patch = "@@ -6,3 +6,2 @@\n     w = 4\n-class B:\n     y = 2\n"
    root, log, env = _ghost(tmp_path / "h", real, {1, 5}, patch)
    r = _run(py, root, env, script)
    assert "__GhostGap__" in r.stderr and _drain(log) == ["gap m.py:7"], r.stdout + r.stderr


# 2. A witnessed statement in another branch of the same module or class body

BRANCH = ("import sys\n"                          # 1
          "if sys.version_info < (3, 0):\n"       # 2
          "    text = unicode\n"                  # 3
          "else:\n"                               # 4 hidden: line 5 lands in the if body
          "    text = str\n")                     # 5


@pytest.mark.parametrize("indent, hits", [("", ["gap m.py:5", "undef m.py.text"]), ("    ", ["gap m.py:6"])],
                         ids=["module", "class"])
def test_a_statement_the_build_puts_in_another_branch_is_a_gap(tmp_path, py, indent, hits):
    # in the if body it does not run on Python 3: text was missing, and taken for missing in the
    # real module too; now it is a gap there, and its binding, hidden, is signalled in the else
    real = BRANCH if not indent else "import sys\nclass Compat:\n" + "".join(
        indent + x + "\n" for x in BRANCH.split("\n")[1:-1])
    obj = "m" if not indent else "m.Compat"
    script = "from pkg import m\nprint(%s.text)\n" % obj
    root, env = _real(tmp_path, real)
    assert _run(py, root, env, script).stdout.strip() == "<class 'str'>"
    root, log, env = _ghost(tmp_path / "g", real, {4} if not indent else {5})
    r = _run(py, root, env, script)
    assert "AttributeError" in r.stderr, r.stdout + r.stderr
    assert _drain(log) == hits


FLAGGED = ("import os\n"                                 # 1
           "FLAG = bool(os.environ.get('GX_FLAG'))\n"    # 2
           "if FLAG:\n"                                  # 3
           "    A = 1\n"                                 # 4
           "    B = 2\n"                                 # 5
           "    C = 3\n"                                 # 6
           "else:\n"                                     # 7 hidden: D lands in the if body
           "    D = 4\n")                                # 8
FLAGGED_PATCH = "@@ -4,2 +4,3 @@\n     A = 1\n+    A2 = 1\n     B = 2\n"


@pytest.mark.parametrize("flag", ["", "1"], ids=["else", "if"])
def test_a_statement_whose_branch_the_patch_changed_is_a_gap_unless_the_build_has_every_line_above(
        tmp_path, py, flag):
    # the patch adds a line to the if body: where its later lines sit the facts no longer say
    # (remap_facts drops where), and D is only in place if no line from the if to D is hidden
    script = "from pkg import m\ntry:\n    print(m.D)\nexcept AttributeError:\n    print('undefined')\n"
    root, env = _real(tmp_path, FLAGGED, FLAGGED_PATCH)
    env["GX_FLAG"] = flag
    assert _run(py, root, env, script).stdout.strip() == ("undefined" if flag else "4")
    root, log, env = _ghost(tmp_path / "g", FLAGGED, {7}, FLAGGED_PATCH)
    env["GX_FLAG"] = flag
    r = _run(py, root, env, script)
    if flag:  # D = 4 ran in the if body: D was 4, silently
        assert "__GhostGap__" in r.stderr and _drain(log) == ["gap m.py:9"], r.stdout + r.stderr
    else:  # it did not run: D was missing, silently
        assert r.stdout.strip() == "undefined" and _drain(log) == ["undef m.py.D"], r.stderr


PLACED = {  # each witnessed statement where the build puts it: nothing is logged
    "module else": ("import sys\nif sys.version_info < (3, 0):\n    text = unicode\nelse:\n    other = 1\n"
                    "    text = str\n", {5}, "print(m.text)", "<class 'str'>"),
    "class elif and try": ("import sys\nclass K:\n    if sys.platform == 'nope':\n        a = 1\n"
                           "    elif sys.platform == 'nope2':\n        a = 2\n    else:\n        a = 3\n    try:\n"
                           "        import json as j\n    except ImportError:\n        j = None\n    b = 4\n",
                           {13}, "print(m.K.a, m.K.j is not None)", "3 True"),
    "nested": ("import functools, io\nDEBUG = False\nif not DEBUG:\n    @functools.lru_cache()\n    def f():\n"
               "        return 1\n    with io.StringIO() as buf:\n        buf.write('x')\n        if True:\n"
               "            val = buf.getvalue()\nelse:\n    def f():\n        return 2\n    val = ''\n",
               {14}, "print(m.f(), m.val)", "1 x"),
    "for else": ("items = [1, 2]\nfor i in items:\n    x = i\nelse:\n    done = True\nZ = 3\n", {2},
                 "print(m.done, m.Z)", "True 3"),
}


@pytest.mark.parametrize("name", sorted(PLACED))
def test_statements_in_their_own_branch_are_not_gaps(tmp_path, py, name):
    # a for whose header is hidden gets the filler's `if __ghost_datagap__(k):` before its
    # witnessed else, which logs only if it runs: below it nothing is checked
    real, hidden, expr, want = PLACED[name]
    script = "from pkg import m\n" + expr + "\n"
    root, env = _real(tmp_path, real)
    assert _run(py, root, env, script).stdout.strip() == want
    root, log, env = _ghost(tmp_path / "g", real, hidden)
    r = _run(py, root, env, script)
    assert r.stdout.strip() == want, r.stderr
    assert _drain(log) == ([] if name != "for else" else ["datagap m.py:2"])


@pytest.mark.parametrize("patch, script, want", [
    ("@@ -5,5 +5,5 @@\n     return os.sep\n \n class A:\n-    def m(self):\n+    def m(self, k=0):\n         return 2\n",
     "print(m.helper(), m.A().m())", "/ 2"),
    ("@@ -6,3 +6,3 @@\n \n-class A:\n+class A(object):\n     def m(self):\n",
     "print(m.A().m(), m.A.size)", "2 10")], ids=["def", "class"])
def test_a_def_or_class_line_rewritten_after_lines_the_build_has_loses_nothing(tmp_path, py, patch, script, want):
    real = ("import os\nX = 1\n\ndef helper():\n    return os.sep\n\nclass A:\n    def m(self):\n        return 2\n"
            "    size = 10\n")
    script = "from pkg import m\n" + script + "\n"
    root, env = _real(tmp_path, real, patch)
    assert _run(py, root, env, script).stdout.strip() == want
    root, log, env = _ghost(tmp_path / "g", real, {2}, patch)
    r = _run(py, root, env, script)
    assert r.stdout.strip() == want, r.stderr
    assert _drain(log) == []


# 3. A name bound on a line the patch added, which the rebuild lacks

LATE = ("import os\n"           # 1
        "X = 1\n"               # 2 hidden
        "Y = 2\n"               # 3 hidden
        "Z = 3\n"               # 4 hidden
        "\n"                    # 5 hidden
        "def helper():\n"       # 6 hidden: the patch rewrites it
        "    return os.sep\n"   # 7 hidden
        "\n"                    # 8 hidden
        "W = 4\n")              # 9 hidden


@pytest.mark.parametrize("patch, name", [
    ("@@ -3,7 +3,7 @@\n Y = 2\n Z = 3\n \n-def helper():\n+def helper(x=None):\n     return os.sep\n \n W = 4\n",
     "helper"),
    ("@@ -7,3 +7,6 @@\n     return os.sep\n \n W = 4\n+\n+def fresh():\n+    return 5\n", "fresh")],
    ids=["rewritten", "added"])
def test_a_module_name_a_line_the_rebuild_lacks_binds_is_logged_when_missing(tmp_path, py, patch, name):
    # the patch's lines follow hidden ones: they join the gap, and the name is not in the module
    script = "from pkg import m\nprint(m.%s())\n" % name
    root, env = _real(tmp_path, LATE, patch)
    assert _run(py, root, env, script).returncode == 0
    root, log, env = _ghost(tmp_path / "g", LATE, set(range(2, 10)), patch)
    r = _run(py, root, env, script)
    assert "AttributeError" in r.stderr, r.stdout + r.stderr
    assert _drain(log) == ["undef m.py.%s" % name]
    assert name in json.loads((root / FACTS_MANIFEST).read_text())["pkg/m.py"]["unsure"]


KLASS = ("class K:\n"               # 1
         "    a = 1\n"              # 2
         "    b = 2\n"              # 3 hidden
         "    c = 3\n"              # 4 hidden
         "    def helper(self):\n"  # 5 hidden: the patch rewrites it
         "        return 1\n"       # 6
         "    d = 4\n")             # 7
KLASS_PATCH = "@@ -4,3 +4,3 @@\n     c = 3\n-    def helper(self):\n+    def helper(self, k=0):\n         return 1\n"


def test_a_class_name_whose_hidden_binding_the_patch_rewrote_keeps_its_stand_in(tmp_path, py):
    # before the patch the hidden method has a stand-in whose call is a gap; the patch's line
    # joins the gap, and the facts keep the method bound on it
    script = "from pkg import m\nprint(m.K().helper())\n"
    root, env = _real(tmp_path, KLASS, KLASS_PATCH)
    assert _run(py, root, env, script).stdout.strip() == "1"
    root, log, env = _ghost(tmp_path / "g", KLASS, {3, 4, 5}, KLASS_PATCH)
    r = _run(py, root, env, script)
    assert "__GhostGap__" in r.stderr and "AttributeError" not in r.stderr, r.stderr
    assert _drain(log) == ["gap m.py:5"]
    facts = json.loads((root / FACTS_MANIFEST).read_text())["pkg/m.py"]
    assert facts["scopes"]["1"]["names"]["helper"] == [5]


def test_a_hidden_name_of_a_class_whose_line_the_patch_rewrote_is_logged_when_missing(tmp_path, py):
    real = "import os\n\nclass World:\n    X = 1\n    Y = X + 1\n"
    patch = "@@ -2,3 +2,3 @@\n \n-class World:\n+class World(object):\n     X = 1\n"
    root, env = _real(tmp_path, real, patch)
    assert _run(py, root, env, "from pkg import m\nprint(m.World.Y)\n").stdout.strip() == "2"
    # the patch's context shows line 4: a zero-context hunk does not
    root, log, env = _ghost(tmp_path / "g", real, {4}, "@@ -3 +3 @@\n-class World:\n+class World(object):\n")
    r = _run(py, root, env, "from pkg import m\nprint(m.World.Y)\n")
    assert "NameError" in r.stderr, r.stdout + r.stderr
    assert _drain(log) == ["undef m.py:X"]


def test_remap_facts_lists_rewritten_unplaced_and_lacking():
    real = ("class A:\n"              # 1
            "    x = 1\n"             # 2
            "class B:\n"              # 3: removed, nothing in its place
            "    y = 2\n"             # 4
            "def f(a):\n"             # 5: rewritten
            "    return a\n"          # 6
            "Q = 0\n")                # 7: rewritten on a line the rebuild lacks
    patch = HEAD + ("@@ -2,6 +2,6 @@\n     x = 1\n-class B:\n     y = 2\n-def f(a):\n+def f(a, b=0):\n"
                    "     return a\n-Q = 0\n+Q = R + 1  # from star\n+from os.path import *\n")
    info = next(iter(split_patch_ops(patch).values()))
    out = remap_facts(scope_facts(real), 7, info["hunks"], {6, 7})
    assert out["scopes"]["4"] == {"kind": "def", "name": "f", "end": 5, "decorators": [], "rewritten": True}
    assert out["unplaced"] == [[3, 3]]
    assert out["names"]["Q"] == [6] and "f" not in out["names"]
    assert {"y", "Q", "R", "star", "os", "path", "*"} <= set(out["unsure"])
    assert not {"from", "import"} & set(out["unsure"])
