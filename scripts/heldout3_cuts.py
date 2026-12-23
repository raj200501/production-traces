"""The two lists of tasks the third held-out protocol's item 5 leaves out once each
(results/heldout3_protocol.md, Tasks): results/heldout3_cuts.json.

related: the tasks of the third set whose repository shares its owner with a repository of an earlier
list (results/audit_tasks.json, results/heldout_tasks.json, results/heldout2_tasks.json).

touched: the tasks of the three held-out sets whose repository had files read by an earlier test of
the ghost-file builder or check of the parser, as far as their own draws can be replayed
(results/heldout3_freeze.txt, disclosures 2, 3 and 6; results/heldout_addendum.md); none of these
built, ran or graded a task:
- the footprint self-test of 2026-12-09 (scripts/selftest_footprint.py, run with 1,506 files): the
  fetched tasks among the first 194 entries of results/instances.json in the order random.Random(0)
  shuffles it to, 193 of them fetched (its printed examples reach the 194th, dropbox__stone-131; it may
  have gone further, which no record shows);
- the witness check of 2026-12-09 (scripts/fidelity.py 150 1): the 150 trajectories of its draw, by the
  same query (the draw must hold the two tasks its output named);
- the builder fuzz of 2026-12-15 (a review of commit c9e936b): 45 of the 740 clones' names, sorted, drawn
  by random.Random(11), and four it named.
The second set's tasks are listed so that the pooled sets can be cut the same way, and the first set's
for the addendum's post-hoc count.

Usage: python scripts/heldout3_cuts.py OUT_JSON  (results/heldout3_cuts.json; reads the dataset under
GHOST_DATA and the clones' names under GHOST_REPOS, no file of a clone or trajectory)
"""
from __future__ import annotations

import json
import os
import random
import sys

from common import REPOS, ROOT, con

EARLIER = ("audit_tasks.json", "heldout_tasks.json", "heldout2_tasks.json")
FUZZ_NAMED = ("DCC-Lab__RayTracing", "KyleJamesWalker", "python-visualization__folium", "tenable")


def ids(name: str) -> list[str]:
    return [d if isinstance(d, str) else d["instance_id"]
            for d in json.load(open(os.path.join(ROOT, "results", name)))]


def main() -> None:
    inst = json.load(open(os.path.join(ROOT, "results", "instances.json")))
    repo_of = {d["instance_id"]: d["repo"] for d in inst}
    third, second, first = ids("heldout3_tasks.json"), ids("heldout2_tasks.json"), ids("heldout_tasks.json")
    # related
    owners = {repo_of[i].split("/")[0].lower() for name in EARLIER for i in ids(name)}
    related = [i for i in third if repo_of[i].split("/")[0].lower() in owners]
    # touched
    order = list(inst)
    random.Random(0).shuffle(order)
    assert order[193]["instance_id"] == "dropbox__stone-131", "not the self-test's order"
    selftest = {d["repo"] for d in order[:194] if d.get("fetched")}
    rows = con().execute("""select t.instance_id, e.repo from t join e using(instance_id)
                            using sample 150 rows (reservoir, 1)""").fetchall()
    assert {"aws__aws-cli-7612", "allrod5__parameters-validation-6"} <= {r[0] for r in rows}, \
        "not the witness check's draw"
    witness = {r[1] for r in rows}
    names = sorted(os.listdir(REPOS))
    assert len(names) == 740, "not the 740 clones the fuzz drew from"
    fuzz = {n[:-len(".git")].replace("__", "/", 1)
            for n in random.Random(11).sample(names, 45) + [n for n in names if n.startswith(FUZZ_NAMED)]}
    by_use = {"selftest": selftest, "witness": witness, "fuzz": fuzz}
    sets = first + second + third
    touched = [i for i in sets if any(repo_of[i] in r for r in by_use.values())]
    out = {"related": related, "touched": touched,
           "touched_by": {k: [i for i in sets if repo_of[i] in r] for k, r in by_use.items()}}
    with open(sys.argv[1], "w") as fh:
        json.dump(out, fh, indent=0)
    print(f"related: {len(related)} tasks; touched: {sum(i in touched for i in third)} of the third set, "
          f"{sum(i in touched for i in second)} of the second, {sum(i in touched for i in first)} of the first;",
          {k: len(v) for k, v in out["touched_by"].items()})


if __name__ == "__main__":
    main()
