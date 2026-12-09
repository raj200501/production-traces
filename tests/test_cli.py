"""End to end: footprint a toy repository, rebuild it from the footprint, grade patches."""

import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

MOD = '''"""Toy module."""


def add(a, b):
    return a + b


def scale(xs, k):
    out = []
    for x in xs:
        if x is None:
            out.append(None)
        else:
            out.append(x * k)
    return out


def unused(s):
    return s.upper()
'''

TEST = '''from calc.mod import add, scale


def test_add():
    assert add(2, 3) == 5


def test_scale():
    assert scale([1, 2], 3) == [3, 6]


def test_scale_none():
    assert scale([None, 1], 2) == [None, 2]
'''


def _ghostrepo(*args, cwd=None):
    env = dict(os.environ, PYTHONPATH=ROOT)
    p = subprocess.run([sys.executable, "-m", "ghostrepo", *args], cwd=cwd, env=env,
                       capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def _patch(old: str, new: str) -> str:
    import difflib
    d = difflib.unified_diff(old.splitlines(True), new.splitlines(True), "a/calc/mod.py", "b/calc/mod.py")
    return "diff --git a/calc/mod.py b/calc/mod.py\n" + "".join(d)


@pytest.mark.skipif(subprocess.run([sys.executable, "-c", "import pytest"]).returncode != 0, reason="no pytest")
def test_footprint_build_grade(tmp_path):
    repo = tmp_path / "repo"
    (repo / "calc").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "calc" / "__init__.py").write_text("")
    (repo / "calc" / "mod.py").write_text(MOD)
    (repo / "tests" / "test_mod.py").write_text(TEST)
    world = tmp_path / "fp.json"
    rc, out, err = _ghostrepo("footprint", str(repo), "-o", str(world), "--grain", "line", "--", "-q", "tests")
    assert rc == 0, err
    stats = json.loads(out.strip().splitlines()[-1])
    assert stats["tests_passed"] == 3 and 0 < stats["disclosed_frac"] < 1
    w = json.loads(world.read_text())
    lines = w["lines"]["calc/mod.py"]
    assert "21" not in lines  # the body of unused() never ran: not disclosed

    ghost = tmp_path / "ghost"
    rc, out, err = _ghostrepo("build", str(world), str(ghost), "--verifier-from", str(repo))
    assert rc == 0, err
    assert (ghost / "tests" / "test_mod.py").exists()

    def grade(new_src):
        pf = tmp_path / "p.diff"
        pf.write_text(_patch(MOD, new_src))
        rc, out, err = _ghostrepo("grade", str(ghost), "--patch", str(pf), "--", "-q", "tests")
        return json.loads(out)["verdict"]

    assert grade(MOD) == "pass"  # no change
    assert grade(MOD.replace("return a + b", "return a - b")) == "fail"  # wrong, on witnessed code
    # a patch that routes add() through unused(), whose body the reconstruction never saw: the
    # grader abstains instead of rejecting a patch that might be right
    assert grade(MOD.replace("return a + b", "return int(unused(str(a + b)))")) == "abstain"
