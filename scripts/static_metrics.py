"""Phase B: score every parsed trajectory against its repository at the base commit.

For each instance: per-trajectory coverage of the reference fix (edit / hunk / scope tiers) and
of the test patch, disclosure, counterfactual sufficiency for every other trajectory on the same
task, stitching curves, and union metrics. Writes one JSON line per instance.

Usage: python scripts/static_metrics.py PARSED_DIR OUT_JSONL [--only IID ...]
"""

from __future__ import annotations

import glob
import json
import os
import pickle
import random
import sys
from multiprocessing import Pool

import numpy as np

from common import REPOS, ROOT, con

from ghostrepo.gitrepo import RepoStore, is_text_path, split_lines
from ghostrepo.metrics import Region, coverage, frac, prefix_sufficiency, steps_from_timeline, task_region
from ghostrepo.patches import parse_patch

MAX_PAIR_TRAJ = 30
N_PERM = 30
MAX_K = 20


def load_meta() -> dict:
    c = con()
    rows = c.execute("select instance_id, repo, base_commit, patch, test_patch from e").fetchall()
    return {r[0]: {"repo": r[1], "base_commit": r[2], "patch": r[3], "test_patch": r[4]} for r in rows}


META_CACHE: dict = {}


def analyse_instance(inst: str, recs: list[dict], meta: dict, store: RepoStore) -> dict:
    repo, sha = meta["repo"], meta["base_commit"]
    if not store.has(repo, sha):
        return {"instance_id": inst, "error": "repo_missing"}
    tree = store.ls_tree(repo, sha)
    text_files = {p: s for p, s in tree.items() if is_text_path(p)}
    text_bytes = sum(text_files.values())
    gold = parse_patch(meta["patch"])
    testp = parse_patch(meta["test_patch"])
    need = set()
    for r in recs:
        need |= {p for p in r["lines"] if p in tree}
        if r["target"]:
            need |= {p for p in r["gen_touched"] if p in tree}
    need |= {p for p in gold if p in tree} | {p for p in testp if p in tree}
    blobs = store.read_many(repo, sha, sorted(need))
    base = {p: (split_lines(b) if b is not None else None) for p, b in blobs.items()}
    R = task_region(gold, base)
    RT = task_region(testp, base)

    trajs = []
    worlds = []
    for r in recs:
        W = set()
        wbytes = 0
        mism = 0
        for p, d in r["lines"].items():
            bl = base.get(p)
            if bl is None:
                continue
            for n, t in d.items():
                if 1 <= n <= len(bl) and bl[n - 1].rstrip() == t.rstrip():
                    W.add((p, n))
                    wbytes += len(bl[n - 1].encode("utf-8", "replace")) + 1
                else:
                    mism += 1
        W_files = {p for p, _ in W}
        full_files = sum(1 for p in W_files if base.get(p) and all((p, k) in W for k in range(1, len(base[p]) + 1)))
        own = {(p, t) for p, ts in r["gen_touched"].items() for t in ts if base.get(p) and 1 <= t <= len(base[p])}
        m = {
            "traj_key": r["traj_key"],
            "model": r["model"],
            "target": r["target"],
            "exit_status": r["exit_status"],
            "n_actions": r["n_actions"],
            "n_lines": len(W),
            "n_files": len(W_files),
            "n_full_files": full_files,
            "mismatch": mism,
            "disc_bytes": wbytes / text_bytes if text_bytes else None,
            "disc_files": len(W_files) / len(text_files) if text_files else None,
            "own_edit_cov": frac(W, own),
            **coverage(W, R, W_files),
            **{"test_" + k: v for k, v in coverage(W, RT, W_files).items()},
        }
        trajs.append(m)
        worlds.append(W)

    # ---------------- counterfactual sufficiency between trajectories of the same task
    idx = list(range(len(recs)))
    rng = random.Random(hash(inst) & 0xFFFF)
    if len(idx) > MAX_PAIR_TRAJ:
        idx = sorted(rng.sample(idx, MAX_PAIR_TRAJ))
    steps = {i: steps_from_timeline(recs[i]["timeline"]) for i in idx}
    owns = {}
    for i in idx:
        r = recs[i]
        owns[i] = {(p, t) for p, ts in r["gen_touched"].items() for t in ts if base.get(p) and 1 <= t <= len(base[p])}
    pair = {}
    for i in idx:
        for j in idx:
            if i == j or not worlds[j]:
                continue
            key = ("S" if recs[i]["target"] else "F") + ">" + ("S" if recs[j]["target"] else "F")
            d = pair.setdefault(key, {"cs_lines": [], "cs_prefix": [], "cs_sol": [], "cs_sol_full": []})
            d["cs_lines"].append(len(worlds[i] & worlds[j]) / len(worlds[j]))
            ps = prefix_sufficiency(worlds[i], steps[j])
            if ps is not None:
                d["cs_prefix"].append(ps)
            if recs[j]["target"] and owns[j]:
                d["cs_sol"].append(len(worlds[i] & owns[j]) / len(owns[j]))
                d["cs_sol_full"].append(float(owns[j] <= worlds[i]))
    pair_mean = {k: {m: (float(np.mean(v)) if v else None) for m, v in d.items()} | {"n": len(d["cs_lines"])}
                 for k, d in pair.items()}

    # ---------------- stitching curves
    stitch = None
    n = len(recs)
    if n >= 4:
        ks = list(range(1, min(n - 1, MAX_K) + 1))
        acc = {m: np.zeros(len(ks)) for m in ["hunk_cov", "edit_full", "hunk_full", "scope_cov", "disc_bytes", "cs_lines_heldout", "cs_sol_full_heldout"]}
        cnt = {m: np.zeros(len(ks)) for m in acc}
        for _ in range(N_PERM):
            perm = list(range(n))
            rng.shuffle(perm)
            held = perm[-1]
            U: set = set()
            for ki, k in enumerate(ks):
                U = U | worlds[perm[k - 1]]
                cov = coverage(U, R, {p for p, _ in U})
                vals = {
                    "hunk_cov": cov["hunk_cov"],
                    "edit_full": None if cov["edit_full"] is None else float(cov["edit_full"]),
                    "hunk_full": None if cov["hunk_full"] is None else float(cov["hunk_full"]),
                    "scope_cov": cov["scope_cov"],
                    "disc_bytes": (sum(len(base[p][ln - 1].encode("utf-8", "replace")) + 1 for p, ln in U) / text_bytes) if text_bytes else None,
                    "cs_lines_heldout": (len(U & worlds[held]) / len(worlds[held])) if worlds[held] else None,
                    "cs_sol_full_heldout": None,
                }
                if recs[held]["target"]:
                    oh = {(p, t) for p, ts in recs[held]["gen_touched"].items() for t in ts if base.get(p) and 1 <= t <= len(base[p])}
                    if oh:
                        vals["cs_sol_full_heldout"] = float(oh <= U)
                for m, v in vals.items():
                    if v is not None:
                        acc[m][ki] += v
                        cnt[m][ki] += 1
        stitch = {"k": ks, **{m: [(acc[m][i] / cnt[m][i]) if cnt[m][i] else None for i in range(len(ks))] for m in acc}}

    def union_cov(sel):
        U = set().union(*[worlds[i] for i in sel]) if sel else set()
        c = coverage(U, R, {p for p, _ in U})
        c["disc_bytes"] = (sum(len(base[p][ln - 1].encode("utf-8", "replace")) + 1 for p, ln in U) / text_bytes) if text_bytes else None
        c["n"] = len(sel)
        return c

    S = [i for i, r in enumerate(recs) if r["target"]]
    F = [i for i, r in enumerate(recs) if not r["target"]]
    return {
        "instance_id": inst,
        "repo": repo,
        "n_text_files": len(text_files),
        "text_bytes": text_bytes,
        "region": {"files": len(R.files), "edit": len(R.edit), "hunk": len(R.hunk), "scope": len(R.scope),
                   "test_files": len(RT.files), "test_hunk": len(RT.hunk)},
        "gold_new_files": sum(1 for fp in gold.values() if fp.is_new),
        "trajs": trajs,
        "pairs": pair_mean,
        "stitch": stitch,
        "union_all": union_cov(list(range(n))),
        "union_S": union_cov(S),
        "union_F": union_cov(F),
    }


def worker(args):
    """Analyse a chunk of instances. An instance's trajectories can sit in several shards (the
    parquet files are not grouped by instance): all of them are merged before it is analysed."""
    shards, insts, out_path = args
    data: dict = {}
    for shard in shards:
        with open(shard, "rb") as fh:
            part = pickle.load(fh)
        for inst in insts:
            if inst in part:
                data.setdefault(inst, []).extend(part[inst])
    meta = META_CACHE["meta"]
    store = RepoStore(REPOS)
    lines = []
    for inst in insts:
        if inst not in data:
            continue
        try:
            res = analyse_instance(inst, data[inst], meta[inst], store)
        except Exception as ex:  # noqa: BLE001
            res = {"instance_id": inst, "error": repr(ex)[:300]}
        lines.append(json.dumps(res))
    with open(out_path, "a") as fh:
        for ln in lines:
            fh.write(ln + "\n")
    return len(lines)


def init(meta):
    META_CACHE["meta"] = meta


def main() -> None:
    parsed_dir, out = sys.argv[1], sys.argv[2]
    sel = json.load(open(os.path.join(ROOT, "results", "instances.json")))
    want = {s["instance_id"] for s in sel if s.get("fetched")}
    meta = load_meta()
    done = set()
    if os.path.exists(out):
        for ln in open(out):
            try:
                done.add(json.loads(ln)["instance_id"])
            except Exception:  # noqa: BLE001
                pass
    if len(sys.argv) > 3 and sys.argv[3] == "--only":
        want &= set(sys.argv[4:])
    where: dict = {}  # instance -> every shard holding some of its trajectories
    for shard in sorted(glob.glob(os.path.join(parsed_dir, "*.pkl"))):
        with open(shard, "rb") as fh:
            keys = list(pickle.load(fh).keys())
        for k in keys:
            if k in want and k not in done:
                where.setdefault(k, []).append(shard)
    groups: dict = {}  # chunk the instances by the shards they need, so 4 workers share them
    for k, shards in sorted(where.items()):
        groups.setdefault(tuple(shards), []).append(k)
    tasks = []
    for shards, mine in sorted(groups.items()):
        for c in range(0, len(mine), 40):
            tasks.append((list(shards), mine[c : c + 40], out))
    print(f"{len(tasks)} tasks, {sum(len(t[1]) for t in tasks)} instances", flush=True)
    with Pool(4, initializer=init, initargs=(meta,)) as pool:
        tot = 0
        for k in pool.imap_unordered(worker, tasks):
            tot += k
            print("instances done:", tot, flush=True)


if __name__ == "__main__":
    main()
