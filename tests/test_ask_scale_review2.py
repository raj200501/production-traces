"""Regression tests for the second review of disclosure on demand at scale (branch ask/scale). Each
test names the finding it covers and fails on the code and text before the fix.

* F1 (imports): a module a listing named below a name the builder takes for the checkout's own
  state (``pkg/venv``) is not built, and a caught import of it logged only ``nomodule`` (any tier):
  the run got a verdict, the import having failed in the reconstruction alone. And a module the real
  checkout has as a directory without a module file (a namespace package's portion) was said to be
  missing, so the run whose import of it failed got a verdict the next round.
* NEW-R1: a run in a candidate's patched copy that probes a directory its patch emptied there, or
  lists the one above it, asks every round for what no answer reaches; such runs were not told apart.
* N1: the packages the held-out run added were judged by ``TaskEnv.add_packages``, which records
  every package asked for and returns True if any one installed.
* N2: a base that passes every required fail-to-pass test and fails a pass-to-pass one counted as
  reproduced.
* N3: what analyze_ask lists of each start left without full coverage, and how ask_run counts the
  kinds of request.
* N4: the protocol's recount stopped on a file that holds no record or cannot be read.
* N5: the freeze procedure, and the task-building program that a stop left half written.
"""

import copy
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import analyze_ask  # noqa: E402
import ask_run  # noqa: E402
from dyn_run import is_verifier, write_regime  # noqa: E402
from ghostrepo.ask import blocks_verdict, disclose, drop_answered, map_hits, requests_from_run  # noqa: E402
from ghostrepo.ghost import apply_patch_edits  # noqa: E402
from ghostrepo.runner import missing_names, python_text, unresolved  # noqa: E402

from test_ask_scale_review import _checkout, _env, _flat, _hd, _lay_out, _program, _records, _text  # noqa: E402
from test_fix13_ask import _ask  # noqa: E402

TESTS = {"tests/test_x.py": "def test_x():\n    pass\n"}


def _run_any(tmp_path, root, code, tag, ghost=True):
    """``code`` run in ``root`` (with the hooks unless ``ghost`` is False), from a script outside it:
    what it printed (and the last line of an uncaught exception), what it logged but the programs it
    started, and the whole output (for ``runner.missing_names``)."""
    log, env = _env(tmp_path, root, tag)
    if not ghost:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GHOST_")}
        env.update(PYTHONPATH=str(root), PYTHONDONTWRITEBYTECODE="1")
    if log.exists():
        log.unlink()
    script = tmp_path / f"{tag}_t.py"
    script.write_text(code)
    r = subprocess.run([sys.executable, str(script)], cwd=root, env=env, capture_output=True, text=True)
    out = r.stdout.strip()
    if r.returncode:
        out += ("\n" if out else "") + "EXC " + r.stderr.strip().split("\n")[-1]
    hits = [h for h in log.read_text().split("\n") if h and not h.startswith("extproc ")] if ghost and log.exists() else []
    return out, hits, r.stdout + r.stderr


def _rounds(tmp_path, real, world, oracle, lines, V, code, tops, max_rounds=6, with_unbuilt=True):
    """scripts/ask_run.py's rounds for one run with the real builder and hooks: build, run, read the
    missing names from the output, drop what the owner answered, and withhold the verdict on a main
    record or (``with_unbuilt``) a failed import of a module the reconstruction lacks; else ask and
    disclose. Returns each round's (output, records, unbuilt modules, blocked), and why it ended."""
    from ghostrepo.ask import unbuilt_modules

    log = []
    world.setdefault("gone", set())
    world.setdefault("known_absent", set())
    for n in range(1, max_rounds + 1):
        dst = tmp_path / f"recon{n}"
        write_regime(str(dst), str(real), world, set(), V, [], [], [])
        out, hits, full = _run_any(tmp_path, dst, code, f"r{n}")
        names = missing_names(full)
        un = unresolved(str(dst), names, tops, python_text(str(dst))) if names else []
        hl, un = drop_answered(hits, un, world["gone"], world["known_absent"])
        hd = _hd(hl)
        if un:
            hd["undef_out"] = len(un)
        ub = unbuilt_modules(hl, world, str(dst)) if with_unbuilt else []
        blocked = blocks_verdict(hd, hl) or bool(ub)
        log.append((out, hits, ub, blocked))
        if not blocked:
            return log, "verdict"
        got = disclose(world, oracle, requests_from_run(map_hits(hl, str(dst), str(dst)), un, str(dst)), lines,
                       is_verifier)
        if not (got["lines"] or got["absent"] or got["gone"] or got["known_absent"] or got["facts"] or got["listed"]):
            return log, "nothing_new"
    return log, "capped"


# --- F1: a failed import below a name the builder takes for the checkout's own state ------------

VENV = {"README.md": "# r\n", "setup.py": "x = 1\n", "pkg/__init__.py": "", "pkg/core.py": "X = 1\n",
        "pkg/venv/__init__.py": "", "pkg/venv/core.py": "def make():\n    return 1\n",
        "pkg/venv/utils.py": "U = 1\n", **TESTS}
VENV_CODE = ("import os\nprint(os.path.isdir('pkg/venv'), os.path.exists('pkg/venv/core.py'))\n"
             "try:\n    import pkg.venv.utils as u\n    print('import ok', u.U)\n"
             "except ImportError:\n    print('import failed')\n")


def test_a_failed_import_of_a_module_the_world_knows_and_the_build_lacks_is_no_verdict(tmp_path):
    # F1: the owner's listing of pkg/venv names utils.py, which from_world does not make (below
    # "venv"); the import of it fails in the reconstruction alone and logs only nomodule (any tier),
    # so the run got a verdict, "import failed", where the real run imports it
    real = tmp_path / "real"
    oracle, lines, V, _, _ = _checkout(real, VENV)
    world = {"lines": {"pkg/core.py": {1: "X = 1"}, "pkg/__init__.py": {}},
             "lengths": {"pkg/core.py": 1, "pkg/__init__.py": 0}, "exists": {"pkg/core.py", "pkg/__init__.py"}}
    want = _run_any(tmp_path, real, VENV_CODE, "real", ghost=False)[0]
    assert want == "True True\nimport ok 1"
    log, ended = _rounds(tmp_path, real, copy.deepcopy(world), oracle, lines, V, VENV_CODE, {"pkg", "tests"})
    # a round whose only record is the failed import of a module the world knows exists
    quiet = [e for e in log if e[1] == ["nomodule pkg.venv.utils"]]
    assert quiet and all(e[2] == ["pkg.venv.utils"] and e[3] for e in quiet), log
    assert ended == "verdict" and log[-1][0] == want, log
    # without the rule, that round gave its verdict: the import failed in the reconstruction alone
    (tmp_path / "without").mkdir()
    log0, ended0 = _rounds(tmp_path / "without", real, copy.deepcopy(world), oracle, lines, V, VENV_CODE,
                           {"pkg", "tests"}, with_unbuilt=False)
    assert ended0 == "verdict" and log0[-1][0] == "True True\nimport failed"


NS = {"README.md": "# r\n", "pkg/__init__.py": "", "pkg/core.py": "X = 1\n", "pkg/ns/mod.py": "M = 1\n", **TESTS}


def test_a_namespace_package_is_not_a_module_the_repository_lacks(tmp_path):
    # F1 (found while fixing it): pkg/ns is a directory without __init__.py, a namespace package's
    # portion that Python imports whatever it holds. The owner said module pkg.ns was gone; the
    # next round's run, whose uncaught import of pkg.ns.mod still failed in the reconstruction, then
    # got a verdict (ModuleNotFoundError) where the real run prints "ok 1". Now the owner answers
    # with the directory's listing, and the module it names is asked for in turn
    real = tmp_path / "real"
    oracle, lines, V, _, _ = _checkout(real, NS)
    assert oracle.absent_names([("module", "pkg.ns")]) == set()
    assert oracle.absent_names([("module", "pkg.nothere")]) == {"mod:pkg.nothere"}
    code = "import pkg.ns.mod as m\nprint('ok', m.M)\n"
    assert _run_any(tmp_path, real, code, "real", ghost=False)[0] == "ok 1"
    world = {"lines": {"pkg/__init__.py": {}, "pkg/core.py": {1: "X = 1"}},
             "lengths": {"pkg/__init__.py": 0, "pkg/core.py": 1}, "exists": {"pkg/__init__.py", "pkg/core.py"}}
    log, ended = _rounds(tmp_path, real, world, oracle, lines, V, code, {"pkg", "tests"}, max_rounds=5)
    assert not world["gone"] and "pkg/ns" in world["complete_dirs"] and "pkg/ns" in world["absent"]
    assert ended == "verdict" and log[-1][0] == "ok 1", log
    assert all(e[3] for e in log[:-1]) and len(log) == 3


def _venv_task(tmp_path, monkeypatch):
    """test_fix2_artifacts' task with a package acme/venv whose utils module the tests import (caught):
    in a reconstruction, a run that lacks acme/core.py or the directory acme/venv logs a data gap; one
    that lacks acme/venv/utils.py logs the failed import at the any tier, and its test fails."""
    import test_fix2_artifacts as T

    monkeypatch.setattr(T, "TRACKED", dict(T.TRACKED, **{"acme/venv/__init__.py": "", "acme/venv/utils.py": "U = 1\n"}))

    class VenvEnv(T.FakeEnv):
        def run_tests(self, tree, test_files, known, timeout=300, trace_out=None, open_log=None, patchfail=None):
            r = super().run_tests(tree, test_files, known, timeout, trace_out, open_log, patchfail)
            if not os.path.exists(os.path.join(tree, ".ghost_unmade")) or patchfail is not None:
                return r
            lines = []
            if not os.path.isfile(os.path.join(tree, "acme", "core.py")):
                lines.append("datagap acme/core.py")
            if not os.path.isdir(os.path.join(tree, "acme", "venv")):
                lines += ["datagap acme/venv", "nomodule acme.venv"]
            elif not os.path.isfile(os.path.join(tree, "acme", "venv", "utils.py")):
                lines.append("nomodule acme.venv.utils")
            if lines:
                r["status"] = {t: "FAILED" for t in known}  # the import failed: the test fails
            r["hit_lines"] = lines
            r["hits"] = dict(r["hits"], **_hd(lines))
            return r

    return VenvEnv


def test_ask_run_withholds_the_verdict_of_an_import_the_reconstruction_alone_fails(tmp_path, monkeypatch):
    # F1 in ask_run's own rounds: the round after the owner listed acme/venv, the runs of good and gold
    # logged only "nomodule acme.venv.utils" and were given "fail" (two silent false rejects per start)
    import test_fix2_artifacts as T

    env = _venv_task(tmp_path, monkeypatch)
    repos = tmp_path / "repos"
    repos.mkdir()
    T.git("clone", "-q", "--bare", T.make_repo(tmp_path), str(repos / "acme__acme.git"))
    monkeypatch.setattr(ask_run, "REPOS", str(repos))
    monkeypatch.setattr(ask_run, "TaskEnv", env)
    monkeypatch.setattr(ask_run, "MAX_ROUNDS", 8)
    monkeypatch.setattr(T.FakeEnv, "seen", [])
    world = {"lines": {"acme/core.py": {1: "X = 1"}}, "lengths": {"acme/core.py": 1}, "exists": ["acme/core.py"]}
    trajs = [dict(copy.deepcopy(world), patch=patch, patch_hash=h, target=target, model="m", n_actions=1)
             for patch, h, target in ((T.GOOD, "good", True), (T.BAD, "bad", False))]
    meta = {"instance_id": "acme__acme-1", "repo": "acme/acme", "base_commit": "HEAD", "test_patch": "",
            "FAIL_TO_PASS": [T.F2P], "PASS_TO_PASS": [], "patch": T.GOLD}
    audit = {"stage": "done", "REQ_F2P": [T.F2P], "REQ_P2P": [],
             "real_base": {"secs": 0.0, "status": {T.F2P: "FAILED"}},
             "real_gold": {"secs": 0.0, "status": {T.F2P: "PASSED"}},
             "candidates": [{"hash": h, "real": h == "good"} for h in ("good", "bad")]}
    res = {}
    ask_run._ask(meta, trajs, audit, str(tmp_path / "work"), res, 1.0)
    assert "error" not in res, res.get("error")
    assert res["real"] == {"base": False, "gold": True, "good": True, "bad": False}
    for name, s in res["starts"].items():
        wrong = {lab: v for lab, v in s["labels"].items() if v["verdict"] != v["real"]}
        assert not wrong, (name, wrong, s["round_log"])
        assert set(s["labels"]) == {"base", "gold", "good", "bad"}, (name, s["unresolved"])
        # (review 3: the module a listing named below acme/venv is asked for before the runs,
        # ask.ask_unbuilt, rather than by the record of a failed import)
        asked = [q for r in s["round_log"] for q in r.get("unbuilt_sample", [])]
        assert "acme/venv/utils.py" in asked, (name, asked)


# --- NEW-R1: a run stalled by a directory its patch emptied in the copy -------------------------

DATA = {"README.md": "# r\n", "data/a.csv": "a\n", "data/sub/only.txt": "x\n", "pkg/__init__.py": "",
        "pkg/core.py": "X = 1\n", **TESTS}
DEL = ("diff --git a/data/sub/only.txt b/data/sub/only.txt\ndeleted file mode 100644\n"
       "--- a/data/sub/only.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n")


def test_a_run_blocked_only_by_a_directory_its_patch_emptied_is_told_apart(tmp_path):
    # NEW-R1, with the real builder and hooks: the patch empties data/sub in the copy, which
    # apply_patch_edits removes and leaves unknown, and takes data out of what is known whole: a
    # listing of data (dirgap data) or a probe at or below data/sub (pathgap data/sub) asks for what
    # no answer reaches. A probe of another missing file asks for what the owner answers
    from ghostrepo.ask import emptied_dir_stall

    real = tmp_path / "real"
    oracle, lines, V, _, _ = _checkout(real, DATA)
    world = {"lines": {"pkg/core.py": {1: "X = 1"}}, "lengths": {"pkg/core.py": 1}, "exists": {"pkg/core.py"}}
    disclose(world, oracle, [("dir", "data"), ("dir", "data/sub"), ("file", "data/sub/only.txt")], lines, is_verifier)
    dst = tmp_path / "recon"
    write_regime(str(dst), str(real), world, set(), V, [], [], [])
    got = {}
    for tag, code in (("list", "import os\nprint(sorted(os.listdir('data')))\n"),
                      ("probe", "import os\nprint(os.path.exists('data/sub'))\n"),
                      ("below", "import os\nprint(os.path.exists('data/sub/x.txt'))\n"),
                      ("other", "import os\nprint(os.path.exists('data/missing.csv'))\n"),
                      ("both", "import os\nprint(sorted(os.listdir('data')), os.path.exists('data/missing.csv'))\n")):
        where = tmp_path / f"copy_{tag}"
        shutil.copytree(dst, where, symlinks=True)
        apply_patch_edits(str(where), DEL)
        _, hits, _ = _run_any(tmp_path, where, code, tag)
        assert blocks_verdict(_hd(hits), hits), (tag, hits)
        got[tag] = (hits, emptied_dir_stall(hits, str(where), str(dst)))
    assert got["list"] == (["dirgap data"], True)
    assert got["probe"] == (["pathgap data/sub"], True) and got["below"] == (["pathgap data/sub"], True)
    assert got["other"] == (["datagap data/missing.csv"], False)
    assert got["both"][1] is False
    # in the reconstruction itself (no patch) nothing is emptied
    assert emptied_dir_stall(["dirgap data"], str(dst), str(dst)) is False


def test_ask_run_lists_the_runs_an_emptied_directory_stalls_and_analyze_ask_counts_their_starts(tmp_path, monkeypatch):
    # NEW-R1 in ask_run's rounds: candidate "gooddel" also deletes data/sub/only.txt; every run lists
    # data, which the owner's listing makes whole, but in gooddel's copy data is no longer whole: it
    # asks for that listing every round, and the start ends nothing_new without telling why
    import test_fix2_artifacts as T

    monkeypatch.setattr(T, "TRACKED", dict(T.TRACKED, **{"data/a.csv": "a\n", "data/sub/only.txt": "x\n"}))

    class ListEnv(T.FakeEnv):
        def run_tests(self, tree, test_files, known, timeout=300, trace_out=None, open_log=None, patchfail=None):
            r = super().run_tests(tree, test_files, known, timeout, trace_out, open_log, patchfail)
            if os.path.exists(os.path.join(tree, ".ghost_unmade")) and patchfail is None:
                complete = set(open(os.path.join(tree, ".ghost_complete_dirs")).read().split()) \
                    if os.path.exists(os.path.join(tree, ".ghost_complete_dirs")) else set()
                if "data" not in complete:  # the hooks' rule for a listing of a directory not known whole
                    r["hit_lines"] = ["dirgap data"]
                    r["hits"] = {"dirgap": 1}
            return r

    repos = tmp_path / "repos"
    repos.mkdir()
    T.git("clone", "-q", "--bare", T.make_repo(tmp_path), str(repos / "acme__acme.git"))
    monkeypatch.setattr(ask_run, "REPOS", str(repos))
    monkeypatch.setattr(ask_run, "TaskEnv", ListEnv)
    monkeypatch.setattr(ask_run, "MAX_ROUNDS", 6)
    monkeypatch.setattr(T.FakeEnv, "seen", [])
    world = {"lines": {"acme/core.py": {1: "X = 1"}, "data/sub/only.txt": {1: "x"}, "data/a.csv": {1: "a"}},
             "lengths": {"acme/core.py": 1, "data/sub/only.txt": 1, "data/a.csv": 1},
             "exists": ["acme/core.py", "data/sub/only.txt", "data/a.csv"]}
    trajs = [dict(copy.deepcopy(world), patch=patch, patch_hash=h, target=target, model="m", n_actions=1)
             for patch, h, target in ((T.GOOD, "good", True), (T.BAD, "bad", False), (T.GOLD + DEL, "gooddel", True))]
    meta = {"instance_id": "acme__acme-1", "repo": "acme/acme", "base_commit": "HEAD", "test_patch": "",
            "FAIL_TO_PASS": [T.F2P], "PASS_TO_PASS": [], "patch": T.GOLD}
    audit = {"stage": "done", "REQ_F2P": [T.F2P], "REQ_P2P": [],
             "real_base": {"secs": 0.0, "status": {T.F2P: "FAILED"}},
             "real_gold": {"secs": 0.0, "status": {T.F2P: "PASSED"}},
             "candidates": [{"hash": h, "real": h != "bad"} for h in ("good", "bad", "gooddel")]}
    res = {}
    ask_run._ask(meta, trajs, audit, str(tmp_path / "work"), res, 1.0)
    assert "error" not in res, res.get("error")
    s = res["starts"]["trace_f0"]
    assert s["unresolved"] == ["gooddel"] and s["ended"] == "nothing_new", s["round_log"]
    assert [r["emptied_dir_stalls"] for r in s["round_log"]][-1] == ["gooddel"]
    assert all(not v["verdict"] or v["real"] for v in s["labels"].values())
    c = analyze_ask.candidate_summary([("acme__acme-1", s, "trace_f0")])
    assert c["emptied_dir_starts"] == 1
    (e,) = c["not_full_starts"]
    assert (e["start"], e["unresolved_candidates"], e["last_emptied_dir_stalls"]) == ("trace_f0", ["gooddel"], ["gooddel"])


# --- N1: the packages the held-out run added, judged by its distributions -----------------------


def _pkg_env(installable):
    """test_fix2_artifacts' environment whose package installs behave as TaskEnv.add_packages's do
    (every package asked for recorded in ``installed``; True if any one installed) and whose
    distributions are those that installed: only those in ``installable`` do."""
    import test_fix2_artifacts as T

    class PkgEnv(T.FakeEnv):
        asked: list = []

        def add_packages(self, dists):
            PkgEnv.asked.append(list(dists))
            self.installed.extend(dists)
            return any(d in installable for d in dists)

        def dists(self):  # as TaskEnv.dists names them
            return sorted(["acme==1.0"] + [re.sub(r"[-_.]+", "-", re.split(r"[<>=]", d)[0]).lower() + "==1.0"
                                           for d in self.installed if d in installable])

    PkgEnv.asked = []
    return PkgEnv


def test_a_package_the_held_out_environment_lacked_is_not_asked_for(tmp_path, monkeypatch):
    # N1 (i): dyn_run records every package it asked for; one that did not install there was never
    # part of the environment that graded the task, and failed here too: the task was left out
    from test_ask_scale_review import _fake_task

    env = _pkg_env(installable=())
    T, meta, trajs, audit = _fake_task(tmp_path, monkeypatch, env)
    audit["extra_packages"], audit["dists"] = ["Ghost_Pkg"], ["acme==1.0"]
    res = {}
    ask_run._ask(meta, trajs, audit, str(tmp_path / "work"), res, 1.0)
    assert "error" not in res, res.get("error")
    assert env.asked == [] and res["packages_ok"] is True and res["packages_missing"] == []
    assert "not_reproduced" not in res and set(res["starts"]) == {"empty", "trace_f0", "stitch_all"}


def test_a_package_that_does_not_install_among_several_leaves_the_task_out(tmp_path, monkeypatch):
    # N1 (ii): add_packages returned True since pytest-mock installed, hiding pytest-asyncio's
    # failure: the task was graded in an environment its held-out run did not grade in
    from test_ask_scale_review import _fake_task

    env = _pkg_env(installable=("pytest-mock",))
    T, meta, trajs, audit = _fake_task(tmp_path, monkeypatch, env)
    audit["extra_packages"] = ["pytest-mock", "pytest_asyncio>=0.21", "ghost-pkg"]
    audit["dists"] = ["acme==1.0", "pytest-asyncio==0.23.0", "pytest-mock==3.0.0"]
    res = {}
    ask_run._ask(meta, trajs, audit, str(tmp_path / "work"), res, 1.0)
    assert "error" not in res, res.get("error")
    # ghost-pkg, which the held-out environment lacked, is not asked for
    assert env.asked == [["pytest-mock", "pytest_asyncio>=0.21"]]
    assert res["packages_missing"] == ["pytest_asyncio>=0.21"] and res["packages_ok"] is False
    assert res["not_reproduced"] == ["packages"] and "starts" not in res and "install_log" in res


def test_a_requirements_distribution_name_is_written_as_dists_writes_it():
    assert [ask_run.dist_name(s) for s in ("PyYAML", "pytest_mock", "requests[socks]>=2", "zope.interface ; python_version<'4'",
                                           "Foo.Bar-baz==1.0", "x @ file:///x")] == \
        ["pyyaml", "pytest-mock", "requests", "zope-interface", "foo-bar-baz", "x"]


# --- N2: the base must fail a required fail-to-pass test -----------------------------------------


def test_a_base_that_fails_only_a_pass_to_pass_test_does_not_reproduce_the_task(tmp_path, monkeypatch):
    # N2: here the base passes the fail-to-pass test (the held-out run's base failed it) and fails a
    # pass-to-pass one: its verdict is "fail", so the task counted as reproduced, though nothing here
    # tells what the fix changes
    from test_ask_scale_review import _fake_task
    import test_fix2_artifacts as T

    P2P = "tests/test_acme.py::test_y"

    class P2PEnv(T.FakeEnv):
        def run_tests(self, tree, test_files, known, timeout=300, trace_out=None, open_log=None, patchfail=None):
            r = super().run_tests(tree, test_files, known, timeout, trace_out, open_log, patchfail)
            r["status"] = dict(r["status"], **{T.F2P: "PASSED"})
            return r

    T, meta, trajs, audit = _fake_task(tmp_path, monkeypatch, P2PEnv)
    meta["PASS_TO_PASS"], audit["REQ_P2P"] = [P2P], [P2P]
    res = {}
    ask_run._ask(meta, trajs, audit, str(tmp_path / "work"), res, 1.0)
    assert "error" not in res, res.get("error")
    assert res["real"] == {"base": False, "gold": True}
    assert res["not_reproduced"] == ["base"] and "starts" not in res
    # a base that fails the fail-to-pass test still reproduces it
    (tmp_path / "f2p").mkdir()
    T, meta, trajs, audit = _fake_task(tmp_path / "f2p", monkeypatch, T.FakeEnv)
    meta["PASS_TO_PASS"], audit["REQ_P2P"] = [P2P], [P2P]
    res = {}
    ask_run._ask(meta, trajs, audit, str(tmp_path / "f2p" / "work"), res, 1.0)
    assert "error" not in res and "not_reproduced" not in res and "starts" in res


# --- N3: what is listed of each start, and how requests are counted -----------------------------


def test_each_round_counts_a_request_once_and_samples_the_candidates_apart(tmp_path, monkeypatch):
    # N3: request_kinds counted a request once per run that made it (base, gold and both candidates
    # asked for the same file and directory: 4 each) while requests counted it once
    res = _ask(tmp_path, monkeypatch, rounds=3, always=True, fresh=False)
    for s in res["starts"].values():
        for r in s["round_log"]:
            if not r["requests"]:
                continue
            assert sum(r["request_kinds"].values()) == r["requests"], r
            assert sum(r["candidate_request_kinds"].values()) == r["candidate_requests"], r
            assert r["candidate_request_sample"] and set(r["candidate_request_sample"]) <= set(r["request_sample"])
            assert r["emptied_dir_stalls"] == []


def test_each_start_left_without_full_coverage_is_listed_with_its_start_and_candidates():
    # N3: pooled, the entries did not say which start they were of; nor did any entry name its
    # unresolved candidates, nor sample the candidates' requests apart from base's and gold's
    recs = _records()
    for r in recs:
        for s in r["starts"].values():
            s["round_log"][-1]["candidate_request_sample"] = ["('file', 'x')"]
    s = analyze_ask.summarize([r for r in recs if r.get("starts")])
    pooled = s["pooled"]["candidates"]["not_full_starts"]
    assert pooled and all(e["start"] in ("empty", "trace_f0", "stitch_all") for e in pooled)
    for name in ("empty", "trace_f0", "stitch_all"):
        for e in s.get(name, {}).get("candidates", {}).get("not_full_starts", []):
            assert e["start"] == name
            assert e["unresolved_candidates"] and all(x not in ("base", "gold") for x in e["unresolved_candidates"])
            assert len(e["unresolved_candidates"]) == e["candidates_unresolved"]
            assert e["last_candidate_request_sample"] == ["('file', 'x')"]
    assert "emptied_dir_starts" in s["pooled"]["candidates"]


def test_the_protocol_lists_what_analyze_ask_lists_of_each_start():
    # N3: the fields of not_full_starts and of the round log, and what facts_frac_of_repo_median covers
    t = _flat(_text("results/ask_protocol.md"))
    for f in ("`instance_id`, `start`", "`unresolved_candidates`", "`last_request_kinds`", "`last_candidate_request_kinds`",
              "`last_request_sample`, `last_candidate_request_sample`", "`emptied_dir_starts`",
              "`last_emptied_dir_stalls`", "`candidate_request_sample`", "`emptied_dir_stalls`",
              "each request counted once however many runs made it"):
        assert f in t, f
    assert "per start only and over every task's start (with a candidate or not)" in t
    d = _flat(analyze_ask.__doc__)
    assert "over every task's start, as the other measures here, with a candidate or not" in d
    assert "``emptied_dir_starts``" in d


# --- N4: the recount -------------------------------------------------------------------------------


def test_the_recount_skips_a_file_that_holds_no_record_and_marks_a_task_not_reproduced(tmp_path):
    # N4: a JSON value other than an object raised AttributeError, an unreadable file OSError; and its
    # list of real verdicts that differ held the not-reproduced tasks' base and gold unmarked
    out, audit = tmp_path / "out", tmp_path / "audit"
    out.mkdir()
    audit.mkdir()
    for r in _records():
        (out / (r["instance_id"] + ".json")).write_text(json.dumps(r))
        (audit / (r["instance_id"] + ".json")).write_text(json.dumps({"stage": "install"}))
    (out / "list.json").write_text("[]")
    (out / "dir.json").mkdir()
    (out / "nr.json").write_text(json.dumps({"instance_id": "nr", "not_reproduced": ["gold"],
                                             "real": {"base": False, "gold": False}}))
    (audit / "nr.json").write_text(json.dumps({"stage": "done", "REQ_F2P": ["t"], "REQ_P2P": [],
                                               "real_base": {"status": {"t": "FAILED"}},
                                               "real_gold": {"status": {"t": "PASSED"}}, "candidates": []}))
    (tmp_path / "recount.py").write_text(_program("Recount."))
    p = subprocess.run([sys.executable, "-I", str(tmp_path / "recount.py"), str(out), str(audit)],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert f"does not parse {out / 'list.json'}" in p.stdout and f"does not parse {out / 'dir.json'}" in p.stdout
    assert "real verdict differs nr gold held-out True here False (not reproduced)" in p.stdout
    got = {line.split()[0]: line for line in p.stdout.splitlines()}
    s = analyze_ask.summarize([r for r in _records() if r.get("starts")])
    assert f"tasks {s['pooled']['candidates']['tasks']} " in got["pooled"]
    t = _flat(_text("results/ask_protocol.md"))
    assert "those of the tasks left out as not reproduced too (their base and gold runs, marked so)" in t
    assert "holds no record (a JSON value other than an object) is named and skipped" in t


# --- N5: the freeze and the task-building program --------------------------------------------------


def test_the_freeze_hashes_the_tracked_files_and_is_updated_with_a_listed_change():
    # N5: "every file of ghostrepo/" took in the bytecode of an untracked __pycache__; and after a
    # listed change the step-1 hashes were stale, so --check-sha256 refused the run
    t = _flat(_text("results/ask_protocol.md"))
    assert "of every file git tracks in `ghostrepo/` (`git ls-files ghostrepo`" in t
    assert "every file of `ghostrepo/`" not in t
    assert ("the hash block's line of each file it changes is replaced by the file's new hash, the step-1 line "
            "kept outside the block beside the reason") in t


def test_the_task_building_program_leaves_nothing_half_written(tmp_path):
    # N5: a missing result stopped the program after it had made TASKS_ASK and AUDIT_ASK and copied
    # some tasks into them; run again once the result was there, it refused ("TASKS_ASK or AUDIT_ASK
    # exists")
    (tmp_path / "prog.py").write_text(_program("written by this program"))
    base = tmp_path / "root"
    base.mkdir()
    _lay_out(base, missing_result="heldout3__t-1")

    def build():
        return subprocess.run([sys.executable, "-I", str(tmp_path / "prog.py")], cwd=base, capture_output=True, text=True)

    p = build()
    assert p.returncode != 0 and "every listed task has a result" in p.stderr
    left = sorted(x for x in os.listdir(base) if x.startswith(("TASKS_ASK", "AUDIT_ASK")))
    assert left == [] and not (base / "results" / "ask_tasks.json").exists()
    # a stop that left partial directories (a killed run) does not stop the next run either
    (base / "TASKS_ASK.partial").mkdir()
    (base / "TASKS_ASK.partial" / "stale.pkl").write_bytes(b"x")
    (base / "OUT_HELDOUT3" / "heldout3__t-1.json").write_text(json.dumps({"instance_id": "heldout3__t-1", "stage": "done"}))
    p = build()
    assert p.returncode == 0, p.stderr
    assert sorted(os.listdir(base / "TASKS_ASK")) == sorted([f"heldout2__t-{i}.pkl" for i in range(1, 30)]
                                                            + ["heldout3__t-0.pkl", "heldout3__t-1.pkl", "order.json"])
    assert len(os.listdir(base / "AUDIT_ASK")) == 31 and not (base / "TASKS_ASK.partial").exists()
    assert len(json.loads((base / "results" / "ask_tasks.json").read_text())) == 31
    t = _flat(_text("results/ask_protocol.md"))
    # (review 3's M1: the claim that the list was written last, so that a stop left none of the
    # three, was not so; the program and the claim were corrected, and again after the check of
    # those fixes, tasks-stop-windows: each directory is noted before its rename)
    assert ("A stop (a check that fails, an error or an interrupt) removes what the run made: the directories it "
            "renamed too, each noted before its rename") in t
    assert "So the same program run again once the cause is fixed builds them" in t
