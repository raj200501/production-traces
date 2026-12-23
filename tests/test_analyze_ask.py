"""Accounting of disclosure-on-demand results (scripts/analyze_ask.py)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from analyze_ask import summarize  # noqa: E402


def _start(start_bytes, labels, unresolved, rounds, final):
    # labels: (verdict, real, share held at the verdict[, the round of the verdict: ``rounds``])
    return {"start": {"frac_bytes": start_bytes}, "rounds": rounds, "final_frac_bytes": final,
            "unresolved": unresolved, "facts_files": 1,
            "labels": {k: {"verdict": x[0], "real": x[1], "frac_bytes": x[2], "round": x[3] if len(x) > 3 else rounds}
                       for k, x in labels.items()}}


def test_coverage_silent_errors_and_what_the_trace_saves():
    res = [{"instance_id": "a", "real_agrees_with_audit": 1.0, "starts": {
        "empty": _start(0.0, {"base": (False, False, 0.1), "gold": (True, True, 0.25, 6), "c1": (True, True, 0.2, 5)},
                        [], 6, 0.25),
        "trace_f0": _start(0.15, {"base": (False, False, 0.15), "gold": (True, True, 0.18), "c1": (True, True, 0.17, 1)},
                           [], 2, 0.18)}},
        {"instance_id": "b", "real_agrees_with_audit": 0.5, "starts": {
            "empty": _start(0.0, {"base": (False, False, 0.3), "c2": (True, False, 0.3)}, ["gold"], 4, 0.3),
            "trace_f0": _start(0.1, {"base": (False, False, 0.1)}, ["gold", "c2"], 1, 0.1)}}]
    s = summarize(res)
    e, t = s["empty"], s["trace_f0"]
    # every run, base and gold included
    assert (e["runs"], e["verdicts"], e["silent_errors"], e["silent_FA"]) == (6, 5, 1, 1)
    assert abs(e["coverage"][0] - 5 / 6) < 1e-12 and e["tasks_full_coverage"] == 1
    assert (t["runs"], t["verdicts"], t["silent_errors"]) == (6, 4, 0)
    # by the candidates (the review of the scale branch, R9 and P3): task a was covered fully from
    # both starts, and so was b from nothing (only its gold run is left), not from the trace. Asking
    # from nothing took 0.20 of the bytes to the candidates' last verdict, from the trace 0.17 - 0.15
    # = 0.02 beyond what the trace showed, and 4 more rounds (5 against 1); the gold run's later
    # verdicts do not count
    tv = s["trace_vs_empty"]
    assert tv["tasks_both_full"] == 1 and abs(tv["asked_bytes_saved_median"] - 0.18) < 1e-12
    assert abs(tv["final_bytes_diff_median"] - (-0.03)) < 1e-12
    assert tv["rounds_saved_median"] == 4 and tv["tasks_trace_needs_fewer_rounds"] == 1
    assert s["real_disagrees_with_audit"] == ["b"]
    assert (e["candidates"]["tasks_full_coverage"], t["candidates"]["tasks_full_coverage"]) == (2, 1)


def test_static_facts_disclosed_count_against_the_repository():
    st = _start(0.0, {"base": (False, False, 0.1)}, [], 2, 0.1)
    res = [{"instance_id": "a", "W_bytes": 1000, "starts": {"empty": dict(st, facts_bytes=50)}},
           {"instance_id": "b", "W_bytes": 4000, "starts": {"empty": dict(st, facts_bytes=40)}},
           {"instance_id": "c", "W_bytes": 2000, "starts": {"empty": st}}]  # a run from before facts bytes
    assert summarize(res)["empty"]["facts_frac_of_repo_median"] == 0.01


def test_what_a_start_disclosed_against_the_verifier_footprint(tmp_path):
    """Only a start that gave every candidate a verdict is compared, at the share it held when it gave
    the last, and only with a footprint the audit's analysis grades: one built from a degenerate
    footprint, or from one blind to what C code read, is left out, as is a task the audit did not
    finish."""
    import json

    from analyze_ask import footprint_comparison

    def ok(fin):
        return {"base": (False, False, 0.1), "gold": (True, True, 0.9), "c0": (False, False, fin)}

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
    res = [{"instance_id": i, "starts": {"empty": _start(0.0, ok(fin), [], 3, 0.9),
                                         "trace_f0": _start(0.05, ok(fin), un, 2, 0.9)}}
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
