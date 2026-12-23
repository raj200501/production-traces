"""What checking each reconstruction with the task's reference runs would have kept: post hoc on the
three runs on frozen harnesses, and written before the third held-out set's results were read.

A pipeline that has a task's reference fix (the gold patch) can run it, and the unpatched code (the
base), in a reconstruction before it grades any candidate there; that needs nothing of the real
repository beyond what grading there already needs. The task was validated in the real repository:
the base fails the required tests and the gold patch passes them.

* The check drops a reconstruction (a task in a regime) if a reference run got a verdict from the
  abstaining grader (nothing logged at the main tier, not stopped) and it was the wrong one: the base
  passed, or the gold patch failed, with nothing logged.
* The strict check, as SWE-bench validates a task, keeps a reconstruction only if both reference runs
  got a verdict and both were right; it also drops one whose reference runs abstained.

Every candidate verdict in a dropped reconstruction becomes an abstention. By regime and over the 16
reconstruction regimes it prints the reconstructions (task-regime pairs), the candidate verdicts and
the silent errors (false rejects, false accepts) before either check and in what each keeps, the tasks
with a silent error of those with a verdict, and why the strict check dropped what it dropped.
Everything is counted as scripts/recount_dyn.py counts it: its rules for real verdicts, stopped runs,
left-out regimes and re-checked disagreements are imported from it, so the counts before the checks are
the reports'.

Usage: python -I scripts/reference_check.py OUT_DIR TASK_LIST [--json FILE]
"""
import json
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from abstention_kinds import truth_of  # noqa: E402
from recount_dyn import KNOWN_REGIMES, MAIN, allpass, excuse_of, is_stopped, task_class, why_left_out  # noqa: E402

RECON = [n for n in KNOWN_REGIMES if n != "control_full"]
SUFFIXES = ("", "_check", "_strict")
FIELDS = ("pairs", "candidates") + tuple(k + s for s in SUFFIXES for k in ("verdicts", "silent", "FR", "FA", "verdicts_P",
                                                                             "verdicts_N")) + ("pairs_check", "pairs_strict")


def view(r: dict, req: list):
    """(verdict, answered) of one run, as recount_dyn decides them."""
    hits = r.get("hits") or {}
    st = r.get("status") or {}
    logged = any(hits.get(k) for k in MAIN)
    stop = is_stopped(r.get("rc"), st, req)
    refused = bool(hits.get("patchfail"))
    return allpass(st, req) and not refused and not stop, not logged and not stop, stop


def why_dropped(runs: dict, req: list) -> str:
    """"" if the reconstruction passes the strict check, else why it does not."""
    why = []
    for lab, want in (("base", False), ("gold", True)):
        r = runs.get(lab)
        if r is None:
            why.append(f"no {lab} run")
            continue
        v, answered, stop = view(r, req)
        if stop:
            why.append(f"{lab} stopped")
        elif not answered:
            why.append(f"{lab} logged")
        elif v != want:
            why.append("base passed quietly" if lab == "base" else "gold failed quietly")
    return " + ".join(why)


def wrong_reference(runs: dict, req: list) -> bool:
    """A reference run got a verdict, and the wrong one (what the check drops)."""
    for lab, want in (("base", False), ("gold", True)):
        r = runs.get(lab)
        if r is not None:
            v, answered, _ = view(r, req)
            if answered and v != want:
                return True
    return False


def count(out_dir: str, task_list: str) -> dict:
    listed = [d if isinstance(d, str) else d["instance_id"] for d in json.load(open(task_list))]
    agg = {name: Counter() for name in RECON}
    reasons = {name: Counter() for name in RECON}
    silent_dropped = defaultdict(Counter)  # why the reconstructions holding a silent error were dropped
    tasks = {k + s: set() for s in SUFFIXES for k in ("verdict", "silent")}
    per_regime_tasks = {name: {k: set() for k in tasks} for name in RECON}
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
        rechecks = t.get("rechecks") or {}
        for name in RECON:
            reg = (t.get("regimes") or {}).get(name)
            if not reg or why_left_out(name, t):
                continue
            runs = reg["runs"]
            a = agg[name]
            drop = why_dropped(runs, req)
            loose_drop = wrong_reference(runs, req)
            a["pairs"] += 1
            a["pairs_strict"] += int(not drop)
            a["pairs_check"] += int(not loose_drop)
            if drop:
                reasons[name][drop] += 1
            here_silent = 0
            for h, real in truth.items():
                r = runs.get(h)
                if r is None:
                    continue
                a["candidates"] += 1
                v, answered, _ = view(r, req)
                if not answered:
                    continue
                side = "P" if real else "N"
                wrong = v != real and not excuse_of(rechecks.get(name, {}).get(h), False)
                for suffix in ("",) + (() if loose_drop else ("_check",)) + (() if drop else ("_strict",)):
                    a["verdicts" + suffix] += 1
                    a["verdicts_" + side + suffix] += 1
                    a["silent" + suffix] += int(wrong)
                    a[("FR" if real else "FA") + suffix] += int(wrong)
                    for key in ("verdict", "silent") if wrong else ("verdict",):
                        tasks[key + suffix].add(iid)
                        per_regime_tasks[name][key + suffix].add(iid)
                here_silent += int(wrong)
            if drop and here_silent:
                silent_dropped[name][drop] += here_silent
    out = {"regimes": {}, "pooled": Counter()}
    for name in RECON:
        row = {k: agg[name][k] for k in FIELDS}
        row.update({"tasks_" + k: len(v) for k, v in per_regime_tasks[name].items()})
        row["dropped_because"] = dict(reasons[name].most_common())
        row["silent_dropped_because"] = dict(silent_dropped[name].most_common())
        out["regimes"][name] = row
        out["pooled"].update({k: agg[name][k] for k in FIELDS})
    out["pooled"] = dict(out["pooled"], **{"tasks_" + k: len(v) for k, v in tasks.items()})
    return out


def pct(k: int, n: int) -> str:
    return f"{100 * k / n:.0f}%" if n else "–"


def table(res: dict) -> str:
    lines = ["| regime | reconstructions | verdicts; silent errors (false rejects, false accepts) "
             "| the check: reconstructions kept; verdicts kept; silent errors "
             "| the strict check: reconstructions kept; verdicts kept; silent errors |",
             "|---|---|---|---|---|"]
    rows = [(n, res["regimes"][n]) for n in RECON if res["regimes"][n]["pairs"]]
    rows.append(("all 16 reconstruction regimes", res["pooled"]))
    for name, r in rows:
        label = name if name.startswith("all ") else f"`{name}`"
        cells = [label, f"{r['pairs']:,}", f"{r['verdicts']:,}; {r['silent']} ({r['FR']}, {r['FA']})"]
        for s in ("_check", "_strict"):
            cells.append(f"{r['pairs' + s]:,}; {r['verdicts' + s]:,} ({pct(r['verdicts' + s], r['verdicts'])}); "
                         f"{r['silent' + s]} ({r['FR' + s]}, {r['FA' + s]})")
        lines.append("| " + " | ".join(cells) + " |")
    po = res["pooled"]
    lines.append("")
    lines.append(f"Tasks with a silent error, of those with a verdict: {po['tasks_silent']} of {po['tasks_verdict']} "
                 f"before the checks,\n{po['tasks_silent_check']} of {po['tasks_verdict_check']} after the check, "
                 f"{po['tasks_silent_strict']} of {po['tasks_verdict_strict']} after the strict check.")
    return "\n".join(lines)


def main(argv: list) -> int:
    args = list(argv)
    js = None
    if "--json" in args:
        i = args.index("--json")
        if i + 1 >= len(args):
            print(__doc__)
            return 2
        js = args[i + 1]
        del args[i:i + 2]
    if len(args) != 2:
        print(__doc__)
        return 2
    res = count(*args)
    print(table(res))
    print()
    print("Why the strict check dropped reconstructions, and (in brackets) the silent errors they held:")
    for name in RECON:
        r = res["regimes"][name]
        if r["dropped_because"]:
            print(f"  {name}: " + "; ".join(f"{k} {v}" + (f" [{r['silent_dropped_because'][k]}]"
                                                         if k in r["silent_dropped_because"] else "")
                                         for k, v in r["dropped_because"].items()))
    if js:
        with open(js, "w") as fh:
            json.dump(res, fh, indent=1, sort_keys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
