"""Lines a patch adds, placed with static facts, after the second review of the facts-scope fix
(test_fix12_facts_scope.py, test_fix12_facts_scope_review.py). Two ways the check went wrong:

* a line added past the last line of a def or class was out of place only where a def or class
  line of the facts came between. A hidden compound header (an `if` below a class) ends the class
  too, and with comment lines as the patch's context the line landed in the class and ran there,
  with nothing logged. The facts' indentation profile shows where a hidden statement starts; past
  the patch's first edit it does not say, and any line there that the build lacks may hold one;
* a decorated def the patch added in the middle of a method was taken to start on its def line,
  so the method seemed to span the decorator, which became a gap at import where nothing was out
  of place. A decorated definition starts on its first decorator, and it is the patch's only if
  the patch added all of it down to its def line: a witnessed decorator over a def line the patch
  rewrote is placed as a witnessed line is.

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


# 1. A hidden statement between the last line of a class and a line the patch adds ends the class

CONFIG = ("import sys\n"                       # 1
          "\n"                                 # 2
          "class Config:\n"                    # 3
          "    debug = False\n"                # 4
          "\n"                                 # 5
          "if sys.version_info >= (3, 0):\n"   # 6 hidden
          "    PY3 = True\n"                   # 7 hidden
          "    # a\n"                          # 8
          "    # b\n"                          # 9
          "    # c\n")                         # 10
SET = "@@ -8,3 +8,4 @@\n     # a\n     # b\n     # c\n+    Config.debug = True\n"
EARLIER = "@@ -1,2 +1,3 @@\n import sys\n+import os\n \n"  # past it the profile does not say


@pytest.mark.parametrize("patch, at", [(SET, 11), (EARLIER + SET.replace("+8,4", "+9,4"), 12)],
                         ids=["profile", "past-an-edit"])
def test_a_line_added_below_a_hidden_header_after_a_class_is_a_gap(tmp_path, py, patch, at):
    # the comments are the patch's context; the build has them, and the added line after them, in
    # Config's body, where it ran before Config is bound: a NameError taken for the real module's
    # own
    script = "from pkg import m\nprint(m.Config.debug)\n"
    root, env = _real(tmp_path, CONFIG, patch)
    assert _run(py, root, env, script).stdout.strip() == "True"
    root, log, env = _ghost(tmp_path / "g", CONFIG, {6, 7}, patch)
    assert _source(root)[at - 1] == "    Config.debug = True"
    r = _run(py, root, env, script)
    assert "__GhostGap__" in r.stderr and "NameError" not in r.stderr, r.stderr
    assert _drain(log) == ["gap m.py:%d" % at]


GET = ("class Config:\n"              # 1
       "    debug = False\n"          # 2
       "    def get(self):\n"         # 3
       "        return self.debug\n"  # 4
       "\n"                           # 5 hidden
       "    # setters\n"              # 6 hidden
       "    # (below)\n")             # 7


def test_a_method_added_after_hidden_comments_that_end_a_class_is_in_it(tmp_path, py):
    # the profile shows that no statement starts on the hidden lines: the class goes on
    patch = "@@ -6,2 +6,4 @@\n     # setters\n     # (below)\n+    def put(self):\n+        return 1\n"
    script = "from pkg import m\nc = m.Config()\nprint(c.get(), c.put())\n"
    root, env = _real(tmp_path, GET, patch)
    assert _run(py, root, env, script).stdout.strip() == "False 1"
    root, log, env = _ghost(tmp_path / "g", GET, {5, 6}, patch)
    r = _run(py, root, env, script)
    assert r.stdout.strip() == "False 1", r.stderr
    assert _drain(log) == []


# 2. A decorated definition starts on its first decorator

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


def test_a_decorated_def_added_in_the_middle_of_a_method_takes_its_last_lines(tmp_path, py):
    # mutate ends where the decorator starts: the decorator was in mutate's span, a gap at import
    patch = ("@@ -5,3 +5,7 @@\n     def mutate(self):\n         self.n = 1\n"
             "+    @staticmethod\n+    def update(self):\n+        self.n = 2\n+\n         return self\n")
    script = "from pkg import m\np = m.Pop()\nprint(p.mutate(), m.Pop.update(p) is p, p.n, p.size())\n"
    root, env = _real(tmp_path, SPLIT, patch)
    assert _run(py, root, env, script).stdout.strip() == "None True 2 2"
    root, log, env = _ghost(tmp_path / "g", SPLIT, {1}, patch)
    assert _source(root)[6:11] == ["    @staticmethod", "    def update(self):", "        self.n = 2", "",
                                   "        return self"]
    r = _run(py, root, env, script)
    assert r.stdout.strip() == "None True 2 2", r.stderr
    assert _drain(log) == []


REGISTER = ("import sys\n"                      # 1
            "registry = []\n"                   # 2
            "if sys.version_info < (3, 0):\n"   # 3
            "    PY2 = True\n"                  # 4
            "else:\n"                           # 5 hidden
            "    @registry.append\n"            # 6
            "    def f():\n"                    # 7: the patch rewrites it
            "        return 1\n")               # 8


def test_a_witnessed_decorator_over_a_def_line_the_patch_rewrote_is_placed_as_witnessed(tmp_path, py):
    # under the hidden else it lands in the if's branch, which does not run: f is never
    # registered. Taken for the patch's line, it was not checked for its branch and nothing was
    # logged; it is the gap it is without the patch
    patch = "@@ -6,3 +6,3 @@\n     @registry.append\n-    def f():\n+    def f(x=1):\n         return 1\n"
    script = "from pkg import m\nprint(len(m.registry))\n"
    root, env = _real(tmp_path, REGISTER, patch)
    assert _run(py, root, env, script).stdout.strip() == "1"
    root, log, env = _ghost(tmp_path / "g", REGISTER, {5}, patch)
    _run(py, root, env, script)
    assert _drain(log) == ["gap m.py:6"]


def test_a_decorator_the_patch_adds_over_a_witnessed_def_places_it_as_witnessed(tmp_path, py):
    real = "import os\nclass Config:\n    debug = False\n    def get():\n        return 1\n"
    patch = "@@ -3,2 +3,3 @@\n     debug = False\n+    @staticmethod\n     def get():\n"
    script = "from pkg import m\nprint(m.Config.get(), m.Config().get())\n"
    root, env = _real(tmp_path, real, patch)
    assert _run(py, root, env, script).stdout.strip() == "1 1"
    root, log, env = _ghost(tmp_path / "g", real, {1}, patch)
    r = _run(py, root, env, script)
    assert r.stdout.strip() == "1 1", r.stderr
    assert _drain(log) == []
