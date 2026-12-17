"""Pre-freeze check of the held-out procedure: what the report says a share is out of, the runs
that touched the real checkout named one by one, a task list that bounds what is graded, and the
extraction's order.

Each test builds the records or the data it needs, so none of them reads an audit's results."""

import json
import os
import pickle
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, ROOT)

import heldout_report as H  # noqa: E402

REQ = ["tests/test_a.py::test_f2p", "tests/test_a.py::test_p2p"]
PASS = {t: "PASSED" for t in REQ}
FAIL = {REQ[0]: "FAILED", REQ[1]: "PASSED"}


def _run(status, hits=None, rc=0):
    hits = dict(hits or {})
    return {"status": dict(status), "verdict": all(status.get(t) == "PASSED" for t in REQ),
            "applied": not hits.get("patchfail"), "secs": 1.0, "rc": rc, "tags": [], "hits": hits,
            "hit_examples": [], "missing": []}


def _task(iid, cands, regimes, **kw):
    t = {"instance_id": iid, "repo": "o/" + iid, "stage": "done", "python": "3.9.25", "valid": True,
         "install_ok": True, "REQ_F2P": REQ[:1], "REQ_P2P": REQ[1:], "discriminative": REQ[:1],
         "real_gold": {"status": PASS}, "real_base": {"status": FAIL},
         "candidates": [{"hash": h, "real": r, "nebius": r, "rc": 0} for h, r in cands.items()],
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


def _script(name, *args, **kw):
    p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", name), *args], capture_output=True,
                       text=True, **kw)
    assert p.returncode == 0, p.stderr
    return p


# --- what a share is out of ---------------------------------------------------------------------

def test_the_report_says_how_many_tasks_a_share_of_tasks_is_out_of(tmp_path):
    # three tasks graded in trace_f0; only "answered" gets a verdict there (the others abstain on a
    # gap), and it is a silent false reject: one of the one task given a verdict, not of three
    regs_quiet = {"trace_f0": {"c": _run(FAIL, {"gap": 1})}, "fp_both_funcs": {"c": _run(PASS)}}
    regs_wrong = {"trace_f0": {"c": _run(FAIL)}, "fp_both_funcs": {"c": _run(PASS)}}
    out = _write(tmp_path / "out", [_task("answered", {"c": True}, regs_wrong),
                                    _task("quiet1", {"c": True}, regs_quiet),
                                    _task("quiet2", {"c": True}, regs_quiet)])
    r = H.report(out)
    s = r["trace_f0"]["silent"]
    assert (s["silent"], s["verdicts"], s["tasks_answered"], s["tasks_with_silent"]) == (1, 1, 1, ["answered"])
    assert r["trace_f0"]["n_tasks"] == 3
    assert s["task_rate"][0] == 1.0  # one of one, not one of three
    assert r["fp_both_funcs"]["silent"]["tasks_answered"] == 3
    pooled = r["silent_all_reconstructions"]
    assert (pooled["silent"], pooled["tasks_answered"]) == (1, 3)
    text = _script("heldout_report.py", out).stdout
    assert "trace_f0: 1/1 1.0000 [0.0250, 1.0000] over the 1 of 3 graded tasks given a verdict; tasks with any 1 of 1" in text
    assert "fp_both_funcs: 0/3 0.0000 [0.0000, 0.7076] over the 3 of 3 graded tasks given a verdict; tasks with any 0 of 3" in text
    assert "tasks with any 1 of the 3 given a verdict" in text


# --- the runs that touched the real checkout, one by one ----------------------------------------

def test_the_report_and_the_silent_list_name_each_run_that_touched_the_real_checkout(tmp_path):
    regs = {"trace_f0": {"c": _run(PASS, {"leak": 1})},
            "fp_both_funcs": {"gold": _run(PASS, {"leak": 2}), "c": _run(PASS)}}
    out = _write(tmp_path / "out", [_task("leaky", {"c": True}, regs)])
    r = H.report(out)
    assert sorted(r["leak_list"]) == [["leaky", "fp_both_funcs", "gold"], ["leaky", "trace_f0", "c"]]
    text = _script("heldout_report.py", out).stdout
    assert "runs that touched the real checkout: 2 (each logged a leak" in text
    assert "['leaky', 'trace_f0', 'c']" in text and "['leaky', 'fp_both_funcs', 'gold']" in text
    lines = _script("dyn_silent.py", out).stdout.splitlines()
    assert sorted(ln.split(" [")[0] for ln in lines if ln.startswith("LEAK")) == [
        "LEAK leaky fp_both_funcs gold", "LEAK leaky trace_f0 c"]


def test_the_report_lists_the_candidates_whose_real_rc_is_not_recorded(tmp_path):
    t = _task("old", {"c": True, "d": False}, {"trace_f0": {"c": _run(PASS), "d": _run(FAIL)}})
    del t["candidates"][0]["rc"]
    out = _write(tmp_path / "out", [t])
    r = H.report(out)
    assert r["tasks"]["candidates_rc_unrecorded_list"] == [["old", "c"]]
    assert "RC OF THE REAL RUN NOT RECORDED for 1 of the 2 candidates" in _script("heldout_report.py", out).stdout


# --- a task list bounds what is graded ----------------------------------------------------------

def test_given_a_task_list_the_report_grades_only_the_listed_tasks(tmp_path):
    # "stray" (a development task's result, say) has a silent error; it is listed apart and graded
    # nowhere when a task list is given
    clean = {"trace_f0": {"c": _run(PASS)}, "fp_both_funcs": {"c": _run(PASS)}}
    wrong = {"trace_f0": {"c": _run(FAIL)}, "fp_both_funcs": {"c": _run(FAIL)}}
    out = _write(tmp_path / "out", [_task("listed", {"c": True}, clean), _task("stray", {"c": True}, wrong)])
    ids = tmp_path / "ids.json"
    ids.write_text(json.dumps(["listed"]))
    assert H.report(out)["silent_all_reconstructions"]["silent"] == 2
    r = H.report(out, str(ids))
    assert r["silent_all_reconstructions"]["silent"] == 0
    assert (r["tasks"]["attempted"], r["tasks"]["done"], r["results_found"]) == (1, 1, 2)
    assert r["task_list"]["not_listed"] == ["stray"]
    assert r["trace_f0"]["n_tasks"] == 1
    text = _script("heldout_report.py", out, "--tasks", str(ids)).stdout
    assert "NOT IN THE TASK LIST: 1 of the 2 results, not graded ['stray']" in text
    assert "tasks: 1 graded of 1 attempted" in text


# --- the extraction's order ---------------------------------------------------------------------

def _dataset(d):
    """Two trajectory shards and the task metadata, in the dataset's layout. The larger shard
    comes first, so it tends to finish last; each trajectory's model names its shard and row."""
    duckdb = pytest.importorskip("duckdb")
    d.mkdir()
    c = duckdb.connect()

    def shard(name, rows):
        values = ", ".join(
            f"('{iid}', '{model}', {str(target).lower()}, 'submitted', "
            f"[{{'role': 'system', 'text': 'x'}}], 'diff --git a/f b/f\n+{model}\n')"
            for iid, model, target in rows)
        c.execute(f"""copy (select * from (values {values}) v(instance_id, model_name, target, exit_status,
                      trajectory, generated_patch)) to '{d / name}' (format parquet)""")

    shard("train-00000.parquet", [("o__a-1" if i % 2 else "o__b-2", f"s0r{i}", i % 3 == 0) for i in range(40)])
    shard("train-00001.parquet", [("o__a-1", "s1r0", True), ("o__b-2", "s1r1", False)])
    c.execute(f"""copy (select * from (values
                  ('o__a-1', 'o/a', 'abc', '2021-01-01', 'p', 't', ['x::f'], ['x::g']),
                  ('o__b-2', 'o/b', 'def', '2021-01-02', 'p', 't', ['y::f'], ['y::g']))
                  v(instance_id, repo, base_commit, created_at, patch, test_patch, FAIL_TO_PASS, PASS_TO_PASS))
                  to '{d / "swe_bench_extra.parquet"}' (format parquet)""")


def test_the_extraction_keeps_the_datasets_order_and_gives_the_same_files_again(tmp_path):
    _dataset(tmp_path / "data")
    (tmp_path / "eligible.json").write_text("[]")
    (tmp_path / "ids.json").write_text(json.dumps(["o__a-1", "o__b-2"]))
    env = dict(os.environ, GHOST_DATA=str(tmp_path / "data"))
    files = []
    for k in (1, 2):
        out = tmp_path / f"tasks{k}"
        _script("dyn_extract.py", str(tmp_path / "eligible.json"), str(out), "--ids", str(tmp_path / "ids.json"),
                env=env, cwd=ROOT)
        files.append({p: (out / p).read_bytes() for p in ("o__a-1.pkl", "o__b-2.pkl", "order.json")})
        assert sorted(os.listdir(out)) == ["o__a-1.pkl", "o__b-2.pkl", "order.json"]
    assert files[0] == files[1]
    a = pickle.loads(files[0]["o__a-1.pkl"])
    assert [tr["model"] for tr in a["trajs"]] == [f"s0r{i}" for i in range(1, 40, 2)] + ["s1r0"]
    b = pickle.loads(files[0]["o__b-2.pkl"])
    assert [tr["model"] for tr in b["trajs"]] == [f"s0r{i}" for i in range(0, 40, 2)] + ["s1r1"]
    assert b["meta"]["FAIL_TO_PASS"] == ["y::f"] and b["meta"]["rank"] == 1
