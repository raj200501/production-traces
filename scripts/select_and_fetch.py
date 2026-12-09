"""Select the study instances and prefetch their repositories at the base commit.

* mixed: every instance with at least one resolved and one unresolved trajectory (within-task
  comparisons and stitching need both);
* population: a fixed random sample of the remaining instances (seed 0).

Writes results/instances.json. Usage: python scripts/select_and_fetch.py [N_POP]
"""

from __future__ import annotations

import json
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor

from common import REPOS, ROOT, con

from ghostrepo.gitrepo import RepoStore


def main() -> None:
    n_pop = int(sys.argv[1]) if len(sys.argv) > 1 else 600
    c = con()
    rows = c.execute(
        """select instance_id, any_value(e.repo), any_value(e.base_commit), count(*) n, sum(target::int) s
           from t join e using(instance_id) group by 1 order by 1"""
    ).fetchall()
    mixed = [r for r in rows if 0 < r[4] < r[3]]
    rest = [r for r in rows if not (0 < r[4] < r[3])]
    rng = random.Random(0)
    pop = rng.sample(rest, min(n_pop, len(rest)))
    sel = [{"instance_id": r[0], "repo": r[1], "base_commit": r[2], "n_traj": r[3], "n_success": r[4],
            "stratum": "mixed"} for r in mixed]
    sel += [{"instance_id": r[0], "repo": r[1], "base_commit": r[2], "n_traj": r[3], "n_success": r[4],
             "stratum": "population"} for r in pop]
    store = RepoStore(REPOS)
    need = sorted({(s["repo"], s["base_commit"]) for s in sel})
    print(f"{len(sel)} instances, {len(need)} repo commits to fetch", flush=True)
    done = 0

    def fetch(rs):
        try:
            return rs, store.ensure(*rs)
        except Exception as ex:  # noqa: BLE001
            return rs, False

    ok = {}
    with ThreadPoolExecutor(12) as ex:
        for rs, good in ex.map(fetch, need):
            ok[rs] = good
            done += 1
            if done % 100 == 0:
                print(f"fetched {done}/{len(need)}", flush=True)
    for s in sel:
        s["fetched"] = ok[(s["repo"], s["base_commit"])]
    os.makedirs(os.path.join(ROOT, "results"), exist_ok=True)
    with open(os.path.join(ROOT, "results", "instances.json"), "w") as fh:
        json.dump(sel, fh, indent=0)
    print("fetch failures:", sum(not s["fetched"] for s in sel))


if __name__ == "__main__":
    main()
