"""Regression tests for reads of a path the reconstruction lacks where nothing says the real
repository lacks it too. In the held-out task keleshev__schema-247 (regime trace_f0_files) a test
opened LICENSE-MIT, a file at the root that no trace showed: the open failed, the hooks logged only
"nofile" (the lowest tier), and the grader gave a verdict, a silent false reject in 6 runs. A read
of such a path is a data gap now (main tier), and so is a probe or a listing of it
(test_fix12r2_probes, test_fix12r2_probes_review). A read of a path known to be missing from the
real repository too stays "nofile" (a footprint's known_absent, below a directory known whole or a
regular file, what the patch or the run removed); and the owner's answer to the request such a data
gap makes, that the checkout has nothing there, is recorded as known absent, so that disclosure
ends it."""

import json
import os
import subprocess
import sys

import pytest

from ghostrepo.ask import Oracle, disclose, requests_from_run
from ghostrepo.ghost import SITECUSTOMIZE, GhostRepo, apply_patch_edits
from ghostrepo.runner import SIGNAL_MAIN

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HAS_PYTEST = subprocess.run([sys.executable, "-c", "import pytest"]).returncode == 0

LOAD = "def load(p):\n    with open(p) as fh:\n        return fh.read()\n"
LINES = {"pkg/__init__.py": {1: ""}, "pkg/core.py": dict(enumerate(LOAD.split("\n")[:3], 1)),
         "data/known.txt": {1: "x"}, "keep.txt": {1: "x"}, "old.cfg": {1: "x"}}
LENGTHS = {"pkg/__init__.py": 1, "pkg/core.py": 3, "data/known.txt": 1, "keep.txt": 1, "old.cfg": 1}


def _setup(tmp_path, lines=LINES, lengths=LENGTHS, **world):
    root, site = tmp_path / "root", tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE)
    GhostRepo.from_world(lines, lengths, set(lines), **world).write(str(root))
    log = tmp_path / "hits.log"
    env = dict(os.environ, GHOST_ROOT=str(root), GHOST_HIT_LOG=str(log),
               PYTHONPATH=os.pathsep.join([str(site), str(root)]), PYTHONDONTWRITEBYTECODE="1")
    return root, log, env


def _run(py, root, env, log, code):
    (root / "t.py").write_text(code)
    r = subprocess.run([py, "t.py"], cwd=root, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return [h for h in log.read_text().split("\n") if h] if log.exists() else []


MISSING = ("def missing(f, *a):\n"
           "    try:\n        f(*a)\n    except (FileNotFoundError, NotADirectoryError):\n        return\n"
           "    raise AssertionError(a)\n")
# each read logs a data gap for its path, and nothing else (pathlib's read on 3.9 opens twice:
# io.open, then os.open in its opener)
GAPS = ("import os\n"
        "def logged():\n"
        "    if not os.path.exists(os.environ['GHOST_HIT_LOG']):\n        return []\n"
        "    with open(os.environ['GHOST_HIT_LOG']) as fh:\n        return fh.read().split('\\n')[:-1]\n"
        "def gap(path, f, *a):\n"
        "    n = len(logged())\n"
        "    try:\n        f(*a)\n    except FileNotFoundError:\n        pass\n"
        "    assert set(logged()[n:]) == {'datagap ' + path}, (path, f, logged()[n:])\n")


def test_reading_a_file_no_trace_showed_is_a_main_tier_gap_however_it_is_read(tmp_path, py):
    # (a) LICENSE-MIT and data/ are unknown: the real repository may hold them
    root, log, env = _setup(tmp_path)
    hits = _run(py, root, env, log,
                "import configparser, io, pathlib, pkg.core\n" + GAPS +
                "gap('LICENSE-MIT', open, 'LICENSE-MIT')\n"
                "gap('LICENSE-MIT', io.open, 'LICENSE-MIT', 'rb')\n"
                "gap('LICENSE-MIT', os.open, 'LICENSE-MIT', os.O_RDONLY)\n"
                "gap('LICENSE-MIT', pathlib.Path('LICENSE-MIT').read_text)\n"
                "gap('LICENSE-MIT', pathlib.Path('LICENSE-MIT').read_bytes)\n"
                "gap('LICENSE-MIT', io.open_code, 'LICENSE-MIT')\n"
                # the repository's code reading it (as schema's Use(open)), and configparser, which
                # skips a file it cannot open
                "gap('data/table.csv', pkg.core.load, 'data/table.csv')\n"
                "gap('config.ini', configparser.ConfigParser().read, ['config.ini'])\n")
    assert set(hits) == {"datagap LICENSE-MIT", "datagap data/table.csv", "datagap config.ini"}, hits
    assert all(h.split()[0] in SIGNAL_MAIN for h in hits)


def test_probing_or_listing_it_is_a_gap_too(tmp_path, py):
    # (b) the same paths probed: a data gap too, once for each path (test_fix12r2_probes); listed,
    # or opened as a directory to list it, a data gap each time (test_fix12r2_probes_review);
    # written: nothing. Then read, the gap (as above)
    root, log, env = _setup(tmp_path)
    hits = _run(py, root, env, log,
                "import os, pathlib\n" + MISSING +
                "assert not os.path.exists('LICENSE-MIT') and not os.path.isfile('LICENSE-MIT')\n"
                "assert not os.path.isdir('LICENSE-MIT') and not os.access('LICENSE-MIT', os.R_OK)\n"
                "assert not pathlib.Path('data/table.csv').is_file()\n"
                "for f in (os.stat, os.lstat, os.listdir, os.scandir):\n"
                "    missing(f, 'docs')\n"
                "missing(os.open, 'docs', os.O_RDONLY | os.O_DIRECTORY)\n"
                "with open('new.txt', 'w') as fh:\n    fh.write('x')\n"
                "missing(open, 'LICENSE-MIT')\n")
    assert hits == ["datagap LICENSE-MIT", "datagap data/table.csv", "datagap docs", "datagap docs",
                    "datagap docs", "datagap docs", "datagap LICENSE-MIT"], hits


def test_reading_a_path_known_missing_from_the_real_repository_too_logs_no_gap(tmp_path, py):
    # (c) known absent (a verifier footprint's run found gone.txt missing), below a directory known
    # whole (data/, a Python file too) or a regular file, what the patch removed (old.cfg) or this
    # process removed (a file, a tree), a test's file, the verifier's (tox.ini: nothing), and a
    # tool's own reads (coverage's configuration, the debugger's .pdbrc, which a doctest run looks
    # for): nothing that waits a verdict. Then an unknown path read: the gap, so the hooks were
    # watching
    root, log, env = _setup(tmp_path, complete_dirs={"data"}, known_absent={"gone.txt"})
    apply_patch_edits(str(root), "diff --git a/old.cfg b/old.cfg\ndeleted file mode 100644\n"
                                 "--- a/old.cfg\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n")
    tool = tmp_path / "site" / "coverage"
    tool.mkdir()
    (tool / "__init__.py").write_text("import configparser\n\ndef read():\n"
                                      "    return configparser.ConfigParser().read(['.coveragerc', 'tox.ini'])\n")
    os.makedirs(root / "build" / "sub")
    (root / "build" / "sub" / "a.txt").write_text("x")
    hits = _run(py, root, env, log,
                "import doctest, os, shutil, coverage\n" + MISSING +
                "for p in ('gone.txt', 'gone.txt/x', 'data/other.txt', 'keep.txt/x', 'old.cfg', 'data/extra.py',\n"
                "          'tests/data/x.json'):\n"
                "    missing(open, p)\n"
                "os.remove('keep.txt')\n"
                "missing(open, 'keep.txt')\n"
                "shutil.rmtree('build')\n"
                "missing(open, 'build/sub/a.txt')\n"
                "assert coverage.read() == []\n"
                "test = doctest.DocTestParser().get_doctest('>>> 1\\n1\\n', {}, 'x', None, 0)\n"
                "assert doctest.DocTestRunner().run(test).failed == 0\n"
                "missing(open, 'LICENSE-MIT')\n")
    assert hits == ["nofile gone.txt", "nofile gone.txt/x", "nofile data/other.txt", "nofile keep.txt/x",
                    "nofile old.cfg", "nofile data/extra.py", "nofile keep.txt", "nofile build/sub/a.txt",
                    "nofile .coveragerc", "nofile .pdbrc", "datagap LICENSE-MIT"], hits


def test_running_a_script_no_trace_showed_is_a_gap(tmp_path, py):
    # the real repository may have scripts/release.sh, and run it
    root, log, env = _setup(tmp_path)
    hits = _run(py, root, env, log,
                "import subprocess\n" + MISSING +
                "missing(subprocess.run, ['./scripts/release.sh'])\n")
    assert "datagap scripts/release.sh" in hits, hits
    assert all(h.split()[0] not in SIGNAL_MAIN for h in hits if h != "datagap scripts/release.sh"), hits


def test_the_owner_answers_that_the_checkout_has_no_such_file(tmp_path):
    real = tmp_path / "real"
    (real / "pkg").mkdir(parents=True)
    (real / "pkg" / "__init__.py").write_text("")
    (real / "LICENSE-MIT").write_text("Copyright\n")
    files = ["pkg/__init__.py", "LICENSE-MIT"]
    oracle = Oracle(str(real), files)
    real_lines = {p: (real / p).read_text().split("\n")[:-1] for p in files}
    world = {"lines": {}, "lengths": {}, "exists": set()}
    reqs = [("file", "LICENSE-MIT"), ("file", "NON-EXISTENT"), ("file", "data/sub/x.csv"),
            ("file", "tests/missing.txt"), ("file", "../up"), ("dir", "nowhere")]
    got = disclose(world, oracle, reqs, real_lines, lambda p: p.startswith("tests/"))
    # the file it has, whole; for the others, the topmost path that is missing
    assert world["lines"]["LICENSE-MIT"] == {1: "Copyright"}
    assert got["known_absent"] == world["known_absent"] == {"NON-EXISTENT", "data"}
    again = disclose(world, oracle, reqs, real_lines, lambda p: p.startswith("tests/"))
    assert (again["lines"], again["known_absent"]) == (0, set())


@pytest.mark.skipif(not HAS_PYTEST, reason="no pytest")
def test_a_test_that_opens_such_a_file_abstains_until_disclosure_answers(tmp_path):
    # as in keleshev__schema-247: test_schema.py opens LICENSE-MIT (which the real repository has)
    # and NON-EXISTENT (which it does not). Before the fix the reconstruction's run failed with
    # only "nofile" logged: a verdict of fail, where the real repository passes
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "schema.py").write_text(LOAD)
    (repo / "LICENSE-MIT").write_text("Copyright (c) 2012 Vladimir Keleshev\n")
    (repo / "tests" / "test_files.py").write_text(
        "import pytest\nfrom schema import load\n\n\ndef test_license():\n"
        "    assert load('LICENSE-MIT').startswith('Copyright')\n\n\ndef test_missing():\n"
        "    with pytest.raises(FileNotFoundError):\n        load('NON-EXISTENT')\n")
    world = tmp_path / "world.json"
    world.write_text(json.dumps({"lines": {"schema.py": {str(k): v for k, v in LINES["pkg/core.py"].items()}},
                                 "lengths": {"schema.py": 3}, "exists": ["schema.py"]}))

    def gr(*args):
        p = subprocess.run([sys.executable, "-m", "ghostrepo", *args], env=dict(os.environ, PYTHONPATH=ROOT),
                           capture_output=True, text=True)
        assert p.returncode in (0, 1, 3), p.stderr
        return p.returncode, p.stdout

    gr("build", str(world), str(tmp_path / "ghost"), "--verifier-from", str(repo))
    rc, out = gr("grade", str(tmp_path / "ghost"))
    r = json.loads(out)
    assert (rc, r["verdict"], r["hits"]) == (3, "abstain", {"datagap": 2}), r
    assert sorted(map(tuple, r["requests"])) == [("dir", "LICENSE-MIT"), ("dir", "NON-EXISTENT"),
                                                 ("file", "LICENSE-MIT"), ("file", "NON-EXISTENT")]
    (tmp_path / "grade.json").write_text(out)
    rc, out = gr("disclose", str(repo), str(world), "--needs", str(tmp_path / "grade.json"),
                 "-o", str(tmp_path / "world2.json"))
    assert json.loads(out)["known_absent"] == ["NON-EXISTENT"]
    gr("build", str(tmp_path / "world2.json"), str(tmp_path / "ghost2"), "--verifier-from", str(repo))
    rc, out = gr("grade", str(tmp_path / "ghost2"))
    r = json.loads(out)
    # NON-EXISTENT is missing from the real repository too: a probe of it, no more
    assert (rc, r["verdict"], r["passed"], r["hits"]) == (0, "pass", 2, {"nofile": 1}), r


def test_requests_for_a_read_gap_name_the_file(tmp_path):
    # (and a directory: a probe's or a listing's data gap may name one, test_fix12r2_probes_review)
    assert requests_from_run(["datagap LICENSE-MIT", "nofile hai"], [], str(tmp_path)) == [
        ("file", "LICENSE-MIT"), ("dir", "LICENSE-MIT"), ("file", "hai")]
