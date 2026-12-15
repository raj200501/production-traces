"""Analyze the reward-fidelity audit.

For every reconstruction regime: how much of the repository it discloses, whether it would pass
the usual environment validation (gold passes, base fails), and how its verdicts on real
candidate patches compare with the real repository's, under three grading policies:

* strict: a candidate passes iff every test that passes with the gold patch in the *real*
  environment passes in the reconstruction;
* validated: the pipeline-realistic policy. Tests are kept only if they pass with the gold patch
  *in the reconstruction*; the environment is discarded if no kept FAIL_TO_PASS test fails on the
  unpatched base; a candidate passes iff every kept test passes;
* abstaining: strict, except that a run that logged a main-tier signal (it reached something the
  reconstruction does not know) returns no verdict. A *silent error* is a verdict that differs
  from the real repository's in a run that logged no such signal.

It also counts the interpreters the graded tasks ran on (``task_interpreters``) and warns when there
is more than one.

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
    "control_full", "trace_f0", "trace_f0_facts", "trace_f1", "trace_s0", "trace_f0_files", "stitch_all", "stitch_files",
    "fp_base", "fp_gold", "fp_both", "fp_base+trace_f0", "fp_base_funcs", "fp_both_funcs", "fp_both_funcs_nofacts",
    "fp_base_files", "fp_gold_files", "llm_fill_f0",
]


def load(out_dir: str) -> list[dict]:
    return [json.load(open(f)) for f in sorted(glob.glob(os.path.join(out_dir, "*.json")))]


def interpreters(tasks: list[dict]) -> dict[str, int]:
    """How many tasks ran on each interpreter: dyn_run records its version in a task's result
    (``python``); results written before it did are "unrecorded"."""
    return dict(Counter(t.get("python") or "unrecorded" for t in tasks))


def warn_mixed_interpreters(counts: dict[str, int], what: str) -> None:
    """Say so when tasks ran on different interpreters: that alone can change a verdict."""
    seen = sorted(set(counts) - {"unrecorded"})
    if len(seen) > 1:
        print(f"WARNING: {what} ran on {len(seen)} interpreters (see GHOST_PY): "
              + "; ".join(f"{counts[v]} on {v}" for v in seen), file=sys.stderr)


def exact_ci(k: int, n: int, alpha: float = 0.05) -> tuple[float, float, float]:
    """Clopper-Pearson interval for k events in n independent trials."""
    if n <= 0:
        return float("nan"), float("nan"), float("nan")
    from scipy.stats import beta

    lo = 0.0 if k == 0 else float(beta.ppf(alpha / 2, k, n - k + 1))
    hi = 1.0 if k == n else float(beta.ppf(1 - alpha / 2, k + 1, n - k))
    return k / n, lo, hi


def boot_ci(per_task: list[tuple[float, float]], n: int = 2000, seed: int = 0) -> tuple[float, float, float]:
    """Ratio estimate sum(num)/sum(den) with a task-clustered bootstrap CI.

    When no task has an event (or every unit is one), every resample gives the same ratio and the
    bootstrap interval has zero width. The interval is then the exact one for the number of tasks
    (each task one trial, so units within a task count once): conservative, never zero width."""
    arr = np.array([x for x in per_task if x[1] > 0], dtype=float)
    if len(arr) == 0:
        return float("nan"), float("nan"), float("nan")
    est = arr[:, 0].sum() / arr[:, 1].sum()
    if arr[:, 0].sum() == 0 or np.all(arr[:, 0] == arr[:, 1]):
        _, lo, hi = exact_ci(0 if arr[:, 0].sum() == 0 else len(arr), len(arr))
        return float(est), lo, hi
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(arr), size=(n, len(arr)))
    num = arr[:, 0][idx].sum(1)
    den = arr[:, 1][idx].sum(1)
    bs = num / np.maximum(den, 1e-9)
    return float(est), float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))


def fp_footprints(name: str) -> set[str]:
    """The verifier footprints (dyn_run's labels) a footprint regime is built from."""
    if not name.startswith("fp_"):
        return set()
    grain = "_funcs" if "_funcs" in name else ""
    body = name[3:].split("+")[0].replace("_funcs", "").replace("_files", "").replace("_nofacts", "")
    return {lab + grain for lab in {"base": ["base"], "gold": ["gold"], "both": ["base", "gold"]}[body]}


def boot_stat(rows, f, n: int = 2000, seed: int = 0) -> tuple[float, float, float]:
    """``f`` of the per-task count vectors summed over tasks, with a task-clustered bootstrap CI.
    Resamples on which ``f`` is undefined (nan) are left out of the interval."""
    rows = np.asarray(rows, dtype=float)
    if rows.size == 0:
        return float("nan"), float("nan"), float("nan")
    est = float(f(rows.sum(0)))
    rng = np.random.default_rng(seed)
    sums = rows[rng.integers(0, len(rows), size=(n, len(rows)))].sum(1)
    vals = np.array([f(x) for x in sums], dtype=float)
    vals = vals[np.isfinite(vals)]
    if len(vals) == 0:
        return est, float("nan"), float("nan")
    return est, float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))


def _ratio(a: float, b: float) -> float:
    return a / b if b > 0 else float("nan")


def selection_effect(cs: list) -> dict:
    """What a learner sees if it trains only on the abstaining grader's verdicts. Every verdict it
    gets may be right and the reward still be biased: if wrong patches reach code a trace never
    showed more often than right ones, they abstain more, and correct patches make up more of the
    graded runs than of the runs. Per regime: the share of correct candidates among all and among
    those given a verdict, their difference, and the coverage of wrong candidates relative to that
    of correct ones (1 when abstaining does not depend on correctness)."""
    rows = [[c["abst_P"], c["abst_skip_P"], c["abst_N"], c["abst_skip_N"]] for c in cs]
    real = lambda x: _ratio(x[0] + x[1], x.sum())  # noqa: E731
    answered = lambda x: _ratio(x[0], x[0] + x[2])  # noqa: E731
    return {"real_pass_rate": boot_stat(rows, real),
            "answered_pass_rate": boot_stat(rows, answered),
            "answered_pass_shift": boot_stat(rows, lambda x: answered(x) - real(x)),
            "coverage_ratio_neg_to_pos": boot_stat(
                rows, lambda x: _ratio(_ratio(x[2], x[2] + x[3]), _ratio(x[0], x[0] + x[1])))}


def grade(task: dict, reg: dict) -> dict:
    """Per-task counts for one regime."""
    req = task["REQ_F2P"] + task["REQ_P2P"]
    f2p = set(task["REQ_F2P"])
    # in the control every file is present, so every directory is complete: a listing there is no
    # gap. The audit did not mark them complete; the log only notes listings and changes no run,
    # so leaving its "dirgap" notes out is what marking them would have given
    not_gaps = {"dirgap"} if reg.get("_complete") else set()

    def signal(hits: dict, tier) -> bool:
        return any((hits or {}).get(k) for k in tier if k not in not_gaps)

    disc = set(task["discriminative"])
    runs = reg["runs"]
    gold = runs["gold"]["status"]
    base = runs["base"]["status"]
    # the validated grader keeps the tests the reconstruction's gold run passes: none if the
    # reconstruction could not take the gold patch, since what ran was not the gold program
    gold_taken = not (runs["gold"].get("hits") or {}).get("patchfail")
    ok_tests = [t for t in req if gold.get(t) == "PASSED"] if gold_taken else []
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
    # every graded run, not only candidates: the reconstruction's gold and base runs too (the real
    # gold passes every required test by construction; the real base fails one)
    real_status = {"gold": task["real_gold"]["status"], "base": task["real_base"]["status"]}
    real_status.update({h: x["status"] for h, x in task.get("real_runs", {}).items()})
    for lab in ("gold", "base"):
        sig = signal(runs[lab].get("hits"), SIGNAL_MAIN)
        if bool(runs[lab]["verdict"]) != all(real_status[lab].get(t) == "PASSED" for t in req):
            c[f"{lab}_wrong"] += 1
            c[f"{lab}_wrong_silent"] += int(not sig)
    # per test: an outcome that differs from the real run's, in a run that logged no signal. A
    # verdict can agree while tests disagree (a candidate failing for another reason), and a test
    # flip is what a per-test reward (or a training signal built from test names) would inherit.
    for h, x in runs.items():
        rs = real_status.get(h)
        if rs is None:
            continue
        sig = signal(x.get("hits"), SIGNAL_MAIN)
        for t in req:
            flip = (x["status"].get(t) == "PASSED") != (rs.get(t) == "PASSED")
            c["tests_compared"] += 1
            c["test_flips"] += int(flip)
            if not sig:
                c["tests_unsignalled"] += 1
                c["test_flips_silent"] += int(flip)
    # a patch two source traces both wrote is "own" for each of them
    own: dict[str, set[str]] = defaultdict(set)
    for k, src in task.get("sources", {}).items():
        own[src["hash"]].add(k)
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
        tag = "own" if reg.get("_source") in own.get(h, ()) else "other"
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
        sig_core = signal(hits, SIGNAL_CORE)
        sig = signal(hits, SIGNAL_MAIN)
        sig_any = signal(hits, SIGNAL_ANY)
        if not v_strict:
            kind = "FR" if real else "TR"
            c[f"rej_sigany_{kind}"] += int(sig_any)
            c[f"rej_sigcore_{kind}"] += int(sig_core)
        if sig:
            c[f"abst_skip_{pos}"] += 1
        else:
            c[f"abst_{pos}"] += 1
            c[f"abst_{'TP' if real and v_strict else 'FN' if real else 'FP' if v_strict else 'TN'}"] += 1
        # the same grader abstaining on every logged signal (any tier): it also abstains where a
        # module or file nobody disclosed was missing, which A2 assumes does not exist
        if sig_any:
            c[f"absany_skip_{pos}"] += 1
        else:
            c[f"absany_{pos}"] += 1
            c[f"absany_{'TP' if real and v_strict else 'FN' if real else 'FP' if v_strict else 'TN'}"] += 1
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
        "task_interpreters": interpreters(done),
    }
    warn_mixed_interpreters(summary["task_interpreters"], "the graded tasks")
    cands = [c for t in done for c in t["candidates"]]
    summary["n_candidates"] = len(cands)
    # drawn, but the real checkout could not take the patch: no ground truth, graded nowhere
    summary["n_candidates_not_applied"] = sum(len(t.get("not_applied", ())) for t in done)
    summary["n_candidates_real_pass"] = sum(c["real"] for c in cands)
    summary["real_vs_nebius_agreement"] = sum(c["real"] == c["nebius"] for c in cands) / max(1, len(cands))
    summary["tasks_full_agreement"] = sum(1 for t in done if t.get("nebius_agreement") == 1.0)

    regs: dict[str, dict] = {}
    for name in REGIME_ORDER:
        per = []
        n_degenerate = 0
        for t in done:
            reg = t["regimes"].get(name)
            if reg is None:
                continue
            # a footprint whose tests ran while the tracer saw nothing says nothing about what the
            # tests need: leave those tasks out of the regimes built from it (and count them)
            if fp_footprints(name) & set(t.get("footprint_degenerate") or []):
                n_degenerate += 1
                continue
            if name.startswith("trace_") and not name.endswith("_files"):
                reg = dict(reg, _source=name.split("_")[1])
            elif name == "llm_fill_f0":
                reg = dict(reg, _source="f0")
            elif name == "control_full":
                reg = dict(reg, _complete=True)
            per.append((t, reg, grade(t, reg)))
        if not per:
            continue
        r: dict = {"n_tasks": len(per), "n_excluded_degenerate_footprint": n_degenerate}
        fr = [reg["disclosure"]["frac_bytes"] for _, reg, _ in per]
        r["disclosure_median"] = float(np.median(fr))
        r["disclosure_mean"] = float(np.mean(fr))
        # the same share of the repository's Python source only (data files and docs excluded)
        fp = [reg["disclosure"].get("frac_py_bytes", reg["disclosure"]["frac_bytes"]) for _, reg, _ in per]
        r["disclosure_py_median"] = float(np.median(fp))
        r["disclosure_py_mean"] = float(np.mean(fp))
        fb = [reg.get("build", {}).get("facts_bytes", 0) for _, reg, _ in per]
        if any(fb):
            r["facts_bytes_median"] = float(np.median(fb))
            r["facts_files_median"] = float(np.median([reg["build"].get("facts_files", 0) for _, reg, _ in per]))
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
        r["abstain_coverage"] = boot_ci([(c["abst_P"] + c["abst_N"], c["abst_P"] + c["abst_N"] + c["abst_skip_P"] + c["abst_skip_N"])
                                         for _, _, c in per])
        r.update(selection_effect([c for _, _, c in per]))
        r["n_graded"] = sum(c["strict_P"] + c["strict_N"] for _, _, c in per)
        r["n_abstained"] = sum(c["abst_skip_P"] + c["abst_skip_N"] for _, _, c in per)
        r["n_silent_FR"] = sum(c["abst_FN"] for _, _, c in per)  # wrong verdicts with no signal
        r["n_silent_FA"] = sum(c["abst_FP"] for _, _, c in per)
        # silent errors: exact intervals, per verdict (runs as independent trials) and per task
        # (a task with any silent error counts once: robust to errors clustering within a task)
        n_verdicts = sum(c["abst_P"] + c["abst_N"] for _, _, c in per)
        r["silent_rate"] = exact_ci(r["n_silent_FR"] + r["n_silent_FA"], n_verdicts)
        r["silent_task_rate"] = exact_ci(sum(1 for _, _, c in per if c["abst_FN"] + c["abst_FP"]),
                                         sum(1 for _, _, c in per if c["abst_P"] + c["abst_N"]))
        n_any = sum(c["absany_P"] + c["absany_N"] for _, _, c in per)
        r["abstain_any_coverage"] = boot_ci([(c["absany_P"] + c["absany_N"], c["strict_P"] + c["strict_N"]) for _, _, c in per])
        r["n_silent_any"] = sum(c["absany_FN"] + c["absany_FP"] for _, _, c in per)
        r["silent_rate_any"] = exact_ci(r["n_silent_any"], n_any)
        for lab in ("gold", "base"):
            r[f"n_{lab}_wrong"] = sum(c[f"{lab}_wrong"] for _, _, c in per)
            r[f"n_{lab}_wrong_silent"] = sum(c[f"{lab}_wrong_silent"] for _, _, c in per)
        r["n_tests_compared"] = sum(c["tests_compared"] for _, _, c in per)
        r["test_flip_rate"] = boot_ci([(c["test_flips"], c["tests_compared"]) for _, _, c in per])
        r["n_tests_unsignalled"] = sum(c["tests_unsignalled"] for _, _, c in per)
        r["n_test_flips_silent"] = sum(c["test_flips_silent"] for _, _, c in per)
        r["test_flip_silent_rate"] = exact_ci(r["n_test_flips_silent"], r["n_tests_unsignalled"])
        r["n_strict_FR"] = sum(c["strict_FN"] for _, _, c in per)
        r["n_strict_FA"] = sum(c["strict_FP"] for _, _, c in per)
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
    print(f"{'regime':18s} {'correct, all':>22s} {'correct, given':>22s} {'shift':>24s} {'cov- / cov+':>22s}")
    for name, r in regs.items():
        print(f"{name:18s} {fmt(r['real_pass_rate']):>22s} {fmt(r['answered_pass_rate']):>22s} "
              f"{fmt(r['answered_pass_shift']):>24s} {fmt(r['coverage_ratio_neg_to_pos']):>22s}")
    print(f"{'regime':18s} {'coverage (main)':>22s} {'silent (main)':>14s} {'coverage (any)':>22s} {'silent (any)':>14s}")
    for name, r in regs.items():
        given = r["n_graded"] - r["n_abstained"]
        n_any = round(r["abstain_any_coverage"][0] * r["n_graded"]) if r["n_graded"] else 0
        print(f"{name:18s} {fmt(r['abstain_coverage']):>22s} {r['n_silent_FR'] + r['n_silent_FA']:>6d}/{given:<7d} "
              f"{fmt(r['abstain_any_coverage']):>22s} {r['n_silent_any']:>6d}/{n_any:<7d}")
    for name, r in regs.items():
        if "own_patch_FR" in r:
            print(f"{name}: own-patch FR {fmt(r['own_patch_FR'])} FA {fmt(r['own_patch_FA'])} | other FR {fmt(r['other_patch_FR'])} FA {fmt(r['other_patch_FA'])}")
    for name, r in regs.items():
        print(name, "FR causes:", r["false_reject_causes"])
    print(f"{'regime':18s} {'n':>4s} {'excl':>4s} {'disc.py':>8s} {'facts B':>8s} {'silent/verdicts':>16s} {'silent rate (exact)':>24s} "
          f"{'tasks w/ silent':>24s} {'gold!':>6s} {'base!':>6s} {'silent test flips':>18s} {'per test (exact)':>24s}")
    for name, r in regs.items():
        given = r["n_graded"] - r["n_abstained"]
        print(f"{name:18s} {r['n_tasks']:4d} {r['n_excluded_degenerate_footprint']:4d} {r['disclosure_py_median']:8.4f} "
              f"{r.get('facts_bytes_median', 0):8.0f} {r['n_silent_FR'] + r['n_silent_FA']:>7d}/{given:<8d} {fmt(r['silent_rate']):>24s} "
              f"{fmt(r['silent_task_rate']):>24s} {r['n_gold_wrong_silent']:>3d}/{r['n_gold_wrong']:<2d} {r['n_base_wrong_silent']:>3d}/{r['n_base_wrong']:<2d} "
              f"{r['n_test_flips_silent']:>8d}/{r['n_tests_unsignalled']:<9d} {fmt(r['test_flip_silent_rate']):>24s}")

    if fig_dir:
        os.makedirs(fig_dir, exist_ok=True)
        figure(regs, os.path.join(fig_dir, "reward_fidelity.png"))


FAMILY_COLOR = {"trace": "#257de0", "footprint": "#f47230", "files": "#00b894", "control": "#666666"}
FAMILY_LABEL = {"trace": "lines a trace witnessed", "footprint": "lines the tests execute",
                "files": "whole files", "control": "whole repository (control)"}


def family(name: str) -> str:
    if name == "control_full":
        return "control"
    if name.endswith("_files"):
        return "files"
    if name.startswith("fp_"):
        return "footprint"
    return "trace"


def figure(regs: dict, path: str) -> None:
    """One row per regime (sorted by how much of the repository it discloses), one panel per
    measure: disclosure, strict false rejects, abstaining-grader coverage, silent errors."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    ink, ink2, grid, base = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
    names = sorted(regs, key=lambda n: (n == "control_full", regs[n]["disclosure_py_median"]))
    names = names[::-1]  # most disclosed at the top
    y = np.arange(len(names))
    fig, axes = plt.subplots(1, 4, figsize=(12.5, 0.36 * len(names) + 1.9), sharey=True,
                             gridspec_kw={"width_ratios": [1.15, 1.15, 1.15, 0.75], "wspace": 0.08})

    def style(ax, title):
        ax.set_title(title, fontsize=9, color=ink, loc="left")
        ax.grid(axis="x", color=grid, linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(base)
        ax.tick_params(colors=ink2, labelsize=8, length=0)

    def dots(ax, key, scale=100.0):
        for yi, n in zip(y, names):
            est, lo, hi = regs[n][key]
            if est != est:
                continue
            c = FAMILY_COLOR[family(n)]
            ax.plot([lo * scale, hi * scale], [yi, yi], color=c, linewidth=1.4, alpha=0.55, solid_capstyle="round")
            ax.plot([est * scale], [yi], "o", color=c, markersize=6.5, markeredgecolor="white", markeredgewidth=1.2)

    ax = axes[0]
    for yi, n in zip(y, names):
        ax.plot([regs[n]["disclosure_py_median"] * 100], [yi], "o", color=FAMILY_COLOR[family(n)], markersize=6.5,
                markeredgecolor="white", markeredgewidth=1.2)
    ax.set_xscale("log")
    ax.set_xlim(2, 150)
    ax.set_xticks([3, 10, 30, 100])
    ax.set_xticklabels(["3%", "10%", "30%", "100%"])
    ax.minorticks_off()
    style(ax, "Python source disclosed\n(median share of bytes)")
    ax.set_yticks(y)
    ax.set_yticklabels(names, fontsize=8, color=ink)

    dots(axes[1], "strict_FR")
    axes[1].set_xlim(-3, 103)
    style(axes[1], "correct patches rejected\n(strict grader, 95% CI)")
    dots(axes[2], "abstain_coverage")
    axes[2].set_xlim(-3, 103)
    style(axes[2], "candidates given a verdict\n(abstaining grader)")
    for a in axes[1:3]:
        a.set_xticks([0, 25, 50, 75, 100])
        a.set_xticklabels(["0", "25", "50", "75", "100%"])

    ax = axes[3]
    for yi, n in zip(y, names):
        r = regs[n]
        silent = r["n_silent_FR"] + r["n_silent_FA"]
        given = r["n_graded"] - r["n_abstained"]
        ax.text(0.02, yi, f"{silent:,}", va="center", ha="left", fontsize=8.5, color=ink,
                fontweight="bold" if silent else "normal")
        ax.text(0.30, yi, f"of {given:,} verdicts", va="center", ha="left", fontsize=7.5, color=ink2)
    ax.set_xlim(0, 1)
    ax.set_xticks([])
    style(ax, "silent errors\n(wrong verdict, no signal)")
    ax.grid(False)
    ax.spines["bottom"].set_visible(False)

    handles = [Line2D([], [], marker="o", linestyle="", color=FAMILY_COLOR[f], markersize=7, label=FAMILY_LABEL[f])
               for f in ("trace", "footprint", "files", "control") if any(family(n) == f for n in names)]
    fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.01, 1.0), ncol=len(handles), frameon=False,
               fontsize=8, labelcolor=ink, handletextpad=0.3, columnspacing=1.4)
    fig.subplots_adjust(left=0.13, right=0.99, top=1 - 0.95 / (0.36 * len(names) + 1.9), bottom=0.6 / (0.36 * len(names) + 1.9))
    fig.savefig(path, dpi=200)
    plt.close(fig)


if __name__ == "__main__":
    main()
