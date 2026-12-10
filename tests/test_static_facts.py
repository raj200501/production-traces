"""Static facts (ghostrepo.scope): hidden lines that change what witnessed lines mean without ever
running. Each case reconstructs a module with some lines hidden and checks that, given the facts
(names and line numbers only), the reconstruction either behaves like the real module or logs a
gap where it cannot know, on the Python the tasks run (3.9) and on this one."""

import os
import subprocess
import sys

import pytest

from ghostrepo.ghost import FACTS_MANIFEST, SITECUSTOMIZE, GhostRepo, apply_patch_edits
from ghostrepo.scope import scope_departures, scope_facts

_PY39 = "/root/.local/share/uv/python/cpython-3.9-linux-x86_64-gnu/bin/python3.9"
PYS = [sys.executable] + ([_PY39] if os.path.exists(_PY39) else [])


@pytest.fixture(params=PYS, ids=lambda p: os.path.basename(p))
def py(request):
    return request.param


def _ghost(tmp_path, real: str, hidden: set, with_facts: bool = True, path: str = "pkg/m.py"):
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir(parents=True, exist_ok=True)
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    rl = real.split("\n")[:-1] if real.endswith("\n") else real.split("\n")
    known = {i + 1: t for i, t in enumerate(rl) if i + 1 not in hidden}
    lines = {"pkg/__init__.py": {1: ""}, path: known}
    lengths = {"pkg/__init__.py": 1, path: len(rl)}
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


def _tail(h):
    return h.split(" ", 1)[0] + " " + h.rsplit("/", 1)[-1]


GEN = ("def gen(x):\n"          # 1
       "    if x:\n"            # 2
       "        return [1]\n"   # 3
       "    yield 2\n")         # 4 hidden


def test_a_hidden_yield_still_makes_a_generator(tmp_path, py):
    script = "import inspect\nfrom pkg import m\nassert inspect.isgeneratorfunction(m.gen)\nassert list(m.gen(True)) == []\n"
    root, log, env = _ghost(tmp_path, GEN, {4}, with_facts=False)
    assert _run(py, root, env, script).returncode != 0 and _hits(log) == []  # silent without facts
    root, log, env = _ghost(tmp_path / "f", GEN, {4})
    r = _run(py, root, env, script)
    assert r.returncode == 0, r.stderr
    assert _hits(log) == []


PROP = ("class C:\n"                # 1
        "    @property\n"           # 2 hidden
        "    def name(self):\n"     # 3
        "        return 'n'\n")     # 4


def test_a_hidden_decorator_makes_the_definition_a_gap(tmp_path, py):
    script = "from pkg import m\ntry:\n    v = m.C().name\nexcept BaseException as ex:\n    v = type(ex).__name__\nprint(v)\n"
    root, log, env = _ghost(tmp_path, PROP, {2}, with_facts=False)
    r = _run(py, root, env, script)
    assert "bound method" in r.stdout and _hits(log) == []  # silent without facts
    root, log, env = _ghost(tmp_path / "f", PROP, {2})
    r = _run(py, root, env, script)
    assert r.stdout.strip() == "__GhostGap__", r.stdout + r.stderr
    assert [_tail(h) for h in _hits(log)] == ["gap m.py:2"]


STALE = ("class C:\n"          # 1
         "    a = 1\n"         # 2
         "    b = 2\n"         # 3
         "    a = 3\n"         # 4 hidden
         "X = 1\n"             # 5
         "Y = X\n"             # 6
         "X = 2\n")            # 7 hidden


def test_a_name_whose_last_binding_is_hidden_is_a_gap_not_its_earlier_value(tmp_path, py):
    script = ("from pkg import m\nout = []\n"
              "for f in (lambda: m.C.a, lambda: m.C().a, lambda: m.X):\n"
              "    try:\n        out.append(f())\n    except BaseException as ex:\n        out.append(type(ex).__name__)\n"
              "out += [m.C.b, m.Y]\nprint(out)\n")
    root, log, env = _ghost(tmp_path, STALE, {4, 7}, with_facts=False)
    assert _run(py, root, env, script).stdout.strip() == "[1, 1, 1, 2, 1]"  # silently stale
    root, log, env = _ghost(tmp_path / "f", STALE, {4, 7})
    r = _run(py, root, env, script)
    assert r.stdout.strip() == "['__GhostGap__', '__GhostGap__', 'AttributeError', 2, 1]", r.stdout + r.stderr
    hits = [_tail(h) for h in _hits(log)]
    assert hits[:2] == ["gap m.py:4", "gap m.py:4"] and hits[2].startswith("undef"), hits


TRAIL = ("def helper():\n"         # 1
         "    return 1\n"          # 2
         "def f():\n"              # 3
         "    return helper()\n"   # 4
         "def g():\n"              # 5 hidden: g's body is placed in f
         "    helper = 5\n"        # 6
         "    return helper\n")    # 7


def test_code_placed_in_a_function_from_a_hidden_def_does_not_change_its_locals(tmp_path, py):
    script = "from pkg import m\nassert m.f() == 1\n"
    root, log, env = _ghost(tmp_path, TRAIL, {5}, with_facts=False)
    r = _run(py, root, env, script)
    assert "UnboundLocalError" in r.stderr and _hits(log) == []  # silent without facts
    root, log, env = _ghost(tmp_path / "f", TRAIL, {5})
    r = _run(py, root, env, script)
    assert r.returncode == 0, r.stderr
    assert _hits(log) == []


DECL = ("_cache = None\n"          # 1
        "def get(flag):\n"         # 2
        "    if flag:\n"           # 3
        "        global _cache\n"  # 4 hidden
        "        _cache = 1\n"     # 5
        "    return _cache\n")     # 6


def test_a_hidden_global_declaration_is_restored(tmp_path, py):
    script = "from pkg import m\nassert m.get(False) is None\n"
    root, log, env = _ghost(tmp_path, DECL, {4}, with_facts=False)
    assert "UnboundLocalError" in _run(py, root, env, script).stderr
    root, log, env = _ghost(tmp_path / "f", DECL, {4})
    r = _run(py, root, env, script)
    assert r.returncode == 0, r.stderr
    assert _hits(log) == []


EFFECT = ("import os\n"                     # 1
          "def handler():\n"                # 2
          "    return 1\n"                  # 3
          "REGISTRY = {}\n"                 # 4
          "REGISTRY['h'] = handler\n"       # 5 hidden: not a binding of this module's names
          "if __name__ == '__main__':\n"    # 6
          "    print(handler())\n")         # 7 hidden: never runs on import


def test_a_hidden_statement_that_does_more_than_bind_names_is_logged_on_import(tmp_path, py):
    script = "from pkg import m\nprint(sorted(m.REGISTRY))\n"
    root, log, env = _ghost(tmp_path, EFFECT, {5, 7}, with_facts=False)
    assert _run(py, root, env, script).stdout.strip() == "[]" and _hits(log) == []  # silent
    root, log, env = _ghost(tmp_path / "f", EFFECT, {5, 7})
    r = _run(py, root, env, script)
    assert r.returncode == 0, r.stderr
    assert [_tail(h) for h in _hits(log)] == ["gap m.py:5"]


def test_facts_follow_a_patch_and_never_override_its_lines(tmp_path, py):
    real = ("class C:\n"          # 1
            "    a = 1\n"         # 2
            "    a = 3\n"         # 3 hidden (outside the hunk: the file stays partial)
            "    z = 0\n"         # 4
            "    q = 1\n"         # 5
            "    w = 2\n"         # 6
            "def gen():\n"        # 7
            "    return 5\n")     # 8
    root, log, env = _ghost(tmp_path, real, {3})
    # the patch rebinds `a` after the hidden binding and makes gen() a generator of its own
    patch = ("diff --git a/pkg/m.py b/pkg/m.py\n--- a/pkg/m.py\n+++ b/pkg/m.py\n"
             "@@ -5,4 +5,6 @@\n     q = 1\n     w = 2\n+    a = 4\n def gen():\n-    return 5\n+    x = 1\n+    yield x\n")
    apply_patch_edits(str(root), patch)
    import json
    facts = json.loads((root / FACTS_MANIFEST).read_text())["pkg/m.py"]
    assert facts["patched"] == [7, 9, 10] and "8" in facts["scopes"] and "7" not in facts["scopes"]
    r = _run(py, root, env, "from pkg import m\nassert m.C.a == 4\nassert list(m.gen()) == [1]\n")
    assert r.returncode == 0, r.stderr
    assert _hits(log) == []


def test_departures_name_what_a_reconstruction_without_facts_gets_wrong():
    from ghostrepo.ghost import build_python_file
    for real, hidden, kind in ((GEN, {4}, "gen_lost"), (PROP, {2}, "deco_lost"),
                               (STALE, {4, 7}, "class_stale"), (TRAIL, {5}, "local_spurious_shadow"),
                               (DECL, {4}, "decl_lost"), (EFFECT, {5}, "effect_hidden")):
        rl = real.split("\n")[:-1]
        known = {i + 1: t for i, t in enumerate(rl) if i + 1 not in hidden}
        src, k = build_python_file(known, len(rl))
        dep = scope_departures(src, scope_facts(real), build_python_file.last_kept_lines)
        assert dep[kind], (kind, {a: b for a, b in dep.items() if b})


BRANCH = ("import os\n"                                  # 1
          "try:\n"                                       # 2
          "    from shutil import COPY_BUFSIZE\n"        # 3
          "except ImportError:\n"                        # 4
          "    COPY_BUFSIZE = 1\n"                       # 5 hidden: the branch never ran
          "FLAG = bool(os.environ.get('GX_FLAG'))\n"     # 6
          "X = 1\n"                                      # 7
          "if FLAG:\n"                                   # 8
          "    X = 2\n"                                  # 9 hidden
          "if FLAG:\n"                                   # 10
          "    print('effect')\n"                        # 11 hidden (a side effect)
          "Y = 1\n"                                      # 12
          "if FLAG:\n"                                   # 13
          "    Y = 2\n"                                  # 14 hidden: not Y's last binding
          "if os.environ.get('GX_NEVER'):\n"             # 15
          "    Y = 3\n"                                  # 16
          "if FLAG:\n"                                   # 17
          "    W = 2\n"                                  # 18 hidden, but always rebound after
          "W = 3\n"                                      # 19
          "class C:\n"                                   # 20
          "    a = 1\n"                                  # 21
          "    if FLAG:\n"                               # 22
          "        a = 2\n"                              # 23 hidden
          "Z = 1\n"                                      # 24
          "if FLAG:\n"                                   # 25 hidden: no witnessed header around 26
          "    Z = 2\n")                                 # 26 hidden
BRANCH_HIDDEN = {5, 9, 11, 14, 18, 23, 25, 26}
BRANCH_SCRIPT = ("import shutil\nfrom pkg import m\n"
                 "out = [m.COPY_BUFSIZE == shutil.COPY_BUFSIZE, m.X, m.Y, m.W, m.C.a]\n"
                 "try:\n    out.append(m.Z)\nexcept AttributeError:\n    out.append('undefined')\nprint(out)\n")


def test_a_hidden_binding_in_a_branch_is_signalled_only_when_the_branch_runs(tmp_path, py):
    # without facts the branch's bindings are silently lost when it runs
    root, log, env = _ghost(tmp_path, BRANCH, BRANCH_HIDDEN, with_facts=False)
    r = _run(py, root, dict(env, GX_FLAG="1"), BRANCH_SCRIPT)
    assert r.stdout.strip() == "[True, 1, 1, 3, 1, 1]" and _hits(log) == [], r.stdout + r.stderr
    # with them: the import that does not take the branches is exact (a name bound in an except
    # clause that never ran keeps its value), except for Z, whose hidden binding sits under a
    # hidden header and is therefore unknown
    root, log, env = _ghost(tmp_path / "f", BRANCH, BRANCH_HIDDEN)
    r = _run(py, root, env, BRANCH_SCRIPT)
    assert r.stdout.strip() == "[True, 1, 1, 3, 1, 'undefined']", r.stdout + r.stderr
    hits = _hits(log)
    assert len(hits) == 1 and hits[0].startswith("undef") and hits[0].endswith(".Z"), hits
    # the import that takes them signals every hidden line it may have run, and only those
    log.unlink()
    r = _run(py, root, dict(env, GX_FLAG="1"), BRANCH_SCRIPT)
    assert r.returncode == 0, r.stderr
    assert [_tail(h) for h in _hits(log) if h.startswith("gap")] == [
        "gap m.py:9", "gap m.py:11", "gap m.py:14", "gap m.py:23"]


def test_a_patch_that_moves_a_hidden_line_into_another_branch_drops_where_it_was(tmp_path, py):
    real = ("import os\n"                                 # 1
            "FLAG = bool(os.environ.get('GX_FLAG'))\n"    # 2
            "X = 1\n"                                     # 3
            "if FLAG:\n"                                  # 4
            "    A = 1\n"                                 # 5
            "    B = 2\n"                                 # 6
            "    C = 3\n"                                 # 7
            "    D = 4\n"                                 # 8
            "    X = 2\n")                                # 9 hidden, outside the hunk's context
    root, log, env = _ghost(tmp_path, real, {9})
    patch = ("diff --git a/pkg/m.py b/pkg/m.py\n--- a/pkg/m.py\n+++ b/pkg/m.py\n"
             "@@ -4,3 +4,4 @@\n if FLAG:\n     A = 1\n+else:\n     B = 2\n")
    apply_patch_edits(str(root), patch)
    import json
    facts = json.loads((root / FACTS_MANIFEST).read_text())["pkg/m.py"]
    assert facts["names"]["X"] == [3, 10] and "10" not in facts["where"], facts
    # X = 2 now runs when FLAG is unset: the loader cannot place it, so X is unknown
    r = _run(py, root, env, "from pkg import m\ntry:\n    print(m.X)\nexcept AttributeError:\n    print('undefined')\n")
    assert r.stdout.strip() == "undefined", r.stdout + r.stderr
    assert [h.split(" ")[0] for h in _hits(log)] == ["undef"], _hits(log)


MISS = ("try:\n"                                       # 1
        "    trivial = (int, basestring)\n"            # 2 NameError on Python 3, as in the real module
        "except NameError:\n"                          # 3
        "    trivial = (int, str)\n"                   # 4
        "def helper():\n"                              # 5
        "    return 1\n"                               # 6 hidden: the module is partial
        "X = 1\n"                                      # 7
        "X = 2\n")                                     # 8 hidden: X is unknown


def test_with_facts_only_names_a_hidden_line_binds_are_logged_when_missing(tmp_path, py):
    script = ("from pkg import m\nassert m.trivial == (int, str)\n"
              "assert getattr(m, '_pytestfixturefunction', None) is None\n"  # a tool's probe
              "try:\n    m.X\nexcept AttributeError:\n    print('X unknown')\n")
    root, log, env = _ghost(tmp_path, MISS, {6, 8}, with_facts=False)
    r = _run(py, root, env, script)
    assert r.returncode == 0, r.stderr
    assert len(_hits(log)) == 2, _hits(log)  # basestring and the probe: noise that makes a grader abstain
    root, log, env = _ghost(tmp_path / "f", MISS, {6, 8})
    r = _run(py, root, env, script)
    assert r.stdout.strip() == "X unknown", r.stdout + r.stderr
    hits = _hits(log)
    assert len(hits) == 1 and hits[0].startswith("undef") and hits[0].endswith(".X"), hits


def test_a_star_import_keeps_every_miss_logged(tmp_path, py):
    real = ("from os.path import *\n"  # 1: binds names no line names
            "def f():\n"               # 2
            "    return 1\n")          # 3 hidden
    root, log, env = _ghost(tmp_path, real, {3})
    r = _run(py, root, env, "from pkg import m\nassert getattr(m, 'nothere', None) is None\n")
    assert r.returncode == 0, r.stderr
    assert [h.split(" ")[0] for h in _hits(log)] == ["undef"], _hits(log)


def test_a_class_body_name_a_hidden_line_binds_is_still_logged(tmp_path, py):
    real = ("class C:\n"          # 1
            "    a = 1\n"         # 2 hidden
            "    b = a + 1\n")    # 3
    root, log, env = _ghost(tmp_path, real, {2})
    r = _run(py, root, env, "from pkg import m\n")
    assert "NameError" in r.stderr
    assert [_tail(h) for h in _hits(log)] == ["undef m.py:a"], _hits(log)


FIRST_INT = ("def first_int(items):\n"           # 1
             "    if items:\n"                   # 2
             "        for s in items:\n"         # 3
             "            try:\n"                # 4
             "                v = int(s)\n"      # 5
             "            except ValueError:\n"  # 6
             "                continue\n"        # 7
             "            else:\n"               # 8
             "                return v\n"        # 9
             "        return -1\n")              # 10 hidden: the file's last line


def test_a_hidden_last_line_inside_nested_blocks_builds_and_raises(tmp_path, py):
    # the audit's EXtra-data task: with the indentation profile known, a one-line gap at the end of
    # the file that sits deeper than the function body needs more lines than it has, and at the end
    # of the file there is no witnessed line to widen it over
    root, log, env = _ghost(tmp_path, FIRST_INT, {10})
    r = _run(py, root, env, "from pkg.m import first_int\n"
                            "print(first_int(['a', '2']), first_int([]))\n"
                            "first_int(['a'])\n")
    assert r.stdout.split("\n")[0] == "2 None"
    assert "__GhostGap__" in r.stderr
    assert any(h.startswith("gap ") for h in _hits(log))
