"""The quickstart in examples/quickstart runs as documented: a ten-message trace rebuilds a
two-file package, a correct fix passes, a wrong fix fails, and a run that reaches code the
trace never showed abstains and names the line it needs."""

import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EX = os.path.join(ROOT, "examples", "quickstart")


def _ghostrepo(*args):
    env = dict(os.environ, PYTHONPATH=ROOT)
    p = subprocess.run([sys.executable, "-m", "ghostrepo", *args], cwd=EX, env=env,
                       capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


@pytest.mark.skipif(subprocess.run([sys.executable, "-c", "import pytest"]).returncode != 0, reason="no pytest")
def test_quickstart(tmp_path):
    # as in the example's README, the output directory does not exist yet
    world, ghost = str(tmp_path / "qs" / "world.json"), str(tmp_path / "qs" / "ghost")
    rc, out, err = _ghostrepo("world", "trace.json", "--root", "/repo", "-o", world)
    assert rc == 0, err
    w = json.load(open(world))
    assert sorted(w["lines"]) == ["calc/__init__.py", "calc/stats.py"]
    assert w["lengths"]["calc/stats.py"] == 21
    # lines 1-10 from `open`, line 12 from `search_file`; nothing of median's body
    assert sorted(map(int, w["lines"]["calc/stats.py"])) == list(range(1, 11)) + [12]

    rc, out, err = _ghostrepo("build", world, ghost, "--verifier-from", "repo")
    assert rc == 0, err
    assert os.path.exists(os.path.join(ghost, "tests", "test_stats.py"))

    def grade(patch, *pytest_args):
        rc, out, err = _ghostrepo("grade", ghost, "--patch", patch, "--", *pytest_args)
        return rc, json.loads(out)

    rc, r = grade("fix.diff", "-k", "mean")
    assert (rc, r["verdict"], r["passed"]) == (0, "pass", 2)
    rc, r = grade("wrong.diff", "-k", "mean")
    assert (rc, r["verdict"]) == (1, "fail")
    assert any("test_mean_empty" in f for f in r["failed"])
    # test_median runs median's body, which the trace never showed: the grader abstains and
    # names the first unknown line in base numbering (the fix moved it to line 15 of the copy)
    rc, r = grade("fix.diff")
    assert (rc, r["verdict"]) == (3, "abstain")
    assert r["needs"] == ["calc/stats.py:13"] and r["requests"] == [["line", "calc/stats.py", 13]]

    # the owner answers from the real checkout with that function and nothing else; rebuilt,
    # the reconstruction gives every test the real repository's verdict
    needs, world2, ghost2 = tmp_path / "qs" / "grade.json", str(tmp_path / "qs" / "world2.json"), str(tmp_path / "qs" / "ghost2")
    needs.write_text(json.dumps(r))
    rc, out, err = _ghostrepo("disclose", "repo", world, "--needs", str(needs), "-o", world2)
    assert rc == 0, err
    d = json.loads(out)
    assert d["disclosed"] == {"calc/stats.py": "11,13-21"} and (d["gone"], d["absent"]) == ([], [])
    w2 = json.load(open(world2))
    assert w2["lines"]["calc/stats.py"]["11"] == "" and set(w2["facts"]) == {"calc/stats.py"}
    rc, out, err = _ghostrepo("build", world2, ghost2, "--verifier-from", "repo")
    assert rc == 0, err
    rc, out, err = _ghostrepo("grade", ghost2, "--patch", "fix.diff")
    r = json.loads(out)
    assert (rc, r["verdict"], r["passed"], r["requests"]) == (0, "pass", 3, [])
    rc, out, err = _ghostrepo("grade", ghost2, "--patch", "wrong.diff")
    assert (rc, json.loads(out)["verdict"]) == (1, "fail")
