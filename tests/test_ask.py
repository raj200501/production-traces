"""Disclosure on demand: requests name exactly the code a run reached, and answering them converges."""

import os
import shutil
import subprocess
import sys

from ghostrepo.ask import Oracle, blocks_verdict, disclose, drop_answered, map_hits, requests_from_run
from ghostrepo.ghost import GhostRepo, write_unknown_inits
from ghostrepo.runner import TaskEnv, missing_names, unresolved

CORE = '''import os

from pkg import util

# a comment between statements

CONST = {"a": 1,
         # inside a literal
         "b": 2}


class Thing:
    """Doc."""

    kind = "thing"

    def method(self, x):
        y = util.helper(x)
        return y + 1

    @property
    def name(self):
        return "t"


def free(a):
    def inner(b):
        return b * 2
    return inner(a)
'''
UTIL = '''def helper(x):
    return x * 3


def unused():
    return 0
'''
INIT = '''"""Pkg."""
from .core import Thing  # noqa

VERSION = "1.0"
'''
TEST = '''from pkg.core import Thing, free


def test_it():
    assert Thing().method(1) == 4
    assert free(2) == 4
'''


def _repo(tmp_path):
    real = tmp_path / "real"
    (real / "pkg").mkdir(parents=True)
    (real / "tests").mkdir()
    (real / "pkg" / "__init__.py").write_text(INIT)
    (real / "pkg" / "core.py").write_text(CORE)
    (real / "pkg" / "util.py").write_text(UTIL)
    (real / "tests" / "test_x.py").write_text(TEST)
    return real, Oracle(str(real), ["pkg/__init__.py", "pkg/core.py", "pkg/util.py"])


def _line(src: str, text: str) -> int:
    return next(i for i, ln in enumerate(src.split("\n"), 1) if text in ln)


def test_a_gap_in_a_function_asks_for_that_function_only(tmp_path):
    _, o = _repo(tmp_path)
    got = o.answer([("line", "pkg/core.py", _line(CORE, "y = util.helper"))])
    core = got["pkg/core.py"]
    assert _line(CORE, "def method") in core and _line(CORE, "return y + 1") in core
    assert _line(CORE, "class Thing") in core  # the class around it holds together
    assert _line(CORE, 'return "t"') not in core and _line(CORE, "return inner(a)") not in core
    assert set(got) == {"pkg/core.py"}


def test_import_time_knowledge_is_the_skeleton_of_the_import_closure(tmp_path):
    _, o = _repo(tmp_path)
    got = o.answer([("module", "pkg.core")])
    assert set(got) == {"pkg/__init__.py", "pkg/core.py", "pkg/util.py"}
    core = got["pkg/core.py"]
    for text in ("import os", "from pkg import util", '"b": 2}', '"""Doc."""', 'kind = "thing"',
                 "def method", "@property", "def name", "def free"):
        assert _line(CORE, text) in core, text
    for text in ("y = util.helper", 'return "t"', "def inner", "return inner(a)"):
        assert _line(CORE, text) not in core, text
    assert 2 not in got["pkg/util.py"] and 6 not in got["pkg/util.py"]  # bodies stay out
    # separators are disclosed blank; a comment inside a literal is code
    texts = o.texts(got)["pkg/core.py"]
    assert texts[_line(CORE, "a comment between")] == ""
    assert texts[_line(CORE, "inside a literal")].strip() == "# inside a literal"


def test_names_and_hit_records_become_requests(tmp_path):
    _, o = _repo(tmp_path)
    regime = tmp_path / "regime"
    (regime / "pkg").mkdir(parents=True)
    hits = [f"gap {regime}/pkg/core.py:18", "stub pkg.util", "undef pkg/core.py:CONST",
            "undef pkg/__init__.py.VERSION", "nofile pkg/data.json", f"gap /elsewhere/x.py:3", "leak open:/x"]
    reqs = requests_from_run(hits, ["nomod:pkg.extra", "mod:pkg.util:helper", "name:free"], str(regime))
    assert ("line", "pkg/core.py", 18) in reqs and ("module", "pkg.util") in reqs
    assert ("module_file", "pkg/core.py") in reqs and ("module_file", "pkg/__init__.py") in reqs
    assert ("file", "pkg/data.json") in reqs and ("module", "pkg.extra") in reqs
    assert ("name", "helper", "pkg.util") in reqs and ("name", "free", None) in reqs
    assert not any("elsewhere" in str(r) for r in reqs)
    defs = o.definitions("helper", "pkg.util")
    assert set(defs) == {"pkg/util.py"} and _line(UTIL, "return x * 3") in defs["pkg/util.py"]


def test_answering_signals_converges_from_nothing_and_discloses_only_what_ran(tmp_path):
    real, o = _repo(tmp_path)
    env = TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD")  # writes the ghost runtime
    world: dict = {}
    rounds = 0
    while True:
        rounds += 1
        assert rounds <= 8, "did not converge"
        dst = tmp_path / f"ghost{rounds}"
        g = GhostRepo.from_world(world, {p: len(o.lines(p)) for p in world}, set(world))
        g.write(str(dst))
        shutil.copytree(real / "tests", dst / "tests")
        write_unknown_inits(str(dst))
        log = tmp_path / f"hits{rounds}.log"
        envv = dict(os.environ, PYTHONPATH=os.pathsep.join([env.site, str(dst)]), GHOST_ROOT=str(dst),
                    GHOST_HIT_LOG=str(log), PYTHONDONTWRITEBYTECODE="1")
        p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_x.py"],
                           cwd=dst, env=envv, capture_output=True, text=True)
        hits = log.read_text().splitlines() if log.exists() else []
        names = unresolved(str(dst), missing_names(p.stdout + p.stderr), {"pkg"})
        reqs = requests_from_run(hits, names, str(dst))
        if p.returncode == 0 and not reqs:
            break
        assert reqs, p.stdout[-2000:]
        new = o.texts(o.answer(reqs))
        grew = False
        for path, ls in new.items():
            for k, v in ls.items():
                if world.setdefault(path, {}).get(k) != v:
                    world[path][k] = v
                    grew = True
        assert grew, "a signal that discloses nothing new"
    assert rounds <= 5
    core = world["pkg/core.py"]
    assert _line(CORE, 'return "t"') not in core  # never called: never disclosed
    assert _line(UTIL, "return 0") not in world["pkg/util.py"]
    assert _line(CORE, "return inner(a)") in core and _line(UTIL, "return x * 3") in world["pkg/util.py"]


def test_hits_in_a_patched_copy_map_to_base_lines(tmp_path):
    """Tests run in a copy with the candidate patch applied: a gap the patch moved down two lines
    must still ask for its base line, or the request asks for the wrong code (or none at all)."""
    from ghostrepo.ask import base_line, patch_hunks

    patch = """diff --git a/pkg/m.py b/pkg/m.py
--- a/pkg/m.py
+++ b/pkg/m.py
@@ -1,2 +1,4 @@
 import os
+import re
+import sys
 
@@ -6,3 +8,2 @@ def g():
 def g():
-    x = 1
     return 1
"""
    h = patch_hunks(patch)["pkg/m.py"]
    assert [base_line(h, n) for n in (1, 2, 3, 4, 5, 8, 9, 10, 20)] == [1, None, None, 2, 3, 6, 8, 9, 19]
    recon, run = tmp_path / "recon", tmp_path / "run"
    for root in (recon, run):
        (root / "pkg").mkdir(parents=True)
        (root / "pkg" / "m.py").write_text("x\n")
    hits = [f"gap {run}/pkg/m.py:5",   # two lines below its base line 3
            f"tryexit {run}/pkg/m.py:20",
            f"gap {run}/pkg/m.py:2",   # a line the patch added: no request
            f"gap {run}/pkg/other.py:7",  # a file the patch left alone keeps its lines
            "stub pkg.util", "gap /elsewhere/x.py:3"]
    out = map_hits(hits, str(run), str(recon), patch)
    assert out == [f"gap {recon}/pkg/m.py:3", f"tryexit {recon}/pkg/m.py:19", f"gap {recon}/pkg/other.py:7",
                   "stub pkg.util", "gap /elsewhere/x.py:3"]
    reqs = requests_from_run(out, [], str(recon))
    assert ("line", "pkg/m.py", 3) in reqs and ("line", "pkg/other.py", 7) in reqs
    # without the mapping every one of these locations is outside the reconstruction: no request
    assert not [r for r in requests_from_run(hits, [], str(recon)) if r[0] == "line"]


def test_one_round_of_disclosure_grows_the_world_by_the_answer_only(tmp_path):
    real, o = _repo(tmp_path)
    (real / "pkg" / "sub").mkdir()
    (real / "pkg" / "sub" / "data.txt").write_text("x\n")
    o = Oracle(str(real), ["pkg/__init__.py", "pkg/core.py", "pkg/util.py", "pkg/sub/data.txt"])
    real_lines = {p: (real / p).read_text().split("\n")[:-1] for p in o.files}
    k = _line(UTIL, "return x * 3")
    # the trace witnessed the line with other text (a later edit, say): it stays as witnessed
    world = {"lines": {"pkg/util.py": {k: "    return x * 3  # seen"}}, "lengths": {"pkg/util.py": 6},
             "exists": {"pkg/util.py"}}
    reqs = [("line", "pkg/util.py", k), ("name", "nowhere", None), ("module", "pkg.extra"),
            ("init", "pkg/sub"), ("dir", "pkg/sub"), ("line", "tests/test_x.py", 1)]
    got = disclose(world, o, reqs, real_lines, lambda p: p.startswith("tests/"))
    # the function, and the file's separator lines, blank; and one directory listing
    assert got["shown"] == {"pkg/util.py": [1, 3, 4]} and got["lines"] == 3 + 1
    assert world["lines"]["pkg/util.py"] == {1: "def helper(x):", k: "    return x * 3  # seen", 3: "", 4: ""}
    assert set(world["facts"]) == {"pkg/util.py"} and got["facts"] == 1
    assert world["gone"] == {"nowhere", "mod:pkg.extra"} and world["absent"] == {"pkg/sub"}
    assert world["complete_dirs"] == {"pkg/sub"} and world["files_exist"] == {"pkg/sub/data.txt"}
    again = disclose(world, o, reqs, real_lines, lambda p: p.startswith("tests/"))
    assert (again["lines"], again["facts"], again["absent"], again["gone"]) == (0, 0, set(), set())


def test_what_the_owner_said_is_missing_no_longer_blocks_a_verdict():
    hits = ["stub pkg.extra", "nomodule ujson", "gap /r/pkg/m.py:3"]
    un = ["name:nowhere", "mod:pkg.util:helper", "nomod:pkg.extra"]
    h2, un2 = drop_answered(hits, un, {"nowhere", "mod:pkg.extra", "mod:ujson"})
    assert h2 == ["gap /r/pkg/m.py:3"] and un2 == ["mod:pkg.util:helper"]
    assert blocks_verdict({"stub": 1}, ["stub pkg.extra"])
    assert not blocks_verdict({"stub": 1}, [])  # the stub's module was answered: gone
    assert blocks_verdict({"gap": 1}, []) and not blocks_verdict({"nomodule": 2, "extproc": 1}, [])
