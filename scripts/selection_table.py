#!/usr/bin/env python3
"""What a learner trained only on the abstaining grader's verdicts sees, per regime and run: a table
of the selection effect `scripts/analyze_dyn.py` computes (`selection_effect`) and writes to each
run's fidelity summary.

A grader that abstains gives a reward for some candidates and none for the rest. If abstaining
depends on whether the patch is correct, the candidates it answers hold correct patches in another
proportion than the candidates do: every verdict may be right and the reward still be tilted. Per
regime the table gives the share of correct candidates answered and of wrong ones answered, the
share of correct patches among all candidates and among those answered, their difference in
percentage points, and the coverage of wrong candidates over that of correct ones (1 when abstaining
does not depend on correctness). The intervals are analyze_dyn's, 95% and clustered by task: for the
two coverages `boot_ci` (a bootstrap that resamples tasks whole, widened to the exact interval that
takes each task as one trial), for the shift and the ratio `boot_stat` (the bootstrap alone; 2,000
resamples, seed 0). A run stopped by the timeout or the storm guard counts as one without a verdict.

usage: python scripts/selection_table.py LABEL=FIDELITY.json [LABEL=FIDELITY.json ...] [--regimes R,R,...]

e.g. python scripts/selection_table.py "development, frozen=results/devfrozen_fidelity.json"
     "held-out set 1=results/heldout_fidelity.json" "held-out set 2=results/heldout2_fidelity.json"
"""
import json
import math
import sys

# the regimes the README's table reports, then line grain and whole files
REGIMES = ["fp_base_funcs", "fp_both_funcs", "fp_both_funcs_nofacts", "fp_base", "fp_gold", "fp_both",
           "fp_base_files", "fp_gold_files", "control_full"]


def num(v, fmt="{:.1f}", signed=False):
    """``v`` formatted, with no sign on a value that rounds to zero (no "-0.0")."""
    s = fmt.format(v)
    if float(s) == 0:
        return fmt.format(0.0)
    return ("+" + s) if signed and v > 0 else s


def pct(x):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "–"
    return num(100 * x)


def ci(t, signed=False, scale=100.0, fmt="{:.1f}"):
    """``est [low, high]`` from analyze_dyn's (estimate, low, high)."""
    if not isinstance(t, (list, tuple)) or len(t) != 3 or any(v is None for v in t):
        return "–"
    est, lo, hi = (v * scale for v in t)
    if math.isnan(est):
        return "–"
    def f(v):
        return num(v, fmt, signed)
    if math.isnan(lo) or math.isnan(hi):
        return f(est)
    return f"{f(est)} [{f(lo)}, {f(hi)}]"


def rows(label, path, regimes):
    with open(path) as fh:
        regs = json.load(fh)["regimes"]
    out = []
    for name in regimes:
        r = regs.get(name)
        if not r:
            continue
        out.append("| {} | `{}` | {} | {} | {} | {} | {} | {} | {} |".format(
            label, name, r.get("n_answered", "–"), r.get("n_graded", "–"),
            ci(r.get("abstain_coverage_pos"), scale=100), ci(r.get("abstain_coverage_neg"), scale=100),
            pct((r.get("real_pass_rate") or [None])[0]), pct((r.get("answered_pass_rate") or [None])[0]),
            ci(r.get("answered_pass_shift"), signed=True) + " / " + ci(r.get("coverage_ratio_neg_to_pos"), scale=1, fmt="{:.2f}")))
    return out


def main(argv):
    args = argv[1:]
    regimes = REGIMES
    if "--regimes" in args:
        i = args.index("--regimes")
        regimes = args[i + 1].split(",")
        args = args[:i] + args[i + 2:]
    if not args or any("=" not in a for a in args):
        print(__doc__)
        return 2
    print("| run | regime | answered | graded | correct answered, % | wrong answered, % | correct among all, % "
          "| correct among answered, % | shift, points / wrong-to-correct coverage |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    for a in args:
        label, path = a.rsplit("=", 1)
        for line in rows(label, path, regimes):
            print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
