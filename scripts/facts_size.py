"""How large static facts are next to the code they describe.

Static facts (ghostrepo.scope) hold no code text, but they are a disclosure: the names each line
binds, every scope's extent and local names, each line's indentation. This measures their size,
as the JSON the reconstruction stores, against the source of every non-test Python file of the
audit's repositories at their base commits (at most 400 files per repository).

Usage: python scripts/facts_size.py TASKS_DIR OUT_JSON
"""
from __future__ import annotations

import glob
import json
import os
import pickle
import statistics
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common import REPOS  # noqa: E402
from dyn_run import is_verifier  # noqa: E402

from ghostrepo.scope import scope_facts  # noqa: E402

MAX_FILES = 400


def main() -> None:
    tasks_dir, out_path = sys.argv[1], sys.argv[2]
    ratios: list[float] = []
    per_repo: list[float] = []
    facts_total = src_total = 0
    for tp in sorted(glob.glob(os.path.join(tasks_dir, "*.pkl"))):
        with open(tp, "rb") as fh:
            meta = pickle.load(fh)["meta"]
        git = os.path.join(REPOS, meta["repo"].replace("/", "__") + ".git")
        names = subprocess.run(["git", "--git-dir", git, "ls-tree", "-r", "--name-only", meta["base_commit"]],
                               capture_output=True, text=True).stdout.split("\n")
        names = [p for p in names if p.endswith(".py") and not is_verifier(p)]
        rf = rs = 0
        for p in names[:MAX_FILES]:
            src = subprocess.run(["git", "--git-dir", git, "show", f"{meta['base_commit']}:{p}"],
                                 capture_output=True).stdout
            try:
                text = src.decode("utf-8")
                facts = scope_facts(text)
            except (UnicodeDecodeError, SyntaxError, ValueError, RecursionError):
                continue
            if facts is None or not text.strip():
                continue
            n = len(json.dumps(facts, sort_keys=True))
            ratios.append(n / len(src))
            rf += n
            rs += len(src)
        if rs:
            per_repo.append(rf / rs)
            facts_total += rf
            src_total += rs
    q = statistics.quantiles(ratios, n=4)
    res = {"files": len(ratios), "repos": len(per_repo), "median_ratio_per_file": statistics.median(ratios),
           "quartiles_per_file": [q[0], q[2]], "median_ratio_per_repo": statistics.median(per_repo),
           "pooled_ratio": facts_total / max(1, src_total)}
    with open(out_path, "w") as fh:
        json.dump(res, fh, indent=1)
    print(json.dumps(res))


if __name__ == "__main__":
    main()
