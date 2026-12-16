"""Analyze disclosure on demand (scripts/ask_run.py).

For each starting world (``empty``: only the tests; ``trace_f0``: one failed trace; ``stitch_all``:
every trace of the task), pooled over tasks:

* coverage: the share of runs (base, gold and every candidate) that got a verdict; a patch the
  reconstruction cannot take (``patchfail``) and a run stopped by the timeout or the storm guard
  before every required test had an outcome (``stopped``) get none;
* silent errors: verdicts that differ from the real repository's (every verdict ask_run gives
  comes from a run that logged no signal, so any error is silent);
* disclosure: the share of the repository's text bytes the reconstruction held when each verdict
  was given, and when the last one was; what was asked for beyond the start; rounds;

and, per task, what a trace is worth: the bytes and rounds a start from the trace saves over a
start from nothing.

Usage: python scripts/analyze_ask.py ASK_OUT RESULTS_JSON
"""
from __future__ import annotations

import glob
import json
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyze_dyn import exact_ci  # noqa: E402

STARTS = ("empty", "trace_f0", "stitch_all")


def med(xs):
    return statistics.median(xs) if xs else None


def summarize(results: list[dict]) -> dict:
    out: dict = {"tasks": len(results)}
    for name in STARTS:
        rows = [r["starts"][name] for r in results if name in r.get("starts", {})]
        if not rows:
            continue
        given = [v for s in rows for v in s["labels"].values()]
        total = sum(len(s["labels"]) + len(s["unresolved"]) for s in rows)
        wrong = sum(1 for v in given if v["verdict"] != v["real"])
        out[name] = {
            "tasks": len(rows), "runs": total, "verdicts": len(given),
            "coverage": exact_ci(len(given), total),
            "tasks_full_coverage": sum(1 for s in rows if not s["unresolved"]),
            "patchfail": sum(len(s.get("patchfail", {})) for s in rows),
            "stopped": sum(len(s.get("stopped", {})) for s in rows),
            "silent_errors": wrong, "silent_rate": exact_ci(wrong, len(given)),
            "silent_FA": sum(1 for v in given if v["verdict"] and not v["real"]),
            "silent_FR": sum(1 for v in given if v["real"] and not v["verdict"]),
            "start_frac_bytes_median": med([s["start"]["frac_bytes"] for s in rows]),
            "verdict_frac_bytes_median": med([v["frac_bytes"] for v in given]),
            "final_frac_bytes_median": med([s["final_frac_bytes"] for s in rows]),
            "asked_frac_bytes_median": med([s["final_frac_bytes"] - s["start"]["frac_bytes"] for s in rows]),
            "rounds_median": med([s["rounds"] for s in rows]),
            "facts_files_total": sum(s.get("facts_files", 0) for s in rows),
            "facts_frac_of_repo_median": med([r["starts"][name].get("facts_bytes", 0) / max(1, r.get("W_bytes", 0))
                                              for r in results if name in r.get("starts", {})]),
        }
    pairs = [r["starts"] for r in results if all(k in r.get("starts", {}) for k in ("empty", "trace_f0"))]
    full = [p for p in pairs if not p["empty"]["unresolved"] and not p["trace_f0"]["unresolved"]]
    if full:
        # among tasks both starts finished: what the trace saved
        out["trace_vs_empty"] = {
            "tasks_both_full": len(full),
            "asked_bytes_saved_median": med([p["empty"]["final_frac_bytes"]
                                             - (p["trace_f0"]["final_frac_bytes"] - p["trace_f0"]["start"]["frac_bytes"])
                                             for p in full]),
            "final_bytes_diff_median": med([p["trace_f0"]["final_frac_bytes"] - p["empty"]["final_frac_bytes"] for p in full]),
            "rounds_saved_median": med([p["empty"]["rounds"] - p["trace_f0"]["rounds"] for p in full]),
            "tasks_trace_needs_fewer_rounds": sum(1 for p in full if p["trace_f0"]["rounds"] < p["empty"]["rounds"]),
        }
    out["real_disagrees_with_audit"] = [r["instance_id"] for r in results if r.get("real_agrees_with_audit", 1.0) < 1.0]
    # labels without ground truth, left out of every start: the real checkout could not take the
    # patch, or its run there was stopped before every required test had an outcome
    out["real_not_applied"] = sum(len(r.get("not_applied", [])) for r in results)
    out["real_stopped"] = sum(len(r.get("real_stopped", [])) for r in results)
    return out


def main() -> None:
    ask_out, res_path = sys.argv[1], sys.argv[2]
    results = []
    for f in sorted(glob.glob(os.path.join(ask_out, "*.json"))):
        d = json.load(open(f))
        if "starts" in d:
            results.append(d)
    s = summarize(results)
    print(json.dumps(s, indent=1))
    with open(res_path, "w") as fh:
        json.dump(s, fh, indent=1)


if __name__ == "__main__":
    main()
