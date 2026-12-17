"""List the abstaining grader's silent errors in an audit: candidate runs whose verdict differs from the
real repository's while the run logged no main-tier signal, counted as scripts/analyze_dyn.py counts
them. Also lists leaks (runs that touched the real checkout; a leak is a main-tier record, so such a
run gives no verdict), candidate runs stopped by the timeout or the storm guard before every
required test had an outcome (no verdict either, whatever they logged), candidates whose real run
was stopped that way or read the real checkout (no real verdict, so graded nowhere) and tasks that
did not finish, and counts the candidates whose record holds no rc of their real run (graded:
whether it was stopped is not known).

One line per silent error: ``silentFR|silentFA TASK REGIME HASH hits= {...} fails= [...]``. A regime
the analysis leaves out for a task (one built from a degenerate footprint, ``analyze_dyn.left_out``)
is not graded: its silent errors are listed with ``excluded`` in front and counted apart. Then the
totals (candidate runs graded; of those, abstentions on a main-tier signal and runs stopped; silent
false rejects and accepts) of the reconstruction regimes, which the held-out report pools, and of
the complete control apart, the runs left out, and the silent errors per task in the reconstruction
regimes.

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


def main() -> None:
    out = sys.argv[1]
    tot = {"recon": collections.Counter(), "control": collections.Counter()}
    excluded: collections.Counter = collections.Counter()
    per_task: collections.Counter = collections.Counter()
    leaks = no_truth = real_leaks = unrecorded = 0
    for t in A.load(out):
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
        for name, reg in t["regimes"].items():
            runs = reg["runs"]
            for label, r in runs.items():
                if (r.get("hits") or {}).get("leak"):
                    leaks += 1
                    # the run: gold, base or a candidate's patch hash
                    print("LEAK", t["instance_id"], name, label[:8], r.get("hit_examples"))
            skip = A.left_out(name, t)
            excluded["task-regimes"] += int(skip)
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
                if skip:
                    excluded["candidate runs"] += 1
                    if silent:
                        excluded["silent errors"] += 1
                        print("excluded", *line)
                    continue
                c = tot["control" if name == "control_full" else "recon"]
                c["graded"] += 1
                c["abstain"] += int(signal and not cut)
                c["stopped"] += int(cut)
                if cut:
                    print("STOPPED", t["instance_id"], name, h[:8], "rc=", runs[h]["rc"], "hits=", runs[h].get("hits"))
                if silent:
                    c[kind] += 1
                    if name != "control_full":
                        per_task[t["instance_id"]] += 1
                    print(*line)
    keys = ("graded", "abstain", "stopped", "silentFR", "silentFA")
    print("reconstruction regimes:", {k: tot["recon"][k] for k in keys})
    print("control_full:", {k: tot["control"][k] for k in keys})
    print(f"left out (degenerate footprint): {excluded['task-regimes']} task-regimes, {excluded['candidate runs']} "
          f"candidate runs, {excluded['silent errors']} silent errors among them")
    print(f"left out (real run stopped, no real verdict): {no_truth} candidates")
    if real_leaks:
        print(f"left out (real run read the real checkout, no real verdict): {real_leaks} candidates")
    print(f"rc of the real run not recorded (graded): {unrecorded} candidates")
    print("leak runs:", leaks)
    print("per task:", dict(per_task.most_common()))

if __name__ == "__main__":
    main()
