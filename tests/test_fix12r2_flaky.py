"""Regression tests for a hole the held-out run showed (PyCQA__flake8-1726, its one silent false
accept): the ground truth was one run on each side. test_errors_sorted passes in the real patched
checkout about 4 times in 100 and in the reconstruction about once in 100 (its outcome depends on
the order in which flake8's worker processes report); the run drew a fail in the real checkout and
a pass in fp_gold_files, and the analysis counted a silent error. In a replay of the task the same
test passed on the base during validation: base and gold did not differ, and dyn_run rebuilt the
environment with dependencies as of the task's date (another pytest) without a word.

A candidate's run in a regime whose verdict differs from its real one with no main-tier record is
now made again, with its real run, ``--recheck`` more times (the real runs once per candidate, for
every regime, kept in its record), and every verdict is recorded with the records of the
reconstruction's runs (``rechecks``). The analysis (analyze_dyn, the held-out report, dyn_silent,
dyn_table) excuses a disagreement only where most runs of the reconstruction gave the verdict most
real runs gave: nondeterministic ground truth where the real verdict varied too, a draw of the
reconstruction where only its own did and no run of it made again logged a main-tier record. Any
other disagreement is the silent error it is, and a candidate whose real runs did not mostly give the
graded verdict has none: it is left out of every measure. A base and gold pair that does not tell base
from gold is run twice more before the environment is rebuilt, and rebuilt only if most of the pairs
do not (``validation_reruns``). The result records the distributions of the environment the runs used
(``dists``), and the analysis leaves out the regimes built from a footprint that could not see native
reads (``footprint_atime`` False), as it leaves out degenerate ones.

Each test fails on the commit before the fix (6881cd5); those of the review of its first commit
(d6f8794: the rule that excused a disagreement where either side varied, the real draw that stayed the
ground truth, the records of the runs made again, dyn_table) fail on that commit too."""

import glob
import json
import os
import pickle
import subprocess
import sys
import tempfile
from collections import Counter

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import analyze_dyn as A  # noqa: E402
import dyn_run  # noqa: E402
import heldout_report as H  # noqa: E402
from ghostrepo.runner import EXCLUDE_NEWER, TaskEnv  # noqa: E402
from test_f2_consumers import FAIL, PASS, _run, _script, _task  # noqa: E402
from test_f2_consumers import _write as _write_out  # noqa: E402
from test_f2_supervision import BAD, F2P, GIT, GIT_ENV, GOLD, GOOD, TRACKED, _write  # noqa: E402

# what acme/core.py holds in a run of each program
CORE = {"X = 1\n": "base", "X = 2\n": "gold", "X = 2\nY = 3\n": "good", "X = 3\n": "bad"}
CUTOFF = "2021-06-29T18:54:17Z"  # the task's date: older than the default cutoff


class FlakyEnv(TaskEnv):
    """The audit's environment without a venv or pytest, as test_f2_supervision's ScriptedEnv: a run
    passes the test iff ``acme/core.py`` holds the gold patch's line, unless ``ends`` says how the
    successive runs of a program end where it runs: {(where, program): [end, ...]}, taken in turn and
    from the start again, an end True (passes), False (fails) or None (stopped by the timeout before
    the test had an outcome). ``where`` is "real" (the real checkout), "ghost" (a reconstruction) or
    "fp" (a footprint run); the program "base", "gold", "good" or "bad". ``logs`` gives a program's
    runs records ({(where, program): hits}, or a list of hits taken in turn as ends are); ``runs``
    counts the runs of each."""
    ends: dict = {}
    logs: dict = {}
    runs: Counter = Counter()

    def install(self) -> bool:
        return True

    def run_tests(self, tree, test_files, known, timeout=300, trace_out=None, open_log=None, patchfail=None):
        with open(os.path.join(tree, "acme", "core.py")) as fh:
            core = fh.read()
        where = "ghost" if os.path.exists(os.path.join(tree, ".ghost_unmade")) else "real"
        if trace_out:  # a footprint run: what it opened under the root, and the tracer's dump at exit
            where = "fp"
            with open(open_log + ".1", "w") as fh:
                fh.write("acme/__init__.py\nacme/core.py\n")
            with open(trace_out + ".1", "w") as fh:
                json.dump({"acme/core.py": [1], "acme/__init__.py": []}, fh)
        key = (where, CORE[core])
        n = self.runs[key]
        self.runs[key] += 1
        turns = self.ends.get(key) or ["X = 2" in core]
        end = turns[n % len(turns)]
        hits = self.logs.get(key, {})
        hits = hits[n % len(hits)] if isinstance(hits, list) else hits
        status = {} if end is None else {t: "PASSED" if end else "FAILED" for t in known}
        return {"rc": "timeout" if end is None else 0 if end else 1, "secs": 0.0, "status": status, "tail": "",
                "hits": dict(hits), "hit_examples": [], "hit_lines": [], "missing_names": []}


@pytest.fixture
def flaky(tmp_path, monkeypatch):
    """dyn_run._run on a task of one fail-to-pass test with a right candidate ("good") and a wrong one
    ("bad"), in FlakyEnv: ``flaky(ends, logs, recheck=K, **meta)`` gives the task's result (recheck
    left out: dyn_run's default)."""
    repo, repos = tmp_path / "repo", tmp_path / "repos"
    _write(repo, TRACKED)
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "base"]):
        subprocess.run(GIT + ["-C", str(repo)] + args, env=GIT_ENV, check=True, capture_output=True)
    repos.mkdir()
    subprocess.run(GIT + ["clone", "-q", "--bare", str(repo), str(repos / "acme__acme.git")], env=GIT_ENV,
                   check=True, capture_output=True)
    monkeypatch.setattr(dyn_run, "REPOS", str(repos))
    monkeypatch.setattr(dyn_run, "TaskEnv", FlakyEnv)
    monkeypatch.setattr(dyn_run, "importable_tops", lambda py: {})
    world = {"lines": {"acme/core.py": {1: "X = 1"}}, "lengths": {"acme/core.py": 1}, "exists": ["acme/core.py"]}
    trajs = [dict(world, patch=patch, patch_hash=h, target=target, model="m", n_actions=1)
             for patch, h, target in ((GOOD, "good", True), (BAD, "bad", False))]

    def run(ends, logs=None, recheck=None, **meta):
        monkeypatch.setattr(FlakyEnv, "ends", ends)
        monkeypatch.setattr(FlakyEnv, "logs", logs or {})
        monkeypatch.setattr(FlakyEnv, "runs", Counter())
        task = dict({"instance_id": "acme__acme-1", "repo": "acme/acme", "base_commit": "HEAD", "test_patch": "",
                     "FAIL_TO_PASS": [F2P], "PASS_TO_PASS": [], "patch": GOLD}, **meta)
        res = {"instance_id": task["instance_id"], "repo": task["repo"], "stage": "start"}  # as run_task starts it
        more = () if recheck is None else (recheck,)
        dyn_run._run(task, trajs, tempfile.mkdtemp(prefix="work", dir=tmp_path), res, 1.0, str(tmp_path), *more)
        return res

    return run


def _graded(res: dict) -> dict:
    """Per regime of a result, the analysis's counts (analyze_dyn.grade, as analyze_dyn.main calls it)."""
    return {name: A.grade(res, dict(reg, _complete=True) if name == "control_full" else reg, name)
            for name, reg in res["regimes"].items()}


# --- (a) a quiet disagreement is made again -------------------------------------------------------

def _cand(res: dict, h: str) -> dict:
    return next(c for c in res["candidates"] if c["hash"] == h)


def test_a_disagreement_the_reconstruction_mostly_gives_the_real_verdict_on_is_a_draw_not_a_silent_error(
        flaky, tmp_path):
    """flake8's test_errors_sorted: the real run of the candidate failed, its run in the reconstruction
    passed with nothing logged, and the analysis counted a silent error from what was a draw. Made
    again, the real runs hold and the reconstruction's mostly fail: its graded run was a draw."""
    res = flaky({("ghost", "bad"): [True, False, False, False]})
    assert res["stage"] == "done" and res["recheck"] == 3
    names = set(res["regimes"])
    assert len(names) > 5 and set(res["rechecks"]) == names, res["rechecks"]  # a quiet disagreement in each
    for name in names:
        # every verdict, the graded run's first, and the records of each run of the reconstruction
        assert res["rechecks"][name] == {"bad": {"real": [False] * 4, "ghost": [True, False, False, False],
                                                 "ghost_hits": [{}] * 4}}
        assert A.excused(res, name) == {"bad": "draw"}
    assert _cand(res, "bad")["real_again"] == [False] * 3 and "real_again" not in _cand(res, "good")
    for name, c in _graded(res).items():
        # still a verdict (coverage is unchanged), but no silent error: counted apart
        assert (c["abst_N"], c["abst_FP"], c["abst_draw_FP"], c["abst_nondet_FP"]) == (1, 0, 1, 0), name
        assert (c["test_flips_silent"], c["test_flips_draw"]) == (0, 1), name
    # the real runs are made again once, for every regime; the reconstruction's in each regime
    assert FlakyEnv.runs["real", "bad"] == 1 + 3
    assert FlakyEnv.runs["ghost", "bad"] == (1 + 3) * len(names)
    assert FlakyEnv.runs["real", "good"] == 1 and FlakyEnv.runs["ghost", "good"] == len(names)  # agreed

    # and the analysis of dyn_run's own result says so
    out = tmp_path / "out"
    out.mkdir()
    (out / "acme__acme-1.json").write_text(json.dumps(res))
    _script("analyze_dyn.py", str(out), str(tmp_path / "s.json"))
    regs = json.loads((tmp_path / "s.json").read_text())["regimes"]
    assert set(regs) == names
    assert {(r["n_silent_FA"], r["n_reconstruction_draw_FA"], r["n_nondeterministic_FA"], r["n_answered"])
            for r in regs.values()} == {(0, 1, 0, 2)}
    p = _script("dyn_silent.py", str(out))
    assert "reconstruction regimes: {'graded': %d, 'abstain': 0, 'stopped': 0, 'silentFR': 0, 'silentFA': 0}" % (
        2 * (len(names) - 1)) in p.stdout, p.stdout
    assert f"not silent errors): reconstruction regimes {len(names) - 1}, control_full 1" in p.stdout, p.stdout


def test_a_disagreement_whose_real_verdict_varied_too_is_nondeterministic_ground_truth(flaky):
    """The real runs mostly fail the candidate, as its graded real run did, and pass it once; the
    reconstruction's mostly fail it too: the graded pair disagreed by chance on both sides."""
    res = flaky({("real", "bad"): [False, False, True], ("ghost", "bad"): [True, False, False, False]})
    assert _cand(res, "bad")["real_again"] == [False, True, False]
    for name, c in _graded(res).items():
        assert res["rechecks"][name]["bad"]["real"] == [False, False, True, False]
        assert A.excused(res, name) == {"bad": "nondet"}
        assert (c["abst_N"], c["abst_FP"], c["abst_nondet_FP"], c["abst_draw_FP"]) == (1, 0, 1, 0), name
        assert (c["test_flips_silent"], c["test_flips_nondet"]) == (0, 1), name


@pytest.mark.parametrize("ghost", [[True, False], [True, True, True, False]])
def test_a_disagreement_the_reconstruction_does_not_mostly_settle_on_the_real_verdict_on_stays_a_silent_error(
        flaky, ghost):
    """The real runs held; the reconstruction passed the wrong patch in half its runs, or in most of
    them: its verdict is not the real one by chance. (Excusing every disagreement where a side varied
    left both out of the silent errors.)"""
    res = flaky({("ghost", "bad"): ghost})
    assert FlakyEnv.runs["real", "bad"] == 1 + 3
    for name, c in _graded(res).items():
        assert (c["abst_FP"], c["abst_nondet_FP"], c["test_flips_silent"]) == (1, 0, 1), name
        assert res["rechecks"][name]["bad"]["real"] == [False] * 4
        assert res["rechecks"][name]["bad"]["ghost"] == (ghost * 4)[:4]
        assert A.excused(res, name) == {} and c["abst_draw_FP"] == 0


def test_a_disagreement_that_holds_when_made_again_stays_a_silent_error(flaky):
    res = flaky({("ghost", "bad"): [True]})
    assert FlakyEnv.runs["real", "bad"] == 1 + 3
    for name, c in _graded(res).items():
        assert res["rechecks"][name]["bad"]["real"] == [False] * 4
        assert res["rechecks"][name]["bad"]["ghost"] == [True] * 4
        assert (c["abst_FP"], c["abst_nondet_FP"], c["abst_draw_FP"], c["test_flips_silent"]) == (1, 0, 0, 1), name


def test_a_reconstruction_that_fails_a_right_patch_in_most_runs_gives_silent_errors(flaky):
    """The real runs pass the right candidate every time; the reconstruction fails it in two runs of
    three, with nothing logged."""
    res = flaky({("ghost", "good"): [False, False, True]})
    assert res["rechecks"]
    for name, c in _graded(res).items():
        again = res["rechecks"].get(name, {}).get("good")
        if again is None:  # the run drew the pass: no disagreement
            assert (c["abst_TP"], c["abst_FN"]) == (1, 0), name
            continue
        assert (c["abst_FN"], c["abst_nondet_FN"]) == (1, 0), (name, again)
        assert again["real"] == [True] * 4 and again["ghost"].count(False) == 3, again
        assert A.excused(res, name) == {} and c["abst_draw_FN"] == 0


def test_a_reconstruction_that_stably_gives_the_real_repository_s_rarer_verdict_gives_silent_errors(flaky):
    """The real runs pass the right candidate three times in four, its graded run among them; the
    reconstruction fails it every time. Its verdict is the one the real repository gives least often:
    no draw, though the real verdict varied."""
    res = flaky({("real", "good"): [True, False, True, True], ("ghost", "good"): [False]})
    for name, c in _graded(res).items():
        assert (c["abst_FN"], c["abst_nondet_FN"]) == (1, 0), name
        assert res["rechecks"][name]["good"] == {"real": [True, False, True, True], "ghost": [False] * 4,
                                                 "ghost_hits": [{}] * 4}
        assert A.excused(res, name) == {}
    assert _cand(res, "good")["real_again"] == [False, True, True] and not A.real_unsettled(res, _cand(res, "good"))


def test_a_rerun_of_the_reconstruction_that_logged_a_main_tier_record_keeps_it_and_no_draw_is_excused(flaky):
    """The reconstruction's graded run passes the wrong candidate with nothing logged; made again, one
    run reaches a gap and two fail, while the real runs all fail it. The rerun's record is kept, and
    the disagreement stays a silent error: the reconstruction's runs reach what it does not know, so
    its varying verdict need not be the test's."""
    res = flaky({("ghost", "bad"): [True, True, False, False]}, {("ghost", "bad"): [{}, {"gap": 1}, {}, {}]})
    for name, c in _graded(res).items():
        assert (c["abst_FP"], c["abst_nondet_FP"]) == (1, 0), name
        assert res["rechecks"][name]["bad"] == {"real": [False] * 4, "ghost": [True, None, False, False],
                                                "ghost_hits": [{}, {"gap": 1}, {}, {}]}
        assert A.excused(res, name) == {} and c["abst_draw_FP"] == 0
    # where the real verdict varied too, the record changes nothing: the real repository gives the
    # wrong verdict as well
    res = flaky({("real", "bad"): [False, False, True], ("ghost", "bad"): [True, True, False, False]},
                {("ghost", "bad"): [{}, {"gap": 1}, {}, {}]})
    assert {n: A.excused(res, n) for n in res["regimes"]} == {n: {"bad": "nondet"} for n in res["regimes"]}


@pytest.mark.parametrize("real", [[False, True], [False, True, True, True]])
def test_a_candidate_whose_real_runs_did_not_mostly_give_its_graded_verdict_is_left_out_of_every_measure(
        flaky, tmp_path, real):
    """Made again, the real runs pass the wrong candidate as often as they fail it, or more often: the
    graded real fail was a draw. In every regime and under every grader the candidate is left out, in
    those that agreed with the draw (the reconstruction fails it after its first run) as in the one
    that did not, and counted. (Its draw stayed the ground truth everywhere: the regimes that agreed
    with it were right verdicts.)"""
    res = flaky({("real", "bad"): real, ("ghost", "bad"): [True] + [False] * 200})
    assert len(res["rechecks"]) == 1  # the first regime's run disagreed; every later one agreed
    for name, c in _graded(res).items():
        assert (c["strict_N"], c["abst_N"], c["abst_TN"], c["abst_FP"], c["abst_nondet_FP"]) == (0, 0, 0, 0, 0), name
        assert (c["strict_P"], c["abst_TP"], c["tests_compared"]) == (1, 1, 3), name  # good, gold and base
    bad = _cand(res, "bad")
    assert bad["real"] is False and bad["real_again"] == (real * 2)[1:4]
    assert A.real_unsettled(res, bad) and A.with_truth(res) == [_cand(res, "good")]
    out = tmp_path / "out"
    out.mkdir()
    (out / "acme__acme-1.json").write_text(json.dumps(res))
    _script("analyze_dyn.py", str(out), str(tmp_path / "s.json"))
    s = json.loads((tmp_path / "s.json").read_text())
    assert (s["n_candidates"], s["n_candidates_real_unsettled"], s["n_candidates_real_stopped"]) == (1, 1, 0)
    assert {r["n_answered"] for r in s["regimes"].values()} == {1}
    lines = _script("dyn_silent.py", str(out)).stdout.splitlines()
    assert f"REAL UNSETTLED acme__acme-1 bad real= {[False] + bad['real_again']}" in lines, lines
    assert ("left out (real runs made again did not mostly give the verdict of the one graded, no real verdict): "
            "1 candidates") in lines, lines
    rep = H.report(str(out))
    assert rep["tasks"]["candidates"] == 1
    assert rep["tasks"]["candidates_real_unsettled"] == [["acme__acme-1", "bad", [False] + bad["real_again"]]]


@pytest.mark.parametrize("why", ["a main-tier record", "stopped", "agrees"])
def test_a_run_that_gives_no_verdict_or_the_real_one_is_not_made_again(flaky, why):
    """Only a quiet disagreement can be a silent error: a run that logged a main-tier record or was
    stopped before the test had an outcome gives the abstaining grader no verdict to be wrong."""
    ends = {("ghost", "bad"): [None if why == "stopped" else why != "agrees"]}
    logs = {("ghost", "bad"): {"gap": 1}} if why == "a main-tier record" else {}
    res = flaky(ends, logs)
    assert res["stage"] == "done" and res["recheck"] == 3 and res["rechecks"] == {}
    assert FlakyEnv.runs["real", "bad"] == 1 and FlakyEnv.runs["ghost", "bad"] == len(res["regimes"])


def test_recheck_0_makes_nothing_again_and_the_disagreement_is_a_silent_error(flaky):
    res = flaky({("real", "bad"): [False, True], ("ghost", "bad"): [True]}, recheck=0)
    assert res["recheck"] == 0 and res["rechecks"] == {}
    assert FlakyEnv.runs["real", "bad"] == 1 and FlakyEnv.runs["ghost", "bad"] == len(res["regimes"])
    assert {c["abst_FP"] for c in _graded(res).values()} == {1}


def test_dyn_run_takes_recheck_from_its_command_line_to_every_task(tmp_path, monkeypatch):
    tasks = tmp_path / "tasks"
    tasks.mkdir()
    (tasks / "order.json").write_text(json.dumps(["acme__acme-1"]))
    jobs: list = []
    monkeypatch.setattr(dyn_run, "task_python", lambda: sys.executable)
    monkeypatch.setattr(dyn_run, "supervise", lambda js, workers: jobs.extend(js))
    for args, k in (([], 3), (["--recheck", "0"], 0), (["--recheck", "5"], 5)):
        jobs.clear()
        monkeypatch.setattr(sys, "argv", ["dyn_run.py", str(tasks), str(tmp_path / "out")] + args)
        dyn_run.main()
        assert [j[3] for j in jobs] == [k]
    monkeypatch.setattr(sys, "argv", ["dyn_run.py", str(tasks), str(tmp_path / "out"), "--recheck", "-1"])
    with pytest.raises(SystemExit):
        dyn_run.main()

    # a task process passes it to _run; a job without it (as tests and older callers make) gets the default
    with open(tasks / "acme__acme-1.pkl", "wb") as fh:
        pickle.dump({"meta": {"instance_id": "acme__acme-1", "repo": "acme/acme"}, "trajs": []}, fh)
    seen = []

    def attempt(iid, out_path, res, body):
        body(str(tmp_path / "work"))
        res["secs"] = 0

    monkeypatch.setattr(dyn_run, "attempt", attempt)
    monkeypatch.setattr(dyn_run, "_run", lambda meta, trajs, work, res, scale, out_dir, recheck: seen.append(recheck))
    for job in ((str(tasks / "acme__acme-1.pkl"), str(tmp_path / "out"), 1.0, 0),
                (str(tasks / "acme__acme-1.pkl"), str(tmp_path / "out"), 1.0)):
        dyn_run.run_task(job)
    assert seen == [0, 3]


# --- (b) validation is not reset by one draw -------------------------------------------------------

@pytest.mark.parametrize("program, ends", [("base", [True, False, False]), ("gold", [False, True, True])])
def test_a_base_that_passes_or_a_gold_that_fails_once_does_not_rebuild_the_environment(flaky, program, ends):
    """flake8's replay: the base passed the fail-to-pass test once, and dyn_run rebuilt the environment
    with dependencies as of the task's date (pytest 7.2 for 8.3) without a word."""
    res = flaky({("real", program): ends}, created_at=CUTOFF)
    assert res["stage"] == "done" and res["valid"] is True
    assert "first_resolution" not in res and "exclude_newer" not in res
    base = [{F2P: "PASSED"}, {F2P: "FAILED"}, {F2P: "FAILED"}] if program == "base" else [{F2P: "FAILED"}] * 3
    gold = [{F2P: "FAILED"}, {F2P: "PASSED"}, {F2P: "PASSED"}] if program == "gold" else [{F2P: "PASSED"}] * 3
    assert res["validation_reruns"] == [{
        "exclude_newer": EXCLUDE_NEWER, "kept": 1, "discriminates": [False, True, True],
        "rc": [[int(b[F2P] != "PASSED"), int(g[F2P] != "PASSED")] for b, g in zip(base, gold)],
        "base": base, "gold": gold}]
    # the pair kept is one that tells base from gold
    assert res["real_base"]["status"] == {F2P: "FAILED"} and res["real_gold"]["status"] == {F2P: "PASSED"}
    assert FlakyEnv.runs["real", "base"] == FlakyEnv.runs["real", "gold"] == 3


def test_a_base_that_passes_in_most_runs_still_rebuilds_the_environment(flaky, monkeypatch):
    """A pair that does not tell base from gold in most of three runs is what it was before: the
    environment is rebuilt with dependencies as of the task's date, and both resolutions' distributions
    are recorded."""
    monkeypatch.setattr(FlakyEnv, "dists", lambda self: ["pytest==7.2.0"] if self.exclude_newer == CUTOFF
                        else ["pytest==8.3.3"])
    res = flaky({("real", "base"): [True, True, False]}, created_at=CUTOFF)
    assert res["exclude_newer"] == CUTOFF and res["first_resolution"]["exclude_newer"] == EXCLUDE_NEWER
    assert res["first_resolution"]["dists"] == ["pytest==8.3.3"] and res["dists"] == ["pytest==7.2.0"]
    assert [(v["exclude_newer"], v["kept"], v["discriminates"]) for v in res["validation_reruns"]] == [
        (EXCLUDE_NEWER, 0, [False, False, True]), (CUTOFF, 0, [False, False, True])]
    assert res["valid"] is False


# --- (c) the environment's distributions ---------------------------------------------------------

def test_the_result_records_the_distributions_of_the_environment_its_runs_used(flaky, monkeypatch):
    monkeypatch.setattr(FlakyEnv, "dists", lambda self: ["flake8==6.0.0", "pytest==8.3.3"])
    res = flaky({}, created_at=CUTOFF)
    assert res["dists"] == ["flake8==6.0.0", "pytest==8.3.3"]
    # (a pair that tells base from gold is not run again)
    assert res["valid"] is True and "validation_reruns" not in res and "first_resolution" not in res
    assert FlakyEnv.runs["real", "base"] == FlakyEnv.runs["real", "gold"] == 1


def test_task_env_dists_lists_the_environment_s_distributions_as_pip_names_them(tmp_path):
    env = TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD")
    assert env.dists() == []  # no environment
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", env.venv], check=True, capture_output=True)
    site = glob.glob(os.path.join(env.venv, "lib", "python*", "site-packages"))[0]
    for name, version in (("zope.interface", "5.4.0"), ("Foo_Bar", "1.2")):
        d = os.path.join(site, f"{name}-{version}.dist-info")
        os.makedirs(d)
        with open(os.path.join(d, "METADATA"), "w") as fh:
            fh.write(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n")
    assert env.dists() == ["foo-bar==1.2", "zope-interface==5.4.0"]


def test_a_malformed_distribution_does_not_empty_the_list(tmp_path):
    """A dist-info without a version, or without a name or metadata (as a failed install can leave),
    made the probe fail, and dists() gave [] for the whole environment: compare_runs then compared
    nothing, without a word."""
    env = TaskEnv(str(tmp_path / "work"), "unused.git", "HEAD")
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", env.venv], check=True, capture_output=True)
    site = glob.glob(os.path.join(env.venv, "lib", "python*", "site-packages"))[0]
    for name, meta in (("good-2.0", "Metadata-Version: 2.1\nName: good\nVersion: 2.0\n"),
                       ("nover-1.0", "Name: nover\n"), ("noname-1.0", "Version: 1.0\n"), ("nometa-1.0", None)):
        d = os.path.join(site, name + ".dist-info")
        os.makedirs(d)
        if meta is not None:
            with open(os.path.join(d, "METADATA"), "w") as fh:
                fh.write(meta)
    assert env.dists() == ["good==2.0", "nover==?"]


def test_compare_runs_warns_when_a_task_s_two_environments_hold_other_distributions(tmp_path):
    """A replay that resolved other dependencies (flake8's: pytest 7.2 for 8.3) ran in another
    environment; compared with the run it replays, it says so."""
    t = _task("t1", {"x": True}, {"trace_f0": {"x": _run(PASS)}})
    a = _write_out(tmp_path / "a", [dict(t, dists=["flake8==6.0.0", "pytest==8.3.3"])])
    b = _write_out(tmp_path / "b", [dict(t, dists=["flake8==6.0.0", "pytest==7.2.0"])])
    p = _script("compare_runs.py", a, b)
    assert ("WARNING: 1 of the compared tasks ran in environments that hold other distributions (what only a "
            "or b held): {'t1': ['a pytest==8.3.3', 'b pytest==7.2.0']}") in p.stderr, p.stderr
    for i, same in enumerate(([], ["flake8==6.0.0", "pytest==8.3.3"])):  # none listed, or the same
        c = _write_out(tmp_path / f"c{i}", [dict(t, dists=same)])
        err = _script("compare_runs.py", a, c).stderr
        assert "hold other distributions" not in err, err
        # (an environment whose distributions could not be listed: whether the two differ is unknown)
        assert ("could not be listed" in err) == (same == []), err
    c = _write_out(tmp_path / "c2", [t])  # written before dyn_run recorded them: not compared
    assert "distributions" not in _script("compare_runs.py", a, c).stderr


# --- the analysis of results with rechecks, and of footprints blind to native reads ---------------

def _rechecked(**kw) -> dict:
    """A task as a dyn_run with --recheck 3 writes it. Every candidate but "right" fails in the real
    checkout and passes in fp_gold_files with nothing logged, and each was made again there: the real
    runs of "drawn" held and its reconstruction's mostly failed (a draw of the reconstruction); those of
    "flaky" mostly failed on both sides, but a real one passed (nondeterministic ground truth); "held"
    kept both verdicts; "gapped" held in the real checkout and its reconstruction's runs mostly failed,
    but one reached a gap; the real runs of "unsure" mostly passed (its real verdict is unsettled: the
    control, which fails it, agreed with a draw). "right" agrees everywhere."""
    wrong = ("drawn", "flaky", "held", "gapped", "unsure")
    held, gap = [False] * 4, [{}, {"gap": 1}, {}, {}]
    again = {"drawn": (held, [True, False, False, False], [{}] * 4),
             "flaky": ([False, False, True, False], [True, False, False, False], [{}] * 4),
             "held": (held, [True] * 4, [{}] * 4), "gapped": (held, [True, None, False, False], gap),
             "unsure": ([False, True, True, True], [True] * 4, [{}] * 4)}
    t = _task("t1", dict({h: False for h in wrong}, right=True),
              {"control_full": dict({h: _run(FAIL) for h in wrong}, right=_run(PASS)),
               "fp_gold_files": {h: _run(PASS) for h in wrong + ("right",)}},
              recheck=3, rechecks={"fp_gold_files": {h: {"real": real, "ghost": ghost, "ghost_hits": hits}
                                                     for h, (real, ghost, hits) in again.items()}}, **kw)
    for c in t["candidates"]:
        if c["hash"] in again:
            c["real_again"] = again[c["hash"]][0][1:]
    return t


def test_the_analysis_counts_draws_apart_from_the_silent_errors_and_leaves_out_unsettled_ground_truth(tmp_path):
    out = _write_out(tmp_path / "out", [_rechecked()])
    _script("analyze_dyn.py", out, str(tmp_path / "s.json"))
    res = json.loads((tmp_path / "s.json").read_text())
    assert (res["n_candidates"], res["n_candidates_real_unsettled"], res["n_candidates_real_pass"]) == (5, 1, 1)
    r = res["regimes"]
    g = r["fp_gold_files"]
    assert (g["n_silent_FA"], g["n_reconstruction_draw_FA"], g["n_nondeterministic_FA"]) == (2, 1, 1)
    assert (g["n_silent_FR"], g["n_reconstruction_draw_FR"], g["n_nondeterministic_FR"]) == (0, 0, 0)
    assert g["n_answered"] == 5 and g["silent_rate"][0] == pytest.approx(2 / 5)  # a draw is still a verdict
    assert (g["n_silent_any"], g["n_reconstruction_draw_any"], g["n_nondeterministic_any"]) == (2, 1, 1)
    assert (g["n_test_flips_silent"], g["n_test_flips_draw"], g["n_test_flips_nondet"]) == (2, 1, 1)
    assert (r["control_full"]["n_answered"], r["control_full"]["n_silent_FA"]) == (5, 0)  # "unsure": left out

    rep = H.report(out)
    s = rep["silent_all_reconstructions"]
    assert (s["silent"], s["verdicts"], s["reconstruction_draw"], s["nondeterministic"]) == (2, 5, 1, 1)
    assert s["tasks_with_reconstruction_draw"] == s["tasks_with_nondeterministic"] == s["tasks_with_silent"] == ["t1"]
    assert rep["tasks"]["candidates_real_unsettled"] == [["t1", "unsure", [False, True, True, True]]]
    p = _script("heldout_report.py", out)
    assert "1. silent errors, all reconstruction regimes: 2/5 verdicts (FR 0, FA 2)" in p.stdout, p.stdout
    assert "not counted: 1 wrong verdicts of a reconstruction whose runs, made again, mostly gave the real" in p.stdout
    assert "not counted: 1 wrong verdicts whose real verdict varied" in p.stdout, p.stdout
    assert "1 more left out, their real runs made again did not mostly give the verdict" in p.stdout, p.stdout

    lines = _script("dyn_silent.py", out).stdout.splitlines()
    assert [x.split(" hits=")[0] for x in lines if " fp_gold_files " in x] == [
        "draw silentFA t1 fp_gold_files drawn", "nondeterministic silentFA t1 fp_gold_files flaky",
        "silentFA t1 fp_gold_files held", "silentFA t1 fp_gold_files gapped"]
    gapped = next(x for x in lines if " gapped " in x)  # with the record of the run made again
    assert "'ghost': [True, None, False, False], 'ghost_hits': [{}, {'gap': 1}, {}, {}]" in gapped, gapped
    assert "REAL UNSETTLED t1 unsure real= [False, True, True, True]" in lines, lines
    assert ("reconstruction regimes: {'graded': 5, 'abstain': 0, 'stopped': 0, 'silentFR': 0, 'silentFA': 2}"
            in lines)
    for what in ("draws of the reconstruction", "nondeterministic ground truth"):
        assert any(x.startswith(what) and x.endswith("reconstruction regimes 1, control_full 0") for x in lines), lines

    # the README table shows them beside the silent errors, and the candidates left out
    table = _script("dyn_table.py", str(tmp_path / "s.json")).stdout
    assert "| **2** (+1 draws of the reconstruction, +1 nondeterministic) / 5 |" in table, table
    assert "| **0** / 5 |" in table, table  # control_full
    assert "5 candidate patches (1 pass in the real repository; 1 more left out, their real verdict" in table, table

    # results written before dyn_run made disagreements again have no rechecks: every quiet
    # disagreement is a silent error, and the reports print nothing new
    t = _rechecked()
    del t["recheck"], t["rechecks"]
    for c in t["candidates"]:
        c.pop("real_again", None)
    out = _write_out(tmp_path / "before", [t])
    _script("analyze_dyn.py", out, str(tmp_path / "s.json"))
    res = json.loads((tmp_path / "s.json").read_text())
    g = res["regimes"]["fp_gold_files"]
    assert (g["n_silent_FA"], g["n_answered"]) == (5, 6) and "n_nondeterministic_FA" not in g
    assert "n_reconstruction_draw_FA" not in g and "n_candidates_real_unsettled" not in res
    for script in ("heldout_report.py", "dyn_silent.py"):
        stdout = _script(script, out).stdout
        assert "nondeterministic" not in stdout and "draws of the reconstruction" not in stdout
        assert "unsettled" not in stdout.lower() and "made again" not in stdout
    table = _script("dyn_table.py", str(tmp_path / "s.json")).stdout
    assert "| **5** / 6 |" in table and "(+" not in table and "left out" not in table, table


def test_the_analysis_leaves_out_the_regimes_built_from_a_footprint_blind_to_native_reads(tmp_path):
    """dyn_run records whether a footprint saw what C code or another program read (footprint_atime):
    one that could not may lack the files the tests read that way, and a run of a reconstruction built
    from it misses them with nothing logged."""
    assert A.left_out("fp_base_funcs", {"footprint_atime": {"base": False, "gold": True}}) == "atime"
    assert A.left_out("fp_gold_files", {"footprint_atime": {"base": False, "gold": None}}) == ""
    assert A.left_out("trace_f0", {"footprint_atime": {"base": False, "gold": False}}) == ""
    wrong = {"x": _run(PASS)}  # a wrong patch the reconstruction passes, nothing logged
    t = _task("t1", {"x": False}, {"fp_gold_files": wrong, "fp_both_funcs": wrong, "fp_base_files": wrong},
              footprint_atime={"base": True, "gold": False})
    out = _write_out(tmp_path / "out", [t])
    _script("analyze_dyn.py", out, str(tmp_path / "s.json"))
    s = json.loads((tmp_path / "s.json").read_text())
    assert s["excluded_atime_footprint"] == {"fp_both_funcs": 1, "fp_gold_files": 1}
    assert set(s["regimes"]) == {"fp_base_files"} and s["regimes"]["fp_base_files"]["n_silent_FA"] == 1

    rep = H.report(out)
    assert rep["tasks"]["excluded_atime_footprint"] == {"fp_both_funcs": 1, "fp_gold_files": 1}
    assert rep["excluded_atime"] == [["t1", "fp_both_funcs"], ["t1", "fp_gold_files"]]
    assert rep["fp_both_funcs"]["n_tasks"] == 0 and rep["fp_both_funcs"]["n_excluded_atime_footprint"] == 1
    assert rep["silent_all_reconstructions"]["silent"] == 1  # fp_base_files' only
    p = _script("heldout_report.py", out)
    assert "fp_both_funcs: 0/0 " in p.stdout and "(1 more left out: a footprint that could not see native reads)" \
        in p.stdout, p.stdout
    p = _script("dyn_silent.py", out)
    assert ("left out (a footprint that could not see native reads): 2 task-regimes, 2 candidate runs, 2 silent "
            "errors among them") in p.stdout, p.stdout
    assert "reconstruction regimes: {'graded': 1, 'abstain': 0, 'stopped': 0, 'silentFR': 0, 'silentFA': 1}" \
        in p.stdout, p.stdout

    # the README table shows the tasks left out beside the tasks graded, in a regime that has both
    seen = dict(t, instance_id="t2", footprint_atime={"base": True, "gold": True})
    out = _write_out(tmp_path / "two", [t, seen])
    _script("analyze_dyn.py", out, str(tmp_path / "s.json"))
    table = _script("dyn_table.py", str(tmp_path / "s.json")).stdout
    assert "| `fp_gold_files` | 1 (+1 left out: footprint blind to native reads) |" in table, table
    assert "| `fp_base_files` | 2 |" in table, table
