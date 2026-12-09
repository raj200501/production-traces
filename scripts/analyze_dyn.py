"""Analyze the reward-fidelity audit.

For every reconstruction regime: how much of the repository it discloses, whether it would pass
the usual environment validation (gold passes, base fails), and how its verdicts on real
candidate patches compare with the real repository's, under two grading policies:

* strict: a candidate passes iff every test that passes with the gold patch in the *real*
  environment passes in the reconstruction;
* validated: the pipeline-realistic policy. Tests are kept only if they pass with the gold patch
  *in the reconstruction*; the environment is discarded if no kept FAIL_TO_PASS test fails on the
  unpatched base; a candidate passes iff every kept test passes.

Usage: python scripts/analyze_dyn.py OUT_DIR RESULTS_JSON [--fig FIG_DIR] [--extra DIR ...]

``--extra`` merges regimes graded elsewhere on the same candidates (llmfill_grade.py output).
"""

from __future__ import annotations

import glob
import json
import os
import sys
from collections import Counter, defaultdict

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ghostrepo.runner import SIGNAL_ANY, SIGNAL_CORE, SIGNAL_MAIN  # noqa: E402

REGIME_ORDER = [
    "control_full", "trace_f0", "trace_f1", "trace_s0", "trace_f0_files", "stitch_all", "stitch_files",
    "fp_base", "fp_gold", "fp_both", "fp_base+trace_f0", "fp_base_funcs", "fp_both_funcs",
    "fp_base_files", "fp_gold_files", "llm_fill_f0",
]


def load(out_dir: str) -> list[dict]:
    return [json.load(open(f)) for f in sorted(glob.glob(os.path.join(out_dir, "*.json")))]


def boot_ci(per_task: list[tuple[float, float]], n: int = 2000, seed: int = 0) -> tuple[float, float, float]:
    """Ratio estimate sum(num)/sum(den) with a task-clustered bootstrap CI."""
    arr = np.array([x for x in per_task if x[1] > 0], dtype=float)
    if len(arr) == 0:
        return float("nan"), float("nan"), float("nan")
    est = arr[:, 0].sum() / arr[:, 1].sum()
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(arr), size=(n, len(arr)))
    num = arr[:, 0][idx].sum(1)
    den = arr[:, 1][idx].sum(1)
    bs = num / np.maximum(den, 1e-9)
    return float(est), float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))


def grade(task: dict, reg: dict) -> dict:
    """Per-task counts for one regime."""
    req = task["REQ_F2P"] + task["REQ_P2P"]
    f2p = set(task["REQ_F2P"])
    disc = set(task["discriminative"])
    runs = reg["runs"]
    gold = runs["gold"]["status"]
    base = runs["base"]["status"]
    ok_tests = [t for t in req if gold.get(t) == "PASSED"]
    discr_ghost = [t for t in ok_tests if t in f2p and base.get(t) != "PASSED"]
    valid_v = bool(discr_ghost)
    c = Counter()
    c["gold_pass_strict"] = int(runs["gold"]["verdict"])
    c["base_fail_strict"] = int(not runs["base"]["verdict"])
    c["valid_strict"] = int(runs["gold"]["verdict"] and not runs["base"]["verdict"])
    c["valid_validated"] = int(valid_v)
    c["kept_tests"] = len(ok_tests)
    c["req_tests"] = len(req)
    c["kept_disc"] = len([t for t in disc if t in ok_tests])
    c["n_disc"] = len(disc)
    # runs that touched the real checkout (must be zero: the harness forbids it and logs it)
    c["leak_runs"] = sum(1 for x in runs.values() if (x.get("hits") or {}).get("leak"))
    c["n_runs"] = len(runs)
    own = {s["hash"]: k for k, s in task.get("sources", {}).items()}
    for cand in task["candidates"]:
        h = cand["hash"]
        if h not in runs:
            continue
        real = cand["real"]
        st = runs[h]["status"]
        v_strict = all(st.get(t) == "PASSED" for t in req)
        pos = "P" if real else "N"
        c[f"strict_{pos}"] += 1
        c[f"strict_{'TP' if real and v_strict else 'FN' if real else 'FP' if v_strict else 'TN'}"] += 1
        if valid_v:
            v_val = all(st.get(t) == "PASSED" for t in ok_tests)
            c[f"val_{pos}"] += 1
            c[f"val_{'TP' if real and v_val else 'FN' if real else 'FP' if v_val else 'TN'}"] += 1
        # on-path: the patch written by the very trace the reconstruction came from
        tag = "own" if h in own and reg.get("_source") == own[h] else "other"
        c[f"{tag}_{pos}"] += 1
        c[f"{tag}_{'FN' if real and not v_strict else 'FP' if (not real and v_strict) else 'ok'}"] += 1
        if real and not v_strict:
            for tg in runs[h].get("tags", []) or ["none"]:
                c[f"fn_tag_{tg}"] += 1
        # abstaining grader: when the run touched anything the reconstruction does not know
        # (a gap, a stub module, a missing module of a package it has), return no reward
        # The core signal is executing a filled gap or importing a stub module: the run provably
        # reached code the reconstruction does not have. A failed import of a module that is
        # absent from the reconstruction ("nomodule") is also logged, but real repositories
        # fail such imports too (optional dependencies), so it is reported separately.
        hits = runs[h].get("hits") or {}
        # tiers defined in ghostrepo.runner: core (gap, stub); main, the grader's signal (+ names
        # a partial module lacks, names defined nowhere that a failing run looked up, reads of
        # data known only in part); any (+ failed imports under known packages, missing files)
        sig_core = any(hits.get(k) for k in SIGNAL_CORE)
        sig = any(hits.get(k) for k in SIGNAL_MAIN)
        sig_any = any(hits.get(k) for k in SIGNAL_ANY)
        if not v_strict:
            kind = "FR" if real else "TR"
            c[f"rej_sigany_{kind}"] += int(sig_any)
            c[f"rej_sigcore_{kind}"] += int(sig_core)
        if sig:
            c[f"abst_skip_{pos}"] += 1
        else:
            c[f"abst_{pos}"] += 1
            c[f"abst_{'TP' if real and v_strict else 'FN' if real else 'FP' if v_strict else 'TN'}"] += 1
        if not v_strict:  # triage: does the signal separate environment faults from wrong patches?
            kind = "FR" if real else "TR"
            c[f"rej_{kind}"] += 1
            c[f"rej_sig_{kind}"] += int(sig)
    return c


def merge_extra(tasks: list[dict], extra_dirs: list[str]) -> int:
    """Add regimes graded by other scripts (same candidates, same REQ) to the audited tasks."""
    by_id = {t["instance_id"]: t for t in tasks if t.get("stage") == "done"}
    n = 0
    for d in extra_dirs:
        for e in load(d):
            t = by_id.get(e.get("instance_id"))
            if t is None or {c["hash"] for c in e["candidates"]} != {c["hash"] for c in t["candidates"]}:
                continue
            if e.get("REQ_F2P") != t.get("REQ_F2P") or e.get("REQ_P2P") != t.get("REQ_P2P"):
                continue
            t["regimes"].update(e["regimes"])
            n += 1
    return n


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir")
    ap.add_argument("res_path")
    ap.add_argument("--fig")
    ap.add_argument("--extra", nargs="*", default=[])
    a = ap.parse_args()
    out_dir, res_path, fig_dir = a.out_dir, a.res_path, a.fig
    tasks = load(out_dir)
    n_merged = merge_extra(tasks, a.extra)
    stages = Counter(t.get("stage") for t in tasks)
    done = [t for t in tasks if t.get("stage") == "done"]
    errors = [t["instance_id"] for t in tasks if t.get("error")]
    summary: dict = {
        "n_tasks_attempted": len(tasks),
        "stages": dict(stages),
        "n_errors": len(errors),
        "n_valid_real": sum(1 for t in tasks if t.get("valid")),
        "n_done": len(done),
        "n_repos": len({t["repo"] for t in done}),
        "n_extra_merged": n_merged,
    }
    cands = [c for t in done for c in t["candidates"]]
    summary["n_candidates"] = len(cands)
    summary["n_candidates_real_pass"] = sum(c["real"] for c in cands)
    summary["real_vs_nebius_agreement"] = sum(c["real"] == c["nebius"] for c in cands) / max(1, len(cands))
    summary["tasks_full_agreement"] = sum(1 for t in done if t.get("nebius_agreement") == 1.0)

    regs: dict[str, dict] = {}
    for name in REGIME_ORDER:
        per = []
        for t in done:
            reg = t["regimes"].get(name)
            if reg is None:
                continue
            if name.startswith("trace_") and not name.endswith("_files"):
                reg = dict(reg, _source=name.split("_", 1)[1])
            elif name == "llm_fill_f0":
                reg = dict(reg, _source="f0")
            per.append((t, reg, grade(t, reg)))
        if not per:
            continue
        r: dict = {"n_tasks": len(per)}
        fr = [reg["disclosure"]["frac_bytes"] for _, reg, _ in per]
        r["disclosure_median"] = float(np.median(fr))
        r["disclosure_mean"] = float(np.mean(fr))
        r["disclosure_files_median"] = float(np.median([reg["disclosure"]["files"] for _, reg, _ in per]))
        for key in ("gold_pass_strict", "base_fail_strict", "valid_strict", "valid_validated"):
            r[key] = sum(c[key] for _, _, c in per) / len(per)
        r["kept_test_frac"] = sum(c["kept_tests"] for _, _, c in per) / max(1, sum(c["req_tests"] for _, _, c in per))
        r["leak_runs"] = sum(c["leak_runs"] for _, _, c in per)
        r["n_runs"] = sum(c["n_runs"] for _, _, c in per)
        # strict policy, all tasks
        r["strict_FR"] = boot_ci([(c["strict_FN"], c["strict_P"]) for _, _, c in per])
        r["strict_FA"] = boot_ci([(c["strict_FP"], c["strict_N"]) for _, _, c in per])
        r["strict_acc"] = boot_ci([(c["strict_TP"] + c["strict_TN"], c["strict_P"] + c["strict_N"]) for _, _, c in per])
        # strict policy, only environments that pass the usual validation
        vs = [c for _, _, c in per if c["valid_strict"]]
        r["strict_valid_envs"] = len(vs)
        r["strict_FR_on_valid_envs"] = boot_ci([(c["strict_FN"], c["strict_P"]) for c in vs])
        r["strict_FA_on_valid_envs"] = boot_ci([(c["strict_FP"], c["strict_N"]) for c in vs])
        # validated policy (tests filtered by the reconstruction's own gold run)
        vv = [c for _, _, c in per if c["valid_validated"]]
        r["validated_envs"] = len(vv)
        r["validated_FR"] = boot_ci([(c["val_FN"], c["val_P"]) for c in vv])
        r["validated_FA"] = boot_ci([(c["val_FP"], c["val_N"]) for c in vv])
        r["validated_tasks_with_FA"] = sum(1 for c in vv if c["val_FP"] > 0)
        # abstaining grader
        r["abstain_coverage_pos"] = boot_ci([(c["abst_P"], c["abst_P"] + c["abst_skip_P"]) for _, _, c in per])
        r["abstain_coverage_neg"] = boot_ci([(c["abst_N"], c["abst_N"] + c["abst_skip_N"]) for _, _, c in per])
        r["abstain_FR"] = boot_ci([(c["abst_FN"], c["abst_P"]) for _, _, c in per])
        r["abstain_FA"] = boot_ci([(c["abst_FP"], c["abst_N"]) for _, _, c in per])
        r["triage_recall"] = boot_ci([(c["rej_sig_FR"], c["rej_FR"]) for _, _, c in per])
        r["triage_false_alarm"] = boot_ci([(c["rej_sig_TR"], c["rej_TR"]) for _, _, c in per])
        r["triage_recall_any"] = boot_ci([(c["rej_sigany_FR"], c["rej_FR"]) for _, _, c in per])
        r["triage_recall_core"] = boot_ci([(c["rej_sigcore_FR"], c["rej_FR"]) for _, _, c in per])
        r["triage_false_alarm_core"] = boot_ci([(c["rej_sigcore_TR"], c["rej_TR"]) for _, _, c in per])
        r["triage_false_alarm_any"] = boot_ci([(c["rej_sigany_TR"], c["rej_TR"]) for _, _, c in per])
        r["n_false_rejects"] = sum(c["rej_FR"] for _, _, c in per)
        r["n_true_rejects"] = sum(c["rej_TR"] for _, _, c in per)
        # on-path vs off-path
        if name.startswith("trace_") and not name.endswith("_files"):
            r["own_patch_FR"] = boot_ci([(c["own_FN"], c["own_P"]) for _, _, c in per])
            r["own_patch_FA"] = boot_ci([(c["own_FP"], c["own_N"]) for _, _, c in per])
            r["other_patch_FR"] = boot_ci([(c["other_FN"], c["other_P"]) for _, _, c in per])
            r["other_patch_FA"] = boot_ci([(c["other_FP"], c["other_N"]) for _, _, c in per])
        tags = Counter()
        for _, _, c in per:
            for k, v in c.items():
                if k.startswith("fn_tag_"):
                    tags[k[7:]] += v
        r["false_reject_causes"] = dict(tags.most_common())
        regs[name] = r
    summary["regimes"] = regs
    summary["errors"] = errors[:20]
    with open(res_path, "w") as fh:
        json.dump(summary, fh, indent=1)

    def fmt(x):
        return f"{x[0]:.3f} [{x[1]:.3f},{x[2]:.3f}]" if isinstance(x, (list, tuple)) else f"{x:.3f}"

    print(json.dumps({k: v for k, v in summary.items() if k != "regimes"}, indent=1))
    hdr = f"{'regime':18s} {'n':>4s} {'disc':>6s} {'goldOK':>6s} {'validS':>6s} {'validV':>6s} {'keptT':>6s}  {'strict FR':>22s}  {'strict FA':>22s}  {'FR|validS':>22s}  {'val FR':>22s}  {'val FA':>22s}"
    print(hdr)
    for name, r in regs.items():
        print(f"{name:18s} {r['n_tasks']:4d} {r['disclosure_median']:6.3f} {r['gold_pass_strict']:6.2f} {r['valid_strict']:6.2f} "
              f"{r['valid_validated']:6.2f} {r['kept_test_frac']:6.2f}  {fmt(r['strict_FR']):>22s}  {fmt(r['strict_FA']):>22s}  "
              f"{fmt(r['strict_FR_on_valid_envs']):>22s}  {fmt(r['validated_FR']):>22s}  {fmt(r['validated_FA']):>22s}")
    print(f"{'regime':18s} {'cov+':>18s} {'cov-':>18s} {'abstain FR':>22s} {'abstain FA':>22s} {'triage recall':>22s} {'false alarm':>22s}")
    for name, r in regs.items():
        print(f"{name:18s} {fmt(r['abstain_coverage_pos']):>18s} {fmt(r['abstain_coverage_neg']):>18s} {fmt(r['abstain_FR']):>22s} "
              f"{fmt(r['abstain_FA']):>22s} {fmt(r['triage_recall']):>22s} {fmt(r['triage_false_alarm']):>22s}")
    print(f"{'regime':18s} {'recall core':>22s} {'f.alarm core':>22s} {'recall +undef':>22s} {'f.alarm +undef':>22s} {'recall any':>22s} {'f.alarm any':>22s}")
    for name, r in regs.items():
        print(f"{name:18s} {fmt(r['triage_recall_core']):>22s} {fmt(r['triage_false_alarm_core']):>22s} {fmt(r['triage_recall']):>22s} "
              f"{fmt(r['triage_false_alarm']):>22s} {fmt(r['triage_recall_any']):>22s} {fmt(r['triage_false_alarm_any']):>22s}")
    for name, r in regs.items():
        if "own_patch_FR" in r:
            print(f"{name}: own-patch FR {fmt(r['own_patch_FR'])} FA {fmt(r['own_patch_FA'])} | other FR {fmt(r['other_patch_FR'])} FA {fmt(r['other_patch_FA'])}")
    for name, r in regs.items():
        print(name, "FR causes:", r["false_reject_causes"])

    if fig_dir:
        os.makedirs(fig_dir, exist_ok=True)
        figure(regs, os.path.join(fig_dir, "reward_fidelity_frontier.png"))


def figure(regs: dict, path: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    for ax, key, title in ((axes[0], "strict_FR", "False rejects of correct patches"),
                           (axes[1], "validated_FA", "False accepts after gold validation")):
        for name, r in regs.items():
            x = r["disclosure_median"] * 100
            est, lo, hi = r[key]
            if est != est:
                continue
            color = "#555" if name == "control_full" else ("#c0392b" if name.startswith(("trace", "stitch")) else "#2471a3")
            ax.errorbar([x], [est * 100], yerr=[[max(0, (est - lo) * 100)], [max(0, (hi - est) * 100)]], fmt="o", color=color, capsize=3)
            ax.annotate(name, (x, est * 100), textcoords="offset points", xytext=(4, 4), fontsize=7)
        ax.set_xscale("symlog", linthresh=1)
        ax.set_xlabel("repository disclosed (median % of source bytes)")
        ax.set_ylabel("%")
        ax.set_title(title, fontsize=10)
        ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=160)


if __name__ == "__main__":
    main()
