"""Markdown table of the reward-fidelity audit for the README, from analyze_dyn.py's results JSON.

Columns: how much Python source the regime discloses (median over tasks), what a grader that never
abstains gets wrong (strict false rejects and false accepts, task-clustered 95% intervals), how many
environments a pipeline without ground truth would keep and how often those accept a wrong patch,
and the abstaining grader: the share of candidates it gives a verdict and its silent errors.

Usage: python scripts/dyn_table.py RESULTS_JSON [REGIME ...]
"""
from __future__ import annotations

import json
import sys

DEFAULT = ["control_full", "trace_f0", "trace_f0_facts", "trace_f1", "trace_s0", "trace_f0_files", "stitch_all",
           "stitch_files", "fp_base", "fp_gold", "fp_both", "fp_base+trace_f0", "fp_base_funcs", "fp_both_funcs",
           "fp_both_funcs_nofacts", "fp_base_files", "fp_gold_files", "llm_fill_f0"]


def pct(x, nd=0) -> str:
    return "n/a" if x != x else f"{100 * x:.{nd}f}%"


def ci(v, nd=0) -> str:
    est, lo, hi = v
    if est != est:
        return "n/a"
    if 0 < est < 0.005 or 0 < hi < 0.01:
        nd = max(nd, 1)  # a rate or an interval below one percent would round to "0%" ("0% (0-0)")
    return f"{100 * est:.{nd}f}% ({100 * lo:.{nd}f}-{100 * hi:.{nd}f})"


def main() -> None:
    res = json.load(open(sys.argv[1]))
    regs = res["regimes"]
    names = [n for n in (sys.argv[2:] or DEFAULT) if n in regs]
    print("| regime | tasks | Python source disclosed (median) | strict: correct patches rejected | strict: wrong "
          "patches accepted | validated pipeline: envs kept, wrong accepts | abstaining: candidates with a verdict "
          "| abstaining: silent errors / verdicts |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|")
    for n in names:
        r = regs[n]
        # results written before analyze_dyn counted runs stopped by the timeout or the storm guard
        # apart have no n_answered: every candidate run they left unanswered was an abstention
        given = r.get("n_answered", r["n_graded"] - r["n_abstained"])
        silent = r["n_silent_FR"] + r["n_silent_FA"]
        kept = f"{r['validated_envs']}/{r['n_tasks']}, {ci(r['validated_FA'])}"
        print(f"| `{n}` | {r['n_tasks']} | {pct(r['disclosure_py_median'], 1)} | {ci(r['strict_FR'])} | "
              f"{ci(r['strict_FA'])} | {kept} | {ci(r['abstain_coverage'])} | **{silent}** / {given:,} |")
    print()
    print(f"{res['n_done']} tasks graded, {res['n_candidates']} candidate patches "
          f"({res['n_candidates_real_pass']} pass in the real repository).")


if __name__ == "__main__":
    main()
