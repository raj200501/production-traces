"""Does an LLM fill contain the fix? A memorization probe that inference cannot pass by accident.

The fill agents (llmfill_prepare.py) rebuilt each repository from what a failed trace showed. Their
instructions said to rebuild it *as it was before the issue was fixed* and not to implement the fix,
and they never saw the fix or the tests that check it. The lines the gold patch adds are therefore
the repository's future: lines in no Python file of the base commit. A fill that writes them is
recalling a later version of the project. An environment built from such a fill can already contain
the fix, and then a grader accepts a patch that does nothing.

For each finished fill, two sets of lines, whitespace-normalized:

* future: lines the gold patch adds to a non-test Python file the agent had reason to write, in a
  change block that sits on lines the trace never showed; distinctive (12+ characters, not a
  comment), in no base .py file, and in nothing the agent was shown;
* past, for contrast: lines the gold patch removes, on lines the trace never showed, distinctive and
  in nothing the agent was shown (the base version the agent was asked to write).

A line counts as written if it is a line of the agent's Python files. Null: the same lines among the
lines of every *other* fill, which no agent wrote with this repository in view.

Usage: python scripts/llmfill_fixrecall.py TASKS_DIR OUT_JSON PKG_DIR [PKG_DIR ...] [--work DIR]
"""
from __future__ import annotations

import argparse
import json
import os
import pickle
import re
import shutil
import tempfile

from dyn_run import is_verifier
from ghostrepo.runner import TaskEnv
from llmfill_grade import _distinctive, visible_material

from common import REPOS

HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+\d+(?:,\d+)? @@")


def norm(s: str) -> str:
    return " ".join(s.split())


def patch_blocks(patch: str) -> dict:
    """{path: [block, ...]} for a unified diff. A block is one run of removed and added lines:
    {"minus": [(base line number, text), ...], "plus": [text, ...], "at": base line number before
    which the run starts}."""
    files: dict = {}
    path, old, in_hunk, cur = None, 0, False, None

    def flush():
        nonlocal cur
        if cur is not None and path is not None:
            files.setdefault(path, []).append(cur)
        cur = None

    for ln in patch.split("\n"):
        if ln.startswith("diff --git "):
            flush()
            m = re.match(r"diff --git a/(.*) b/(.*)$", ln)
            path, in_hunk = (m.group(2) if m else None), False
            continue
        m = HUNK.match(ln)
        if m:
            flush()
            in_hunk, old = True, int(m.group(1))
            if old == 0:  # a new file: lines are added before line 1
                old = 1
            continue
        if not in_hunk or path is None or ln.startswith("\\"):
            continue
        if ln.startswith("-"):
            if cur is None:
                cur = {"minus": [], "plus": [], "at": old}
            cur["minus"].append((old, ln[1:]))
            old += 1
        elif ln.startswith("+"):
            if cur is None:
                cur = {"minus": [], "plus": [], "at": old}
            cur["plus"].append(ln[1:])
        else:  # context (a blank context line may have lost its leading space)
            flush()
            old += 1
    flush()
    return files


def py_lines(root: str, paths=None) -> set[str]:
    out = set()
    if paths is None:
        paths = []
        for dp, dns, fns in os.walk(root):
            dns[:] = [x for x in dns if x not in (".git", "__pycache__")]
            paths += [os.path.relpath(os.path.join(dp, fn), root) for fn in fns if fn.endswith(".py")]
    for p in paths:
        fp = os.path.join(root, p)
        if p.endswith(".py") and os.path.isfile(fp) and not os.path.islink(fp):
            out |= {norm(x) for x in open(fp, encoding="utf-8", errors="replace").read().splitlines()}
    out.discard("")
    return out


def probe(blocks: dict, wit: dict, world: str, tree: str, base_lines: set, vis: str) -> tuple[list, list]:
    """(future lines, past lines) as [path, line] pairs; see the module docstring."""
    future, past = [], []
    for p, bl in blocks.items():
        if not p.endswith(".py") or is_verifier(p):
            continue
        known = p in wit["files"]
        if not known and not os.path.exists(os.path.join(world, p)):
            continue  # the agent had no reason to write this file
        seen = {int(k) for k in wit["files"][p]["lines"]} if known else set()
        fp = os.path.join(tree, p)
        n = len(open(fp, encoding="utf-8", errors="replace").read().splitlines()) if os.path.isfile(fp) else 0

        def hidden(k: int) -> bool:
            return 1 <= k <= n and k not in seen

        for b in bl:
            if b["minus"]:
                on_hidden = any(hidden(k) for k, _ in b["minus"])
            else:
                on_hidden = hidden(b["at"] - 1) or hidden(b["at"]) or (not known)
            if not known:
                on_hidden = True
            if on_hidden:
                for t in b["plus"]:
                    s = norm(t)
                    if _distinctive(s) and s not in base_lines and s not in vis:
                        future.append([p, s])
            for k, t in b["minus"]:
                s = norm(t)
                if hidden(k) and _distinctive(s) and s not in vis:
                    past.append([p, s])
    return future, past


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("tasks_dir")
    ap.add_argument("out")
    ap.add_argument("pkg_dirs", nargs="+")
    ap.add_argument("--work", default=os.path.join(tempfile.gettempdir(), "ghostrepo-fixrecall"),
                    help="where base checkouts are made (default: the system's temporary directory)")
    a = ap.parse_args()
    pkgs = {}
    for d in a.pkg_dirs:
        for iid in sorted(os.listdir(d)):
            if os.path.isdir(os.path.join(d, iid, "world")):
                pkgs[iid] = os.path.join(d, iid)  # a later directory (a redo) wins
    agent = {iid: py_lines(os.path.join(p, "world")) for iid, p in pkgs.items()}
    rows = []
    for iid, pkg in sorted(pkgs.items()):
        world = os.path.join(pkg, "world")
        if "#@GAP" in agent[iid] or "#@UNSEEN" in agent[iid]:
            rows.append({"instance_id": iid, "unfinished": True})
            continue
        with open(os.path.join(a.tasks_dir, iid + ".pkl"), "rb") as fh:
            meta = pickle.load(fh)["meta"]
        work = os.path.join(a.work, iid)
        shutil.rmtree(work, ignore_errors=True)
        env = TaskEnv(work, os.path.join(REPOS, meta["repo"].replace("/", "__") + ".git"), meta["base_commit"])
        manifest = env.checkout()
        wit = json.load(open(os.path.join(pkg, ".ghost", "witnessed.json")))
        vis = norm(visible_material(pkg, env.tree, wit, manifest))
        base_lines = py_lines(env.tree, manifest)
        future, past = probe(patch_blocks(meta["patch"]), wit, world, env.tree, base_lines, vis)
        others = set().union(*(v for j, v in agent.items() if j != iid))
        for x in future + past:
            x += [x[1] in agent[iid], x[1] in others]
        rows.append({"instance_id": iid, "unfinished": False, "future": future, "past": past})
        fw = sum(1 for x in future if x[2])
        pw = sum(1 for x in past if x[2])
        print(f"{iid}: future {fw}/{len(future)} (null {sum(1 for x in future if x[3])})"
              f"  past {pw}/{len(past)} (null {sum(1 for x in past if x[3])})", flush=True)
        shutil.rmtree(work, ignore_errors=True)
    done = [r for r in rows if not r["unfinished"]]

    def tally(key: str, min_len: int = 0) -> dict:
        xs = [x for r in done for x in r[key] if len(x[1]) >= min_len]
        return {"lines": len(xs), "written": sum(1 for x in xs if x[2]),
                "null_in_other_fills": sum(1 for x in xs if x[3]),
                "tasks_with_lines": sum(1 for r in done if any(len(x[1]) >= min_len for x in r[key])),
                "tasks_with_written": sum(1 for r in done if any(x[2] and len(x[1]) >= min_len for x in r[key]))}

    summary = {"fills": len(done), "excluded_unfinished": [r["instance_id"] for r in rows if r["unfinished"]],
               "future": tally("future"), "past": tally("past"),
               "future_30chars": tally("future", 30), "past_30chars": tally("past", 30)}
    print(json.dumps(summary, indent=1))
    with open(a.out, "w") as fh:
        json.dump({"summary": summary, "tasks": rows}, fh, indent=1)


if __name__ == "__main__":
    main()
