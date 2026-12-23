"""The third held-out set (results/heldout3_protocol.md): its task list.

dyn_eligible.py's rules on the task (fail-to-pass tests named with ``::``, test and gold patches that
change only ``.py`` files, created in 2019 or later, at most 400 pass-to-pass tests), with at least one
distinct non-empty agent patch, of either outcome, in place of its two passing and two failing ones.
Tasks of a repository in results/audit_tasks.json, results/heldout_tasks.json or
results/heldout2_tasks.json are left out, and so is a task whose repository was not fetched. One task
per repository, chosen with dyn_extract.py's rule (``choose``); the chosen tasks are then put in an
order drawn by a generator seeded with "heldout3", so that the tasks a run starts first are a
random sample of the set (dyn_run.py starts them in this order).

Usage: python scripts/heldout3_tasks.py OUT_JSON  (results/heldout3_tasks.json)
"""
from __future__ import annotations

import json
import os
import random
import sys

from common import ROOT, con
from dyn_eligible import files_of
from dyn_extract import choose

SEED = "heldout3"
EARLIER = ("audit_tasks.json", "heldout_tasks.json", "heldout2_tasks.json")


def main() -> None:
    out_path = sys.argv[1]
    c = con()
    inst = json.load(open(os.path.join(ROOT, "results", "instances.json")))
    used = set()
    for name in EARLIER:
        used |= {d["repo"] for d in json.load(open(os.path.join(ROOT, "results", name)))}
    cand = [d["instance_id"] for d in inst if d.get("fetched") and d["repo"] not in used]
    c.execute("create temp table sel(instance_id varchar)")
    c.executemany("insert into sel values (?)", [(i,) for i in cand])
    # non-empty: any character here (as dyn_eligible.py counts); dyn_extract.py gives a trajectory a
    # patch only if it is not blank, which makes no difference to the counts of this list's tasks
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
    stratum = {d["instance_id"]: d["stratum"] for d in inst}
    good = []
    for iid, n, n_uniq, n_pass, n_fail in st:
        repo, created, f2p, p2p, test_patch, patch = meta[iid]
        created = str(created)
        if repo in used:
            continue
        if not (all("::" in x for x in f2p)
                and all(f.endswith(".py") for f in files_of(test_patch))
                and all(f.endswith(".py") for f in files_of(patch))
                and int(created[:4]) >= 2019 and n_uniq >= 1 and len(p2p) <= 400):
            continue
        good.append({"instance_id": iid, "repo": repo, "created_at": created, "stratum": stratum[iid],
                     "n": n, "n_uniq": n_uniq, "n_uniq_pass": n_pass, "n_uniq_fail": n_fail,
                     "nf2p": len(f2p), "np2p": len(p2p)})
    good.sort(key=lambda d: (-d["n_uniq"], d["instance_id"]))
    by_id = {d["instance_id"]: d for d in good}
    tasks = [by_id[i] for i in choose(good, len(good))]
    random.Random(SEED).shuffle(tasks)
    with open(out_path, "w") as fh:
        json.dump(tasks, fh, indent=0)
    kinds = {"only failing": sum(1 for d in tasks if not d["n_uniq_pass"]),
             "only passing": sum(1 for d in tasks if not d["n_uniq_fail"]),
             "both": sum(1 for d in tasks if d["n_uniq_pass"] and d["n_uniq_fail"])}
    print(f"{len(good)} tasks qualify, from {len({d['repo'] for d in good})} repositories; "
          f"{len(tasks)} chosen, one per repository; distinct agent patches: {kinds}")


if __name__ == "__main__":
    main()
