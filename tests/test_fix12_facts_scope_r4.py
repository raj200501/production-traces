"""Lines a patch adds, placed with static facts, after the third review of the facts-scope fix
(test_fix12_facts_scope.py, test_fix12_facts_scope_review.py, test_fix12_facts_scope_r3.py).
Where the check went wrong:

* a def or class the patch added was never ended: the facts do not span it, and a line added
  after a hidden header below it landed in it, with nothing logged. It ends where a line the
  build lacks may start a statement at or left of its column, as one of the facts does;
* a line added below a def of the filler's (it stands for a hidden header outside functions and
  is never called), or in a def that a hidden statement ended before it, sat where the import
  does not run it, while the real module runs it on import. It is a gap there, and a gap where the
  import runs it: before the outermost def or class around it that it is not in. Not where a def
  the build lacks runs it (the facts' spans show one around it, or end just before it), nor where
  it only binds names of a class the build lacks, which the loader stands in for: a lookup of the
  class is logged;
* a line the patch itself added that the build lacks was taken, past the patch's first edit, for
  a statement that may end a def or class above it, whatever its width: the facts now carry the
  width of each line the patch added (remap_facts: widths);
* a line added in another branch than its own (under a hidden else) is not checked, and the facts
  list no name of it: a lookup that missed a name it binds in the module was taken for the real
  module's own miss. Such a name is unsure now.

Each case runs on the tasks' Python (3.9) and on this one, against the really patched file
first."""

import os
import subprocess

import pytest

from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, apply_patch_edits
from ghostrepo.scope import scope_facts

HEAD = "diff --git a/pkg/m.py b/pkg/m.py\n--- a/pkg/m.py\n+++ b/pkg/m.py\n"


def _ghost(tmp_path, real, hidden, patch):
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir(parents=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    rl = real.split("\n")[:-1]
    lines = {"pkg/__init__.py": {1: ""}, "pkg/m.py": {i + 1: t for i, t in enumerate(rl) if i + 1 not in hidden}}
    facts = {"pkg/m.py": scope_facts(real)}
    GhostRepo.from_world(lines, {"pkg/__init__.py": 1, "pkg/m.py": len(rl)}, set(lines), facts=facts).write(str(root))
    apply_patch_edits(str(root), HEAD + patch)
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")
    return root, log, env


def _real(tmp_path, real, patch):
    root = tmp_path / "real"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "m.py").write_text(real)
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


def _source(root):
    return (root / "pkg" / "m.py").read_text().split("\n")


# 1. A def or class the patch added ends where a hidden statement may start below it

HIDDEN_IF = ("import sys\n"                       # 1
             "# x\n"                              # 2
             "if sys.version_info >= (3, 0):\n"   # 3 hidden
             "    PY3 = True\n"                   # 4 hidden
             "    # a\n"                          # 5
             "    # b\n"                          # 6
             "    # c\n")                         # 7


@pytest.mark.parametrize("added, line, name, out", [
    ("+class Config:\n+    debug = False\n", "    Config.debug = True", "Config.debug", "True"),
    ("+def helper():\n+    return 1\n", "    DEBUG = helper()", "DEBUG", "1")], ids=["class", "def"])
def test_a_line_added_below_a_hidden_header_after_an_added_def_or_class_is_a_gap(tmp_path, py, added, line, name,
                                                                                  out):
    # with the comments as its context the line lands in the class the patch added (where it ran
    # before Config is bound: a NameError taken for the real module's own), or in the def (never
    # called): the hidden `if` ends either
    patch = ("@@ -1,2 +1,4 @@\n import sys\n" + added + " # x\n"
             "@@ -5,3 +7,4 @@\n     # a\n     # b\n     # c\n+" + line + "\n")
    script = "from pkg import m\nprint(m.%s)\n" % name
    root, env = _real(tmp_path, HIDDEN_IF, patch)
    assert _run(py, root, env, script).stdout.strip() == out
    root, log, env = _ghost(tmp_path / "g", HIDDEN_IF, {3, 4}, patch)
    assert _source(root)[9] == line
    r = _run(py, root, env, script)
    assert "__GhostGap__" in r.stderr and "NameError" not in r.stderr, r.stderr
    assert _drain(log) == ["gap m.py:10"]


# 2. A line added where the import does not run it, which the real module runs on import

MODULE_IF = ("import sys\n"                       # 1
             "DEBUG = False\n"                    # 2
             "if sys.version_info >= (3, 0):\n"   # 3 hidden
             "    PY3 = True\n"                   # 4
             "LEVEL = 2\n")                       # 5
CLASS_IF = ("import sys\n"                        # 1
            "class Config:\n"                     # 2
            "    debug = False\n"                 # 3
            "    if sys.version_info >= (3, 0):\n"    # 4 hidden
            "        PY3 = True\n"                # 5
            "    level = 2\n")                    # 6
TWO_DEEP = ("import sys\n"                        # 1
            "class Config:\n"                     # 2
            "    debug = False\n"                 # 3
            "\n"                                  # 4
            "if sys.version_info >= (3, 0):\n"    # 5 hidden
            "    if sys.platform:\n"              # 6 hidden
            "        PY3 = True\n"                # 7 hidden
            "        # a\n"                       # 8
            "        # b\n"                       # 9
            "        # c\n")                      # 10


@pytest.mark.parametrize("real, hidden, before, line, after, name, at", [
    (MODULE_IF, {3}, "@@ -4,2 +4,3 @@\n     PY3 = True\n", "    DEBUG = True", " LEVEL = 2\n", "DEBUG", 5),
    (CLASS_IF, {4}, "@@ -5,2 +5,3 @@\n         PY3 = True\n", "        debug = True", "     level = 2\n",
     "Config.debug", 6),
    (TWO_DEEP, {5, 6, 7}, "@@ -8,3 +8,4 @@\n         # a\n         # b\n         # c\n", "        Config.debug = True",
     "", "Config.debug", 11)], ids=["module", "class", "two-deep"])
def test_a_line_added_below_a_def_of_the_fillers_is_a_gap_on_import(tmp_path, py, real, hidden, before, line, after,
                                                                    name, at):
    # the filler's def stands for the hidden header (outside functions nothing hidden may run):
    # never called, it held the line, and the import went on without it, nothing logged
    patch = before + "+" + line + "\n" + after
    script = "from pkg import m\nprint(m.%s)\n" % name
    root, env = _real(tmp_path, real, patch)
    assert _run(py, root, env, script).stdout.strip() == "True"
    root, log, env = _ghost(tmp_path / "g", real, hidden, patch)
    src = _source(root)
    assert src[at - 1] == line
    assert any(t.lstrip().startswith("def __ghost_fn_") for t in src[:at - 1])
    r = _run(py, root, env, script)
    assert "__GhostGap__" in r.stderr, r.stderr
    assert _drain(log) == ["gap m.py:%d" % at]


METHOD = ("import sys\n"                          # 1
          "class Config:\n"                       # 2
          "    def get(self):\n"                  # 3
          "        return 1\n"                    # 4
          "\n"                                    # 5
          "    if sys.version_info >= (3, 0):\n"  # 6 hidden
          "        PY3 = True\n"                  # 7 hidden
          "        # a\n"                         # 8
          "        # b\n"                         # 9
          "        # c\n"                         # 10
          "    z = 3\n")                          # 11


@pytest.mark.parametrize("tab, edit", [("    ", False), ("    ", True), ("\t", True)],
                         ids=["profile", "past-an-edit", "tabs"])
def test_a_line_added_in_a_method_a_hidden_header_ended_is_a_gap_on_import(tmp_path, py, tab, edit):
    # the hidden `if` ends get; with comments as its context the line lands in get, a gap there
    # that a call of get would reach, but the class body runs it on import. Tabs widen the
    # columns as the facts' profile does
    real = METHOD.replace("    ", tab)
    one = "@@ -8,4 +%d,5 @@\n" % (9 if edit else 8) + "".join(" %s# %s\n" % (tab * 2, c) for c in "abc")
    patch = ("@@ -1,2 +1,3 @@\n import sys\n+import os\n class Config:\n" if edit else "") + one + (
        "+%sdebug = True\n %sz = 3\n" % (tab * 2, tab))
    at = 12 if edit else 11
    script = "from pkg import m\nprint(m.Config.debug, m.Config.z)\n"
    root, env = _real(tmp_path, real, patch)
    assert _run(py, root, env, script).stdout.strip() == "True 3"
    root, log, env = _ghost(tmp_path / "g", real, {6, 7}, patch)
    assert _source(root)[at - 1] == tab * 2 + "debug = True"
    r = _run(py, root, env, script)
    assert "__GhostGap__" in r.stderr and "AttributeError" not in r.stderr, r.stderr
    assert _drain(log) == ["gap m.py:%d" % at]


HIDDEN_CLASS = ("import os\n"            # 1
                "REG = []\n"             # 2
                "class A:\n"             # 3 hidden
                "    def f(self):\n"     # 4
                "        return 1\n"     # 5
                "\n"                     # 6
                "    def g(self):\n"     # 7
                "        return 2\n"     # 8
                "Z = 1\n")               # 9


@pytest.mark.parametrize("added, out, hits", [
    ("+    def h(self):\n+        return 3\n", "[] 1", []),
    ("+    REG.append(1)\n", "[1] 1", ["gap m.py:7"]),
    ("+    @property\n+    def h(self):\n+        return 3\n", "[] 1", ["gap m.py:7"])],
    ids=["method", "effect", "decorated"])
def test_a_line_added_in_a_class_whose_line_is_hidden_is_a_gap_on_import_if_it_does_more_than_bind(
        tmp_path, py, added, out, hits):
    # the filler's def stands for the hidden class line: the loader stands in for the class, a
    # lookup of which is logged, so a method needs no gap; a call it makes ran on import, and a
    # decorator may register what it decorates (the loader cannot tell one that does not)
    n = 3 + added.count("\n")
    patch = "@@ -5,3 +5,%d @@\n         return 1\n \n%s     def g(self):\n" % (n, added)
    script = "from pkg import m\nprint(m.REG, m.Z)\n"
    root, env = _real(tmp_path, HIDDEN_CLASS, patch)
    assert _run(py, root, env, script).stdout.strip() == out
    root, log, env = _ghost(tmp_path / "g", HIDDEN_CLASS, {3}, patch)
    r = _run(py, root, env, script)
    assert _drain(log) == hits
    if not hits:
        assert r.stdout.strip() == out, r.stderr
        r = _run(py, root, env, "from pkg import m\nprint(m.A().h())\n")
        assert "AttributeError" in r.stderr and _drain(log) == ["undef m.py.A"]


# 3. No gap where the def that runs the line is one the build lacks, or the line is in place

HIDDEN_DEF = ("import os\n"                # 1
              "class A:\n"                 # 2
              "    def f(self):\n"         # 3
              "        return 1\n"         # 4
              "\n"                         # 5
              "    def g(self):\n"         # 6 hidden
              "        self.x = 2\n"       # 7
              "        self.y = 3\n"       # 8
              "\n"                         # 9
              "Z = 1\n")                   # 10


@pytest.mark.parametrize("edit", [False, True], ids=["profile", "past-an-edit"])
def test_a_line_appended_to_a_method_whose_line_is_hidden_is_not_a_gap(tmp_path, py, edit):
    # the facts' span of g ends before the line, which is deeper than g's line with nothing in
    # between: g runs it, which the filler's def stands for, so the import does not. Past an edit
    # the profile does not say how deep g's line is: the facts carry the width of a def's line
    patch = ("@@ -1,2 +1,3 @@\n import os\n+import sys\n class A:\n" if edit else "") + (
        "@@ -7,4 +%d,5 @@\n         self.x = 2\n         self.y = 3\n+        self.z = 4\n \n Z = 1\n" % (8 if edit else 7))
    script = "from pkg import m\nprint(m.A().f(), m.Z)\n"
    root, env = _real(tmp_path, HIDDEN_DEF, patch)
    assert _run(py, root, env, script).stdout.strip() == "1 1"
    root, log, env = _ghost(tmp_path / "g", HIDDEN_DEF, {6}, patch)
    r = _run(py, root, env, script)
    assert r.stdout.strip() == "1 1", r.stderr
    assert _drain(log) == []


REWRITE = ("import os\n"                  # 1
           "class C:\n"                   # 2
           "    def f(self):\n"           # 3
           "        a = 1\n"              # 4 hidden
           "        b = 2\n"              # 5 hidden
           "        return a\n"           # 6
           "\n"                           # 7
           "X = 1\n")                     # 8


def test_a_line_the_patch_rewrote_deeper_than_a_class_does_not_end_it(tmp_path, py):
    # the build lacks the rewritten last line of f (the line before it is hidden), past the
    # patch's first edit, where the profile does not say: taken for a statement that may end C,
    # it made the method the patch added after it a gap on import. Its width is known
    patch = ("@@ -5,4 +5,7 @@\n         b = 2\n-        return a\n+        return a + 1\n \n"
             "+    def g(self):\n+        return 2\n+\n X = 1\n")
    script = "from pkg import m\nprint(m.C().g(), m.X)\n"
    root, env = _real(tmp_path, REWRITE, patch)
    assert _run(py, root, env, script).stdout.strip() == "2 1"
    root, log, env = _ghost(tmp_path / "g", REWRITE, {4, 5}, patch)
    r = _run(py, root, env, script)
    assert r.stdout.strip() == "2 1", r.stderr
    assert _drain(log) == []


# 4. A name a line added in a compound statement of the module binds is unsure

ELSE = ("import sys\n"                          # 1
        "if sys.version_info < (3, 0):\n"       # 2
        "    X = 1\n"                           # 3
        "else:\n"                               # 4 hidden
        "    Y = 2\n"                           # 5 hidden
        "    # a\n"                             # 6
        "    # b\n"                             # 7
        "    # c\n")                            # 8


def test_a_name_a_line_added_in_another_branch_binds_is_logged_when_missing(tmp_path, py):
    # under the hidden else the line lands in the if's branch, which does not run; the facts list
    # no name of it, and the miss was taken for the real module's own
    patch = "@@ -6,3 +6,4 @@\n     # a\n     # b\n     # c\n+    Z = 3\n"
    script = "from pkg import m\nprint(m.Z)\n"
    root, env = _real(tmp_path, ELSE, patch)
    assert _run(py, root, env, script).stdout.strip() == "3"
    root, log, env = _ghost(tmp_path / "g", ELSE, {4, 5}, patch)
    r = _run(py, root, env, script)
    assert "AttributeError" in r.stderr
    assert _drain(log) == ["undef m.py.Z"]
