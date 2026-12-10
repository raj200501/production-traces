"""LLM-completed environments against ghosts of the same trace, and whether recall buys fidelity.

For every repository with an LLM fill graded by llmfill_grade.py (regime ``llm_fill_f0``) and the
reward-fidelity audit's real verdicts (dyn_run.py), on the same candidate patches:

* the filled environment, graded as a pipeline would (validated policy: keep the tests the gold
  patch passes in it, drop the environment if no kept FAIL_TO_PASS test fails on the base) and
  strictly. A complete fill has no gaps, so none of its verdicts carries a signal: every error it
  makes is silent;
* the ghost of the same trace (``trace_f0``) under the abstaining grader: its coverage and its
  silent errors.

Then: are the fill's errors fewer where the model recalled more of the repository verbatim
(llmfill_memo_summary.py)? Spearman correlation with a permutation test, and error rates above and
below the median recall. If they are, validating LLM completion on public repositories, which the
model has read, overstates how it would do on a private one.

Usage: python scripts/llmfill_fidelity.py AUDIT_OUT MEMO_JSON OUT_JSON FILL_OUT [FILL_OUT ...]
(several FILL_OUT directories are merged in order: a later one, a redo, wins)
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyze_dyn import exact_ci, grade, load, merge_extra  # noqa: E402


def ranks(x: np.ndarray) -> np.ndarray:
    """Ranks from 1, ties sharing their average rank."""
    order = np.argsort(x, kind="mergesort")
    r = np.empty(len(x))
    r[order] = np.arange(1, len(x) + 1)
    for v in np.unique(x):
        m = x == v
        if m.sum() > 1:
            r[m] = r[m].mean()
    return r


def spearman(x, y, n_perm: int = 10000, seed: int = 0) -> dict:
    """Spearman's rho and a two-sided permutation p-value (shuffling y)."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    if len(x) < 3 or np.ptp(x) == 0 or np.ptp(y) == 0:
        return {"n": int(len(x)), "rho": None, "p": None}
    rx, ry = ranks(x), ranks(y)

    def rho(a, b):
        return float(np.corrcoef(a, b)[0, 1])

    r0 = rho(rx, ry)
    rng = np.random.default_rng(seed)
    hits = sum(abs(rho(rx, rng.permutation(ry))) >= abs(r0) - 1e-12 for _ in range(n_perm))
    return {"n": int(len(x)), "rho": r0, "p": (hits + 1) / (n_perm + 1)}


def task_row(t: dict, recall: dict) -> dict | None:
    regs = t["regimes"]
    if "llm_fill_f0" not in regs or "trace_f0" not in regs:
        return None
    f, g = grade(t, regs["llm_fill_f0"]), grade(t, regs["trace_f0"])
    n = f["strict_P"] + f["strict_N"]
    if n == 0:
        return None
    rec = recall.get(t["instance_id"]) or {}
    return {
        "instance_id": t["instance_id"],
        "verdicts": n,
        "fill_valid": bool(f["valid_validated"]),
        "fill_strict_errors": f["strict_FP"] + f["strict_FN"],
        "fill_strict_FA": f["strict_FP"], "fill_strict_FR": f["strict_FN"],
        "fill_val_verdicts": f["val_P"] + f["val_N"],
        "fill_val_errors": f["val_FP"] + f["val_FN"],
        "fill_val_FA": f["val_FP"], "fill_val_FR": f["val_FN"],
        "fill_test_flips": f["test_flips"], "fill_tests_compared": f["tests_compared"],
        "fill_signalled_runs": f["abst_skip_P"] + f["abst_skip_N"],
        "ghost_strict_errors": g["strict_FP"] + g["strict_FN"],
        "ghost_answered": g["abst_P"] + g["abst_N"],
        "ghost_silent_errors": g["abst_FP"] + g["abst_FN"],
        "ghost_valid": bool(g["valid_validated"]),
        "recall_phrases": rec.get("recalled"), "unforced_phrases": rec.get("unforced"),
        "recall_defs": rec.get("defs_recalled"), "unforced_defs": rec.get("unforced_defs"),
    }


def summarize(rows: list[dict]) -> dict:
    def tot(k):
        return sum(r[k] for r in rows)

    n = tot("verdicts")
    s = {
        "tasks": len(rows), "verdicts": n,
        "fill_envs_valid": sum(r["fill_valid"] for r in rows),
        "fill_strict_error_rate": exact_ci(tot("fill_strict_errors"), n),
        "fill_strict_FA": tot("fill_strict_FA"), "fill_strict_FR": tot("fill_strict_FR"),
        "fill_val_error_rate": exact_ci(tot("fill_val_errors"), tot("fill_val_verdicts")),
        "fill_val_FA": tot("fill_val_FA"), "fill_val_FR": tot("fill_val_FR"),
        "fill_test_flip_rate": exact_ci(tot("fill_test_flips"), tot("fill_tests_compared")),
        "fill_signalled_runs": tot("fill_signalled_runs"),
        "ghost_coverage": exact_ci(tot("ghost_answered"), n),
        "ghost_silent_error_rate": exact_ci(tot("ghost_silent_errors"), tot("ghost_answered")),
        "ghost_strict_error_rate": exact_ci(tot("ghost_strict_errors"), n),
    }
    # does recall buy fidelity? per task, among tasks with enough phrases to estimate recall
    rr = [r for r in rows if (r["unforced_phrases"] or 0) >= 20]
    rec = [r["recall_phrases"] / r["unforced_phrases"] for r in rr]
    err = [r["fill_strict_errors"] / r["verdicts"] for r in rr]
    flips = [r["fill_test_flips"] / max(1, r["fill_tests_compared"]) for r in rr]
    s["recall_vs_strict_error"] = spearman(rec, err)
    s["recall_vs_test_flips"] = spearman(rec, flips)
    if rr:
        med = float(np.median(rec))
        hi = [r for r, x in zip(rr, rec) if x > med]
        lo = [r for r, x in zip(rr, rec) if x <= med]
        for name, grp in (("above_median_recall", hi), ("at_or_below_median_recall", lo)):
            v = sum(r["verdicts"] for r in grp)
            s[name] = {"tasks": len(grp), "verdicts": v,
                       "strict_error_rate": exact_ci(sum(r["fill_strict_errors"] for r in grp), v),
                       "envs_valid": sum(r["fill_valid"] for r in grp)}
        s["median_recall"] = med
    return s


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("audit_out")
    ap.add_argument("memo_json")
    ap.add_argument("out")
    ap.add_argument("fill_outs", nargs="+")
    a = ap.parse_args()
    tasks = [t for t in load(a.audit_out) if t.get("stage") == "done"]
    merged = merge_extra(tasks, a.fill_outs)
    recall = {r["instance_id"]: r for r in json.load(open(a.memo_json))["tasks"] if not r.get("unfinished")}
    rows = [r for r in (task_row(t, recall) for t in tasks) if r is not None]
    s = summarize(rows)
    s["fills_merged"] = merged
    print(json.dumps(s, indent=1))
    with open(a.out, "w") as fh:
        json.dump({"summary": s, "tasks": rows}, fh, indent=1)


if __name__ == "__main__":
    main()
