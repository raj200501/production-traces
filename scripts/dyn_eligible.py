"""Tasks eligible for the reward-fidelity audit (input of dyn_extract.py).

A task qualifies when it has both resolved and unresolved trajectories (the "mixed" stratum of
results/instances.json, repository fetched), at least 2 distinct non-empty passing and 2 distinct
failing agent patches, FAIL_TO_PASS tests named by node id, a test patch and a gold patch that touch
only Python files, a creation year of 2019 or later (older dependency stacks rarely install), and at
most 400 PASS_TO_PASS tests (grading time). Sorted by the number of distinct patches.

The audit's own task list is results/audit_tasks.json: the first eligible list broke ties in that
order arbitrarily, and dyn_extract's choice among tied tasks follows it (119 of 120 agree).

Usage: python scripts/dyn_eligible.py OUT_JSON
"""
from __future__ import annotations

import json
import os
import re
import sys

from common import ROOT, con


def files_of(patch: str) -> list[str]:
    return re.findall(r"^diff --git a/(\S+) b/", patch or "", flags=re.M)


def main() -> None:
    out_path = sys.argv[1]
    c = con()
    inst = json.load(open(os.path.join(ROOT, "results", "instances.json")))
    mixed = [d["instance_id"] for d in inst if d["stratum"] == "mixed" and d.get("fetched")]
    c.execute("create temp table sel(instance_id varchar)")
    c.executemany("insert into sel values (?)", [(i,) for i in mixed])
    st = c.execute("""
        with x as (
          select t.instance_id, t.target, md5(coalesce(t.generated_patch, '')) h,
                 length(coalesce(t.generated_patch, '')) L
          from t join sel using(instance_id))
        select instance_id, count(*) n,
          count(distinct case when L > 0 then h end) n_uniq,
          count(distinct case when L > 0 and target then h end) n_uniq_pass,
          count(distinct case when L > 0 and not target then h end) n_uniq_fail
        from x group by instance_id""").fetchall()
    meta = {r[0]: r[1:] for r in c.execute(
        "select instance_id, repo, created_at, FAIL_TO_PASS, PASS_TO_PASS, test_patch, patch from e").fetchall()}
    good = []
    for iid, n, n_uniq, n_pass, n_fail in st:
        repo, created, f2p, p2p, test_patch, patch = meta[iid]
        created = str(created)
        if not (all("::" in x for x in f2p)
                and all(f.endswith(".py") for f in files_of(test_patch))
                and all(f.endswith(".py") for f in files_of(patch))
                and int(created[:4]) >= 2019 and n_pass >= 2 and n_fail >= 2 and len(p2p) <= 400):
            continue
        good.append({"instance_id": iid, "repo": repo, "created_at": created, "n": n, "n_uniq": n_uniq,
                     "n_uniq_pass": n_pass, "n_uniq_fail": n_fail, "nf2p": len(f2p), "np2p": len(p2p)})
    good.sort(key=lambda d: (-d["n_uniq"], d["instance_id"]))
    with open(out_path, "w") as fh:
        json.dump(good, fh, indent=0)
    print(f"eligible {len(good)} tasks from {len({d['repo'] for d in good})} repositories")


if __name__ == "__main__":
    main()
