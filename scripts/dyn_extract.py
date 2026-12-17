"""Collect everything the reward-fidelity audit needs for a set of tasks, in one pass.

For each chosen task: task metadata (gold patch, test patch, FAIL_TO_PASS, PASS_TO_PASS) and,
for every trajectory, its submitted patch, the real outcome (``target``) and the witnessed world
parsed from the trajectory (lines, lengths, files known to exist).

Usage: python scripts/dyn_extract.py ELIGIBLE_JSON OUT_DIR [N_TASKS] [--ids TASKS_JSON]
(--ids: extract exactly the tasks listed in TASKS_JSON, e.g. results/audit_tasks.json or
results/heldout_tasks.json, instead of choosing.)

A task's trajectories are kept in the dataset's order (by shard, then by row within it), so that the
same tasks extracted again give the same files: dyn_run.py draws the trace sources by position
among them, and the candidates after them.
"""

from __future__ import annotations

import glob
import hashlib
import json
import os
import pickle
import sys
from multiprocessing import Pool

import duckdb

from common import DATA, META, root_for

from ghostrepo.sweagent import parse_trajectory


def choose(eligible: list[dict], n: int) -> list[str]:
    """One task per repository; prefer tasks with several distinct passing and failing patches,
    recent creation dates (installable dependencies) and small test suites (fast grading)."""
    def score(d):
        bal = min(d["n_uniq_pass"], 6) + min(d["n_uniq_fail"], 6)
        return (bal, d["created_at"][:4] >= "2020", -min(d["np2p"], 400))
    seen, out = set(), []
    for d in sorted(eligible, key=score, reverse=True):
        if d["repo"] in seen:
            continue
        seen.add(d["repo"])
        out.append(d["instance_id"])
        if len(out) >= n:
            break
    return out


def do_shard(args):
    shard, ids, out_dir = args
    c = duckdb.connect()
    c.execute("create temp table sel(instance_id varchar)")
    c.executemany("insert into sel values (?)", [(i,) for i in ids])
    # in the shard's own row order: a join's output order is not fixed
    rows = c.execute(
        f"""select t.instance_id, t.model_name, t.target, t.exit_status, t.trajectory,
                   t.generated_patch, e.repo
            from read_parquet('{shard}', file_row_number=true) t join sel using(instance_id)
            join read_parquet('{META}') e using(instance_id)
            order by t.file_row_number"""
    ).fetchall()
    res: dict[str, list] = {}
    for inst, model, target, exit_status, traj, patch, repo in rows:
        p = parse_trajectory(traj, root=root_for(repo))
        w = p.world
        patch = patch or ""
        res.setdefault(inst, []).append({
            "model": model,
            "target": bool(target),
            "exit_status": exit_status,
            "patch": patch,
            "patch_hash": hashlib.md5(patch.encode()).hexdigest() if patch.strip() else None,
            "n_actions": p.stats.actions,
            "lines": w.lines,
            "lengths": w.lengths,
            "exists": sorted(w.exists),
        })
    out = os.path.join(out_dir, "_shard_" + os.path.basename(shard) + ".pkl")
    with open(out, "wb") as fh:
        pickle.dump(res, fh, protocol=pickle.HIGHEST_PROTOCOL)
    return out


def main() -> None:
    args = sys.argv[1:]
    listed = None
    if "--ids" in args:
        k = args.index("--ids")
        listed = [d if isinstance(d, str) else d["instance_id"] for d in json.load(open(args[k + 1]))]
        del args[k:k + 2]
    eligible = json.load(open(args[0]))
    out_dir = args[1]
    n = int(args[2]) if len(args) > 2 else 120
    os.makedirs(out_dir, exist_ok=True)
    ids = listed if listed is not None else choose(eligible, n)
    shards = sorted(glob.glob(os.path.join(DATA, "train-*.parquet")))
    parts = []
    with Pool(4) as pool:
        for o in pool.imap_unordered(do_shard, [(s, ids, out_dir) for s in shards]):
            parts.append(o)
            print("shard", o, flush=True)
    merged: dict[str, list] = {}
    # in shard order, whichever finished first (the parts are named after their shards)
    for o in sorted(parts):
        with open(o, "rb") as fh:
            for k, v in pickle.load(fh).items():
                merged.setdefault(k, []).extend(v)
        os.remove(o)
    c = duckdb.connect()
    meta = {
        r[0]: dict(zip(["instance_id", "repo", "base_commit", "created_at", "patch", "test_patch",
                        "FAIL_TO_PASS", "PASS_TO_PASS"], r))
        for r in c.execute(
            f"""select instance_id, repo, base_commit, created_at, patch, test_patch,
                       FAIL_TO_PASS, PASS_TO_PASS from read_parquet('{META}')""").fetchall()
        if r[0] in set(ids)
    }
    for rank, iid in enumerate(ids):
        m = meta[iid]
        m["FAIL_TO_PASS"] = list(m["FAIL_TO_PASS"])
        m["PASS_TO_PASS"] = list(m["PASS_TO_PASS"])
        m["rank"] = rank
        with open(os.path.join(out_dir, iid + ".pkl"), "wb") as fh:
            pickle.dump({"meta": m, "trajs": merged.get(iid, [])}, fh, protocol=pickle.HIGHEST_PROTOCOL)
    json.dump(ids, open(os.path.join(out_dir, "order.json"), "w"), indent=0)
    print("tasks", len(ids), "trajectories", sum(len(merged.get(i, [])) for i in ids))


if __name__ == "__main__":
    main()
