#!/usr/bin/env python3
"""Counts, for one run's tasks, of what two holes the harness has known open could have touched
(the third held-out set's freeze record, `results/heldout3_freeze.txt`, "Known open before this
run", promises them for that set):

1. **Links to directories.** The tasks whose checkout tracks, at the task's base commit, a symbolic
   link whose target resolves inside the tree to a tracked directory. Every regime but the control
   leaves such a link out of the reconstruction, and no listing names it, so a run that reaches
   through one can be judged against what the reconstruction does not know.
2. **Patches applied by position.** A reconstruction applies a candidate's hunks at the lines their
   headers name (`ghostrepo/ghost.py`, `apply_patch_edits`); the real checkout applies them with
   `git apply`, and with GNU `patch -p1 -F3` where git refuses (`scripts/dyn_run.py`, `git_apply`).
   Both of those look for a hunk's old lines near the named line, and patch also with fuzz. So the
   script lists the graded candidates (dyn_run's `res["candidates"]`) with a text hunk whose old
   lines (context and removed) are not the base file's lines at the named position, and those that
   `git apply --check` refuses at the base commit, with the regimes' verdicts for each.

usage: python -I scripts/known_open_counts.py TASKS_DIR OUT_DIR REPOS_DIR [--json FILE]

TASKS_DIR holds `scripts/dyn_extract.py`'s `<instance_id>.pkl` inputs, OUT_DIR `scripts/dyn_run.py`'s
`<instance_id>.json` results, and REPOS_DIR the bare clones (`<owner>__<name>.git`). It reads git
objects only (a temporary index for `git apply --check`) and runs nothing of the repositories.
The counts for the frozen development run and the first two held-out sets are in
`results/known_open_devfrozen.json`, `results/known_open_heldout.json` and
`results/known_open_heldout2.json`.
"""
import json
import os
import pickle
import posixpath
import subprocess
import sys
import tempfile


def git(repo, *args, data=None, env=None):
    p = subprocess.run(["git", "--git-dir", repo, *args], input=data, capture_output=True, env=env)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def dir_links(repo, base):
    """The links the tree at ``base`` tracks whose target, resolved inside the tree, is one of its
    directories; None if the commit cannot be read. A link to a file, to a path outside the tree or
    to nothing is not one."""
    rc, out, _ = git(repo, "ls-tree", "-r", "-t", "-z", base)
    if rc:
        return None
    trees, links = set(), []
    for ent in out.split("\0"):
        if not ent:
            continue
        info, path = ent.split("\t", 1)
        mode, typ, sha = info.split()
        if typ == "tree":
            trees.add(path)
        elif mode == "120000":
            links.append((path, sha))
    found = []
    for path, sha in links:
        rc, target, _ = git(repo, "cat-file", "-p", sha)
        if rc or target.startswith("/"):
            continue
        res = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
        if res.startswith("..") or res == ".":
            continue
        if res in trees:
            found.append({"link": path, "target": target, "dir": res})
    return found


def refused(repo, base, patch):
    """(whether `git apply --check` refuses ``patch`` on the tree at ``base``, git's message), or
    (None, why) if it could not be checked. Uses a temporary index, no working tree."""
    data = (patch if patch.endswith("\n") else patch + "\n").encode()
    with tempfile.TemporaryDirectory() as td:
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(td, "index"))
        rc, _, err = git(repo, "read-tree", base, env=env)
        if rc:
            return None, "read-tree: " + err.strip()[:200]
        rc, _, err = git(repo, "apply", "--cached", "--check", "--whitespace=nowarn", "-", data=data, env=env)
        return rc != 0, err.strip()[:300]


def hunks_off_position(repo, base, patch):
    """The text hunks of ``patch`` whose old lines (context and removed) are not the base file's
    lines at the position the hunk names. A hunk's lines are read by the counts in its header, as
    patch tools read them; binary parts and created files have no old lines."""
    off, cache = [], {}
    old_path = None
    lines = patch.split("\n")
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("diff --git "):
            old_path = None
        elif ln.startswith("--- ") and i + 1 < len(lines) and lines[i + 1].startswith("+++ "):
            src = ln[4:].split("\t")[0]
            old_path = None if src == "/dev/null" or src.startswith('"') else (src[2:] if src.startswith("a/") else src)
            i += 2
            continue
        elif ln.startswith("@@ ") and old_path is not None:
            head = ln.split("@@")[1].split()
            o = head[0][1:].split(",")
            n = head[1][1:].split(",")
            start, rem_old = int(o[0]), (int(o[1]) if len(o) > 1 else 1)
            rem_new = int(n[1]) if len(n) > 1 else 1
            length = rem_old
            old_lines = []
            i += 1
            while i < len(lines) and (rem_old > 0 or rem_new > 0):
                x = lines[i]
                if x.startswith("\\"):
                    i += 1
                    continue
                if x.startswith("+"):
                    rem_new -= 1
                elif x.startswith("-"):
                    old_lines.append(x[1:])
                    rem_old -= 1
                else:  # context (an empty line is an empty context line whose space was dropped)
                    old_lines.append(x[1:] if x.startswith(" ") else x)
                    rem_old -= 1
                    rem_new -= 1
                i += 1
            if length:
                if old_path not in cache:
                    rc, text, _ = git(repo, "cat-file", "-p", f"{base}:{old_path}")
                    cache[old_path] = text.split("\n") if rc == 0 else None
                have_all = cache[old_path]
                if have_all is None:
                    off.append({"path": old_path, "hunk": head[0], "why": "not in the base tree"})
                else:
                    have = have_all[start - 1:start - 1 + length]
                    if have != old_lines:
                        k = next((m for m, (x, y) in enumerate(zip(have, old_lines)) if x != y),
                                 min(len(have), len(old_lines)))
                        cr_only = [x.rstrip("\r") for x in have] == [y.rstrip("\r") for y in old_lines]
                        off.append({"path": old_path, "hunk": head[0], "first_mismatch": start + k,
                                    "why": "CR only" if cr_only else "lines differ"})
            continue
        i += 1
    return off


def count(tasks_dir, out_dir, repos):
    report = {"tasks": 0, "with_dir_links": [], "graded_candidates": 0, "git_apply_refused": [],
              "off_position": [], "unchecked": []}
    for fn in sorted(os.listdir(out_dir)):
        if not fn.endswith(".json"):
            continue
        with open(os.path.join(out_dir, fn)) as fh:
            res = json.load(fh)
        iid = res["instance_id"]
        pkl = os.path.join(tasks_dir, iid + ".pkl")
        if not os.path.exists(pkl):
            report["unchecked"].append({"task": iid, "why": "no input"})
            continue
        with open(pkl, "rb") as fh:
            d = pickle.load(fh)
        meta = d["meta"]
        repo = os.path.join(repos, meta["repo"].replace("/", "__") + ".git")
        base = meta["base_commit"]
        report["tasks"] += 1
        links = dir_links(repo, base)
        if links is None:
            report["unchecked"].append({"task": iid, "why": "base commit not readable"})
        elif links:
            report["with_dir_links"].append({"task": iid, "links": links})
        patches = {t["patch_hash"]: t["patch"] for t in d["trajs"] if t.get("patch_hash")}
        for c in res.get("candidates", []):
            report["graded_candidates"] += 1
            p = patches.get(c["hash"])
            if p is None:
                report["unchecked"].append({"task": iid, "candidate": c["hash"], "why": "patch not in input"})
                continue
            off = hunks_off_position(repo, base, p)
            if off:
                report["off_position"].append({"task": iid, "candidate": c["hash"], "real": c.get("real"), "hunks": off})
            ref, err = refused(repo, base, p)
            if ref is None:
                report["unchecked"].append({"task": iid, "candidate": c["hash"], "why": err})
            elif ref:
                verdicts = {}
                for name, reg in (res.get("regimes") or {}).items():
                    run = ((reg or {}).get("runs") or {}).get(c["hash"])
                    if isinstance(run, dict):
                        verdicts[name] = {k: run.get(k) for k in ("verdict", "applied", "rc")}
                report["git_apply_refused"].append({"task": iid, "candidate": c["hash"], "real": c.get("real"),
                                                    "git_apply": err, "regimes": verdicts})
    return report


def main(argv):
    if len(argv) < 4:
        print(__doc__)
        return 2
    tasks_dir, out_dir, repos = argv[1:4]
    out_json = argv[argv.index("--json") + 1] if "--json" in argv else None
    report = count(tasks_dir, out_dir, repos)
    print(f"tasks checked: {report['tasks']}")
    print(f"tasks whose checkout tracks a link to a directory: {len(report['with_dir_links'])}")
    for t in report["with_dir_links"]:
        print("  ", t["task"], "; ".join(f"{x['link']} -> {x['target']}" for x in t["links"]))
    print(f"graded candidates: {report['graded_candidates']}; refused by git apply --check at the base "
          f"commit: {len(report['git_apply_refused'])}")
    for t in report["git_apply_refused"]:
        print("  ", t["task"], t["candidate"][:12], "real", t["real"], "|",
              t["git_apply"].splitlines()[0] if t["git_apply"] else "")
    print(f"graded candidates with a text hunk not at the position it names: {len(report['off_position'])}")
    for t in report["off_position"]:
        print("  ", t["task"], t["candidate"][:12], "real", t["real"], "|", t["hunks"][:3])
    print(f"unchecked: {len(report['unchecked'])}")
    for u in report["unchecked"][:20]:
        print("  ", u)
    if out_json:
        with open(out_json, "w") as fh:
            json.dump(report, fh, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
