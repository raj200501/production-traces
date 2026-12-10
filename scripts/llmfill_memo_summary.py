"""Summarize the memorization checks of LLM-completed reconstructions (llmfill_grade.py --memo-only).

The test: phrases in string literals (messages, docstrings; at least 3 words and 15 characters) on
lines the trace never showed, that appear nowhere the fill agent could have read them (the lines
the trace showed, the test files, the task text, package metadata in its environment). Inference
cannot produce them verbatim; recall of the original repository can. As a null, each task's
phrases are also looked up in the fills of all *other* tasks, which no agent wrote with this
repository in view: a phrase generic enough to be written by chance shows up there too.

Usage: python scripts/llmfill_memo_summary.py MEMO_DIR PKG_DIR [PKG_DIR ...] [--out results/x.json]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import statistics


def agent_text(world: str) -> str:
    parts = []
    for dp, dns, fns in os.walk(world):
        for fn in fns:
            if fn.endswith(".py"):
                parts.append(" ".join(open(os.path.join(dp, fn), encoding="utf-8", errors="replace").read().split()))
    return "\n".join(parts)


def agent_defs(world: str) -> set[str]:
    names = set()
    for dp, dns, fns in os.walk(world):
        for fn in fns:
            if fn.endswith(".py"):
                src = open(os.path.join(dp, fn), encoding="utf-8", errors="replace").read()
                names |= set(re.findall(r"(?m)^\s*(?:async\s+def|def|class)\s+([A-Za-z_]\w*)", src))
    return names


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("memo_dir")
    ap.add_argument("pkg_dirs", nargs="+")
    ap.add_argument("--out")
    a = ap.parse_args()
    worlds = {}
    for d in a.pkg_dirs:
        for iid in sorted(os.listdir(d)):
            w = os.path.join(d, iid, "world")
            if os.path.isdir(w):
                worlds[iid] = w  # a later directory (a redo) wins
    texts = {iid: agent_text(w) for iid, w in worlds.items()}
    defs = {iid: agent_defs(w) for iid, w in worlds.items()}
    rows = []
    for f in sorted(glob.glob(os.path.join(a.memo_dir, "*.memo.json"))):
        iid = os.path.basename(f)[: -len(".memo.json")]
        m = json.load(open(f))
        if iid not in worlds:
            continue
        unfinished = any(ln.strip() == "#@GAP" for ln in texts[iid].split(" ")) or "#@UNSEEN" in texts[iid]
        ph = m["literal"]["phrases"]
        other = "\n".join(t for j, t in texts.items() if j != iid)
        dn = (m.get("defs") or {}).get("names") or []
        other_defs = set().union(*(d for j, d in defs.items() if j != iid))
        rows.append({"instance_id": iid, "unfinished": unfinished, "unforced": len(ph),
                     "unforced_defs": len(dn), "defs_recalled": sum(1 for _, _, h in dn if h),
                     "defs_in_other_fills": sum(1 for _, n, _ in dn if n in other_defs),
                     "recalled": sum(1 for _, _, h in ph if h),
                     "unforced_10w": sum(1 for _, s, _ in ph if len(s.split()) >= 10),
                     "recalled_10w": sum(1 for _, s, h in ph if h and len(s.split()) >= 10),
                     "in_other_fills": sum(1 for _, s, _ in ph if s in other),
                     "gap_lines_real_nonblank": m["gap_lines_real_nonblank"],
                     "gap_lines_verbatim_same_position": m["gap_lines_verbatim"],
                     "unseen_files": m["unseen_files"], "unseen_distinctive": m["unseen_distinctive"],
                     "unseen_distinctive_anywhere": m["unseen_distinctive_anywhere"],
                     "examples": m["literal"]["examples"][:3]})
    done = [r for r in rows if not r["unfinished"]]
    tot = sum(r["unforced"] for r in done)
    rec = sum(r["recalled"] for r in done)
    nul = sum(r["in_other_fills"] for r in done)
    per = [r["recalled"] / r["unforced"] for r in done if r["unforced"] >= 20]
    summary = {"fills": len(done), "excluded_unfinished": [r["instance_id"] for r in rows if r["unfinished"]],
               "unforced_phrases": tot, "recalled": rec, "recall_rate": rec / max(1, tot),
               "null_in_other_fills": nul, "null_rate": nul / max(1, tot),
               "unforced_phrases_10w": sum(r["unforced_10w"] for r in done),
               "recalled_10w": sum(r["recalled_10w"] for r in done),
               "tasks_with_20_phrases": len(per),
               "per_task_recall_median": statistics.median(per) if per else None,
               "per_task_recall_max": max(per) if per else None,
               "tasks_recall_over_half": sum(1 for x in per if x > 0.5),
               "unforced_defs": sum(r["unforced_defs"] for r in done),
               "defs_recalled": sum(r["defs_recalled"] for r in done),
               "defs_null_in_other_fills": sum(r["defs_in_other_fills"] for r in done),
               "unseen_distinctive": sum(r["unseen_distinctive"] for r in done),
               "unseen_distinctive_anywhere": sum(r["unseen_distinctive_anywhere"] for r in done)}
    print(json.dumps(summary, indent=1))
    for r in sorted(done, key=lambda r: -(r["recalled"] / max(1, r["unforced"]))):
        print(f"  {r['instance_id']:42s} phrases {r['recalled']:5d}/{r['unforced']:5d} null {r['in_other_fills']:3d}"
              f"   defs {r['defs_recalled']:4d}/{r['unforced_defs']:4d} null {r['defs_in_other_fills']:3d}")
    if a.out:
        with open(a.out, "w") as fh:
            json.dump({"summary": summary, "tasks": rows}, fh, indent=1)


if __name__ == "__main__":
    main()
