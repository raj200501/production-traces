"""Self-test: how often does a real trace's witnessed view of a Python file become a ghost file
that parses, and how many witnessed lines survive repair?

Usage: python scripts/selftest_trace_ghosts.py PARSED_SHARD.pkl [N_TRAJ]
"""

from __future__ import annotations

import json
import os
import pickle
import random
import sys
import warnings

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the repository root
from ghostrepo.ghost import build_python_file  # noqa: E402

warnings.filterwarnings("ignore")


def main() -> None:
    shard = sys.argv[1]
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 1500
    with open(shard, "rb") as fh:
        data = pickle.load(fh)
    recs = [r for v in data.values() for r in v]
    random.Random(0).shuffle(recs)
    st = {"files": 0, "exact": 0, "clean": 0, "repaired": 0, "stub": 0, "wit": 0, "kept": 0}
    bad = []
    for r in recs[:n]:
        for p, lines in r["lines"].items():
            if not p.endswith(".py") or not lines:
                continue
            total = r["lengths"].get(p)
            src, kind = build_python_file(lines, total)
            kept = build_python_file.last_kept
            st["files"] += 1
            st["wit"] += len(lines)
            st["kept"] += kept
            if src is None:
                st["stub"] += 1
                bad.append((r["instance_id"], p, len(lines), total))
            elif kind == "exact":
                st["exact"] += 1
            elif kept == len(lines):
                st["clean"] += 1
            else:
                st["repaired"] += 1
            if src is not None:
                got = src.split("\n")
                # every surviving witnessed line sits at its own line number
                assert sum(1 for k, v in lines.items() if k <= len(got) and got[k - 1] == v) >= kept
    st["stub_frac"] = st["stub"] / max(1, st["files"])
    st["kept_frac"] = st["kept"] / max(1, st["wit"])
    print(json.dumps(st, indent=1))
    for b in bad[:15]:
        print(b)


if __name__ == "__main__":
    main()
