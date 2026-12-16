"""Review of the grading consumers' pre-freeze fix: the interval of a rare event, runs stopped after
their tests finished, the rc of a candidate's real run that dyn_run.py may not record, and runs
stopped in disclosure on demand. (The command-line grader's skips are in test_f2_consumers.py.)

Each test builds the records it needs, so none of them reads an audit's results."""

import ast
import copy
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, ROOT)

import analyze_dyn as A  # noqa: E402
import heldout_report as H  # noqa: E402
from test_f2_consumers import FAIL, MISSING, PASS, REQ, _right, _run, _task, _write  # noqa: E402

# --- the interval of a rare event ---------------------------------------------------------------


def test_finding_an_event_never_narrows_the_interval_below_finding_none():
    """With every event in one task, the percentile bootstrap over tasks gave an upper bound of about
    three times the estimate: one silent error in 19,200 verdicts of 100 tasks got [0, 0.0002], none
    got the exact [0, 0.0362]. The interval now holds the exact one with each task as one trial, the
    estimate times the number of tasks as its events."""
    none = A.boot_ci([(0, 192)] * 100)
    one = A.boot_ci([(1, 192)] + [(0, 192)] * 99)
    sixteen = A.boot_ci([(16, 192)] + [(0, 192)] * 99)
    assert none[1:] == pytest.approx(A.exact_ci(0, 100)[1:])
    assert none[2] > 0.036
    assert none[2] <= one[2] <= sixteen[2]
    assert one[1:] == pytest.approx(A.exact_ci(100 / 19200, 100)[1:])
    # the validated pipeline's wrong accepts (measure 4): 12 kept environments of 6 wrong patches,
    # one accepted, got [0, 0.042], none [0, 0.265]
    assert A.boot_ci([(1, 6)] + [(0, 6)] * 11)[2] >= A.boot_ci([(0, 6)] * 12)[2] > 0.26
    # a rate near one: 1,223 of 1,224 candidates answered in 102 tasks (the audit's control), the
    # one not answered in one task, got [0.9975, 1]; its lower bound is now at most that of all
    # 1,224 answered
    est, lo, hi = A.boot_ci([(11, 12)] + [(12, 12)] * 101)
    assert lo <= A.exact_ci(102, 102)[1] < 0.97 and hi == 1.0


def test_the_interval_still_holds_the_bootstrap_where_that_is_wider():
    """One task with many units dominates the ratio: resampling tasks varies it more than taking
    each task as one trial does, and the interval keeps the bootstrap's bound."""
    per_task = [(100, 100)] + [(0, 1)] * 9
    est, lo, hi = A.boot_ci(per_task)
    exact = A.exact_ci(est * 10, 10)
    assert lo < exact[1] and hi >= exact[2]
    assert lo == 0.0  # a resample without the big task has no event


def test_the_table_shows_a_nonzero_rate_below_half_a_percent_with_a_decimal():
    """With the wider intervals, fp_both_funcs' validated wrong accepts (0.17%, up to 4%) would read
    "0% (0-4)", a rate of none."""
    import dyn_table

    assert dyn_table.ci((0.00167, 0.0, 0.0396)) == "0.2% (0.0-4.0)"
    assert dyn_table.ci((0.0, 0.0, 0.0362)) == "0% (0-4)"
    assert dyn_table.ci((0.0564, 0.0, 0.349)) == "6% (0-35)"
    assert dyn_table.ci((0.002, 0.0, 0.005)) == "0.2% (0.0-0.5)"


def _rare(n_tasks: int, k: int) -> list[dict]:
    """``n_tasks`` tasks of 4 candidates (2 right), each answered with its real verdict in the control
    and two reconstruction regimes, but for the first task's right patch c0, rejected silently in the
    first ``k`` of those two."""
    cands = {f"c{i}": i < 2 for i in range(4)}
    tasks = []
    for i in range(n_tasks):
        regs = {name: {h: _right(r) for h, r in cands.items()} for name in ("control_full", "trace_f0", "fp_both_funcs")}
        if i == 0:
            for name in ("trace_f0", "fp_both_funcs")[:k]:
                regs[name]["c0"] = _run(FAIL)
        tasks.append(_task(f"t{i:02d}", cands, regs))
    return tasks


def test_the_held_out_measures_give_an_error_no_narrower_an_interval_than_none(tmp_path):
    reps = [H.report(_write(tmp_path / f"k{k}", _rare(30, k))) for k in (0, 1, 2)]
    pooled = [r["silent_all_reconstructions"] for r in reps]
    assert [s["silent"] for s in pooled] == [0, 1, 2]
    assert pooled[0]["rate"][2] <= pooled[1]["rate"][2] <= pooled[2]["rate"][2]
    assert pooled[0]["rate"][1:] == pytest.approx(A.exact_ci(0, 30)[1:])
    f0 = [r["trace_f0"]["silent"]["rate"] for r in reps]
    assert f0[0][2] <= f0[1][2] == f0[2][2]


# --- a run stopped after its tests finished --------------------------------------------------------


def _hung(status, hits=None):
    """A run whose tests finished and whose interpreter then waited at exit for a thread a test left
    running: run_watched stops it at the timeout, with pytest's summary already printed, so its
    record holds every required test's outcome (seen on Python 3.13 and 3.9.25)."""
    return _run(status, hits, rc="timeout")


def test_a_run_stopped_after_its_tests_finished_is_graded_by_its_record():
    task = _task("hang", {"right": True, "wrong": False}, {})
    reg = {"runs": {"gold": _hung(PASS), "base": _run(FAIL), "right": _hung(PASS), "wrong": _hung(FAIL)}}
    c = A.grade(task, reg)
    # before, the right patch was a strict false reject (fn_tag_timeout) with no abstaining verdict,
    # and the hung gold run cost the environment its validation
    assert (c["strict_TP"], c["strict_TN"], c["strict_FN"], c["strict_FP"]) == (1, 1, 0, 0)
    assert (c["abst_TP"], c["abst_TN"], c["stop_P"], c["stop_N"], c["stopped_runs"]) == (1, 1, 0, 0, 0)
    assert (c["gold_pass_strict"], c["valid_strict"], c["valid_validated"]) == (1, 1, 1)
    assert (c["val_TP"], c["val_TN"]) == (1, 1)
    assert not [k for k in c if k.startswith("fn_tag_")]
    # what it logged counts as a finished run's does: a main-tier record withholds the verdict
    reg["runs"]["right"] = _hung(PASS, {"gap": 1})
    c = A.grade(task, reg)
    assert (c["abst_skip_P"], c["stop_P"], c["strict_TP"]) == (1, 0, 1)


def test_a_run_stopped_before_a_required_test_had_an_outcome_is_not_graded_on_the_others():
    """A record that holds some outcomes and lacks one says nothing of the missing test: the
    validated pipeline keeps the tests the reconstruction's gold run passes (here the fail-to-pass
    one), and a wrong patch whose run stopped before its other test had an outcome is not accepted
    on the kept one alone; a gold run stopped so validates nothing."""
    task = _task("part", {"wrong": False, "right": True}, {})
    partial = {REQ[0]: "PASSED", REQ[1]: "MISSING"}
    gold = _run({REQ[0]: "PASSED", REQ[1]: "FAILED"})  # the reconstruction fails the pass-to-pass test
    reg = {"runs": {"gold": gold, "base": _run(FAIL), "wrong": _run(partial, rc="timeout"),
                    "right": _run(partial, rc="storm")}}
    c = A.grade(task, reg)
    assert (c["valid_validated"], c["kept_tests"]) == (1, 1)
    assert (c["val_TN"], c["val_FP"], c["val_FN"]) == (1, 0, 1)
    assert (c["stop_N"], c["stop_P"], c["abst_N"], c["abst_P"]) == (1, 1, 0, 0)
    assert (c["strict_TN"], c["strict_FN"], c["fn_tag_storm"]) == (1, 1, 1)
    assert not A.passed(reg["runs"]["right"], REQ) and A.stopped(reg["runs"]["right"], REQ)
    reg["runs"]["gold"] = _run(partial, rc="timeout")
    c = A.grade(task, reg)
    assert (c["valid_validated"], c["kept_tests"], c["gold_pass_strict"], c["gold_wrong_silent"]) == (0, 0, 0, 0)
    # a finished run with a test that has no outcome (not collected, say) is graded as before
    reg["runs"]["wrong"] = _run(partial)
    assert not A.stopped(reg["runs"]["wrong"], REQ)


def test_a_candidate_whose_real_run_finished_its_tests_keeps_its_real_verdict(tmp_path):
    cands = {"hung": True, "late": False, "old": True}
    t = _task("t", cands, {name: {h: _right(r) for h, r in cands.items()} for name in ("control_full", "trace_f0")})
    for c in t["candidates"]:
        c["rc"] = "timeout"
    t["real_runs"]["late"]["status"] = dict(MISSING)  # stopped before pytest's summary
    del t["real_runs"]["old"]  # a result without the real run's statuses: the rc decides
    by = {c["hash"]: c for c in t["candidates"]}
    assert [A.real_stopped(t, by[h]) for h in ("hung", "late", "old")] == [False, True, True]
    assert [c["hash"] for c in A.with_truth(t)] == ["hung"]
    tk = H.report(_write(tmp_path / "out", [t]))["tasks"]
    assert (tk["candidates"], tk["candidates_rc_unrecorded"]) == (1, 0)
    assert tk["candidates_real_stopped"] == [["t", "late", "timeout"], ["t", "old", "timeout"]]


# --- the rc of a candidate's real run, which dyn_run.py may not record -----------------------------


def _dyn_run_candidate_keys() -> list:
    """The keys of the record dyn_run.py writes for a candidate (``res["candidates"].append({...})``)."""
    with open(os.path.join(ROOT, "scripts", "dyn_run.py")) as fh:
        tree = ast.parse(fh.read())
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "append"
                and ast.unparse(node.func.value) == "res['candidates']" and isinstance(node.args[0], ast.Dict)):
            return [k.value if isinstance(k, ast.Constant) else None for k in node.args[0].keys]
    raise AssertionError("no candidate record in dyn_run.py")


def test_the_report_reads_the_rc_dyn_run_records_and_says_when_there_is_none(tmp_path):
    """The protocol leaves out a candidate whose real run was stopped, and the report finds it by the
    rc of the candidate's record. Where dyn_run.py records none, the report says so rather than
    counting no such candidate. Fed dyn_run.py's own record, so a merge that changes it is checked
    here: once dyn_run.py records the rc, it must be under the key the report reads."""
    keys = _dyn_run_candidate_keys()
    assert "real" in keys and "hash" in keys
    assert [k for k in keys if k and "rc" in k.split("_")] in ([], ["rc"])
    t = _task("t", {"late": False}, {"trace_f0": {"late": _right(False)}})
    rec = {k: copy.deepcopy(t["candidates"][0].get(k)) for k in keys if k}
    rec.update(hash="late", real=False, nebius=False)
    if "rc" in keys:
        rec["rc"] = "timeout"
    t["candidates"] = [rec]
    t["real_runs"]["late"]["status"] = dict(MISSING)
    tk = H.report(_write(tmp_path / "out", [t]))["tasks"]
    if "rc" in keys:
        assert (tk["candidates_real_stopped"], tk["candidates_rc_unrecorded"], tk["candidates"]) == (
            [["t", "late", "timeout"]], 0, 0)
    else:
        assert (tk["candidates_real_stopped"], tk["candidates_rc_unrecorded"], tk["candidates"]) == ([], 1, 1)


# --- disclosure on demand: stopped runs ----------------------------------------------------------


def test_disclosure_on_demand_gives_a_stopped_run_no_verdict(tmp_path, monkeypatch):
    """ask_run.py read no rc: a run stopped in a reconstruction with nothing logged got a final
    verdict from its missing outcomes (a silent false reject of the right patch here), and a real
    run stopped so was taken for the real verdict. Both are now unresolved: the reconstruction's
    run without asking (nothing it logged names what to ask for), the real one left out."""
    import ask_run
    import test_fix2_artifacts as T

    class SlowEnv(T.FakeEnv):
        def run_tests(self, tree, test_files, known, timeout=300, trace_out=None, open_log=None, patchfail=None):
            r = super().run_tests(tree, test_files, known, timeout, trace_out, open_log, patchfail)
            path = os.path.join(tree, "acme", "core.py")
            core = open(path).read() if os.path.isfile(path) else ""
            recon = os.path.exists(os.path.join(tree, ".ghost_unmade"))
            # the right patch's runs time out in every reconstruction, bad2's real run times out
            if (recon and core == "X = 2\nY = 3\n") or (not recon and core == "X = 1\nY = 3\n"):
                r.update(rc="timeout", status={})
            return r

    repos = tmp_path / "repos"
    repos.mkdir()
    T.git("clone", "-q", "--bare", T.make_repo(tmp_path), str(repos / "acme__acme.git"))
    monkeypatch.setattr(ask_run, "REPOS", str(repos))
    monkeypatch.setattr(ask_run, "TaskEnv", SlowEnv)
    monkeypatch.setattr(T.FakeEnv, "seen", [])
    world = {"lines": {"acme/core.py": {1: "X = 1"}, **T.LISTED["lines"]},
             "lengths": {"acme/core.py": 1, **T.LISTED["lengths"]},
             "exists": sorted(T.LISTED["exists"] | {"acme/core.py"})}
    trajs = [dict(copy.deepcopy(world), patch=patch, patch_hash=h, target=target, model="m", n_actions=1)
             for patch, h, target in ((T.GOOD, "good", True), (T.BAD, "bad", False), (T.BAD2, "bad2", False))]
    meta = {"instance_id": "acme__acme-1", "repo": "acme/acme", "base_commit": "HEAD", "test_patch": "",
            "FAIL_TO_PASS": [T.F2P], "PASS_TO_PASS": [], "patch": T.GOLD}
    audit = {"stage": "done", "REQ_F2P": [T.F2P], "REQ_P2P": [],
             "real_base": {"secs": 0.0, "status": {T.F2P: "FAILED"}},
             "real_gold": {"secs": 0.0, "status": {T.F2P: "PASSED"}},
             "candidates": [{"hash": h, "real": h == "good"} for h in ("good", "bad", "bad2")]}
    res = {}
    ask_run._ask(meta, trajs, audit, str(tmp_path / "work"), res, 1.0)
    assert "error" not in res, res.get("error")
    # labels, as dyn_run.py lists a task's stopped real base or gold run, and each one's rc beside them
    assert (res["real_stopped"], res["real_stopped_rc"]) == (["bad2"], {"bad2": "timeout"})
    assert sorted(res["real"]) == ["bad", "base", "gold", "good"]
    for name in ("trace_f0", "stitch_all"):
        s = res["starts"][name]
        assert s["stopped"] == {"good": "timeout"}, name
        assert "good" not in s["labels"] and s["unresolved"] == ["good"], name
        assert s["round_log"][0]["stopped"] == 1 and s["round_log"][0]["patchfail"] == 0, name
        assert {lab: v["verdict"] for lab, v in s["labels"].items()} == {"base": False, "gold": True, "bad": False}
        assert s["silent"] == 0 and s["coverage"] == 0.75
    # the analysis of disclosure on demand counts them: a stopped run lowers coverage
    from analyze_ask import summarize

    a = summarize([dict(res, instance_id=meta["instance_id"])])
    assert (a["trace_f0"]["runs"], a["trace_f0"]["verdicts"], a["trace_f0"]["stopped"]) == (4, 3, 1)
    assert (a["real_stopped"], a["real_not_applied"]) == (1, 0)
