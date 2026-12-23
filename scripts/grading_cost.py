#!/usr/bin/env python3
"""What grading in a reconstruction costs: for each regime, the time of each candidate's run in the
reconstruction against the time of the same candidate's run in the real repository.

Both times are `scripts/dyn_run.py`'s `secs`: the pytest command alone, with the same interpreter,
environment and harness, timed by `ghostrepo/runner.py` from its start to its end (the parse of its
output and of the hit log included). The build of a reconstruction, made once per task and regime,
and the patch's application are not timed by dyn_run and are not counted. A run stopped by the
timeout or the storm guard counts with the time it took.

It reads the results the way `scripts/recount_dyn.py` does, with its rules: the tasks graded (stage
done), the candidates with a real verdict, the regimes not left out of a task (a degenerate or blind
footprint). For each regime it gives the runs; the median and the quartiles of the ratio (the run's
time over the real run's), over every run and over the runs the abstaining grader answers; the sum
of the answered runs' times over the sum of their real runs' times; and the median of the real runs'
times. A ratio is a run's own; its median is over runs, pooled over tasks.

usage: python -I scripts/grading_cost.py OUT_DIR TASK_LIST [--regimes R,R,...] [--json FILE]
"""
import json
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from abstention_kinds import REGIMES, truth_of  # noqa: E402
from recount_dyn import MAIN, is_stopped, task_class, why_left_out  # noqa: E402

FLOOR = 0.01  # a real run's time is rounded to hundredths of a second


def count(out_dir: str, task_list: str, regimes=REGIMES) -> dict:
    listed = [d if isinstance(d, str) else d["instance_id"] for d in json.load(open(task_list))]
    agg = {name: {"ratios": [], "answered_ratios": [], "real": [], "answered_secs": 0.0,
                  "answered_real_secs": 0.0, "stopped": 0, "tasks": 0} for name in regimes}
    for iid in listed:
        p = os.path.join(out_dir, iid + ".json")
        if not os.path.exists(p):
            continue
        with open(p) as fh:
            t = json.load(fh)
        if task_class(t) != "done":
            continue
        req = list(t["REQ_F2P"]) + list(t["REQ_P2P"])
        truth = truth_of(t, req)
        real_secs = {c["hash"]: c.get("secs") for c in t["candidates"]}
        for name in regimes:
            reg = (t.get("regimes") or {}).get(name)
            if not reg or why_left_out(name, t):
                continue
            a = agg[name]
            complete = name == "control_full"
            graded_here = 0
            for h in truth:
                r = reg["runs"].get(h)
                rs = real_secs.get(h)
                if r is None or r.get("secs") is None or rs is None:
                    continue
                graded_here += 1
                ratio = r["secs"] / max(rs, FLOOR)
                a["ratios"].append(ratio)
                a["real"].append(rs)
                hits = r.get("hits") or {}
                kinds = [k for k in MAIN if hits.get(k) and not (complete and k == "dirgap")]
                stop = is_stopped(r.get("rc"), r.get("status") or {}, req)
                a["stopped"] += int(stop)
                if not kinds and not stop:
                    a["answered_ratios"].append(ratio)
                    a["answered_secs"] += r["secs"]
                    a["answered_real_secs"] += rs
            a["tasks"] += int(graded_here > 0)
    return agg


def spread(xs: list) -> dict:
    if not xs:
        return {"n": 0}
    q = statistics.quantiles(xs, n=4, method="inclusive") if len(xs) > 1 else [xs[0]] * 3
    return {"n": len(xs), "median": statistics.median(xs), "q1": q[0], "q3": q[2]}


def summary(agg: dict) -> dict:
    out = {}
    for name, a in agg.items():
        if not a["ratios"]:
            continue
        out[name] = {"tasks": a["tasks"], "runs": len(a["ratios"]), "stopped": a["stopped"],
                     "ratio": spread(a["ratios"]), "answered_ratio": spread(a["answered_ratios"]),
                     "answered_time_over_real": (a["answered_secs"] / a["answered_real_secs"]
                                                 if a["answered_real_secs"] else None),
                     "real_secs": spread(a["real"])}
    return out


def fmt(s: dict) -> str:
    if not s.get("n"):
        return "–"
    return f"{s['median']:.2f} [{s['q1']:.2f}, {s['q3']:.2f}]"


def print_table(summ: dict) -> None:
    print("| regime | runs | stopped | time over the real run's: median [quartiles] | answered | "
          "answered: median [quartiles] | answered, total time over real | real run, s: median |")
    print("|---|---:|---:|---|---:|---|---:|---:|")
    for name, s in summ.items():
        tot = s["answered_time_over_real"]
        print(f"| `{name}` | {s['runs']:,} | {s['stopped']} | {fmt(s['ratio'])} | {s['answered_ratio']['n']:,} | "
              f"{fmt(s['answered_ratio'])} | {'–' if tot is None else f'{tot:.2f}'} | {s['real_secs']['median']:.2f} |")


def main(argv: list) -> int:
    args, regimes, json_out = [], REGIMES, None
    it = iter(argv)
    for x in it:
        if x == "--regimes":
            regimes = next(it).split(",")
        elif x == "--json":
            json_out = next(it)
        else:
            args.append(x)
    if len(args) != 2:
        print(__doc__)
        return 2
    summ = summary(count(args[0], args[1], regimes))
    print_table(summ)
    if json_out:
        with open(json_out, "w") as fh:
            json.dump(summ, fh, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
