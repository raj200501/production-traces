"""Accounting of disclosure-on-demand results (scripts/analyze_ask.py)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from analyze_ask import summarize  # noqa: E402


def _start(start_bytes, labels, unresolved, rounds, final):
    return {"start": {"frac_bytes": start_bytes}, "rounds": rounds, "final_frac_bytes": final,
            "unresolved": unresolved, "facts_files": 1,
            "labels": {k: {"verdict": v, "real": r, "frac_bytes": b} for k, (v, r, b) in labels.items()}}


def test_coverage_silent_errors_and_what_the_trace_saves():
    ok = {"base": (False, False, 0.1), "gold": (True, True, 0.2), "c1": (True, True, 0.2)}
    res = [{"instance_id": "a", "real_agrees_with_audit": 1.0, "starts": {
        "empty": _start(0.0, ok, [], 6, 0.20),
        "trace_f0": _start(0.15, ok, [], 2, 0.18)}},
        {"instance_id": "b", "real_agrees_with_audit": 0.5, "starts": {
            "empty": _start(0.0, {"base": (False, False, 0.3), "c2": (True, False, 0.3)}, ["gold"], 4, 0.3),
            "trace_f0": _start(0.1, {"base": (False, False, 0.1)}, ["gold", "c2"], 1, 0.1)}}]
    s = summarize(res)
    e, t = s["empty"], s["trace_f0"]
    assert (e["runs"], e["verdicts"], e["silent_errors"], e["silent_FA"]) == (6, 5, 1, 1)
    assert abs(e["coverage"][0] - 5 / 6) < 1e-12 and e["tasks_full_coverage"] == 1
    assert (t["runs"], t["verdicts"], t["silent_errors"]) == (6, 4, 0)
    # only task a finished from both starts: asking from nothing took 0.20 of the bytes, from the
    # trace 0.18 - 0.15 = 0.03 beyond what the trace showed, and 4 more rounds
    tv = s["trace_vs_empty"]
    assert tv["tasks_both_full"] == 1 and abs(tv["asked_bytes_saved_median"] - 0.17) < 1e-12
    assert tv["rounds_saved_median"] == 4 and s["real_disagrees_with_audit"] == ["b"]


def test_static_facts_disclosed_count_against_the_repository():
    st = _start(0.0, {"base": (False, False, 0.1)}, [], 2, 0.1)
    res = [{"instance_id": "a", "W_bytes": 1000, "starts": {"empty": dict(st, facts_bytes=50)}},
           {"instance_id": "b", "W_bytes": 4000, "starts": {"empty": dict(st, facts_bytes=40)}},
           {"instance_id": "c", "W_bytes": 2000, "starts": {"empty": st}}]  # a run from before facts bytes
    assert summarize(res)["empty"]["facts_frac_of_repo_median"] == 0.01
