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
