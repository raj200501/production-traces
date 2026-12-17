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

Given the reward-fidelity audit's results for the same tasks (DYN_OUT, dyn_run.py's output), it also
compares what each start disclosed with what the verifier footprint discloses (``fp_both_funcs``:
whole functions the tests execute on the base and the gold-patched repository, with static facts):
on the tasks a start gave every run a verdict in, the share of the repository's text it held when
it gave the last one, against the share that regime holds for the same task. Both count the bytes
of the disclosed lines of the repository's text files outside the verifier, over the bytes of all
of them (dyn_run's ``disclosure``). A task the audit did not finish, or that its analysis leaves out
of the regime (``analyze_dyn.left_out``: a degenerate footprint, or one blind to what C code read),
is not compared, and is counted.

The records of tasks no start was graded in are not summarized but listed (``not_summarized``): a
task whose process died before it finished (stage ``worker_died``: the same ask_run command runs it
again), one that stopped on an error, one skipped (the audit did not finish it). A task that stopped
on an error after some of its starts were graded is summarized with those, and listed
(``errors_with_starts``).

Usage: python scripts/analyze_ask.py ASK_OUT RESULTS_JSON [DYN_OUT]
"""
from __future__ import annotations

import glob
import json
import os
import statistics
import sys
from typing import Optional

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
    # patch, its run there was stopped before every required test had an outcome, or it read the
    # real checkout while it ran in a copy of it
    out["real_not_applied"] = sum(len(r.get("not_applied", [])) for r in results)
    out["real_stopped"] = sum(len(r.get("real_stopped", [])) for r in results)
    out["real_leak"] = sum(len(r.get("real_leak", {})) for r in results)
    return out


def not_summarized(records: list[dict]) -> dict:
    """The records ``summarize`` leaves out (no start graded), by what became of the task, and the
    summarized ones that stopped on an error after some of their starts."""
    out: dict[str, list] = {"worker_died": [], "errors": [], "skipped": [], "other": []}
    for d in records:
        if "starts" in d:
            continue
        if d.get("stage") == "worker_died":
            k = "worker_died"
        elif d.get("error"):
            k = "errors"
        elif d.get("skipped"):
            k = "skipped"
        else:
            k = "other"
        out[k].append(d.get("instance_id"))
    return {"tasks_attempted": len(records), "not_summarized": {k: sorted(v) for k, v in out.items()},
            "errors_with_starts": sorted(d.get("instance_id") for d in records if "starts" in d and d.get("error"))}


FOOTPRINT = "fp_both_funcs"


def footprint_comparison(results: list[dict], dyn_dir: str, regime: str = FOOTPRINT) -> dict:
    """For each start, on the tasks it gave every run a verdict in (no unresolved label), the share
    of the repository's text it held when it gave the last one (``final_frac_bytes``) against the
    share ``regime`` discloses for the same task in the audit's result (``DYN_OUT/<iid>.json``). A
    start that left a run without a verdict is not compared (``not_full``), nor is a task the audit
    did not finish or graded without the regime (``no_result``), or one its analysis leaves out of
    the regime (``left_out``)."""
    from analyze_dyn import left_out

    dyn: dict[str, Optional[dict]] = {}
    for r in results:
        p = os.path.join(dyn_dir, r["instance_id"] + ".json")
        try:
            with open(p) as fh:
                dyn[r["instance_id"]] = json.load(fh)
        except (OSError, ValueError):
            dyn[r["instance_id"]] = None
    out: dict = {"regime": regime}
    for name in STARTS:
        rows = [r for r in results if name in r.get("starts", {})]
        if not rows:
            continue
        pairs, skipped = [], {"not_full": 0, "no_result": 0, "left_out": 0}
        for r in rows:
            s = r["starts"][name]
            d = dyn.get(r["instance_id"])
            if s["unresolved"]:
                skipped["not_full"] += 1
            elif not d or d.get("stage") != "done" or regime not in (d.get("regimes") or {}):
                skipped["no_result"] += 1
            elif left_out(regime, d):
                skipped["left_out"] += 1
            else:
                pairs.append((s["final_frac_bytes"], d["regimes"][regime]["disclosure"]["frac_bytes"]))
        out[name] = {"tasks": len(pairs), **{f"skipped_{k}": v for k, v in skipped.items()},
                     "ask_frac_bytes_median": med([a for a, _ in pairs]),
                     "footprint_frac_bytes_median": med([b for _, b in pairs]),
                     "diff_median": med([a - b for a, b in pairs]),
                     "tasks_ask_less": sum(1 for a, b in pairs if a < b),
                     "tasks_ask_more": sum(1 for a, b in pairs if a > b)}
    return out


def main() -> None:
    ask_out, res_path = sys.argv[1], sys.argv[2]
    records = [json.load(open(f)) for f in sorted(glob.glob(os.path.join(ask_out, "*.json")))]
    s = summarize([d for d in records if "starts" in d])
    s.update(not_summarized(records))
    if len(sys.argv) > 3:
        s["footprint_comparison"] = footprint_comparison([d for d in records if "starts" in d], sys.argv[3])
    print(json.dumps(s, indent=1))
    with open(res_path, "w") as fh:
        json.dump(s, fh, indent=1)


if __name__ == "__main__":
    main()
