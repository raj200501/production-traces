"""How often hidden lines change the static meaning of witnessed code (assumption A3).

For every trajectory of every audited task, each partially witnessed Python file is rebuilt the
way the trace regimes rebuild it, and compared with the real file's static facts
(``ghostrepo.scope``): a generator that is not one, a decorator the reconstruction lacks, a name
whose last binding is hidden, and so on. Any of these can change what a test sees while the run
reaches no gap, so nothing is logged. The facts disclose no code; with them the loader enforces
the real meaning.

    python scripts/static_departures.py TASKS_DIR OUT.json [--workers 4] [--limit N]
"""

from __future__ import annotations

import argparse
import json
import os
import pickle
import subprocess
import sys
from collections import Counter
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import REPOS  # noqa: E402

from ghostrepo.ghost import build_python_file  # noqa: E402
from ghostrepo.scope import scope_departures, scope_facts  # noqa: E402

KINDS = ("gen_lost", "gen_spurious", "local_lost", "local_shadow", "local_spurious", "local_spurious_shadow", "decl_lost", "deco_lost",
         "class_stale", "module_stale", "future_lost", "effect_hidden")


def real_source(repo: str, commit: str, path: str) -> str | None:
    git = os.path.join(REPOS, repo.replace("/", "__") + ".git")
    r = subprocess.run(["git", "--git-dir", git, "show", f"{commit}:{path}"], capture_output=True)
    if r.returncode != 0:
        return None
    return r.stdout.decode("utf-8", "replace")


def one_task(task_file: str) -> dict:
    with open(task_file, "rb") as fh:
        d = pickle.load(fh)
    meta, trajs = d["meta"], d["trajs"]
    facts_cache: dict[str, dict | None] = {}
    agg = Counter()
    per_traj_any = Counter()
    examples: dict[str, list] = {k: [] for k in KINDS}
    n_traj_with_partial = 0
    for t in trajs:
        hit = Counter()
        partial_here = False
        for path, lines in t["lines"].items():
            if not path.endswith(".py") or os.path.isabs(path) or path.startswith(".."):
                continue
            total = t["lengths"].get(path)
            if not total or len(lines) >= total:
                continue
            if path not in facts_cache:
                src = real_source(meta["repo"], meta["base_commit"], path)
                facts_cache[path] = scope_facts(src) if src is not None else None
            facts = facts_cache[path]
            if facts is None:
                continue
            gsrc, kind = build_python_file({int(k): v for k, v in lines.items()}, total)
            if kind != "filled" or gsrc is None:
                continue
            partial_here = True
            kept = set(build_python_file.last_kept_lines or [])
            agg["files"] += 1
            # definitions whose header survived and whose span is partly hidden: the ones at risk
            for key, f in facts["scopes"].items():
                a, b = int(key), f["end"]
                if a in kept and any(k not in kept for k in range(a, b + 1)):
                    agg["partial_" + ("classes" if f["kind"] == "class" else "functions")] += 1
            dep = scope_departures(gsrc, facts, kept)
            for k, v in dep.items():
                if v:
                    agg[k] += len(v)
                    hit[k] += 1
                    if len(examples[k]) < 3:
                        examples[k].append({"traj": (t.get("patch_hash") or "")[:8], "path": path,
                                            "items": [list(x) for x in v[:3]]})
        if partial_here:
            n_traj_with_partial += 1
        for k in hit:
            per_traj_any[k] += 1
        # a lost local that nothing else names fails loudly when read: not a silent risk
        if any(hit[k] for k in KINDS if k not in ("local_spurious", "local_lost")):
            per_traj_any["any_risky"] += 1
        # the same without hidden side effects at module or class level, which are A1's, not A3's
        if any(hit[k] for k in KINDS if k not in ("local_spurious", "local_lost", "effect_hidden")):
            per_traj_any["static_risky"] += 1
    return {"instance_id": meta["instance_id"], "n_trajs": len(trajs), "n_trajs_partial": n_traj_with_partial,
            "counts": dict(agg), "trajs_with": dict(per_traj_any), "examples": examples}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("tasks_dir")
    ap.add_argument("out")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    order = json.load(open(os.path.join(a.tasks_dir, "order.json")))
    if a.limit:
        order = order[: a.limit]
    files = [os.path.join(a.tasks_dir, i + ".pkl") for i in order]
    with Pool(a.workers) as pool:
        res = list(pool.imap_unordered(one_task, files))
    tot = Counter()
    tw = Counter()
    n_trajs = n_partial = 0
    tasks_with = Counter()
    for r in res:
        tot.update(r["counts"])
        tw.update(r["trajs_with"])
        n_trajs += r["n_trajs"]
        n_partial += r["n_trajs_partial"]
        for k, v in r["trajs_with"].items():
            if v:
                tasks_with[k] += 1
    summary = {"tasks": len(res), "trajectories": n_trajs, "trajectories_with_partial_py": n_partial,
               "totals": dict(tot), "trajectories_with": dict(tw), "tasks_with": dict(tasks_with),
               "rate_trajectories_any_risky": tw["any_risky"] / max(1, n_partial),
               "rate_trajectories_static_risky": tw["static_risky"] / max(1, n_partial)}
    with open(a.out, "w") as fh:
        json.dump({"summary": summary, "tasks": sorted(res, key=lambda r: r["instance_id"])}, fh, indent=1)
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
