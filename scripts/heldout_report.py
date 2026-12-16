"""The held-out run's primary measures, as fixed in results/heldout_protocol.md before the run.

Computed from a dyn_run.py output directory with the audit's own grading code
(scripts/analyze_dyn.py: same regimes, same exclusions, same signal tiers):

1. silent errors of the abstaining grader, pooled over every reconstruction regime (all regimes
   but the full-repository control), and in fp_both_funcs;
2. the abstaining grader's coverage in fp_both_funcs and in trace_f0;
3. the strict grader's false-reject rate in trace_f0;
4. wrong patches accepted by the validated pipeline in trace_f0.

A silent error is a verdict that differs from the real repository's in a run that logged no
main-tier signal. Rates per verdict carry exact (Clopper-Pearson) intervals; coverage and the
false-reject rate carry the audit's task-level bootstrap intervals. Several OUT_DIRs (for example
the development set and the held-out set) are reported side by side, with the interpreters their
tasks ran on (a warning when they differ). A task with a degenerate footprint (dyn_run's
footprint_degenerate) is left out of the regimes built from that footprint, as analyze_dyn leaves
it out, and counted.

Usage: python scripts/heldout_report.py OUT_DIR [OUT_DIR ...] [--json PATH]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze_dyn as A  # noqa: E402

PRIMARY = ("fp_both_funcs", "trace_f0")


def degenerate(done: list[dict]) -> dict[str, int]:
    """Per regime, the tasks left out because a footprint it is built from is degenerate (dyn_run's
    footprint_degenerate: the traced run was stopped or killed, or lost a required test's status,
    or its tests ran with nothing traced), as analyze_dyn.main counts them."""
    out: dict[str, int] = {}
    for name in A.REGIME_ORDER:
        n = sum(1 for t in done if name in t["regimes"]
                and A.fp_footprints(name) & set(t.get("footprint_degenerate") or []))
        if n:
            out[name] = n
    return out


def graded(done: list[dict]) -> dict[str, list]:
    """Per regime, the (task, regime, counts) triples analyze_dyn.main grades, with its exclusions
    (``degenerate`` counts those of degenerate footprints)."""
    out: dict[str, list] = {}
    for name in A.REGIME_ORDER:
        per = []
        for t in done:
            reg = t["regimes"].get(name)
            if reg is None:
                continue
            if A.fp_footprints(name) & set(t.get("footprint_degenerate") or []):
                continue
            if name.startswith("trace_") and not name.endswith("_files"):
                reg = dict(reg, _source=name.split("_")[1])
            elif name == "control_full":
                reg = dict(reg, _complete=True)
            per.append((t, reg, A.grade(t, reg)))
        if per:
            out[name] = per
    return out


def silent(per: list) -> dict:
    k = sum(c["abst_FN"] + c["abst_FP"] for _, _, c in per)
    n = sum(c["abst_P"] + c["abst_N"] for _, _, c in per)
    tasks = {t["instance_id"] for t, _, c in per if c["abst_FN"] + c["abst_FP"]}
    answered = {t["instance_id"] for t, _, c in per if c["abst_P"] + c["abst_N"]}
    return {"silent": k, "verdicts": n, "rate": A.exact_ci(k, n), "silent_FR": sum(c["abst_FN"] for _, _, c in per),
            "silent_FA": sum(c["abst_FP"] for _, _, c in per), "tasks_with_silent": sorted(tasks),
            "task_rate": A.exact_ci(len(tasks), len(answered))}


def report(out_dir: str) -> dict:
    tasks = A.load(out_dir)
    done = [t for t in tasks if t.get("stage") == "done"]
    stages = Counter(t.get("stage") for t in tasks)
    regs = graded(done)
    recon = [x for name, per in regs.items() if name != "control_full" for x in per]
    r: dict = {
        "out_dir": out_dir,
        "tasks": {"attempted": len(tasks), "done": len(done), "stages": dict(stages),
                  "errors": sorted(t["instance_id"] for t in tasks if t.get("error")),
                  "candidates": sum(len(t["candidates"]) for t in done),
                  "candidates_real_pass": sum(c["real"] for t in done for c in t["candidates"]),
                  "interpreters": A.interpreters(done),
                  # drawn, but the real checkout could not take the patch: no ground truth, not graded
                  "candidates_not_applied": sum(len(t.get("not_applied", ())) for t in done),
                  # per regime, the tasks whose regime was built from a degenerate footprint: left out
                  "excluded_degenerate_footprint": degenerate(done)},
        # 1. silent errors: every reconstruction regime pooled, then the primary footprint regime
        "silent_all_reconstructions": silent(recon),
        "silent_control_full": silent(regs.get("control_full", [])),
    }
    for name in PRIMARY:
        per = regs.get(name, [])
        g = {"n_tasks": len(per), "silent": silent(per),
             "n_excluded_degenerate_footprint": r["tasks"]["excluded_degenerate_footprint"].get(name, 0)}
        # 2. coverage: the share of candidate verdicts the abstaining grader gives
        g["coverage"] = A.boot_ci([(c["abst_P"] + c["abst_N"], c["strict_P"] + c["strict_N"]) for _, _, c in per])
        g["answered"] = sum(c["abst_P"] + c["abst_N"] for _, _, c in per)
        g["graded"] = sum(c["strict_P"] + c["strict_N"] for _, _, c in per)
        # 3. strict false rejects: real passing patches the reconstruction fails
        g["strict_FR"] = A.boot_ci([(c["strict_FN"], c["strict_P"]) for _, _, c in per])
        g["strict_FR_counts"] = [sum(c["strict_FN"] for _, _, c in per), sum(c["strict_P"] for _, _, c in per)]
        # 4. the validated pipeline: environments it keeps, wrong patches it accepts in them
        vv = [c for _, _, c in per if c["valid_validated"]]
        g["validated_envs"] = len(vv)
        g["validated_FA_counts"] = [sum(c["val_FP"] for c in vv), sum(c["val_N"] for c in vv)]
        g["validated_FA"] = A.exact_ci(*g["validated_FA_counts"])
        g["validated_tasks_with_FA"] = sum(1 for c in vv if c["val_FP"] > 0)
        r[name] = g
    return r


def fmt(x) -> str:
    return f"{x[0]:.4f} [{x[1]:.4f}, {x[2]:.4f}]"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dirs", nargs="+")
    ap.add_argument("--json")
    a = ap.parse_args()
    reps = [report(d) for d in a.out_dirs]
    A.warn_mixed_interpreters(dict(sum((Counter(r["tasks"]["interpreters"]) for r in reps), Counter())),
                              "the graded tasks")
    for r in reps:
        tk = r["tasks"]
        print(f"== {r['out_dir']}")
        print(f"tasks: {tk['done']} graded of {tk['attempted']} attempted {tk['stages']}; "
              f"{tk['candidates']} candidate patches ({tk['candidates_real_pass']} pass in the real repository; "
              f"{tk['candidates_not_applied']} more left out, the real checkout could not take them)")
        print(f"interpreters: {tk['interpreters']}")
        if tk["excluded_degenerate_footprint"]:
            print("tasks left out of a regime built from a degenerate footprint: "
                  + ", ".join(f"{k} {n}" for k, n in tk["excluded_degenerate_footprint"].items()))
        s = r["silent_all_reconstructions"]
        print(f"1. silent errors, all reconstruction regimes: {s['silent']}/{s['verdicts']} verdicts "
              f"(FR {s['silent_FR']}, FA {s['silent_FA']}) rate {fmt(s['rate'])}; "
              f"tasks with any {len(s['tasks_with_silent'])} {fmt(s['task_rate'])}")
        c = r["silent_control_full"]
        print(f"   control_full (the full repository): {c['silent']}/{c['verdicts']}")
        for name in PRIMARY:
            g = r[name]
            s = g["silent"]
            left_out = (f" ({g['n_excluded_degenerate_footprint']} more left out: a degenerate footprint)"
                        if g["n_excluded_degenerate_footprint"] else "")
            print(f"   {name}: {s['silent']}/{s['verdicts']} {fmt(s['rate'])} over {g['n_tasks']} tasks{left_out}")
        for name in PRIMARY:
            g = r[name]
            print(f"2. coverage {name}: {g['answered']}/{g['graded']} {fmt(g['coverage'])}")
        g = r["trace_f0"]
        print(f"3. strict false rejects trace_f0: {g['strict_FR_counts'][0]}/{g['strict_FR_counts'][1]} {fmt(g['strict_FR'])}")
        print(f"4. validated pipeline trace_f0: keeps {g['validated_envs']} environments; accepts "
              f"{g['validated_FA_counts'][0]}/{g['validated_FA_counts'][1]} wrong patches {fmt(g['validated_FA'])} "
              f"in {g['validated_tasks_with_FA']} tasks")
    if a.json:
        with open(a.json, "w") as fh:
            json.dump(reps if len(reps) > 1 else reps[0], fh, indent=1)


if __name__ == "__main__":
    main()
