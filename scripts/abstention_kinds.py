#!/usr/bin/env python3
"""Why the abstaining grader gives no verdict: for each regime, the candidates it answers, and for the
rest the kinds of main-tier record their runs logged (`docs/soundness.md`), or the stop that ended them.
It says what a reconstruction lacked when it declined to grade: code a run reached that it did not have
(gap, stub), a name hidden code would bind (undef), a file or directory it does not know (datagap,
dirgap, pathgap), and so on.

It reads `scripts/dyn_run.py`'s results the way `scripts/recount_dyn.py` does, with its rules: the
tasks graded (stage done), the candidates with a real verdict (a real run not stopped, not reading the
real checkout, and the verdict most of its real runs gave), the regimes not left out of a task (a
degenerate or blind footprint), and a listing in the whole-repository control being no gap. Every
table counts those candidates, or the tasks that have one in the regime, so a task graded in which no
candidate has a real verdict (one whose candidates the real checkout could not take, say) counts in
none. A run's `hits` hold every record kind it logged and how often, so the counts below are
complete; a run can log several kinds, and is counted once under each.

Four tables, chosen with ``--tables`` (default ``kinds,ended``):

- ``kinds``: per regime, the candidates, how many it answered, and the kinds the abstained runs logged.
- ``ended``: how the abstained runs ended. A run in which no required test has an outcome stopped
  before any of them ran: at collection, at an import, or at the timeout. Its output's tags
  (``scripts/dyn_run.py``) say whether an import failed (``collect_error``, ``importerror``,
  ``modnotfound``). A run in which every required test has an outcome ran them all; the rest ran
  some of them.
- ``verdict``: the same candidates split by their real verdict (correct or wrong): how many each
  regime answered, and how many logged a gap (``gap`` or ``gap_out``). This is the selection effect
  of `results/selection_effect.md` seen through the records. Its shift (the share of correct patches
  among the candidates answered, minus their share among all, in points) is split in two. The part
  *between tasks* is the shift there would be if, within each task, the candidates answered held
  correct patches in the task's own proportion: it comes from which tasks are answered, and how
  much. The part *within tasks* is the rest: abstaining that depends on correctness inside a task.
- ``tasks``: per regime, the tasks graded that have a candidate with a real verdict there (the
  column "tasks graded"), those in which it answered any candidate, those with a correct and a wrong
  candidate, those in which it answered one of each, those in which it gave the real verdict on one
  of each (a correct candidate passed and a wrong one failed: an environment that can tell a fix
  from a failure, `results/task_yield.md`), and those in which it answered every candidate.

usage: python -I scripts/abstention_kinds.py OUT_DIR TASK_LIST [--regimes R,R,...]
           [--tables kinds,ended,verdict,tasks] [--json FILE]
"""
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from recount_dyn import MAIN, STOP_RC, allpass, is_stopped, majority, task_class, why_left_out  # noqa: E402

REGIMES = ["trace_f0", "trace_f0_facts", "trace_f1", "trace_s0", "trace_f0_files", "stitch_all", "stitch_files",
           "fp_base", "fp_gold", "fp_both", "fp_base+trace_f0", "fp_base_funcs", "fp_both_funcs",
           "fp_both_funcs_nofacts", "fp_base_files", "fp_gold_files", "control_full"]
IMPORT_TAGS = {"collect_error", "importerror", "modnotfound"}  # an import failed (dyn_run.py's tags)
GAP_KINDS = ("gap", "gap_out")
TABLES = ("kinds", "ended", "verdict", "tasks")


def truth_of(t: dict, req: list) -> dict:
    """The candidates of task ``t`` that have a real verdict, as recount_dyn decides it."""
    truth = {}
    rechecks = t.get("rechecks") or {}
    for c in t["candidates"]:
        h = c["hash"]
        rr = (t.get("real_runs") or {}).get(h)
        if c.get("rc") in STOP_RC and (rr is None or is_stopped(c.get("rc"), rr["status"], req)):
            continue
        if c.get("real_leak"):
            continue
        again = c.get("real_again")
        if again is None:
            again = next((x["real"][1:] for runs in rechecks.values() for hh, x in runs.items() if hh == h), [])
        if majority([c["real"]] + list(again)) != bool(c["real"]):
            continue
        truth[h] = bool(c["real"])
    return truth


def count(out_dir: str, task_list: str, regimes=REGIMES) -> dict:
    listed = [d if isinstance(d, str) else d["instance_id"] for d in json.load(open(task_list))]
    agg = {name: {"candidates": 0, "answered": 0, "abstained": 0, "stopped": 0, "stopped_only": 0,
                  "kinds": Counter(), "only_kind": Counter(), "combos": Counter(), "tasks": 0,
                  "tasks_all_abstained": 0,
                  # how the abstained runs ended
                  "none_ran": 0, "none_ran_import": 0, "none_ran_tasks": 0, "none_ran_gap": 0,
                  "all_ran": 0, "all_ran_passed_one": 0, "all_ran_tasks": 0, "some_ran": 0,
                  # sum over tasks of answered * correct / graded: the correct answered if abstaining
                  # did not depend on correctness within a task
                  "indep_correct_answered": 0.0,
                  # by real verdict, over every candidate graded
                  "correct": 0, "correct_answered": 0, "correct_gap": 0,
                  "wrong": 0, "wrong_answered": 0, "wrong_gap": 0,
                  # tasks: with a correct and a wrong candidate; with one of each answered; all answered
                  "tasks_both": 0, "tasks_both_answered": 0, "tasks_both_right": 0,
                  "tasks_all_answered": 0} for name in regimes}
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
        for name in regimes:
            reg = (t.get("regimes") or {}).get(name)
            if not reg or why_left_out(name, t):
                continue
            a = agg[name]
            complete = name == "control_full"
            answered_here = graded_here = none_ran_here = all_ran_here = 0
            have = {"correct": 0, "wrong": 0}
            answered_side = {"correct": 0, "wrong": 0}
            right_side = {"correct": 0, "wrong": 0}  # answered with the real verdict
            for h in truth:
                r = reg["runs"].get(h)
                if r is None:
                    continue
                graded_here += 1
                a["candidates"] += 1
                side = "correct" if truth[h] else "wrong"
                a[side] += 1
                have[side] += 1
                hits = r.get("hits") or {}
                kinds = sorted(k for k in MAIN if hits.get(k) and not (complete and k == "dirgap"))
                gap = any(k in kinds for k in GAP_KINDS)
                a[side + "_gap"] += int(gap)
                status = r.get("status") or {}
                stop = is_stopped(r.get("rc"), status, req)
                if not kinds and not stop:
                    a["answered"] += 1
                    a[side + "_answered"] += 1
                    answered_side[side] += 1
                    right_side[side] += int(allpass(status, req) == truth[h])
                    answered_here += 1
                    continue
                outcomes = [status.get(x, "MISSING") for x in req]
                if req and all(o == "MISSING" for o in outcomes):
                    a["none_ran"] += 1
                    a["none_ran_import"] += int(bool(IMPORT_TAGS & set(r.get("tags") or [])))
                    a["none_ran_gap"] += int(gap)
                    none_ran_here += 1
                elif req and all(o != "MISSING" for o in outcomes):
                    a["all_ran"] += 1
                    a["all_ran_passed_one"] += int(any(o == "PASSED" for o in outcomes))
                    all_ran_here += 1
                else:
                    a["some_ran"] += 1
                a["abstained"] += 1
                a["stopped"] += int(stop)
                a["stopped_only"] += int(stop and not kinds)
                for k in kinds:
                    a["kinds"][k] += 1
                if len(kinds) == 1:
                    a["only_kind"][kinds[0]] += 1
                a["combos"][" + ".join(kinds) if kinds else "(stopped)"] += 1
            if graded_here:
                a["tasks"] += 1
                a["tasks_all_abstained"] += int(answered_here == 0)
                a["none_ran_tasks"] += int(none_ran_here > 0)
                a["all_ran_tasks"] += int(all_ran_here > 0)
                both = have["correct"] > 0 and have["wrong"] > 0
                a["tasks_both"] += int(both)
                a["tasks_both_answered"] += int(both and answered_side["correct"] > 0 and answered_side["wrong"] > 0)
                a["tasks_both_right"] += int(both and right_side["correct"] > 0 and right_side["wrong"] > 0)
                a["tasks_all_answered"] += int(answered_here == graded_here)
                a["indep_correct_answered"] += answered_here * have["correct"] / graded_here
    return agg


def pct(k: int, n: int) -> str:
    return f"{100 * k / n:.0f}%" if n else "–"


def print_kinds(agg: dict, regimes: list) -> None:
    print("| regime | candidates | answered | abstained | runs logging each kind, of those abstained "
          "(that kind alone) | stopped |")
    print("|---|---:|---:|---:|---|---:|")
    for name in regimes:
        a = agg[name]
        if not a["candidates"]:
            continue
        n = a["abstained"]
        kinds = ", ".join(f"{k} {v} ({a['only_kind'][k]})" for k, v in a["kinds"].most_common())
        print(f"| `{name}` | {a['candidates']} | {a['answered']} ({pct(a['answered'], a['candidates'])}) "
              f"| {n} | {kinds or '–'} | {a['stopped']} |")


def print_ended(agg: dict, regimes: list) -> None:
    print("| regime | abstained | no required test ran (tasks) | of those, an import failed "
          "| of those, logged a gap | every required test ran (tasks) | of those, one or more passed "
          "| some ran |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|")
    for name in regimes:
        a = agg[name]
        if not a["abstained"]:
            continue
        n = a["abstained"]
        print(f"| `{name}` | {n} | {a['none_ran']} ({pct(a['none_ran'], n)}; {a['none_ran_tasks']}) "
              f"| {a['none_ran_import']} | {a['none_ran_gap']} "
              f"| {a['all_ran']} ({pct(a['all_ran'], n)}; {a['all_ran_tasks']}) | {a['all_ran_passed_one']} "
              f"| {a['some_ran']} |")


def shift_parts(a: dict):
    """(shift, between tasks, within tasks) in points, or None with no candidate answered."""
    n, k = a["candidates"], a["answered"]
    if not n or not k:
        return None
    p_all = a["correct"] / n
    p_ans = a["correct_answered"] / k
    p_ind = a["indep_correct_answered"] / k
    return 100 * (p_ans - p_all), 100 * (p_ind - p_all), 100 * (p_ans - p_ind)


def signed(x: float) -> str:
    s = f"{x:+.1f}"
    return s[1:] if s in ("+0.0", "-0.0") else s


def print_verdict(agg: dict, regimes: list) -> None:
    print("| regime | correct candidates | answered | logged a gap | wrong candidates | answered "
          "| logged a gap | shift, points: between tasks, within tasks |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|")
    for name in regimes:
        a = agg[name]
        if not a["candidates"]:
            continue
        c, w = a["correct"], a["wrong"]
        parts = shift_parts(a)
        sh = "–" if parts is None else f"{signed(parts[0])}: {signed(parts[1])}, {signed(parts[2])}"
        print(f"| `{name}` | {c} | {a['correct_answered']} ({pct(a['correct_answered'], c)}) "
              f"| {a['correct_gap']} ({pct(a['correct_gap'], c)}) | {w} "
              f"| {a['wrong_answered']} ({pct(a['wrong_answered'], w)}) | {a['wrong_gap']} ({pct(a['wrong_gap'], w)}) "
              f"| {sh} |")


def print_tasks(agg: dict, regimes: list) -> None:
    print("| regime | tasks graded | with any candidate answered | with a correct and a wrong candidate "
          "| of those, one of each answered | of those, the real verdict on one of each "
          "| with every candidate answered |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    for name in regimes:
        a = agg[name]
        if not a["tasks"]:
            continue
        n, both = a["tasks"], a["tasks_both"]
        anyv = n - a["tasks_all_abstained"]
        print(f"| `{name}` | {n} | {anyv} ({pct(anyv, n)}) | {both} "
              f"| {a['tasks_both_answered']} ({pct(a['tasks_both_answered'], both)}) "
              f"| {a['tasks_both_right']} ({pct(a['tasks_both_right'], both)}) "
              f"| {a['tasks_all_answered']} ({pct(a['tasks_all_answered'], n)}) |")


def main(argv: list) -> int:
    args = argv[1:]
    regimes = REGIMES
    out_json = None
    if "--regimes" in args:
        i = args.index("--regimes")
        regimes = args[i + 1].split(",")
        del args[i:i + 2]
    if "--json" in args:
        i = args.index("--json")
        out_json = args[i + 1]
        del args[i:i + 2]
    tables = ["kinds", "ended"]
    if "--tables" in args:
        i = args.index("--tables")
        tables = args[i + 1].split(",")
        del args[i:i + 2]
    if len(args) != 2 or not tables or any(t not in TABLES for t in tables):
        print(__doc__)
        return 2
    agg = count(args[0], args[1], regimes)
    printers = {"kinds": print_kinds, "ended": print_ended, "verdict": print_verdict, "tasks": print_tasks}
    for j, t in enumerate(tables):
        if j:
            print()
        printers[t](agg, regimes)
    if out_json:
        with open(out_json, "w") as fh:
            json.dump({k: {kk: (dict(vv) if isinstance(vv, Counter) else vv) for kk, vv in v.items()}
                       for k, v in agg.items()}, fh, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
