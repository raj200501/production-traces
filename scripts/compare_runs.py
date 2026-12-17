"""Compare two audit runs of the same tasks regime by regime (e.g. before and after a harness fix).

For every task finished in both runs and every regime in both, counts candidates whose verdict
changed and the false rejects / false accepts under each run, plus gold/base verdict changes, and
the candidate runs each stopped by the timeout or the storm guard before every required test had
an outcome (a strict reject). A candidate whose real run was stopped that way, or read the real
checkout, in either has no real verdict there and is not compared (counted). Also shows the
interpreters the compared tasks ran on, and warns when they differ, or when a task's two environments
hold other distributions (dyn_run's ``dists``: another resolution of its dependencies, another pytest
say, can change a verdict by itself).

Usage: python scripts/compare_runs.py OUT_A OUT_B [--json OUT]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyze_dyn import interpreters, passed, real_leaked, real_stopped, stopped, warn_mixed_interpreters  # noqa: E402


def load(d: str) -> dict[str, dict]:
    out = {}
    for fn in sorted(os.listdir(d)):
        if fn.endswith(".json"):
            t = json.load(open(os.path.join(d, fn)))
            if t.get("stage") == "done":
                out[t["instance_id"]] = t
    return out


def other_dists(A: dict, B: dict, common: list) -> dict[str, list[str]]:
    """The compared tasks whose environments in the two runs hold other distributions, with what only
    one of them held ("a name==version" or "b name==version"). Results written before dyn_run recorded
    them (``dists``), and those that record none (``unlisted_dists``), are not compared here."""
    out = {}
    for i in common:
        da, db = set(A[i].get("dists") or ()), set(B[i].get("dists") or ())
        if da and db and da != db:
            out[i] = sorted("a " + d for d in da - db) + sorted("b " + d for d in db - da)
    return out


def unlisted_dists(A: dict, B: dict, common: list) -> dict[str, str]:
    """The compared tasks one of whose results records no distributions (``dists`` [], as dyn_run
    records an environment whose distributions could not be listed) while the other's lists some:
    whether the two environments differ is then unknown. Each maps to the side without them ("a" or
    "b"). A result without ``dists``, written before dyn_run recorded them, is not compared."""
    out = {}
    for i in common:
        a, b = A[i].get("dists"), B[i].get("dists")
        if a is not None and b is not None and bool(a) != bool(b):
            out[i] = "b" if a else "a"
    return out


def verdict(run: dict, req: list[str]) -> bool:
    """The strict verdict, as analyze_dyn gives it: every required test passed, and a patch the
    reconstruction refused (patchfail) fails, as does a run stopped before every required test had
    an outcome."""
    return passed(run, req)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--json")
    a = ap.parse_args()
    A, B = load(a.a), load(a.b)
    common = sorted(set(A) & set(B))
    pys = [interpreters([run[i] for i in common]) for run in (A, B)]
    print(f"interpreters: a {pys[0]}, b {pys[1]}")
    warn_mixed_interpreters(dict(Counter(pys[0]) + Counter(pys[1])), "the compared tasks")
    dists = other_dists(A, B, common)
    if dists:
        print(f"WARNING: {len(dists)} of the compared tasks ran in environments that hold other distributions "
              f"(what only a or b held): {dists}", file=sys.stderr)
    unlisted = unlisted_dists(A, B, common)
    if unlisted:
        print(f"WARNING: {len(unlisted)} of the compared tasks have a result whose environment's distributions "
              f"could not be listed, so whether the two environments differ is unknown (the side without them): "
              f"{unlisted}", file=sys.stderr)
    rows: dict[str, dict] = defaultdict(lambda: defaultdict(int))
    for iid in common:
        ta, tb = A[iid], B[iid]
        if {c["hash"] for c in ta["candidates"]} != {c["hash"] for c in tb["candidates"]}:
            rows["_"]["candidate_sets_differ"] += 1
            continue
        req_a = ta["REQ_F2P"] + ta["REQ_P2P"]
        req_b = tb["REQ_F2P"] + tb["REQ_P2P"]
        # a candidate whose real run was stopped, or read the real checkout, has no real verdict to
        # compare with
        halted = {c["hash"] for t in (ta, tb) for c in t["candidates"] if real_stopped(t, c)}
        cut = halted | {c["hash"] for t in (ta, tb) for c in t["candidates"] if real_leaked(c)}
        real = {c["hash"]: c["real"] for c in tb["candidates"] if c["hash"] not in cut}
        real_a = {c["hash"]: c["real"] for c in ta["candidates"] if c["hash"] not in cut}
        rows["_"]["tasks"] += 1
        rows["_"]["real_run_stopped"] += len(halted)
        if cut - halted:
            rows["_"]["real_run_leak"] += len(cut - halted)
        rows["_"]["real_verdict_changed"] += sum(real[h] != real_a[h] for h in real)
        for name in sorted(set(ta["regimes"]) & set(tb["regimes"])):
            ra, rb = ta["regimes"][name]["runs"], tb["regimes"][name]["runs"]
            r = rows[name]
            r["tasks"] += 1
            for lab in ("gold", "base"):
                if lab in ra and lab in rb:
                    r[f"{lab}_changed"] += verdict(ra[lab], req_a) != verdict(rb[lab], req_b)
            for h, is_real in real.items():
                if h not in ra or h not in rb:
                    continue
                va, vb = verdict(ra[h], req_a), verdict(rb[h], req_b)
                r["n"] += 1
                r["changed"] += va != vb
                # each run against its own real verdict (a flaky real test can differ between runs)
                ra_real = real_a[h]
                r["P"] += is_real
                r["P_a"] += ra_real
                r["FR_a"] += ra_real and not va
                r["FR_b"] += is_real and not vb
                r["FA_a"] += (not ra_real) and va
                r["FA_b"] += (not is_real) and vb
                r["leak_b"] += bool((rb[h].get("hits") or {}).get("leak"))
                r["stop_a"] += stopped(ra[h], req_a)
                r["stop_b"] += stopped(rb[h], req_b)
    print(f"tasks compared: {rows['_']['tasks']}  (real verdicts changed: {rows['_']['real_verdict_changed']},"
          f" candidate sets differ: {rows['_']['candidate_sets_differ']}, candidates not compared, their real run"
          f" stopped: {rows['_']['real_run_stopped']}"
          + (f", their real run read the real checkout: {rows['_']['real_run_leak']}" if rows["_"]["real_run_leak"]
             else "") + ")")
    print(f"{'regime':18s} {'tasks':>5s} {'cands':>5s} {'flip':>5s} {'FR a→b':>10s} {'FA a→b':>8s} {'gold±':>6s} {'base±':>6s} "
          f"{'leak_b':>6s} {'stop a→b':>9s}")
    for name, r in sorted(rows.items()):
        if name == "_":
            continue
        print(f"{name:18s} {r['tasks']:5d} {r['n']:5d} {r['changed']:5d} {r['FR_a']:4d}→{r['FR_b']:<4d} "
              f"{r['FA_a']:3d}→{r['FA_b']:<3d} {r['gold_changed']:6d} {r['base_changed']:6d} {r['leak_b']:6d} "
              f"{r['stop_a']:4d}→{r['stop_b']:<4d}")
    if a.json:
        with open(a.json, "w") as fh:
            json.dump({k: dict(v) for k, v in rows.items()}, fh, indent=1)


if __name__ == "__main__":
    main()
