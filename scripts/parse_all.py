"""Phase A: parse every trajectory once into a compact witnessed-world record (no ground truth).

Writes one pickle per shard: {instance_id: [record, ...]}.
Usage: python scripts/parse_all.py OUT_DIR
"""

from __future__ import annotations

import glob
import os
import pickle
import sys
from multiprocessing import Pool

import duckdb

from common import DATA, META, root_for

from ghostrepo.patches import parse_patch
from ghostrepo.sweagent import parse_trajectory


def do_shard(args):
    shard, out_dir = args
    out = os.path.join(out_dir, os.path.basename(shard).replace(".parquet", ".pkl"))
    if os.path.exists(out):
        return out
    c = duckdb.connect()
    rows = c.execute(
        f"""select t.instance_id, t.model_name, t.target, t.exit_status, t.trajectory, t.generated_patch, e.repo
            from read_parquet('{shard}') t join read_parquet('{META}') e using(instance_id)"""
    ).fetchall()
    res: dict[str, list] = {}
    for k, (inst, model, target, exit_status, traj, gen_patch, repo) in enumerate(rows):
        p = parse_trajectory(traj, root=root_for(repo))
        w = p.world
        gp = parse_patch(gen_patch or "")
        rec = {
            "instance_id": inst,
            "traj_key": f"{os.path.basename(shard)}#{k}",
            "model": model,
            "target": bool(target),
            "exit_status": exit_status,
            "n_msgs": len(traj),
            "n_actions": p.stats.actions,
            "lines": w.lines,
            "lengths": w.lengths,
            "exists": sorted(w.exists),
            "external": sorted(w.external),
            "fuzzy": w.fuzzy,
            "conflicts": len(w.conflicts),
            "timeline": p.timeline,
            "edits_ok": p.stats.edits_ok,
            "edits_failed": p.stats.edits_failed,
            "edit_desyncs": p.stats.edit_desyncs,
            "shell_desyncs": p.stats.shell_desyncs,
            "sources": w.sources,
            "gen_touched": {f: sorted(fp.touched) for f, fp in gp.items() if not fp.is_new},
            "gen_files": sorted(gp.keys()),
            "gen_new_files": sorted(f for f, fp in gp.items() if fp.is_new),
        }
        res.setdefault(inst, []).append(rec)
    with open(out + ".tmp", "wb") as fh:
        pickle.dump(res, fh, protocol=pickle.HIGHEST_PROTOCOL)
    os.replace(out + ".tmp", out)
    return out


def main() -> None:
    out_dir = sys.argv[1]
    os.makedirs(out_dir, exist_ok=True)
    shards = sorted(glob.glob(os.path.join(DATA, "train-*.parquet")))
    with Pool(4) as pool:
        for o in pool.imap_unordered(do_shard, [(s, out_dir) for s in shards]):
            print("done", o, flush=True)


if __name__ == "__main__":
    main()
