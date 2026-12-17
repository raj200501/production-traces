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


def test_what_a_start_disclosed_against_the_verifier_footprint(tmp_path):
    """Only a start that gave every run a verdict is compared, and only with a footprint the audit's
    analysis grades: one built from a degenerate footprint, or from one blind to what C code read,
    is left out, as is a task the audit did not finish."""
    import json

    from analyze_ask import footprint_comparison

    ok = {"base": (False, False, 0.1), "gold": (True, True, 0.2)}

    def dyn(iid, frac, **kw):
        d = {"instance_id": iid, "stage": "done",
             "regimes": {"fp_both_funcs": {"disclosure": {"frac_bytes": frac}}}, **kw}
        (tmp_path / f"{iid}.json").write_text(json.dumps(d))

    dyn("a", 0.40)
    dyn("b", 0.10)
    dyn("c", 0.50, footprint_degenerate=["gold_funcs"])
    dyn("d", 0.50, footprint_atime={"base": True, "gold": False})
    (tmp_path / "e.json").write_text(json.dumps({"instance_id": "e", "stage": "install"}))
    dyn("f", 0.30)
    res = [{"instance_id": i, "starts": {"empty": _start(0.0, ok, [], 3, fin),
                                         "trace_f0": _start(0.05, ok, un, 2, fin)}}
           for i, fin, un in (("a", 0.20, []), ("b", 0.30, []), ("c", 0.1, []), ("d", 0.1, []),
                              ("e", 0.1, []), ("f", 0.25, ["c1"]), ("g", 0.1, []))]
    cmp = footprint_comparison(res, str(tmp_path))
    e, t = cmp["empty"], cmp["trace_f0"]
    assert cmp["regime"] == "fp_both_funcs"
    # a: 0.20 against 0.40; b: 0.30 against 0.10; f: 0.25 against 0.30; c, d left out; e, g no result
    assert (e["tasks"], e["skipped_left_out"], e["skipped_no_result"], e["skipped_not_full"]) == (3, 2, 2, 0)
    assert (e["tasks_ask_less"], e["tasks_ask_more"]) == (2, 1)
    assert abs(e["ask_frac_bytes_median"] - 0.25) < 1e-12 and abs(e["footprint_frac_bytes_median"] - 0.30) < 1e-12
    assert abs(e["diff_median"] - (-0.05)) < 1e-12
    # from the trace, f left a run without a verdict: not compared
    assert (t["tasks"], t["skipped_not_full"]) == (2, 1)
