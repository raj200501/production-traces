"""The second held-out set (results/heldout2_protocol.md): its task list.

dyn_eligible.py's rule, except for the number of distinct agent patches: a task qualifies with at
least one distinct non-empty passing and one failing patch, if it lacks two of either (the tasks with
two of each are dyn_eligible.py's, which the audit and the first held-out set drew from). Tasks of a
repository in results/audit_tasks.json or results/heldout_tasks.json are left out. One task per
repository, chosen with dyn_extract.py's rule (`choose`).

Usage: python scripts/heldout2_tasks.py OUT_JSON  (results/heldout2_tasks.json)
"""
from __future__ import annotations

import json
import os
import sys

from common import ROOT, con
from dyn_eligible import files_of
from dyn_extract import choose


def main() -> None:
    out_path = sys.argv[1]
    c = con()
    inst = json.load(open(os.path.join(ROOT, "results", "instances.json")))
    used = set()
    for name in ("audit_tasks.json", "heldout_tasks.json"):
        used |= {d["repo"] for d in json.load(open(os.path.join(ROOT, "results", name)))}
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
        if repo in used:
            continue
        if not (all("::" in x for x in f2p)
                and all(f.endswith(".py") for f in files_of(test_patch))
                and all(f.endswith(".py") for f in files_of(patch))
                and int(created[:4]) >= 2019 and n_pass >= 1 and n_fail >= 1
                and not (n_pass >= 2 and n_fail >= 2) and len(p2p) <= 400):
            continue
        good.append({"instance_id": iid, "repo": repo, "created_at": created, "n": n, "n_uniq": n_uniq,
                     "n_uniq_pass": n_pass, "n_uniq_fail": n_fail, "nf2p": len(f2p), "np2p": len(p2p)})
    good.sort(key=lambda d: (-d["n_uniq"], d["instance_id"]))
    by_id = {d["instance_id"]: d for d in good}
    tasks = [by_id[i] for i in choose(good, len(good))]
    with open(out_path, "w") as fh:
        json.dump(tasks, fh, indent=0)
    print(f"{len(good)} tasks qualify, from {len({d['repo'] for d in good})} repositories; "
          f"{len(tasks)} chosen, one per repository")


if __name__ == "__main__":
    main()
