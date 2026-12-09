"""Witness fidelity: does every base-state fact the parser extracts match the real base commit?

Usage: python scripts/fidelity.py N_TRAJECTORIES [SEED]
"""

from __future__ import annotations

import collections
import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor

from common import REPOS, con, root_for

from ghostrepo.gitrepo import RepoStore
from ghostrepo.sweagent import parse_trajectory


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    c = con()
    rows = c.execute(
        f"""select t.instance_id, t.model_name, t.target, t.trajectory, e.repo, e.base_commit
            from t join e using(instance_id) using sample {n} rows (reservoir, {seed})"""
    ).fetchall()
    store = RepoStore(REPOS)
    need = sorted({(r[4], r[5]) for r in rows})
    with ThreadPoolExecutor(8) as ex:
        ok = dict(zip(need, ex.map(lambda rs: store.ensure(*rs), need)))
    tot = collections.Counter()
    by_src = collections.defaultdict(collections.Counter)
    mism = []
    for inst, model, target, traj, repo, sha in rows:
        if not ok[(repo, sha)]:
            tot["repo_fetch_failed"] += 1
            continue
        p = parse_trajectory(traj, root=root_for(repo))
        w = p.world
        tree = store.ls_tree(repo, sha)
        dirs = set()
        for f in tree:
            parts = f.split("/")
            for k in range(1, len(parts)):
                dirs.add("/".join(parts[:k]))
        tot["trajectories"] += 1
        tot["conflicts"] += len(w.conflicts)
        tot["edit_desyncs"] += p.stats.edit_desyncs
        tot["shell_desyncs"] += p.stats.shell_desyncs
        for path, d in w.lines.items():
            base = store.read_lines(repo, sha, path) if path in tree else None
            for ln, text in d.items():
                if base is None:
                    tot["fact_file_absent"] += 1
                    if len(mism) < 60:
                        mism.append(("absent", inst, path, ln, text[:80]))
                    continue
                if ln > len(base):
                    tot["fact_beyond_eof"] += 1
                    if len(mism) < 60:
                        mism.append(("eof", inst, path, ln, text[:80]))
                    continue
                if base[ln - 1].rstrip() == text.rstrip():
                    tot["fact_ok"] += 1
                else:
                    tot["fact_wrong"] += 1
                    if len(mism) < 60:
                        mism.append(("wrong", inst, path, ln, text[:80], base[ln - 1][:80]))
        for path, nlen in w.lengths.items():
            if path in tree:
                base = store.read_lines(repo, sha, path)
                tot["len_ok" if base is not None and len(base) == nlen else "len_wrong"] += 1
            else:
                tot["len_file_absent"] += 1
        for path in w.exists:
            if path in tree or path in dirs:
                tot["exists_ok"] += 1
            else:
                tot["exists_unverified"] += 1
        for path, d in w.fuzzy.items():
            base = store.read_lines(repo, sha, path) if path in tree else None
            for ln, text in d.items():
                if base is not None and 1 <= ln <= len(base) and base[ln - 1].strip() == text.strip():
                    tot["fuzzy_ok"] += 1
                else:
                    tot["fuzzy_bad"] += 1
    facts = tot["fact_ok"] + tot["fact_wrong"] + tot["fact_file_absent"] + tot["fact_beyond_eof"]
    out = {
        "n_trajectories": tot["trajectories"],
        "facts": facts,
        "precision": tot["fact_ok"] / facts if facts else None,
        "counts": dict(tot),
        "mismatch_examples": mism[:60],
    }
    print(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main()
