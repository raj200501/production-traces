"""Pre-freeze review of the grading consumers: what the held-out report, the audit's analysis, the
list of silent errors and the command-line grader make of a run's records.

Each test builds the records it needs (a dyn_run.py output directory, a toy repository), so none of
them reads an audit's results."""

import json
import math
import os
import re
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, ROOT)

import analyze_dyn as A  # noqa: E402
import heldout_report as H  # noqa: E402
from ghostrepo.runner import SIGNAL_MAIN  # noqa: E402

REQ = ["tests/test_a.py::test_f2p", "tests/test_a.py::test_p2p"]
PASS = {t: "PASSED" for t in REQ}
FAIL = {REQ[0]: "FAILED", REQ[1]: "PASSED"}


def _run(status, hits=None, rc=0):
    """A run as dyn_run.py records it in a regime."""
    hits = dict(hits or {})
    return {"status": dict(status), "verdict": all(status.get(t) == "PASSED" for t in REQ),
            "applied": not hits.get("patchfail"), "secs": 1.0, "rc": rc, "tags": [], "hits": hits,
            "hit_examples": [], "missing": []}


def _task(iid, cands, regimes, **kw):
    """A finished task as dyn_run.py writes it. ``cands``: {hash: passes in the real checkout};
    ``regimes``: {name: {label: run}}, where the gold and base runs default to the real ones."""
    t = {"instance_id": iid, "repo": "o/" + iid, "stage": "done", "python": "3.9.25", "valid": True,
         "install_ok": True, "REQ_F2P": REQ[:1], "REQ_P2P": REQ[1:], "discriminative": REQ[:1],
         "real_gold": {"status": PASS}, "real_base": {"status": FAIL},
         "candidates": [{"hash": h, "real": r, "nebius": r} for h, r in cands.items()],
         "real_runs": {h: {"status": PASS if r else FAIL} for h, r in cands.items()},
         "not_applied": [], "footprint_degenerate": [], "sources": {}, "regimes": {}}
    for name, runs in regimes.items():
        rr = {"gold": _run(PASS), "base": _run(FAIL)}
        rr.update(runs)
        t["regimes"][name] = {"disclosure": {"frac_bytes": 0.1, "frac_py_bytes": 0.1, "files": 1, "bytes": 1},
                              "build": {}, "runs": rr}
    t.update(kw)
    return t


def _write(out, tasks) -> str:
    out.mkdir()
    for t in tasks:
        (out / (t["instance_id"] + ".json")).write_text(json.dumps(t))
    return str(out)


def _script(name, *args):
    p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", name), *args], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return p


def _right(real):
    """The run of a reconstruction that gives the real verdict and logs nothing."""
    return _run(PASS if real else FAIL)


# --- intervals: verdicts cluster within a task ------------------------------------------------

def test_the_silent_error_rates_carry_task_clustered_intervals(tmp_path):
    # four tasks, 50 candidates each, every one answered in two reconstruction regimes: no silent
    # error in 400 verdicts, but the verdicts of a task are not independent trials
    cands = {f"c{i}": i % 2 == 0 for i in range(50)}
    regs = {name: {h: _right(r) for h, r in cands.items()} for name in ("control_full", "trace_f0", "fp_both_funcs")}
    r = H.report(_write(tmp_path / "none", [_task(f"t{i}", cands, regs) for i in range(4)]))
    s = r["silent_all_reconstructions"]
    assert (s["silent"], s["verdicts"]) == (0, 400)
    # none in four tasks, each one trial (the README's rule), not none in 400 independent verdicts
    assert s["rate"] == pytest.approx(A.exact_ci(0, 4))
    assert r["fp_both_funcs"]["silent"]["rate"] == pytest.approx(A.exact_ci(0, 4))

    # silent errors in one task of three; the pooled rate resamples each task with all its regimes
    tasks = []
    for i in range(3):
        rr = {name: {h: _right(real) for h, real in cands.items()} for name in ("trace_f0", "fp_both_funcs")}
        if i == 0:
            for h in list(cands)[:10:2]:  # five correct patches rejected silently, in both regimes
                rr["trace_f0"][h] = rr["fp_both_funcs"][h] = _run(FAIL)
        tasks.append(_task(f"u{i}", cands, rr))
    out = _write(tmp_path / "some", tasks)
    s = H.report(out)["silent_all_reconstructions"]
    assert (s["silent"], s["verdicts"]) == (10, 300)
    assert s["rate"] == pytest.approx(A.boot_ci([(10, 100), (0, 100), (0, 100)]))
    assert s["rate"][2] > A.exact_ci(10, 300)[2]
    # analyze_dyn's per-regime silent rates are task-clustered too
    _script("analyze_dyn.py", out, str(tmp_path / "an.json"))
    res = json.load(open(tmp_path / "an.json"))["regimes"]
    assert res["fp_both_funcs"]["silent_rate"] == pytest.approx(A.boot_ci([(5, 50), (0, 50), (0, 50)]))


def test_the_validated_pipelines_wrong_accepts_carry_a_task_clustered_interval(tmp_path):
    # trace_f0 keeps three environments; one accepts four of its six wrong patches
    cands = {f"w{i}": False for i in range(6)}
    tasks = []
    for i in range(3):
        runs = {h: _right(False) for h in cands}
        if i == 0:
            runs.update({h: _run(PASS) for h in list(cands)[:4]})
        tasks.append(_task(f"v{i}", cands, {"trace_f0": runs}))
    g = H.report(_write(tmp_path / "out", tasks))["trace_f0"]
    assert (g["validated_envs"], g["validated_FA_counts"]) == (3, [4, 18])
    assert g["validated_FA"] == pytest.approx(A.boot_ci([(4, 6), (0, 6), (0, 6)]))


def test_a_bootstrap_over_tasks_that_cannot_vary_falls_back_to_the_exact_interval_over_tasks():
    # one environment kept, which accepts 1 of 6 wrong patches: every resample is that one task
    est, lo, hi = A.boot_ci([(1, 6)])
    assert est == pytest.approx(1 / 6) and lo < est < hi  # never zero width
    assert (lo, hi) == pytest.approx(A.exact_ci(1 / 6, 1)[1:])
    # three tasks at the same rate: every resample gives 1/6 again
    est, lo, hi = A.boot_ci([(1, 6), (2, 12), (1, 6)])
    assert lo < est < hi and (lo, hi) == pytest.approx(A.exact_ci(0.5, 3)[1:])
    # the cases the README names are unchanged: no event, and every unit an event
    assert A.boot_ci([(0, 5), (0, 7)]) == pytest.approx(A.exact_ci(0, 2))
    assert A.boot_ci([(5, 5), (7, 7)]) == pytest.approx(A.exact_ci(2, 2))
    # tasks that differ are resampled
    est, lo, hi = A.boot_ci([(1, 6), (0, 6), (3, 6)])
    assert (lo, hi) != pytest.approx(A.exact_ci(1, 3)[1:]) and lo <= est <= hi
    # one task: there is no spread between tasks to resample, for any statistic
    est, lo, hi = A.boot_stat([[1, 1]], lambda x: x[0] / x[1])
    assert est == 1.0 and math.isnan(lo) and math.isnan(hi)


def test_the_table_shows_no_zero_width_interval_for_one_kept_environment(tmp_path):
    cands = {f"w{i}": False for i in range(6)}
    runs = {h: _run(PASS if h == "w0" else FAIL) for h in cands}
    out = _write(tmp_path / "out", [_task("one", cands, {"trace_f0": runs, "control_full": {
        h: _right(False) for h in cands}})])
    _script("analyze_dyn.py", out, str(tmp_path / "an.json"))
    row = [ln for ln in _script("dyn_table.py", str(tmp_path / "an.json")).stdout.splitlines()
           if ln.startswith("| `trace_f0`")][0]
    assert "17% (17-17)" not in row and "1/1, 17% (0-99)" in row


# --- a patch the reconstruction refused (patchfail) -------------------------------------------

def test_a_patch_the_reconstruction_refused_fails_under_the_strict_and_validated_graders():
    pf = {"patchfail": 1}
    task = _task("pf", {"wrong": False, "right": True}, {})
    # what was applied before the refused part passes every test; a pipeline that cannot apply a
    # patch rejects it
    reg = {"runs": {"gold": _run(PASS), "base": _run(FAIL), "wrong": _run(PASS, pf), "right": _run(PASS, pf)}}
    c = A.grade(task, reg)
    assert (c["strict_P"], c["strict_FN"], c["strict_N"], c["strict_FP"], c["strict_TN"]) == (1, 1, 1, 0, 1)
    assert (c["val_P"], c["val_FN"], c["val_N"], c["val_FP"], c["val_TN"]) == (1, 1, 1, 0, 1)
    assert (c["refused_P"], c["refused_N"], c["fn_tag_patchfail"]) == (1, 1, 1)
    assert (c["abst_skip_P"], c["abst_skip_N"], c["abst_P"], c["abst_N"]) == (1, 1, 0, 0)  # still no verdict
    # the per-test comparison takes no test of a refused run for passed
    assert c["test_flips"] == 2 + 1  # the right patch's two tests, the wrong one's p2p test
    # a gold patch it refused does not pass: the environment fails the usual validation too
    reg["runs"]["gold"] = _run(PASS, pf)
    c = A.grade(task, reg)
    assert (c["gold_pass_strict"], c["valid_strict"], c["valid_validated"]) == (0, 0, 0)
    assert (c["gold_wrong"], c["gold_wrong_silent"]) == (1, 0)


def test_the_held_out_measures_count_a_refused_patch_as_rejected(tmp_path):
    pf = {"patchfail": 1}
    regs = {name: {"wrong": _run(PASS, pf), "right": _run(PASS, pf)} for name in ("trace_f0", "fp_both_funcs")}
    regs["control_full"] = {"wrong": _right(False), "right": _right(True)}
    out = _write(tmp_path / "out", [_task("pf", {"wrong": False, "right": True}, regs)])
    g = H.report(out)["trace_f0"]
    assert g["strict_FR_counts"] == [1, 1]  # 3. the right patch is rejected
    assert g["validated_FA_counts"] == [0, 1]  # 4. the wrong one is not accepted
    assert g["refused"] == 2
    assert "3. strict false rejects trace_f0: 1/1" in _script("heldout_report.py", out).stdout


def test_compare_runs_takes_a_refused_patch_for_a_fail():
    import compare_runs

    assert compare_runs.verdict(_run(PASS), REQ) is True
    assert compare_runs.verdict(_run(PASS, {"patchfail": 1}), REQ) is False


# --- what the held-out report says about the tasks and runs it leaves out -------------------

def test_the_held_out_report_counts_each_kind_of_unfinished_task_and_flags_harness_errors(tmp_path):
    x = {"repo": "o/x"}
    out = _write(tmp_path / "out", [
        dict(x, instance_id="noinstall", stage="install", install_ok=False),
        dict(x, instance_id="crash_install", stage="install", install_ok=True, error="Traceback: OSError"),
        dict(x, instance_id="testpatch", stage="test_patch_failed", install_ok=True),
        dict(x, instance_id="norepro", stage="validated", install_ok=True, valid=False),
        dict(x, instance_id="crash_cands", stage="validated", install_ok=True, valid=True, error="Traceback: KeyError"),
        _task("ok", {"c": True}, {"trace_f0": {"c": _right(True)}})])
    text = _script("heldout_report.py", out).stdout
    assert ("NOT COVERED BY THE PROTOCOL: 2 stopped on a harness error ['crash_cands', 'crash_install']; "
            "1 whose test patch the real checkout could not take ['testpatch']") in text
    assert "left out as the protocol allows: 1 did not install ['noinstall'], 1 did not reproduce ['norepro']" in text
    tk = H.report(out)["tasks"]
    assert (tk["attempted"], tk["done"]) == (6, 1)
    assert (tk["not_installed"], tk["not_reproduced"]) == (["noinstall"], ["norepro"])
    assert (tk["errors"], tk["test_patch_failed"], tk["other"]) == (["crash_cands", "crash_install"], ["testpatch"], [])


def test_a_run_that_touched_the_real_checkout_gives_no_verdict_and_the_report_counts_it(tmp_path):
    # each candidate run read the real checkout and logged nothing else: its verdict is the real one
    regs = {name: {"c": _run(PASS, {"leak": 3})} for name in ("trace_f0", "fp_both_funcs", "fp_base")}
    regs["control_full"] = {"c": _right(True)}
    out = _write(tmp_path / "out", [_task("leaky", {"c": True}, regs)])
    r = H.report(out)
    assert r["silent_all_reconstructions"]["verdicts"] == 0
    assert (r["trace_f0"]["answered"], r["fp_both_funcs"]["answered"]) == (0, 0)
    assert "runs that touched the real checkout: 3 (each logged a leak" in _script("heldout_report.py", out).stdout
    assert r["leak_runs"] == {"trace_f0": 1, "fp_base": 1, "fp_both_funcs": 1}
    assert "leak" in SIGNAL_MAIN
    lines = _script("dyn_silent.py", out).stdout.splitlines()
    assert sum(ln.startswith("LEAK leaky") for ln in lines) == 3
    assert "reconstruction regimes: {'graded': 3, 'abstain': 3, 'stopped': 0, 'silentFR': 0, 'silentFA': 0}" in lines


def test_dyn_silent_counts_as_the_analysis_does(tmp_path):
    # the base footprint is degenerate, so the analysis leaves fp_base out; its run would be a
    # silent false reject
    regs = {name: {"c": _right(True)} for name in ("control_full", "trace_f0", "fp_both_funcs")}
    regs["fp_base"] = {"c": _run(FAIL)}
    out = _write(tmp_path / "out", [_task("degen", {"c": True}, regs, footprint_degenerate=["base"])])
    lines = _script("dyn_silent.py", out).stdout.splitlines()
    assert not any(ln.startswith("silentFR") for ln in lines)
    assert any(ln.startswith("excluded silentFR degen fp_base") for ln in lines)
    # the control is totalled apart from the reconstructions, as measure 1 leaves it out
    assert "reconstruction regimes: {'graded': 2, 'abstain': 0, 'stopped': 0, 'silentFR': 0, 'silentFA': 0}" in lines
    assert "control_full: {'graded': 1, 'abstain': 0, 'stopped': 0, 'silentFR': 0, 'silentFA': 0}" in lines
    assert "left out (degenerate footprint): 1 task-regimes, 1 candidate runs, 1 silent errors among them" in lines
    r = H.report(out)
    assert r["excluded_degenerate"] == [["degen", "fp_base"]]
    assert "left out (degenerate footprint): 1 task-regimes" in _script("heldout_report.py", out).stdout


# --- runs stopped by the timeout or the storm guard (review of how tests are run, S5) -----------

def test_a_stopped_reconstruction_run_gives_no_verdict_and_fails_under_the_strict_and_validated_graders():
    # the correct patch's run timed out in the reconstruction, where its real run finished, and
    # logged nothing; the wrong one's was stopped by the storm guard. Neither has a test outcome,
    # which every grader read as a fail: for the correct patch, a silent false reject
    task = _task("slow", {"right": True, "wrong": False}, {})
    reg = {"runs": {"gold": _run(PASS), "base": _run(FAIL), "right": _run({}, rc="timeout"),
                    "wrong": _run({}, {"gap": 1000}, rc="storm")}}
    c = A.grade(task, reg)
    assert (c["abst_P"], c["abst_FN"]) == (0, 0)  # no verdict, so no silent error
    # a category of its own, apart from the abstentions on a main-tier record, under either tier
    assert (c["stop_P"], c["stop_N"], c["abst_skip_P"], c["abst_skip_N"]) == (1, 1, 0, 0)
    assert (c["absany_P"], c["absany_N"], c["absany_skip_P"], c["absany_skip_N"]) == (0, 0, 0, 0)
    # a pipeline would reject both patches
    assert (c["strict_FN"], c["strict_TN"], c["val_FN"], c["val_TN"]) == (1, 1, 1, 1)
    assert c["fn_tag_timeout"] == 1
    # no test of a stopped run is a silent flip: only the gold and base runs' tests are unsignalled
    assert (c["tests_unsignalled"], c["test_flips_silent"]) == (4, 0)
    # a stopped gold run fails the environment's validation, and is no silent error either
    reg["runs"]["gold"] = _run({}, rc="timeout")
    c = A.grade(task, reg)
    assert (c["gold_wrong"], c["gold_wrong_silent"], c["valid_strict"], c["valid_validated"]) == (1, 0, 0, 0)


MISSING = {t: "MISSING" for t in REQ}  # what dyn_run records for a run stopped before pytest's summary


def _stopped_task():
    """``ok`` and ``slow`` pass in the real checkout; ``late``'s real run was stopped before any
    required test had an outcome, which dyn_run records as the rc of the candidate's record and the
    statuses of its real run. ``ok`` has no rc, as in results written before dyn_run kept it.
    ``slow``'s run timed out in fp_both_funcs, with nothing logged."""
    cands = {"ok": True, "slow": True, "late": False}
    regs = {name: {h: _right(r) for h, r in cands.items()} for name in ("control_full", "trace_f0", "fp_both_funcs")}
    regs["fp_both_funcs"]["slow"] = _run(MISSING, rc="timeout")
    t = _task("t", cands, regs)
    for c in t["candidates"]:
        if c["hash"] != "ok":
            c["rc"] = "timeout" if c["hash"] == "late" else 0
    t["real_runs"]["late"]["status"] = dict(MISSING)
    return t


def test_the_held_out_report_grades_no_candidate_without_a_real_verdict_and_counts_stopped_runs(tmp_path):
    out = _write(tmp_path / "out", [_stopped_task()])
    r = H.report(out)
    tk = r["tasks"]
    # "late" is left out of every measure and counted, as a patch the real checkout cannot take is
    assert (tk["candidates"], tk["candidates_real_pass"]) == (2, 2)
    assert tk["candidates_real_stopped"] == [["t", "late", "timeout"]]
    assert r["trace_f0"]["graded"] == 2 and r["silent_control_full"]["verdicts"] == 2
    # "slow" is graded in fp_both_funcs and gets no verdict there; the strict grader rejects it
    g = r["fp_both_funcs"]
    assert (g["graded"], g["answered"], g["stopped"], g["silent"]["silent"]) == (2, 1, 1, 0)
    assert (r["silent_all_reconstructions"]["verdicts"], r["silent_all_reconstructions"]["stopped"]) == (3, 1)
    assert r["stopped_runs"] == {"fp_both_funcs": 1}
    text = _script("heldout_report.py", out).stdout
    assert ("1 more left out, their real run was stopped by the timeout or the storm guard before every required "
            "test had an outcome: [['t', 'late', 'timeout']])") in text
    assert ("candidate runs stopped by the timeout or the storm guard before every required test had an outcome: 1 "
            "(no verdict under 1 and 2") in text
    # "ok"'s record holds no rc: whether its real run was stopped is not known, and the report says so
    assert tk["candidates_rc_unrecorded"] == 1
    assert ("RC OF THE REAL RUN NOT RECORDED for 1 of the 3 candidates (dyn_run.py did not record it): whether their "
            "real run was stopped is not known, and they are graded") in text
    # the analysis counts the same
    _script("analyze_dyn.py", out, str(tmp_path / "an.json"))
    res = json.load(open(tmp_path / "an.json"))
    assert (res["n_candidates"], res["n_candidates_real_stopped"], res["n_candidates_rc_unrecorded"]) == (2, 1, 1)
    f = res["regimes"]["fp_both_funcs"]
    assert (f["n_graded"], f["n_answered"], f["n_abstained"], f["n_stopped"], f["n_strict_FR"]) == (2, 1, 0, 1, 1)
    assert f["abstain_coverage"][0] == 0.5 and f["n_silent_FR"] == 0


def test_dyn_silent_lists_stopped_runs_apart_from_silent_errors(tmp_path):
    out = _write(tmp_path / "out", [_stopped_task()])
    lines = _script("dyn_silent.py", out).stdout.splitlines()
    assert not any(ln.startswith("silentFR") for ln in lines)
    assert "STOPPED t fp_both_funcs slow rc= timeout hits= {}" in lines
    assert "REAL STOPPED t late rc= timeout" in lines
    assert "reconstruction regimes: {'graded': 4, 'abstain': 0, 'stopped': 1, 'silentFR': 0, 'silentFA': 0}" in lines
    assert "control_full: {'graded': 2, 'abstain': 0, 'stopped': 0, 'silentFR': 0, 'silentFA': 0}" in lines
    assert "left out (real run stopped, no real verdict): 1 candidates" in lines
    assert "rc of the real run not recorded (graded): 1 candidates" in lines


def test_compare_runs_leaves_out_a_candidate_whose_real_run_was_stopped(tmp_path):
    # in run a, the real run of "late" and the reconstruction's run of "slow" finished
    a = _stopped_task()
    a["candidates"][[c["hash"] for c in a["candidates"]].index("late")].pop("rc")
    a["real_runs"]["late"]["status"] = dict(FAIL)
    a["regimes"]["fp_both_funcs"]["runs"]["slow"] = _right(True)
    b = _stopped_task()
    _write(tmp_path / "a", [a])
    _write(tmp_path / "b", [b])
    _script("compare_runs.py", str(tmp_path / "a"), str(tmp_path / "b"), "--json", str(tmp_path / "cmp.json"))
    rows = json.load(open(tmp_path / "cmp.json"))
    assert rows["fp_both_funcs"]["n"] == 2 and rows["_"]["real_run_stopped"] == 1
    # the run stopped in b is a strict reject there, and counted
    r = rows["fp_both_funcs"]
    assert (r["changed"], r["FR_a"], r["FR_b"], r["stop_a"], r["stop_b"]) == (1, 0, 1, 0, 1)


# --- tasks with no result (review of how tests are run, S6) -----------------------------------

def test_the_held_out_report_lists_the_listed_tasks_that_have_no_result(tmp_path):
    # a pool worker killed mid-task leaves neither a result nor an error: only the task list knows
    # the task was meant to run
    out = _write(tmp_path / "out", [_task(i, {"c": True}, {"trace_f0": {"c": _right(True)}}) for i in ("t1", "extra")])
    ids = tmp_path / "ids.json"
    ids.write_text(json.dumps(["t1", "lost"]))
    text = _script("heldout_report.py", out, "--tasks", str(ids)).stdout
    assert "NO RESULT for 1 of the 2 listed tasks (not run, still running, or lost): ['lost']" in text
    assert "NOT IN THE TASK LIST: 1 of the 2 results, not graded ['extra']" in text
    # a list of records with an instance_id (results/heldout_tasks.json), and a tasks directory
    records = tmp_path / "records.json"
    records.write_text(json.dumps([{"instance_id": "t1", "repo": "o/t1"}, {"instance_id": "lost", "repo": "o/lost"}]))
    tasks_dir = tmp_path / "tasks"
    tasks_dir.mkdir()
    (tasks_dir / "order.json").write_text(json.dumps(["t1", "lost"]))
    for path in (ids, records, tasks_dir):
        tl = H.report(out, str(path))["task_list"]
        assert (tl["listed"], tl["no_result"], tl["not_listed"]) == (2, ["lost"], ["extra"])
    # one list per OUT_DIR, '-' for none; without one, the report says it did not look
    p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "heldout_report.py"), out, out, "--tasks", str(ids)],
                       capture_output=True, text=True)
    assert p.returncode == 2 and "one task list per OUT_DIR ('-' for none), got 1 for 2" in p.stderr
    text = _script("heldout_report.py", out, out, "--tasks", str(ids), "-").stdout
    assert text.count("NO RESULT for 1") == 1 and "task list: none given" in text


# --- documentation of the tiers -----------------------------------------------------------------

def test_the_method_names_every_main_tier_record():
    text = open(os.path.join(ROOT, "docs", "method.md"), encoding="utf-8").read()
    audit = re.search(r"### 5\. Reward-fidelity audit\n(.*?)\n### 6\.", text, re.S).group(1)
    missing = [k for k in SIGNAL_MAIN if f"`{k}`" not in audit]
    assert not missing, f"the method's main tier (docs/method.md) does not name {missing}"


# --- the command-line grader ------------------------------------------------------------------

STATS = "def mean(xs):\n    return sum(xs) / len(xs)\n"
FAST = "def fast_mean(xs):\n    return sum(xs) / len(xs) if xs else 0.0\n"
TEST = ("import pytest\n\ntry:\n    import calc.fast  # noqa: F401\n    HAVE_FAST = True\nexcept ImportError:\n"
        "    HAVE_FAST = False\n\nfrom calc.stats import mean\n\n\n"
        "@pytest.mark.skipif(not HAVE_FAST, reason='needs the fast path')\ndef test_mean_empty():\n"
        "    assert mean([]) == 0.0\n")
WRONG = ("diff --git a/calc/stats.py b/calc/stats.py\n--- a/calc/stats.py\n+++ b/calc/stats.py\n"
         "@@ -1,2 +1,3 @@\n def mean(xs):\n+    # empty lists are the caller's problem\n     return sum(xs) / len(xs)\n")


BASIC = "\n\ndef test_mean_basic():\n    assert mean([1, 3]) == 2\n"
# a test file that skips one test whatever the reconstruction holds, and imports nothing it lacks
PLAIN = ("import pytest\n\nfrom calc.stats import mean\n\n\ndef test_plain():\n    assert mean([2]) == 2\n\n\n"
         "@pytest.mark.skip(reason='not on this platform')\ndef test_elsewhere():\n    assert False\n")
HAS_PYTEST = subprocess.run([sys.executable, "-c", "import pytest"]).returncode == 0


def _ghostrepo(*args):
    p = subprocess.run([sys.executable, "-m", "ghostrepo", *args], env=dict(os.environ, PYTHONPATH=ROOT),
                       capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def _skipping_repo(tmp_path):
    """A repository whose test_mean_empty skips without calc/fast.py, which the trace never showed:
    the reconstruction skips it, the real repository runs it and fails the wrong patch."""
    repo = tmp_path / "repo"
    (repo / "calc").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "calc" / "__init__.py").write_text("")
    (repo / "calc" / "stats.py").write_text(STATS)
    (repo / "calc" / "fast.py").write_text(FAST)
    (repo / "tests" / "test_stats.py").write_text(TEST + BASIC)
    (repo / "tests" / "test_plain.py").write_text(PLAIN)
    (tmp_path / "world.json").write_text(json.dumps({
        "lines": {"calc/stats.py": {"1": "def mean(xs):", "2": "    return sum(xs) / len(xs)"}},
        "lengths": {"calc/stats.py": 2, "calc/__init__.py": 0}, "exists": ["calc/__init__.py", "calc/stats.py"]}))
    (tmp_path / "wrong.diff").write_text(WRONG)
    rc, out, err = _ghostrepo("build", str(tmp_path / "world.json"), str(tmp_path / "ghost"), "--verifier-from", str(repo))
    assert rc == 0, err
    return repo


@pytest.mark.skipif(not HAS_PYTEST, reason="no pytest")
def test_grade_does_not_pass_a_run_that_skipped_a_test_where_the_reconstruction_lacked_a_module(tmp_path):
    """One test passes, and test_mean_empty is skipped because calc/fast.py is missing, which logs
    a failed import at the any tier only (nomodule). The real repository runs that test and fails
    the wrong patch, so a pass would be a silent false accept (review of the consumers' fix, F8)."""
    repo = _skipping_repo(tmp_path)
    ghost, wrong = str(tmp_path / "ghost"), str(tmp_path / "wrong.diff")
    rc, out, err = _ghostrepo("grade", ghost, "--patch", wrong)
    r = json.loads(out)
    assert (rc, r["verdict"]) == (3, "abstain")
    assert (r["passed"], r["skipped"], r["failed"], r["hits"]) == (2, 2, [], {"nomodule": 1})
    assert r["needs"] == ["module calc.fast"]  # what it lacked: disclosure can answer it
    # the same with every test skipped (the run F8 found passing): no verdict either
    rc, out, err = _ghostrepo("grade", ghost, "--patch", wrong, "--", "tests/test_stats.py", "-k", "empty")
    r = json.loads(out)
    assert (rc, r["verdict"], r["passed"], r["skipped"]) == (3, "abstain", 0, 1)
    # a skip where nothing is logged is the test's own: a test that passed, and none that failed, pass
    rc, out, err = _ghostrepo("grade", ghost, "--patch", wrong, "--", "tests/test_plain.py")
    r = json.loads(out)
    assert (rc, r["verdict"], r["passed"], r["skipped"], r["hits"]) == (0, "pass", 1, 1, {})
    # nothing collected (pytest's exit status 5) is no pass
    rc, out, err = _ghostrepo("grade", ghost, "--", "-k", "no_such_test")
    assert (rc, json.loads(out)["verdict"]) == (1, "fail")
    # the owner discloses what the abstention asked for, and the wrong patch fails, as in the real
    # repository
    (tmp_path / "grade.json").write_text(_ghostrepo("grade", ghost, "--patch", wrong)[1])
    rc, out, err = _ghostrepo("disclose", str(repo), str(tmp_path / "world.json"), "--needs", str(tmp_path / "grade.json"),
                              "-o", str(tmp_path / "world2.json"))
    assert rc == 0, err
    rc, out, err = _ghostrepo("build", str(tmp_path / "world2.json"), str(tmp_path / "ghost2"), "--verifier-from", str(repo))
    assert rc == 0, err
    rc, out, err = _ghostrepo("grade", str(tmp_path / "ghost2"), "--patch", wrong)
    r = json.loads(out)
    assert (rc, r["verdict"], r["failed"]) == (1, "fail", ["tests/test_stats.py::test_mean_empty"])


SLOW = "import time\n\nfrom calc.stats import mean\n\n\ndef test_mean_slowly():\n    time.sleep(120)\n    assert mean([1, 3]) == 2\n"


@pytest.mark.skipif(not HAS_PYTEST, reason="no pytest")
def test_grade_gives_no_verdict_on_a_run_stopped_at_the_timeout(tmp_path):
    """The reconstruction knows every line of the repository, so the run logs nothing; it is stopped
    at the timeout before any test ends, which says nothing about what the tests would have given
    (review of how tests are run, S5)."""
    repo = tmp_path / "repo"
    (repo / "calc").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "calc" / "__init__.py").write_text("")
    (repo / "calc" / "stats.py").write_text(STATS)
    (repo / "tests" / "test_slow.py").write_text(SLOW)
    (tmp_path / "world.json").write_text(json.dumps({
        "lines": {"calc/stats.py": {"1": "def mean(xs):", "2": "    return sum(xs) / len(xs)"}},
        "lengths": {"calc/stats.py": 2, "calc/__init__.py": 0}, "exists": ["calc/__init__.py", "calc/stats.py"]}))
    env = dict(os.environ, PYTHONPATH=ROOT)

    def ghostrepo(*args):
        p = subprocess.run([sys.executable, "-m", "ghostrepo", *args], env=env, capture_output=True, text=True)
        return p.returncode, p.stdout, p.stderr

    rc, out, err = ghostrepo("build", str(tmp_path / "world.json"), str(tmp_path / "ghost"), "--verifier-from", str(repo))
    assert rc == 0, err
    rc, out, err = ghostrepo("grade", str(tmp_path / "ghost"), "--timeout", "2")
    r = json.loads(out)
    assert (rc, r["verdict"]) == (3, "abstain")
    assert (r["stopped"], r["passed"], r["failed"], r["hits"]) == ("timeout", 0, [], {})
