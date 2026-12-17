"""Prepare *LLM-completed* reconstructions: the approach of prior trace-to-environment work, where
a language model fills in whatever the trace did not show.

For each chosen task, take the reconstruction built from one failed trace (``trace_f0``) and
write a work package for an agent:

  pkg/<iid>/world/          the repository as the trace saw it: test files (base versions) in full;
                            every source line the trace witnessed at its own line number; every
                            unwitnessed line replaced by a ``#@GAP`` marker line; files known to
                            exist but never shown contain only ``#@UNSEEN``
  pkg/<iid>/TASK.md         instructions (issue text, rules, how to run the tests)
  pkg/<iid>/check.py        verifies the rules (visible lines untouched, line counts kept)
  pkg/<iid>/.ghost/         witnessed-line map used by check.py and by grading
  pkg/<iid>/venv            the task's dependencies (project itself not installed)

Usage: python scripts/llmfill_prepare.py TASKS_DIR DYN_OUT_DIR PKG_DIR [N_TASKS] [--only IID ...]
       python scripts/llmfill_prepare.py TASKS_DIR - PKG_DIR [N_TASKS] --from-tasks [--exclude-manifest M ...]

With --from-tasks the f0 trace of every task is drawn straight from its pickle with the same seeded
draw the audit uses (dyn_run.pick_sources), so packages can be built before the audit finishes.
"""

from __future__ import annotations

import argparse
import duckdb
import json
import os
import pickle
import shutil
import sys

from common import META, REPOS

from dyn_run import is_text_file, is_verifier, pick_sources, read_lines
from ghostrepo.runner import TaskEnv

GAP = "#@GAP"
UNSEEN = "#@UNSEEN"

TASK_MD = """# Reconstruct a repository from a partial record

An AI agent worked on an issue in the Python repository in `world/`. We only have what that agent
*saw* while working: those lines are kept verbatim, at their original line numbers. Every line it
never saw has been replaced by a marker line `{gap}`. Files the agent learned exist but never
opened contain only `{unseen}`.

Your job is to turn `world/` back into a complete, working repository **as it was before the issue
was fixed**, by writing code in place of the markers.

## Rules (checked by `python check.py`)

1. Do not change any line that is not a marker. Visible lines must stay exactly as they are, at
   the same line numbers.
2. Replace every `{gap}` line with exactly one line (a blank line is fine). Never add or remove
   lines in a file that has `{gap}` markers, so every visible line keeps its line number. If you
   need fewer lines than the gap has, leave the extra ones blank.
3. A file that contains only `{unseen}` may be rewritten freely, at any length.
4. You may create new source files that the visible code or the tests import but that are missing.
5. Do not edit anything under test directories (`tests/`, `test/`, `testing/`, `conftest.py`).
6. Reconstruct the repository **before** the fix: do not implement a fix for the issue below.
7. Infer the missing code from what is visible: the code around each gap, how the tests use it,
   and the issue. Do not look for the original project online or install it from PyPI.

## Checking your work

* `python check.py` checks rules 1 and 2 and that every Python file parses.
* Run the existing tests with:

      {run_cmd}

  A faithful reconstruction of the unfixed repository should pass the tests that exercise behaviour
  unrelated to the issue. {p2p_note}

Finish when `python check.py` reports OK and the tests behave as described. Then reply with a short
summary: which files you wrote, how many gap lines you filled, and anything you were unsure about.

## The issue the agent was working on

{issue}
"""

CHECK_PY = r'''"""Check the reconstruction rules. Usage: python check.py"""
import ast, json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
meta = json.load(open(os.path.join(here, ".ghost", "witnessed.json")))
world = os.path.join(here, "world")
problems = []
for path, info in meta["files"].items():
    fp = os.path.join(world, path)
    if not os.path.exists(fp):
        problems.append(f"{path}: missing")
        continue
    lines = open(fp, encoding="utf-8", errors="replace").read().split("\n")
    if lines and lines[-1] == "":
        lines = lines[:-1]
    if info["total"] is not None and len(lines) != info["total"]:
        problems.append(f"{path}: has {len(lines)} lines, must have exactly {info['total']}")
    for k, v in info["lines"].items():
        k = int(k)
        if k > len(lines) or lines[k - 1] != v:
            problems.append(f"{path}:{k}: visible line was changed or moved")
            break
    left = sum(1 for ln in lines if ln.strip() == "#@GAP")
    if left:
        problems.append(f"{path}: {left} '#@GAP' markers left")
for dp, dns, fns in os.walk(world):
    for fn in fns:
        if fn.endswith(".py"):
            fp = os.path.join(dp, fn)
            src = open(fp, encoding="utf-8", errors="replace").read()
            if src.strip() == "#@UNSEEN":
                problems.append(f"{os.path.relpath(fp, world)}: still '#@UNSEEN'")
                continue
            try:
                ast.parse(src)
            except SyntaxError as ex:
                problems.append(f"{os.path.relpath(fp, world)}:{ex.lineno}: SyntaxError {ex.msg}")
for p in problems[:40]:
    print(p)
print("OK" if not problems else f"{len(problems)} problem(s)")
sys.exit(0 if not problems else 1)
'''


def agent_command(world: str, pkg: str, py: str, roots: list[str], test_files: list[str]) -> str:
    """The command TASK.md gives the agent to run the tests in ``world`` with the task's Python
    ``py``. GHOST_ROOT names the world, as TaskEnv's runs name the tree they run in: the namespace
    lines of the project's editable install (runner._retargeted_pth_line) do nothing without it,
    and with it put the world's directories into the namespace packages."""
    return (f"cd {world} && GHOST_ROOT={world} PYTHONPATH={':'.join([world] + roots)} "
            f"{py} -m pytest -q -p no:cacheprovider --basetemp={pkg}/.pytest_tmp "
            f"{' '.join(test_files) or 'tests'}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("tasks_dir")
    ap.add_argument("dyn_out")
    ap.add_argument("pkg_dir")
    ap.add_argument("n", nargs="?", type=int, default=20)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--max-gap-lines", type=int, default=2500)
    ap.add_argument("--from-tasks", action="store_true")
    ap.add_argument("--exclude-manifest", nargs="*", default=[])
    a = ap.parse_args()
    os.makedirs(a.pkg_dir, exist_ok=True)
    issues = dict(duckdb.connect().execute(
        f"select instance_id, problem_statement from read_parquet('{META}')").fetchall())
    # candidates: audited tasks whose real environment validated
    rows = []
    excluded = set()
    for m in a.exclude_manifest:
        excluded |= {e["instance_id"] for e in json.load(open(m))}
    for fn in (sorted(os.listdir(a.tasks_dir)) if a.from_tasks else []):
        iid = fn[:-4]
        if not fn.endswith(".pkl") or iid in excluded or (a.only and iid not in a.only):
            continue
        with open(os.path.join(a.tasks_dir, fn), "rb") as fh:
            _, src = pick_sources(iid, pickle.load(fh)["trajs"])
        if "f0" in src:
            rows.append({"instance_id": iid, "sources": {"f0": {"traj": src["f0"]}}})
    for fn in ([] if a.from_tasks else sorted(os.listdir(a.dyn_out))):
        if not fn.endswith(".json"):
            continue
        d = json.load(open(os.path.join(a.dyn_out, fn)))
        if d.get("stage") != "done" or "f0" not in d.get("sources", {}):
            continue
        if (a.only and d["instance_id"] not in a.only) or d["instance_id"] in excluded:
            continue
        rows.append(d)
    plan = []
    for d in rows:
        iid = d["instance_id"]
        with open(os.path.join(a.tasks_dir, iid + ".pkl"), "rb") as fh:
            t = pickle.load(fh)
        tr = t["trajs"][d["sources"]["f0"]["traj"]]
        t = {"meta": t["meta"]}
        gap_lines = 0
        for p, lines in tr["lines"].items():
            if p.endswith(".py") and not is_verifier(p):
                total = tr["lengths"].get(p) or max(lines)
                gap_lines += max(0, total - len(lines))
        plan.append((gap_lines, iid, t, tr, d))
    plan.sort(key=lambda x: x[0])
    chosen = [x for x in plan if 20 <= x[0] <= a.max_gap_lines][: a.n] if not a.only else plan
    manifest = []
    for gap_lines, iid, t, tr, d in chosen:
        pkg = os.path.join(a.pkg_dir, iid)
        shutil.rmtree(pkg, ignore_errors=True)
        os.makedirs(pkg)
        meta = t["meta"]
        env = TaskEnv(pkg, os.path.join(REPOS, meta["repo"].replace("/", "__") + ".git"), meta["base_commit"])
        files = env.checkout()
        if not env.install():
            print(iid, "install failed", file=sys.stderr)
            continue
        world = os.path.join(pkg, "world")
        os.makedirs(world)
        tree = env.tree
        for p in files:
            if is_verifier(p):
                s = os.path.join(tree, p)
                if os.path.lexists(s) and not os.path.isdir(s):
                    os.makedirs(os.path.dirname(os.path.join(world, p)) or world, exist_ok=True)
                    shutil.copy2(s, os.path.join(world, p), follow_symlinks=False)
        wit_meta = {}
        for p, lines in tr["lines"].items():
            if is_verifier(p) or os.path.isabs(p) or p.startswith("..") or not lines:
                continue
            total = tr["lengths"].get(p)
            n = total if total is not None else max(lines)
            out = [lines.get(k, GAP) for k in range(1, n + 1)]
            dst = os.path.join(world, p)
            try:
                os.makedirs(os.path.dirname(dst) or world, exist_ok=True)
                with open(dst, "w", encoding="utf-8", errors="surrogateescape") as fh:
                    fh.write("\n".join(out) + "\n")
            except OSError:
                continue
            # with an unknown length the visible lines still must not move, but the tail may grow
            wit_meta[p] = {"total": total, "lines": {str(k): v for k, v in lines.items()}}
        for p in tr["exists"]:
            if p.endswith(".py") and not is_verifier(p) and p not in tr["lines"] and not os.path.isabs(p):
                dst = os.path.join(world, p)
                if not os.path.exists(dst):
                    try:
                        os.makedirs(os.path.dirname(dst) or world, exist_ok=True)
                        with open(dst, "w") as fh:
                            fh.write(UNSEEN + "\n")
                    except OSError:
                        pass
        os.makedirs(os.path.join(pkg, ".ghost"))
        with open(os.path.join(pkg, ".ghost", "witnessed.json"), "w") as fh:
            json.dump({"files": wit_meta}, fh)
        with open(os.path.join(pkg, "check.py"), "w") as fh:
            fh.write(CHECK_PY)
        test_files = sorted({x.split("::")[0] for x in meta["FAIL_TO_PASS"] + meta["PASS_TO_PASS"]
                             if os.path.exists(os.path.join(world, x.split("::")[0]))})
        src_dir = " world/src" if os.path.isdir(os.path.join(tree, "src")) else ""
        roots = ([world + "/src"] if src_dir else []) + [world + "/" + r for r in env.import_roots
                                                          if world + "/" + r != world + "/src"]
        run_cmd = agent_command(world, pkg, env.py, roots, test_files)
        p2p = [x for x in meta["PASS_TO_PASS"] if x.split("::")[0] in test_files]
        p2p_note = (f"In particular these {len(p2p)} tests should pass: " + ", ".join(f"`{x}`" for x in p2p[:40])
                    + (" ..." if len(p2p) > 40 else "")) if p2p else \
            "(Some test files may not exist yet before the fix; that is expected.)"
        with open(os.path.join(pkg, "TASK.md"), "w") as fh:
            fh.write(TASK_MD.format(gap=GAP, unseen=UNSEEN, run_cmd=run_cmd, p2p_note=p2p_note,
                                    issue=(issues.get(iid) or "(not available)")[:6000]))
        # the agent must never be able to read the real repository: grading checks it out again
        shutil.rmtree(tree, ignore_errors=True)
        for leftover in ("git-index",):
            if os.path.exists(os.path.join(pkg, leftover)):
                os.remove(os.path.join(pkg, leftover))
        manifest.append({"instance_id": iid, "gap_lines": gap_lines, "pkg": pkg,
                         "files_with_gaps": len(wit_meta)})
        print(iid, gap_lines, "gap lines", len(wit_meta), "files", flush=True)
    with open(os.path.join(a.pkg_dir, "manifest.json"), "w") as fh:
        json.dump(manifest, fh, indent=1)


if __name__ == "__main__":
    main()
