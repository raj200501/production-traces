"""List the abstaining grader's silent errors in an audit: candidate runs whose verdict differs from the
real repository's while the run logged no main-tier signal. Also lists leaks (runs that touched the
real checkout) and tasks that did not finish.

One line per silent error: ``silentFR|silentFA TASK REGIME HASH hits= {...} fails= [...]``, then the
totals (candidates graded, abstentions, silent false rejects and accepts) and the count per task.

Usage: python scripts/dyn_silent.py OUT_DIR
"""
from __future__ import annotations

import collections
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ghostrepo.runner import SIGNAL_MAIN  # noqa: E402


def main() -> None:
    out = sys.argv[1]
    tot: collections.Counter = collections.Counter()
    per_task: collections.Counter = collections.Counter()
    for f in sorted(glob.glob(os.path.join(out, "*.json"))):
        t = json.load(open(f))
        if t.get("stage") != "done":
            print("NOT DONE", t["instance_id"], t.get("stage"), (t.get("error") or "")[-300:])
            continue
        req = t["REQ_F2P"] + t["REQ_P2P"]
        for name, reg in t["regimes"].items():
            runs = reg["runs"]
            for r in runs.values():
                if (r.get("hits") or {}).get("leak"):
                    tot["leak_runs"] += 1
                    print("LEAK", t["instance_id"], name, r.get("hit_examples"))
            for cand in t["candidates"]:
                h = cand["hash"]
                if h not in runs:
                    continue
                st = runs[h]["status"]
                verdict = all(st.get(x) == "PASSED" for x in req)
                # every directory of the complete control is complete: its listings are no gap (as analyze_dyn)
                signal = any((runs[h].get("hits") or {}).get(k) for k in SIGNAL_MAIN
                             if not (name == "control_full" and k == "dirgap"))
                tot["graded"] += 1
                tot["abstain"] += int(signal)
                if verdict != cand["real"] and not signal:
                    kind = "silentFA" if verdict else "silentFR"
                    tot[kind] += 1
                    per_task[t["instance_id"]] += 1
                    fails = [x for x in req if st.get(x) != "PASSED"][:3]
                    print(kind, t["instance_id"], name, h[:8], "hits=", runs[h].get("hits"), "fails=", fails)
    print(dict(tot))
    print("per task:", dict(per_task.most_common()))


if __name__ == "__main__":
    main()
