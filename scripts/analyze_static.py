"""Aggregate the static audit: coverage, disclosure, within-task success vs failure,
counterfactual sufficiency and stitching. Writes results/static_summary.json and figures.

Usage: python scripts/analyze_static.py STATIC_JSONL
"""

from __future__ import annotations

import json
import math
import os
import random
import sys
from collections import defaultdict

import numpy as np
from scipy import stats

from common import ROOT

FIG = os.path.join(ROOT, "results", "figures")


def mean(xs):
    xs = [x for x in xs if x is not None and not (isinstance(x, float) and math.isnan(x))]
    return float(np.mean(xs)) if xs else None


def boot_ci(diffs, n=4000, seed=0):
    rng = np.random.default_rng(seed)
    d = np.asarray(diffs, dtype=float)
    if len(d) == 0:
        return None
    bs = rng.choice(d, size=(n, len(d)), replace=True).mean(axis=1)
    return [float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))]


def b(x):
    return None if x is None else float(x)


def main() -> None:
    path = sys.argv[1]
    insts = [json.loads(ln) for ln in open(path)]
    sel = {s["instance_id"]: s for s in json.load(open(os.path.join(ROOT, "results", "instances.json")))}
    out: dict = {"n_instances": len(insts)}

    # ------------------------------------------------------------ population (instance-weighted)
    keys = ["disc_bytes", "disc_files", "n_lines", "n_files", "gold_files_any", "hunk_cov", "scope_cov",
            "edit_full", "hunk_full", "scope_full", "test_hunk_cov", "test_hunk_full", "own_edit_cov"]
    per_inst = defaultdict(lambda: defaultdict(list))  # metric -> outcome -> per-instance means
    traj_level = defaultdict(lambda: defaultdict(list))
    for r in insts:
        by = defaultdict(lambda: defaultdict(list))
        for t in r["trajs"]:
            o = "S" if t["target"] else "F"
            for k in keys:
                v = t.get(k)
                if v is None:
                    continue
                v = float(v)
                by[k][o].append(v)
                by[k]["all"].append(v)
                traj_level[k][o].append(v)
                traj_level[k]["all"].append(v)
        for k in keys:
            for o, vs in by[k].items():
                per_inst[k][o].append(float(np.mean(vs)))
    pop = {}
    for k in keys:
        pop[k] = {o: {"inst_mean": mean(per_inst[k][o]), "traj_mean": mean(traj_level[k][o]),
                      "traj_median": float(np.median(traj_level[k][o])) if traj_level[k][o] else None,
                      "n_inst": len(per_inst[k][o]), "n_traj": len(traj_level[k][o])}
                  for o in ("all", "S", "F")}
    out["population"] = pop
    out["n_trajectories"] = sum(len(r["trajs"]) for r in insts)
    out["mismatch_lines_total"] = sum(t["mismatch"] for r in insts for t in r["trajs"])
    out["witnessed_lines_total"] = sum(t["n_lines"] for r in insts for t in r["trajs"])

    # ------------------------------------------------------------ within-task S vs F
    wt = {}
    for k in ["hunk_full", "scope_full", "hunk_cov", "scope_cov", "gold_files_any", "disc_bytes", "n_lines",
              "test_hunk_cov"]:
        diffs, diffs_m = [], []
        for r in insts:
            S = [float(t[k]) for t in r["trajs"] if t["target"] and t.get(k) is not None]
            F = [float(t[k]) for t in r["trajs"] if not t["target"] and t.get(k) is not None]
            if S and F:
                diffs.append(np.mean(S) - np.mean(F))
            # matched on model: same instance, same model
            bym = defaultdict(lambda: ([], []))
            for t in r["trajs"]:
                if t.get(k) is None:
                    continue
                bym[t["model"]][0 if t["target"] else 1].append(float(t[k]))
            for m, (s_, f_) in bym.items():
                if s_ and f_:
                    diffs_m.append(np.mean(s_) - np.mean(f_))
        w = stats.wilcoxon(diffs) if len(diffs) > 10 and any(d != 0 for d in diffs) else None
        wm = stats.wilcoxon(diffs_m) if len(diffs_m) > 10 and any(d != 0 for d in diffs_m) else None
        wt[k] = {
            "n_instances": len(diffs), "mean_diff_S_minus_F": mean(diffs), "median_diff": float(np.median(diffs)) if diffs else None,
            "ci95": boot_ci(diffs), "frac_S_gt_F": mean([float(d > 0) for d in diffs]), "frac_S_lt_F": mean([float(d < 0) for d in diffs]),
            "wilcoxon_p": None if w is None else float(w.pvalue),
            "model_matched": {"n_cells": len(diffs_m), "mean_diff": mean(diffs_m), "ci95": boot_ci(diffs_m),
                              "wilcoxon_p": None if wm is None else float(wm.pvalue)},
        }
    out["within_task_S_minus_F"] = wt

    # fixed-effects regression: metric ~ success + log(n_actions) + instance FE (demeaned OLS)
    fe = {}
    for k in ["hunk_full", "scope_cov", "hunk_cov"]:
        ys, xs1, xs2 = [], [], []
        for r in insts:
            rows = [(float(t[k]), float(t["target"]), math.log(1 + t["n_actions"])) for t in r["trajs"] if t.get(k) is not None]
            if len(rows) < 2 or len({x[1] for x in rows}) < 2:
                continue
            a = np.array(rows)
            a = a - a.mean(axis=0)
            ys.extend(a[:, 0]); xs1.extend(a[:, 1]); xs2.extend(a[:, 2])
        X = np.column_stack([xs1, xs2])
        y = np.array(ys)
        beta, *_ = np.linalg.lstsq(X, y, rcond=None)
        resid = y - X @ beta
        dof = len(y) - X.shape[1]
        s2 = resid @ resid / dof
        cov = s2 * np.linalg.inv(X.T @ X)
        se = np.sqrt(np.diag(cov))
        fe[k] = {"beta_success": float(beta[0]), "se_success": float(se[0]), "beta_log_actions": float(beta[1]),
                 "se_log_actions": float(se[1]), "n_obs": int(len(y))}
    out["fe_regression"] = fe

    # failure subtypes: submitted-but-wrong vs ran-out
    sub = defaultdict(list)
    for r in insts:
        for t in r["trajs"]:
            if t.get("hunk_full") is None:
                continue
            es = t["exit_status"] or ""
            if t["target"]:
                g = "resolved"
            elif es.startswith("submitted") and "exit" not in es:
                g = "failed_submitted"
            elif es.startswith("submitted"):
                g = "failed_autosubmitted"
            else:
                g = "failed_no_submit"
            sub[g].append(float(t["hunk_full"]))
    out["hunk_full_by_outcome_type"] = {g: {"mean": mean(v), "n": len(v)} for g, v in sub.items()}

    # ------------------------------------------------------------ counterfactual sufficiency
    cs = defaultdict(lambda: defaultdict(list))
    for r in insts:
        for pk, d in (r.get("pairs") or {}).items():
            for m in ("cs_lines", "cs_prefix", "cs_sol", "cs_sol_full"):
                if d.get(m) is not None:
                    cs[pk][m].append(d[m])
    out["counterfactual"] = {pk: {m: {"inst_mean": mean(v), "n_inst": len(v)} for m, v in d.items()} for pk, d in cs.items()}

    # ------------------------------------------------------------ stitching
    curves = defaultdict(lambda: defaultdict(list))
    for r in insts:
        st = r.get("stitch")
        if not st:
            continue
        for m in ("hunk_cov", "hunk_full", "edit_full", "scope_cov", "disc_bytes", "cs_lines_heldout", "cs_sol_full_heldout"):
            for k, v in zip(st["k"], st[m]):
                if v is not None:
                    curves[m][k].append(v)
    out["stitching"] = {m: {str(k): {"mean": mean(v), "n": len(v)} for k, v in sorted(d.items())} for m, d in curves.items()}

    un = defaultdict(list)
    for r in insts:
        for nm in ("union_all", "union_S", "union_F"):
            u = r.get(nm)
            if u and u.get("n"):
                for m in ("hunk_full", "scope_cov", "hunk_cov", "disc_bytes"):
                    if u.get(m) is not None:
                        un[f"{nm}.{m}"].append(float(u[m]))
    out["unions"] = {k: {"mean": mean(v), "n": len(v)} for k, v in un.items()}

    # task size context
    out["region_sizes"] = {k: {"median": float(np.median([r["region"][k] for r in insts])),
                               "mean": mean([r["region"][k] for r in insts])} for k in ("files", "edit", "hunk", "scope")}
    out["repo_sizes"] = {"text_files_median": float(np.median([r["n_text_files"] for r in insts])),
                         "text_bytes_median": float(np.median([r["text_bytes"] for r in insts]))}

    os.makedirs(os.path.join(ROOT, "results"), exist_ok=True)
    with open(os.path.join(ROOT, "results", "static_summary.json"), "w") as fh:
        json.dump(out, fh, indent=1)
    print(json.dumps(out, indent=1)[:12000])


if __name__ == "__main__":
    main()
