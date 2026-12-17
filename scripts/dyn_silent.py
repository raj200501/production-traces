"""List the abstaining grader's silent errors in an audit: candidate runs whose verdict differs from the
real repository's while the run logged no main-tier signal, counted as scripts/analyze_dyn.py counts
them. Also lists leaks (runs that touched the real checkout; a leak is a main-tier record, so such a
run gives no verdict), candidate runs stopped by the timeout or the storm guard before every
required test had an outcome (no verdict either, whatever they logged), candidates whose real run
was stopped that way or read the real checkout (no real verdict, so graded nowhere) and tasks that
did not finish, and counts the candidates whose record holds no rc of their real run (graded:
whether it was stopped is not known).

One line per silent error: ``silentFR|silentFA TASK REGIME HASH hits= {...} fails= [...]``, with
``rechecks= {...}`` after it where dyn_run made the run and the candidate's real run again (every
verdict, the graded run's first, and the records of each run of the reconstruction). One that most
runs of the reconstruction did not give, while most gave the verdict most real runs gave, is no
silent error but a draw (``analyze_dyn.excused``): listed with ``nondeterministic`` in front if the
real verdict varied too (nondeterministic ground truth), ``draw`` if only the reconstruction's did
(a draw of the reconstruction), and counted apart. A candidate whose real runs did not mostly give
the verdict of the one graded has no real verdict (``analyze_dyn.real_unsettled``): listed once and
graded nowhere. A regime the analysis leaves out for a task (one built from a degenerate footprint
or, in results that record it, from one that could not see native reads: ``analyze_dyn.left_out``)
is not graded: its silent errors are listed with ``excluded`` in front and counted apart. Then the
totals (candidate runs graded; of those, abstentions on a main-tier signal and runs stopped; silent
false rejects and accepts) of the reconstruction regimes, which the held-out report pools, and of
the complete control apart, the draws, the candidates and runs left out, and the silent errors per
task in the reconstruction regimes.

Usage: python scripts/dyn_silent.py OUT_DIR
"""
from __future__ import annotations

import collections
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import analyze_dyn as A  # noqa: E402
from ghostrepo.runner import SIGNAL_MAIN  # noqa: E402

# what a line and a count call a quiet disagreement that proved a draw (analyze_dyn.excused)
DRAW = {"nondet": "nondeterministic", "draw": "draw"}


def draws(ex: collections.Counter) -> str:
    """The draws among the quiet disagreements of the runs left out, after their silent errors."""
    n = [f"{ex[what]} more {what}" for what in ("draw", "nondeterministic") if ex[what]]
    return f" ({', '.join(n)})" if n else ""


def main() -> None:
    out = sys.argv[1]
    tot = {"recon": collections.Counter(), "control": collections.Counter()}
    # by why the analysis leaves a regime out: "degenerate" or "atime" (analyze_dyn.left_out)
    excluded = {"degenerate": collections.Counter(), "atime": collections.Counter()}
    per_task: collections.Counter = collections.Counter()
    leaks = no_truth = real_leaks = unsettled = unrecorded = 0
    tasks = A.load(out)
    for t in tasks:
        if t.get("stage") != "done":
            print("NOT DONE", t["instance_id"], t.get("stage"), (t.get("error") or "")[-300:])
            continue
        req = t["REQ_F2P"] + t["REQ_P2P"]
        unrecorded += A.rc_unrecorded([t])
        for cand in t["candidates"]:
            if A.real_stopped(t, cand):
                no_truth += 1
                print("REAL STOPPED", t["instance_id"], cand["hash"][:8], "rc=", cand["rc"])
            elif A.real_leaked(cand):
                # its real run read the real checkout: what it ran or read there is not the patched copy
                real_leaks += 1
                print("REAL LEAK", t["instance_id"], cand["hash"][:8], "leak=", cand["real_leak"])
            elif A.real_unsettled(t, cand):
                unsettled += 1
                print("REAL UNSETTLED", t["instance_id"], cand["hash"][:8], "real=", A.real_verdicts(t, cand))
        for name, reg in t["regimes"].items():
            runs = reg["runs"]
            for label, r in runs.items():
                if (r.get("hits") or {}).get("leak"):
                    leaks += 1
                    # the run: gold, base or a candidate's patch hash
                    print("LEAK", t["instance_id"], name, label[:8], r.get("hit_examples"))
            skip = A.left_out(name, t)
            if skip:
                excluded[skip]["task-regimes"] += 1
            # quiet disagreements that proved draws when made again: not silent errors
            why = A.excused(t, name)
            again = (t.get("rechecks") or {}).get(name) or {}
            for cand in A.with_truth(t):
                h = cand["hash"]
                if h not in runs:
                    continue
                # a patch the reconstruction refused fails (and logged patchfail, a main-tier record)
                verdict = A.passed(runs[h], req)
                # every directory of the complete control is complete: its listings are no gap (as analyze_dyn)
                signal = A.has_signal(runs[h].get("hits"), SIGNAL_MAIN, complete=name == "control_full")
                # a run stopped by the timeout or the storm guard before every required test had an
                # outcome gives no verdict, whatever it logged
                cut = A.stopped(runs[h], req)
                silent = verdict != cand["real"] and not signal and not cut
                kind = "silentFA" if verdict else "silentFR"
                line = [kind, t["instance_id"], name, h[:8], "hits=", runs[h].get("hits"), "fails=",
                        [x for x in req if runs[h]["status"].get(x) != "PASSED"][:3]]
                if h in again:
                    line += ["rechecks=", again[h]]
                if silent and h in why:
                    line.insert(0, DRAW[why[h]])
                if skip:
                    excluded[skip]["candidate runs"] += 1
                    if silent:
                        excluded[skip][DRAW[why[h]] if h in why else "silent errors"] += 1
                        print("excluded", *line)
                    continue
                c = tot["control" if name == "control_full" else "recon"]
                c["graded"] += 1
                c["abstain"] += int(signal and not cut)
                c["stopped"] += int(cut)
                if cut:
                    print("STOPPED", t["instance_id"], name, h[:8], "rc=", runs[h]["rc"], "hits=", runs[h].get("hits"))
                if silent and h in why:
                    c[DRAW[why[h]]] += 1
                    print(*line)
                elif silent:
                    c[kind] += 1
                    if name != "control_full":
                        per_task[t["instance_id"]] += 1
                    print(*line)
    keys = ("graded", "abstain", "stopped", "silentFR", "silentFA")
    print("reconstruction regimes:", {k: tot["recon"][k] for k in keys})
    print("control_full:", {k: tot["control"][k] for k in keys})
    if A.rechecked(tasks):
        print("draws of the reconstruction (quiet disagreements whose reconstruction verdict alone varied when made "
              f"again, mostly giving the real one; not silent errors): reconstruction regimes {tot['recon']['draw']}, "
              f"control_full {tot['control']['draw']}")
        print("nondeterministic ground truth (quiet disagreements whose real verdict varied when made again, both "
              f"sides mostly giving the same; not silent errors): reconstruction regimes "
              f"{tot['recon']['nondeterministic']}, control_full {tot['control']['nondeterministic']}")
    ex = excluded["degenerate"]
    print(f"left out (degenerate footprint): {ex['task-regimes']} task-regimes, {ex['candidate runs']} "
          f"candidate runs, {ex['silent errors']} silent errors among them{draws(ex)}")
    if A.atime_recorded(tasks):
        ex = excluded["atime"]
        print(f"left out (a footprint that could not see native reads): {ex['task-regimes']} task-regimes, "
              f"{ex['candidate runs']} candidate runs, {ex['silent errors']} silent errors among them{draws(ex)}")
    print(f"left out (real run stopped, no real verdict): {no_truth} candidates")
    if real_leaks:
        print(f"left out (real run read the real checkout, no real verdict): {real_leaks} candidates")
    if A.rechecked(tasks):
        print(f"left out (real runs made again did not mostly give the verdict of the one graded, no real verdict): "
              f"{unsettled} candidates")
    print(f"rc of the real run not recorded (graded): {unrecorded} candidates")
    print("leak runs:", leaks)
    print("per task:", dict(per_task.most_common()))

if __name__ == "__main__":
    main()
